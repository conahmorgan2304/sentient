"""Truth check before speaking: an AI-written device statement the house contradicts is put right first."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient import truth


@pytest.fixture
async def house(hass: HomeAssistant, freezer):
    assert await async_setup_component(hass, "homeassistant", {})
    for entity_id, state, attrs in (
        ("binary_sensor.back_door", "off", {"friendly_name": "Back Door", "device_class": "door"}),
        ("fan.purifier", "off", {"friendly_name": "Purifier"}),
        ("light.sams_lamp", "on", {"friendly_name": "Sam's lamp"}),
        ("lock.front_door", "locked", {"friendly_name": "Front door lock"}),
        ("switch.hidden", "off", {"friendly_name": "Hidden heater"}),
    ):
        hass.states.async_set(entity_id, state, attrs)
        async_expose_entity(hass, "conversation", entity_id, entity_id != "switch.hidden")
    freezer.tick(timedelta(minutes=5))  # every reading has stood for a while
    return hass


@pytest.mark.parametrize(("said", "expected"), [
    ("The back door is open.", "The back door is closed."),
    ("Morning. The purifier remains active. Bins go out tonight.",
     "Morning. The purifier is off. Bins go out tonight."),
    ("Sam's lamp is off, by the way.", "Sam's lamp is on."),
    ("The front door lock is unlocked.", "The front door lock is locked."),
])
async def test_a_wrong_statement_is_put_right(house, said, expected):
    text, fixes = truth.check(house, said, "en-GB")
    assert text == expected and len(fixes) == 1 and fixes[0]["said"] in said


@pytest.mark.parametrize("said", [
    "The back door is closed.",                       # true
    "If the back door is open, shall I tell you?",    # a question and an "if"
    "The back door was open earlier.",                # the past
    "The back door isn't open.",                      # a negation
    "The hidden heater is on.",                       # not exposed to the voice
    "The back door is open and the purifier is on.",  # two devices in one sentence
])
async def test_what_is_not_a_plain_present_statement_is_left_alone(house, said):
    assert truth.check(house, said, "en") == (said, [])


async def test_other_languages_and_fresh_changes_are_left_alone(house, freezer):
    assert truth.check(house, "The back door is open.", "fr")[1] == []
    house.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back Door", "device_class": "door"})
    freezer.tick(timedelta(seconds=5))  # just changed: it may still be catching up
    assert truth.check(house, "The back door is closed.", "en")[1] == []
    house.states.async_set("binary_sensor.back_door", "unavailable", {"friendly_name": "Back Door"})
    freezer.tick(timedelta(minutes=5))
    assert truth.check(house, "The back door is closed.", "en")[1] == []


async def test_the_briefing_is_checked_and_the_fix_noted(house, freezer):
    from tests.test_upkeep import _ai, _setup

    entry = await _setup(house)
    rt = entry.runtime_data
    said = async_mock_service(house, "assist_satellite", "announce")
    _ai(house, "Morning. The purifier remains active. The bins go out tonight.")
    freezer.tick(timedelta(minutes=1))
    with patch("custom_components.sentient.upkeep.gather_briefing", AsyncMock(return_value={"jobs": ["bins"]})):
        await rt.upkeep.async_speak_briefing()
    await house.async_block_till_done()
    assert said[-1].data["message"] == "Morning. The purifier is off. The bins go out tonight."
    record = rt.reliability.records[0]
    assert record["problems"][0]["kind"] == "put_right" and record["caught"]
    assert "remains active" in record["said"] and "The purifier is off." in record["problems"][0]["detail"]
    summary = rt.reliability.summary()
    assert summary["clean_rate"] is None  # caught before it was said: no turn counted as a mistake


async def test_the_voice_reply_is_checked_with_its_record(house):
    from homeassistant.components import conversation
    from homeassistant.helpers import intent

    from tests.test_voice_sessions_control import agent, request

    obj, rt = agent(house, {})
    response = intent.IntentResponse(language="en")
    response.async_set_speech("Yes. The back door is open.")
    result = conversation.ConversationResult(response=response, conversation_id="c1")
    obj._truth_check(request("Is the back door open?"), result)
    assert result.response.speech["plain"]["speech"] == "The back door is closed."  # the lone "Yes." goes too
