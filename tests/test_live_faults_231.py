"""Faults found on a real house on 26 December, after 2.2.0: an air box that makes up its carbon dioxide, rain warnings
after the rain had started, remarks claiming to have done things, empty doorstep pictures and doorbell lines in pairs."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.notice import Change, claims_it_acted
from custom_components.sentient.rain import Rain
from custom_components.sentient.timeline import Timeline
from tests.test_air import _check, _co2, _later, _setup
from tests.test_doorstep_evidence import _advance, _house, _state, _tasks
from tests.test_visitors import _ai
from tests.test_zone_visits import DOOR, ZONE


# ----- air boxes that work their carbon dioxide out from the fumes sensor --------------------------------------------
def _air_box(hass: HomeAssistant):
    room = ar.async_get(hass).async_get_or_create("Living Room")
    box = MockConfigEntry(domain="zha", title="Air box")
    box.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=box.entry_id, identifiers={("zha", "box")})
    dr.async_get(hass).async_update_device(device.id, area_id=room.id)
    ids = [er.async_get(hass).async_get_or_create("sensor", "zha", name, suggested_object_id=name, config_entry=box,
                                                  device_id=device.id).entity_id for name in ("box_co2", "box_voc")]
    return room, *ids


def _box(hass: HomeAssistant, co2: str, voc: str, fumes: float, offset: float = 385) -> None:
    hass.states.async_set(voc, str(fumes), {"device_class": "volatile_organic_compounds", "unit_of_measurement": "µg/m³"})
    _co2(hass, co2, fumes + offset)


async def _coach(hass: HomeAssistant, room):
    entry = await _setup(hass, air_coach=True)
    entry.runtime_data.tracker.occupied_areas = lambda *a, **k: [room.id]
    return entry, async_mock_service(hass, "assist_satellite", "announce")


async def test_worked_out_carbon_dioxide_is_called_fumes(hass: HomeAssistant, freezer) -> None:
    room, co2, voc = _air_box(hass)
    _box(hass, co2, voc, 60)
    entry, said = await _coach(hass, room)
    for fumes in (900, 1000, 1100):
        _box(hass, co2, voc, fumes)
        await hass.async_block_till_done()
    await _later(hass, freezer, 11)
    assert [c.data["message"] for c in said] == [
        "There are fumes building up in the living room. Ten minutes with a window open would clear them."]
    assert (await _check(hass))["sensors"][0]["worked_out_from_fumes"]
    item = next(i for i in entry.runtime_data.timeline.items if i["text"].startswith("There are fumes"))
    assert "carbon dioxide" not in item.get("why", "")

    _box(hass, co2, voc, 3978)  # far worse, in the same spell: one stronger word
    await hass.async_block_till_done()
    assert len(said) == 1  # a puff on the sensor isn't it
    await _later(hass, freezer, 4)
    assert said[-1].data["message"] == "There are a lot of fumes in the living room. Open a window, and check what's causing them."
    _box(hass, co2, voc, 4200)
    await _later(hass, freezer, 60)
    _box(hass, co2, voc, 4300)
    await _later(hass, freezer, 11)
    assert len(said) == 2


async def test_a_real_carbon_dioxide_sensor_beside_a_fumes_sensor_is_believed(hass: HomeAssistant, freezer) -> None:
    room, co2, voc = _air_box(hass)
    _box(hass, co2, voc, 50, 400)  # fresh air: this alone says nothing
    _entry, said = await _coach(hass, room)
    _box(hass, co2, voc, 320, 1100)
    await _later(hass, freezer, 11)
    assert said[-1].data["message"].startswith("The living room is getting stuffy: carbon dioxide is at 1420.")
    _box(hass, co2, voc, 320, 3000)
    await _later(hass, freezer, 4)
    assert said[-1].data["message"] == ("The living room really needs fresh air: carbon dioxide is very high, at 3320. "
                                        "Please open a window now.")


async def test_bad_from_the_start_is_said_once_in_the_stronger_words(hass: HomeAssistant, freezer) -> None:
    room, co2, voc = _air_box(hass)
    _box(hass, co2, voc, 60)
    _entry, said = await _coach(hass, room)
    _box(hass, co2, voc, 4000)
    await _later(hass, freezer, 11)
    _box(hass, co2, voc, 4100)
    await _later(hass, freezer, 11)
    assert len(said) == 1 and said[0].data["message"].startswith("There are a lot of fumes")


def test_the_noticer_is_told_it_was_not_measured() -> None:
    change = Change("sensor.x", "Air box", "Kitchen", "800", "1500", "ppm", dt_util.utcnow(), " (not a measurement)")
    assert change.describe().endswith("to 1500 ppm (not a measurement)")


# ----- rain ----------------------------------------------------------------------------------------------------------
def _rain(hass: HomeAssistant, **options):
    say = AsyncMock(return_value=SimpleNamespace(spoken=True))
    obj = Rain(hass, {"rain_warnings": True, "briefing_weather": "weather.home", **options},
               lambda: SimpleNamespace(speech=SimpleNamespace(async_say=say, note_subjects=lambda *a: None)))
    obj.async_rain_due = AsyncMock(return_value=True)
    return obj, say


def _opening(hass: HomeAssistant, name: str, state: str = "on") -> str:
    entity_id = f"binary_sensor.{name.lower().replace(' ', '_')}"
    hass.states.async_set(entity_id, state, {"device_class": "door", "friendly_name": name})
    return entity_id


async def test_no_rain_warning_once_it_is_raining(hass: HomeAssistant, freezer) -> None:
    hass.states.async_set("weather.home", "rainy")
    _opening(hass, "Bedroom window")
    freezer.tick(timedelta(minutes=11))
    obj, say = _rain(hass)
    assert (await obj.async_check())["skipped"] == "it's already raining" and not say.await_count
    hass.states.async_set("weather.home", "cloudy")
    assert (await obj.async_check())["said"] and say.await_count == 1


async def test_a_gate_and_a_door_just_used_dont_count(hass: HomeAssistant, freezer) -> None:
    gate = _opening(hass, "Back Gate")
    freezer.tick(timedelta(minutes=30))
    _opening(hass, "Back door")
    obj, say = _rain(hass)
    assert (await obj.async_check())["open"] == [] and not say.await_count
    freezer.tick(timedelta(minutes=11))
    await obj.async_check()
    assert say.await_args.args[0] == "Rain's on the way in the next hour, and the back door is open."
    chosen, say = _rain(hass, rain_entities=[gate])  # asked for by name: it counts
    assert (await chosen.async_check())["open"] == ["Back Gate"]


async def test_in_and_out_of_the_same_door_is_one_warning(hass: HomeAssistant, freezer) -> None:
    door = _opening(hass, "Back door")
    freezer.tick(timedelta(minutes=11))
    obj, say = _rain(hass)
    await obj.async_check()
    freezer.tick(timedelta(minutes=70))
    hass.states.async_set(door, "off", {"device_class": "door", "friendly_name": "Back door"})
    obj.open_now()
    _opening(hass, "Back door")
    freezer.tick(timedelta(minutes=11))
    assert (await obj.async_check())["skipped"] == "already said" and say.await_count == 1


@pytest.mark.parametrize("name,gate", [("Side gate", True), ("Gartentor", True), ("Portail", True), ("Furtka", True),
                                       ("Navigate window", False), ("Porthole", False), ("Back door", False)])
async def test_gates_by_name(hass: HomeAssistant, freezer, name: str, gate: bool) -> None:
    _opening(hass, name)
    freezer.tick(timedelta(minutes=11))
    assert bool(_rain(hass)[0].open_now()) is not gate


# ----- remarks that claim to have acted ------------------------------------------------------------------------------
@pytest.mark.parametrize("text,claims", [
    ("The air in here is poor, so I have kept the air purifier running.", True),
    ("I’ve left the lamp on for you.", True),
    ("I'm keeping the purifier running for now.", True),
    ("I'll leave the heating on.", True),
    ("I've kept an eye on the gate and it's still open.", False),
    ("I'll keep you posted.", False),
    ("I've noticed the back door was left open.", False),
    ("The washing's done, so I'll leave it with you.", False),
    ("Shall I keep the purifier running?", False),
])
def test_keeping_something_on_is_a_claim_too(text: str, claims: bool) -> None:
    assert claims_it_acted(text) is claims


# ----- the doorstep --------------------------------------------------------------------------------------------------
LOOK = "Sentient: anything left on the doorstep?"


async def test_no_parcel_picture_when_the_household_went_in_or_out(hass: HomeAssistant, freezer) -> None:
    entry = await _house(hass, zones=False)
    calls = _ai(hass, [{"parcel_left": False}] * 3)
    await _state(hass, DOOR, "on")
    await _state(hass, ZONE, "on")
    await _state(hass, DOOR, "off")
    await _advance(hass, freezer, 150)  # a while on the path: the door still opened as this visit began
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 11)
    assert _tasks(calls) == []

    await _advance(hass, freezer, 600)
    await _state(hass, ZONE, "on")  # and somebody who never touched the door
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 11)
    assert _tasks(calls) == [LOOK]

    entry.runtime_data.visitors.parcel_waiting = True  # one is waiting: going out is when it's brought in
    await _advance(hass, freezer, 600)
    await _state(hass, DOOR, "on")
    await _state(hass, ZONE, "on")
    await _state(hass, DOOR, "off")
    await _state(hass, ZONE, "off")
    await _advance(hass, freezer, 11)
    assert _tasks(calls) == [LOOK, LOOK] and entry.runtime_data.visitors.parcel_waiting is False


async def test_nearby_passing_observations_retain_their_own_evidence(hass: HomeAssistant, freezer) -> None:
    timeline = Timeline(hass, "t")
    timeline.passing("Doorbell: not announced", "the door had just opened")
    freezer.tick(timedelta(seconds=45))
    timeline.passing("Gate: not announced", "the door had just opened")
    timeline.passing("Someone from the house came or went by the front door", "not a visitor", household=True)
    freezer.tick(timedelta(seconds=30))
    timeline.passing("Gate: not announced", "the door had just opened")
    assert [(i["text"], i["passing"]) for i in timeline.items] == [
        ("Gate: not announced", "unsaid"),
        ("Someone from the house came or went by the front door", "household"),
        ("Gate: not announced", "unsaid"),
        ("Doorbell: not announced", "unsaid"),
    ]
    assert timeline.items[1]["detail"] == "not a visitor"
    assert timeline.items[3]["time"] != timeline.items[0]["time"]
    freezer.tick(timedelta(minutes=5))
    timeline.passing("Gate: not announced", "the door had just opened")
    assert len(timeline.items) == 5


async def test_a_visit_found_to_be_the_household_keeps_unbound_passing_evidence(hass: HomeAssistant) -> None:
    timeline = Timeline(hass, "t")
    timeline.passing("Gate: not announced", "the door had just opened")
    timeline.add("visitor", "Someone at the door")
    assert timeline.relabel_household_visit({"time": dt_util.utcnow().isoformat()})
    assert [i["text"] for i in timeline.items] == [
        "Someone from the house came or went by the front door", "Gate: not announced"]
