"""A speaker that half heard a sentence gets "Sorry, I didn't catch that." with no AI call.

Live 19 Dec at 14:13 a speaker turned something into "I'm all I'm thinking about is I." The AI answered it like a
remark and the speaker kept listening. These tests use the real Sentient agent with an AI that must not be asked.
"""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry, intent
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import mishear
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.conversation_quality import ConversationQuality
from tests.test_phase3 import _setup

AI_SAID = "The AI handled it."


@pytest.mark.parametrize("text", [
    "I'm all I'm thinking about is I.",  # the live case
    "Turn on the light and",
    "Can you turn off the",
    "Set a timer for my",
    "um",
    "Uh, erm.",
    "Sorry, I",
])
def test_half_heard(text):
    assert mishear.unclear(text, "en") is True
    assert mishear.unclear(text, "en-GB") is True


@pytest.mark.parametrize("text", [
    "Who am I?",
    "Who am I",  # a question may end on "I", even without its question mark
    "Shall I",
    "Play Lady A",  # a name: "A" in capitals after other words
    "Turn on light A",
    "What's this for",
    "Turn off the kitchen light",
    "Sofia died. Flump.",  # odd, but it doesn't stop mid-sentence: the AI gets it
    "Thanks",
    "",
    "   ",
    "...",
])
def test_said_in_full(text):
    assert mishear.unclear(text, "en") is False


def test_english_only():
    assert mishear.unclear("Turn on the light and", "de") is False
    assert mishear.unclear("um", "fr-FR") is False
    assert mishear.unclear("Turn on the light and", None) is True  # no language given: the house default


async def _house(hass: HomeAssistant, **options):
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    provider = MockConfigEntry(domain="openai_conversation", options={"llm_hass_api": ["assist"]})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create("conversation", provider.domain, "test", config_entry=provider).entity_id
    entry = await _setup(hass, voice_agent=provider_id, conversation_sessions=True, **options)
    agent_id = registry.async_get_entity_id("conversation", entry.domain, f"{entry.entry_id}_voice")
    return entry, agent_id


async def _say(hass: HomeAssistant, agent_id: str, text: str, *, device_id: str | None = "kitchen",
               conversation_id: str | None = None):
    asked = []

    async def model(self, agent, user_input):
        asked.append(user_input.text)
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech(AI_SAID)
        return conversation.ConversationResult(response=reply)

    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
            patch("custom_components.sentient.verify.WINDOW", 0.2), \
            patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
        result = await conversation.async_converse(hass, text, conversation_id, Context(), language="en",
                                                   agent_id=agent_id, device_id=device_id)
    return result, asked


async def test_a_half_heard_request_is_asked_again_without_the_ai(hass: HomeAssistant):
    entry, agent_id = await _house(hass, voice_timing_diagnostics=True)
    result, asked = await _say(hass, agent_id, "I'm all I'm thinking about is I.")
    assert asked == []  # no AI call
    assert result.response.speech["plain"]["speech"] == mishear.REPLY
    assert result.continue_conversation is False  # the microphone closes: the person just asks again
    summary = entry.runtime_data.conversation_quality.summary()
    assert summary["misheard"] == 1 and summary["turns"] == 1
    # a sentence said in full still goes to the AI, and isn't counted
    result, asked = await _say(hass, agent_id, "Tell me something interesting")
    assert asked == ["Tell me something interesting"]
    assert entry.runtime_data.conversation_quality.summary()["misheard"] == 1


async def test_typed_text_is_never_misheard(hass: HomeAssistant):
    _entry, agent_id = await _house(hass)
    result, asked = await _say(hass, agent_id, "Turn on the light and", device_id=None)
    assert asked == ["Turn on the light and"]
    assert result.response.speech["plain"]["speech"] != mishear.REPLY


async def test_an_answer_to_a_question_the_house_asked_is_left_alone(hass: HomeAssistant):
    _entry, agent_id = await _house(hass)
    with patch.object(BackedUpAgent, "_house_question", return_value="Shall I turn the heating on?"):
        result, asked = await _say(hass, agent_id, "Yes and")
    assert asked == ["Yes and"]
    assert result.response.speech["plain"]["speech"] != mishear.REPLY


async def test_an_answer_to_what_the_voice_just_said_is_left_alone(hass: HomeAssistant):
    _entry, agent_id = await _house(hass)
    with patch.object(BackedUpAgent, "_last_said", return_value="Which light, the kitchen or the landing?"):
        result, asked = await _say(hass, agent_id, "the")
    assert asked == ["the"]
    assert result.response.speech["plain"]["speech"] != mishear.REPLY


async def test_the_switch_turns_it_off(hass: HomeAssistant):
    _entry, agent_id = await _house(hass, mishear_guard=False)
    result, asked = await _say(hass, agent_id, "I'm all I'm thinking about is I.")
    assert asked == ["I'm all I'm thinking about is I."]
    assert result.response.speech["plain"]["speech"] == AI_SAID


async def test_the_mind_page_count(hass: HomeAssistant):
    quality = ConversationQuality(hass, "e1")
    await quality.async_load()
    quality.record(text="um", reply=mishear.REPLY, carried=False, asked_back=False, error=False, misheard=True)
    quality.record(text="Thanks", reply="You're welcome.", carried=False, asked_back=False, error=False)
    assert quality.summary()["misheard"] == 1
    assert ConversationQuality(hass, "e2").summary()["misheard"] == 0
