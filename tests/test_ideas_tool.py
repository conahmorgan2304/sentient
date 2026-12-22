"""Asking for ideas and usage by voice: what's offered, who may say yes, and that a yes comes in a later turn."""
import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util

from custom_components.sentient.focus import Focus, current_request
from custom_components.sentient.llm_api import CreateAutomationTool, HistoryTool, IdeasTool
from tests.test_brain import _setup
from tests.test_history_stats import _record, row
from tests.test_thinker import _motion, at, switched


@pytest.fixture(autouse=True)
def midday(freezer):
    """Days are counted back from now, so the time of day the tests run at mustn't matter (conftest pins it)."""


def _ctx(context=None):
    return llm.LLMContext(platform="test", context=context or Context(), language="en", assistant="conversation", device_id=None)


async def _call(hass, tool, context=None, **args):
    return await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=tool.parameters(args)), _ctx(context))


@pytest.mark.parametrize("text,tool", [
    ("What's the most used device in this house?", "sentient_history"), ("How long was the TV on yesterday?", "sentient_history"),
    ("How many times did we boil the kettle this week?", "sentient_history"), ("how often is the kitchen light on", "sentient_history"),
    ("Any ideas?", "sentient_ideas"), ("What would you improve?", "sentient_ideas"), ("Is there anything you can fix?", "sentient_ideas"),
])
def test_the_question_is_given_the_tool(text, tool):
    offered = Focus().tools_for(text, None, {"sentient_history", "sentient_ideas", "sentient_devices"})
    assert tool in offered


async def test_usage_by_voice(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    hass.states.async_set("switch.kettle", "off", {"friendly_name": "Kettle"})
    now = dt_util.utcnow().timestamp()
    await _record(rt, [row("switch.kettle", now - 7200, "off", "on", name="Kettle"), row("switch.kettle", now - 7000, "on", "off", name="Kettle")])
    from unittest.mock import patch

    with patch("custom_components.sentient.llm_api._exposed", return_value=True):
        out = await _call(hass, HistoryTool(), summary="most_used", hours=168)
    assert out["most_often"][0]["device"] == "Kettle"
    with patch("custom_components.sentient.llm_api._exposed", return_value=False):
        assert (await _call(hass, HistoryTool(), summary="most_used", hours=168))["most_often"] == []


async def test_a_yes_needs_an_administrator_and_a_later_turn(hass: HomeAssistant, hass_admin_user, hass_read_only_user):
    rt = (await _setup(hass)).runtime_data
    rule = await _motion(hass, rt, respect_quiet=False)
    await _record(rt, sum((switched("light.hall", at(d, 5)) for d in (2, 3, 4)), []))
    await rt.thinker.async_think()
    tool = IdeasTool()
    [idea] = (await _call(hass, tool, action="list"))["ideas"]
    args = {"action": "yes", "id": idea["id"]}
    assert "administrator" in (await _call(hass, tool, **args))["error"]
    assert "administrator" in (await _call(hass, tool, Context(user_id=hass_read_only_user.id), **args))["error"]
    first = Context(user_id=hass_admin_user.id)
    assert (await _call(hass, tool, first, **args))["read_back"] == idea["change"]
    token = current_request.set("yes please")
    try:
        assert "next turn" in (await _call(hass, tool, first, **args, confirm=True))["error"]
        assert rt.motion_lights.rules[rule.id].quiet_start is None
        assert (await _call(hass, tool, Context(user_id=hass_admin_user.id), **args, confirm=True))["changed"]
    finally:
        current_request.reset(token)
    assert rt.motion_lights.rules[rule.id].quiet_start
    assert (await _call(hass, tool, action="list"))["can_put_back"][0]["id"] == idea["id"]


async def test_the_mind_page_button_answers_an_idea(hass: HomeAssistant, hass_ws_client):
    rt = (await _setup(hass)).runtime_data
    await _motion(hass, rt, respect_quiet=False)
    await _record(rt, sum((switched("light.hall", at(d, 5)) for d in (2, 3, 4)), []))
    await rt.thinker.async_think()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "sentient/proposal", "proposal": rt.ideas.open[0]["id"], "accept": True})
    assert (await client.receive_json())["result"] == {"changed": True}
    await client.send_json_auto_id({"type": "sentient/proposal", "proposal": "gone", "accept": True})
    assert not (await client.receive_json())["success"]


async def test_a_new_automation_is_rehearsed_with_its_read_back(hass: HomeAssistant, hass_admin_user):
    rt = (await _setup(hass, automation_builder=True)).runtime_data
    hass.states.async_set("light.porch", "off")
    hass.services.async_register("light", "turn_on", lambda call: None)
    await _record(rt, [row("light.porch", at(9, 9), "off", "on"), row("light.porch", at(9, 10), "on", "off")])
    out = await _call(hass, CreateAutomationTool(), Context(user_id=hass_admin_user.id), alias="Porch",
                      triggers=[{"trigger": "time", "at": "18:00:00"}],
                      actions=[{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}])
    assert "it would have run" in out["rehearsal"]
