"""21 Dec live: "OK, uh, descaled the cattle today. Mark that off." ticked "descale kettle" off the to-do list, but the
maintenance job of the same name stayed due, and the turn was logged as "Said it was done, but nothing was done"."""

from datetime import timedelta

import pytest
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import Focus
from custom_components.sentient.reliability import classify

from .test_voice_lists import _fake_list, _status

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}
LIVE = "OK, uh, descaled the cattle today show. Mark that off."


@pytest.mark.parametrize(("text", "offered"), [
    (LIVE, True),
    ("I've descaled the kettle", True),
    ("Tick that off, I've changed the purifier filter", True),
    ("Is the kettle due a descale?", True),
    ("Turn the kitchen light off", False),
])
def test_saying_a_job_is_done_reaches_the_maintenance_tool(text, offered):
    tools = Focus().tools_for(text, "c1", available={"sentient_maintenance", "sentient_lists", "HassTurnOff"})
    assert ("sentient_maintenance" in tools) is offered


async def _house(hass):
    hass.states.async_set("assist_satellite.kitchen", "idle", {"friendly_name": "Kitchen"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    last = (dt_util.now() - timedelta(days=40)).date().isoformat()
    rt.lists["maintenance"].upsert({"name": "descale kettle", "every_days": 30, "last_done": last})
    rt.lists["maintenance"].upsert({"name": "Purifier filter", "every_days": 30, "last_done": last})
    return rt


async def _api(hass):
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                assistant=None, device_id=None))


async def _call(api, name, args):
    out = await api.async_call_tool(llm.ToolInput(tool_name=name, tool_args=args))
    return getattr(out, "data", out)


async def test_ticking_off_a_to_do_named_like_a_job_starts_its_count_again(hass):
    rt = await _house(hass)
    store = _fake_list(hass, [{"summary": "descale kettle", "status": "needs_action"},
                              {"summary": "Filter", "status": "needs_action"}], entity="todo.to_do_list", name="to do list")
    api = await _api(hass)
    assert {s["name"] for s in rt.maintenance.due()} == {"descale kettle", "Purifier filter"}

    out = await _call(api, "sentient_lists", {"action": "complete", "items": ["descale kettle"], "list": "to do list"})
    assert out["done"] == ["descale kettle"] and out["maintenance_done"] == ["descale kettle"]
    assert _status(store, "descale kettle") == "completed"
    assert [s["name"] for s in rt.maintenance.due()] == ["Purifier filter"]

    # only an exact name: "Filter" ticked off a list is not the purifier's filter
    out = await _call(api, "sentient_lists", {"action": "complete", "items": ["filter"], "list": "to do list"})
    assert out["done"] == ["Filter"] and "maintenance_done" not in out
    assert [s["name"] for s in rt.maintenance.due()] == ["Purifier filter"]


async def test_a_maintenance_reset_by_voice_counts_as_done(hass):
    """The tool now acts, so its "Done" is a real result the reply checks keep, not a claim they take out."""
    from custom_components.sentient.voice_actions import acting_results

    await _house(hass)
    api = await _api(hass)
    completed: list[str] = []
    token = acting_results.set(completed)
    try:
        assert await _call(api, "sentient_maintenance", {"action": "list"})
        assert completed == []  # reading what's due changes nothing
        assert await _call(api, "sentient_maintenance", {"action": "done", "job": "kettle"}) == {"done": "descale kettle"}
    finally:
        acting_results.reset(token)
    assert completed == ["sentient_maintenance"]


def test_a_list_tick_that_worked_is_not_logged_as_a_false_done():
    said = "All done, I've marked the kettle as descaled on your to-do list."
    ticked = [{"tool_name": "sentient_lists", "tool_result": {"list": "to do list", "done": ["descale kettle"]}}]
    assert classify(LIVE, said, ticked) == []
    nothing = [{"tool_name": "sentient_lists", "tool_result": {"list": "to do list", "done": [],
                                                                "not_done": ["descale kettle"]}}]
    assert [p["kind"] for p in classify(LIVE, said, nothing)] == ["unverified"]
    reset = [{"tool_name": "sentient_maintenance", "tool_result": {"done": "descale kettle"}}]
    assert classify("I've descaled the kettle", "Done, the kettle's count starts again.", reset) == []
    assert [p["kind"] for p in classify("I've descaled the kettle", "Done, I've reset it.", [])] == ["claimed_done"]
