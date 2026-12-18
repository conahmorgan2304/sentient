"""2 Dec: Home Assistant was set to Fahrenheit but the rabbit pen limits were fixed in Celsius, so a 60° hutch looked
"too hot" against a limit of 27. One Temperature unit setting (follow Home Assistant, Celsius or Fahrenheit) now
decides how the limits are shown and typed and how readings are said; they stay stored in Celsius."""

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.temperature import display_unit, from_celsius, to_celsius

OPTIONS = {"persona": "Nova", "speakers": [], "quiet_start": "00:00:00", "quiet_end": "00:00:00",
           "animal_sensors": ["sensor.hutch_temperature"]}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _hutch(hass: HomeAssistant, value: str, unit: str) -> None:
    hass.states.async_set("sensor.hutch_temperature", value,
                          {"unit_of_measurement": unit, "device_class": "temperature", "friendly_name": "Hutch temperature"})


def test_conversion_both_ways() -> None:
    assert to_celsius(32, "°F") == 0 and round(to_celsius(60, "°F"), 1) == 15.6 and to_celsius(7, "°C") == 7
    assert from_celsius(0, "°F") == 32 and from_celsius(27, "°C") == 27


async def test_the_unit_follows_home_assistant_unless_chosen(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    assert display_unit(hass, {}) == "°F"
    assert display_unit(hass, {"temperature_unit": "auto"}) == "°F"
    assert display_unit(hass, {"temperature_unit": "celsius"}) == "°C"
    hass.config.units = METRIC_SYSTEM
    assert display_unit(hass, {}) == "°C"
    assert display_unit(hass, {"temperature_unit": "fahrenheit"}) == "°F"


async def test_a_mild_fahrenheit_hutch_is_not_too_hot(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    _hutch(hass, "60", "°F")  # 15.6°C: fine; against the old raw limit of 27 it was "too hot"
    entry = await _setup(hass)
    animals = entry.runtime_data.animals
    await animals.async_start()
    assert animals.out_of_range() == []
    assert animals.readings() == ["the hutch 60°"]


async def test_a_cold_fahrenheit_hutch_is_too_cold_and_said_in_fahrenheit(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    _hutch(hass, "35", "°F")  # 1.7°C: under the 3°C default
    entry = await _setup(hass)
    animals = entry.runtime_data.animals
    await animals.async_start()
    assert animals.out_of_range() == ["the hutch 35° (too cold)"]


async def test_a_celsius_sensor_is_said_in_fahrenheit_when_chosen(hass: HomeAssistant) -> None:
    _hutch(hass, "1", "°C")
    entry = await _setup(hass, temperature_unit="fahrenheit")
    animals = entry.runtime_data.animals
    await animals.async_start()
    assert animals.out_of_range() == ["the hutch 34° (too cold)"]  # 1°C is 33.8°F


async def test_the_limits_are_shown_and_saved_in_the_chosen_unit_but_stored_in_celsius(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await _setup(hass, temperature_unit="fahrenheit", animal_low=3, animal_high=27)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    res = (await ws.receive_json())["result"]
    animals = next(g for g in res["groups"] if g["id"] == "animals")
    low = next(f for f in animals["schema"] if f["name"] == "animal_low")
    assert low["selector"]["number"]["unit_of_measurement"] == "°F"
    assert (low["selector"]["number"]["min"], low["selector"]["number"]["max"]) == (14, 68)  # -10..20°C
    assert res["data"]["animal_low"] == 37.4 and res["data"]["animal_high"] == 80.6  # 3°C and 27°C

    await ws.send_json({"id": 2, "type": "sentient/settings/save", "group": "animals",
                        "data": {"animal_low": 32, "animal_high": 86}})
    saved = await ws.receive_json()
    assert saved["success"]
    await hass.async_block_till_done()
    assert entry.options["animal_low"] == 0 and entry.options["animal_high"] == 30  # stored in Celsius
    assert saved["result"]["data"]["animal_low"] == 32  # and handed back in Fahrenheit


async def test_changing_the_unit_in_the_same_save_converts_what_was_on_screen(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await _setup(hass, animal_low=3, animal_high=27)  # Celsius shown
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings/save", "group": "animals",
                        "data": {"temperature_unit": "fahrenheit", "animal_low": 3, "animal_high": 27}})
    reply = await ws.receive_json()
    assert reply["success"]
    settings = reply["result"]
    assert settings["temperature_unit"] == "°F"
    assert settings["night_temperature_range"] == "41–82.4°F"
    night = next(f for f in settings["temperature_fields"] if f["name"] == "heating_night_temp")
    assert night["selector"]["number"]["unit_of_measurement"] == "°F"
    assert settings["data"]["heating_night_temp"] == 59
    await hass.async_block_till_done()
    assert entry.options["temperature_unit"] == "fahrenheit"
    assert entry.options["animal_low"] == 3 and entry.options["animal_high"] == 27  # the page showed °C, so these were °C


@pytest.mark.parametrize("units, choice, expected", [
    (METRIC_SYSTEM, "fahrenheit", "°F"), (US_CUSTOMARY_SYSTEM, "auto", "°F"),
    (US_CUSTOMARY_SYSTEM, "celsius", "°C"),
])
async def test_native_settings_show_and_save_the_selected_temperature_unit(hass, units, choice, expected):
    hass.config.units = units
    entry = await _setup(hass, temperature_unit=choice, heating_night_temp=21.1, comfort_temp=20)
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = menu["flow_id"]
    form = await hass.config_entries.options.async_configure(flow_id, {"next_step_id": "settings"})
    fields = {str(marker): (marker, field) for marker, field in form["data_schema"].schema.items()}
    fahrenheit = expected == "°F"
    assert form["description_placeholders"]["night_temperature_range"] == ("41–82.4°F" if fahrenheit else "5–28°C")
    for key in ("heating_night_temp", "comfort_temp", "holiday_frost", "animal_low", "animal_high"):
        assert fields[key][1].config["unit_of_measurement"] == expected
    night, selector = fields["heating_night_temp"]
    assert night.default() == (70 if fahrenheit else 21.1)
    assert (selector.config["min"], selector.config["max"]) == ((41, 82.4) if fahrenheit else (5, 28))
    assert fields["comfort_temp"][0].description["suggested_value"] == (68 if fahrenheit else 20)

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(flow_id, {"heating_night_temp": 99})
    result = await hass.config_entries.options.async_configure(flow_id, {
        "heating_night_temp": 72 if fahrenheit else 22,
        "comfort_temp": 68 if fahrenheit else 20,
    })
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["heating_night_temp"] == (22.22 if fahrenheit else 22)
    assert entry.options["comfort_temp"] == 20


async def test_native_settings_preserve_the_temperature_when_switching_units(hass):
    entry = await _setup(hass, temperature_unit="fahrenheit", heating_night_temp=21.1)
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = menu["flow_id"]
    await hass.config_entries.options.async_configure(flow_id, {"next_step_id": "settings"})
    result = await hass.config_entries.options.async_configure(flow_id, {
        "temperature_unit": "celsius", "heating_night_temp": 70,
    })
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["temperature_unit"] == "celsius"
    assert entry.options["heating_night_temp"] == 21.1


async def test_initial_setup_stores_celsius_defaults_whatever_home_assistants_unit(hass):
    """1.63.0: setting up asks only for a name; the defaults it stores are Celsius, as every saved setting is."""
    results = {}
    for name, units in (("metric", METRIC_SYSTEM), ("us", US_CUSTOMARY_SYSTEM)):
        hass.config.units = units
        flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"persona": "Nova"})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        results[name] = result["data"]
        for entry in hass.config_entries.async_entries(DOMAIN):
            await hass.config_entries.async_remove(entry.entry_id)
    assert results["us"]["heating_night_temp"] == pytest.approx(results["metric"]["heating_night_temp"], abs=0.1)


async def test_panel_saves_using_the_forms_displayed_unit(hass, hass_ws_client):
    entry = await _setup(hass, temperature_unit="celsius", heating_night_temp=21.1)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings/save", "group": "heating_zones",
                        "temperature_unit": "°F", "data": {"heating_night_temp": 74}})
    reply = await ws.receive_json()
    assert reply["success"]
    assert entry.options["heating_night_temp"] == 23.33
    assert reply["result"]["data"]["heating_night_temp"] == 23.3
    assert reply["result"]["temperature_unit"] == "°C"


# ----- the heating side: settings kept in Celsius, thermostats spoken to in Home Assistant's unit ---------------------
async def test_the_night_and_comfort_temperatures_reach_a_fahrenheit_thermostat_in_fahrenheit(hass: HomeAssistant) -> None:
    from custom_components.sentient.heating_schedule import night_temp

    hass.config.units = US_CUSTOMARY_SYSTEM
    assert night_temp({"heating_night_temp": 15.0}, hass) == 59.0  # 15°C
    assert night_temp({}, hass) == 59.0  # the default is 15°C too
    hass.config.units = METRIC_SYSTEM
    assert night_temp({"heating_night_temp": 15.0}, hass) == 15.0


async def test_the_schedule_range_is_5_to_28_celsius_or_41_to_82_fahrenheit(hass: HomeAssistant) -> None:
    from custom_components.sentient.heating_schedule import heating_actions

    opts = {"heating_entities": ["climate.hall"]}
    hass.states.async_set("climate.hall", "heat", {"friendly_name": "Hall"})
    hass.config.units = US_CUSTOMARY_SYSTEM
    actions, why = heating_actions(hass, opts, {"entity_id": "climate.hall", "temperature": 70})
    assert why is None and actions[0]["data"]["temperature"] == 70
    _, why = heating_actions(hass, opts, {"entity_id": "climate.hall", "temperature": 21})  # a Celsius number: far too cold
    assert why and "41" in why and "82.4" in why
    hass.config.units = METRIC_SYSTEM
    _, why = heating_actions(hass, opts, {"entity_id": "climate.hall", "temperature": 70})
    assert why and "5°" in why and "28°" in why


async def test_holiday_frost_protection_is_set_in_the_thermostats_unit(hass: HomeAssistant) -> None:
    from datetime import timedelta

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_mock_service

    hass.config.units = US_CUSTOMARY_SYSTEM
    hass.states.async_set("climate.lounge", "heat", {"temperature": 68, "friendly_name": "Lounge"})
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    entry = await _setup(hass, holiday_thermostats=["climate.lounge"], away_people=["person.sam"], holiday_frost=7)
    temps = async_mock_service(hass, "climate", "set_temperature")
    await entry.runtime_data.holiday.async_begin(dt_util.now() + timedelta(days=3))
    assert temps[-1].data == {"entity_id": "climate.lounge", "temperature": 44.6}  # 7°C


async def test_the_comfort_temperature_is_compared_in_the_thermostats_unit(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = await _setup(hass, comfort_temp=21)
    assert entry.runtime_data.heating.comfort("climate.hall") == 69.8  # 21°C


def test_the_page_numbers_for_every_temperature_setting_are_converted() -> None:
    from custom_components.sentient.temperature import STORED_IN_CELSIUS

    assert set(STORED_IN_CELSIUS) == {"animal_low", "animal_high", "heating_night_temp", "comfort_temp", "holiday_frost"}
