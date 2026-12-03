"""3 Dec (issue): the light turned on, then the AI's reply failed (token limit) and Sentient said it couldn't confirm anything."""
from unittest.mock import patch

from custom_components.sentient.voice_actions import speech_attempt
from tests.test_voice_sessions_control import agent, request


async def _failed_after(hass, names):
    obj, rt = agent(hass, {"voice_agent": "conversation.primary", "conversation_sessions": True})

    async def fail(*args):
        attempt = speech_attempt.get()
        attempt["action_started"] = True
        if names:
            attempt["done_names"] = list(names)
        raise TimeoutError()

    with patch.object(obj, "_converse", side_effect=fail) as calls:
        result = await obj.async_process(request("Turn on the lamp"))
    assert calls.await_count == 1  # never sent on to a backup or retried
    return result.response.speech["plain"]["speech"]


async def test_devices_home_assistant_reported_done_are_named(hass):
    said = await _failed_after(hass, ["Living room lamp", "Hallway light"])
    assert said.startswith("Done: Living room lamp and Hallway light.")
    assert "cannot confirm" not in said


async def test_one_device_is_named_plainly(hass):
    assert (await _failed_after(hass, ["Lamp"])).startswith("Done: Lamp.")


async def test_without_a_reported_device_it_still_refuses_to_claim_success(hass):
    said = await _failed_after(hass, [])
    assert "cannot confirm whether the requested action happened" in said
