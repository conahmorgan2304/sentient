"""Room trackers (Bermuda and the like): say things where someone's phone is, else fall back to motion."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.room_trackers import describe, tracked_areas
from tests.test_init import OPTIONS, ROOMS, _Clock, _rooms, _setup

PHONE = "sensor.bermuda_phone_area"
BASE = {**OPTIONS, "speakers": ["assist_satellite.kitchen", "assist_satellite.living", "assist_satellite.hallway"],
        "motion_window": 10, "room_tracking": True, "room_trackers": [PHONE]}


async def _house(hass, freezer, **extra):
    clock = _Clock(freezer)
    entry = await _setup(hass, {**BASE, **extra})
    ids = await _rooms(hass, ROOMS)
    calls = async_mock_service(hass, "assist_satellite", "announce")
    # someone moving about in the living room, the phone's owner sitting still in the kitchen
    clock.at(4)
    hass.states.async_set("binary_sensor.living_motion", "on", {"device_class": "motion"})
    clock.back()
    return entry, ids, calls


_SAID = iter(range(1000))


async def _say(hass):
    # a different message each time: the same words to the same speaker straight after are held as a repeat
    res = await hass.services.async_call(DOMAIN, "say", {"message": f"Hello number {next(_SAID)}"}, blocking=True,
                                         return_response=True)
    return sorted(res["speakers"])


async def test_said_where_the_phone_is_not_where_the_motion_is(hass: HomeAssistant, freezer) -> None:
    entry, ids, calls = await _house(hass, freezer)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    assert await _say(hass) == ["assist_satellite.kitchen"]
    assert [e for c in calls for e in c.data["entity_id"]] == ["assist_satellite.kitchen"]
    assert entry.runtime_data.speech.tracked_route
    assert describe(hass, entry.runtime_data.options) == [
        {"tracker": "My phone Area", "entity_id": PHONE, "room": "Kitchen"}]
    # it moves with the phone
    hass.states.async_set(PHONE, "Hallway", {"area_id": ids["Hallway"]})
    assert await _say(hass) == ["assist_satellite.hallway"]


async def test_falls_back_to_motion_when_no_tracker_knows(hass: HomeAssistant, freezer) -> None:
    entry, ids, _ = await _house(hass, freezer)
    for state in ("unknown", "unavailable", "not_home", ""):
        hass.states.async_set(PHONE, state)
        assert await _say(hass) == ["assist_satellite.living"], state  # motion, as before
        assert not entry.runtime_data.speech.tracked_route
    # a room without a speaker (the bathroom): the phone can't be spoken to there, so motion decides
    bathroom = ar.async_get(hass).async_create("Bathroom")
    hass.states.async_set(PHONE, "Bathroom", {"area_id": bathroom.id})
    assert await _say(hass) == ["assist_satellite.living"]
    # a tracker that names a room that isn't an area
    hass.states.async_set(PHONE, "Somewhere odd")
    assert await _say(hass) == ["assist_satellite.living"]


async def test_off_by_default_and_when_switched_off(hass: HomeAssistant, freezer) -> None:
    entry, ids, _ = await _house(hass, freezer, room_tracking=False)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    assert await _say(hass) == ["assist_satellite.living"]
    assert tracked_areas(hass, {"room_trackers": [PHONE]}) == []  # not set: off
    assert describe(hass, {"room_trackers": [PHONE]}) == []


async def test_matches_by_area_name_or_alias_without_an_area_id(hass: HomeAssistant, freezer) -> None:
    _, ids, _ = await _house(hass, freezer)
    hass.states.async_set(PHONE, "kitchen")  # any case
    assert await _say(hass) == ["assist_satellite.kitchen"]
    ar.async_get(hass).async_update(ids["Living Room"], aliases={"Lounge"})
    hass.states.async_set(PHONE, "Lounge")
    assert await _say(hass) == ["assist_satellite.living"]


async def test_two_people_in_two_rooms_both_hear(hass: HomeAssistant, freezer) -> None:
    other = "sensor.bermuda_tag_area"
    _, ids, _ = await _house(hass, freezer, room_trackers=[PHONE, other])
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    hass.states.async_set(other, "Hallway", {"area_id": ids["Hallway"]})
    assert await _say(hass) == ["assist_satellite.hallway", "assist_satellite.kitchen"]
    hass.states.async_set(other, "Kitchen", {"area_id": ids["Kitchen"]})  # same room: said once
    assert await _say(hass) == ["assist_satellite.kitchen"]


async def test_a_named_speaker_still_wins(hass: HomeAssistant, freezer) -> None:
    _, ids, calls = await _house(hass, freezer)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    res = await hass.services.async_call(DOMAIN, "say", {"message": "Hi", "speaker": "assist_satellite.living"},
                                         blocking=True, return_response=True)
    assert res["speakers"] == ["assist_satellite.living"]


async def test_a_phone_doesnt_make_the_house_think_someone_is_up(hass: HomeAssistant, freezer) -> None:
    """Only for choosing where to speak: a phone on a bedside table at 3am mustn't count as someone about."""
    clock = _Clock(freezer)
    entry = await _setup(hass, BASE)
    ids = await _rooms(hass, ROOMS)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    clock.back()
    assert entry.runtime_data.tracker.best_area() is None
    assert entry.runtime_data.tracker.occupied_areas() == []


async def test_a_backup_speaker_in_the_tracked_room_is_used(hass: HomeAssistant, freezer) -> None:
    """16 Nov live: the phone was in the living room, whose speaker is backup-only, and the motion guess (upstairs and
    the kitchen) was used instead."""
    entry, ids, _ = await _house(hass, freezer, fallback_speakers=["assist_satellite.living"])
    # motion in the kitchen now, so the main speakers have somewhere busy
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    assert await _say(hass) == ["assist_satellite.living"]
    assert entry.runtime_data.speech.tracked_route
    # not tracked: backups still wait for the main rooms to be empty, as before
    hass.states.async_set(PHONE, "unknown")
    assert await _say(hass) == ["assist_satellite.kitchen"]
    assert not entry.runtime_data.speech.tracked_route


async def test_a_room_with_a_main_and_a_backup_speaker_uses_the_main_one(hass: HomeAssistant, freezer) -> None:
    from homeassistant.helpers import entity_registry as er

    entry, ids, _ = await _house(hass, freezer, fallback_speakers=["assist_satellite.living"],
                                 speakers=["assist_satellite.living", "assist_satellite.kitchen",
                                           "assist_satellite.lounge_two"])
    ents = er.async_get(hass)
    extra = ents.async_get_or_create("assist_satellite", "test", "lounge_two", suggested_object_id="lounge_two")
    ents.async_update_entity(extra.entity_id, area_id=ids["Living Room"])
    hass.states.async_set("assist_satellite.lounge_two", "idle")
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    assert await _say(hass) == ["assist_satellite.lounge_two"]


async def test_the_voice_and_the_self_test_know_where_the_phone_is(hass: HomeAssistant, freezer) -> None:
    from homeassistant.helpers import llm

    from custom_components.sentient.room_trackers import whose

    entry, ids, _ = await _house(hass, freezer)
    rt = entry.runtime_data

    async def prompt() -> str:
        return (await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                     assistant=None, device_id=None))).api_prompt

    assert whose("My phone Area") == "My phone" and whose("Area") == "Area"
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    assert "My phone: Kitchen" in await prompt()
    q = {q.key: q for q in rt.selftest.household_questions(rt)}["room tracker"]
    assert q.ask == "Which room is My phone in?"
    assert q.check("It's in the kitchen.")[0] and not q.check("It's in the hallway.")[0]
    # not seen: the voice is told it can't tell, and the self-test doesn't ask
    hass.states.async_set(PHONE, "unknown", {"friendly_name": "My phone Area"})
    assert "My phone: not seen in any room just now" in await prompt()
    assert "room tracker" not in {q.key for q in rt.selftest.household_questions(rt)}
    # guests visiting: kept out of the prompt
    rt.speech.guest_mode = True
    assert "Room trackers" not in await prompt()


async def test_the_self_test_accepts_a_room_the_tracker_gave_while_it_was_asked(hass: HomeAssistant, freezer) -> None:
    """10 Dec 03:25: the phone read Bedroom, hallway, Bedroom within five seconds. The question was built on
    Bedroom, the voice read the hallway in between and was marked wrong, although it had said what the tracker said."""
    entry, ids, _ = await _house(hass, freezer)
    rt = entry.runtime_data
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    q = {q.key: q for q in rt.selftest.household_questions(rt)}["room tracker"]
    assert q.watch == (PHONE,)
    stop = rt.selftest._watch(q)
    hass.states.async_set(PHONE, "Hallway", {"area_id": ids["Hallway"]})
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    await hass.async_block_till_done()
    stop()
    assert q.check("It's in the hallway.")[0] and q.check("It's in the kitchen.")[0]
    assert not q.check("It's in the living room.")[0]  # a room it never gave is still wrong
    assert "or the" in q.check("x")[1]
    # changes after the question was graded are not counted
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    await hass.async_block_till_done()
    assert not q.check("It's in the living room.")[0]


async def test_the_self_test_forgets_the_room_from_when_the_question_was_built(hass: HomeAssistant, freezer) -> None:
    """Built on the kitchen, but the phone has moved on before the question is asked: the kitchen is now wrong."""
    entry, ids, _ = await _house(hass, freezer)
    rt = entry.runtime_data
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    q = {q.key: q for q in rt.selftest.household_questions(rt)}["room tracker"]
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    stop = rt.selftest._watch(q)
    await hass.async_block_till_done()
    stop()
    assert q.check("It's in the living room.")[0] and not q.check("It's in the kitchen.")[0]
    assert q.check("x")[1] == "the Living Room"
