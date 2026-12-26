"""Air coach: one word per stuffy spell in a room someone is in, the reasons it stays quiet, nothing when off,
and the dashboard's room air following the switch."""

from datetime import timedelta

from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.dashboard import dashboard_settings

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.lounge"], "default_speaker": "assist_satellite.lounge",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00", "voice_agent": "conversation.ai"}
STUFFY = "The living room is getting stuffy: carbon dioxide is at {}. Ten minutes with a window open would freshen it."


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    hass.states.async_set("assist_satellite.lounge", "idle", {"supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _sensor(hass: HomeAssistant, name: str, area_id: str, domain: str = "sensor") -> str:
    registry = er.async_get(hass)
    entity = registry.async_get_or_create(domain, "zha", name, suggested_object_id=name)
    registry.async_update_entity(entity.entity_id, area_id=area_id)
    return entity.entity_id


def _co2(hass: HomeAssistant, entity_id: str, value, kind: str = "carbon_dioxide") -> None:
    hass.states.async_set(entity_id, str(value), {"device_class": kind, "unit_of_measurement": "ppm"})


async def _later(hass: HomeAssistant, freezer, minutes: float) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _check(hass: HomeAssistant) -> dict:
    return await hass.services.async_call("sentient", "check_now", {"what": "air"}, blocking=True, return_response=True)


async def test_stuffy_room_is_said_once_per_spell(hass: HomeAssistant, freezer) -> None:
    living = ar.async_get(hass).async_get_or_create("Living Room")
    co2 = _sensor(hass, "living_co2", living.id)
    _co2(hass, co2, 600)
    entry = await _setup(hass, air_coach=True)
    entry.runtime_data.tracker.occupied_areas = lambda *a, **k: [living.id]
    said = async_mock_service(hass, "assist_satellite", "announce")

    _co2(hass, co2, 1400)
    await hass.async_block_till_done()
    assert not said  # a breath on the sensor doesn't count: ten minutes first
    await _later(hass, freezer, 11)  # the sensor went quiet, but the coach looks again by itself
    assert [c.data["message"] for c in said] == [STUFFY.format(1400)]
    item = next(i for i in entry.runtime_data.timeline.items if i["text"].startswith("The living room is getting stuffy"))
    assert "carbon dioxide had been over 1,200" in item.get("why", "")

    _co2(hass, co2, 1600)
    await _later(hass, freezer, 4 * 60)
    _co2(hass, co2, 1650)
    await _later(hass, freezer, 11)
    assert len(said) == 1  # still the same spell: the room hasn't been aired, so it isn't said again
    assert "hasn't been aired" in (await _check(hass))["sensors"][0]["why_not"]

    _co2(hass, co2, 900)  # aired
    await hass.async_block_till_done()
    _co2(hass, co2, 1300)
    await _later(hass, freezer, 11)
    assert [c.data["message"] for c in said][-1] == STUFFY.format(1300) and len(said) == 2


async def test_reasons_to_stay_quiet(hass: HomeAssistant, freezer) -> None:
    living = ar.async_get(hass).async_get_or_create("Living Room")
    co2 = _sensor(hass, "living_co2", living.id)
    window = _sensor(hass, "living_window", living.id, "binary_sensor")
    loose = "sensor.spare_co2"  # not in any room
    hass.states.async_set(window, "on", {"device_class": "window"})
    _co2(hass, co2, 1500)
    _co2(hass, loose, 1500)
    entry = await _setup(hass, air_coach=True)
    rt = entry.runtime_data
    rt.tracker.occupied_areas = lambda *a, **k: []
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _later(hass, freezer, 11)

    rows = {row["sensor"]: row for row in (await _check(hass))["sensors"]}
    assert rows[co2]["why_not"] == "a window or door there is already open"
    assert rows[co2]["room"] == "Living Room" and rows[co2]["value"] == 1500 and rows[co2]["limit"] == 1200
    assert rows[loose]["why_not"] == "the sensor isn't in a room"
    hass.states.async_set(window, "off", {"device_class": "window"})
    assert (await _check(hass))["sensors"][0]["why_not"] == "nobody is in that room"
    rt.tracker.occupied_areas = lambda *a, **k: [living.id]
    rt.sleep.asleep = True
    assert (await _check(hass))["sensors"][0]["why_not"] == "the house is asleep"
    rt.sleep.asleep = False
    rt.speech.quiet_now = lambda: True
    assert (await _check(hass))["sensors"][0]["why_not"] == "it's quiet hours"
    assert not said

    rt.speech.quiet_now = lambda: False  # quiet hours over: the next reading says it
    _co2(hass, co2, 1520)
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == [STUFFY.format(1520)]


async def test_dust_and_its_own_limit(hass: HomeAssistant, freezer) -> None:
    kitchen = ar.async_get(hass).async_get_or_create("Kitchen")
    dust = _sensor(hass, "kitchen_pm25", kitchen.id)
    _co2(hass, dust, 45, "pm25")
    entry = await _setup(hass, air_coach=True, air_pm25_limit=50)
    entry.runtime_data.tracker.occupied_areas = lambda *a, **k: [kitchen.id]
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _later(hass, freezer, 11)
    assert not said and "why_not" not in (await _check(hass))["sensors"][0]  # under its limit
    _co2(hass, dust, 80, "pm25")
    await _later(hass, freezer, 11)
    assert [c.data["message"] for c in said] == [
        "There's a lot of dust or smoke in the kitchen: fine particles are at 80. An open window would clear it."]


async def test_off_reads_nothing_and_hides_the_dashboard_air(hass: HomeAssistant, freezer) -> None:
    living = ar.async_get(hass).async_get_or_create("Living Room")
    co2 = _sensor(hass, "living_co2", living.id)
    _co2(hass, co2, 2000)
    entry = await _setup(hass, sentient_dashboard=True, air_sensors=[co2])
    rt = entry.runtime_data
    rt.tracker.occupied_areas = lambda *a, **k: [living.id]
    said = async_mock_service(hass, "assist_satellite", "announce")
    assert "air" in rt.dormant and not rt.air.readings
    await _later(hass, freezer, 30)
    assert not said
    out = await _check(hass)
    assert out["on"] is False and out["sensors"][0]["why_not"] == "the air coach is off"
    shown = dashboard_settings(rt.options, lambda _entity: True)["settings"]
    assert "air" not in shown and "air_sensors" not in shown

    hass.config_entries.async_update_entry(entry, options={**entry.options, **entry.data, "air_coach": True, "air_co2_limit": 1500})
    await hass.async_block_till_done()
    assert "air" not in rt.dormant and co2 in rt.air.readings  # switched on: started without a restart
    shown = dashboard_settings(rt.options, lambda _entity: True)["settings"]
    assert shown["air"] == {"co2": 1500, "pm25": 35} and shown["air_sensors"] == [co2]
    await _later(hass, freezer, 11)
    assert [c.data["message"] for c in said] == [STUFFY.format(2000)]


async def test_dust_remark_knows_about_the_purifier(hass: HomeAssistant, freezer) -> None:
    """25 Dec, live: "the purifier would clear it", with the purifier already running in that room."""
    from custom_components.sentient.air import Reading

    kitchen = ar.async_get(hass).async_get_or_create("Kitchen")
    entry = await _setup(hass, air_coach=True)
    air = entry.runtime_data.air
    reading = Reading("sensor.dust", "pm25", kitchen.id, 60)
    assert air.sentence(reading).endswith("An open window would clear it.")  # none there: not suggested
    fan = _sensor(hass, "kitchen_purifier", kitchen.id, "fan")
    lock = _sensor(hass, "kitchen_purifier_child_lock", kitchen.id, "switch")
    er.async_get(hass).async_update_entity(lock, entity_category=EntityCategory.CONFIG)
    hass.states.async_set(lock, "on")
    hass.states.async_set(fan, "off", {"friendly_name": "Air purifier"})
    assert air.sentence(reading).endswith("An open window or the purifier would clear it.")
    hass.states.async_set(fan, "on", {"friendly_name": "Air purifier"})
    assert air.sentence(reading).endswith("The purifier's already on, so an open window would help most.")


async def test_air_already_mentioned_by_a_remark_is_left(hass: HomeAssistant, freezer) -> None:
    living = ar.async_get(hass).async_get_or_create("Living Room")
    co2 = _sensor(hass, "living_co2", living.id)
    _co2(hass, co2, 600)
    entry = await _setup(hass, air_coach=True)
    rt = entry.runtime_data
    rt.tracker.occupied_areas = lambda *a, **k: [living.id]
    said = async_mock_service(hass, "assist_satellite", "announce")
    rt.speech.note_subjects(f"air:{living.id}")
    _co2(hass, co2, 1400)
    await _later(hass, freezer, 11)
    assert not said and (await _check(hass))["sensors"][0]["why_not"] == "another remark has already mentioned the air there"
