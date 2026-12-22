"""Following someone between rooms: tablet taps, movement after they were heard, and a conversation that goes with them."""
from collections import deque
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import roaming, voice_id
from custom_components.sentient.people import _owner_of_tracker
from custom_components.sentient.presence import ActivityTracker
from custom_components.sentient.voice_id import RECENT_KEY
from custom_components.sentient.whereabouts import room_of, who_where


@pytest.fixture
def house(hass: HomeAssistant):
    """Kitchen, office and hall (walked through), each with a motion sensor; a tablet in the hall."""
    areas, reg, devices = ar.async_get(hass), er.async_get(hass), dr.async_get(hass)
    entry = MockConfigEntry(domain="demo")
    entry.add_to_hass(hass)
    rooms = {name: areas.async_create(name).id for name in ("Kitchen", "Office", "Hall")}
    for name, area in rooms.items():
        made = reg.async_get_or_create("binary_sensor", "demo", name, suggested_object_id=name.lower())
        reg.async_update_entity(made.entity_id, area_id=area)
    tablet = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("demo", "tablet")})
    devices.async_update_device(tablet.id, area_id=rooms["Hall"])
    reg.async_get_or_create("sensor", "demo", "tap", suggested_object_id="tablet_last_interaction", device_id=tablet.id,
                            original_name="Last interaction", original_device_class="timestamp", config_entry=entry)
    tracker = ActivityTracker(hass, {"pass_through_areas": [rooms["Hall"]]})
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    hass.states.async_set("person.sam", "home", {"friendly_name": "Sam"})
    now = dt_util.utcnow()

    def moved(room, start, end):
        """Movement between two times, in minutes ago (end None: still going)."""
        tracker._intervals[f"binary_sensor.{room.lower()}"].append(
            [now - timedelta(minutes=start), None if end is None else now - timedelta(minutes=end)])

    def heard(name, room, ago):
        at = (now - timedelta(minutes=ago)).isoformat()
        hass.data[RECENT_KEY] = deque([{"name": name, "at": at}])
        return [{"room": room, "start": at, "last": at}]

    def rt(episodes=(), **options):
        return SimpleNamespace(options={"who_where": True, **options}, tracker=tracker,
                               conversations=SimpleNamespace(recent=Mock(return_value=list(episodes))))

    return SimpleNamespace(rooms=rooms, tracker=tracker, moved=moved, heard=heard, rt=rt)


def _where(hass, rt, name="Alex"):
    return next(p for p in who_where(hass, rt) if p["name"] == name)


async def test_a_touched_tablet_puts_someone_in_its_room(hass, house) -> None:
    await house.tracker.async_start()
    try:
        old = (dt_util.utcnow() - timedelta(hours=2)).isoformat()
        hass.states.async_set("sensor.tablet_last_interaction", old)  # it reconnected and said its old touch again
        await hass.async_block_till_done()
        assert house.tracker.best_area() is None
        hass.states.async_set("sensor.tablet_last_interaction", dt_util.utcnow().isoformat())
        await hass.async_block_till_done()
        assert house.tracker.best_area() == house.rooms["Hall"]
        house.tracker._taps.clear()
        house.tracker.options["tap_presence"] = False
        hass.states.async_set("sensor.tablet_last_interaction", (dt_util.utcnow() + timedelta(seconds=1)).isoformat())
        await hass.async_block_till_done()
        assert house.tracker.best_area() is None
    finally:
        house.tracker.async_stop()


async def test_other_timestamps_arent_touches(hass, house) -> None:
    from custom_components.sentient.presence import tap_sensor

    er.async_get(hass).async_get_or_create("sensor", "demo", "seen", suggested_object_id="tablet_last_seen",
                                           original_name="Last seen", original_device_class="timestamp")
    assert tap_sensor(hass, "sensor.tablet_last_interaction") and not tap_sensor(hass, "sensor.tablet_last_seen")


async def test_still_there_while_their_room_moves(hass, house) -> None:
    house.moved("Kitchen", 9, None)
    alex = _where(hass, house.rt(house.heard("Alex", "Kitchen", 9)))
    assert (alex["room"], alex["sure"]) == ("Kitchen", "probably")


async def test_followed_to_the_only_room_that_came_to_life(hass, house) -> None:
    house.moved("Kitchen", 13, 11)
    house.moved("Hall", 11, 10)
    house.moved("Office", 10, None)
    alex = _where(hass, house.rt(house.heard("Alex", "Kitchen", 12)))
    assert (alex["room"], alex["sure"]) == ("Office", "a guess") and "Kitchen" in alex["why"]


@pytest.mark.parametrize("someone_else", [
    [("Office", 18, 15), ("Office", 8, None)],  # the office was already busy before Alex spoke
    [("Kitchen", 11, None), ("Office", 10, None)],  # both rooms are busy
])
async def test_not_guessed_when_it_could_be_someone_else(hass, house, someone_else) -> None:
    for movement in someone_else:
        house.moved(*movement)
    assert _where(hass, house.rt(house.heard("Alex", "Kitchen", 12)))["room"] is None


async def test_nobody_is_followed_for_ever(hass, house) -> None:
    house.moved("Kitchen", 29, None)
    assert _where(hass, house.rt(house.heard("Alex", "Kitchen", 31)))["room"] is None


async def test_older_movement_never_changes_where_announcements_go(hass, house) -> None:
    house.moved("Office", 25, 12)  # outside the ten-minute window, kept only for following
    assert house.tracker.scores().get(house.rooms["Office"], 0) == 0 and house.tracker.best_area() is None
    assert house.tracker.last_active("binary_sensor.office") is None


async def test_a_message_for_a_person_goes_to_their_room_only_when_its_more_than_a_guess(hass, house) -> None:
    now = house.rt(house.heard("Alex", "Kitchen", 1))
    assert room_of(hass, now, "alex") == "Kitchen" and room_of(hass, now, "Sam") is None
    house.moved("Kitchen", 13, 11)
    house.moved("Office", 10, None)
    assert room_of(hass, house.rt(house.heard("Alex", "Kitchen", 12)), "Alex") is None


async def test_a_phone_added_to_a_person_is_theirs_whatever_its_called(hass) -> None:
    entry = MockConfigEntry(domain="demo")
    entry.add_to_hass(hass)
    phone = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("demo", "phone")})
    reg = er.async_get(hass)
    room = reg.async_get_or_create("sensor", "demo", "area", suggested_object_id="beacon_area", device_id=phone.id)
    tracker = reg.async_get_or_create("device_tracker", "demo", "t", suggested_object_id="beacon", device_id=phone.id)
    hass.states.async_set(room.entity_id, "Kitchen", {"friendly_name": "Beacon 40004 Area"})
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    assert _owner_of_tracker(hass, room.entity_id) is None
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex", "device_trackers": [tracker.entity_id]})
    assert _owner_of_tracker(hass, room.entity_id) == "Alex"


# ----- the conversation goes with them ----------------------------------------------------------------

@pytest.mark.parametrize(("text", "expected"), [
    ("Turn it off again", True), ("And tomorrow?", True), ("What about upstairs?", True), ("Do the same in here", True),
    ("Turn off the kitchen light", False), ("Is it raining?", False), ("What time is it?", False), ("Is it going to rain tomorrow?", False),
    ("Tell me a joke", False), ("", False),
])
def test_what_leans_on_something_said_before(text, expected) -> None:
    assert roaming.leans_back(text) is expected


def _episode(room, ago, asked="Turn the lamp on", said="The lamp is on."):
    at = (dt_util.utcnow() - timedelta(minutes=ago)).isoformat()
    return {"id": room, "room": room, "start": at, "turns": [{"who": "them", "text": asked, "at": at},
                                                             {"who": "me", "text": said, "at": at}]}


def _roam(hass, episodes, *, asked="Turn it off again", speaker=None, begun=False, private=(), **options):
    profiles = SimpleNamespace(for_area=lambda area: {"private": True} if area in private else None)
    rt = SimpleNamespace(profiles=profiles, conversations=SimpleNamespace(
        recent=Mock(return_value=episodes), answered_already=Mock(return_value=begun)))
    token = voice_id.current_speaker.set(speaker)
    try:
        with patch.object(voice_id, "name_of", side_effect=lambda who: who):
            return roaming.prompt_line(hass, rt, options, "Office", "new", asked)
    finally:
        voice_id.current_speaker.reset(token)


async def test_the_last_exchange_goes_to_the_next_room(hass) -> None:
    line = _roam(hass, [_episode("Kitchen", 1)])
    assert "in the Kitchen a moment ago and is now in the Office" in line and "The lamp is on." in line
    assert "probably the same person" in line and "Nothing you asked in the other room has been agreed to" in line


async def test_when_the_conversation_stays_where_it_is(hass) -> None:
    kitchen = ar.async_get(hass).async_create("Kitchen")
    assert _roam(hass, [_episode("Kitchen", 6)]) is None  # too long ago
    assert _roam(hass, [_episode("Kitchen", 1)], begun=True) is None  # this room has its own conversation
    assert _roam(hass, [_episode("Kitchen", 1)], asked="Turn off the office light") is None
    assert _roam(hass, [_episode("Kitchen", 1), _episode("Bedroom", 2)]) is None  # could be either
    assert _roam(hass, [_episode("Kitchen", 1)], private=(kitchen.id,)) is None
    office = ar.async_get(hass).async_create("Office")
    assert _roam(hass, [_episode("Kitchen", 1)], private=(office.id,)) is None  # nor into a private room
    assert _roam(hass, [_episode("Kitchen", 1)], carry_between_rooms=False) is None


async def test_recognised_voices_decide(hass) -> None:
    kitchen, bedroom = _episode("Kitchen", 1), _episode("Bedroom", 2, "Play some jazz", "Playing jazz.")
    hass.data[RECENT_KEY] = deque([{"name": "Sam", "at": kitchen["start"]}, {"name": "Alex", "at": bedroom["start"]}])
    assert "Playing jazz." in _roam(hass, [kitchen, bedroom], speaker="Alex")
    assert "The same person" in _roam(hass, [kitchen, bedroom], speaker="Sam")
    assert _roam(hass, [kitchen], speaker="Alex") is None  # that was Sam's


async def test_the_voice_is_really_given_it(hass) -> None:
    """Through the running integration: asked in one room, then followed up in another."""
    from homeassistant.core import Context
    from homeassistant.helpers import llm

    from tests.test_phase3 import _setup

    areas, devices = ar.async_get(hass), dr.async_get(hass)
    entry = await _setup(hass)
    made = {}
    for name in ("Kitchen", "Office"):
        device = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", name)})
        devices.async_update_device(device.id, area_id=areas.async_get_or_create(name).id)
        made[name] = device.id
    rt = entry.runtime_data
    rt.conversations.attach("first", made["Kitchen"])
    for role, text in (("user", "Turn the lamp on"), ("assistant", "The lamp is on.")):
        rt.conversations._chat("first", "content_added", {"content": {"role": role, "content": text}})
    from custom_components.sentient.focus import current_request
    from custom_components.sentient.llm_api import SentientAPI

    api = next(a for a in llm.async_get_apis(hass) if isinstance(a, SentientAPI))
    where = llm.LLMContext(platform="t", context=Context(), language="en", assistant="conversation", device_id=made["Office"])
    token = current_request.set("Turn it off again")
    try:
        assert "in the Kitchen a moment ago" in api._prompt(where, "second")
    finally:
        current_request.reset(token)
