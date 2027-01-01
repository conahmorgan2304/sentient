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


@pytest.mark.parametrize("known_price", [False, True])
async def test_backup_attempt_meter_counts_success_failure_and_backup_first(hass, known_price):
    entry = await _setup(hass, ai_task_entity=USUAL, backup_ai_task=LOCAL,
                         ai_routing_enabled=known_price,
                         ai_routing_alternative=LOCAL, ai_routing_primary_cost=0.003,
                         ai_routing_alternative_cost=0.0)
    down = {USUAL}
    calls = _providers(hass, down)
    gate = entry.runtime_data.ai
    with patch.object(ai_module, "monotonic", return_value=1000.0):
        await gate.async_call(dict(JOB))
        assert gate.service_attempts == 2 and gate.retry_attempts == 0
        assert gate.describe()["cost_today"] == {
            "estimated_attempts": int(known_price), "unknown_attempts": 2 - int(known_price),
            "estimated_cost": 0.0 if known_price else None,
        }
        for i in range(2):
            await gate.async_call({**JOB, "instructions": str(i)})
        assert gate.failing and gate.service_attempts == len(calls) == 6
        await gate.async_call({**JOB, "instructions": "backup first"})
        assert calls[-1] == LOCAL and gate.service_attempts == len(calls) == 7
        down.add(LOCAL)
        with pytest.raises(AIUnavailable):
            await gate.async_call({**JOB, "instructions": "both down"})
    # Failed backup-first, failed usual, then an ordinary failed backup.
    assert gate.service_attempts == len(calls) == 10
    assert gate.retry_attempts == 0 and gate.backup_today == 4
    assert gate.describe()["cost_today"] == {
        "estimated_attempts": 4 * int(known_price), "unknown_attempts": 10 - 4 * int(known_price),
        "estimated_cost": 0.0 if known_price else None,
    }
    assert gate.observed_performance()["billed_cost"] is None
    assert gate.describe()["routing_usage"]["today"]["replaced"] == 0


async def test_recovered_primary_does_not_reuse_backup_answer_as_its_own(hass):
    entry = await _setup(hass, ai_task_entity=USUAL, backup_ai_task=LOCAL)
    down = {USUAL}
    calls = _providers(hass, down)
    gate = entry.runtime_data.ai
    job = {"task_name": "sentient manual", "instructions": "Same exact manual lookup"}
    assert await gate.async_call(dict(job)) == {"data": f"from {LOCAL}"}
    assert calls == [USUAL, LOCAL]
    # Same backup request, explicitly chosen provider. Reuse precisely the
    # answer it actually produced, without a new model or meter entry.
    assert await gate.async_call({**job, "entity_id": LOCAL}) == {"data": f"from {LOCAL}"}
    assert calls == [USUAL, LOCAL]
    assert gate.service_attempts == 2 and gate.backup_today == 1
    local_key = gate.cases.case_key({**job, "entity_id": LOCAL})
    primary_key = gate.cases.case_key({**job, "entity_id": USUAL})
    assert gate.cases.cases[local_key]["source"] == LOCAL
    assert primary_key not in gate.cases.cases
    down.clear()
    # The cloud is once again available, and the former backup answer
    # must not masquerade as a previously verified cloud response.
    assert await gate.async_call(dict(job)) == {"data": f"from {USUAL}"}
    assert await gate.async_call(dict(job)) == {"data": f"from {USUAL}"}
    assert calls == [USUAL, LOCAL, USUAL] and gate.service_attempts == 3
    assert gate.cases.cases[primary_key]["source"] == USUAL
    assert gate.backup_today == 1


async def test_backup_first_exact_hit_avoids_duplicate_inference_without_counting_it(hass):
    entry = await _setup(hass, ai_task_entity=USUAL, backup_ai_task=LOCAL)
    calls = _providers(hass, {USUAL})
    gate = entry.runtime_data.ai
    with patch.object(ai_module, "monotonic", return_value=1000.0):
        for i in range(ai_module.FAILING_AFTER):
            await gate.async_call({**JOB, "instructions": f"different briefing {i}"})
        assert gate.failing
        job = {"task_name": "sentient manual", "instructions": "repeat request during outage"}
        assert await gate.async_call(dict(job)) == {"data": f"from {LOCAL}"}
        attempts, backup_count = gate.service_attempts, gate.backup_today
        calls.clear()
        assert await gate.async_call(dict(job)) == {"data": f"from {LOCAL}"}
        assert not calls and gate.service_attempts == attempts
        assert gate.backup_today == backup_count
        assert gate.describe()["routing_usage"]["today"]["replaced"] == 0


async def test_case_source_provenance_survives_restart_and_legacy_records_are_not_served(hass):
    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, ai_task_entity=USUAL, backup_ai_task=LOCAL)
    calls = _providers(hass, set())
    gate = entry.runtime_data.ai
    brain = gate.cases
    verified = {"task_name": "sentient manual", "instructions": "verified"}
    legacy = {"task_name": "sentient manual", "instructions": "unverified"}
    assert await gate.async_call({**verified, "entity_id": LOCAL}) == {"data": f"from {LOCAL}"}
    assert await gate.async_call(dict(verified)) == {"data": f"from {USUAL}"}
    legacy_key = brain.case_key({**legacy, "entity_id": USUAL})
    brain.cases[legacy_key] = {"ts": dt_util.utcnow().timestamp(), "response": {"data": "ambiguous provider"}}
    await brain.async_save()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    gate = entry.runtime_data.ai
    assert legacy_key not in gate.cases.cases
    calls.clear()
    assert await gate.async_call(dict(verified)) == {"data": f"from {USUAL}"}
    assert await gate.async_call({**verified, "entity_id": LOCAL}) == {"data": f"from {LOCAL}"}
    assert calls == []
    assert await gate.async_call(dict(legacy)) == {"data": f"from {USUAL}"}
    assert calls == [USUAL]
    # A mismatched explicit marker must also fail closed, even when the key
    # accidentally points at another provider's entry.
    gate.cases.cases[legacy_key]["source"] = LOCAL
    assert await gate.async_call(dict(legacy)) == {"data": f"from {USUAL}"}
    assert calls == [USUAL, USUAL]

async def test_exhausted_spending_cap_goes_directly_to_backup(hass):
    entry = await _setup(hass, ai_task_entity=USUAL, backup_ai_task=LOCAL)
    calls = []
    async def generate(call):
        calls.append(call.data['entity_id'])
        if call.data['entity_id'] == USUAL:
            raise HomeAssistantError('429 RESOURCE_EXHAUSTED: Your project has exceeded its monthly spending cap.')
        return {'data': 'from backup'}
    hass.services.async_register('ai_task', 'generate_data', generate, supports_response=SupportsResponse.ONLY)
    for entity_id in (USUAL, LOCAL):
        hass.states.async_set(entity_id, 'idle')
    gate = entry.runtime_data.ai
    assert (await gate.async_call(dict(JOB)))['data'] == 'from backup'
    assert calls == [USUAL, LOCAL] and gate.retry_attempts == 0 and gate.backup_today == 1
