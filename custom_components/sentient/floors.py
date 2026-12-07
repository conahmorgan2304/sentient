"""Anyone upstairs? Rooms rolled up to Home Assistant floors and the whole house, from presence sensors.

Optional (Settings → Quiet & rooms: "Anyone upstairs? by voice", off by default). Read-only: it reads the motion,
occupancy and presence sensors Sentient already follows for rooms, and the floors and areas set in Home Assistant.

* A floor counts as occupied while any of its sensors shows someone, and for a hold time after the last one
  clears (one setting, 5 minutes by default), so a sensor flicking off and on doesn't make a floor look empty.
* "Since when" comes from the sensors themselves: when the current run of movement began (at least the motion
  window, if it began before that), or, for an empty floor or house, when the last movement ended.
* Outdoor areas never count as the house. Sensors that aren't reporting are named and never count either way.
* Motion sensors only see movement: someone sitting still can look like nobody. The answer says so.
Nothing is stored and no model is asked.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Callable

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_MOTION_WINDOW, CONF_OUTDOOR_AREAS, DEFAULT_MOTION_WINDOW
from .presence import ActivityTracker, area_of

CONF_FLOOR_PRESENCE = "floor_presence"
CONF_FLOOR_HOLD = "floor_hold_minutes"
DEFAULT_FLOOR_HOLD = 5
UP_WORDS = ("upstairs", "up stairs", "first floor", "top floor")
DOWN_WORDS = ("downstairs", "down stairs", "ground floor", "bottom floor")
STILL = "Motion sensors only see movement: someone keeping still can look like nobody."


def _hold(options: dict[str, Any]) -> timedelta:
    try:
        return timedelta(minutes=max(0.0, min(60.0, float(options.get(CONF_FLOOR_HOLD, DEFAULT_FLOOR_HOLD)))))
    except (TypeError, ValueError):
        return timedelta(minutes=DEFAULT_FLOOR_HOLD)


def _ago(now: datetime, when: datetime | None) -> int | None:
    return None if when is None else max(0, round((now - when).total_seconds() / 60))


def _run_start(intervals: list[list[datetime | None]], hold: timedelta, now: datetime) -> datetime | None:
    """When the current run of movement began: intervals joined across gaps no longer than the hold time."""
    spans = sorted((s, e or now) for s, e in intervals if s is not None)
    if not spans:
        return None
    start, end = spans[-1]
    for s, e in reversed(spans[:-1]):
        if start - e <= hold:
            start = min(start, s)
        else:
            break
    return start if now - end <= hold else None


def resolve_floors(hass: HomeAssistant, asked: str) -> list[Any] | None:
    """Floors meant by a name, an alias, "upstairs" or "downstairs". None: nothing matches."""
    from homeassistant.helpers import floor_registry as fr

    floors = list(fr.async_get(hass).async_list_floors())
    words = asked.strip().lower()
    if not words:
        return floors
    for f in floors:
        if words in {f.name.lower(), *(a.lower() for a in f.aliases or ())}:
            return [f]
    levelled = [f for f in floors if f.level is not None]
    if any(w in words for w in UP_WORDS) and levelled:
        ground = min(0, min(f.level for f in levelled))
        return [f for f in levelled if f.level > ground] or None
    if any(w in words for w in DOWN_WORDS) and levelled:
        lowest = min(f.level for f in levelled if f.level >= 0) if any(f.level >= 0 for f in levelled) else None
        return [f for f in levelled if f.level == lowest] or None
    return [f for f in floors if words in f.name.lower()] or None


def presence_by_floor(hass: HomeAssistant, tracker: Any, options: dict[str, Any],
                      readable: Callable[[str], bool], asked: str = "", now: datetime | None = None) -> dict[str, Any]:
    from homeassistant.helpers import area_registry as ar, floor_registry as fr

    now = now or dt_util.utcnow()
    hold = _hold(options)
    window = timedelta(minutes=max(1.0, float(options.get(CONF_MOTION_WINDOW, DEFAULT_MOTION_WINDOW))))
    if not list(fr.async_get(hass).async_list_floors()):
        return {"error": "No floors are set up in Home Assistant (Settings, Areas, labels & zones). "
                         "Ask about a room instead."}
    wanted = resolve_floors(hass, asked)
    if wanted is None:
        names = [f.name for f in fr.async_get(hass).async_list_floors()]
        return {"error": f"I can't find a floor called '{asked}'. The floors are: {', '.join(names)}."}
    areas = ar.async_get(hass)
    outdoor = set(options.get(CONF_OUTDOOR_AREAS) or [])
    intervals = getattr(tracker, "_intervals", {}) or {}
    per_floor: dict[str | None, dict[str, Any]] = {}
    for state in hass.states.async_all("binary_sensor"):
        if not ActivityTracker.is_presence(state) or not readable(state.entity_id):
            continue
        area_id = area_of(hass, state.entity_id)
        area = areas.async_get_area(area_id) if area_id else None
        if area is None or area_id in outdoor:
            continue
        row = per_floor.setdefault(area.floor_id, {"now": [], "held": [], "ended": None, "starts": [],
                                                   "not_reporting": [], "areas": set(), "sensors": 0})
        if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            row["not_reporting"].append(state.name)
            continue
        row["sensors"] += 1
        runs = intervals.get(state.entity_id) or ([[state.last_changed, None]] if state.state == STATE_ON else [])
        if state.state == STATE_ON:
            row["now"].append(state.name)
            row["areas"].add(area.name)
            row["starts"].append(_run_start(runs, hold, now) or state.last_changed)
            continue
        # when movement last ended: what Sentient saw, else the sensor's own last change, which a restart can make
        # later than the real one (so "at least" that long ago), and which never counts towards the hold
        seen = runs[-1][1] if runs and runs[-1][1] is not None else None
        ended, guessed = (seen, False) if seen is not None else (state.last_changed, True)
        if row["ended"] is None or ended > row["ended"][0]:
            row["ended"] = (ended, guessed)
        if seen is not None and now - seen <= hold:
            row["held"].append(state.name)
            row["areas"].add(area.name)
            if (start := _run_start(runs, hold, now)) is not None:
                row["starts"].append(start)

    def describe(rows: list[dict[str, Any]]) -> dict[str, Any]:
        moving = [n for r in rows for n in r["now"]]
        held = [n for r in rows for n in r["held"]]
        out: dict[str, Any] = {"someone": bool(moving or held), "sensors_reporting": sum(r["sensors"] for r in rows)}
        if moving or held:
            out["rooms"] = sorted({a for r in rows for a in r["areas"]})
            out["how"] = "movement now" if moving else f"movement in the last {round(hold.total_seconds() / 60)} min"
            starts = [s for r in rows for s in r["starts"] if s is not None]
            if starts:
                start = min(starts)
                out["for_minutes"] = _ago(now, start)
                if now - start >= window:
                    out["for_at_least"] = True  # began before the motion window Sentient keeps
        else:
            ended = max((r["ended"] for r in rows if r["ended"] is not None), default=None)
            if ended is not None:
                out["last_movement_minutes_ago"] = _ago(now, ended[0])
                if ended[1]:
                    out["last_movement_at_least"] = True  # from the sensor's last change: could be a restart
        if missing := sorted({n for r in rows for n in r["not_reporting"]}):
            out["not_reporting"] = missing
        if not out["sensors_reporting"]:
            out["someone"] = None
            out["note"] = "No presence sensor on it is reporting, so I can't tell."
        return out

    floors = []
    for f in sorted(wanted, key=lambda f: (f.level is None, f.level or 0, f.name)):
        row = per_floor.get(f.floor_id)
        floors.append({"floor": f.name, **(describe([row]) if row else
                                           {"someone": None, "note": "No presence sensors on this floor."})})
    house = describe(list(per_floor.values())) if per_floor else {"someone": None,
                                                                   "note": "No presence sensors in the house."}
    return {"floors": floors, "house": house, "caveat": STILL,
            "hold_minutes": round(hold.total_seconds() / 60)}
