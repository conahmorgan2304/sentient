"""Historical speech must wait for a real relevant tool result, not any tool."""
from unittest.mock import Mock, patch

import pytest
from homeassistant.helpers import llm

from custom_components.sentient import self_check
from custom_components.sentient.llm_api import HistoryTool
from tests.test_guarded_command_reply import assist  # noqa: F401

ASK = "What was the hallway light doing yesterday?"
CLAIM = "The hallway light switched off because a family member used its wall switch while they were passing through the room. The person had finished what they were doing."
CORRECT = "The record shows that the hallway light was switched off by an automation rather than by anyone using the wall switch."
HISTORY = llm.ToolInput("sentient_history", {"what": "hallway light", "hours": 24})
OTHER = llm.ToolInput("sentient_devices", {"query": "Desk Lamp", "mode": "status"})


async def _speak(hass, turn, question, *script):
    spoken = []
    tts = Mock(supports_streaming_input=True)

    def streaming(stream):
        async def read():
            async for piece in stream:
                spoken.append(piece)
        hass.async_create_task(read())

    tts.async_set_message_stream = Mock(side_effect=streaming)
    text, _, cid = await turn(question, *script, tts=tts)
    await hass.async_block_till_done()
    return text, "".join(spoken), tts, cid


@pytest.mark.parametrize("first", ["failed", "irrelevant"])
async def test_unsupplied_history_never_reaches_assist_speech(hass, assist, first):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(instant_answers=False, unified_evidence=False, evidence_investigation=False,
                      native_household_questions=False, stream_voice_replies=True, voice_self_check=True,
                      guarded_control=False)
    assert self_check.about_the_house(ASK)
    with patch.object(HistoryTool, "async_call", return_value={"error": "Recorder unavailable"}):
        text, streamed, tts, cid = await _speak(hass, turn, ASK, [HISTORY if first == "failed" else OTHER], CLAIM,
                                           [HISTORY], CLAIM)
    from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS
    from custom_components.sentient.reliability import _tool_outcome, tool_payload

    results = [item.as_dict() for item in hass.data[DATA_CHAT_LOGS][cid].content if item.role == "tool_result"]
    # Verify the fault was actually what was intended: not two versions of an
    # unavailable or misspelled tool. The unrelated result really read a lamp.
    first_result = next(item for item in results if _tool_outcome(item)[0] == (
        "sentient_history" if first == "failed" else "sentient_devices"))
    if first == "failed":
        assert _tool_outcome(first_result)[1]
    else:
        assert not _tool_outcome(first_result)[1] and tool_payload(first_result)["devices"]
    assert "a family member used its wall switch" not in streamed, (streamed, tts.async_set_message_stream.called)
    assert CLAIM not in text
    assert "don't have evidence" in text.casefold()
    assert provider.await_count == 4 and not actions
    assert not tts.async_set_message_stream.called


@pytest.mark.parametrize("recover", [False, True])
async def test_verified_history_is_spoken_and_valid_first_lookup_starts_early(hass, assist, recover):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(instant_answers=False, unified_evidence=False, evidence_investigation=False,
                      native_household_questions=False, stream_voice_replies=True, voice_self_check=True,
                      guarded_control=False)
    evidence = {"changes": [{"device": "Hallway light", "from": "on", "to": "off", "cause": "automation"}]}
    right = CORRECT + " Nobody needed to touch the switch."
    if recover:
        outcomes = [{"error": "Recorder unavailable"}, evidence]
        script = [[HISTORY], CLAIM, [HISTORY], right]
    else:
        outcomes = [evidence]
        script = [[HISTORY], right]
    with patch.object(HistoryTool, "async_call", side_effect=outcomes):
        text, streamed, tts, _ = await _speak(hass, turn, ASK, *script)
    assert "a family member used its wall switch" not in streamed
    assert text == right
    assert provider.await_count == (4 if recover else 2) and not actions
    if not recover:
        assert tts.async_set_message_stream.called and streamed.startswith(CORRECT)


async def test_normal_chat_still_streams_without_a_lookup(hass, assist):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(instant_answers=False, stream_voice_replies=True, voice_self_check=True, guarded_control=False)
    words = ("Rabbits keep warm by growing a thick winter coat and huddling together whenever the weather gets cold. "
             "Dry bedding also helps them stay warm.")
    text, streamed, tts, _ = await _speak(hass, turn, "How do rabbits stay warm?", words)
    assert text == words and tts.async_set_message_stream.called and streamed.startswith(words[:60])
    assert provider.await_count == 1 and not actions


@pytest.mark.parametrize("name,result,expected", [
    ("sentient_history", {"changes": []}, True),
    ("assist__sentient_history", {"changes": [{"device": "Lamp"}]}, True),
    ("sentient_history", {"error": "Unavailable", "changes": []}, False),
    ("sentient_history", {"success": False, "changes": []}, False),
    ("sentient_history", {"skipped": "context changed"}, False),
    ("sentient_history", {}, False),
    ("sentient_devices", {"devices": [{"name": "Lamp", "state": "on"}]}, False),
    ("sentient_run_routine", {"routine": "Lights on", "said": "Done"}, False),
    ("HassTurnOn", {"response_type": "action_done", "data": {"success": [{"name": "Lamp"}]}}, False),
    ("sentient_evidence", {"sources": {"ledger": {"available": False}}}, False),
    ("sentient_evidence", {"sources": {"ledger": {"available": True, "data": {"changes": []}}}}, True),
])
def test_historical_lookup_gate(name, result, expected):
    assert self_check.historical_lookup({"tool_name": name, "tool_result": result}) is expected


def test_error_envelope_cannot_authorise_history_even_with_useful_looking_data():
    assert not self_check.historical_lookup({
        "tool_name": "sentient_history",
        "result": {"error": True, "data": {"changes": []}},
        "tool_result": {"changes": []},
    })


def test_conflicting_result_envelopes_cannot_authorise_history():
    assert not self_check.historical_lookup({
        "tool_name": "sentient_history",
        "result": {"error": False, "data": {"changes": []}},
        "tool_result": {"error": "Unavailable"},
    })


async def test_action_receipt_is_not_history_and_action_is_not_repeated(hass):
    from tests.test_voice_self_check import Tool, _house, _say

    _, agent = await _house(hass, instant_answers=False, unified_evidence=False)
    calls = []

    async def act(_context):
        calls.append("once")

    said, sent, _ = await _say(hass, agent, ASK, [
        ([Tool(hass, "HassTurnOn", act)], "I've turned on the desk lamp. " + CLAIM),
    ])
    assert calls == ["once"] and len(sent) == 1
    assert "family member" not in said and "don't have evidence" in said
