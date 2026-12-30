"""Self-grading reads the real recorder: the state at a moment, and a little after it."""
import asyncio
from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient.grading import _states_at


async def test_reads_the_recorder(recorder_mock, hass: HomeAssistant) -> None:
    hass.states.async_set("light.kitchen", "on")
    await async_wait_recording_done(hass)
    await asyncio.sleep(0.05)
    when = dt_util.utcnow()
    await asyncio.sleep(0.3)
    hass.states.async_set("light.kitchen", "off")
    await async_wait_recording_done(hass)
    with patch("custom_components.sentient.grading.SETTLE", timedelta(seconds=0.1)):
        assert await _states_at(hass, ["light.kitchen"], when) == {"light.kitchen": ("on", "on")}
    with patch("custom_components.sentient.grading.SETTLE", timedelta(seconds=0.5)):
        assert await _states_at(hass, ["light.kitchen"], when) == {"light.kitchen": ("on", "off")}


async def test_missing_settled_observation_never_creates_a_correction(recorder_mock, hass, freezer):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from custom_components.sentient.grading import async_grade
    from custom_components.sentient.memory import MemoryStore
    from custom_components.sentient.reliability import Reliability
    from tests.test_self_grading import _house

    await _house(hass)
    door = {"friendly_name": "Back door sensor", "device_class": "door"}
    hass.states.async_set("binary_sensor.back_door", "on", door)
    await async_wait_recording_done(hass)
    freezer.tick(timedelta(seconds=1))
    when = dt_util.utcnow()
    freezer.tick(timedelta(seconds=10))
    hass.states.async_set("binary_sensor.back_door", "unavailable", door)
    await async_wait_recording_done(hass)
    freezer.tick(timedelta(seconds=40))
    assert await _states_at(hass, ["binary_sensor.back_door"], when) == {
        "binary_sensor.back_door": ("on", "unavailable")}
    memory = MemoryStore(hass, "grading")
    memory._save = Mock()
    reliability = Reliability(hass, "grading", {})
    reliability._save = Mock()
    at = when.isoformat()
    episodes = [{"room": "Kitchen", "start": at, "turns": [
        {"who": "them", "text": "Is the back door shut?", "at": at},
        {"who": "me", "text": "The back door is closed.", "at": at},
    ]}]
    rt = SimpleNamespace(options={"self_grading": True}, memory=memory, reliability=reliability, timeline=Mock(),
                         conversations=SimpleNamespace(recent=Mock(return_value=episodes)))
    result = await async_grade(hass, rt)
    assert not result["wrong"] and not rt.reliability.records and not rt.memory.items
    assert result["checked"] == 0 and result["unverified"] == 1
    assert "not verified" in rt.timeline.add.call_args.args[1]
