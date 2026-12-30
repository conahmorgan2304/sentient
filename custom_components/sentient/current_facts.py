"""Exact named electrical current readings, not watts, energy or consumption."""
from __future__ import annotations

from datetime import timedelta

from homeassistant.helpers import entity_registry

from .numeric import finite_float
from .reported_device import target
from .power_facts import MAX_AGE

ACCESS = "I can't identify one authorised current sensor for that request."
UNAVAILABLE = "I don't have a recent usable current report for that sensor."
VALUE = "The named sensor last reported electrical current of {a} amperes."
PRIVATE = "I can't share that current reading here."
SIGNED_OUT = "Please sign in to Home Assistant to check that current sensor."
GENERIC = frozenset({"it", "this", "that", "that one", "they", "them", "current", "electrical current", "electric current", "sensor",
                     "here", "room", "this room", "that room", "house", "whole house", "outside", "home"})


def sensor_name(label):
    # "Kettle current" and "Kettle current sensor" are the same candidate
    # spelling. Resolve *all* such matches before filtering on access or data.
    return label.removeprefix("the ").removesuffix(" sensor").strip()


def answer(hass, rt, name, readable, now):
    recognised, state = target(hass, rt, name, readable, domain="sensor", generic=GENERIC,
                               sensor_class="current", name_key=sensor_name)
    if not recognised:
        return None
    if state is None:
        return ACCESS
    entry = entity_registry.async_get(hass).async_get(state.entity_id)
    attrs = state.attributes
    # Require matching physical classification. The name and A unit alone
    # cannot establish a measurement of electrical current.
    classes = {value for value in (attrs.get("device_class"), getattr(entry, "device_class", None),
                                  getattr(entry, "original_device_class", None)) if value}
    if (classes != {"current"} or attrs.get("restored") or attrs.get("assumed_state")
            or not timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= MAX_AGE):
        return UNAVAILABLE
    unit = attrs.get("unit_of_measurement")
    value = finite_float(state.state)
    factor = {"A": 1, "mA": 0.001}.get(unit) if isinstance(unit, str) else None
    amps = finite_float(value * factor) if factor is not None and value is not None else None
    if amps is None or abs(amps) > 1_000_000_000 or 0 < abs(amps) < 0.000001:
        return UNAVAILABLE
    # Preserve the reported sign; no inference about import, export or watts.
    return VALUE.format(a=f"{amps:,.6f}".rstrip("0").rstrip(".") if amps else "0")
