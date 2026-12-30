"""An exact named history question cannot be unlocked by a clearly different receipt."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.helpers import llm

from custom_components.sentient.llm_api import HistoryTool
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_speech_history_evidence import _speak

ASK = "What was the Desk Lamp doing yesterday?"
BAD = ("The desk lamp was switched off by a family member because they had finished reading in the room. "
       "They switched it off at the wall.")
GOOD = ("The records show the desk lamp was switched off by an automation after the room had stopped being used. "
        "That is what the device record reports.")
TOOL = llm.ToolInput("sentient_history", {"what": "Desk Lamp", "period": "yesterday", "hours": 24})
RIGHT = {"device": "Desk Lamp", "from": "yesterday at 00:00", "to": "at 00:00", "times_it_came_on": 1}


def _setup(assist):
    turn, provider, actions, _, expose, rt = assist
    expose("light.hallway_light", "Hallway light")
    rt.options.update(instant_answers=False, unified_evidence=False, evidence_investigation=False,
                      native_household_questions=False, stream_voice_replies=True, voice_self_check=True,
                      guarded_control=False)
    return turn, provider, actions


@pytest.mark.parametrize("receipt", [
    {"device": "Hallway light", "from": "yesterday at 00:00", "to": "at 00:00", "times_it_came_on": 1},
    {"device": "Desk Lamp", "from": "at 00:00", "to": "now", "times_it_came_on": 1},
    {"changes": [{"device": "Hallway light", "entity_id": "light.hallway_light",
                  "from": "on", "to": "off", "caused_by": "person"}], "hours": 24},
], ids=["wrong-device", "wrong-day", "wrong-ledger-target"])
async def test_mismatched_receipt_never_reaches_assist_tts(hass, assist, receipt):
    turn, provider, actions = _setup(assist)
    from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS
    from custom_components.sentient.reliability import _tool_outcome, tool_payload

    wrong_tool = llm.ToolInput("sentient_history", {
        "what": receipt.get("device", "Hallway light"),
        "period": "today" if receipt.get("to") == "now" else "yesterday", "hours": 24,
    })
    with patch.object(HistoryTool, "async_call", return_value=receipt):
        text, streamed, tts, cid = await _speak(hass, turn, ASK, [wrong_tool], BAD, [wrong_tool], BAD)
    results = [item.as_dict() for item in hass.data[DATA_CHAT_LOGS][cid].content if item.role == "tool_result"]
    assert results and all(not _tool_outcome(row)[1] and tool_payload(row) == receipt for row in results)
    assert "family member" not in streamed, (streamed, tts.async_set_message_stream.called)
    assert "family member" not in text and "don't have evidence" in text
    assert provider.await_count == 4 and not actions
    assert not tts.async_set_message_stream.called


async def test_matching_receipt_still_starts_early(hass, assist):
    turn, provider, actions = _setup(assist)
    with patch.object(HistoryTool, "async_call", return_value=RIGHT):
        text, streamed, tts, _ = await _speak(hass, turn, ASK, [TOOL], GOOD)
    assert text == GOOD
    assert tts.async_set_message_stream.called and streamed.startswith(GOOD[:60])
    assert provider.await_count == 2 and not actions


async def test_wrong_scope_can_recover_once_to_matching_history(hass, assist):
    turn, provider, actions = _setup(assist)
    wrong = {**RIGHT, "device": "Hallway light"}
    with patch.object(HistoryTool, "async_call", side_effect=[wrong, RIGHT]):
        text, streamed, _, _ = await _speak(hass, turn, ASK, [TOOL], BAD, [TOOL], GOOD)
    assert text == GOOD and "family member" not in streamed
    assert provider.await_count == 4 and not actions


async def test_alias_collision_and_uncertain_scope_do_not_invent_mismatch(hass, assist):
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.history_scope import mismatched, requested

    _setup(assist)
    now = dt_util.utcnow()
    registry = er.async_get(hass)
    lamp = registry.async_get_or_create("light", "test", "scope_lamp", suggested_object_id="scope_lamp")
    registry.async_update_entity(lamp.entity_id, aliases={"Reading lamp"})
    hass.states.async_set(lamp.entity_id, "off", {"friendly_name": "Scope Lamp"})
    scope = requested(hass, "How many times did the Reading lamp switch on yesterday?", now)
    assert scope and scope.entity_id == lamp.entity_id and scope.day == "yesterday"
    right = {**RIGHT, "device": "Scope Lamp"}
    assert not mismatched(hass, scope, {**right, "device": "Reading lamp"}, now)
    assert not mismatched(hass, scope, {**right, "device": "A former unrecognised name"}, now)
    assert not mismatched(hass, scope, {"changes": []}, now)
    assert not mismatched(hass, scope, {"changes": [{"entity_id": "light.old_renamed_lamp"}]}, now)
    assert not mismatched(hass, scope, {**right, "entity_id": "light.old_renamed_lamp"}, now)
    assert not mismatched(hass, scope, {"changes": [{"entity_id": "light.hallway_light"},
                                                   {"entity_id": lamp.entity_id}]}, now)
    assert not mismatched(hass, scope, {"changes": [{"entity_id": "light.hallway_light"},
                                                   {"device": "Unrecognised name"}]}, now)
    assert not mismatched(hass, scope, {**right, "from": "yesterday at 21:00", "to": "now"}, now)
    assert not mismatched(hass, scope, {**right, "from": "at 00:00", "to": "now"},
                          now + timedelta(days=1))
    # An identical alias on a second device makes the intended name ambiguous.
    other = registry.async_get_or_create("light", "test", "hall", suggested_object_id="hallway_light")
    registry.async_update_entity(other.entity_id, aliases={"Reading lamp"})
    assert requested(hass, "What was the Reading lamp doing yesterday?", now) is None
    assert requested(hass, "What were the Desk Lamp and Hallway light doing yesterday?", now) is None


async def test_mismatched_history_does_not_repeat_an_action(hass):
    from tests.test_voice_self_check import Tool, _house, _say

    _, agent = await _house(hass, instant_answers=False, unified_evidence=False)
    hass.states.async_set("light.desk_lamp", "off", {"friendly_name": "Desk Lamp"})
    hass.states.async_set("light.hallway_light", "off", {"friendly_name": "Hallway light"})
    calls = []

    async def act(_context):
        calls.append("once")

    said, sent, _ = await _say(hass, agent, ASK, [
        ([Tool(hass, "HassTurnOn", act),
          Tool(hass, "sentient_history", result={**RIGHT, "device": "Hallway light"})],
         "I've turned on the desk lamp. " + BAD),
    ])
    assert calls == ["once"] and len(sent) == 1
    assert "family member" not in said and "don't have evidence" in said
