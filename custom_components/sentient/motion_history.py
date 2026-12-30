"""Read one authorised motion sensor's latest verified Recorder transition."""
from __future__ import annotations

from types import SimpleNamespace

from homeassistant.helpers import device_registry, entity_registry
from homeassistant.util import dt as dt_util

from . import door_history as history, room_heating_history as heating
from .entity_names import text_aliases
from .evidence import sensitive_reading, visible_for_monitoring
from .presence import area_of
from .voice_locale import clean

ACCESS = "I can't identify one authorised motion sensor for that request."
NO_RECORD = "I can't verify a recorded change to motion detected in the available history, up to seven days."
PRIVATE = "Motion history stays private in guest mode and private rooms."


def _label(value):
    return clean(value).removeprefix("the ") if isinstance(value, str) else ""


def _class(entry, state):
    return "motion" in (entry.device_class, entry.original_device_class,
                        state.attributes.get("device_class") if state else None)


def _labels(hass, entry, state):
    return (entry.entity_id, entry.name, entry.original_name,
            state.name if state else None, *text_aliases(hass, entry))


def _target(hass, rt, name, scope, readable):
    registry = entity_registry.async_get(hass)
    room = heating._named_area(hass, name, label_key=_label) if scope == "room" else None
    if scope == "room" and (room is None or heating._private_area(rt, room.id)):
        return None
    matches = []
    for entry in registry.entities.values():
        state = hass.states.get(entry.entity_id)
        if scope == "room":
            if entry.domain != "binary_sensor" or area_of(hass, entry.entity_id) != room.id or not _class(entry, state):
                continue
        elif name not in {_label(label) for label in _labels(hass, entry, state)}:
            continue
        matches.append(entry)
    # An unregistered competing sensor can never become the selected source,
    # but its matching name must not silently resolve to an unrelated sensor.
    if scope == "sensor" and any(
        registry.async_get(state.entity_id) is None and name in {_label(state.name), _label(state.entity_id)}
        for state in hass.states.async_all()
    ):
        return None
    # Ambiguity is resolved before exposure, hidden status or availability.
    if len(matches) != 1:
        return None
    entry = matches[0]
    state = hass.states.get(entry.entity_id)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry.device_id else None
    labels = (*_labels(hass, entry, state), getattr(device, "name", None), getattr(device, "name_by_user", None))
    from .llm_api import _exposed
    if (state is None or state.domain != "binary_sensor" or state.attributes.get("device_class") != "motion"
            or entry.disabled_by or entry.hidden_by or entry.platform in history.WRAPPERS
            or any(state.attributes.get(k) for k in ("entity_id", "group_members", "is_group", "assumed_state"))
            or any(sensitive_reading(_label(label)) for label in labels)
            or heating._private_area(rt, area_of(hass, entry.entity_id))
            or device and heating._private_area(rt, device.area_id)
            or not readable(entry.entity_id) or not _exposed(hass, entry.entity_id)
            or not visible_for_monitoring(state, True)):
        return None
    binding = (entry.id, entry.unique_id, entry.platform, entry.config_entry_id, entry.device_id,
               entry.created_at, area_of(hass, entry.entity_id))
    return state, binding, entry.created_at


async def answer(hass, rt, name, scope, readable, now, context, allowed):
    """No model calls, polling, occupancy inference or writes. Revalidate on return."""
    if not allowed():
        return PRIVATE
    target = _target(hass, rt, name, scope, readable)
    if not target:
        return ACCESS
    state, binding, registered = target
    entity = state.entity_id
    recorder = history.active_recorder(hass, entity)
    if recorder is None:
        return NO_RECORD
    run = recorder.recorder_runs_manager.recording_start
    start = max(now - history.LOOKBACK, run, registered)
    if start >= now:
        return NO_RECORD
    rows = await history.read_contact_history(hass, recorder, entity, start, now)
    from .llm_api import _entity_read_permission
    readable = await _entity_read_permission(hass, context)
    if not allowed():
        return PRIVATE
    current = _target(hass, rt, name, scope, readable)
    if current is None or current[0].entity_id != entity or current[1] != binding:
        return ACCESS
    if (rows is None or history.active_recorder(hass, entity) is not recorder
            or run != recorder.recorder_runs_manager.recording_start):
        return NO_RECORD
    # Exclude prior bindings and restart baselines. No unavailable -> on
    # recovery, attribute-only update or repeated on is a motion onset.
    if len(rows) > history.MAX_ROWS:
        return NO_RECORD  # truncated oldest-first rows cannot establish the latest transition
    # Recorder strips ATTR_RESTORED on disk. Reject it where available, but
    # speak only of recorded sensor changes, never verified physical motion.
    # A historical classification change must break the adjacency chain.
    rows = [row if row.attributes.get("device_class") == "motion" else
            SimpleNamespace(state="unknown", last_changed=row.last_changed, attributes={})
            for row in rows if row.last_changed.tzinfo is None or row.last_changed >= start]
    changes, gaps, _ = history.transitions(rows, start, now, current[0], outside_run=run > now - history.LOOKBACK)
    latest = next((at for at, value in reversed(changes) if value == "on"), None)
    if latest is None:
        return NO_RECORD
    local = dt_util.as_local(latest)
    day = "today" if local.date() == dt_util.as_local(now).date() else local.strftime("on %d %B")
    said = f"The latest recorded change to motion detected was {day} at {local:%H:%M:%S} {local:%Z}."
    return f"{said} The available record is incomplete." if gaps else said
