"""Temperature unit: follow Home Assistant, or show and type temperatures in Celsius or Fahrenheit.

2 Dec: Home Assistant was in Fahrenheit while the rabbit pen limits were fixed in Celsius. Settings that are a
temperature stay stored in Celsius whatever is shown, so nothing already saved changes; this module is the one place
that turns them into the chosen unit for the page and what is said, and a sensor's reading into Celsius to compare.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, State

from .const import (
    CONF_ANIMAL_HIGH,
    CONF_ANIMAL_LOW,
    CONF_COMFORT_TEMP,
    CONF_HEATING_NIGHT_TEMP,
    CONF_HOLIDAY_FROST,
    CONF_TEMPERATURE_UNIT,
)

CELSIUS = "°C"
FAHRENHEIT = "°F"
# the settings that are a temperature, stored in Celsius
STORED_IN_CELSIUS = (CONF_ANIMAL_LOW, CONF_ANIMAL_HIGH, CONF_HEATING_NIGHT_TEMP, CONF_COMFORT_TEMP, CONF_HOLIDAY_FROST)


def display_unit(hass: HomeAssistant, options: dict[str, Any]) -> str:
    """°C or °F: the one chosen in Settings, or Home Assistant's own when it is left on following it."""
    chosen = options.get(CONF_TEMPERATURE_UNIT)
    if chosen == "celsius":
        return CELSIUS
    if chosen == "fahrenheit":
        return FAHRENHEIT
    return FAHRENHEIT if hass.config.units.temperature_unit == FAHRENHEIT else CELSIUS


def to_celsius(value: float, unit: str) -> float:
    return (value - 32) * 5 / 9 if unit == FAHRENHEIT else value


def from_celsius(value: float, unit: str) -> float:
    return value * 9 / 5 + 32 if unit == FAHRENHEIT else value


def reading_celsius(hass: HomeAssistant, st: State | None) -> float | None:
    """A temperature sensor's reading in Celsius, whatever unit it reports in (Home Assistant's own when it says none)."""
    if st is None:
        return None
    try:
        value = float(st.state)
    except ValueError:
        return None
    unit = st.attributes.get("unit_of_measurement") or hass.config.units.temperature_unit
    return to_celsius(value, FAHRENHEIT if unit == FAHRENHEIT else CELSIUS)


# ----- Home Assistant's own unit: what thermostats are read and set in ------------------------------------
# Thermostats and sensors speak Home Assistant's unit system, so everything that talks to one works in it. The
# settings stored in Celsius are turned into it at the moment they are used, and the few fixed limits and small
# tolerances written in Celsius come through here.
def ha_unit(hass: HomeAssistant) -> str:
    return FAHRENHEIT if hass.config.units.temperature_unit == FAHRENHEIT else CELSIUS


def to_ha(hass: HomeAssistant, celsius: float) -> float:
    """A temperature written in Celsius, in the unit the thermostats use."""
    return round(from_celsius(celsius, ha_unit(hass)), 1)


def delta_ha(hass: HomeAssistant, celsius: float) -> float:
    """A small difference (half a degree, a degree) in the unit the thermostats use: a Fahrenheit degree is smaller."""
    return celsius * 1.8 if ha_unit(hass) == FAHRENHEIT else celsius
