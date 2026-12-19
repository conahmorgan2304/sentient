"""A plain "yes" to a question Sentient asked itself is an answer, not consent to nothing.

Live 18 Dec 10:45: curiosity asked on the kitchen speaker "Was the living room heater turned on manually at around five
to three this morning?". The reply "Yes." got "There is no prepared action to confirm. Please tell me exactly what you
want me to do." A curiosity question opens a new conversation through start_conversation, so the voice session had
never heard it and treated the yes as a bare confirmation. The question the satellite was handed also told the AI "if
they say yes, do it with your tools", which is wrong for a question that isn't an offer.
"""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from tests.test_trust import _setup
from tests.test_voice_sessions_control import agent, request, response

QUESTION = "Was the living room heater turned on manually at around five to three this morning?"


def _speech(question: str | None):
    asked = {"assist_satellite.kitchen": question} if question else {}
    return SimpleNamespace(guest_mode=False, async_take_answer=AsyncMock(return_value=None),
                           open_question=lambda satellite: asked.get(satellite))


async def test_yes_to_a_curiosity_question_reaches_the_voice(hass: HomeAssistant) -> None:
    obj, rt = agent(hass, {"conversation_sessions": True, "voice_agent": "conversation.primary"})
    rt.speech = _speech(QUESTION)
    yes = replace(request("Yes.", cid="fresh"), satellite_id="assist_satellite.kitchen")
    with patch.object(obj, "_converse", AsyncMock(return_value=response("Thanks, I'll remember that."))) as provider:
        result = await obj.async_process(yes)
    assert "no prepared action" not in result.response.speech["plain"]["speech"]
    provider.assert_awaited_once()


async def test_yes_with_no_question_asked_is_still_refused(hass: HomeAssistant) -> None:
    obj, rt = agent(hass, {"conversation_sessions": True, "voice_agent": "conversation.primary"})
    rt.speech = _speech(None)
    yes = replace(request("Yes.", cid="fresh"), satellite_id="assist_satellite.kitchen")
    with patch.object(obj, "_converse", AsyncMock()) as provider:
        result = await obj.async_process(yes)
    assert "no prepared action" in result.response.speech["plain"]["speech"]
    provider.assert_not_awaited()


async def test_yes_to_a_house_offer_without_a_handler_is_still_not_consent(hass: HomeAssistant) -> None:
    """Only questions count. An offer ("Shall I…") still needs a prepared action, as before."""
    obj, rt = agent(hass, {"conversation_sessions": True, "voice_agent": "conversation.primary"})
    rt.speech = _speech("Shall I turn the hallway light off?")
    yes = replace(request("Yes.", cid="fresh"), satellite_id="assist_satellite.kitchen")
    with patch.object(obj, "_converse", AsyncMock()) as provider:
        result = await obj.async_process(yes)
    assert "no prepared action" in result.response.speech["plain"]["speech"]
    provider.assert_not_awaited()


async def test_the_house_remembers_what_it_asked_on_each_speaker(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    started = async_mock_service(hass, "assist_satellite", "start_conversation")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        result = await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], source="curious",
                                        extra_prompt="Save what you learn.")
    assert result.spoken
    assert speech.open_question("assist_satellite.kitchen") == QUESTION
    assert speech.open_question("assist_satellite.bedroom") is None
    prompt = started[-1].data["extra_system_prompt"]
    assert "do it with your tools" not in prompt and "don't change any device" in prompt
    freezer.tick(timedelta(seconds=91))
    assert speech.open_question("assist_satellite.kitchen") is None


async def test_an_offer_keeps_its_do_it_prompt(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    started = async_mock_service(hass, "assist_satellite", "start_conversation")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask("Shall I turn the lamp on?", targets=["assist_satellite.kitchen"], source="service")
    assert "do it with your tools" in started[-1].data["extra_system_prompt"]


async def test_settings_changes_forget_open_questions(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    speech._asked["assist_satellite.kitchen"] = {"until": dt_util.utcnow() + timedelta(seconds=60), "asked": QUESTION}
    hass.config_entries.async_update_entry(entry, options={**entry.options, "verbose": False})
    await hass.async_block_till_done()
    assert entry.runtime_data.speech.open_question("assist_satellite.kitchen") is None
