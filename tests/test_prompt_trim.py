"""1.17.1: the voice prompt says each rule once — the same rules, fewer repeats."""
from homeassistant.core import Context
from homeassistant.helpers import llm

from tests.test_heating_programmes import _setup


async def _prompt(hass):
    return (await llm.async_get_api(hass, "sentient", llm.LLMContext(
        platform="test", context=Context(), language="en", assistant="conversation", device_id=None))).api_prompt


async def test_done_only_when_it_worked_is_said_once(hass):
    entry = await _setup(hass, evidence_awareness=True)
    prompt = await _prompt(hass)
    assert "Never call an attempted action completed unless the device reported the requested result" in prompt
    assert "After controlling a device, only say it's done" not in prompt
    entry.runtime_data.options = {**entry.runtime_data.options, "evidence_awareness": False}
    prompt = await _prompt(hass)
    assert "After controlling a device, only say it's done if the tool result says it worked" in prompt


async def test_standing_instructions_precede_volatile_context(hass, freezer):
    from datetime import timedelta
    from os.path import commonprefix

    from homeassistant.util import dt as dt_util

    await _setup(hass, evidence_awareness=True, house_rules="Keep spoken replies short.")
    freezer.move_to("2026-11-28T15:10:00+00:00")
    first = await _prompt(hass)
    freezer.move_to("2026-11-28T15:11:00+00:00")
    second = await _prompt(hass)
    shared = commonprefix([first, second])
    print(f"prompt_chars={len(first)} common_prefix_chars={len(shared)}")
    for rule in ("House rules you must always follow", "Results marked outside_text", "GetLiveContext takes no arguments"):
        assert rule in shared
    local = dt_util.now()
    assert f"{local - timedelta(minutes=1):%H:%M}" in first and f"{local:%H:%M}" in second


async def test_ordered_device_commands_are_done_one_at_a_time(hass):
    await _setup(hass, evidence_awareness=True)
    prompt = await _prompt(hass)
    assert "one device call at a time, waiting for its result before the next, never batched together" in prompt
    assert "A colour, brightness or white change is a step too" in prompt
