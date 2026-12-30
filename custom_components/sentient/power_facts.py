"""Exact current electric power readings, not energy totals or estimated consumption."""
from __future__ import annotations

from datetime import timedelta
import re

from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry

from . import room_heating_history as heating
from .entity_names import text_aliases
from .evidence import sensitive_reading
from .numeric import finite_float
from .presence import area_of
from .voice_locale import clean

# A steady power sensor may report on change. Do not call a reading current
# once it is older than five minutes; one older value cannot prove consumption.
MAX_AGE = timedelta(minutes=5)
_POWER_SUFFIX = re.compile(r" (?:power(?: (?:draw|usage|consumption|reading))?|watts?)$")
_GENERIC = {"house", "home", "whole house", "entire house", "whole home", "entire home", "we", "i", "they",
            "it", "this", "that", "here", "room", "electricity", "power", "everything", "outside"}
_NO_SOURCE = "I can't identify one authorised power sensor for that request."
_NO_READING = "I don't have a recent usable power reading for that device."
_UNIT_WATTS = {"W": 1, "kW": 1000, "mW": 0.001}


def _label(value):
    return clean(value).removeprefix("the ") if isinstance(value, str) else ""


def _labels(hass, entry, state=None):
    values = (getattr(state, "name", None), getattr(entry, "name", None), getattr(entry, "original_name", None),
              *text_aliases(hass, entry))
    return {label for value in values if (label := _label(value))}


def _device_labels(device):
    if device is None:
        return set()
    return {label for value in (device.name, device.name_by_user) if (label := _label(value))}


def _area_labels(hass, area_id):
    area = area_registry.async_get(hass).async_get_area(area_id) if area_id else None
    return {label for value in (area.name, *area.aliases) if (label := _label(value))} if area else set()


def _with_area(labels, areas):
    return labels | {f"{area} {name}" for area in areas for name in labels}


def _power_class(entry, state):
    # Include unavailable or deleted-state registered power sensors before
    # filtering access; visible duplicates must not be silently selected.
    return ("power" in (getattr(entry, "device_class", None), getattr(entry, "original_device_class", None))
            or (state is not None and state.attributes.get("device_class") == "power"))


def _source(hass, rt, wanted, readable):
    registry = entity_registry.async_get(hass)
    devices = device_registry.async_get(hass)
    wanted = _label(wanted)
    if not wanted or wanted in _GENERIC:
        return False, None
    # A room/floor label alone cannot establish that one power sensor
    # measures that whole space. Never aggregate or substitute a device
    # coincidentally named the same as a room.
    spaces = (*area_registry.async_get(hass).async_list_areas(), *floor_registry.async_get(hass).async_list_floors())
    if any(wanted in {_label(label) for label in (item.name, *item.aliases)} for item in spaces):
        return False, None
    known = False
    exact, associated = set(), set()
    for entry in registry.entities.values():
        if entry.domain != "sensor":
            continue
        state = hass.states.get(entry.entity_id)
        if not _power_class(entry, state):
            continue
        entity_labels = _labels(hass, entry, state)
        # An entity ID contributes only its complete object name, never a
        # keyword subset. Querying an exact sensor can resolve a multi-outlet
        # device without reading or combining its sibling meters.
        entity_labels.add(_label(entry.entity_id.partition(".")[2]))
        area_id = area_of(hass, entry.entity_id)
        area_labels = _area_labels(hass, area_id)
        entity_labels = _with_area(entity_labels, area_labels)
        device = devices.async_get(entry.device_id) if entry.device_id else None
        device_labels = _with_area(_device_labels(device), _area_labels(hass, device.area_id if device else None) | area_labels)
        entity_matches = wanted in entity_labels
        device_matches = wanted in device_labels
        known |= entity_matches or device_matches
        if entity_matches:
            exact.add(entry.entity_id)
        elif device_matches or wanted in {_POWER_SUFFIX.sub("", label) for label in entity_labels}:
            associated.add(entry.entity_id)
    # A synthetic, unregistered live reading is never authoritative, but an
    # exact duplicate still makes a registered match ambiguous.
    for state in hass.states.async_all("sensor"):
        if registry.async_get(state.entity_id) is not None or state.attributes.get("device_class") != "power":
            continue
        labels = {_label(state.name), _label(state.entity_id.partition(".")[2])}
        if wanted in labels:
            exact.add(state.entity_id)
        elif wanted in {_POWER_SUFFIX.sub("", label) for label in labels}:
            associated.add(state.entity_id)
    # For a named device (not an explicit measurement name) a second meter
    # on that device remains ambiguous, even if one sensor shares its name.
    explicit_sensor = bool(_POWER_SUFFIX.search(wanted))
    candidates = exact if exact and explicit_sensor else exact | associated
    if not candidates and not known:
        # A known appliance without a measuring source must not be mistaken
        # for a power reading. Only inspect other device names on this miss.
        known = any(wanted in _with_area(_device_labels(dev), _area_labels(hass, dev.area_id))
                    for dev in devices.devices.values())
        if not known:
            known = any(_label(st.name) == wanted or _label(st.entity_id.partition(".")[2]) == wanted
                        for st in hass.states.async_all(("sensor", "switch", "light", "fan", "vacuum", "climate", "media_player")))
    if len(candidates) != 1:
        return bool(candidates) or known, None
    entity = next(iter(candidates))
    entry = registry.async_get(entity)
    dev = devices.async_get(entry.device_id) if entry and entry.device_id else None
    if (heating._private_area(rt, area_of(hass, entity)) or (dev and heating._private_area(rt, dev.area_id))
            or any(sensitive_reading(label) for label in (_device_labels(dev) | _labels(hass, entry, hass.states.get(entity))))):
        return True, None
    source = heating._source(hass, entity, "sensor", readable, sensor_class="power")
    return True, hass.states.get(source.entity) if source else None


def answer(hass, rt, name, readable, now):
    """A grounded local answer, or None when it isn't a known device/sensor."""
    matched, state = _source(hass, rt, name, readable)
    if not matched:
        return None
    if state is None:
        return _NO_SOURCE
    if (state.attributes.get("restored") or state.attributes.get("assumed_state")
            or not timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= MAX_AGE):
        return _NO_READING
    unit = state.attributes.get("unit_of_measurement")
    factor = _UNIT_WATTS.get(unit) if isinstance(unit, str) else None
    value = finite_float(state.state)
    watts = finite_float(value * factor) if factor is not None and value is not None else None
    if watts is None or abs(watts) > 1_000_000_000_000:
        return _NO_READING
    if watts < 0:
        return "The power sensor reports a negative reading, so I can't confirm how much is being consumed."
    if 0 < watts < 0.001:
        return "The last reported power was less than 0.001 watts."
    figure = f"{watts:,.3f}".rstrip("0").rstrip(".")
    return f"The last reported power was {figure} {'watt' if figure == '1' else 'watts'}."
