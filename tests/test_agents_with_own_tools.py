"""Agents that run their own tool loop (Home Generative Agent, LangGraph…) never write tool results to Home Assistant's
chat log. Their "Done" must still stand when the house really changed, and must still be taken out when it didn't."""
from unittest.mock import Mock, patch

import pytest

from tests.test_voice_sessions_control import agent, request, response

CLAIM = "Done, the desk light's on."
UNCONFIRMED = "I couldn't confirm that an action was completed."


@pytest.fixture(autouse=True)
def chat_log_subscription(monkeypatch):
    """A Home Assistant that has the chat-log subscription, with nothing ever written to it (as for these agents)."""
    from homeassistant.components.conversation import chat_log

    monkeypatch.setattr(chat_log, "async_subscribe_chat_logs", lambda _hass, _callback: (lambda: None), raising=False)


def _agent(hass):
    obj, rt = agent(hass, {"voice_agent": "conversation.primary"})
    rt.timeline = Mock()
    return obj


def _said(result):
    return result.response.speech["plain"]["speech"]


async def test_done_stands_when_the_agents_own_tools_changed_a_device(hass):
    obj = _agent(hass)
    hass.states.async_set("light.desk", "off")

    async def converse(_agent, _input):
        hass.states.async_set("light.desk", "on")  # the agent's own tool turned it on
        return response(CLAIM)

    with patch.object(obj, "_converse", side_effect=converse), patch.object(obj, "async_write_ha_state"):
        result = await obj.async_process(request("Turn on the desk light"))
    assert _said(result) == CLAIM


async def test_done_is_still_taken_out_when_nothing_changed(hass):
    obj = _agent(hass)
    hass.states.async_set("light.desk", "off")
    with patch.object(obj, "_converse", return_value=response(CLAIM)), patch.object(obj, "async_write_ha_state"):
        result = await obj.async_process(request("Turn on the desk light"))
    assert _said(result) == UNCONFIRMED


async def test_a_sensor_changing_is_not_an_action(hass):
    obj = _agent(hass)

    async def converse(_agent, _input):
        hass.states.async_set("sensor.hall_temperature", "21")
        return response(CLAIM)

    with patch.object(obj, "_converse", side_effect=converse), patch.object(obj, "async_write_ha_state"):
        result = await obj.async_process(request("Turn on the desk light"))
    assert _said(result) == UNCONFIRMED


async def test_a_change_before_or_after_the_turn_is_not_counted(hass):
    obj = _agent(hass)
    hass.states.async_set("light.desk", "off")
    hass.states.async_set("light.desk", "on")  # before the turn

    async def converse(_agent, _input):
        return response(CLAIM)

    with patch.object(obj, "_converse", side_effect=converse), patch.object(obj, "async_write_ha_state"):
        result = await obj.async_process(request("Turn on the desk light"))
        hass.states.async_set("light.desk", "off")  # after the turn
    assert _said(result) == UNCONFIRMED


async def test_a_logged_tool_means_only_its_own_success_counts(hass, monkeypatch):
    """When the chat log does show tools, a change from elsewhere must not stand in for the tools' own results."""
    from homeassistant.components.conversation import chat_log

    obj = _agent(hass)
    callbacks = []

    def subscribe(_hass, callback):
        callbacks.append(callback)
        return lambda: callbacks.remove(callback)

    monkeypatch.setattr(chat_log, "async_subscribe_chat_logs", subscribe, raising=False)

    async def converse(_agent, _input):
        for observer in callbacks:
            observer("voice", "content_added", {"content": {
                "role": "tool_result", "tool_name": "HassTurnOn", "tool_result": {"error": "MatchFailedError"},
            }})
        hass.states.async_set("light.porch", "on")  # something else switched it
        return response(CLAIM)

    with patch.object(obj, "_converse", side_effect=converse), patch.object(obj, "async_write_ha_state"):
        result = await obj.async_process(request("Turn on the desk light"))
    assert _said(result) == UNCONFIRMED
