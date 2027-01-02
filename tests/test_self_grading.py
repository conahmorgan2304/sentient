"""Grade its own answers: plain statements about devices checked against what the house recorded."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest

from custom_components.sentient.grading import async_grade, claims
from custom_components.sentient.memory import MemoryStore
from custom_components.sentient.reliability import Reliability


async def test_a_room_named_like_a_device_is_not_a_claim(hass: HomeAssistant) -> None:
    await _house(hass)
    hass.states.async_set("light.kitchen_room", "off", {"friendly_name": "Kitchen"})
    async_expose_entity(hass, "conversation", "light.kitchen_room", True)
    assert claims(hass, "The heating in the kitchen is on.") == []
    assert claims(hass, "The kitchen is off.") == [("light.kitchen_room", "off")]


async def _house(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door sensor", "device_class": "door"})
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen light"})
    hass.states.async_set("light.kitchen_lamp", "off", {"friendly_name": "Kitchen lamp"})
    hass.states.async_set("binary_sensor.hall_motion", "off", {"friendly_name": "Hall motion", "device_class": "motion"})
    for eid in ("binary_sensor.back_door", "light.kitchen", "light.kitchen_lamp", "binary_sensor.hall_motion"):
        async_expose_entity(hass, "conversation", eid, True)


@pytest.mark.parametrize("text,found", [
    ("The back door's closed.", [("binary_sensor.back_door", "off")]),
    ("The back door is open, and it's raining.", [("binary_sensor.back_door", "on")]),
    ("The kitchen light is on. The kitchen lamp is off.", [("light.kitchen", "on"), ("light.kitchen_lamp", "off")]),
    ("Is the kitchen light on?", []),  # a question
    ("If the back door is open, I'll tell you.", []),  # a condition
    ("The back door isn't open.", []),  # a negation: left alone
    ("I've turned the kitchen light off.", []),  # an action report, checked when it happens
    ("The kitchen light and the kitchen lamp are on.", [("light.kitchen_lamp", "on")]),  # said of the lamp itself
    ("The heating in the kitchen light's room is on.", []),  # "on" isn't said of the kitchen light
    ("The kitchen light is on and the back door's open.", []),  # two devices: not plain enough
    ("The back door was open earlier.", []),  # the past
    ("Hall motion is on.", []),  # not a door, light, switch or lock
])
async def test_what_counts_as_a_plain_statement(hass: HomeAssistant, text, found) -> None:
    await _house(hass)
    assert claims(hass, text) == found


@pytest.fixture
async def rt(hass: HomeAssistant):
    await _house(hass)
    memory = MemoryStore(hass, "grading")
    memory._save = Mock()
    reliability = Reliability(hass, "grading", {})
    reliability._save = Mock()
    at = (dt_util.utcnow() - timedelta(hours=2)).isoformat()
    episodes = [{"room": "Kitchen", "start": at, "turns": [
        {"who": "them", "text": "Is the back door shut?", "at": at},
        {"who": "me", "text": "Yes, the back door's closed.", "at": at},
        {"who": "them", "text": "And the kitchen light?", "at": at},
        {"who": "me", "text": "The kitchen light is on.", "at": at},
        {"who": "me", "text": "The kitchen lamp is off.", "text_without_time": True},  # kept before turns had a time
    ]}]
    return SimpleNamespace(options={"self_grading": True}, memory=memory, reliability=reliability, timeline=Mock(),
                           conversations=SimpleNamespace(recent=Mock(return_value=episodes)))


async def test_a_wrong_answer_is_logged_and_becomes_a_lesson(hass: HomeAssistant, rt) -> None:
    history = {"binary_sensor.back_door": ("on", "on"), "light.kitchen": ("on", "on")}

    async def states_at(hass, entity_ids, when):
        return {e: history[e] for e in entity_ids}

    with patch("custom_components.sentient.grading._states_at", side_effect=states_at):
        result = await async_grade(hass, rt)
    assert result["checked"] == result["attempted"] == 2
    assert result["confirmed_wrong"] == 1 and result["unverified"] == 0
    assert [w["entity_id"] for w in result["wrong"]] == ["binary_sensor.back_door"]
    record = rt.reliability.records[0]
    assert record["problems"] == [{"kind": "wrong_state", "detail": "Back door sensor was on, not off"}]
    assert record["asked"] == "Is the back door shut?" and record["room"] == "Kitchen"
    assert result["lessons"] == ["Check the back door sensor on the device before saying whether it's open or closed."]
    assert rt.memory.items[0].category == "correction"
    summary = rt.reliability.summary()
    assert {"kind": "wrong_state", "label": "Said something was on, off, open or closed when it wasn't", "count": 1} in summary["counts"]
    with patch("custom_components.sentient.grading._states_at", side_effect=states_at):
        again = await async_grade(hass, rt)
    assert again["wrong"] == [] and len(rt.reliability.records) == 1  # the same night checked twice counts once
    assert again["confirmed_wrong"] == 1  # deduplication is not a pass
    assert rt.timeline.add.call_args.args[1] == "Self-grading: 1 right, 1 wrong, 0 not verified"


async def test_a_device_still_catching_up_is_not_a_mistake(hass: HomeAssistant, rt) -> None:
    history = {"binary_sensor.back_door": ("on", "off"), "light.kitchen": ("unavailable", None)}

    async def states_at(hass, entity_ids, when):
        return {e: history[e] for e in entity_ids}

    with patch("custom_components.sentient.grading._states_at", side_effect=states_at):
        result = await async_grade(hass, rt)
    assert result["wrong"] == [] and not rt.reliability.records
    assert result["checked"] == 0 and result["unverified"] == 2
    assert rt.timeline.add.call_args.args[1] == "Self-grading: 0 right, 0 wrong, 2 not verified"


async def test_nothing_when_off(hass: HomeAssistant, rt) -> None:
    rt.options["self_grading"] = False
    assert "skipped" in await async_grade(hass, rt)
    rt.options["self_grading"] = True
    rt.reliability.options = {"reliability_log": False}
    assert "skipped" in await async_grade(hass, rt)


@pytest.mark.parametrize("observation", [("on", None), ("on", "unknown"), ("on", "unavailable"),
                                        ("on", "opening"), ("opening", "opening"), ("on", "off"), ("off", "on")])
async def test_incomplete_or_changing_observations_are_neither_pass_nor_lesson(hass, rt, observation):
    with patch("custom_components.sentient.grading._states_at", return_value={
        "binary_sensor.back_door": observation, "light.kitchen": ("on", "on"),
    }):
        result = await async_grade(hass, rt)
    assert result["checked"] == 1 and result["unverified"] == 1 and result["confirmed_wrong"] == 0
    assert not result["wrong"] and not rt.memory.items and not rt.reliability.records
    assert rt.timeline.add.call_args.args[1] == "Self-grading: 1 right, 0 wrong, 1 not verified"


async def test_recorder_read_failure_is_unverified(hass, rt):
    with patch("custom_components.sentient.grading._states_at", side_effect=RuntimeError("recorder not ready")):
        result = await async_grade(hass, rt)
    assert result["checked"] == 0 and result["unverified"] == 2 and not rt.memory.items
    assert rt.timeline.add.call_args.args[1] == "Self-grading: 0 right, 0 wrong, 2 not verified"


@pytest.mark.parametrize("without_offset", [False, True])
async def test_unsettled_or_unqualified_time_cannot_be_queried_as_history(hass, rt, without_offset):
    now = (dt_util.utcnow().replace(tzinfo=None) if without_offset else dt_util.utcnow()).isoformat()
    for episode in rt.conversations.recent.return_value:
        for turn in episode["turns"]:
            if "at" in turn:
                turn["at"] = now
    with patch("custom_components.sentient.grading._states_at") as read:
        result = await async_grade(hass, rt)
    read.assert_not_awaited()
    assert result["checked"] == 0 and result["unverified"] == 2 and not rt.memory.items


async def test_self_grading_outcome_has_a_local_translation(hass):
    from custom_components.sentient.phrases import async_load, translate

    await async_load(hass, "pl")
    assert translate("Self-grading: 1 right, 2 wrong, 3 not verified", "pl") == (
        "Samoocena: 1 poprawnych, 2 błędnych, 3 niezweryfikowanych")


def test_the_room_tracker_wording_of_an_instant_answer_is_marked_right():
    """1 Jan: the house's own answer "The room tracker reports ... in the Kitchen." was marked wrong."""
    from custom_components.sentient.selftest import _room_answer

    labels = {"Kitchen", "Bedroom"}
    assert _room_answer("The room tracker reports Alex's phone in the Kitchen.", {"Kitchen"}, labels, "Alex's phone")
    assert not _room_answer("The room tracker reports Alex's phone in the Bedroom.", {"Kitchen"}, labels, "Alex's phone")
    assert not _room_answer("The room tracker reports Alex's phone not in the Kitchen.", {"Kitchen"}, labels, "Alex's phone")

def test_room_tracker_case_variations_do_not_create_fake_ambiguity():
    from custom_components.sentient.selftest import _room_answer

    seen = {"Kitchen"}
    labels = {"kitchen", "Bedroom", "Upper Kitchen"}
    tracker = "Conah's phone"
    assert _room_answer("The room tracker reports Conah's phone in the Kitchen.", seen, labels, tracker)
    assert _room_answer("The room tracker reports Conah’s phone in the kitchen.", {"kitchen"}, {"Kitchen"}, tracker)
    for wrong in ("The room tracker reports Conah's phone in the Bedroom.",
                  "The room tracker reports Conah's phone not in the Kitchen.",
                  "The room tracker reports Conah's phone in the Upper Kitchen.",
                  "The room tracker reports Conah's phone in the Kitchen?",
                  "The room tracker reports Conah's phone in the Kitchen or Bedroom.",
                  "The room tracker reports Conah's phone in the Kitchen, but it is unavailable."):
        assert not _room_answer(wrong, seen, labels, tracker)
    assert not _room_answer("In the Kitchen.", seen, labels | {"The Kitchen"}, tracker)
