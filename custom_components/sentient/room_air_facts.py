"""Exact recent reported CO2 and PM2.5 for a named area, not air/health advice."""
from __future__ import annotations

from datetime import timedelta
import re

from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry

from . import air, room_heating_history as heating
from .entity_names import text_aliases
from .evidence import sensitive_reading
from .numeric import finite_float
from .presence import area_of
from .voice_locale import clean

MAX_AGE = timedelta(minutes=10)
_CLASSES = {"co2": "carbon_dioxide", "pm25": "pm25"}
_UNITS = {"co2": {"ppm"}, "pm25": {"μg/m³", "µg/m³"}}
_ESTIMATE_NAMES = re.compile(r"\b(?:e ?co2|(?:co2|carbon dioxide) equivalent|equivalent (?:co2|carbon dioxide)|"
                             r"estimated (?:co2|carbon dioxide)|(?:co2|carbon dioxide) estimate)\b")
_VOC_UNITS = {"ppb", "μg/m³", "µg/m³"}
_AMBIGUOUS_ROOM = "I can't identify one authorised room for that request."
_UNAVAILABLE = {"co2": "I don't have a recent usable carbon dioxide reading for that room.",
                "pm25": "I don't have a recent usable PM2.5 reading for that room."}
_PROXY = "That sensor may be estimating carbon dioxide from another air reading. I can't confirm a direct carbon dioxide measurement."


def _label(value):
    return clean(value).removeprefix("the ") if isinstance(value, str) else ""


def _known_room(hass, name):
    spaces = (*area_registry.async_get(hass).async_list_areas(), *floor_registry.async_get(hass).async_list_floors())
    return any(name in {_label(label) for label in (item.name, *item.aliases)} for item in spaces)


def _class_matches(entry, state, kind):
    return (kind in (getattr(entry, "device_class", None), getattr(entry, "original_device_class", None))
            or (state is not None and state.attributes.get("device_class") == kind))


def _recent_source(hass, rt, entity, kind, readable, now):
    if heating._private_area(rt, area_of(hass, entity)):
        return None
    entry = entity_registry.async_get(hass).async_get(entity)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    state = hass.states.get(entity)
    labels = (entity, getattr(state, "name", None), getattr(entry, "name", None),
              getattr(entry, "original_name", None), getattr(device, "name", None),
              getattr(device, "name_by_user", None), *text_aliases(hass, entry))
    if (device and heating._private_area(rt, device.area_id)) or any(
        sensitive_reading(_label(label)) for label in labels if isinstance(label, str)
    ):
        return None
    source = heating._source(hass, entity, "sensor", readable, sensor_class=kind)
    state = hass.states.get(source.entity) if source else None
    if (state is None or state.attributes.get("restored") or state.attributes.get("assumed_state")
            or not timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= MAX_AGE):
        return None
    return state


def _room_source(hass, rt, area, kind, readable, now):
    """One reading from the configured scope, not the one remaining after hiding others."""
    selected = rt.options.get(air.CONF_AIR_SENSORS, ())
    if selected is None:
        selected = ()
    if not isinstance(selected, (list, tuple)) or not all(isinstance(entity, str) for entity in selected):
        return None
    registry = entity_registry.async_get(hass)
    if selected and any(registry.async_get(entity) is None for entity in selected):
        return None  # cannot resolve the selected scope after a removed entity
    entities = selected or [entry.entity_id for entry in registry.entities.values() if entry.domain == "sensor"]
    candidates = {entity for entity in entities if entity.startswith("sensor.") and area_of(hass, entity) == area.id
                  and _class_matches(registry.async_get(entity), hass.states.get(entity), _CLASSES[kind])}
    # A configured sensor whose state or registry entry is now missing is not
    # permission to switch to an unselected source.
    if len(candidates) != 1:
        return None
    return _recent_source(hass, rt, next(iter(candidates)), _CLASSES[kind], readable, now)


def _maybe_proxy(hass, rt, state, value, readable, now):
    """Explicit estimate metadata or a fresh, authorised same-device VOC clue.

    The air coach already recognises a common eCO2/fumes offset. A single
    matching pair is not proof of the sensor's technology, so withhold the
    CO2 concentration rather than assert that it measures the actual gas.
    """
    registry = entity_registry.async_get(hass)
    entry = registry.async_get(state.entity_id)
    labels = (state.entity_id, state.name, getattr(entry, "name", None), getattr(entry, "original_name", None),
              *text_aliases(hass, entry))
    if any(_ESTIMATE_NAMES.search(_label(label)) for label in labels) or any(
        state.attributes.get(key) is True for key in ("estimated", "is_estimated", "equivalent_co2")
    ):
        return True
    if entry is None or not entry.device_id:
        return False
    for other in entity_registry.async_entries_for_device(registry, entry.device_id):
        if other.entity_id == state.entity_id:
            continue
        # Access is checked before reading sibling measurements. A hidden
        # VOC source never contributes a value or derived inference.
        for voc_kind in air.FUMES:
            if not _class_matches(other, hass.states.get(other.entity_id), voc_kind):
                continue
            sibling = _recent_source(hass, rt, other.entity_id, voc_kind, readable, now)
            if sibling is None:
                continue
            unit = sibling.attributes.get("unit_of_measurement")
            if not isinstance(unit, str) or unit not in _VOC_UNITS:
                continue
            fumes = finite_float(sibling.state)
            if air.fumes_match_values(value, fumes) is True:
                return True
    return False


def _figure(value):
    if 0 < value < 0.01:
        return "less than 0.01"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _answer_kind(hass, rt, area, kind, readable, now):
    state = _room_source(hass, rt, area, kind, readable, now)
    if state is None:
        return _UNAVAILABLE[kind]
    unit = state.attributes.get("unit_of_measurement")
    value = finite_float(state.state)
    if (not isinstance(unit, str) or unit not in _UNITS[kind] or value is None or value < 0
            or value > (1_000_000 if kind == "co2" else 1_000_000_000)):
        return _UNAVAILABLE[kind]
    if kind == "co2":
        if _maybe_proxy(hass, rt, state, value, readable, now):
            return _PROXY
        # A correctly classified sensor can still expose eCO2 in ppm.
        # Describe what HA reports; don't promise direct sensing technology.
        return (f"The sensor last reported carbon dioxide at {_figure(value)} parts per million. "
                "I can't verify whether it measures carbon dioxide directly.")
    return f"The sensor last reported PM2.5 at {_figure(value)} micrograms per cubic metre."


def answer(hass, rt, room, measure, readable, now):
    room = _label(room)
    area = heating._named_area(hass, room)
    if area is None:
        return _AMBIGUOUS_ROOM if _known_room(hass, room) else None
    if heating._private_area(rt, area.id):
        return _AMBIGUOUS_ROOM
    kinds = ("co2", "pm25") if measure == "both" else (measure,)
    return " ".join(_answer_kind(hass, rt, area, kind, readable, now) for kind in kinds)
