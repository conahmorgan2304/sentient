"""Agents that run their own tool loop (Home Generative Agent, LangGraph…) never write tool results to Home Assistant's
chat log. Their "Done" must still stand when the house really changed, and must still be taken out when it didn't."""
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import Context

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


@pytest.mark.parametrize("child_context", [False, True])
async def test_done_stands_when_the_agents_own_tools_changed_a_device(hass, child_context):
    obj = _agent(hass)
    hass.states.async_set("light.desk", "off")

    async def converse(_agent, _input):
        context = Context(parent_id=_input.context.id) if child_context else _input.context
        hass.states.async_set("light.desk", "on", context=context)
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


async def _turn(hass, change):
    obj = _agent(hass)

    async def converse(_agent, _input):
        change(_input.context)
        return response(CLAIM)

    with patch.object(obj, "_converse", side_effect=converse), patch.object(obj, "async_write_ha_state"):
        return _said(await obj.async_process(request("Turn on the desk light")))


async def test_a_thermostat_reporting_the_room_temperature_is_not_an_action(hass):
    """A made-up "Done" must not be kept because a thermostat's reading or a player's position ticked on meanwhile."""
    hass.states.async_set("climate.hall", "heat", {"temperature": 20, "current_temperature": 19.5})
    hass.states.async_set("media_player.kitchen", "playing", {"media_position": 10})

    def change(context):
        hass.states.async_set("climate.hall", "heat", {"temperature": 20, "current_temperature": 19.6}, context=context)
        hass.states.async_set("media_player.kitchen", "playing", {"media_position": 12}, context=context)

    assert await _turn(hass, change) == UNCONFIRMED


async def test_a_device_coming_back_online_is_not_an_action(hass):
    hass.states.async_set("light.desk", "unavailable")
    assert await _turn(hass, lambda ctx: hass.states.async_set("light.desk", "on", context=ctx)) == UNCONFIRMED


async def test_a_new_target_temperature_counts_as_an_action(hass):
    """Setting the heating changes an attribute, not the state ("heat" stays "heat") — that is still the agent acting."""
    hass.states.async_set("climate.hall", "heat", {"temperature": 20, "current_temperature": 19.5})
    assert await _turn(hass, lambda ctx: hass.states.async_set(
        "climate.hall", "heat", {"temperature": 22, "current_temperature": 19.5}, context=ctx)) == CLAIM


async def test_a_brightness_change_counts_as_an_action(hass):
    hass.states.async_set("light.desk", "on", {"brightness": 100})
    assert await _turn(hass, lambda ctx: hass.states.async_set(
        "light.desk", "on", {"brightness": 255}, context=ctx)) == CLAIM


@pytest.mark.parametrize("entity_id", ["light.desk", "light.porch"])
@pytest.mark.parametrize("unrelated_child", [False, True])
async def test_a_change_in_another_context_is_not_action_evidence(hass, entity_id, unrelated_child):
    hass.states.async_set(entity_id, "off")
    context = Context(parent_id=Context().id) if unrelated_child else Context()
    assert await _turn(hass, lambda _ctx: hass.states.async_set(entity_id, "on", context=context)) == UNCONFIRMED
