"""An explicitly named humidity sensor, not an alternative room sensor."""
from __future__ import annotations

from datetime import timedelta

from homeassistant.helpers import entity_registry

from .numeric import percentage
from .reported_device import target
from .room_heating_history import WARMING_STALE

ACCESS = "I can't identify one authorised humidity sensor for that request."
UNAVAILABLE = "I don't have a recent usable humidity report for that sensor."
VALUE = "The named sensor last reported relative humidity of {a} per cent."
PRIVATE = "I can't share that humidity reading here."
SIGNED_OUT = "Please sign in to Home Assistant to check that humidity sensor."
GENERIC = frozenset({"it", "this", "that", "that one", "they", "them", "humidity", "relative humidity", "sensor",
                     "here", "room", "this room", "that room", "house", "whole house", "outside", "home"})


def sensor_name(label):
    # "Pantry humidity" and "Pantry humidity sensor" are the same candidate
    # spelling. Resolve *all* such matches before filtering on access or data.
    return label.removeprefix("the ").removesuffix(" sensor").strip()


def answer(hass, rt, name, readable, now):
    recognised, state = target(hass, rt, name, readable, domain="sensor", generic=GENERIC,
                               sensor_class="humidity", name_key=sensor_name)
    if not recognised:
        return None
    if state is None:
        return ACCESS
    entry = entity_registry.async_get(hass).async_get(state.entity_id)
    attrs = state.attributes
    # An override that contradicts the original sensor classification doesn't
    # establish relative humidity, even if its live unit happens to be "%".
    classes = {value for value in (attrs.get("device_class"), getattr(entry, "device_class", None),
                                  getattr(entry, "original_device_class", None)) if value}
    if (classes != {"humidity"} or attrs.get("restored") or attrs.get("assumed_state")
            or not timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= WARMING_STALE):
        return UNAVAILABLE
    value = percentage(state.state, attrs.get("unit_of_measurement"))
    if value is None:
        return UNAVAILABLE
    return VALUE.format(a=f"{value:.1f}".removesuffix(".0"))
