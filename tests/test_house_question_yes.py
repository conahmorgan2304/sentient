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
import pytest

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


async def test_new_open_question_replaces_earlier_callback_offer(hass: HomeAssistant):
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    previous = AsyncMock(return_value="Kettle switched on.")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask("Fancy a brew? Shall I put the kettle on?", targets=["assist_satellite.kitchen"], on_answer=previous)
        await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], source="curious")
    obj, rt = agent(hass, {"conversation_sessions": True, "voice_agent": "conversation.primary"})
    rt.speech = speech
    yes = replace(request("Yes.", cid="fresh"), satellite_id="assist_satellite.kitchen")
    with patch.object(obj, "_converse", AsyncMock(return_value=response("Thanks for letting me know."))) as provider:
        result = await obj.async_process(yes)
    previous.assert_not_awaited()
    provider.assert_awaited_once()
    assert result.response.speech["plain"]["speech"] == "Thanks for letting me know."


async def test_denied_callback_question_cannot_authorise_a_later_yes(hass: HomeAssistant):
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    handler = AsyncMock(return_value="Okay.")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], on_answer=handler)
    obj, rt = agent(hass, {"conversation_sessions": True, "voice_agent": "conversation.primary"})
    rt.speech = speech
    no = replace(request("No, thanks.", cid="fresh"), satellite_id="assist_satellite.kitchen")
    with patch.object(obj, "_converse", AsyncMock(return_value=response("Unrelated follow-up?"))) as provider:
        declined = await obj.async_process(no)
        yes = replace(request("Yes.", cid="later"), satellite_id="assist_satellite.kitchen")
        result = await obj.async_process(yes)
    handler.assert_awaited_once_with("no")
    provider.assert_not_awaited()
    assert not declined.continue_conversation and not result.continue_conversation
    assert "no prepared action" in result.response.speech["plain"]["speech"]


async def test_callback_answer_retires_only_its_own_question(hass: HomeAssistant):
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    handler = AsyncMock(return_value="Thanks.")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], on_answer=handler)
    # Other origin must not consume or change the kitchen question.
    assert await speech.async_take_answer("assist_satellite.bedroom", "yes") is None
    assert speech.open_question("assist_satellite.kitchen") == QUESTION
    assert await speech.async_take_answer("assist_satellite.kitchen", "yes") == "Thanks."
    assert speech.open_question("assist_satellite.kitchen") is None
    assert await speech.async_take_answer("assist_satellite.kitchen", "yes") is None
    handler.assert_awaited_once_with("yes")


async def test_callback_question_retired_by_unrelated_speech(hass: HomeAssistant):
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    handler = AsyncMock(return_value="Thanks.")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], on_answer=handler)
    assert await speech.async_take_answer("assist_satellite.kitchen", "The film starts at eight") is None
    assert speech.open_question("assist_satellite.kitchen") is None
    assert await speech.async_take_answer("assist_satellite.kitchen", "yes") is None
    handler.assert_not_awaited()


async def test_cancel_retires_noncallback_house_question(hass: HomeAssistant):
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], source="curious")
    obj, rt = agent(hass, {"conversation_sessions": True, "conversation_recovery": True, "voice_agent": "conversation.primary"})
    rt.speech = speech
    cancel = replace(request("cancel that", cid="fresh"), satellite_id="assist_satellite.kitchen")
    with patch.object(obj, "_converse", AsyncMock(return_value=response("Not a current question?"))) as provider:
        stopped = await obj.async_process(cancel)
        yes = replace(request("Yes.", cid="later"), satellite_id="assist_satellite.kitchen")
        result = await obj.async_process(yes)
    assert not stopped.continue_conversation and not result.continue_conversation
    assert speech.open_question("assist_satellite.kitchen") is None
    assert "no prepared action" in result.response.speech["plain"]["speech"]
    provider.assert_not_awaited()


async def test_new_noncallback_question_invalidates_inflight_language_classification(hass: HomeAssistant):
    entry = await _setup(hass, automatic_language=True)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    handler = AsyncMock(return_value="Okay.")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask("Fancy a brew?", targets=["assist_satellite.kitchen"], on_answer=handler)

        async def replacement(*_):
            await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], source="curious")
            return True

        with patch("custom_components.sentient.answers.classify", return_value=None), \
                patch("custom_components.sentient.sessions.is_conversation_end", return_value=False), \
                patch("custom_components.sentient.language.async_language_rejection", side_effect=replacement):
            reply = await speech.async_take_answer("assist_satellite.kitchen", "some words")
    assert reply == "That question is no longer open."
    handler.assert_not_awaited()
    assert speech.open_question("assist_satellite.kitchen") == QUESTION


async def test_guest_roundtrip_retires_previous_noncallback_question(hass: HomeAssistant):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask(QUESTION, targets=["assist_satellite.kitchen"], source="curious")
    set_guest_mode(hass, entry, True)
    set_guest_mode(hass, entry, False)
    obj, rt = agent(hass, {"conversation_sessions": True, "voice_agent": "conversation.primary"})
    rt.speech = speech
    yes = replace(request("Yes.", cid="later"), satellite_id="assist_satellite.kitchen")
    with patch.object(obj, "_converse", AsyncMock(return_value=response("Thanks for letting me know."))) as provider:
        result = await obj.async_process(yes)
    provider.assert_not_awaited()
    assert speech.open_question("assist_satellite.kitchen") is None
    assert "no prepared action" in result.response.speech["plain"]["speech"]
    assert not result.continue_conversation


@pytest.mark.parametrize('guest_stays_on', [True, False])
async def test_guest_transition_invalidates_inflight_language_answer(hass: HomeAssistant, guest_stays_on):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass, automatic_language=True)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    handler = AsyncMock(return_value="Okay.")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask("Fancy a brew?", targets=["assist_satellite.kitchen"], on_answer=handler)

    async def switched(*_):
        set_guest_mode(hass, entry, True)
        if not guest_stays_on:
            set_guest_mode(hass, entry, False)
        return True

    with patch("custom_components.sentient.answers.classify", return_value=None), \
            patch("custom_components.sentient.sessions.is_conversation_end", return_value=False), \
            patch("custom_components.sentient.language.async_language_rejection", side_effect=switched):
        reply = await speech.async_take_answer("assist_satellite.kitchen", "some words")
    assert reply == "That question is no longer open."
    handler.assert_not_awaited()
    assert speech.open_question("assist_satellite.kitchen") is None


async def test_active_guest_mode_refuses_pending_callback(hass: HomeAssistant):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    async_mock_service(hass, "assist_satellite", "start_conversation")
    set_guest_mode(hass, entry, True)
    handler = AsyncMock(return_value="Kettle switched on.")
    with patch.object(speech, "_wait_idle", AsyncMock()):
        await speech.async_ask("Fancy a brew?", targets=["assist_satellite.kitchen"], on_answer=handler)
    assert await speech.async_take_answer("assist_satellite.kitchen", "yes") == "That question is no longer open."
    assert speech.open_question("assist_satellite.kitchen") is None
    handler.assert_not_awaited()


async def test_guest_transition_during_question_preparation_cannot_recreate_old_receipt(hass: HomeAssistant):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    started = async_mock_service(hass, "assist_satellite", "start_conversation")
    handler = AsyncMock(return_value="Kettle switched on.")

    async def switching(_hass, _options, text, **_):
        set_guest_mode(hass, entry, True)
        set_guest_mode(hass, entry, False)
        return text

    with patch("custom_components.sentient.speech.async_announcement_language", side_effect=switching), \
            patch.object(speech, "_wait_idle", AsyncMock()):
        result = await speech.async_ask("Fancy a brew?", targets=["assist_satellite.kitchen"], on_answer=handler)
    assert not result.spoken and result.reason == "cancelled"
    assert not started
    assert speech.open_question("assist_satellite.kitchen") is None
    assert await speech.async_take_answer("assist_satellite.kitchen", "yes") is None
    handler.assert_not_awaited()
