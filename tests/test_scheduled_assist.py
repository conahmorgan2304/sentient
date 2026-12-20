"""Exercise the voice scheduler through the real Assist intent and tool loop."""

import pytest
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS, ToolResultContent
from homeassistant.helpers import llm

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.sessions import GUARDED_API
from tests.test_guarded_command_reply import SWITCH, assist, power


@pytest.mark.parametrize("assist", [DOMAIN, GUARDED_API], indirect=True)
async def test_future_turn_only_advertises_available_routes(assist):
    turn, provider, calls, _, _, rt = assist
    await turn("Turn the test switch off at 21:00", "Which switch?")
    args = provider.call_args_list[0].kwargs
    names = {tool["function"]["name"] for tool in args["tools"]}
    assert "sentient_remind" not in names
    assert "sentient_remind" not in str(args["tools"])
    assert "sentient_devices" in names
    prompt = args["messages"][0].content
    assert "sentient_remind" not in prompt
    if rt.options["guarded_control"]:
        assert "sentient_alarm" not in names and "sentient_alarm" not in prompt
        assert "Schedules page" in prompt
    else:
        assert "sentient_alarm" in names and "turn_off" in prompt
    assert not calls and not rt.lists["alarms"].items


@pytest.mark.parametrize("assist", [DOMAIN], indirect=True)
async def test_switch_schedule_needs_a_new_user_turn_after_retry(hass, assist):
    turn, provider, calls, _, _, rt = assist

    def schedule(**args):
        return llm.ToolInput("sentient_alarm", {"action": "set", "name": "Test schedule",
                                               "time": "21:00", "silent": True, **args})

    said, listen, cid = await turn("Turn the test switch off at 21:00",
                                   [schedule(device_actions=[{"entity_id": SWITCH, "hvac_mode": "off"}])],
                                   [schedule(turn_off=SWITCH)],
                                   [schedule(turn_off=SWITCH, confirmed=True)], "Done.")
    assert "Shall I set that up?" in said and listen
    assert not calls and not rt.lists["alarms"].items
    results = [r.tool_result for r in hass.data[DATA_CHAT_LOGS][cid].content if isinstance(r, ToolResultContent)]
    assert "turn_off" in str(results[0]) and "read_back" in str(results[1])
    assert "No matching approval" in str(results[2])
    await turn("Yes", [schedule(turn_off=SWITCH, confirmed=True)], "Done.", cid=cid)
    saved, = rt.lists["alarms"].items.values()
    assert saved["actions"] == [{"action": "switch.turn_off", "target": {"entity_id": SWITCH}}]
    assert saved["silent"] and not calls


@pytest.mark.parametrize("text", ["Turn on the Desk Lamp at 21:00", "Turn on the Desk Lamp at 9pm"])
async def test_misrouted_guarded_clock_command_cannot_act_now(hass, assist, text):
    turn, _, calls, _, _, rt = assist
    rt.options["local_commands"] = True
    _, _, cid = await turn(text, [power()], "Please use the Schedules page.")
    assert not calls
    result, = [r.tool_result for r in hass.data[DATA_CHAT_LOGS][cid].content if isinstance(r, ToolResultContent)]
    assert "future time" in str(result)


@pytest.mark.parametrize("assist", [DOMAIN, GUARDED_API], indirect=True)
@pytest.mark.parametrize("intro", ["Remind me", "Set a reminder"])
async def test_spoken_reminder_keeps_its_tool(assist, intro):
    turn, provider, calls, _, _, _ = assist
    await turn(f"{intro} to switch the lamp off at 21:00", "Which lamp?")
    args = provider.call_args_list[0].kwargs
    assert "sentient_remind" in {tool["function"]["name"] for tool in args["tools"]}
    assert not calls
