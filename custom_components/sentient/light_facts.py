"""Exact recent brightness settings reported by one authorised HA light."""
from __future__ import annotations

from datetime import timedelta

from homeassistant.components.light.const import COLOR_MODES_BRIGHTNESS, VALID_COLOR_MODES
from .reported_device import target

MAX_AGE = timedelta(minutes=30)
ACCESS = "I can't identify one authorised light for that request."
UNAVAILABLE = "I don't have a recent usable brightness report for that light."
OFF = "The light last reported being off. I can't confirm a current brightness setting."
VALUE = "The light last reported a brightness setting of about {a} per cent."
PRIVATE = "I can't share that brightness reading here."
SIGNED_OUT = "Please sign in to Home Assistant to check that brightness."
GENERIC = frozenset({"it", "this", "that", "that one", "they", "them", "here", "room", "this room",
                     "that room", "house", "home", "whole house", "outside", "light", "lamp", "lights"})


def answer(hass, rt, name, readable, now):
    recognised, state = target(hass, rt, name, readable, domain="light", generic=GENERIC)
    if not recognised:
        return None  # e.g. a display's brightness or an unknown light
    if state is None:
        return ACCESS
    attrs = state.attributes
    stamp = getattr(state, "last_reported", state.last_updated)
    if (state.state not in ("on", "off") or attrs.get("restored") or attrs.get("assumed_state")
            or not timedelta(0) <= now - stamp <= MAX_AGE):
        return UNAVAILABLE
    if state.state == "off":
        return OFF  # retained dimmer values while off do not prove a current brightness
    modes, mode, value = attrs.get("supported_color_modes"), attrs.get("color_mode"), attrs.get("brightness")
    # A bare on/off light is not assumed to be at 100%. HA uses the integer
    # 1..255 brightness scale for lit dimmable lights, not percent or lux.
    if (not isinstance(modes, (list, tuple, set, frozenset)) or not modes
            or not all(isinstance(item, str) and item in VALID_COLOR_MODES and item in COLOR_MODES_BRIGHTNESS for item in modes)
            or not isinstance(mode, str) or mode not in modes
            or type(value) is not int or not 1 <= value <= 255):
        return UNAVAILABLE
    return VALUE.format(a=f"{value * 100 / 255:.1f}".removesuffix(".0"))
