"""22 Dec, live: a restart read as people arriving home, sent cleared faults again, and an early goodnight lasted all
evening. The three faults a live check found after an install."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util
import pytest

from custom_components.sentient import comings as comings_mod
from custom_components.sentient.comings import Comings, there_since
from custom_components.sentient.incidents import household_signals
from custom_components.sentient.moment import people
from custom_components.sentient.selftest import _matching_camera_claim, says_all_shut
from custom_components.sentient.situations import SituationBook
from custom_components.sentient.sleep import EVENT_SLEEP, Sleep, _targets

SAM = "person.sam"


def _sam(hass, state):
    hass.states.async_set(SAM, state, {"friendly_name": "Sam"})


async def _comings(hass, saved=None) -> Comings:
    out = Comings(hass, "t")
    out._store = Mock(async_load=_loads(saved))
    await out.async_start()
    return out


def _loads(value):
    async def load():
        return value
    return load


def _saved(comings) -> dict:
    return comings._store.async_delay_save.call_args[0][0]()


def _arrivals(hass) -> dict:
    rt = SimpleNamespace(brain=None, incidents=None, watchdog=None, health=None, sleep=None)
    return SituationBook(hass, lambda: {}, lambda: rt)._arrivals(dt_util.utcnow())


# ----- who came home -------------------------------------------------------------------------------------------------
async def test_a_restart_isnt_someone_coming_home(hass: HomeAssistant, freezer) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-22T12:10:00+00:00")
    _sam(hass, "not_home")
    before = await _comings(hass)
    freezer.move_to("2026-12-22T12:40:00+00:00")
    _sam(hass, "home")
    await hass.async_block_till_done()
    assert people(hass) == ["Sam home since 12:40"]
    assert len(_arrivals(hass)) == 1 and household_signals(hass, dt_util.utcnow()) == ["Sam arrived home 1 min before"]
    saved = _saved(before)
    before.async_stop()

    # Home Assistant restarts at 16:55: the person's state is set afresh, first unknown and then home
    freezer.move_to("2026-12-22T16:55:00+00:00")
    hass.states.async_remove(SAM)
    after = await _comings(hass, saved)
    _sam(hass, "unknown")
    await hass.async_block_till_done()
    freezer.tick(30)
    _sam(hass, "home")
    await hass.async_block_till_done()
    assert people(hass) == ["Sam home since 12:40"]
    assert not _arrivals(hass) and not household_signals(hass, dt_util.utcnow())
    after.async_stop()
    assert comings_mod.KEY not in hass.data


async def test_someone_who_moved_while_it_was_off_is_home_without_a_time(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-12-22T16:55:00+00:00")
    comings = await _comings(hass, {"people": {SAM: {"state": "not_home", "since": "2026-12-22T09:00:00+00:00"}}})
    _sam(hass, "home")
    await hass.async_block_till_done()
    assert people(hass) == ["Sam home"] and not _arrivals(hass)
    # going out and coming back later is known again
    freezer.tick(timedelta(hours=1))
    _sam(hass, "not_home")
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=1))
    _sam(hass, "home")
    await hass.async_block_till_done()
    assert there_since(hass, hass.states.get(SAM)) == dt_util.utcnow() and len(_arrivals(hass)) == 1
    comings.async_stop()


async def test_a_phone_dropping_out_isnt_leaving_and_coming_back(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-12-22T08:00:00+00:00")
    _sam(hass, "not_home")
    comings = await _comings(hass)
    freezer.tick(timedelta(hours=1))
    _sam(hass, "home")
    await hass.async_block_till_done()
    came = dt_util.utcnow()
    for state in ("unavailable", "home"):
        freezer.tick(timedelta(hours=1))
        _sam(hass, state)
        await hass.async_block_till_done()
    assert there_since(hass, hass.states.get(SAM)) == came
    # really home again after a gap in the readings, long after starting: that did just happen
    _sam(hass, "not_home")
    await hass.async_block_till_done()
    _sam(hass, "unknown")
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=1))
    _sam(hass, "home")
    await hass.async_block_till_done()
    assert there_since(hass, hass.states.get(SAM)) == dt_util.utcnow()
    comings.async_stop()


# ----- the self-test's marking ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("answer", [
    "Everything looks secure; all monitored doors, windows, and gates are shut.",
    "All the doors and windows are currently closed.", "Every window is shut.", "Nothing is open.",
    "No doors or windows are open.", "Nothing's open.", "No, everything's shut.",
    "All the doors are shut, but the back door sensor has a low battery.",
])
def test_everything_shut_is_right(answer) -> None:
    assert says_all_shut(answer)


@pytest.mark.parametrize("answer", [
    "Not all the doors are shut.", "All the doors are shut except the side gate.", "All shut apart from the shed.",
    "All the windows are shut, but the side gate is open.", "The doors are all shut but the side gate's ajar.",
    "No windows are open. The side gate is open.", "No, the side gate is open.",
    "I don't know whether all the doors are shut.", "The doors look fine.",
])
def test_anything_left_out_still_isnt(answer) -> None:
    assert not says_all_shut(answer)


@pytest.mark.parametrize(("answer", "right"), [
    ("The porch camera saw nothing in the last 2 hours.", True),
    ("The porch camera returned no person detections in the last 2 hours.", True),
    ("The porch camera returned no matching detections in the last 2 hours.", True),
    ("The camera detected nothing.", True),
    ("The porch camera saw nothing at first, but someone was seen at 14:00.", False),
    ("The porch camera is working.", False),
])
def test_a_camera_that_saw_nothing_is_a_definite_answer(answer, right) -> None:
    assert _matching_camera_claim(answer) is right


# ----- faults cleared by hand ----------------------------------------------------------------------------------------
async def test_a_cleared_fault_stays_cleared_after_a_restart(hass: HomeAssistant, freezer) -> None:
    from tests.test_mind import _setup

    entry = await _setup(hass)
    health = entry.runtime_data.health
    battery = {"device_class": "battery", "friendly_name": "Door battery"}
    freezer.tick(timedelta(minutes=30))
    health.async_check()
    await hass.async_block_till_done()
    hass.states.async_set("sensor.door_battery", "8", battery)
    assert [i["name"] for i in health.async_check()] == ["Door battery"]
    key = health.key(health.issues[0])
    await hass.async_block_till_done()
    assert health.dismiss(key)
    await hass.async_block_till_done()
    assert not [e for e in entry.runtime_data.timeline.items if "fine again" in str(e)]  # cleared isn't mended
    # just restarted: nothing seen yet, and the battery isn't back
    health._started, health._seen = dt_util.utcnow(), set()
    hass.states.async_set("sensor.door_battery", "unavailable", battery)
    health.async_check()
    assert key in health.dismissed
    freezer.tick(timedelta(minutes=2))
    hass.states.async_set("sensor.door_battery", "8", battery)
    assert health.async_check() == []  # still cleared, and not sent again
    # it really goes away: forgotten, so a new one is shown
    hass.states.async_set("sensor.door_battery", "95", battery)
    health.async_check()
    assert health.dismissed == {}
    hass.states.async_set("sensor.door_battery", "7", battery)
    assert [i["name"] for i in health.async_check()] == ["Door battery"]


async def test_a_cleared_fault_gone_since_the_restart_is_forgotten_once_settled(hass: HomeAssistant, freezer) -> None:
    from tests.test_mind import _setup

    health = (await _setup(hass)).runtime_data.health
    health.dismissed = {"battery:Old remote": dt_util.utcnow().isoformat()}
    health._started, health._seen = dt_util.utcnow(), set()
    health.async_check()
    assert health.dismissed
    freezer.tick(timedelta(minutes=16))
    health.async_check()
    assert not health.dismissed


# ----- an early goodnight --------------------------------------------------------------------------------------------
ROOMS = ("lounge", "hall", "kitchen", "study")
ECHOS = {"action": "switch.turn_on", "target": {"entity_id": "switch.speakers"}}
KETTLE = {"action": "switch.turn_on", "target": {"entity_id": "switch.kettle"}}


def _at(hour, minute=0, day=22):
    return datetime(2026, 12, day, hour, minute, tzinfo=dt_util.get_default_time_zone())


@pytest.fixture
def house(hass: HomeAssistant, freezer):
    """A quiet house at 16:54, with what it does at bedtime and in the morning; quiet from 22:00."""
    freezer.move_to(_at(16, 54))
    for room in ROOMS:
        hass.states.async_set(f"binary_sensor.{room}", "off", {"device_class": "motion"})
    hass.states.async_set("light.lounge", "off")
    hass.states.async_set("switch.speakers", "on")
    hass.states.async_set("switch.kettle", "off")
    rt = SimpleNamespace(timeline=Mock(), speech=SimpleNamespace(
        quiet_hours_now=lambda: not 8 <= dt_util.now().hour < 22))
    s = Sleep(hass, "t", {
        "inside_sensors": [f"binary_sensor.{r}" for r in ROOMS],
        "sleep_actions": [{"action": "switch.turn_off", "target": {"entity_id": ["switch.speakers"]}}],
        "wake_actions": [ECHOS, KETTLE]}, lambda: rt)
    s._store = Mock()
    s.ran, s.events = [], []

    async def ran(_hass, actions, name):
        s.ran.append((name, actions))

    unsubs = [hass.bus.async_listen(EVENT_STATE_CHANGED, s._changed),
              hass.bus.async_listen(EVENT_SLEEP, lambda e: s.events.append(e.data))]
    with (patch("custom_components.sentient.sleep.area_of", lambda _h, e: e.split(".")[1]),
          patch("custom_components.sentient.shortcuts.async_run_actions", ran)):
        yield s
    for unsub in unsubs:
        unsub()


async def _move(hass, *rooms) -> None:
    for state in ("off", "on"):
        for room in rooms:
            hass.states.async_set(f"binary_sensor.{room}", state, {"device_class": "motion"})
            await hass.async_block_till_done()


async def _goodnight(hass, house) -> None:
    house.routine_ran("goodnight")
    await hass.async_block_till_done()
    assert house.asleep


async def test_an_early_goodnight_ends_when_people_are_still_up(hass: HomeAssistant, freezer, house) -> None:
    await _goodnight(hass, house)
    freezer.move_to(_at(17, 0))
    await _move(hass, *ROOMS)
    assert house.asleep  # on their way to bed, for all it knows
    freezer.move_to(_at(17, 30))
    await _move(hass, "hall", "kitchen")
    assert house.asleep  # two rooms could be a cat
    await _move(hass, "lounge")
    assert not house.asleep
    assert house.history == []  # nobody's bedtime is 16:54
    assert house.events[-1]["morning"] is False
    # the speakers it switched off come back on; the kettle is for mornings
    assert house.ran[-1] == ("morning", [ECHOS])


async def test_two_rooms_and_a_light_by_hand_will_do(hass: HomeAssistant, freezer, house) -> None:
    await _goodnight(hass, house)
    freezer.move_to(_at(18, 0))
    # an automation's light says nothing
    hass.states.async_set("light.lounge", "on", context=Context(parent_id="automation"))
    await _move(hass, "hall")
    assert house.asleep
    hass.states.async_set("light.lounge", "off")
    # nor does Sentient's own
    with patch("custom_components.sentient.sleep.is_own", return_value=True):
        hass.states.async_set("light.lounge", "on")
        await _move(hass, "hall")
        assert house.asleep
        hass.states.async_set("light.lounge", "off")
        await hass.async_block_till_done()
    hass.states.async_set("light.lounge", "on")
    await _move(hass, "hall")
    assert not house.asleep


async def test_near_bedtime_or_in_quiet_hours_it_stays_asleep(hass: HomeAssistant, freezer, house) -> None:
    house.history = [{"slept": _at(21, 30, d).isoformat(), "woke": _at(7, 30, d + 1).isoformat()} for d in (15, 16, 17)]
    freezer.move_to(_at(19, 50))
    await _goodnight(hass, house)
    freezer.move_to(_at(20, 40))  # within an hour of the usual 21:30
    await _move(hass, *ROOMS)
    freezer.move_to(_at(23, 30))
    await _move(hass, *ROOMS)
    assert house.asleep and len(house.history) == 4


async def test_a_usual_bedtime_after_midnight_counts_as_late(hass: HomeAssistant, freezer, house) -> None:
    house.history = [{"slept": _at(0, 30, d).isoformat(), "woke": _at(7, 30, d).isoformat()} for d in (15, 16, 17)]
    await _goodnight(hass, house)
    freezer.move_to(_at(21, 30))
    await _move(hass, *ROOMS)
    assert not house.asleep and len(house.history) == 3


async def test_a_second_goodnight_is_the_real_bedtime(hass: HomeAssistant, freezer, house) -> None:
    await _goodnight(hass, house)
    freezer.move_to(_at(23, 15))
    house.routine_ran("goodnight")
    assert house.asleep and dt_util.as_local(dt_util.parse_datetime(house.since)) == _at(23, 15)
    assert [h["slept"] for h in house.history] == [house.since]
    freezer.move_to(_at(7, 30, 23))
    await _move(hass, "hall", "kitchen")
    assert not house.asleep and house.events[-1]["morning"] is True
    assert "woke" in house.history[0] and house.ran[-1] == ("morning", [ECHOS, KETTLE])


async def test_cleared_by_hand_in_the_evening_is_no_night_either(hass: HomeAssistant, freezer, house) -> None:
    await _goodnight(hass, house)
    freezer.move_to(_at(19, 30))
    await house.async_set(False, "set by hand")
    assert house.history == [] and house.ran[-1] == ("morning", [ECHOS, KETTLE])  # asked for: everything runs


async def test_still_asleep_from_last_night_after_noon(hass: HomeAssistant, freezer, house) -> None:
    """Everyone out all morning: coming home at three isn't getting up, but the house isn't asleep either."""
    freezer.move_to(_at(23, 0, 21))
    await _goodnight(hass, house)
    freezer.move_to(_at(15, 0))
    await _move(hass, "lounge", "hall", "kitchen")
    assert not house.asleep and house.events[-1]["morning"] is False
    assert len(house.history) == 1 and "woke" not in house.history[0]


async def test_sensors_coming_back_after_a_restart_arent_movement(hass: HomeAssistant, freezer, house) -> None:
    await _goodnight(hass, house)
    freezer.move_to(_at(18, 0))
    for room in ROOMS:
        for state in ("unavailable", "on"):
            hass.states.async_set(f"binary_sensor.{room}", state, {"device_class": "motion"})
            await hass.async_block_till_done()
    assert house.asleep


async def test_what_bedtime_changed_is_remembered_across_a_restart(hass: HomeAssistant, house) -> None:
    await _goodnight(hass, house)
    saved = house._store.async_delay_save.call_args[0][0]()
    assert saved["before"] == {"switch.speakers": "on"}
    again = Sleep(hass, "t", house.options, house._rt)
    again._store = Mock(async_load=_loads(saved))
    await again.async_start()
    assert again._undo_bedtime() == [ECHOS]
    again.async_stop()


async def test_speakers_already_off_before_bedtime_stay_off(hass: HomeAssistant, freezer, house) -> None:
    hass.states.async_set("switch.speakers", "off")
    await _goodnight(hass, house)
    freezer.move_to(_at(17, 30))
    await _move(hass, *ROOMS)
    assert not house.asleep and [n for n, _ in house.ran] == ["bedtime"]


def test_only_plain_entities_can_be_put_back() -> None:
    assert _targets({"action": "light.turn_off", "entity_id": "light.a, light.b"}) == {"light.a", "light.b"}
    assert _targets({"service": "light.turn_off", "data": {"entity_id": ["light.a"]}}) == {"light.a"}
    assert not _targets({"action": "light.turn_off", "target": {"area_id": "hall", "entity_id": "light.a"}})
    assert not _targets({"action": "light.turn_off", "target": {"entity_id": "{{ x }}"}})
    assert not _targets({"delay": 5}) and not _targets("nothing")


async def test_an_evening_end_gives_no_morning_card_or_briefing(hass: HomeAssistant) -> None:
    from tests.test_mind import _setup

    rt = (await _setup(hass)).runtime_data
    with patch.object(type(rt.screen), "async_morning") as card:
        hass.bus.async_fire(EVENT_SLEEP, {"asleep": False, "why": "", "morning": False})
        await hass.async_block_till_done()
        assert not card.called
        hass.bus.async_fire(EVENT_SLEEP, {"asleep": False, "why": "", "morning": True})
        await hass.async_block_till_done()
        assert card.called == rt.screen.enabled


async def test_a_quiet_spell_after_getting_up_isnt_bedtime_again(hass: HomeAssistant, freezer, house) -> None:
    """24 Dec: asleep and awake several times in one morning, about 21 minutes after each time it woke."""
    house.options["house_sleep"] = True
    freezer.move_to(_at(5, 30, 23))
    await _move(hass, *ROOMS)
    for room in ROOMS:
        hass.states.async_set(f"binary_sensor.{room}", "off", {"device_class": "motion"})
    house.history = [{"slept": _at(22, 30).isoformat(), "woke": _at(5, 30, 23).isoformat()}]
    freezer.move_to(_at(5, 55, 23))
    house._tick(dt_util.utcnow())
    await hass.async_block_till_done()
    assert not house.asleep
    freezer.move_to(_at(6, 35, 23))  # an hour of nothing: they did go back to bed
    house._tick(dt_util.utcnow())
    await hass.async_block_till_done()
    assert house.asleep


async def test_a_quiet_evening_still_ends_after_the_usual_time(hass: HomeAssistant, freezer, house) -> None:
    house.options["house_sleep"] = True
    house.history = [{"slept": _at(22, 30, 21).isoformat(), "woke": _at(6, 0).isoformat()}]
    freezer.move_to(_at(22, 5))
    await _move(hass, *ROOMS)
    for room in ROOMS:
        hass.states.async_set(f"binary_sensor.{room}", "off", {"device_class": "motion"})
    freezer.move_to(_at(22, 40))
    house._tick(dt_util.utcnow())
    await hass.async_block_till_done()
    assert house.asleep
