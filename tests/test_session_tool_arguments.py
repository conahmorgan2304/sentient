"""Nullable session notes stay metadata, not control or confirmation authority."""
import json
import pytest
import voluptuous as vol

from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS, ToolResultContent
from homeassistant.core import Context
from homeassistant.helpers import llm

from custom_components.sentient.voice_api import SessionTool
from tests.test_guarded_command_reply import assist, power  # noqa: F401
from tests.test_unresolved_device_clarification import HEATER, NAME, heating


def test_the_session_tool_accepts_null_notes_but_not_other_types() -> None:
    schema = SessionTool.parameters
    assert schema({"active": False, "missing_detail": None})["missing_detail"] == ""
    assert schema({"goal": None, "topic": None, "question": None}) == {"goal": "", "topic": "", "question": ""}
    for key in ("goal", "topic", "question", "missing_detail"):
        for invalid in (21, True, ["room"], {"room": "Bedroom"}):
            with pytest.raises(vol.Invalid):
                schema({key: invalid})
    for invalid in ({"entities": None}, {"active": None}, {"unknown": None}):
        with pytest.raises(vol.Invalid):
            schema(invalid)
    assert schema({"goal": "set the heating to 21"}) == {"goal": "set the heating to 21"}
    assert schema({"active": True}) == {"active": True}
    assert schema({"task_state": "done"}) == {"task_state": "completed"}


def test_session_note_schema_exports_explicit_string_types():
    # This is the OpenAPI converter used by HA's Google and Ollama tool
    # definitions in the pinned harness. Newer HA uses its supported equivalent.
    export = getattr(llm, "to_openapi", None) or getattr(llm, "convert", None)
    if export is None:
        try:
            from probatio import to_openapi as export
        except ImportError:
            from voluptuous_openapi import convert as export
    schema = export(SessionTool.parameters)
    json.dumps(schema, allow_nan=False)
    properties = schema["properties"]
    for key in ("goal", "topic", "question", "missing_detail", "task_state"):
        assert properties[key]["type"] == "string", (key, properties[key])
    assert properties["active"]["type"] == "boolean"
    assert properties["entities"]["items"]["type"] == "string"
    assert "missing_detail" not in schema.get("required", [])


@pytest.mark.parametrize("case", ["ordinary", "confirmation", "denied"])
async def test_null_note_does_not_stall_guarded_assist_or_grant_control(hass, assist, hass_admin_user,
                                                                        hass_read_only_user, case):
    turn, rounds, calls, _, expose, rt = assist
    heating(hass, expose, calls)
    # An ordinary small change can proceed without confirmation; larger
    # changes still need the guarded read-back. The note never dispatches.
    hass.states.async_set(HEATER, "heat", {"friendly_name": NAME, "temperature": 20})
    target = 23 if case == "confirmation" else 21
    context = Context(user_id=(hass_read_only_user if case == "denied" else hass_admin_user).id)
    note = llm.ToolInput("sentient_session", {
        "active": False, "goal": f"Set {NAME} to {target}", "entities": [HEATER],
        "missing_detail": None, "question": None, "topic": None,
    })
    speech, listen, cid = await turn(f"Set the {NAME} to {target}", [note],
                                     [power(HEATER, "set_temperature", temperature=target)],
                                     "Done.", context=context)
    results = [row for row in hass.data[DATA_CHAT_LOGS][cid].content if isinstance(row, ToolResultContent)]
    assert len(results) == 2 and "missing_detail" in str(results[0].tool_result)
    assert "wrong arguments" not in str(results[0].tool_result)
    # Also verify the schema that the real provider loop was given.
    tools = rounds.call_args_list[0].kwargs["tools"]
    sent = next(t["function"]["parameters"] for t in tools if t["function"]["name"] == "sentient_session")
    assert sent["properties"]["missing_detail"]["type"] == "string"
    if case == "confirmation":
        assert speech.startswith("Shall I") and listen and not calls
        speech, listen, _ = await turn("yes", cid=cid, context=context)
        rounds.assert_not_awaited()
        assert len(calls) == 1 and not listen
    elif case == "denied":
        assert not calls and not listen and hass.states.get(HEATER).attributes["temperature"] == 20
        assert "permission" in str(results[-1].tool_result).lower()
        assert not any(s.pending for s in rt.sessions.items.values())
        return
    else:
        assert len(calls) == 1 and not listen
    assert hass.states.get(HEATER).attributes["temperature"] == target
    assert calls[0].data["entity_id"] == HEATER
    # A subsequent affirmative is not a replay of the already consumed command.
    await turn("yes", cid=cid, context=context)
    rounds.assert_not_awaited()
    assert len(calls) == 1
