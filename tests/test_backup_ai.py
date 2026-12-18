"""Works without the cloud: a backup AI Task (a local one, usually) answers when the usual one doesn't."""
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.sentient import ai as ai_module
from custom_components.sentient.ai import AIUnavailable
from tests.test_brain import _setup

USUAL, LOCAL = "ai_task.cloud", "ai_task.local"


def _providers(hass: HomeAssistant, down: set[str]):
    calls: list[str] = []

    async def generate(call: ServiceCall):
        calls.append(call.data["entity_id"])
        if call.data["entity_id"] in down:
            raise HomeAssistantError("Cannot connect to host")
        return {"data": f"from {call.data['entity_id']}"}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    for entity_id in (USUAL, LOCAL):
        hass.states.async_set(entity_id, "unknown")
    return calls


JOB = {"task_name": "Sentient: briefing", "instructions": "Write it"}


async def test_the_backup_answers_when_the_usual_ai_fails(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ai_task_entity=USUAL, backup_ai_task=LOCAL)
    calls = _providers(hass, down={USUAL})
    gate = entry.runtime_data.ai
    assert (await gate.async_call(dict(JOB)))["data"] == f"from {LOCAL}"
    assert calls == [USUAL, LOCAL] and gate.backup_today == 1 and gate.fails_in_row == 1
    assert gate.describe()["backup"] == {"entity_id": LOCAL, "answered_today": 1}
    assert [row["to"] for row in gate.sent[:2]] == [LOCAL, USUAL]  # both noted under what left the house


async def test_while_the_usual_ai_is_down_the_backup_goes_first_and_the_usual_is_tried_again(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ai_task_entity=USUAL, backup_ai_task=LOCAL)
    calls = _providers(hass, down={USUAL})
    gate = entry.runtime_data.ai
    clock = [1000.0]
    with patch.object(ai_module, "monotonic", lambda: clock[0]):
        for _ in range(ai_module.FAILING_AFTER):
            await gate.async_call({**JOB, "instructions": f"Write it {_}"})  # distinct, so case memory doesn't answer
        assert gate.failing
        calls.clear()
        clock[0] += 10
        await gate.async_call({**JOB, "instructions": "next"})
        assert calls == [LOCAL]  # no wait on a provider that's down
        clock[0] += ai_module.BACKUP_FIRST_FOR + 1
        calls.clear()
        await gate.async_call({**JOB, "instructions": "later"})
        assert calls == [USUAL, LOCAL]  # the usual one is tried again now and then
        calls.clear()
        await gate.async_call({**JOB, "instructions": "back"})
        assert calls == [LOCAL]


async def test_without_a_usable_backup_the_failure_stands(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ai_task_entity=USUAL)
    calls = _providers(hass, down={USUAL, LOCAL})
    gate = entry.runtime_data.ai
    with pytest.raises(AIUnavailable):
        await gate.async_call(dict(JOB))
    hass.config_entries.async_update_entry(entry, options={"ai_task_entity": USUAL, "backup_ai_task": LOCAL})
    await hass.async_block_till_done()
    gate = entry.runtime_data.ai
    with pytest.raises(AIUnavailable, match="Neither AI answered"):
        await gate.async_call({**JOB, "instructions": "x"})
    hass.states.async_set(LOCAL, "unavailable")
    calls.clear()
    with pytest.raises(AIUnavailable):
        await gate.async_call({**JOB, "instructions": "y"})
    assert calls == [USUAL]  # an unavailable backup isn't asked


async def test_the_wizard_suggests_a_local_ai_as_the_backup(hass: HomeAssistant) -> None:
    from custom_components.sentient.wizard import suggest

    registry = er.async_get(hass)
    cloud = registry.async_get_or_create("ai_task", "google_generative_ai_conversation", "c", suggested_object_id="cloud")
    local = registry.async_get_or_create("ai_task", "ollama", "l", suggested_object_id="local")
    for entry in (cloud, local):
        hass.states.async_set(entry.entity_id, "unknown")
    out = suggest(hass, {}, None)
    assert out["ai_task_entity"] == cloud.entity_id and out["backup_ai_task"] == local.entity_id
