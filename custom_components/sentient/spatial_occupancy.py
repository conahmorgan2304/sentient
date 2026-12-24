"""Current room-level signals from explicitly selected indoor sensors."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from homeassistant.helpers import area_registry, entity_registry, floor_registry
from homeassistant.util import dt as dt_util

from .const import CONF_DASHBOARD_HOUSE_PLAN, CONF_OUTDOOR_AREAS
from .dashboard import clean_plan
from .door_history import WRAPPERS
from .presence import PRESENCE_CLASSES, area_of
from .room_heating_history import _private_area

LIMIT = 48
AGE = {"motion": timedelta(seconds=120), "presence": timedelta(minutes=5), "occupancy": timedelta(minutes=5)}
# Only current physical room sensors. Tracker and classifier identities do
# not become anonymous evidence just by removing a name from their result.
EXCLUDED = {"frigate", "person", "bermuda", "mobile_app", "bluetooth_tracker", "icloud", *WRAPPERS}


def _layout(hass, options):
    areas = area_registry.async_get(hass)
    floors = floor_registry.async_get(hass)
    mapped = defaultdict(set)
    if plan := options.get(CONF_DASHBOARD_HOUSE_PLAN):
        try:
            clean = clean_plan(plan)
        except (ValueError, TypeError, KeyError):
            clean = {}
        for room in clean.get("rooms", ()):
            if room.get("area") and not room.get("of") and not room.get("out"):
                mapped[room["area"]].add(clean["floors"][room["f"]]["name"])
    outdoor = set(options.get(CONF_OUTDOOR_AREAS) or ())
    result = {}
    for area in areas.async_list_areas():
        if area.id in outdoor:
            continue
        floor = floors.async_get_floor(area.floor_id) if area.floor_id else None
        plan_floor = mapped[area.id]
        # A known ambiguous mapping does not pick a convenient floor.
        label = next(iter(plan_floor)) if len(plan_floor) == 1 else floor.name if not plan_floor and floor else None
        result[area.id] = (area.name, label)
    return result


def _source_status(state, kind, now):
    if state is None or state.state not in ("on", "off") or state.attributes.get("restored") or state.attributes.get("assumed_state"):
        return {"kind": kind, "status": "unavailable", "age_seconds": None}
    age = now - getattr(state, "last_reported", state.last_updated)
    status = ("stale" if age < timedelta(0) or age > AGE[kind] else
              "positive" if state.state == "on" else "quiet")
    return {"kind": kind, "status": status, "age_seconds": round(age.total_seconds()) if age >= timedelta(0) else None}


def snapshot(hass, rt, can_read, *, area_id=None):
    if not rt.options.get("spatial_occupancy") or rt.speech.guest_mode:
        return {"enabled": False}
    areas = _layout(hass, rt.options)
    selected = rt.options.get("spatial_occupancy_sensors")
    if not isinstance(selected, (list, tuple)):
        selected = ()
    registry = entity_registry.async_get(hass)
    speakers = {entry.device_id for entry in registry.entities.values()
                if entry.device_id and entry.domain in ("assist_satellite", "media_player")}
    evidence = defaultdict(dict)
    now = dt_util.utcnow()
    for entity in dict.fromkeys(e for e in selected[:LIMIT] if isinstance(e, str) and e.startswith("binary_sensor.")):
        entry = registry.async_get(entity)
        state = hass.states.get(entity)
        kind = state.attributes.get("device_class") if state else None
        kind = kind or (entry.device_class or entry.original_device_class if entry else None)
        if (entry is None or entry.hidden_by or entry.disabled_by or entry.platform in EXCLUDED
                or entry.device_id in speakers or not can_read(entity) or kind not in PRESENCE_CLASSES):
            continue
        if state and any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group")):
            continue
        area = area_of(hass, entity)
        if area not in areas or (area_id and area != area_id) or _private_area(rt, area):
            continue
        device = entry.device_id or "unlinked"
        observed = _source_status(state, kind, now)
        current = evidence[area].get(device)
        rank = {"positive": 0, "quiet": 1, "stale": 2, "unavailable": 3}
        if current is None or rank[observed["status"]] < rank[current["status"]]:
            evidence[area][device] = observed

    rows = []
    for area, (name, floor) in areas.items():
        if (area_id and area != area_id) or _private_area(rt, area):
            continue
        sources = list(evidence[area].values())
        positive = sum(source["status"] == "positive" for source in sources)
        fresh = sum(source["status"] in ("positive", "quiet") for source in sources)
        rows.append({"area": area, "room": name, "floor": floor,
                     "status": "activity" if positive else "unknown",
                     "confidence": "corroborated" if positive > 1 else "single_source" if positive else "unknown",
                     "fresh_sources": fresh, "permitted_sources": len(sources), "sources": sources})
        if len(rows) == LIMIT:
            break
    return {"enabled": True, "at": now.isoformat(), "rooms": rows}
