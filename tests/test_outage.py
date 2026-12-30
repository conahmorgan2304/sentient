"""Working without the internet (outage.py): a request that never reached the AI is done at home, at once."""
import asyncio
import socket
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.sentient import outage
from custom_components.sentient.outage import NO_INTERNET, unreachable
from tests.test_voice_retry import agent, request, response

ONLINE = "custom_components.sentient.outage._connected"
CLOUD = "custom_components.sentient.outage.needs_internet"
LOCAL = "conversation.home_assistant"
OPTIONS = {"voice_agent": "conversation.primary", "backup_agent": LOCAL}


def _from(cause: BaseException) -> HomeAssistantError:
    err = HomeAssistantError("Sorry, I had a problem")
    err.__cause__ = cause
    return err


@pytest.mark.parametrize(("failure", "expected"), [
    ("Cannot connect to host generativelanguage.googleapis.com:443 ssl:default [Temporary failure in name resolution]", True),
    ("no internet", True), ("[Errno 101] Network is unreachable", True), ("All connection attempts failed", True),
    (_from(socket.gaierror(-3, "Try again")), True), (_from(ConnectionRefusedError()), True),
    ("timed out", False), (TimeoutError(), False), ("Invalid API key", False), ("429 quota exceeded", False),
    ("The connection was reset", False), (None, False),
])
def test_what_says_the_request_never_got_there(failure, expected) -> None:
    assert unreachable(failure) is expected


@contextmanager
def _house(hass, main, *, online=True, local="Turned off the kitchen light.", options=None, cloud=("conversation.primary",)):
    obj, rt = agent(hass, {**OPTIONS, **(options or {})})
    rt.timeline = Mock()
    asked = []

    async def converse(agent_id, user_input):
        asked.append(agent_id)
        if agent_id == LOCAL:
            return response(local)
        return await main() if asyncio.iscoroutinefunction(main) else main()

    async def needs(_hass, entity_id):
        return entity_id in cloud

    with patch.object(obj, "_converse", side_effect=converse), patch.object(obj, "async_write_ha_state"), \
            patch(ONLINE, AsyncMock(return_value=online)) as probe, patch(CLOUD, needs):
        yield SimpleNamespace(obj=obj, rt=rt, asked=asked, probe=probe)


def _said(result) -> str:
    return result.response.speech["plain"]["speech"]


def _raises(err):
    def main():
        raise err
    return main


async def test_a_command_is_done_at_home_when_the_ai_cant_be_reached(hass) -> None:
    err = _from(OSError("Cannot connect to host example.com:443 ssl:default [Name or service not known]"))
    with _house(hass, _raises(err), online=False) as house:
        assert _said(await house.obj.async_process(request("Turn the kitchen light off"))) == "Turned off the kitchen light."
        assert house.asked == ["conversation.primary", LOCAL]
        # known to be down: the next one doesn't wait for the AI at all
        await house.obj.async_process(request("Turn the kitchen light off"))
        assert house.asked == ["conversation.primary", LOCAL, LOCAL] and house.probe.await_count == 1


async def test_a_vague_ai_error_is_checked_against_the_internet(hass) -> None:
    vague = _raises(RuntimeError("Sorry, I had a problem getting a response"))
    with _house(hass, vague, online=False) as house:
        assert _said(await house.obj.async_process(request("Turn the kitchen light off"))) == "Turned off the kitchen light."


async def test_an_ai_that_failed_with_the_internet_up_never_has_its_command_repeated(hass) -> None:
    vague = _raises(RuntimeError("Sorry, I had a problem getting a response"))
    with _house(hass, vague) as house:
        assert _said(await house.obj.async_process(request("Turn the kitchen light off"))) == "I couldn't confirm the whole request."
        assert LOCAL not in house.asked


async def test_a_silent_ai_isnt_waited_for_once_the_internet_is_known_to_be_down(hass) -> None:
    async def silent():
        await asyncio.sleep(30)

    with patch("custom_components.sentient.outage.PATIENCE", 0.05), _house(hass, silent, online=False) as house:
        async with asyncio.timeout(5):
            assert _said(await house.obj.async_process(request("Turn the kitchen light off"))) == "Turned off the kitchen light."


async def test_a_slow_ai_is_waited_for_while_the_internet_is_up(hass) -> None:
    async def slow():
        await asyncio.sleep(0.2)
        return response("Here's one.")

    with patch("custom_components.sentient.outage.PATIENCE", 0.05), _house(hass, slow) as house:
        assert _said(await house.obj.async_process(request("Tell me a joke"))) == "Here's one."


async def test_a_local_ai_is_never_judged_by_the_internet(hass) -> None:
    async def slow():
        await asyncio.sleep(0.2)
        return response("Here's one.")

    with patch("custom_components.sentient.outage.PATIENCE", 0.05), _house(hass, slow, online=False, cloud=()) as house:
        assert _said(await house.obj.async_process(request("Tell me a joke"))) == "Here's one."
        house.probe.assert_not_awaited()


async def test_a_question_that_needs_the_ai_gets_the_real_reason(hass) -> None:
    with _house(hass, _raises(RuntimeError("no internet")), online=False,
                options={"backup_agent": "conversation.other_ai"}, cloud=("conversation.primary", "conversation.other_ai")) as house:
        assert _said(await house.obj.async_process(request("Tell me a joke"))) == NO_INTERNET
        assert house.asked == ["conversation.primary"]  # the other AI needs the internet too


async def test_the_ai_is_used_again_as_soon_as_the_internet_is_back(hass) -> None:
    with _house(hass, _raises(RuntimeError("no internet")), online=False) as house:
        await house.obj.async_process(request("Turn the kitchen light off"))
        outage.of(hass)._checked -= outage.FRESH + 1
        house.probe.return_value = True
        await house.obj.async_process(request("Turn the kitchen light off"))
        assert house.asked[2] == "conversation.primary" and not outage.of(hass).on
        notes = [call.args[1] for call in house.rt.timeline.add.call_args_list]
        assert notes.count(outage.WENT) == 1 and notes.count(outage.BACK) == 1


async def test_switched_off_there_is_no_connection_check(hass) -> None:
    with _house(hass, _raises(RuntimeError("Sorry, I had a problem")), online=False, options={"work_offline": False}) as house:
        assert _said(await house.obj.async_process(request("Turn the kitchen light off"))) == "I couldn't confirm the whole request."
        house.probe.assert_not_awaited()


async def test_the_setup_doctor_says_what_stops_in_an_outage(hass) -> None:
    from custom_components.sentient.doctor import _offline_rows

    pipeline = SimpleNamespace(stt_engine="stt.unknown", tts_engine="tts.cloud",
                               conversation_engine="conversation.home_assistant")
    with patch("homeassistant.components.assist_pipeline.async_get_pipeline", return_value=pipeline):
        row, = await _offline_rows(hass, SimpleNamespace(options={}))
    assert row["status"] == "info" and not row["offline"]["candidate"]
    assert row["offline"]["stages"]["hearing"]["main"]["kind"] == "unknown"
    assert row["offline"]["stages"]["speaking"]["main"]["kind"] == "cloud"
    assert "have not been tested" in row["detail"]
