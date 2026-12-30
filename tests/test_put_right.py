"""'No, the other one': the voice switches back what it just switched, then does the corrected request."""

from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _api(hass: HomeAssistant, device_id: str | None = "sat1"):
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                               assistant=None, device_id=device_id))


async def test_undo_what_the_voice_just_switched(hass: HomeAssistant, freezer) -> None:
    hass.states.async_set("light.ceiling", "off", {"friendly_name": "Ceiling light"})
    entry = await _setup(hass)
    guard = entry.runtime_data.conversations.guard
    hass.states.async_set("light.ceiling", "on", {"friendly_name": "Ceiling light"})  # the voice got it wrong
    await hass.async_block_till_done()
    guard.note(["conv1", "sat1"], [{"type": "entity", "id": "light.ceiling", "name": "Ceiling light"}])
    off = async_mock_service(hass, "homeassistant", "turn_off")
    api = await _api(hass)
    assert "sentient_undo_last" in [t.name for t in api.tools]
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_undo_last", tool_args={}))
    assert out == {"undone": ["Ceiling light"]} and off[0].data["entity_id"] == "light.ceiling"
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_undo_last", tool_args={}))
    assert out["undone"] == []  # only once


async def test_not_after_a_few_minutes(hass: HomeAssistant, freezer) -> None:
    hass.states.async_set("light.ceiling", "off", {"friendly_name": "Ceiling light"})
    entry = await _setup(hass)
    guard = entry.runtime_data.conversations.guard
    hass.states.async_set("light.ceiling", "on", {"friendly_name": "Ceiling light"})
    await hass.async_block_till_done()
    guard.note(["sat1"], [{"type": "entity", "id": "light.ceiling"}])
    freezer.tick(timedelta(minutes=4))
    assert await guard.async_undo(["sat1"]) == []


async def test_everything_off_leaves_settings_as_they_were(hass: HomeAssistant) -> None:
    """24 Dec, live: "turn everything off" also changed the house's speaker mode and the tablets' own settings."""
    from homeassistant.const import EntityCategory
    from homeassistant.helpers import entity_registry as er

    entry = await _setup(hass)
    guard = entry.runtime_data.conversations.guard
    registry = er.async_get(hass)
    ours = next(e.entity_id for e in registry.entities.values() if e.platform == DOMAIN and e.domain == "switch")
    setting = registry.async_get_or_create("switch", "tablet", "motion", suggested_object_id="tablet_motion",
                                           entity_category=EntityCategory.CONFIG).entity_id
    names = {"light.ceiling": "Ceiling light", "switch.lamp": "Lamp", setting: "Tablet motion detection", ours: "Guest mode"}
    for state in ("on", "off"):
        for entity_id, name in names.items():
            hass.states.async_set(entity_id, state, {"friendly_name": name})
    await hass.async_block_till_done()
    targets = [{"type": "entity", "id": e, "name": n} for e, n in names.items()]
    back = async_mock_service(hass, "homeassistant", "turn_on")
    assert sorted(await guard.async_put_back("turn everything off", targets)) == ["Guest mode", "Tablet motion detection"]
    assert {c.data["entity_id"] for c in back} == {ours, setting}
    # named, or the only thing switched: it was meant
    assert guard.mistakes("turn off the lights and guest mode", [targets[0], targets[3]]) == []
    assert guard.mistakes("stop talking on the echoes", [targets[3]]) == []


@pytest.mark.parametrize("change", ["brightness", "cycle", "replacement", "restored", "assumed_state"])
async def test_undo_preserves_manual_same_on_change(hass: HomeAssistant, change) -> None:
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    if change == "replacement":
        registry.async_get_or_create("light", "test", "old", suggested_object_id="ceiling")
    hass.states.async_set("light.ceiling", "off", {"friendly_name": "Ceiling light"})
    entry = await _setup(hass)
    guard = entry.runtime_data.conversations.guard
    hass.states.async_set("light.ceiling", "on", {"friendly_name": "Ceiling light", "brightness": 100}, context=Context())
    await hass.async_block_till_done()
    guard.note(["conv1", "sat1"], [{"type": "entity", "id": "light.ceiling"}])
    if change == "replacement":
        registry.async_remove("light.ceiling")
        registry.async_get_or_create("light", "test", "new", suggested_object_id="ceiling")
    else:
        attrs = {"friendly_name": "Ceiling light", "brightness": 100}
        if change == "cycle":
            hass.states.async_set("light.ceiling", "off", attrs, context=Context(user_id="person"))
        elif change == "brightness":
            attrs["brightness"] = 170
        else:
            attrs[change] = True
        hass.states.async_set("light.ceiling", "on", attrs, context=Context(user_id="person"))
    await hass.async_block_till_done()
    off = async_mock_service(hass, "homeassistant", "turn_off")
    api = await _api(hass)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_undo_last", tool_args={}))
    assert out["undone"] == [] and not off


async def test_native_guard_note_rejects_unrelated_report_before_receipt(hass: HomeAssistant) -> None:
    from homeassistant.core import Context

    hass.states.async_set("light.ceiling", "off")
    entry = await _setup(hass)
    guard = entry.runtime_data.conversations.guard
    request = Context()
    hass.states.async_set("light.ceiling", "on", context=Context(user_id="person"))
    await hass.async_block_till_done()
    guard.note(["sat1"], [{"type": "entity", "id": "light.ceiling"}], context=request)
    off = async_mock_service(hass, "homeassistant", "turn_off")
    out = await (await _api(hass)).async_call_tool(llm.ToolInput(tool_name="sentient_undo_last", tool_args={}))
    assert out["undone"] == [] and not off
