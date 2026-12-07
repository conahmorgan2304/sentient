"""Anyone upstairs? Rooms rolled up to Home Assistant floors and the whole house, with a hold time, read-only."""

from datetime import timedelta

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er, floor_registry as fr, llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.floors import presence_by_floor, resolve_floors

OPTIONS = {"persona": "Nova", "speakers": [], "quiet_start": "00:00:00", "quiet_end": "00:00:00",
           "floor_presence": True}


async def _house(hass: HomeAssistant, **extra) -> MockConfigEntry:
    floors, areas, reg = fr.async_get(hass), ar.async_get(hass), er.async_get(hass)
    ground = floors.async_create("Ground floor", level=0)
    first = floors.async_create("First floor", level=1, aliases={"bedrooms"})
    for name, floor in (("Lounge", ground), ("Kitchen", ground), ("Bedroom", first), ("Landing", first),
                        ("Garden", ground)):
        areas.async_create(name, floor_id=floor.floor_id)
    for sensor, area in (("lounge", "lounge"), ("kitchen", "kitchen"), ("bedroom", "bedroom"),
                         ("landing", "landing"), ("garden", "garden")):
        reg.async_get_or_create("binary_sensor", "test", sensor, suggested_object_id=f"{sensor}_motion")
        reg.async_update_entity(f"binary_sensor.{sensor}_motion", area_id=area)
        hass.states.async_set(f"binary_sensor.{sensor}_motion", "off",
                              {"device_class": "motion", "friendly_name": f"{sensor.title()} motion"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={**OPTIONS, "outdoor_areas": ["garden"], **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _ask(hass, entry, floor=""):
    return presence_by_floor(hass, entry.runtime_data.tracker, entry.runtime_data.options, lambda _e: True, floor)


async def test_movement_upstairs_is_someone_upstairs_and_not_downstairs(hass: HomeAssistant) -> None:
    entry = await _house(hass)
    hass.states.async_set("binary_sensor.bedroom_motion", "on", {"device_class": "motion", "friendly_name": "Bedroom motion"})
    await hass.async_block_till_done()
    up = _ask(hass, entry, "upstairs")
    assert [f["floor"] for f in up["floors"]] == ["First floor"]
    assert up["floors"][0]["someone"] is True and up["floors"][0]["rooms"] == ["Bedroom"]
    assert up["floors"][0]["how"] == "movement now"
    down = _ask(hass, entry, "downstairs")["floors"][0]
    assert down["floor"] == "Ground floor" and down["someone"] is False
    assert _ask(hass, entry)["house"]["someone"] is True
    # it agrees with the rooms Sentient already works out
    assert entry.runtime_data.tracker.best_area() == "bedroom"


async def test_a_sensor_flicking_off_keeps_the_floor_occupied_for_the_hold(hass: HomeAssistant, freezer) -> None:
    entry = await _house(hass)
    attrs = {"device_class": "motion", "friendly_name": "Landing motion"}
    hass.states.async_set("binary_sensor.landing_motion", "on", attrs)
    freezer.tick(timedelta(minutes=2))
    hass.states.async_set("binary_sensor.landing_motion", "off", attrs)
    freezer.tick(timedelta(seconds=20))
    hass.states.async_set("binary_sensor.landing_motion", "on", attrs)
    freezer.tick(timedelta(seconds=40))
    hass.states.async_set("binary_sensor.landing_motion", "off", attrs)
    freezer.tick(timedelta(minutes=3))
    await hass.async_block_till_done()
    first = _ask(hass, entry, "First floor")["floors"][0]
    assert first["someone"] is True and first["how"] == "movement in the last 5 min"
    assert first["for_minutes"] == 6  # one run from the first movement, across the flicker
    freezer.tick(timedelta(minutes=3))
    first = _ask(hass, entry, "bedrooms")["floors"][0]  # by alias
    assert first["someone"] is False and first["last_movement_minutes_ago"] == 6


async def test_hold_zero_means_only_while_a_sensor_shows_someone(hass: HomeAssistant, freezer) -> None:
    entry = await _house(hass, floor_hold_minutes=0)
    attrs = {"device_class": "motion", "friendly_name": "Lounge motion"}
    hass.states.async_set("binary_sensor.lounge_motion", "on", attrs)
    freezer.tick(timedelta(seconds=30))
    hass.states.async_set("binary_sensor.lounge_motion", "off", attrs)
    freezer.tick(timedelta(seconds=30))
    await hass.async_block_till_done()
    assert _ask(hass, entry, "Ground floor")["floors"][0]["someone"] is False


async def test_the_garden_never_counts_as_the_house(hass: HomeAssistant) -> None:
    entry = await _house(hass)
    hass.states.async_set("binary_sensor.garden_motion", "on", {"device_class": "motion", "friendly_name": "Garden motion"})
    await hass.async_block_till_done()
    result = _ask(hass, entry)
    assert result["house"]["someone"] is False and "caveat" in result


async def test_sensors_not_reporting_are_named_and_a_floor_with_none_working_cant_tell(hass: HomeAssistant) -> None:
    entry = await _house(hass)
    for s in ("bedroom", "landing"):
        hass.states.async_set(f"binary_sensor.{s}_motion", "unavailable",
                              {"device_class": "motion", "friendly_name": f"{s.title()} motion"})
    first = _ask(hass, entry, "upstairs")["floors"][0]
    assert first["someone"] is None and first["not_reporting"] == ["Bedroom motion", "Landing motion"]


async def test_an_unknown_floor_lists_the_real_ones(hass: HomeAssistant) -> None:
    entry = await _house(hass)
    assert "Ground floor, First floor" in _ask(hass, entry, "attic")["error"]
    assert resolve_floors(hass, "attic") is None


async def test_no_floors_set_up_says_so(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert "No floors" in _ask(hass, entry)["error"]


async def _tools(hass):
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=Context(), language="en",
                                                               assistant=None, device_id=None))
    return {t.name: t for t in api.tools}, api


async def test_the_voice_tool_only_when_on_and_never_for_guests(hass: HomeAssistant) -> None:
    entry = await _house(hass, floor_presence=False)
    tools, _ = await _tools(hass)
    assert "sentient_floor_presence" not in tools
    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "outdoor_areas": ["garden"]})
    await hass.async_block_till_done()
    tools, api = await _tools(hass)
    result = await api.async_call_tool(llm.ToolInput(tool_name="sentient_floor_presence", tool_args={"floor": "upstairs"}))
    assert result["floors"][0]["floor"] == "First floor"
    hass.config_entries.async_entries(DOMAIN)[0].runtime_data.speech.guest_mode = True
    result = await api.async_call_tool(llm.ToolInput(tool_name="sentient_floor_presence", tool_args={}))
    assert "guests" in result["error"]


