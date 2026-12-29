"""Somebody hanging about by the car, the bike or the house, at any hour, from what Frigate already follows. No AI.

Frigate breaks one visit into many short events, so none of them says how long somebody has been there. Here the time is
added up over the whole visit: every event in the household's zones on the cameras of one side of the house, with breaks of
up to a minute. Once it reaches the time chosen in Settings the visit is weighed once, by plain rules:

* something Frigate calls a person but that never moves (a post, a coat on a hook) adds no time;
* only the household's zones count, never the ones it hid (the public path);
* a door into the house that opened just before or during the visit, somebody who has just come home, or a face Frigate
  knows, says it is the household or their guest. A gate opening says nothing: anybody can open one. For ten minutes
  after that, whoever is still about on that side is taken to be the same people, unless everyone has gone out.

Otherwise it is one camera security alert, the same as the others. Nothing here says who somebody is. The visits are held in
memory only, and go when the setting is switched off, with Guest mode, and with "Forget recent".
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
import logging
import math
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import CONF_CAMSEC, CONF_CAMSEC_ENTRIES, CONF_CAMSEC_SENSORS
from .live_people import foot
from .numeric import finite_float
from .sightlines import sightlines

CONF_LINGERING = "camera_security_lingering"
CONF_LINGERING_MINUTES = "camera_security_lingering_minutes"
DEFAULT_MINUTES = 2.0

BREAK = 60  # seconds out of sight that still belong to one visit
BLINK = 10  # seconds Frigate may lose somebody for while they are still counted as there
HEARD = 75  # Frigate says something about everybody it follows at least once a minute: after this they have gone
MOVED = 0.06  # how far feet must travel, of the picture's width or height, to be somebody and not something
NEAR = 0.15  # Frigate finding somebody standing still again, this close to where they were last seen
DOOR_BEFORE = 180  # a door that opened this long before a visit began let them out
STILL_US = 600  # after the household was out there, whoever is about on that side is them for this long
MOST = 60  # events held at once on one side
OPEN = {"on", "open", "opening", "closing", "unlocked", "unlocking"}
_LOGGER = logging.getLogger(__name__)


def minutes(options: dict[str, Any]) -> float:
    value = finite_float(options.get(CONF_LINGERING_MINUTES))
    return min(30.0, max(2.0, value)) if value is not None else DEFAULT_MINUTES


class _Seen:
    """One Frigate event: when it was in the household's zones, and how far its feet have been."""

    def __init__(self, camera: str) -> None:
        self.camera = camera
        self.spans: list[list[float | None]] = []  # [from, to]; to is None while they are there
        self.heard = 0.0
        self.first: list[float] | None = None
        self.last: list[float] | None = None
        self._low, self._high = [1.0, 1.0], [0.0, 0.0]
        self.real = False

    def stand(self, at: list[float]) -> None:
        self.first, self.last = self.first or at, at
        self._low = [min(a, b) for a, b in zip(self._low, at, strict=True)]
        self._high = [max(a, b) for a, b in zip(self._high, at, strict=True)]
        if max(b - a for a, b in zip(self._low, self._high, strict=True)) >= MOVED:
            self.real = True

    def times(self, now: float) -> list[tuple[float, float]]:
        until = min(now, self.heard + HEARD)
        return [(a, max(a, until if b is None else b)) for a, b in self.spans if a is not None]


class Lingering:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], runtime: Callable[[], Any]) -> None:
        self.hass, self.options, self._rt = hass, options, runtime
        self._seen: dict[str, dict[str, _Seen]] = {}  # side of the house -> Frigate event id -> what was seen
        self._timers: dict[str, Callable[[], None]] = {}
        self._weighed: dict[str, float] = {}  # side -> when the visit that was weighed was last there
        self._us: dict[str, float] = {}  # side -> when the household was last out there
        self._alerted: dict[str, float] = {}
        self._doors: dict[str, float] = {}  # door -> when it was last known to be open
        self._watch: Callable[[], None] | None = None
        self.recent: list[dict[str, Any]] = []  # what was decided lately, and why

    @property
    def on(self) -> bool:
        return bool(self.options.get(CONF_CAMSEC) and self.options.get(CONF_LINGERING)
                    and not getattr(getattr(self._rt(), "speech", None), "guest_mode", False))

    # ----- set up and cleared ----------------------------------------------------------------
    @callback
    def configure(self, options: dict[str, Any], *, running: bool = True) -> None:
        self.options = options
        self.clear()
        if self._watch:
            self._watch()
            self._watch = None
        doors = [e for e in options.get(CONF_CAMSEC_ENTRIES) or [] if isinstance(e, str)]
        if running and doors and options.get(CONF_CAMSEC) and options.get(CONF_LINGERING):
            self._watch = async_track_state_change_event(self.hass, doors, self._door)

    @callback
    def clear(self) -> None:
        for timer in self._timers.values():
            timer()
        for kept in (self._timers, self._seen, self._weighed, self._us, self._alerted, self._doors, self.recent):
            kept.clear()

    @callback
    def _door(self, event: Event) -> None:
        """Note when each door was last known open. A sensor that was unavailable says nothing by coming back shut."""
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if (new is not None and new.state in OPEN) or (old is not None and old.state in OPEN):
            self._doors[event.data["entity_id"]] = event.time_fired_timestamp

    # ----- what Frigate says -------------------------------------------------------------------
    @callback
    def take(self, data: Any, camera: str, *, zones: set[str], shown: bool, size: tuple[int, int] | None, over: bool) -> None:
        """One message about somebody. *zones*: the household's zones they are in now. *shown*: they are where the household
        wants to hear about people, which on a camera without zones is all of it."""
        if not self.on:
            if self._seen or self._timers:
                self.clear()
            return
        if not isinstance(data, dict) or data.get("label") != "person" or not isinstance(data.get("id"), str):
            return
        entity = f"camera.{camera}"
        if not self._sensors(entity):
            return
        who, now = data["id"], dt_util.utcnow().timestamp()
        # Without a zone the street may be in view, so different people passing must not add up: each stands alone.
        side = next((s for s, rows in self._seen.items() if who in rows), None) or (self._side(entity) if zones else f"{entity}#{who}")
        rows = self._seen.setdefault(side, {})
        row, new = rows.get(who), who not in rows
        gone = over or data.get("false_positive") is True or not shown
        if row is None:
            if gone or len(rows) >= MOST:
                if not rows:
                    del self._seen[side]
                return
            row = rows[who] = _Seen(entity)
        at = finite_float(data.get("end_time") if over else data.get("start_time") if new else data.get("frame_time"))
        if at is None or not now - HEARD <= at <= now:
            at = now
        row.heard = now
        points = [p for p in data.get("path_data") or [] if isinstance(p, (list, tuple))] if isinstance(data.get("path_data"), list) else []
        for found in [foot({"path_data": [p]}, None) for p in points[-40:]] + [foot(data, size)]:
            if found:
                row.stand(found[0])
        if not row.real and new and row.first and self._again(rows, row, now):
            row.real = True
        if gone:
            if row.spans and row.spans[-1][1] is None:
                row.spans[-1][1] = max(row.spans[-1][0], at)
        elif not row.spans or row.spans[-1][1] is not None:
            row.spans.append([max(at, row.spans[-1][1]) if row.spans else at, None])
        self._look(side)

    @staticmethod
    def _again(rows: dict[str, _Seen], row: _Seen, now: float) -> bool:
        """Is this Frigate finding somebody again who had been walking about, and now stands still?"""
        return any(other is not row and other.real and other.camera == row.camera and other.last is not None
                   and math.dist(other.last, row.first) <= NEAR and now - other.heard <= BREAK for other in rows.values())

    # ----- adding it up ------------------------------------------------------------------------
    def _visit(self, side: str, now: float) -> tuple[float, float, float, list[str]] | None:
        """(when it began, when they were last there, seconds there, its cameras, the latest last) for the visit going on or just over."""
        spans = sorted((a, b, row.camera) for row in self._seen.get(side, {}).values() if row.real for a, b in row.times(now))
        merged: list[tuple[float, float, list[str], float]] = []
        for a, b, camera in spans:
            if merged and a - merged[-1][1] <= BREAK:
                start, end, cameras, there = merged[-1]
                there += max(0.0, b - max(a, end)) + (a - end if 0 < a - end <= BLINK else 0.0)
                merged[-1] = (start, max(end, b), [*(c for c in cameras if c != camera), camera], there)
            else:
                merged.append((a, b, [camera], b - a))
        if not merged or now - merged[-1][1] > BREAK:
            return None
        start, end, cameras, there = merged[-1]
        return start, end, there, cameras

    @callback
    def _look(self, side: str) -> None:
        """Weigh the visit if it has lasted long enough, or come back when it would have."""
        if timer := self._timers.pop(side, None):
            timer()
        if not self.on or side not in self._seen:
            return
        now, need = dt_util.utcnow().timestamp(), minutes(self.options) * 60
        rows = self._seen[side]
        visit = self._visit(side, now)
        begun = visit[0] if visit else now
        for who in [k for k, row in rows.items() if (times := row.times(now)) and all(b < min(begun, now - BREAK) for _a, b in times)
                    and not any(b is None and now - row.heard <= HEARD for _a, b in row.spans)]:
            del rows[who]
        if not rows:
            del self._seen[side]
        if visit is None:
            self._weighed.pop(side, None)
            return
        start, end, there, cameras = visit
        if (last := self._weighed.get(side)) is not None:
            if start <= last:  # the visit that was weighed goes on
                if side in self._us:
                    self._us[side] = max(self._us[side], end)
                self._weighed[side] = max(last, end)
                return
            del self._weighed[side]
        if there >= need - 0.5:
            self._weighed[side] = end
            self._decide(side, start, end, there, cameras)
            return
        if any(row.real and row.spans and row.spans[-1][1] is None and now - row.heard < HEARD for row in rows.values()):
            @callback
            def again(_now: datetime) -> None:
                self._timers.pop(side, None)
                self._look(side)

            self._timers[side] = async_call_later(self.hass, max(1.0, need - there), again)

    # ----- one decision for a visit ---------------------------------------------------------------
    def _decide(self, side: str, start: float, end: float, there: float, cameras: list[str]) -> None:
        us = self._household(side, start, cameras)
        camera = cameras[-1]
        sensors = [s for c in reversed(cameras) for s in self._sensors(c)]
        states = {s: self.hass.states.get(s) for s in sensors}
        readable = [s for s in sensors if states[s] is not None and states[s].state not in ("unavailable", "unknown")]
        if us:
            self._us[side] = end
            self._note(start, there, cameras, "household", us)
            return
        self._us.pop(side, None)
        if not readable:  # Frigate has stopped: nobody can say they are still there
            self._note(start, there, cameras, "not alerted", "the camera's person sensor isn't available")
            return
        sensor = next((s for s in readable if states[s].state == "on"), readable[0])
        seen = self.hass.states.get(camera)
        name = (seen.name if seen else None) or camera.removeprefix("camera.").replace("_", " ")
        about = max(2, round(there / 60))
        text = f"Somebody has been hanging about at the {name} camera for about {about} minutes"
        self._alerted[side] = end
        self._note(start, there, cameras, "alerted", "no door into the house had opened, and nobody had just come home")
        self._rt().camsec.lingering(sensor, text)

    def _note(self, start: float, there: float, cameras: list[str], outcome: str, why: str) -> None:
        self.recent = [{"time": dt_util.utc_from_timestamp(start).isoformat(), "seconds": round(there), "cameras": cameras,
                        "outcome": outcome, "why": why}, *self.recent][:20]

    def _household(self, side: str, start: float, cameras: list[str]) -> str | None:
        """What says it's somebody from the house, or their guest; None when nothing does."""
        from .incidents import household_signals

        lines, opened = sightlines(self.options), set()
        gates = {way.sensor for way in lines.ways if way.gate and way.sensor} if lines else set()
        recent: dict[str, str] = {}
        for door in self.options.get(CONF_CAMSEC_ENTRIES) or []:
            state = self.hass.states.get(door)
            stands_open = state is not None and state.state in OPEN and not door.startswith("lock.")
            if stands_open or self._doors.get(door, 0.0) >= start - DOOR_BEFORE:
                opened.add(door)
                if door not in gates and not self._called_gate(door, state):
                    recent[door] = (state.name if state else None) or door
        for door, name in recent.items():
            # a door on the other side of the house explains nothing, where the layout or the cameras' sides say so
            if lines is not None and any(way.sensor == door for way in lines.ways):
                fits = any(lines.explains(door, camera, opened - {door}) for camera in cameras)
            else:
                fits = self._same_side(door, side)
            if fits:
                return f"{name} was open or had just opened"
        now = dt_util.utcnow()
        faces = getattr(getattr(self._rt(), "incidents", None), "faces", None)
        for camera in cameras:
            if signals := household_signals(self.hass, now, faces, source=camera):
                return signals[0]
        away = getattr(self._rt(), "away", None)
        if start - self._us.get(side, -STILL_US) <= STILL_US and not (away is not None and away.everyone_away()):
            return "the household had been out there a few minutes before"
        return None

    @staticmethod
    def _called_gate(door: str, state: Any) -> bool:
        """Without a layout, a gate is known only by its kind or its name."""
        if state is not None and state.attributes.get("device_class") == "gate":
            return True
        words = f"{door.split('.', 1)[-1]} {state.name if state is not None else ''}".casefold().replace("_", " ").split()
        return "gate" in words

    # ----- where ---------------------------------------------------------------------------------
    def _sensors(self, camera: str) -> list[str]:
        from .camsecurity import camera_for

        return [s for s in self.options.get(CONF_CAMSEC_SENSORS) or [] if camera_for(self.hass, s) == camera]

    def _side(self, camera: str) -> str:
        """Cameras on one side of the house share a visit; until the front is set in Settings each stands alone."""
        incidents = getattr(self._rt(), "incidents", None)
        return (incidents._side(camera) if incidents is not None else None) or camera

    def _same_side(self, door: str, side: str) -> bool:
        incidents = getattr(self._rt(), "incidents", None)
        known = incidents._side(door) if incidents is not None else None
        return known is None or side not in ("front", "back") or known == side

    def alerted_lately(self, sensor: str, within: float) -> bool:
        """Has a visit on this sensor's side already been an alert?"""
        from .camsecurity import camera_for

        camera = camera_for(self.hass, sensor)
        when = self._alerted.get(self._side(camera)) if camera else None
        return when is not None and dt_util.utcnow().timestamp() - when <= within

    def describe(self) -> dict[str, Any]:
        return {"on": self.on, "minutes": minutes(self.options), "recent": self.recent[:8]}
