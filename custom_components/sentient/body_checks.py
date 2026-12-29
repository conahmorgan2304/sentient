"""Automatic body checks: each finished person clip on the chosen cameras is looked at once by the local pose provider.

A trial with an end. For a week the results are shown beside each visit in Security, with a score by day and by night.
Then the checks stop, and a repair asks whether to go on. Nothing here speaks, alerts, or changes what an alert says.
Counts and words are kept for the score ("standing", "about 4 s"). The latest few checks also keep one small picture with
the body drawn on it and the landmarks found in each sample, so the clip can be played with its skeleton at once and the
check judged by eye. Both go with the result, and older ones are dropped as new ones come.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from datetime import timedelta
import math
import time
from urllib.parse import quote

from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import is_up
from homeassistant.util import dt as dt_util

from . import pose_protocol as protocol, pose_replay
from .const import CONF_BODY_CAMERAS, CONF_BODY_CHECKS, DOMAIN
from .posture import summarise
from .security_events import CONF_EVENT_EVIDENCE

TRIAL_DAYS = 7
EARLIER = 60  # recordings from before the trial, so it starts with some nights and days already in it
SETTLE = 25  # seconds after an event ends before Frigate has written the whole clip
GAP = 5  # between checks, and longer for the earlier recordings, so the backlog never crowds the machine
EARLIER_GAP = 30
RETRY = 60
FAILED_RETRY = 600
MOST_TRIES = 3
MOST_WAITS = 30
MAX_RESULTS = 3000
RECENT = 30
MOST_EXTRA = 300
ISSUE = "body_checks_finished"


def body_found(row):
    """About a second's worth of samples and never just one, unless the clip was too short to have more."""
    return row["found"] >= max(1, min(max(2, row["fps"]), math.ceil(row["sampled"] / 3)))


def clearest_picture(results):
    """The best picture among a visit's checked parts, with its bodies as fractions of that picture. None from an older app."""
    best, kept = (0, 0), None
    for part, result in results:
        if not (picture := result.get("picture")):
            continue
        poses = next(frame["poses"] for frame in result["frames"] if frame["pts_us"] == picture["pts_us"])
        if (rank := protocol.clearest(poses)) > best:
            left, top, right, bottom = picture["box"]
            best, kept = rank, {"jpeg": picture["jpeg"], "part": part, "poses": [
                [p and [round((p[0] - left) / (right - left), 3), round((p[1] - top) / (bottom - top), 3)] for p in pose["points"]]
                for pose in poses]}
    return kept


def pack(part, result):
    """A checked part's landmarks in as little room as they need: thousandths of the picture, -1 where there's no point."""
    return {"part": part, **{key: result[key] for key in ("status", "sha256", "width", "height", "duration_us", "coverage")},
            "frames": [[frame["pts_us"], [[round(pose["score"], 2), *(round(v * 1000) if p else -1 for p in pose["points"]
                                                                    for v in (p or (0, 0))[:2])] for pose in frame["poses"]]]
                       for frame in result["frames"]]}


def unpack(track):
    """The same shape as a fresh result."""
    def points(flat):
        return [None if x < 0 else [x / 1000, y / 1000, protocol.CONFIDENCE] for x, y in zip(flat[::2], flat[1::2], strict=True)]

    return {**{key: value for key, value in track.items() if key != "part"}, "frames": [
        {"pts_us": pts, "poses": [{"score": pose[0], "points": points(pose[1:])} for pose in poses]} for pts, poses in track["frames"]]}


class BodyChecks:
    def __init__(self, hass, entry_id, options, runtime):
        self.hass, self.options, self.runtime = hass, options, runtime
        self._store = Store(hass, 1, f"{DOMAIN}.{entry_id}.body_checks")
        self.trial = {}
        self.results = {}
        self._extra = {}  # finished events of chosen cameras that Security doesn't list, until they are checked
        self._task = self._timer = self._end = None
        self._later, self._tries, self._waits = {}, Counter(), Counter()
        self._failures = 0
        self._started = False

    @property
    def enabled(self):
        return bool(self.options.get(CONF_BODY_CHECKS) and pose_replay.enabled(self.runtime()))

    @property
    def running(self):
        return self._started and self.enabled and bool(self.trial) and not self.trial.get("finished")

    async def async_start(self):
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            trial = stored.get("trial")
            if isinstance(trial, dict) and isinstance(trial.get("started"), (int, float)):
                self.trial = trial
            self.results = {row["id"]: row for row in stored.get("results") or []
                            if isinstance(row, dict) and isinstance(row.get("id"), str) and isinstance(row.get("start"), (int, float))}
            self._extra = {row["id"]: row for row in stored.get("extra") or [] if isinstance(row, dict) and self._usable(row)}
        self._started = True
        self.configure(self.options)

    @callback
    def configure(self, options):
        self.options = options
        self.pause()
        if not self._started:
            return
        if not options.get(CONF_BODY_CHECKS):
            if self.trial or self.results or self._extra:
                self.trial, self.results, self._extra = {}, {}, {}
                self._save()
        elif self.enabled and not self.trial:
            self._begin(earlier=True)
        self._later.clear()
        self._tries.clear()
        self._waits.clear()
        self._failures = 0
        self._watch_the_end()
        self.kick()

    def _begin(self, earlier):
        self.trial = {"started": time.time(), "earlier": earlier}
        self.results = {}
        self._save()

    @callback
    def again(self):
        """Another week, from now: a fresh score, without going back over old recordings."""
        self._begin(earlier=False)
        self._watch_the_end()
        self.kick()

    @callback
    def _watch_the_end(self, _now=None):
        if self._end:
            self._end()
            self._end = None
        if self.enabled and self.trial and not self.trial.get("finished"):
            left = self.trial["started"] + TRIAL_DAYS * 86400 - time.time()
            if left > 0:
                self._end = async_call_later(self.hass, left, self._watch_the_end)
            else:
                self.trial["finished"] = time.time()
                self.pause()
                self._save()
        if self.enabled and self.trial.get("finished"):
            ir.async_create_issue(self.hass, DOMAIN, ISSUE, is_fixable=False, is_persistent=False,
                                  severity=ir.IssueSeverity.WARNING, translation_key=ISSUE)
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE)

    @callback
    def pause(self):
        """Stop work in hand. It is picked up again from the retained events."""
        if self._timer:
            self._timer()
            self._timer = None
        if self._task:
            self._task.cancel()
            self._task = None

    @callback
    def stop(self, _event=None):
        self.pause()
        self._started = False
        if self._end:
            self._end()
            self._end = None

    def _save(self):
        if len(self.results) > MAX_RESULTS:
            newest = sorted(self.results.values(), key=lambda r: r["start"], reverse=True)[:MAX_RESULTS]
            self.results = {row["id"]: row for row in newest}
        self._store.async_delay_save(lambda: {
            "trial": self.trial, "results": list(self.results.values()), "extra": list(self._extra.values())}, 10)

    # ----- choosing what to check ---------------------------------------------------------------
    def _cameras(self):
        rt = self.runtime()
        return {entity.removeprefix("camera.") for entity in self.options.get(CONF_BODY_CAMERAS) or ()
                if pose_replay.binding(self.hass, rt, None, entity)}

    @staticmethod
    def _usable(row):
        return (isinstance(row.get("id"), str) and isinstance(row.get("camera"), str) and row.get("label") == "person"
                and isinstance(row.get("start"), (int, float)) and isinstance(row.get("end"), (int, float)) and row.get("has_clip") is True)

    @callback
    def take(self, event):
        """A finished person event from a chosen camera that isn't one of the security cameras."""
        if (not self.running or not self._usable(event) or event["id"] in self.results
                or f"camera.{event['camera']}" not in (self.options.get(CONF_BODY_CAMERAS) or ())):
            return
        self._extra[event["id"]] = event
        oldest = time.time() - protocol.MAX_EVENT_AGE
        kept = sorted((r for r in self._extra.values() if r["start"] > oldest), key=lambda r: r["start"], reverse=True)
        self._extra = {r["id"]: r for r in kept[:MOST_EXTRA]}
        self._save()
        self.kick()

    def _events(self):
        return {**self._extra, **self.runtime().security_events.items}

    def _pending(self):
        """Finished person events still to look at, newest first, then the earlier recordings."""
        rt = self.runtime()
        if not self.running or rt.speech.guest_mode or not rt.security_events.on(CONF_EVENT_EVIDENCE):
            return []
        events, cameras, oldest = rt.security_events, self._cameras(), time.time() - protocol.MAX_EVENT_AGE + 60
        rows = sorted((r for r in self._events().values() if r["label"] == "person" and r["end"] is not None and r["has_clip"]
                       and r["camera"] in cameras and r["start"] > oldest and events.in_scope(r)),
                      key=lambda r: r["start"], reverse=True)
        started = self.trial["started"]
        fresh = [r for r in rows if r["start"] >= started]
        earlier = [r for r in rows if r["start"] < started][:EARLIER] if self.trial.get("earlier") else []
        return [r for r in (*fresh, *earlier) if r["id"] not in self.results]

    def _ready_at(self, row):
        return max(row["end"] + SETTLE, self._later.get(row["id"], 0))

    @callback
    def kick(self, _now=None):
        """Start on whatever is ready, or wait for the first that will be."""
        if self._timer:
            self._timer()
            self._timer = None
        if self._task or not (rows := self._pending()):
            return
        wait = min(map(self._ready_at, rows)) - time.time()
        if wait > 0:
            self._timer = async_call_later(self.hass, wait + 0.1, self._timed)
            return
        self._task = self.hass.async_create_background_task(self._run(), "sentient body checks", eager_start=False)

    @callback
    def _timed(self, _now):
        self._timer = None
        self.kick()

    async def _run(self):
        me = asyncio.current_task()
        try:
            while row := next((r for r in self._pending() if self._ready_at(r) <= time.time()), None):
                await self._check(row)
                await asyncio.sleep(EARLIER_GAP if row["start"] < self.trial["started"] else GAP)
        finally:
            if self._task is me:
                self._task = None
                self.kick()

    # ----- one event ----------------------------------------------------------------------------
    async def _check(self, row):
        rt, trial, event = self.runtime(), self.trial, row["id"]
        parts = protocol.visit_parts(row["start"], row["end"])
        good, why = [], None
        for number, part in enumerate(parts):
            result = await rt.pose_replay.async_check(rt, f"camera.{row['camera']}", event, row["start"], part)
            if "sha256" in result:
                good.append((number, result))
                continue
            why = result["status"]
            if why == "busy" or result.get("revoked"):
                break
        if self.trial is not trial or not self.running or event not in self._events():
            return  # forgotten, or switched off, while it was being looked at
        if why == "busy" or (why and not good):
            tries = self._waits if why == "busy" else self._tries
            tries[event] += 1
            self._failures += why != "busy"
            if tries[event] < (MOST_WAITS if why == "busy" else MOST_TRIES):
                self._later[event] = time.time() + (RETRY if why == "busy" or self._failures < 3 else FAILED_RETRY)
                return
        else:
            self._failures = 0
        for kept in (self._later, self._tries, self._waits):
            kept.pop(event, None)
        fps = int(self.options.get(protocol.FPS) or 1)
        self._extra.pop(event, None)
        picture = clearest_picture(good)
        self.results[event] = {
            "id": event, "camera": row["camera"], "start": row["start"], "end": row["end"], "at": time.time(),
            "dark": not is_up(self.hass, dt_util.utc_from_timestamp(row["start"])),
            "fps": fps, "parts": len(parts), "checked": len(good),
            **summarise([result for _, result in good], fps), **({"picture": picture} if picture else {}),
            "tracks": [pack(number, result) for number, result in good],
        }
        for older in self._newest()[RECENT:]:
            older.pop("picture", None)
            older.pop("tracks", None)
        self._save()

    def _newest(self):
        return sorted(self.results.values(), key=lambda r: r["start"], reverse=True)

    # ----- showing it ---------------------------------------------------------------------------
    def visit(self, ids):
        """The checks of one visit's events as one line, or None when there are none."""
        if not self.enabled or self.runtime().speech.guest_mode:
            return None
        rows = [self.results[i] for i in ids if i in self.results]
        if not rows:
            return None
        done = [r for r in rows if r["checked"]]
        doing = {}
        for row in done:
            for name, seconds in row["doing"].items():
                doing[name] = max(doing.get(name, 0), seconds)
        reviews = {r.get("review") for r in rows}
        return {"checked": bool(done), "found": sum(r["found"] for r in done), "sampled": sum(r["sampled"] for r in done),
                "body": any(map(body_found, done)), "doing": doing,
                "movement": max(done, key=lambda r: r["found"])["movement"] if done else None,
                "review": reviews.pop() if len(reviews) == 1 else None}

    def review(self, ids, value):
        rows = [self.results[i] for i in ids if i in self.results] if self.enabled else []
        for row in rows:
            row.pop("review", None)
            if value != "clear":
                row["review"] = value
        if rows:
            self._save()
        return bool(rows)

    def report(self):
        """The score so far, for an administrator."""
        if not self.enabled or not self.trial or self.runtime().speech.guest_mode:
            return None
        cameras = {}
        for row in self.results.values():
            if row["checked"]:
                score = cameras.setdefault(row["camera"], {"day": [0, 0], "night": [0, 0]})["night" if row["dark"] else "day"]
                score[0] += body_found(row)
                score[1] += 1
        reviews = Counter(r.get("review") for r in self.results.values())
        allowed = self._cameras()
        chosen = [entity.removeprefix("camera.") for entity in self.options.get(CONF_BODY_CAMERAS) or ()]
        return {"days": TRIAL_DAYS, "finished": bool(self.trial.get("finished")),
                "day": min(TRIAL_DAYS, int((time.time() - self.trial["started"]) // 86400) + 1),
                "cameras": [{"camera": name, **score} for name, score in sorted(cameras.items())],
                "failed": sum(not r["checked"] for r in self.results.values()), "waiting": len(self._pending()),
                "right": reviews["right"], "wrong": reviews["wrong"], "problem": self._failures >= 3,
                "recent": [{"id": r["id"], "camera": r["camera"], "start": r["start"], "dark": r["dark"], "picture": "picture" in r, **self.visit([r["id"]])}
                           for r in self._newest()[:RECENT]],
                "refused": sorted(name for name in chosen if name not in allowed)}

    def pictures(self, ids):
        """The kept pictures of these checks, with the bodies found, while their camera may still be shown."""
        if not self.enabled or self.runtime().speech.guest_mode:
            return {}
        allowed = self._cameras()
        return {i: row["picture"] for i in ids if (row := self.results.get(i)) and "picture" in row and row["camera"] in allowed}

    def track(self, event, part, observed_at):
        """What the check of this very visit found, so playing its clip doesn't need Frigate or the pose app again.

        `part` counts pose_replay.pieces, which are the checked clips unless the visit was too long to check all of."""
        row = self.results.get(event) if self.enabled else None
        if not row or not row.get("tracks"):  # checked before 2.12.0, which kept no landmarks, or no longer one of the latest
            return None
        if dt_util.utc_from_timestamp(row["start"]) != dt_util.parse_datetime(observed_at) or (part is None and row["parts"] > 1):
            return None
        if row["parts"] > 1 and len(pose_replay.pieces(row["start"], row["end"])) != row["parts"]:
            return None
        return next((unpack(track) for track in row["tracks"] if track["part"] == (part or 0)), None)

    def clip(self, event, user):
        """Where to play one checked visit, and for a long one how many seconds in its picture is from."""
        row = self.results.get(event)
        rt = self.runtime()
        if (not self.enabled or not row or rt.speech.guest_mode
                or not (source := pose_replay.binding(self.hass, rt, user, f"camera.{row['camera']}"))):
            return None
        end = row.get("end") or (self._events().get(event) or {}).get("end")
        parts = protocol.visit_parts(row["start"], end) if end else []
        cut = pose_replay.pieces(row["start"], end) if end else []
        shown = min(row.get("picture", {}).get("part", 0), max(0, len(parts) - 1))
        at = (cut[shown][2] if len(cut) == len(parts) else parts[shown][0]) - row["start"] if parts else 0
        return {"camera": f"camera.{row['camera']}", "observed_at": dt_util.utc_from_timestamp(row["start"]).isoformat(),
                "path": f"/api/frigate/notifications/{quote(event, safe='')}/clip.mp4", "long": len(parts) > 1, "at": at,
                "skeleton": bool(end)}

    def forget(self, since, until=None):
        first, last = since.timestamp(), until if until is not None else time.time() + timedelta(days=1).total_seconds()
        gone = [key for key, row in self.results.items() if first <= row["start"] <= last or first <= row["at"] <= last]
        for key in gone:
            del self.results[key]
        self._extra = {key: row for key, row in self._extra.items() if not (row["end"] >= first and row["start"] <= last)}
        self._save()
        return len(gone)
