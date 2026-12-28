"""Local speaker answers use the exact voice turn and bypass the AI agent."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.sentient.const import DEFAULT_BACKUP_AGENT
from custom_components.sentient.ground_control import KEY, SPEAKER_EVENT, VOICE_EVENT, GroundControl
from custom_components.sentient.speaker_identity import SPEAKER_FOR_TURN, VOICE_RECOGNITION_DOMAIN
from custom_components.sentient.voice_id import LAST_KEY, current_speaker, lookup
from tests.test_voice_sessions_control import agent, request, response


@pytest.mark.parametrize(
    ("phrase", "speaker_id", "name", "guest", "expected"),
    [
        ("Who’s speaking?", "profile-1", "Alex", False, "Your voice matches Alex's profile."),
        ("Can you tell me who you think is speaking to you right now?", None, None, False,
         "I couldn't match your voice to a profile this time."),
        ("Who is speaking?", "profile-1", "Alex", True, "Voice identification is unavailable in guest mode."),
    ],
)
async def test_local_identity_answer(hass, phrase, speaker_id, name, guest, expected):
    obj, runtime = agent(hass, {"conversation_sessions": True})
    runtime.speech = SimpleNamespace(guest_mode=guest)
    turn = request(phrase)
    lookup = Mock(return_value=SimpleNamespace(speaker_id=speaker_id, display_name=name,
                                              reason="matched" if speaker_id else "below_threshold"))
    hass.data[SPEAKER_FOR_TURN] = lookup

    with patch.object(obj, "_process_turn", new_callable=AsyncMock) as process:
        result = await obj.async_process(turn)

    lookup.assert_called_once_with(turn)
    process.assert_not_awaited()
    assert result.response.speech["plain"]["speech"] == expected
    assert result.conversation_id == turn.conversation_id
    assert not result.continue_conversation


@pytest.mark.parametrize(
    ("phrase", "guest", "expected"),
    [
        ("Can you tell who is speaking?", False, "I don't have a voice match for this request."),
        ("Do you know who's talking right now?", False, "I don't have a voice match for this request."),
        ("Who is speaking?", True, "Voice identification is unavailable in guest mode."),
    ],
)
async def test_identity_question_without_current_voice_match_skips_model(hass, phrase, guest, expected):
    obj, runtime = agent(hass, {"conversation_sessions": True, "voice_id": True})
    runtime.speech = SimpleNamespace(guest_mode=guest)
    turn = replace(request(phrase), device_id=None, satellite_id=None)
    hass.data[SPEAKER_FOR_TURN] = Mock(return_value=None)

    with patch.object(obj, "_process_turn", new_callable=AsyncMock) as process:
        result = await obj.async_process(turn)

    process.assert_not_awaited()
    assert result.response.speech["plain"]["speech"] == expected
    assert not result.continue_conversation


async def test_unbound_and_unrelated_requests_keep_normal_routing(hass):
    obj, _ = agent(hass, {})
    with patch.object(obj, "_process_turn", AsyncMock(return_value=response())) as process:
        await obj.async_process(request("Who is speaking?"))
        lookup = Mock(return_value=None)
        hass.data[SPEAKER_FOR_TURN] = lookup
        await obj.async_process(request("Who is speaking?"))
        await obj.async_process(request("Who is speaking on the radio?"))

    lookup.assert_called_once()
    assert process.await_count == 3


@pytest.mark.parametrize(
    ("method", "score", "settings", "candidate"),
    [
        ("voice", 0.634, {}, False),
        ("voice", 0.634, {"ground_control_min_score": 0.60}, True),
        ("wake_word", 0.554, {"ground_control_min_score": 0.50}, False),
        ("wake_word", 0.554, {"ground_control_min_score": 0.50, "ground_control_allow_wake_word": True}, True),
        ("wake_word", 0.572, {"ground_control_min_score": 0.50, "ground_control_allow_wake_word": True}, True),
    ],
)
async def test_ground_control_possible_matches_are_only_used_for_identity(hass, method, score, settings, candidate):
    options = {"ground_control": True, "ground_control_devices": ["kitchen"], "ground_control_share_name": True,
               "ground_control_personal_memories": True, **settings}
    obj, runtime = agent(hass, options)
    runtime.speech = SimpleNamespace(guest_mode=False)
    provider = hass.data[KEY] = GroundControl(hass)
    provider.configure(options)
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    turn = replace(request("Who is speaking?"), satellite_id="assist_satellite.kitchen")

    async def report():
        hass.bus.async_fire(VOICE_EVENT, {"device_id": "kitchen", "event_type": "started", "reason": "voice"})
        hass.bus.async_fire(SPEAKER_EVENT, {"device_id": "kitchen", "event_type": "recognized", "by": method,
                                           "score": score, "person": "person.alex"})
        await hass.async_block_till_done()

    async def answer(_turn):
        assert current_speaker.get() is None
        return response()

    try:
        await report()
        assert lookup(hass, options, turn) is None
        with patch.object(obj, "_process_turn", AsyncMock(side_effect=answer)) as process:
            await report()
            await obj.async_process(replace(turn, text="How is the weather?"))
            await report()
            result = await obj.async_process(turn)
            process.assert_awaited_once()
        assert result.response.speech["plain"]["speech"] == (
            "The kiosk detected a possible match for Alex." if candidate else "I don't have a voice match for this request."
        )
        assert LAST_KEY not in hass.data
    finally:
        provider.stop()


async def test_identity_question_invalidates_pending_confirmations(hass):
    obj, runtime = agent(hass, {"conversation_sessions": True})
    turn = request("Who is speaking?")
    session = runtime.sessions.get(turn)
    session.pending = {"summary": "turn on a device"}
    session.question = "Shall I turn it on?"
    runtime.alarm_confirmations = {(turn.conversation_id, turn.device_id, turn.context.user_id): object()}
    hass.data[SPEAKER_FOR_TURN] = Mock(return_value=SimpleNamespace(speaker_id="one", display_name="Alex", reason="matched"))

    await obj.async_process(turn)

    assert session.pending is None and not session.question
    assert not runtime.alarm_confirmations


def test_voice_adapter_is_not_a_downstream_ai_or_backup(hass):
    adapter = er.async_get(hass).async_get_or_create("conversation", VOICE_RECOGNITION_DOMAIN, "adapter")
    obj, _ = agent(hass, {"voice_agent": adapter.entity_id, "backup_agent": adapter.entity_id})
    hass.states.async_set(adapter.entity_id, "ready")

    assert obj.main_agent is None
    assert obj.backup_agent == DEFAULT_BACKUP_AGENT


@pytest.mark.parametrize("phrase", [
    "Uh, do you know who's speaking about the sound of my voice?",
    "Can you tell who I am by the way I'm speaking?",
    "Tell who I am by the way I'm speaking.",
    "Can you tell who's speaking right now by my voice?",
    "Can you identify me from my voice?",
    "Do you know who I am?",
    "Can you recognise my voice?",
    "Whose voice is this?",
])
@pytest.mark.parametrize("reason", ["below_threshold", "carried_over", "insufficient_speech", "ambiguous", "engine_unavailable"])
async def test_natural_identity_question_never_inherits_a_previous_match(hass, phrase, reason):
    obj, runtime = agent(hass, {"conversation_sessions": True, "voice_id": True})
    runtime.speech = SimpleNamespace(guest_mode=False)
    turn = request(phrase)
    # A carried name (or malformed result) must never become fresh evidence.
    hass.data[SPEAKER_FOR_TURN] = Mock(return_value=SimpleNamespace(
        speaker_id="old-profile", display_name="Alex", reason=reason))
    with patch.object(obj, "_process_turn", new_callable=AsyncMock) as process:
        result = await obj.async_process(turn)
    process.assert_not_awaited()
    assert result.response.speech["plain"]["speech"] == "I couldn't match your voice to a profile this time."


@pytest.mark.parametrize("phrase", [
    "Who is speaking on the radio?", "Who's speaking at the front door?",
    "Can you tell who's speaking in this recording?",
    "Who was speaking earlier?", "Who is speaking about the garden?",
])
def test_unrelated_speaker_questions_are_not_intercepted(phrase):
    from custom_components.sentient.speaker_identity import identity_question
    assert not identity_question(request(phrase))
