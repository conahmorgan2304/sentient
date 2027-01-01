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
    usage = gate.describe()["routing_usage"]["today"]
    assert usage["trial_calls"] == 1 and usage["replaced"] == 0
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


def test_frigate_headroom_protects_cameras(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.sentient.background_trial import resources_ready

    gate, rt = setup(hass)
    assert resources_ready(hass, rt)
    MockConfigEntry(domain="frigate", data={}).add_to_hass(hass)
    assert not resources_ready(hass, rt)  # no fresh passive camera evidence
    rt.frigate_health = SimpleNamespace(stats_fresh=lambda: True, stats={"camera.gate": {
        "camera_fps": 5.0, "process_fps": 5.0, "skipped_fps": 0.0}}, load_reading=lambda: {"load": 30, "all_camera_rates_ready": True})
    assert resources_ready(hass, rt)
    rt.frigate_health.stats["camera.gate"]["skipped_fps"] = 0.6
    assert not resources_ready(hass, rt)
    rt.frigate_health.stats["camera.gate"]["skipped_fps"] = 0
    rt.frigate_health.load_reading = lambda: {"load": 75, "all_camera_rates_ready": True}
    assert not resources_ready(hass, rt)


@pytest.mark.parametrize("limit, expected", [(0, 14), (3, 3)])
async def test_adaptive_trial_passes_old_count_limit_and_respects_optional_cap(hass, limit, expected):
    from custom_components.sentient.background_trial import CONF_TRIAL_DAILY_LIMIT

    gate, rt = setup(hass, **{CONF_TRIAL_DAILY_LIMIT: limit})
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(return_value=MATCH)) as call:
        for _ in range(14):
            gate.background_trial.consider(JOB, PRIMARY)
            if gate.background_trial.task is not None:
                await finish(gate)
        assert call.await_count == expected
    report = gate.background_trial.report()
    assert report["attempts_today"] == expected and report["daily_limit"] == limit
    assert report["jobs"][0]["valid"] == expected
    restored = BackgroundTrial(gate)
    restored.restore(json.loads(json.dumps(gate.background_trial.saved())))
    assert restored.report()["attempts_today"] == expected
    await gate.async_flush()


async def test_slow_briefing_has_no_foreground_deadline(hass):
    from custom_components.sentient import background_trial

    gate, rt = setup(hass)
    data = {**JOB, "task_name": "Sentient: briefing"}
    assert background_trial.NO_RESULT_WATCHDOG_SECONDS == 600
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(return_value=MATCH)), patch.object(background_trial, "monotonic", side_effect=[0, 310]):
        gate.background_trial.consider(data, PRIMARY)
        await finish(gate)
    row = gate.background_trial.report()["jobs"][0]
    assert row["valid"] == 1 and row["p95_ms"] == 310000 and row["watchdog_ms"] == 600000
    await gate.async_flush()


async def test_no_result_watchdog_releases_trial_without_blaming_primary(hass):
    from custom_components.sentient import background_trial

    gate, rt = setup(hass)
    async def service(data):
        await asyncio.Event().wait()

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)), patch.object(background_trial, "NO_RESULT_WATCHDOG_SECONDS", 0.01):
        gate.background_trial.consider(JOB, PRIMARY)
        await finish(gate)
    report = gate.background_trial.report()
    assert report["jobs"][0]["valid"] == 0
    assert report["skips"]["no_result_watchdog"] == 1
    assert not gate._routing_alternative_busy and not gate.failing
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(gate, "_async_service", new=AsyncMock(return_value=MATCH)) as call:
        gate.background_trial.consider(JOB, PRIMARY)
        assert gate.background_trial.task is None and call.await_count == 0
        assert gate.background_trial.report()["skips"]["provider_recovery"] == 1
    await gate.async_flush()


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
    gate.background_trial.rows["overnight reflection"] = deque([(dt_util.utcnow().timestamp(), True, None, 350001)])
    stored = json.loads(json.dumps(gate.background_trial.saved()))
    other = BackgroundTrial(gate)
    other.restore(stored)
    row = other.report()["jobs"][0]
    assert row["p95_ms"] == 350001 and row["watchdog_ms"] == 600000


async def test_guest_does_not_dispatch_or_count_a_trial(hass):
    gate, rt = setup(hass)
    rt.speech.guest_mode = True
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(
            gate, "_async_service", AsyncMock()) as service:
        gate.background_trial.consider(JOB, PRIMARY)
        assert gate.background_trial.task is None
    service.assert_not_awaited()
    assert gate.describe()["routing_usage"]["today"]["trial_calls"] == 0
    assert gate.describe()["routing_usage"]["today"]["replaced"] == 0


def test_readiness_never_promotes_even_clean_guarded_and_reviewed_samples(hass):
    from collections import deque
    from homeassistant.util import dt as dt_util

    gate, _ = setup(hass)
    trial = gate.background_trial
    stamp = dt_util.utcnow().timestamp()
    story = "the story of the day"
    initial = trial.report()["readiness"]
    assert {row["job"] for row in initial} == {"worth saying?", "tomorrow", "overnight reflection",
                                               "the story of the day", "tidy memory", "write up a fault",
                                               "briefing", "related words for memories", "daily digest"}
    assert all(row["reason"] == "more_comparisons" for row in initial)
    # Keep test timestamps in the past, pair each guard with a real sample.
    trial.rows[story] = deque([(stamp - i, True, None, 900) for i in range(20)])
    trial.checks[story] = deque([(stamp - i, True, True) for i in range(20)])
    trial.review.rows[story] = deque([(stamp, "accept")] * 5)
    ready = next(row for row in trial.report()["readiness"] if row["job"] == story)
    assert ready["reason"] == "not_semantic_proof" and ready["checks"] == 20
    assert not ready["eligible_to_serve"] and not trial.report()["serving"]
    saved = json.loads(json.dumps(trial.saved()))
    restored = BackgroundTrial(gate)
    restored.restore(saved)
    assert restored.report()["readiness"] == trial.report()["readiness"]
    restored.clear()
    assert all(row["checks"] == 0 for row in restored.report()["readiness"])


@pytest.mark.parametrize("synthetic", [False, True])
async def test_typed_conversation_prioritises_real_turn_over_managed_trial(hass, synthetic):
    from custom_components.sentient.selftest import ACTIVE
    from tests.test_voice_sessions_control import agent, request, response

    gate, _ = setup(hass)
    obj, rt = agent(hass, gate.options)
    rt.ai = gate
    rt.speech = SimpleNamespace(guest_mode=False, _privacy_generation=0, _guest_generation=0)
    started, release, entered, finish_turn = (asyncio.Event() for _ in range(4))

    async def service(data):
        if data["entity_id"] == "ai_task.main":
            return PRIMARY
        started.set()
        await release.wait()
        return MATCH

    async def process(user_input):
        assert user_input.satellite_id is None
        assert gate._voice_active() is not synthetic
        entered.set()
        await finish_turn.wait()
        return response("Ready")

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)), \
            patch.object(obj, "_process_streaming_aware", side_effect=process):
        assert await gate.async_call(JOB) == PRIMARY
        await asyncio.wait_for(started.wait(), 2)
        trial = gate.background_trial.task
        token = ACTIVE.set(synthetic)
        try:
            turn = asyncio.create_task(obj.async_process(request("How is the system?")))
        finally:
            ACTIVE.reset(token)
        try:
            await asyncio.wait_for(entered.wait(), 2)
            if synthetic:
                assert not trial.cancelling()
                release.set()
                await finish(gate)
            else:
                # Immediate cancellation, not the next resource poll.
                await asyncio.wait_for(asyncio.gather(trial, return_exceptions=True), 2)
                assert trial.cancelled() and gate.background_trial.recovery_until > 0
                assert not gate.background_trial.report()["jobs"]
                gate.background_trial.recovery_until = 0
                # Even after a prior cancellation clears the slot, no new
                # optional provider work can begin while the typed turn runs.
                gate.background_trial.consider(JOB, PRIMARY)
                assert gate.background_trial.task is None
        finally:
            release.set()
            finish_turn.set()
            await turn
    assert not gate._voice_active()
    assert not gate._routing_alternative_busy
    await gate.async_flush()


async def test_foreground_count_reentrant_concurrent_and_exception_safe(hass):
    from tests.test_voice_sessions_control import agent, request, response

    gate, _ = setup(hass)
    obj, rt = agent(hass, gate.options)
    rt.ai = gate
    entered, release = asyncio.Event(), asyncio.Event()

    async def process(user_input):
        if user_input.text == "inner":
            assert gate._foreground_turns == 2
            raise RuntimeError("reply failed")
        if user_input.text == "outer":
            with pytest.raises(RuntimeError):
                await obj.async_process(request("inner"))
            assert gate._foreground_turns == 1
            entered.set()
            await release.wait()
        else:
            assert gate._foreground_turns == 2
        return response("Ready")

    with patch.object(obj, "_process_streaming_aware", side_effect=process):
        outer = asyncio.create_task(obj.async_process(request("outer")))
        await asyncio.wait_for(entered.wait(), 2)
        await obj.async_process(request("another turn"))
        assert gate._voice_active() and gate._foreground_turns == 1
        outer.cancel()
        with pytest.raises(asyncio.CancelledError):
            await outer
    assert not gate._voice_active() and gate._foreground_turns == 0
    hass.states.async_set("assist_satellite.room", "responding")
    assert gate._voice_active()
    hass.states.async_set("assist_satellite.room", "idle")
    assert not gate._voice_active()
    await gate.async_flush()


async def test_queued_trial_cancelled_before_dispatch_preserves_allowance_and_slot(hass):
    from custom_components.sentient.background_trial import CONF_TRIAL_DAILY_LIMIT

    gate, rt = setup(hass, **{CONF_TRIAL_DAILY_LIMIT: 1})
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(return_value=MATCH)) as call:
        gate.background_trial.consider(JOB, PRIMARY)
        assert gate.background_trial.task is not None
        assert gate.background_trial.report()["attempts_today"] == 0
        with gate.foreground_turn():
            await finish(gate)
            assert not gate._routing_alternative_busy
        assert not gate.background_trial.recovery_until
        assert gate.service_attempts == 0
        assert gate.describe()["routing_usage"]["today"]["trial_calls"] == 0
        call.assert_not_awaited()
        gate.background_trial.consider(JOB, PRIMARY)
        await finish(gate)
        call.assert_awaited_once()
    assert gate.background_trial.report()["attempts_today"] == gate.service_attempts == 1
    assert gate.describe()["routing_usage"]["today"]["trial_calls"] == 1
    await gate.async_flush()


@pytest.mark.parametrize("race", ["budget", "provider", "satellite", "guest", "daily_limit"])
async def test_trial_rechecks_eligibility_after_queue_before_dispatch(hass, race):
    from custom_components.sentient.background_trial import CONF_TRIAL_DAILY_LIMIT

    gate, rt = setup(hass, daily_ai_limit=1)
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(return_value=MATCH)) as call:
        gate.background_trial.consider(JOB, PRIMARY)
        if race == "budget":
            assert gate.spend("ordinary job")
        elif race == "provider":
            hass.states.async_set("ai_task.local", "unavailable")
        elif race == "satellite":
            hass.states.async_set("assist_satellite.room", "listening")
        elif race == "guest":
            rt.speech.guest_mode = True
        else:
            # The caller can change limits without changing the provider pair.
            gate.background_trial.attempts = 1
            gate.options[CONF_TRIAL_DAILY_LIMIT] = 1
        await finish(gate)
        call.assert_not_awaited()
    assert gate.background_trial.report()["attempts_today"] == int(race == "daily_limit")
    assert gate.service_attempts == 0
    assert gate.describe()["routing_usage"]["today"]["trial_calls"] == 0
    assert gate.background_trial.task is None and not gate._routing_alternative_busy
    await gate.async_flush()


async def test_trial_counts_dispatch_on_current_day_not_queued_day(hass, freezer):
    from datetime import timedelta
    from custom_components.sentient.background_trial import CONF_TRIAL_DAILY_LIMIT

    gate, rt = setup(hass, **{CONF_TRIAL_DAILY_LIMIT: 2})
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(return_value=MATCH)) as call:
        gate.background_trial.consider(JOB, PRIMARY)
        await finish(gate)
        assert gate.background_trial.report()["attempts_today"] == 1
        gate.background_trial.consider(JOB, PRIMARY)
        freezer.tick(timedelta(days=1))
        await finish(gate)
        assert call.await_count == 2
    assert gate.background_trial.report()["attempts_today"] == 1
    assert gate.service_attempts == 1 and gate.describe()["routing_usage"]["today"]["trial_calls"] == 1
    assert gate.background_trial.saved()["day"] == gate.day
    await gate.async_flush()


async def test_trial_cancelled_after_dispatch_keeps_attempt_and_recovery(hass):
    gate, rt = setup(hass)
    started = asyncio.Event()

    async def service(data):
        started.set()
        await asyncio.Future()

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)) as call:
        gate.background_trial.consider(JOB, PRIMARY)
        await started.wait()
        with gate.foreground_turn():
            await finish(gate)
        call.assert_awaited_once()
    assert gate.background_trial.report()["attempts_today"] == gate.service_attempts == 1
    assert gate.describe()["routing_usage"]["today"]["trial_calls"] == 1
    assert gate.background_trial.recovery_until > 0
    assert not gate.background_trial.report()["jobs"] and not gate._routing_alternative_busy
    await gate.async_flush()


@pytest.mark.parametrize("candidate,valid", [("A short candidate", 1), (" ", 0), ({"unexpected": "object"}, 0), ("x" * 6001, 0)])
async def test_scalar_briefing_format_is_not_semantic_proof_and_review_is_explicit(hass, candidate, valid):
    gate, rt = setup(hass)
    data = {"task_name": "Sentient: briefing", "entity_id": "ai_task.main", "instructions": "Private briefing facts"}
    primary = {"data": "The usual provider's private answer"}
    review = gate.background_trial.review
    assert review.arm("admin")
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(return_value={"data": candidate})) as call:
        gate.background_trial.consider(data, primary)
        await finish(gate)
        call.assert_awaited_once()
        assert "structure" not in call.await_args.args[0]
        assert call.await_args.args[0]["instructions"] == data["instructions"]
    row = gate.background_trial.report()["jobs"][0]
    assert row["valid"] == valid and row["decisions"] == 0
    pending = review.report("admin")["pending"]
    if valid:
        assert pending["reference"] == primary["data"] and pending["candidate"] == candidate
        assert pending["decision_agreed"] is None
        assert review.act("admin", "unsure", pending["token"])
    else:
        assert pending is None
    ready = next(row for row in gate.background_trial.report()["readiness"] if row["job"] == "briefing")
    assert ready["checks"] == 0 and not ready["eligible_to_serve"]
    assert "Private briefing facts" not in json.dumps(gate.background_trial.saved())
    assert primary["data"] not in json.dumps(gate.background_trial.saved())
    await gate.async_flush()


@pytest.mark.parametrize("kind,result", [("tomorrow", "text"), ("briefing", " "), ("briefing", {"not": "text"}), ("briefing", "x" * 6001)])
async def test_other_scalar_families_and_invalid_plain_references_never_dispatch(hass, kind, result):
    gate, rt = setup(hass)
    data = {"task_name": f"Sentient: {kind}", "entity_id": "ai_task.main", "instructions": "Facts"}
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock()) as call:
        gate.background_trial.consider(data, {"data": result})
        assert gate.background_trial.task is None
        call.assert_not_awaited()
    assert gate.background_trial.report()["skips"]["invalid_reference"] == 1
    assert gate.service_attempts == 0
    await gate.async_flush()


async def test_guarded_notice_cannot_get_agreement_credit_when_headroom_blocks_verification(hass):
    from custom_components.sentient.background_trial import evidence_check

    gate, rt = setup(hass)
    headroom = True
    guard_called = False

    async def service(data):
        nonlocal headroom
        if data["entity_id"] == "ai_task.local":
            headroom = False  # candidate finished as resource telemetry turned busy
        return PRIMARY

    def check(_value):
        nonlocal guard_called
        guard_called = True
        return True

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)), \
            patch("custom_components.sentient.background_trial.resources_ready", side_effect=lambda *_: headroom):
        with evidence_check("worth saying?", check):
            assert await gate.async_call(JOB) == PRIMARY
        await finish(gate)
    [job] = gate.background_trial.report()["jobs"]
    assert job["valid"] == job["samples"] == 1 and job["agreed"] == 0
    assert not guard_called and not gate.background_trial.checks


def test_old_smart_local_self_comparisons_are_not_restored_as_independent_evidence(hass):
    from collections import deque
    from homeassistant.util import dt as dt_util

    gate, _ = setup(hass, smart_ai_task="ai_task.local")
    old = gate.background_trial
    stamp = dt_util.utcnow().timestamp()
    for kind in ("overnight reflection", "write up a fault", "worth saying?"):
        old.rows[kind] = deque([(stamp, True, None, 1000)])
        old.checks[kind] = deque([(stamp, True, True)])
        old.review.rows[kind] = deque([(stamp, "accept")])
    old.day = dt_util.now().date().isoformat()
    old.attempts = 3
    restored = BackgroundTrial(gate)
    restored.restore(json.loads(json.dumps(old.saved())))
    assert set(restored.rows) == set(restored.checks) == set(restored.review.rows) == {"worth saying?"}
    # Those actual earlier dispatches still happened, even though the samples
    # cannot establish independent evidence.
    assert restored.attempts == 3
    assert next(r for r in restored.readiness() if r["job"] == "write up a fault")["reason"] == "same_provider"


def test_quality_hold_requires_independent_adverse_evidence_and_recovers_only_on_later_evidence(hass, freezer):
    from collections import deque
    from datetime import timedelta
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.background_trial import KEEP_SECONDS, QUALITY_RECOVERY_SAMPLES

    gate, _ = setup(hass)
    trial = gate.background_trial
    digest = {"task_name": "Sentient: daily digest"}
    briefing = {"task_name": "Sentient: briefing"}
    stamp = dt_util.utcnow().timestamp()
    # Unsupported, invalid, missed and failed-guard references are not evidence
    # that a correctly formatted candidate got the facts worse than the original.
    trial.rows["daily digest"] = deque([(stamp - 3, False, None, 600000),
                                       (stamp - 2, True, None, 100), (stamp - 1, True, None, 100)])
    trial.checks["daily digest"] = deque([(stamp - 2, False, False)])
    assert trial.routing_hold(digest) is None
    assert not trial.quality_holds
    trial.checks["daily digest"].append((stamp - 1, True, False))
    assert trial.routing_hold(digest) == "guard_failed"
    assert trial.routing_hold(briefing) is None
    assert not next(r for r in trial.readiness() if r["job"] == "daily digest")["eligible_to_serve"]

    stored = json.loads(json.dumps(trial.saved()))
    restored = BackgroundTrial(gate)
    restored.restore(stored)
    assert restored.routing_hold(digest) == "guard_failed"
    freezer.tick(timedelta(seconds=KEEP_SECONDS+1))
    assert restored.routing_hold(digest) == "guard_failed"  # evidence ageing out is not recovery
    # Extended diagnostic retention cannot clear a routing quality hold:
    # only later positive evidence in the original 14-day quality window can.
    assert len(restored.rows["daily digest"]) == 3
    stamp = dt_util.utcnow().timestamp()
    for i in range(QUALITY_RECOVERY_SAMPLES):
        at = stamp - i
        restored.rows.setdefault("daily digest", deque()).append((at, True, None, 100))
        restored.checks.setdefault("daily digest", deque()).append((at, True, True))
        assert restored.routing_hold(digest) == ("guard_failed" if i+1 < QUALITY_RECOVERY_SAMPLES else None)
    assert not next(r for r in restored.readiness() if r["job"] == "daily digest")["eligible_to_serve"]

    gate.options = {**gate.options, "ai_routing_alternative": "ai_task.new"}
    changed = BackgroundTrial(gate)
    changed.restore(stored)
    assert changed.routing_hold(digest) is None  # never reuse previous provider's adverse evidence


def test_administrator_rejection_holds_only_its_family_without_automatic_new_authority(hass, freezer):
    from datetime import timedelta
    from custom_components.sentient.background_trial import READINESS_REVIEWS

    gate, _ = setup(hass)
    trial = gate.background_trial
    digest = {"task_name": "Sentient: daily digest"}
    briefing = {"task_name": "Sentient: briefing"}

    def review_verdict(verdict):
        assert trial.review.arm("owner")
        token = trial.review.claim()
        trial.review.finish(token, "briefing", "private prompt", "reference", "candidate", True, None)
        assert trial.review.act("owner", verdict, token)

    review_verdict("unsure")
    assert trial.routing_hold(briefing) is None
    freezer.tick(timedelta(seconds=1))
    review_verdict("reject")
    assert trial.routing_hold(briefing) == "review_rejected"
    assert trial.routing_hold(digest) is None
    assert "private prompt" not in json.dumps(trial.saved())
    # The existing review process remains explicit, never enables serving.
    for i in range(READINESS_REVIEWS):
        freezer.tick(timedelta(seconds=1))
        review_verdict("accept")
        assert trial.routing_hold(briefing) == ("review_rejected" if i+1 < READINESS_REVIEWS else None)
    assert not trial.report()["serving"]
    assert not next(r for r in trial.readiness() if r["job"] == "briefing")["eligible_to_serve"]
    trial.clear()
    assert not trial.quality_holds

async def test_unknown_notice_guard_does_not_claim_agreement_or_disagreement(hass):
    from custom_components.sentient.background_trial import evidence_check

    gate, rt = setup(hass)
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", new=AsyncMock(return_value=PRIMARY)):
        with evidence_check("worth saying?", lambda value: None):
            assert await gate.async_call(JOB) == PRIMARY
        await finish(gate)
    report = gate.background_trial.report()
    [job] = report["jobs"]
    assert job["valid"] == 1 and job["decisions"] == job["agreed"] == 0
    assert not gate.background_trial.checks and not report["serving"]
    await gate.async_flush()


async def _quiet_minute(hass, freezer):
    from datetime import timedelta
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


@pytest.mark.parametrize("busy", ["voice", "recovery"])
async def test_guarded_comparison_waits_for_a_quiet_moment_instead_of_being_dropped(hass, freezer, busy):
    from custom_components.sentient.background_trial import evidence_check

    gate, rt = setup(hass)
    trial = gate.background_trial
    if busy == "voice":
        hass.states.async_set("assist_satellite.room", "listening")
    else:
        trial.recovery_until = __import__("time").monotonic() + 30
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(return_value=MATCH)) as call:
        with evidence_check("worth saying?", lambda v: True, current=lambda: True):
            trial.consider(JOB, PRIMARY)
        assert trial.task is None and trial.report()["waiting"] == 1
        assert "Private sample" not in json.dumps(trial.saved())
        call.assert_not_awaited()
        hass.states.async_set("assist_satellite.room", "idle")
        trial.recovery_until = 0
        await _quiet_minute(hass, freezer)
        await finish(gate)
        call.assert_awaited_once()
    assert trial.report()["waiting"] == 0 and trial.report()["jobs"][0]["samples"] == 1
    today = trial.report()["opportunities"]["today"]["worth saying?"]
    assert today["considered"] == today["deferred"] == today["dispatched"] == 1
    await gate.async_flush()


@pytest.mark.parametrize("then", ["quiet", "forget", "guest", "stale", "expired", "unguarded"])
async def test_comparison_interrupted_by_voice_is_retried_once_from_the_same_reference(hass, freezer, then):
    from custom_components.sentient.background_trial import WAIT_SECONDS, evidence_check

    gate, rt = setup(hass)
    trial = gate.background_trial
    started, fresh = asyncio.Event(), [True]
    calls = []

    async def service(data):
        calls.append(data["entity_id"])
        if len(calls) == 1:
            started.set()
            await asyncio.Future()
        return MATCH

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        if then == "unguarded":
            trial.consider(JOB, PRIMARY)
        else:
            with evidence_check("worth saying?", lambda v: True, current=lambda: fresh[0]):
                trial.consider(JOB, PRIMARY)
        await started.wait()
        with gate.foreground_turn():
            await finish(gate)
        assert trial.report()["waiting"] == (0 if then == "unguarded" else 1)
        trial.recovery_until = 0
        if then == "forget":
            gate.forget_sent()
        elif then == "guest":
            rt.speech.guest_mode = True
        elif then == "stale":
            fresh[0] = False
        elif then == "expired":
            freezer.tick(WAIT_SECONDS)
        await _quiet_minute(hass, freezer)
        if trial.task is not None:
            await finish(gate)
    # Only local calls: the paid reference is never asked for again.
    assert calls == ["ai_task.local"] * (2 if then == "quiet" else 1)
    assert trial.report().get("waiting", 0) == 0
    await gate.async_flush()


def test_frigate_headroom_includes_unmapped_cameras_and_rejects_invalid_load(hass):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.sentient.background_trial import resources_ready
    from custom_components.sentient.frigate_health import FrigateHealth

    gate, rt = setup(hass)
    MockConfigEntry(domain="frigate", data={}).add_to_hass(hass)
    monitor = rt.frigate_health = FrigateHealth(hass, {"frigate_pipeline_health": True,
                                                        "clip_cameras": ["camera.gate"]})
    healthy = {"camera_fps": 5.0, "process_fps": 5.0, "skipped_fps": 0.0}
    body = {"cameras": {"gate": dict(healthy), "unmapped": dict(healthy)},
            "cpu_usages": {"frigate.full_system": {"cpu": "20"}},
            "gpu_usages": {"intel": {"gpu": "15%"}}}

    def receive():
        monitor._received(SimpleNamespace(payload=json.dumps(body), retain=False), "stats")

    receive()
    assert set(monitor.stats) == {"camera.gate"}  # dashboard scope is not expanded
    assert resources_ready(hass, rt)
    body["cameras"]["unmapped"]["skipped_fps"] = 2.0
    receive()
    assert not resources_ready(hass, rt)
    body["cameras"]["unmapped"] = {**healthy, "process_fps": 1.0}
    receive()
    assert not resources_ready(hass, rt)
    body["cameras"]["unmapped"] = {"camera_fps": 5.0, "process_fps": 5.0}
    receive()
    assert not resources_ready(hass, rt)
    body["cameras"]["unmapped"] = dict(healthy)
    body["gpu_usages"]["intel"]["gpu"] = "NaN%"
    receive()
    assert not resources_ready(hass, rt)
    body["gpu_usages"]["intel"]["gpu"] = "15%"
    receive()
    assert resources_ready(hass, rt)


@pytest.mark.parametrize("invalidate", [None, "new_snapshot", "guest"])
async def test_real_tomorrow_comparison_waits_without_another_primary_call(hass, freezer, invalidate):
    from tests.test_mind import _setup
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **options())
    rt = entry.runtime_data
    gate = rt.ai
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    hass.states.async_set("assist_satellite.kitchen", "listening")
    candidate_started, release = asyncio.Event(), asyncio.Event()
    calls = []
    primary = {"data": {"speak": False, "message": ""}}

    async def service(data):
        calls.append(data["entity_id"])
        if data["entity_id"] == "ai_task.local":
            candidate_started.set()
            await release.wait()
        return primary

    # Actual foresight entry point, with harmless synthetic information, and
    # the same AIGate and local comparison scheduler used by the house.
    with patch.object(rt.foresight, "gather", AsyncMock(return_value={
            "tomorrow": "Saturday", "weather": {"templow": 7}})), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        answer = await rt.foresight.async_look_ahead(speak=False)
        assert answer["said"] is None and calls == ["ai_task.main"]
        assert gate.background_trial.report()["waiting"] == 1
        assert "Saturday" not in json.dumps(gate.background_trial.saved())
        if invalidate == "guest":
            rt.speech.guest_mode = True
        elif invalidate == "new_snapshot":
            # A new empty snapshot replaces the earlier evidence, without
            # dispatching another primary call.
            with patch.object(rt.foresight, "gather", AsyncMock(return_value={"tomorrow": "Saturday"})):
                await rt.foresight.async_look_ahead(speak=False)
        hass.states.async_set("assist_satellite.kitchen", "idle")
        await _quiet_minute(hass, freezer)
        if invalidate:
            assert not candidate_started.is_set() and calls == ["ai_task.main"]
            assert gate.background_trial.report()["waiting"] == 0
        else:
            await asyncio.wait_for(candidate_started.wait(), 1)
            assert calls == ["ai_task.main", "ai_task.local"]
            release.set()
            await finish(gate)
            assert gate.background_trial.report()["jobs"][0]["agreed"] == 1
    await gate.async_flush()


async def test_real_reflection_comparison_can_resume_after_voice_without_learning_candidate_output(hass, freezer):
    from tests.test_mind import _setup
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **options(reflection=True))
    rt = entry.runtime_data
    gate = rt.ai
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    hass.states.async_set("assist_satellite.kitchen", "listening")
    candidate_started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def service(data):
        calls.append(data["entity_id"])
        if data["entity_id"] == "ai_task.local":
            candidate_started.set()
            await release.wait()
            return {"data": {"memories": ["Synthetic incorrect candidate memory"]}}
        return {"data": {"thoughts": ["A lamp was switched on."]}}

    with patch.object(rt.reflection, "_material", return_value=(["08:20: The lamp switched on."], [])), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        await rt.reflection.async_reflect()
        assert calls == ["ai_task.main"]
        assert gate.background_trial.report()["waiting"] == 1
        assert "08:20" not in json.dumps(gate.background_trial.saved())
        hass.states.async_set("assist_satellite.kitchen", "idle")
        await _quiet_minute(hass, freezer)
        await asyncio.wait_for(candidate_started.wait(), 1)
        assert calls == ["ai_task.main", "ai_task.local"]
        release.set()
        await finish(gate)
    report = gate.background_trial.report()
    assert report["jobs"][0]["samples"] == 1
    assert report["jobs"][0]["decisions"] == 0  # shape alone is not accuracy
    assert not report["serving"]
    assert not any("Synthetic incorrect candidate memory" in m.text for m in rt.memory.items)
    await gate.async_flush()


@pytest.mark.parametrize("busy", [False, True])
async def test_long_primary_can_use_bounded_verified_local_contract(hass, busy):
    """Large ordinary contexts must not block a complete compact comparison."""
    from custom_components.sentient.background_trial import evidence_check
    from custom_components.sentient.local_shapes import LocalShape

    gate, rt = setup(hass)
    long_job = {**JOB, "instructions": "LONG PRIVATE PRIMARY CONTEXT " * 500}
    compact = LocalShape("Choose the verified appliance completion.", {
        "choice": {"required": True, "selector": {"select": {"options": ["quiet", "finished"]}}},
    }, lambda value: MATCH["data"] if value == {"choice": "finished"} else None)
    calls = []

    async def service(data):
        calls.append(data)
        return PRIMARY if data["entity_id"] == "ai_task.main" else {"data": {"choice": "finished"}}

    if busy:
        hass.states.async_set("assist_satellite.room", "listening")
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch("custom_components.sentient.background_fixtures.configured_candidate", return_value="ai_task.local"), \
            patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)):
        with evidence_check("worth saying?", lambda value: value in (PRIMARY["data"], MATCH["data"]),
                            current=lambda: True, local_shape=lambda _prompt, _result: compact):
            assert await gate.async_call(long_job) == PRIMARY
        if busy:
            assert gate.background_trial.report()["waiting"] == 1
            hass.states.async_set("assist_satellite.room", "idle")
            gate.background_trial._drain()
        await finish(gate)
    assert len(calls) == 2
    assert "LONG PRIVATE PRIMARY CONTEXT" not in calls[1]["instructions"]
    assert calls[1]["structure"] == compact.structure
    row = gate.background_trial.report()["jobs"][0]
    assert row["valid"] == row["agreed"] == 1
    assert not gate.background_trial.report()["serving"]
    await gate.async_flush()


@pytest.mark.parametrize("candidate, compact_text", [
    ("ai_task.cloud", "A tiny contract"),
    ("ai_task.local", "overlong " * 2000),
])
async def test_long_primary_remains_skipped_for_unverified_or_oversized_contract(hass, candidate, compact_text):
    from custom_components.sentient.background_trial import evidence_check
    from custom_components.sentient.local_shapes import LocalShape

    gate, rt = setup(hass)
    shape = LocalShape(compact_text, SCHEMA, lambda value: value)
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch("custom_components.sentient.background_fixtures.configured_candidate", return_value=candidate), \
            patch.object(gate, "_async_service", new=AsyncMock(return_value=PRIMARY)) as call:
        with evidence_check("worth saying?", lambda value: True, current=lambda: True,
                            local_shape=lambda _prompt, _result: shape):
            assert await gate.async_call({**JOB, "instructions": "long " * 2000}) == PRIMARY
        assert not gate.background_trial.task and call.await_count == 1
        assert gate.background_trial.report()["skips"]["long_prompt"] == 1
    await gate.async_flush()


async def test_new_real_tomorrow_snapshot_replaces_stale_waiting_comparison(hass, freezer):
    from tests.test_mind import _setup
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **options())
    rt = entry.runtime_data
    gate = rt.ai
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    hass.states.async_set("assist_satellite.kitchen", "listening")
    calls = []
    primary = {"data": {"speak": False, "message": ""}}

    async def service(data):
        calls.append((data["entity_id"], data["instructions"]))
        return primary

    with patch.object(rt.foresight, "gather", AsyncMock(return_value={
            "tomorrow": "Saturday", "weather": {"templow": 7}})), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        await rt.foresight.async_look_ahead(speak=False)
        assert gate.background_trial.report()["waiting"] == 1
        with patch.object(rt.foresight, "gather", AsyncMock(return_value={
                "tomorrow": "Saturday", "weather": {"templow": 9}})):
            await rt.foresight.async_look_ahead(speak=False)
        assert gate.background_trial.report()["waiting"] == 1
        hass.states.async_set("assist_satellite.kitchen", "idle")
        await _quiet_minute(hass, freezer)
        await finish(gate)
    assert [name for name, _ in calls] == ["ai_task.main", "ai_task.main", "ai_task.local"]
    assert "'templow': 9" in calls[-1][1] and "'templow': 7" not in calls[-1][1]
    report = gate.background_trial.report()
    assert report["jobs"][0]["agreed"] == 1 and report["waiting"] == 0
    assert not report["serving"]
    await gate.async_flush()


async def test_still_current_waiting_comparison_keeps_its_slot(hass, freezer):
    from custom_components.sentient.background_trial import evidence_check

    gate, rt = setup(hass)
    trial = gate.background_trial
    hass.states.async_set("assist_satellite.room", "listening")
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(return_value=MATCH)) as call:
        with evidence_check("worth saying?", lambda v: True, current=lambda: True):
            trial.consider({**JOB, "instructions": "first valid reference"}, PRIMARY)
            trial.consider({**JOB, "instructions": "second valid reference"}, PRIMARY)
        assert trial.report()["waiting"] == 1
        hass.states.async_set("assist_satellite.room", "idle")
        await _quiet_minute(hass, freezer)
        await finish(gate)
        call.assert_awaited_once()
        assert call.call_args.args[0]["instructions"] == "first valid reference"
    await gate.async_flush()


def test_foresight_compact_keeps_full_evidence_and_units():
    from custom_components.sentient.foresight import local_foresight_shape, plain_heads_up

    facts = {"tomorrow": "Sunday", "weather": {"templow": 26.6, "temperature_unit": "°F"},
             "calendar": ["08:15 early appointment"], "alarms_tomorrow": ["07:00 morning alarm"]}
    shape = local_foresight_shape(facts, ["Morning appointment was already announced."],
                                 "Quiet if repeated", "English", "Brief and calm.")
    assert '"forecast_min_celsius":-3.0' in shape.instructions
    assert '"minimum_at_or_below_freezing":true' in shape.instructions
    for text in ("08:15 early appointment", "07:00 morning alarm", "Morning appointment was already announced.",
                 "Quiet if repeated"):
        assert text in shape.instructions
    assert shape.decode({"speak": False, "message": ""}) == {"speak": False, "message": ""}
    assert shape.decode({"speak": True, "message": ""}) is None
    assert shape.decode({"speak": False, "message": "Should not be delivered."}) is None
    assert "Frost" in plain_heads_up(facts)
    missing = local_foresight_shape({"weather": {"templow": -3}}, [], "", "English", "")
    assert "forecast_min_celsius" not in missing.instructions


async def test_real_forecast_uses_compact_contract_only_for_local_candidate(hass):
    from tests.test_mind import _setup
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **options())
    rt = entry.runtime_data
    gate = rt.ai
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    calls = []

    async def service(data):
        calls.append(data)
        return {"data": {"speak": False, "message": ""}}

    with patch.object(rt.foresight, "gather", AsyncMock(return_value={
            "tomorrow": "Sunday", "weather": {"templow": -3, "temperature_unit": "°C"}})), \
            patch("custom_components.sentient.background_fixtures.configured_candidate", return_value="ai_task.local"), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        answer = await rt.foresight.async_look_ahead(speak=False)
        await finish(gate)
    assert answer["said"] is None
    assert [c["entity_id"] for c in calls] == ["ai_task.main", "ai_task.local"]
    assert 'verified_weather_fields' not in calls[0]["instructions"]
    assert '"forecast_min_celsius":-3.0' in calls[1]["instructions"]
    assert gate.background_trial.report()["jobs"][0]["agreed"] == 1
    assert not gate.background_trial.report()["serving"]
    await gate.async_flush()


@pytest.mark.parametrize("candidate_correct", [True, False])
async def test_long_real_reflection_completes_bounded_recorded_source_probe(hass, candidate_correct):
    from tests.test_mind import _setup
    from homeassistant.setup import async_setup_component
    from custom_components.sentient.reflection import reflection_source_probe

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **options(reflection=True))
    rt = entry.runtime_data
    gate = rt.ai
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    logs = [f"Sat 08:{i%60:02d} [light] Routine lamp changed. " + ("routine " * 20) for i in range(80)]
    logs += ["Sat 09:05 [health] A camera became unavailable.", "Sat 09:10 [health] A camera recovered.",
             "Sat 09:20 [visitor] A parcel was left.", "Sat 09:30 [health] Password was exposed."]
    _, expected = reflection_source_probe(logs)
    candidate = dict(expected)
    if not candidate_correct:
        candidate[next(iter(candidate))] = not candidate[next(iter(candidate))]
    calls = []

    async def service(data):
        calls.append(data)
        if data["entity_id"] == "ai_task.main":
            return {"data": {"thoughts": []}}
        return {"data": candidate}

    with patch.object(rt.reflection, "_material", return_value=(logs, ["PRIVATE CONVERSATION"])), \
            patch("custom_components.sentient.background_fixtures.configured_candidate", return_value="ai_task.local"), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        await rt.reflection.async_reflect()
        await finish(gate)
    assert [c["entity_id"] for c in calls] == ["ai_task.main", "ai_task.local"]
    assert "PRIVATE CONVERSATION" not in calls[1]["instructions"]
    assert "Password was exposed" not in calls[1]["instructions"]
    report = gate.background_trial.report()
    assert report["jobs"] == [] and not report["serving"]
    row = report["opportunities"]["today"]["overnight reflection"]
    assert row["deterministic_dispatched"] == row["deterministic_results"] == 1
    assert row["deterministic_matched"] == int(candidate_correct)
    assert row["dispatched"] == 0
    assert report["skips"]["long_prompt"] == 1
    await gate.async_flush()


@pytest.mark.parametrize("low,recent,choice,expected", [
    (-3, [], True, True),
    (7, [], False, False),
    (-3, ["Frost is forecast tomorrow."], False, False),
    (7, [], True, None),
    (-3, ["Frost is forecast tomorrow."], True, None),
])
def test_weather_only_compact_contract_cannot_invent_or_repeat_an_alert(low, recent, choice, expected):
    from custom_components.sentient.foresight import local_foresight_shape

    shape = local_foresight_shape({"tomorrow": "Saturday", "weather": {
        "templow": low, "condition": "cloudy", "temperature_unit": "°C"}}, recent, "", "English", "")
    assert set(shape.structure) == {"report_frost"}
    answer = shape.decode({"report_frost": choice})
    if expected is None:
        assert answer is None
    else:
        assert answer["speak"] is expected
        assert bool(answer["message"]) is expected


def test_weather_only_adapter_declines_other_weather_and_uncertain_earlier_speech():
    from custom_components.sentient.foresight import local_foresight_shape

    facts = {"tomorrow": "Saturday", "weather": {"templow": -3, "condition": "cloudy", "temperature_unit": "°C"}}
    assert set(local_foresight_shape(facts, ["An ambiguous previous remark."], "", "English", "").structure) == {"speak", "message"}
    facts["weather"]["wind_speed"] = 40
    assert set(local_foresight_shape(facts, [], "", "English", "").structure) == {"speak", "message"}


def test_reflection_source_probe_omits_private_and_duplicate_records():
    from custom_components.sentient.reflection import reflection_source_probe

    logs = ["Sat 09:05 [health] Camera unavailable.",
            "Sat 09:05 [health] Camera unavailable.",
            "Sat 09:10 [health] Private child name mentioned.",
            "Sat 09:20 [health] Password was exposed.",
            "[learning] a supposed prediction",
            "Sat 08:50 [light] Routine lamp switched on."]
    shape, expected = reflection_source_probe(logs, private_check=lambda line: "Private child" in line)
    assert len(expected) == 2
    assert "Password" not in shape.instructions and "Private child" not in shape.instructions
    assert "prediction" not in shape.instructions and shape.instructions.count("Camera unavailable") == 1
    assert shape.decode(expected) == expected
    assert shape.decode({}) is None


def test_weather_compact_does_not_infer_warning_from_a_question_or_negation():
    from custom_components.sentient.foresight import local_foresight_shape

    facts = {"tomorrow": "Saturday", "weather": {"templow": -3, "condition": "cloudy", "temperature_unit": "°C"}}
    for message in ("Is frost forecast tomorrow?", "No frost is forecast tomorrow.", "I won't talk about frost tomorrow."):
        assert set(local_foresight_shape(facts, [message], "", "British English", "").structure) == {"speak", "message"}
