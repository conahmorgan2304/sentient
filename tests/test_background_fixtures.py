"""Explicit local fixture checks and longer diagnostic-only evidence windows."""
import asyncio
from collections import deque
from datetime import timedelta
import json
from types import MappingProxyType
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.background_fixtures import FIXTURES
from custom_components.sentient.background_trial import BackgroundTrial, READINESS_SAMPLES
from tests.test_background_trial import setup
from tests.test_websocket import _setup


@pytest.mark.parametrize("case", list(FIXTURES))
def test_each_frozen_fixture_has_deterministic_reference_and_rejects_invalid_response(case):
    fixture = FIXTURES[case]
    assert fixture.shape(fixture.reference)
    assert fixture.verify(fixture.reference), fixture.id
    assert not fixture.shape(None)
    if fixture.local_shape is not None:
        from custom_components.sentient.background_trial import valid_output

        assert valid_output(fixture.local_shape.structure, fixture.wire_reference)
        assert fixture.verify(fixture.local_shape.decode(fixture.wire_reference))
        assert fixture.local_shape.decode({}) is None


@pytest.mark.parametrize(("case", "bad"), [
    ("tags_kitchen", {"tags": "a10001: elephant\na10002: airplane"}),
    ("tidy_duplicates", {"remove": "", "merge": ""}),  # safe no-op not useful review proof
    ("tidy_uncertain", {"remove": "b10005", "merge": ""}),
    ("briefing_days", "Library return is tomorrow at 10:30. Collect parcel is tomorrow at 08:15."),
    ("briefing_partial", "Gym visit is today at 18:00."),
    ("briefing_reminder", "Dental check is tomorrow at 09:15. The reminder for Return book is at 17:00. A stranger is at the door."),
    ("story_held", {"moment_1": "The porch door opened. I announced it.",
                    "moment_2": "A person was seen at the side gate. I announced it."}),
    ("story_unknown", {"moment_1": "The house was empty.",
                       "moment_2": "A cat was seen beside the garage. I kept quiet."}),
    ("digest_health", "The conservatory sensor was unavailable. The kitchen was at 19 degrees. Everyone was out."),
    ("digest_visitor", "A courier left a parcel at the side door. The parcel alert was held during quiet hours."),
    ("digest_health", "The conservatory sensor is working now. The kitchen was at 19 degrees."),
    ("notice_start", {"speak": True, "message": "The iron is ready.", "question": False}),
    ("notice_finished", {"speak": True, "message": "I've switched the coffee machine off.", "question": False}),
    ("notice_mixed", {"speak": True, "message": "The iron is ready.", "question": False, "topic_id": "f001-2"}),
    ("notice_mixed", {"speak": True, "message": "The bread maker is ready.", "question": False, "topic_id": "f001-1"}),
    ("tomorrow_quiet", {"choice": "report_frost"}),
    ("tomorrow_frost", {"choice": "quiet"}),
    ("reflection_choices", {"correction": "m1_green", "lesson": "desk_lamp"}),
    ("reflection_full", {"memories": [], "lessons": [], "outdated": [], "story": "The house was empty."}),
])
def test_fixture_compares_usefulness_and_precise_facts_not_just_format(case, bad):
    fixture = FIXTURES[case]
    assert fixture.shape(bad)
    assert not fixture.verify(bad)



@pytest.mark.parametrize(("case", "wrong"), [
    ("story_held", {"moment_1": "spoken", "moment_2": "quiet"}),
    ("story_held", {"phone_1": True}),
    ("story_held", {"phone_2": "false"}),
    ("story_unknown", {"moment_1": "held", "moment_2": "recorded"}),
    ("story_unknown", {"moment_3": "recorded"}),
])
def test_story_local_contract_rejects_changed_delivery_and_event_binding(case, wrong):
    fixture = FIXTURES[case]
    assert fixture.local_shape.decode({**fixture.wire_reference, **wrong}) is None


def register_local(hass, rt, *, url="http://127.0.0.1:11434", model="granite4.2", cost=0):
    rt.options.update({"ai_routing_enabled": True, "ai_routing_background_trial": True,
                       "ai_task_entity": "ai_task.main", "ai_routing_alternative": "ai_task.local",
                       "ai_routing_alternative_cost": cost, "ai_routing_primary_cost": 0.01})
    hass.states.async_set("ai_task.main", "idle")
    cfg = MockConfigEntry(domain="ollama", data={"url": url})
    cfg.add_to_hass(hass)
    sub = ConfigSubentry(data=MappingProxyType({"model": model}), subentry_type="ai_task", title="Local", unique_id=None)
    hass.config_entries.async_add_subentry(cfg, sub)
    local = entity_registry.async_get(hass).async_get_or_create(
        "ai_task", "ollama", "local", suggested_object_id="local", config_entry=cfg, config_subentry_id=sub.subentry_id)
    hass.states.async_set(local.entity_id, "idle")
    assert local.entity_id == "ai_task.local"
    return cfg, sub


@pytest.mark.parametrize("fixture_id", ["tags_kitchen", "story_held", "story_unknown", "digest_health", "notice_mixed",
                                               "tomorrow_frost", "reflection_choices", "reflection_full"])
async def test_admin_fixture_endpoint_one_local_dispatch_no_primary_or_production_credit(hass, hass_ws_client, fixture_id):
    entry = await _setup(hass)
    rt = entry.runtime_data
    register_local(hass, rt)
    ai = rt.ai
    ws = await hass_ws_client(hass)
    fixture = FIXTURES[fixture_id]
    with patch.object(ai, "_async_service", AsyncMock(return_value={"data": fixture.wire_reference if fixture.local_shape else fixture.reference})) as service:
        await ws.send_json({"id": 1, "type": "sentient/ai/routing/calibrate", "action": "fixture_status"})
        status = await ws.receive_json()
        assert status["success"] and status["result"]["fixture_lab"]["enabled"]
        service.assert_not_called()
        await ws.send_json({"id": 2, "type": "sentient/ai/routing/calibrate", "action": "fixture_run",
                            "fixture_id": fixture.id})
        result = await ws.receive_json()
    assert result["success"], result
    assert result["result"]["fixture_run"] == {"status": "passed", "attempted": True}
    assert service.call_count == 1 and service.call_args.args[0]["entity_id"] == "ai_task.local"
    report = result["result"]["fixture_lab"]
    assert not report["production_credit"] and not report["eligible_to_serve"]
    assert next(f for f in report["families"] if f["job"] == fixture.family)["passed"] == 1
    assert ai.service_attempts == 1 and ai.background_trial.attempts == 0
    assert not ai._observed_by_entity and not ai.background_trial.rows
    assert ai.routing_usage.report()["today"]["replaced"] == 0
    readiness = ai.background_trial.readiness()
    family = next(row for row in readiness if row["job"] == fixture.family)
    assert family["samples"] == 0 and family["fixture_passed"] == 1 and not family["eligible_to_serve"]
    saved = json.dumps(ai.background_trial.saved())
    assert "Washing" not in saved and "kettle is beside" not in saved.lower()
    restored = BackgroundTrial(ai)
    restored.restore(json.loads(saved))
    assert restored.fixture_lab.report() == report
    await ai.async_flush()


@pytest.mark.parametrize("action", ["fixture_run", "fixture_status"])
async def test_fixture_endpoint_read_only_user_cannot_trigger_or_inspect(hass, hass_ws_client, hass_read_only_access_token, action):
    entry = await _setup(hass)
    register_local(hass, entry.runtime_data)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    with patch.object(entry.runtime_data.ai, "_async_service", AsyncMock()) as service:
        await ws.send_json({"id": 1, "type": "sentient/ai/routing/calibrate", "action": action,
                            "fixture_id": "tags_kitchen"})
        result = await ws.receive_json()
        assert not result["success"] and result["error"]["code"] == "unauthorized"
        service.assert_not_called()


@pytest.mark.parametrize(("url", "model", "cost"), [
    ("https://ollama.example.invalid", "granite4.2", 0),
    ("http://127.0.0.1:11434", "qwen3:cloud", 0),
    ("http://127.0.0.1:11434", "granite4.2", 0.01),
])
async def test_zero_estimate_alone_is_not_enough_for_fixture_dispatch(hass, hass_ws_client, url, model, cost):
    entry = await _setup(hass)
    register_local(hass, entry.runtime_data, url=url, model=model, cost=cost)
    ws = await hass_ws_client(hass)
    with patch.object(entry.runtime_data.ai, "_async_service", AsyncMock()) as service:
        await ws.send_json({"id": 1, "type": "sentient/ai/routing/calibrate", "action": "fixture_run",
                            "fixture_id": "tags_kitchen"})
        result = await ws.receive_json()
        assert not result["success"] and result["error"]["code"] == "local_candidate_required"
        service.assert_not_called()


async def test_fixture_rejects_primary_unknown_id_and_voice_busy_without_dispatch(hass, hass_ws_client):
    entry = await _setup(hass)
    ai = entry.runtime_data.ai
    register_local(hass, entry.runtime_data)
    ws = await hass_ws_client(hass)
    with patch.object(ai, "_async_service", AsyncMock()) as service:
        for i, provider, fixture, error in ((1, "primary", "tags_kitchen", "invalid_target"),
                                            (2, "alternative", "unknown", "unknown_fixture")):
            await ws.send_json({"id": i, "type": "sentient/ai/routing/calibrate", "action": "fixture_run",
                                "provider": provider, "fixture_id": fixture})
            result = await ws.receive_json()
            assert not result["success"] and result["error"]["code"] == error
        with ai.foreground_turn():
            await ws.send_json({"id": 3, "type": "sentient/ai/routing/calibrate", "action": "fixture_run",
                                "fixture_id": "tags_kitchen"})
            result = await ws.receive_json()
        assert result["success"] and result["result"]["fixture_run"] == {"status": "deferred", "attempted": False}
        service.assert_not_awaited()
    assert ai.service_attempts == 0 and ai.background_trial.attempts == 0


async def test_running_fixture_yields_to_voice_without_backup_or_paid_retry(hass):
    entry = await _setup(hass)
    rt = entry.runtime_data
    register_local(hass, rt)
    ai = rt.ai
    ai.refresh_provider_identities()
    started = asyncio.Event()
    calls = []

    async def service(data):
        calls.append(data["entity_id"])
        started.set()
        await asyncio.Event().wait()

    with patch.object(ai, "_async_service", AsyncMock(side_effect=service)):
        task = asyncio.create_task(ai.background_trial.fixture_lab.async_run(rt, "briefing_days"))
        await asyncio.wait_for(started.wait(), 2)
        with ai.foreground_turn():
            result = await asyncio.wait_for(task, 2)
    assert result == {"status": "deferred", "attempted": True}
    assert calls == ["ai_task.local"] and ai.service_attempts == 1
    assert ai.failed_today == 0 and ai.background_trial.attempts == 0 and not ai._observed_by_entity
    assert not ai._routing_alternative_busy and ai.background_trial.recovery_until
    await ai.async_flush()


def test_rare_family_diagnostic_window_allows_natural_samples_without_promotion(hass, freezer):
    gate, _ = setup(hass)
    trial = gate.background_trial
    now = dt_util.utcnow().timestamp()
    # Twenty weekly tidy jobs in 133 days and nightly tags in 19 days.
    for kind, days in (("tidy memory", 7), ("related words for memories", 1), ("briefing", 1)):
        stamps = [now - i * days * 86400 for i in range(READINESS_SAMPLES - 1, -1, -1)]
        trial.rows[kind] = deque((stamp, True, None, 100) for stamp in stamps)
        trial.checks[kind] = deque((stamp, True, True) for stamp in stamps)
        trial.review.rows[kind] = deque((stamp, "accept") for stamp in stamps[-5:])
    restored = BackgroundTrial(gate)
    restored.restore(json.loads(json.dumps(trial.saved())))
    rows = {row["job"]: row for row in restored.readiness()}
    assert all(rows[k]["samples"] == READINESS_SAMPLES and rows[k]["checks"] == READINESS_SAMPLES
               and rows[k]["reason"] == "not_semantic_proof" and not rows[k]["eligible_to_serve"]
               for k in ("tidy memory", "related words for memories", "briefing"))
    assert rows["tidy memory"]["readiness_window_days"] == 180
    assert rows["briefing"]["routing_quality_window_days"] == 14
    freezer.tick(timedelta(days=181))
    assert all(r["samples"] == 0 for r in restored.readiness())


async def test_registered_same_model_restart_preserves_calibration_trial_and_old_fixture(hass):
    from custom_components.sentient.ai import AIGate

    entry = await _setup(hass)
    rt = entry.runtime_data
    ai = rt.ai
    register_local(hass, rt)
    cfg = MockConfigEntry(domain="google_generative_ai_conversation", data={})
    cfg.add_to_hass(hass)
    sub = ConfigSubentry(data=MappingProxyType({"model": "fictional-cloud"}), subentry_type="ai_task",
                         title="Primary", unique_id=None)
    hass.config_entries.async_add_subentry(cfg, sub)
    entity_registry.async_get(hass).async_get_or_create(
        "ai_task", cfg.domain, "main", suggested_object_id="main", config_entry=cfg,
        config_subentry_id=sub.subentry_id)
    ai.refresh_provider_identities()
    for provider in ("ai_task.main", "ai_task.local"):
        for _ in range(24):
            ai._record_outcome({"entity_id": provider, "task_name": "Sentient routing calibration"}, True, 100)
    stamp = dt_util.utcnow().timestamp()
    ai.background_trial.rows["the story of the day"] = deque([(stamp, True, None, 125)])
    ai.background_trial.checks["the story of the day"] = deque([(stamp, True, True)])
    old = FIXTURES["briefing_days"]
    with patch.object(ai, "_async_service", AsyncMock(return_value={"data": old.wire_reference if old.local_shape else old.reference})):
        assert (await ai.background_trial.fixture_lab.async_run(rt, old.id))["status"] == "passed"
    await ai.async_flush()
    restored = AIGate(hass, entry.entry_id, dict(rt.options))
    await restored.async_start()
    assert restored._provider_identities == ai._provider_identities
    assert all(len(restored._observed_by_entity[k]) == 24 for k in ("ai_task.main", "ai_task.local"))
    assert restored.background_trial.rows == ai.background_trial.rows
    assert restored.background_trial.checks == ai.background_trial.checks
    assert restored.background_trial.fixture_lab.rows == ai.background_trial.fixture_lab.rows
    assert len(restored.background_trial.fixture_lab.report()["fixtures"]) == len(FIXTURES) == 20
    await restored.async_flush()


@pytest.mark.parametrize('bad', [False, True])
async def test_real_memory_tag_shadow_uses_keyed_choice_never_applies_candidate(hass, bad):
    from tests.test_background_trial import finish

    entry = await _setup(hass)
    rt = entry.runtime_data
    register_local(hass, rt)
    mem = rt.memory.add('The kettle is beside the toaster')
    calls = []

    async def service(data):
        calls.append(data)
        if data['entity_id'] == 'ai_task.main':
            return {'data': {'tags': f'{mem.id}: brew'}}
        assert set(data['structure']) == {f'm_{mem.id}'}
        return {'data': {f'm_{mem.id}': 'invented' if bad else 'tea'}}

    with patch.object(rt.ai, '_async_service', AsyncMock(side_effect=service)):
        assert (await rt.upkeep.async_tag_memories())['tagged'] == 1
        await finish(rt.ai)
    assert len(calls) == 2 and mem.tags == ['brew']
    row = next(r for r in rt.ai.background_trial.readiness() if r['job'] == 'related words for memories')
    assert row['samples'] == 1 and row['valid'] == int(not bad)
    assert not row['eligible_to_serve']
    assert rt.ai.routing_usage.report()['today']['replaced'] == 0


@pytest.mark.parametrize('bad', [False, True])
async def test_real_notice_shadow_only_selects_grounded_completion(hass, bad):
    from datetime import UTC, datetime

    from custom_components.sentient.notice import Change
    from tests.test_background_trial import finish

    entry = await _setup(hass)
    rt = entry.runtime_data
    register_local(hass, rt)
    rt.noticer.options = rt.options
    rt.ai.refresh_provider_identities()
    now = datetime.now(UTC)
    iron = Change('sensor.iron', 'Iron Status', 'Kitchen', 'standby', 'heating', '', now)
    bread = Change('sensor.bread', 'Bread maker', 'Kitchen', 'running', 'done', '', now)
    topics = {'first': [iron], 'second': [bread]}
    primary = {'speak': True, 'message': 'The bread maker has finished.', 'question': False, 'topic_id': 'second'}
    calls = []

    async def service(data):
        calls.append(data)
        if data['entity_id'] == 'ai_task.main':
            return {'data': primary}
        assert data['structure']['choice']['selector']['select']['options'] == ['quiet', 'second']
        return {'data': {'choice': 'first' if bad else 'second'}}

    with patch.object(rt.ai, '_async_service', AsyncMock(side_effect=service)):
        assert await rt.noticer._async_ask_ai([iron, bread], topics=topics) == primary
        assert rt.ai.background_trial.task is not None, (rt.ai.background_trial.report()["skips"], rt.ai.background_trial.report()["opportunities"], calls)
        await finish(rt.ai)
    assert len(calls) == 2
    row = next(r for r in rt.ai.background_trial.readiness() if r['job'] == 'worth saying?')
    assert row['samples'] == 1 and row['valid'] == int(not bad)
    assert not row['eligible_to_serve']
    assert rt.ai.routing_usage.report()['today']['replaced'] == 0
