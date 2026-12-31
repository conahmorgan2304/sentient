"""The explicit smart/background backup model shares the optional local runner."""
import asyncio
from collections import deque
from time import monotonic
from types import MappingProxyType
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import entity_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.ai import AIGate, AIUnavailable
from custom_components.sentient.const import CONF_HYBRID_AI_ROUTING
from custom_components.sentient.model_routing import shares_alternative_runner
from tests.test_phase2_model_routing import _options
from tests.test_routing_usage import JOB, ready

SMART = {"task_name": "Sentient: overnight reflection", "entity_id": "ai_task.fast",
         "instructions": "Some bounded evidence", "structure": {
             "thought": {"required": True, "selector": {"text": {}}}}}


async def test_explicit_smart_background_uses_shared_slot_and_yields_to_foreground(hass):
    gate = ready(hass)
    started = asyncio.Event()
    calls = []

    async def service(data):
        calls.append(data["entity_id"])
        started.set()
        await asyncio.Event().wait()

    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        job = asyncio.create_task(gate.async_call(SMART))
        await asyncio.wait_for(started.wait(), 2)
        assert gate._routing_alternative_busy
        with pytest.raises(AIUnavailable, match="busy; deferred"):
            await gate.async_call(SMART)
        with gate.foreground_turn():
            with pytest.raises(AIUnavailable, match="yielded"):
                await asyncio.wait_for(job, 2)
    assert calls == ["ai_task.fast"] and gate.service_attempts == 1
    assert not gate.failed_today and not gate._routing_alternative_busy
    assert gate.background_trial.recovery_until
    await gate.async_flush()


async def test_completed_explicit_local_job_is_not_primary_health_or_cost_substitution(hass):
    gate = ready(hass)
    gate.fails_in_row = 3
    gate._usual_tried = monotonic()
    gate.options["backup_ai_task"] = "ai_task.main"
    with patch.object(gate, "_async_service", AsyncMock(return_value={"data": {"thought": "Safe."}})) as service:
        assert await gate.async_call(SMART) == {"data": {"thought": "Safe."}}
    assert service.call_args.args[0]["entity_id"] == "ai_task.fast"
    assert gate.fails_in_row == 3
    assert gate.routing_usage.report()["today"]["replaced"] == 0
    await gate.async_flush()


async def test_background_backup_defers_if_shared_alternative_is_busy(hass):
    gate = ready(hass)
    gate.options["backup_ai_task"] = "ai_task.fast"
    gate._routing_alternative_busy = True  # an existing local job owns the runner
    calls = []

    async def service(data):
        calls.append(data["entity_id"])
        raise RuntimeError("provider disconnected")

    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        with pytest.raises(AIUnavailable, match="busy; deferred"):
            await gate.async_call(JOB)
    assert calls == ["ai_task.main"] and gate.service_attempts == 1
    assert gate.fails_in_row == 1 and gate.backup_today == 0
    # A normally backup-first path must not turn contention into a new
    # ordinary-provider dispatch either.
    gate.fails_in_row = 3
    gate._usual_tried = monotonic()
    calls.clear()
    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        with pytest.raises(AIUnavailable, match="busy; deferred"):
            await gate.async_call(JOB)
    assert calls == [] and gate.service_attempts == 1
    await gate.async_flush()


async def test_available_background_backup_and_smart_job_share_slot(hass):
    gate = ready(hass)
    gate.options["backup_ai_task"] = "ai_task.fast"
    gate.fails_in_row = 3
    gate._usual_tried = monotonic()
    calls = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def service(data):
        calls.append(data["entity_id"])
        started.set()
        await release.wait()
        return {"data": "Local answer."}

    # Force the existing normal route to choose primary first, then its
    # working local backup, without inventing any successful calibration.
    gate._observed_by_entity.clear()
    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        job = asyncio.create_task(gate.async_call(JOB))
        await asyncio.wait_for(started.wait(), 2)
        assert gate._routing_alternative_busy
        with pytest.raises(AIUnavailable, match="busy; deferred"):
            await gate.async_call(SMART)
        release.set()
        assert await job == {"data": "Local answer."}
    assert calls == ["ai_task.fast"] and gate.service_attempts == 1
    assert gate.backup_today == 1 and not gate._routing_alternative_busy
    assert gate.fails_in_row == 3
    await gate.async_flush()


def register_model(hass, name, model, url, cfg=None):
    cfg = cfg or MockConfigEntry(domain="ollama", data={"url": url})
    if hass.config_entries.async_get_entry(cfg.entry_id) is None:
        cfg.add_to_hass(hass)
    sub = ConfigSubentry(data=MappingProxyType({"model": model}), subentry_type="ai_task", title=name, unique_id=None)
    hass.config_entries.async_add_subentry(cfg, sub)
    entry = entity_registry.async_get(hass).async_get_or_create(
        "ai_task", "ollama", name, suggested_object_id=name, config_entry=cfg, config_subentry_id=sub.subentry_id)
    hass.states.async_set(entry.entity_id, "idle")
    return cfg, sub


async def test_distinct_ollama_models_share_known_runner_not_names(hass):
    opts = _options(ai_task_entity="ai_task.main")
    server, _ = register_model(hass, "fast", "granite4.2", "http://127.0.0.1:11434")
    register_model(hass, "same", "granite4.1", "ignored", cfg=server)
    register_model(hass, "separate_entry", "granite4.1", "http://127.0.0.1:11434/")
    register_model(hass, "different", "granite4.2", "http://127.0.0.1:11435")
    assert shares_alternative_runner(hass, opts, "ai_task.same")
    assert shares_alternative_runner(hass, opts, "ai_task.separate_entry")
    assert not shares_alternative_runner(hass, opts, "ai_task.different")
    gate = AIGate(hass, "same-runner", opts)
    gate._routing_alternative_busy = True
    with patch.object(gate, "_async_service", AsyncMock()) as call:
        with pytest.raises(AIUnavailable, match="busy; deferred"):
            await gate.async_call({**SMART, "entity_id": "ai_task.same"})
        call.assert_not_awaited()
    await gate.async_flush()


@pytest.mark.parametrize("normal_routing", [False, True])
async def test_hybrid_language_evidence_only_restores_for_unchanged_known_provider(hass, normal_routing):
    opts = _options(ai_task_entity="ai_task.main", ai_routing_enabled=normal_routing,
                    **{CONF_HYBRID_AI_ROUTING: True})
    register_model(hass, "main", "remote", "http://primary.local:11434")
    local, sub = register_model(hass, "fast", "granite4.1", "http://local-runner.local:11434")
    gate = AIGate(hass, "hybrid-identity", opts)
    gate.refresh_provider_identities()
    gate.hybrid.samples = {("ai_task.main", "fr"): deque([(True, 1000)] * 3),
                           ("ai_task.fast", "fr"): deque([(True, 500)] * 3)}
    await gate.async_flush()
    hass.config_entries.async_update_subentry(local, sub, data={"model": "granite4.2"})
    restarted = AIGate(hass, "hybrid-identity", opts)
    await restarted.async_start()
    assert set(restarted.hybrid.samples) == {("ai_task.main", "fr")}
    await restarted.async_flush()


async def test_explicit_caller_timeout_not_p95_limits_background_latency(hass):
    gate = ready(hass)
    gate.options["ai_routing_max_p95_ms"] = 500

    async def service(data):
        await asyncio.sleep(0.55)
        return {"data": "Local answer."}

    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)) as call:
        assert await gate.async_call(JOB, timeout=1) == {"data": "Local answer."}
    assert call.call_count == 1 and call.call_args.args[0]["entity_id"] == "ai_task.fast"
    await gate.async_flush()


async def test_changing_only_backup_model_keeps_pair_evidence(hass):
    opts = _options(ai_task_entity="ai_task.main", ai_routing_background_trial=True,
                    ai_routing_alternative_cost=0, backup_ai_task="ai_task.spare",
                    **{CONF_HYBRID_AI_ROUTING: True})
    register_model(hass, "main", "remote", "http://primary.local:11434")
    register_model(hass, "fast", "granite4.1", "http://local-runner.local:11434")
    backup, sub = register_model(hass, "spare", "granite4.1", "http://local-runner.local:11434")
    gate = AIGate(hass, "backup-identity", opts)
    gate.refresh_provider_identities()
    gate.hybrid.samples = {("ai_task.main", "fr"): deque([(True, 1000)] * 3),
                           ("ai_task.fast", "fr"): deque([(True, 500)] * 3)}
    gate.background_trial._count("briefing", "considered")
    profile = gate.background_trial._profile()
    hass.config_entries.async_update_subentry(backup, sub, data={"model": "granite4.2"})
    gate.refresh_provider_identities()
    assert gate.background_trial._profile() == profile
    assert gate.background_trial.report()["opportunities"]["today"]["briefing"]["considered"] == 1
    assert set(gate.hybrid.samples) == {("ai_task.main", "fr"), ("ai_task.fast", "fr")}
    await gate.async_flush()


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())
