"""The pose speed test: how many samples a second this machine can check while Frigate keeps up.

Somebody starts it from Settings. One retained person recording is checked at rising rates, each for long enough that
Frigate's own figures show the load. It stops at the first rate that is too slow or leaves Frigate short, and suggests
the highest that was fine. It changes no setting and keeps nothing about the recording.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
import time

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from . import pose_protocol as protocol, pose_replay

RATES = (1, 2, 4, 6, 8, 10)
PACE = 2  # times the clip's own length: slower than that, and checks pile up on a busy day
SHORTEST = 4  # seconds of recording, or starting the model outweighs the checking
LOAD_SHOWS = 10  # seconds of work before Frigate's next figures count
LONGEST = 90  # seconds at one rate, while waiting for those figures (Frigate sends them every minute by default)
OLDEST = protocol.MAX_EVENT_AGE - 1800  # the recording has to last until the test is over


class PoseSpeed:
    def __init__(self, hass, options, runtime):
        self.hass, self.options, self.runtime = hass, options, runtime
        self._task = None
        self._clear()

    def _clear(self):
        self.rows, self.trying, self.ended, self.at = [], None, None, None

    @property
    def available(self):
        rt = self.runtime()
        return pose_replay.enabled(rt) and not rt.speech.guest_mode

    @callback
    def configure(self, options):
        """Another provider or other limits make the figures wrong. Choosing a rate doesn't."""
        keys = [protocol.ENABLED, *(key for key in protocol.FIELDS if key != protocol.FPS)]
        changed = any(options.get(key) != self.options.get(key) for key in keys)
        self.options = options
        if changed:
            self.stop()
            self._clear()

    @callback
    def start(self):
        if self._task or not self.available:
            return False
        self._clear()
        self._task = self.hass.async_create_background_task(self._run(), "sentient pose speed test", eager_start=False)
        return True

    @callback
    def stop(self, _event=None):
        if self._task:
            self._task.cancel()
            self._task = None
            self.trying, self.ended, self.at = None, "stopped", time.time()

    def _recording(self):
        """The longest usable person recording, and the newest of those."""
        rt, events, now = self.runtime(), self.runtime().security_events, time.time()
        rows = [r for r in events.items.values() if r["label"] == "person" and r["end"] is not None and r["has_clip"]
                and r["start"] > now - OLDEST and r["end"] < now - 30 and SHORTEST <= r["end"] - r["start"] <= protocol.MAX_VISIT
                and events.in_scope(r) and pose_replay.binding(self.hass, rt, None, f"camera.{r['camera']}")]
        return max(rows, key=lambda r: (min(r["end"] - r["start"], protocol.MAX_SECONDS), r["start"]), default=None)

    async def _run(self):
        me = asyncio.current_task()
        ended = "failed"
        try:
            if not (row := self._recording()):
                ended = "no_recording"
                return
            for self.trying in RATES:
                result = await self._try(row, self.trying)
                self.rows.append(result)
                if ended := result["why"]:
                    return
        finally:
            if self._task is me:
                self._task = None
                self.trying, self.ended, self.at = None, ended or "done", time.time()

    async def _try(self, row, fps):
        rt = self.runtime()
        entity, part = f"camera.{row['camera']}", protocol.visit_parts(row["start"], row["end"])[0]
        begun, times, readings, frames, why = time.monotonic(), [], {}, 0, None
        under_load = dt_util.utcnow() + timedelta(seconds=LOAD_SHOWS)

        def watch():
            if (reading := rt.frigate_health.pose_reading()) and reading["at"] >= under_load:
                readings[reading["at"]] = reading

        while why is None:
            started = time.monotonic()
            result = await rt.pose_replay.async_check(rt, entity, row["id"], row["start"], part, fps=fps, watch=watch)
            times.append(time.monotonic() - started)
            if "sha256" not in result:
                why = ("stopped" if result.get("revoked") else "busy" if result["status"] == "busy"
                       else "slow" if times[-1] >= protocol.deadline(fps) - 1 else "failed")
                break
            coverage = result["coverage"]
            frames = coverage["sampled"]
            if frames < 0.8 * coverage["expected"]:
                why = "recording"
            elif sum(times) / len(times) > PACE * (part[1] - part[0]):
                why = "slow"
            elif readings or time.monotonic() - begun >= LONGEST:
                break
        seen = list(readings.values())
        return {"fps": fps, "frames": frames, "seconds": round(sum(times) / len(times), 1), "why": why,
                "process": min((r["process"] for r in seen), default=None),
                "load": max((r["load"] for r in seen), default=None)}

    def report(self):
        if not self.available:
            return {"available": False}
        good = [row["fps"] for row in self.rows if not row["why"]]
        return {"available": True, "running": bool(self._task), "trying": self.trying, "rows": self.rows,
                "ended": self.ended, "at": self.at, "chosen": self.options.get(protocol.FPS) or 1,
                "suggested": max(good) if good and not self._task else None}
