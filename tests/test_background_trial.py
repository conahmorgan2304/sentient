"""Local structured trials have no authority, no primary latency and bounded evidence."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.sentient.ai import AIGate
from custom_components.sentient.background_trial import BackgroundTrial, CONF_BACKGROUND_TRIAL, decision, profile, valid_output

SCHEMA = {"speak": {"required": True, "selector": {"boolean": {}}},
          "message": {"required": False, "selector": {"text": {}}},
          "question": {"required": False, "selector": {"boolean": {}}},
          "topic_id": {"required": False, "selector": {"text": {}}}}
JOB = {"task_name": "Sentient: worth saying?", "entity_id": "ai_task.main",
       "instructions": "Private sample of a completed appliance", "structure": SCHEMA}
PRIMARY = {"data": {"speak": True, "message": "Washing finished", "question": False, "topic_id": "B"}}
WRONG = {"data": {"speak": True, "message": "The kettle is on", "question": False, "topic_id": "A"}}
MATCH = {"data": {"speak": True, "message": "The washing is finished.", "question": False, "topic_id": "B"}}


def options(**extra):
    return {"ai_task_entity": "ai_task.main", "ai_routing_enabled": True, "ai_routing_alternative": "ai_task.local",
            "ai_routing_alternative_cost": 0, "ai_routing_primary_cost": 0.01,
            "ai_routing_max_p95_ms": 5000, CONF_BACKGROUND_TRIAL: True, **extra}


def runtime(gate):
    return SimpleNamespace(ai=gate, speech=SimpleNamespace(guest_mode=False, _privacy_generation=0, _guest_generation=0))


def setup(hass, **extra):
    gate = AIGate(hass, "trial", options(**extra))
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    return gate, runtime(gate)


async def finish(gate):
    task = gate.background_trial.task
    assert task is not None
    await asyncio.gather(task, return_exceptions=True)
    await asyncio.sleep(0)


def test_validate_schema_and_decisions_without_claiming_prose_quality():
    assert valid_output(SCHEMA, PRIMARY["data"])
    assert valid_output(SCHEMA, MATCH["data"])
    assert decision("worth saying?", SCHEMA, PRIMARY["data"]) == decision("worth saying?", SCHEMA, MATCH["data"])
    assert decision("worth saying?", SCHEMA, PRIMARY["data"]) != decision("worth saying?", SCHEMA, WRONG["data"])
    assert decision("overnight reflection", SCHEMA, PRIMARY["data"]) is None
    assert not valid_output(SCHEMA, {"speak": True, "topic_id": "A"})
    assert not valid_output(SCHEMA, {"speak": "true"})
    assert not valid_output(SCHEMA, {"speak": False, "unexpected": "x"})
    assert not valid_output({"x": {"selector": {"number": {}}}}, {"x": 1})


@pytest.mark.parametrize("candidate, valid, agrees", [(MATCH, 1, 1), (WRONG, 1, 0), ({"data": {"speak": True}}, 0, 0)])
async def test_trial_runs_after_primary_without_delaying_or_serving_it(hass, candidate, valid, agrees):
    gate, rt = setup(hass, ai_routing_low_thinking_entity="ai_task.local", ai_routing_low_thinking_hint="{reasoning effort: low}")
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def service(data):
        calls.append(data)
        if data["entity_id"] == "ai_task.main":
            return PRIMARY
        started.set()
        await release.wait()
        return candidate

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)):
        assert await gate.async_call(JOB) == PRIMARY
        await asyncio.wait_for(started.wait(), 1)
        try:
            assert gate._routing_alternative_busy
            assert gate.background_trial.report()["jobs"] == []
            assert calls[1]["instructions"].endswith("{reasoning effort: low}")
            assert calls[1]["entity_id"] == "ai_task.local"
        finally:
            release.set()
            await finish(gate)
    report = gate.background_trial.report()
    row = report["jobs"][0]
    assert row["valid"] == valid and row["agreed"] == agrees and row["samples"] == row["decisions"] == 1
    assert not report["serving"] and not gate._routing_alternative_busy
    assert gate.service_attempts == 2 and not gate.failing
    assert "ai_task.local" not in gate._observed_by_entity
    persisted = json.dumps(gate.background_trial.saved())
    assert "Private sample" not in persisted and "Washing finished" not in persisted and "The kettle" not in persisted
    restored = BackgroundTrial(gate)
    restored.restore(json.loads(persisted))
    assert restored.report()["jobs"] == report["jobs"]
    gate.options = {**gate.options, "ai_routing_alternative": "ai_task.other"}
    other = BackgroundTrial(gate)
    other.restore(json.loads(persisted))
    assert not other.report()["jobs"]
    await gate.async_flush()


@pytest.mark.parametrize("reason", ["off", "cost", "guest", "voice", "media", "long", "unknown", "explicit", "busy", "isolated"])
async def test_trial_never_runs_outside_its_opt_in_and_scope(hass, reason):
    gate, rt = setup(hass)
    data = dict(JOB)
    if reason == "off": gate.options[CONF_BACKGROUND_TRIAL] = False
    if reason == "cost": gate.options["ai_routing_alternative_cost"] = 0.01
    if reason == "guest": rt.speech.guest_mode = True
    if reason == "voice": hass.states.async_set("assist_satellite.room", "listening")
    if reason == "media": data["attachments"] = [{"media_content_type": "image/jpeg"}]
    if reason == "long": data["instructions"] = "x" * 7000
    if reason == "unknown": data["task_name"] = "Sentient: arbitrary private question"
    if reason == "explicit": data["entity_id"] = "ai_task.explicit"
    if reason == "busy": gate._routing_alternative_busy = True
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(return_value=PRIMARY)) as call:
        assert await gate.async_call(data, isolated_provider=reason == "isolated") == PRIMARY
        assert gate.background_trial.task is None and call.await_count == 1
    await gate.async_flush()


async def test_voice_interrupt_cancels_trial_and_does_not_publish_output(hass):
    gate, rt = setup(hass)
    started = asyncio.Event()

    async def service(data):
        if data["entity_id"] == "ai_task.main":
            return PRIMARY
        started.set()
        await asyncio.Event().wait()

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)):
        assert await gate.async_call(JOB) == PRIMARY
        await asyncio.wait_for(started.wait(), 1)
        task = gate.background_trial.task
        hass.states.async_set("assist_satellite.room", "listening")
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(0)
    assert not gate.background_trial.report()["jobs"] and not gate._routing_alternative_busy
    assert gate.background_trial.report()["skips"]["interrupted_by_voice"] == 1
    await gate.async_flush()


def test_frigate_headroom_and_pose_work_protect_cameras(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.sentient.background_trial import resources_ready

    gate, rt = setup(hass)
    assert resources_ready(hass, rt)
    MockConfigEntry(domain="frigate", data={}).add_to_hass(hass)
    assert not resources_ready(hass, rt)  # no fresh passive camera evidence
    rt.frigate_health = SimpleNamespace(stats_fresh=lambda: True, stats={"camera.gate": {
        "camera_fps": 5.0, "process_fps": 5.0, "skipped_fps": 0.0}}, pose_reading=lambda: {"load": 30})
    assert resources_ready(hass, rt)
    rt.frigate_health.stats["camera.gate"]["skipped_fps"] = 0.6
    assert not resources_ready(hass, rt)
    rt.frigate_health.stats["camera.gate"]["skipped_fps"] = 0
    rt.frigate_health.pose_reading = lambda: {"load": 75}
    assert not resources_ready(hass, rt)
    rt.frigate_health.pose_reading = lambda: {"load": 20}
    rt.body_checks = SimpleNamespace(_task=object())
    assert not resources_ready(hass, rt)


def test_deep_background_jobs_have_longer_independent_time_budget():
    from custom_components.sentient.background_trial import timeout_for

    for kind in ("overnight reflection", "tidy memory"):
        assert timeout_for(kind) == 120
    assert timeout_for("write up a fault") == 180
    for kind in ("worth saying?", "tomorrow", "briefing", "the story of the day"):
        assert timeout_for(kind) == 30


async def test_deep_trial_yields_if_existing_camera_headroom_changes(hass):
    from custom_components.sentient import background_trial

    gate, rt = setup(hass)
    started = asyncio.Event()
    headroom = True
    job = {"task_name": "Sentient: overnight reflection", "entity_id": "ai_task.main", "instructions": "Fictional day",
           "structure": {"thoughts": {"required": False, "selector": {"text": {"multiple": True}}}}}
    primary = {"data": {"thoughts": ["A quiet day"]}}

    async def service(data):
        if data["entity_id"] == "ai_task.main":
            return primary
        started.set()
        await asyncio.Event().wait()

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)), patch.object(background_trial, "RESOURCE_POLL_SECONDS", 0.01), patch.object(background_trial, "resources_ready", side_effect=lambda *_: headroom):
        assert await gate.async_call(job) == primary
        await asyncio.wait_for(started.wait(), 1)
        task = gate.background_trial.task
        headroom = False
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 1)
        await asyncio.sleep(0)
    report = gate.background_trial.report()
    assert not report["jobs"] and report["skips"]["interrupted_by_resources_or_context"] == 1
    assert not gate._routing_alternative_busy and not gate.failing
    await gate.async_flush()


def test_long_sample_is_retained_without_clipping_to_a_minute(hass):
    from homeassistant.util import dt as dt_util
    from collections import deque

    gate, _ = setup(hass)
    gate.background_trial.rows["overnight reflection"] = deque([(dt_util.utcnow().timestamp(), True, None, 100001)])
    stored = json.loads(json.dumps(gate.background_trial.saved()))
    other = BackgroundTrial(gate)
    other.restore(stored)
    row = other.report()["jobs"][0]
    assert row["p95_ms"] == 100001 and row["time_limit_ms"] == 120000
