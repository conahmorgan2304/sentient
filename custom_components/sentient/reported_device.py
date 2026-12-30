"""Resolve one exact, authorised physical entity before selecting a current report."""
from __future__ import annotations

from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry

from . import room_heating_history as heating
from .entity_names import text_aliases
from .evidence import sensitive_reading
from .presence import area_of
from .voice_locale import clean


def _label(text):
    return clean(text).removeprefix("the ") if isinstance(text, str) else ""


def _labels(hass, entity, entry, state):
    names = {label for word in (entity.partition(".")[2], getattr(entry, "name", None),
                                getattr(entry, "original_name", None), getattr(state, "name", None),
                                *text_aliases(hass, entry)) if (label := _label(word))}
    area = area_registry.async_get(hass).async_get_area(area_of(hass, entity))
    rooms = {_label(word) for word in (area.name, *area.aliases)} if area else set()
    return names | {f"{room} {name}" for room in rooms for name in names if room and not name.startswith(room + " ")}


def target(hass, rt, name, readable, *, domain, generic, sensor_class="temperature", name_key=None):
    """Resolve all exact matches, including hidden or missing-state entities, before access checks."""
    registry = entity_registry.async_get(hass)
    normalise = name_key or (lambda label: label)
    wanted = normalise(_label(name))
    if wanted in generic:
        return False, None
    candidates = set()
    for entry in registry.entities.values():
        if entry.domain == domain and wanted in {
                normalise(label) for label in _labels(hass, entry.entity_id, entry, hass.states.get(entry.entity_id))}:
            candidates.add(entry.entity_id)
    for state in hass.states.async_all(domain):
        if registry.async_get(state.entity_id) is None and wanted in {
                normalise(label) for label in _labels(hass, state.entity_id, None, state)}:
            candidates.add(state.entity_id)
    if not candidates:
        return False, None
    spaces = (*area_registry.async_get(hass).async_list_areas(), *floor_registry.async_get(hass).async_list_floors())
    if len(candidates) != 1 or any(wanted in {normalise(_label(n)) for n in (item.name, *item.aliases)} for item in spaces):
        return True, None
    entity = next(iter(candidates))
    entry = registry.async_get(entity)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    labels = _labels(hass, entity, entry, hass.states.get(entity))
    if (heating._private_area(rt, area_of(hass, entity))
            or device and heating._private_area(rt, device.area_id)
            or any(sensitive_reading(label) for label in labels | {_label(getattr(device, "name", None)),
                                                                 _label(getattr(device, "name_by_user", None))})):
        return True, None
    source = heating._source(hass, entity, domain, readable, sensor_class=sensor_class)
    return True, hass.states.get(source.entity) if source else None

