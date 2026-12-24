"""Read existing Frigate object-state sensors, with local reviewed calibration."""
from __future__ import annotations

from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from .const import CONF_IGNORE_CAMERAS
from .dashboard import group_revision
from .llm_api import _exposed
from .numeric import finite_float
from .presence import area_of
from .room_heating_history import _private_area
from .spots import outline_of
from .voice_locale import clean

MAX_SOURCES = 12
STATES = {
    "bins": {"out", "in"},
    "gate": {"open", "closed"},
    "enclosure": {"open", "closed"},
    "object": {"present", "absent"},
}
MAX_AGE = 3600
PERIODS = ("day", "night", "unknown")


def _sources(options):
    value = options.get("local_visual_sources")
    return [row for row in value[:MAX_SOURCES] if isinstance(row, dict)] if isinstance(value, list) else []


def _light(hass, observed):
    sun = hass.states.get("sun.sun")
    if sun is None or observed < sun.last_changed:
        return "unknown"
    return {"above_horizon": "day", "below_horizon": "night"}.get(sun.state, "unknown")


def _registered(registry, entity_id, domains, can_read):
    if not isinstance(entity_id, str) or entity_id.split(".", 1)[0] not in domains:
        return None
    entry = registry.async_get(entity_id)
    return entry if (entry and entry.platform == "frigate" and entry.config_entry_id
                     and not entry.hidden_by and not entry.disabled_by and can_read(entity_id)) else None


def _mapping(hass, rt, row, permitted):
    registry = entity_registry.async_get(hass)
    source = _registered(registry, row.get("sensor"), {"sensor"}, permitted)
    camera = _registered(registry, row.get("camera"), {"camera"}, permitted)
    kind = row.get("kind")
    config_entry = hass.config_entries.async_get_entry(source.config_entry_id) if source else None
    if (not source or not camera or config_entry is None or config_entry.domain != "frigate"
            or source.config_entry_id != camera.config_entry_id or not isinstance(kind, str) or kind not in STATES
            or camera.entity_id in (rt.options.get(CONF_IGNORE_CAMERAS) or ())
            or not _exposed(hass, camera.entity_id) or _private_area(rt, area_of(hass, camera.entity_id))
            or _private_area(rt, area_of(hass, source.entity_id))):
        return None
    spot_key = spot_name = outline = None
    if isinstance(row.get("spot"), str) and row["spot"].strip():
        spot_key = rt.spots.find_exact(row["spot"])
        if spot_key is None or (spot := rt.spots.spots[spot_key]).get("camera") != camera.entity_id:
            return None
        outline = outline_of(spot)
        if not outline[0]:
            return None
        spot_name = spot["name"]
    thresholds = {}
    for period in PERIODS:
        number = finite_float(row.get(f"{period}_threshold"))
        thresholds[period] = number if number is not None and 0 <= number <= 1 else 0.75
    age = finite_float(row.get("max_age_seconds"))
    age = int(age) if age is not None and 60 <= age <= MAX_AGE else 900
    revision = group_revision({
        "source": [source.id, source.unique_id], "camera": [camera.id, camera.unique_id],
        "frigate": [config_entry.entry_id, str(getattr(config_entry, "modified_at", ""))],
        "kind": kind, "spot": spot_key, "outline": outline, "thresholds": thresholds, "max_age": age,
    })
    return source, kind, spot_name, revision, thresholds, age


def _result(hass, rt, row, can_read, now):
    binding = _mapping(hass, rt, row, can_read)
    if not binding:
        return None
    source, kind, spot, revision, thresholds, max_age = binding
    state = hass.states.get(source.entity_id)
    light = "unknown"
    value, age = None, None
    confidence = None
    stamp = None
    reason = "source_unavailable"
    if state and not state.attributes.get("restored") and not state.attributes.get("assumed_state"):
        reported = getattr(state, "last_reported", state.last_updated)
        light = _light(hass, reported)
        seconds = (now - reported).total_seconds()
        age = int(seconds) if seconds >= 0 else None
        score = finite_float(state.attributes.get("confidence"))
        if score is not None and 0 <= score <= 1:
            confidence = score
        name = clean(state.state)
        if age is None or age > max_age:
            reason = "stale_report"
        elif name not in STATES[kind]:
            reason = "state_unknown"
        elif confidence is not None and confidence < thresholds[light]:
            reason = "below_threshold"
        else:
            value, stamp = name, reported.isoformat()
            reason = "reported" if confidence is not None else "confidence_unreported"
    observation = (group_revision({"mapping": revision, "time": stamp, "value": value,
                                   "confidence": confidence, "light": light})[:32] if stamp else None)
    key = source.id
    saved = rt.feedback.visual_reviews.get(key, {})
    if saved.get("mapping") != revision:
        saved = {}
    phases = {period: dict(saved.get("counts", {}).get(period, {})) for period in PERIODS}
    return {"id": key, "kind": kind, "spot": spot, "spot_classifier_input_verified": False, "report": value,
            "observation": observation, "observed_at": stamp, "age_seconds": age,
            "confidence": confidence, "status": reason, "light": light, "threshold": thresholds[light],
            "reviews": phases, "reviewed": bool(observation and observation == saved.get("last"))}, revision


def list_states(hass, rt, allowed):
    if not rt.options.get("local_visual_states") or rt.speech.guest_mode:
        return {"enabled": False}
    now = dt_util.utcnow()
    results = {}
    for row in _sources(rt.options):
        if found := _result(hass, rt, row, allowed, now):
            result, _ = found
            results.setdefault(result["id"], result)
    return {"enabled": True, "sources": list(results.values())}


def review(hass, rt, allowed, key, observation, actual):
    if not rt.options.get("local_visual_states") or rt.speech.guest_mode:
        return False
    now = dt_util.utcnow()
    for row in _sources(rt.options):
        found = _result(hass, rt, row, allowed, now)
        if not found:
            continue
        result, revision = found
        if result["id"] != key:
            continue
        if result["observation"] != observation or result["reviewed"] or actual not in STATES[result["kind"]]:
            return False
        counts = result["reviews"]
        period = result["light"]
        verdict = "matched" if actual == result["report"] else "corrected"
        counts[period][verdict] = min(10000, counts[period].get(verdict, 0) + 1)
        saved = rt.feedback.visual_reviews
        if len(saved) >= MAX_SOURCES and key not in saved:
            saved.pop(next(iter(saved)))
        saved[key] = {"mapping": revision, "last": observation, "counts": counts}
        rt.feedback._save()
        return True
    return False
