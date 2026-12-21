"""1.17.1: the voice prompt says each rule once — the same rules, fewer repeats."""
from collections import Counter
from os.path import commonprefix
from types import SimpleNamespace

from homeassistant.core import Context
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.conversation_quality import MIN_TURNS, TURN, _speed
from custom_components.sentient.learning import Routine
from custom_components.sentient.llm_api import MAX_OPENINGS, OPENINGS_KEY, same_opening
from custom_components.sentient.search import EVERYDAY
from tests.test_heating_programmes import _setup
from tests.test_mind import _kitchen


async def _api(hass, device_id=None):
    return await llm.async_get_api(hass, "sentient", llm.LLMContext(
        platform="test", context=Context(), language="en", assistant="conversation", device_id=device_id))


async def _prompt(hass):
    return (await _api(hass)).api_prompt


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


async def test_prompt_cache_order_changes_only_position_of_live_lines(hass, freezer):
    freezer.move_to("2026-12-19T15:10:00+00:00")
    MockConfigEntry(domain="voice_satellite_llm_tools", title="Web Search - SearXNG").add_to_hass(hass)
    entry = await _setup(hass, house_rules="Say what you checked.", voice_timing_diagnostics=True, evidence_awareness=False)
    rt = entry.runtime_data
    rt.options = {**rt.options, "evidence_awareness": False}
    room, device = _kitchen(hass)
    hass.states.async_set("binary_sensor.window", "off", {"friendly_name": "Kitchen window"})
    rt.memory.add("The spare towels are in the linen cupboard.")
    rt.watches.add("the window opening", "binary_sensor.window", to_state="on", minutes=30)
    learned = Routine("light.reading", "Reading light", "on", 1200, "every day", 0.8, 7, 4.0)
    rt.learner.routines[learned.id] = learned
    rt.shortcuts.upsert({"name": "Reading time"})

    first_time = dt_util.now().strftime("%H:%M")
    first = await _api(hass, device.id)
    freezer.tick(60)
    second = await _api(hass, device.id)
    opening = commonprefix([first.api_prompt, second.api_prompt])
    for steady in (
        "House rules you must always follow:\nSay what you checked.",
        "Search tools are available (Web Search - SearXNG)",
        EVERYDAY,
        "After controlling a device, only say it's done",
        "Named routines you can run with sentient_run_routine: Reading time.",
        "Household routines and habits learned from history:",
    ):
        assert steady in opening
    assert "The person talking to you is in the " + room.name in second.api_prompt
    assert first_time in first.api_prompt.split("Local time: ", 1)[1].splitlines()[0]
    assert dt_util.now().strftime("%H:%M") in second.api_prompt.split("Local time: ", 1)[1].splitlines()[0]
    assert first.api_prompt.index("Local time: ") > first.api_prompt.index("Named routines")
    assert first.api_prompt.index("Local time: ") < first.api_prompt.index("The person talking")
    assert [(t.name, t.description) for t in first.tools] == [(t.name, t.description) for t in second.tools]

    rt.options = {**rt.options, "prompt_cache_order": False}
    old_order = await _api(hass, device.id)
    assert old_order.api_prompt.index("Local time: ") < old_order.api_prompt.index("Search tools are available")
    assert old_order.api_prompt.index("Local time: ") < old_order.api_prompt.index("Named routines")
    assert Counter(old_order.api_prompt.splitlines()) == Counter(second.api_prompt.splitlines())
    for prompt in (second.api_prompt, old_order.api_prompt):
        lines = prompt.splitlines()
        for heading, item in (
            ("Household routines and habits", "- " + learned.describe()),
            ("Things you know about this household", "- The spare towels"),
            ("You are currently keeping an eye on", "- the window opening"),
        ):
            i = next(i for i, line in enumerate(lines) if line.startswith(heading))
            assert lines[i + 1].startswith(item)


def test_same_opening_is_bounded_and_requires_matching_tool_order_and_description(hass):
    tools = [SimpleNamespace(name="status", description="Read the status"), SimpleNamespace(name="clock", description="Read the clock")]
    rules = "Standing instructions. " * 300
    assert same_opening(hass, tools, rules + "15:10") is None
    assert same_opening(hass, tools, rules + "15:11") == len(rules) + 4
    tools[0].description = "Read the updated status"
    assert same_opening(hass, tools, rules) == 0
    assert same_opening(hass, list(reversed(tools)), rules) == 0
    for i in range(MAX_OPENINGS):
        assert same_opening(hass, [SimpleNamespace(name=f"other-{i}", description="Other")], rules) is None
    assert len(hass.data[OPENINGS_KEY]) == MAX_OPENINGS
    assert same_opening(hass, tools, rules) is None


async def test_prompt_measure_stops_when_cache_order_disabled(hass, freezer):
    entry = await _setup(hass, voice_timing_diagnostics=True)
    meta = {}
    token = TURN.set(meta)
    try:
        freezer.move_to("2026-12-19T15:10:00+00:00")
        await _api(hass)
        assert "prompt_same_chars" not in meta
        freezer.tick(60)
        await _api(hass)
        assert meta.pop("prompt_same_chars") > 1000
        entry.runtime_data.options = {**entry.runtime_data.options, "prompt_cache_order": False}
        freezer.tick(60)
        await _api(hass)
        assert "prompt_same_chars" not in meta
        assert OPENINGS_KEY not in hass.data
    finally:
        TURN.reset(token)


def test_speed_reports_median_share_only_after_ten_comparable_ai_turns():
    turns = [{"prompt_same_chars": char_count, "prompt_chars": 1000} for char_count in range(100, 1100, 100)]
    excluded = [{"prompt_chars": 1000}, {"instant": True, "prompt_same_chars": 1000, "prompt_chars": 1000}]
    assert _speed(excluded + turns[:MIN_TURNS - 1])["prompt_same"] is None
    assert _speed(excluded + turns)["prompt_same"] == 0.55


async def test_the_heating_means_the_main_heating_not_another_heater(hass):
    """21 Dec 12:18: "Shall I turn the heating up to 20?" - "Yes" set the living room heater instead, and said done."""
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component

    from custom_components.sentient.const import CONF_HEATING_ENTITIES

    assert await async_setup_component(hass, "homeassistant", {})
    hass.states.async_set("climate.heating_2", "heat_cool", {"friendly_name": "Heating", "temperature": 18})
    hass.states.async_set("climate.livingroom_heater_heater", "off", {"friendly_name": "Living room heater"})
    entry = await _setup(hass, **{CONF_HEATING_ENTITIES: ["climate.heating_2"]})
    for eid in ("climate.heating_2", "climate.livingroom_heater_heater"):
        async_expose_entity(hass, "conversation", eid, True)
    prompt = await _prompt(hass)
    assert "always means the main heating (Heating)" in prompt
    line = next(part for part in prompt.split("\n") if "always means the main heating" in part)
    assert "Living room heater" in line and "only when the person names it" in line
    assert "(Heating, " not in line  # the main heating isn't listed among the others
    entry.runtime_data.options = {**entry.runtime_data.options, CONF_HEATING_ENTITIES: []}
    assert "always means the main heating" not in await _prompt(hass)  # no main heating chosen: nothing to say
