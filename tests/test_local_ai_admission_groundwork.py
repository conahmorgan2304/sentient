"""Local AI evidence and foreground admission through actual AIGate entry points."""
import asyncio
import json
from datetime import timedelta
from types import MappingProxyType
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import entity_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.ai import AIGate, AIUnavailable
from custom_components.sentient.background_trial import BackgroundTrial, resources_ready
from tests.test_background_trial import JOB as TRIAL_JOB, MATCH, PRIMARY, finish, setup
from tests.test_routing_usage import JOB, ready


async def test_trial_opportunities_retained_by_family_without_content_or_extra_primary_calls(hass):
    gate, rt = setup(hass)
    long = {**TRIAL_JOB, "task_name": "Sentient: tomorrow", "instructions": "private" * 1000}
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=[PRIMARY, MATCH, PRIMARY])) as call:
        assert await gate.async_call(TRIAL_JOB) == PRIMARY
        await finish(gate)
        assert await gate.async_call(long) == PRIMARY
    assert call.await_count == 3  # two existing ordinary jobs, only one local trial
    report = gate.background_trial.report()["opportunities"]
    assert report["scope"] == "completed_provider_responses"
    assert report["today"]["worth saying?"]["considered"] == 1
    assert report["today"]["worth saying?"]["dispatched"] == 1
    assert report["today"]["worth saying?"]["valid"] == 1
    assert report["today"]["tomorrow"]["considered"] == 1
    assert report["today"]["tomorrow"]["skipped_by_reason"] == {"long_prompt": 1}
    saved = json.dumps(gate.background_trial.saved())
    assert not any(word in saved for word in ("Private sample", "Washing finished", "privateprivate"))
    restored = BackgroundTrial(gate)
    restored.restore(json.loads(saved))
    assert restored.report()["opportunities"] == report
    gate.forget_sent()
    assert gate.background_trial.report()["opportunities"]["today"] == {}
    await gate.async_flush()


async def test_fingerprint_invalidates_changed_local_model_but_preserves_primary_probes(hass):
    from tests.test_phase2_model_routing import _options, _observations

    opts = _options(ai_task_entity="ai_task.main", ai_routing_background_trial=True, ai_routing_alternative_cost=0)
    reg = entity_registry.async_get(hass)

    def provider(name, model):
        cfg = MockConfigEntry(domain="ollama", data={"url": "http://private-endpoint:11434", "api_key": "private-key"})
        cfg.add_to_hass(hass)
        sub = ConfigSubentry(data=MappingProxyType({"model": model, "num_ctx": 4096}),
                             subentry_type="ai_task", title=name, unique_id=None)
        hass.config_entries.async_add_subentry(cfg, sub)
        entry = reg.async_get_or_create("ai_task", "ollama", name, suggested_object_id=name,
                                        config_entry=cfg, config_subentry_id=sub.subentry_id)
        hass.states.async_set(entry.entity_id, "idle")
        return cfg, sub

    provider("main", "primary")
    local, sub = provider("fast", "granite4.1")
    gate = AIGate(hass, "identity", opts)
    for entity, samples in _observations().items():
        for ok, ms in samples:
            gate._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, ok, ms)
    gate.background_trial._count("briefing", "considered")
    old_identity = gate._provider_identities["ai_task.fast"]
    stored = json.dumps(gate._storage_data())
    assert "private-endpoint" not in stored and "private-key" not in stored and "granite4.1" not in stored
    await gate.async_flush()
    hass.config_entries.async_update_subentry(local, sub, data={"model": "granite4.2", "num_ctx": 4096})
    resumed = AIGate(hass, "identity", opts)
    await resumed.async_start()
    assert resumed._provider_identities["ai_task.fast"] != old_identity
    assert "ai_task.fast" not in resumed._observed_by_entity
    assert len(resumed._observed_by_entity["ai_task.main"]) == 24
    assert resumed.background_trial.report()["opportunities"]["today"] == {}
    with patch.object(resumed, "_async_service", AsyncMock(return_value={"data": "A quiet day."})) as call:
        await resumed.async_call(JOB)
    assert call.call_args.args[0]["entity_id"] == "ai_task.main"
    await resumed.async_flush()


async def test_running_routed_background_work_yields_without_paid_retry(hass):
    gate = ready(hass)
    started = asyncio.Event()
    called = []

    async def service(data):
        called.append(data["entity_id"])
        started.set()
        await asyncio.Event().wait()

    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        job = asyncio.create_task(gate.async_call(JOB))
        await asyncio.wait_for(started.wait(), 2)
        with gate.foreground_turn():
            with pytest.raises(AIUnavailable, match="yielded"):
                await asyncio.wait_for(job, 2)
    assert called == ["ai_task.fast"]
    assert not gate._routing_alternative_busy and gate.background_trial.recovery_until
    assert not gate.failed_today and gate.routing_usage.report()["today"]["replaced"] == 0
    await gate.async_flush()


async def test_background_route_uses_stall_watchdog_not_calibrated_latency_as_deadline(hass):
    gate = ready(hass)
    gate.options["ai_routing_max_p95_ms"] = 500

    async def service(data):
        await asyncio.sleep(0.55)
        return {"data": "A quiet day."}

    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)) as call:
        assert await gate.async_call(JOB) == {"data": "A quiet day."}
    assert call.call_count == 1 and call.call_args.args[0]["entity_id"] == "ai_task.fast"
    await gate.async_flush()


async def test_configured_host_pressure_and_stale_telemetry_defer_without_guessing(hass, freezer):
    gate, rt = setup(hass)
    reg = entity_registry.async_get(hass)
    cpu = reg.async_get_or_create("sensor", "systemmonitor", "cpu", translation_key="processor_use").entity_id
    mem = reg.async_get_or_create("sensor", "systemmonitor", "ram", translation_key="memory_use_percent").entity_id
    hass.states.async_set(cpu, "30")
    hass.states.async_set(mem, "60")
    assert resources_ready(hass, rt)
    hass.states.async_set(mem, "90")
    assert not resources_ready(hass, rt)
    hass.states.async_set(mem, "60")
    freezer.tick(timedelta(minutes=3))
    assert not resources_ready(hass, rt)
    hass.states.async_set(cpu, "30")
    hass.states.async_set(mem, "60")
    assert resources_ready(hass, rt)


async def test_daily_trial_allowance_survives_a_model_change_and_restart(hass):
    from custom_components.sentient.background_trial import CONF_TRIAL_DAILY_LIMIT
    from tests.test_background_fixtures import register_local

    gate, rt = setup(hass, **{CONF_TRIAL_DAILY_LIMIT: 1})
    rt.options = gate.options
    hass.states.async_remove("ai_task.local")
    local, subentry = register_local(hass, rt, model="granite4.1")
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=[PRIMARY, MATCH])):
        assert await gate.async_call(TRIAL_JOB) == PRIMARY
        await finish(gate)
    assert gate.background_trial.report()["attempts_today"] == 1
    await gate.async_flush()
    same_profile = AIGate(hass, "trial", gate.options)
    await same_profile.async_start()
    assert same_profile.background_trial.report()["attempts_today"] == 1
    assert same_profile.background_trial.report()["jobs"][0]["samples"] == 1

    hass.config_entries.async_update_subentry(local, subentry, data={"model": "granite4.2"})
    fresh = rt.ai = AIGate(hass, "trial", gate.options)
    await fresh.async_start()
    assert fresh.background_trial.report()["attempts_today"] == 0
    assert fresh.routing_usage.report()["today"]["trial_calls"] == 1
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(fresh, "_async_service", AsyncMock(return_value=PRIMARY)) as call:
        assert await fresh.async_call(TRIAL_JOB) == PRIMARY
        if fresh.background_trial.task is not None:
            await finish(fresh)
    assert [args.args[0]["entity_id"] for args in call.await_args_list] == ["ai_task.main"]
    report = fresh.background_trial.report()
    assert report["budget_dispatches_today"] == 1 and report["skips"] == {"trial_limit": 1}
    assert report["jobs"] == [] and not report["serving"]
    await fresh.async_flush()


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())
