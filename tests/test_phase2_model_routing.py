"""Automatic provider choice only when explicit and backed by measured samples."""
import pytest
from custom_components.sentient.model_routing import choose, stats


def _options(**extra):
    return {"ai_routing_enabled": True,
            "ai_routing_alternative": "ai_task.fast",
            "ai_routing_primary_cost": 0.04,
            "ai_routing_alternative_cost": 0.01,
            "ai_routing_max_p95_ms": 4000, **extra}


def _observations():
    return {"ai_task.main": [(True, 1300)] * 24,
            "ai_task.fast": [(True, 450)] * 24}


def test_routing_requires_opt_in_and_measured_samples():
    job = {"task_name": "Sentient: evening summary", "instructions": "Summarise"}
    assert not choose({}, job, _observations(), default_entity="ai_task.main")["switched"]
    assert choose(_options(), job, {}, default_entity="ai_task.main")["reason"] == "insufficient_measured_service_calls"
    routed = choose(_options(), job, _observations(), default_entity="ai_task.main")
    assert routed["switched"]
    assert routed["entity_id"] == "ai_task.fast"
    assert routed["billed_cost_known"] is False


def test_provider_is_never_changed_for_image_structured_or_explicit_requests():
    for key, value in (("entity_id", "ai_task.main"), ("attachments", [{"media_content_type": "image/jpeg"}]),
                       ("structure", {"a": "b"})):
        job = {"task_name": "Sentient: urgent incident", key: value}
        choice = choose(_options(), job, _observations(), default_entity="ai_task.main")
        assert choice["entity_id"] == "ai_task.main"
        assert not choice["switched"]
    assert not choose(_options(), {"task_name": "Non-Sentient"}, _observations(),
                      default_entity="ai_task.main")["switched"]


def test_routing_rejects_unreliable_or_invalid_cost_samples():
    bad = _observations()
    bad["ai_task.fast"] = [(False, 450)] * 3 + [(True, 450)] * 21
    assert not choose(_options(), {"task_name": "Sentient: summary"}, bad,
                      default_entity="ai_task.main")["switched"]
    assert not choose(_options(ai_routing_primary_cost=None),
                      {"task_name": "Sentient: summary"}, _observations(),
                      default_entity="ai_task.main")["switched"]
    assert not choose(_options(ai_routing_max_p95_ms="invalid"),
                      {"task_name": "Sentient: summary"}, _observations(),
                      default_entity="ai_task.main")["switched"]
    assert stats([(True, 10)] * 4)["success_rate"] is None


def test_a_cheaper_ai_that_keeps_failing_one_kind_of_job_stops_getting_it() -> None:
    """Phase 4: routing measured per kind of job, with the cheaper AI demoted for a kind it's worse at."""
    from custom_components.sentient.model_routing import family

    summary = {"task_name": "Sentient: evening summary", "instructions": "Summarise"}
    worth = {"task_name": "Sentient: worth saying?", "instructions": "Decide"}
    assert family(summary) == "evening summary"
    by_family = {("ai_task.fast", "evening summary"): [(True, 400)] * 5 + [(False, 400)] * 7,
                 ("ai_task.main", "evening summary"): [(True, 1300)] * 12,
                 ("ai_task.fast", "worth saying?"): [(True, 400)] * 12}
    demoted = choose(_options(), summary, _observations(), default_entity="ai_task.main", by_family=by_family)
    assert not demoted["switched"] and demoted["reason"] == "worse_at_evening summary"
    assert choose(_options(), worth, _observations(), default_entity="ai_task.main", by_family=by_family)["switched"]
    few = {("ai_task.fast", "evening summary"): [(False, 400)] * 3}  # too few of that kind to judge yet
    assert choose(_options(), summary, _observations(), default_entity="ai_task.main", by_family=few)["switched"]


async def test_every_call_is_measured_per_provider_and_kind_of_job(hass) -> None:
    from unittest.mock import AsyncMock, patch

    from custom_components.sentient.ai import AIGate

    gate = AIGate(hass, "t", {"ai_task_entity": "ai_task.main"})
    hass.states.async_set("ai_task.main", "unknown")
    with patch("homeassistant.core.ServiceRegistry.async_call", AsyncMock(return_value={"data": "ok"})):
        for _ in range(10):
            await gate.async_call({"task_name": "Sentient: evening summary", "instructions": "x"})
    report = gate.describe()["routing"]["by_kind_of_job"]
    assert report == [{"provider": "ai_task.main", "job": "evening summary", "calls": 10, "completed": 1.0,
                       "p95_ms": report[0]["p95_ms"]}]


def test_saved_routing_is_bounded_private_and_expires():
    from custom_components.sentient.model_routing import (
        ROUTING_KEEP_SECONDS, restore_observations, saved_observations,
    )

    options = _options(ai_task_entity="ai_task.main")
    now = 100 + ROUTING_KEEP_SECONDS
    entity = {**_observations(), "ai_task.other": [(True, 1)] * 100}
    family = {("ai_task.fast", "daily digest"): [(False, 500)] * 12,
              ("ai_task.fast", "private household question"): [(True, 1)]}
    stamps = {e: now for e in entity}
    stored = saved_observations(options, entity, family, stamps, now)
    assert "private household question" not in str(stored)
    assert "ai_task.other" not in str(stored)
    # JSON serialisation reproduces what HA writes to disk.
    import json
    loaded = json.loads(json.dumps(stored))
    es, fs, seen = restore_observations(options, loaded, now)
    assert choose(options, {"task_name": "Sentient: briefing"}, es, default_entity="ai_task.main",
                  by_family=fs)["switched"]
    assert choose(options, {"task_name": "Sentient: daily digest"}, es, default_entity="ai_task.main",
                  by_family=fs)["reason"] == "worse_at_daily digest"
    assert seen == {"ai_task.main": now, "ai_task.fast": now}
    assert restore_observations(options, loaded, now + ROUTING_KEEP_SECONDS + 1) == ({}, {}, {})
    assert restore_observations(_options(ai_task_entity="ai_task.other"), loaded, now) == ({}, {}, {})
    assert restore_observations({**options, "ai_routing_enabled": False}, loaded, now) == ({}, {}, {})
    loaded["samples"]["ai_task.fast"]["rows"] = [[True, -1], [1, 3], ["yes", 5], [True, 20]] * 100
    es, _, _ = restore_observations(options, loaded, now)
    assert len(es["ai_task.fast"]) == 25
    assert all(row == (True, 20) for row in es["ai_task.fast"])


def test_large_text_stays_with_primary():
    choice = choose(_options(), {"task_name": "Sentient: daily digest", "instructions": "a" * 6001},
                    _observations(), default_entity="ai_task.main")
    assert choice["reason"] == "long_text_job"


async def test_restart_restores_calibration_and_routes_real_digest(hass):
    from unittest.mock import AsyncMock, patch

    from custom_components.sentient.ai import AIGate

    options = _options(ai_task_entity="ai_task.main")
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.fast", "idle")
    old = AIGate(hass, "routing-restart", options)
    for entity, samples in _observations().items():
        for ok, ms in samples:
            old._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, ok, ms)
    await old.async_flush()
    restarted = AIGate(hass, "routing-restart", options)
    await restarted.async_start()
    with patch.object(restarted, "_async_service", new_callable=AsyncMock, return_value={"data": "A quiet day."}) as service:
        assert (await restarted.async_call({"task_name": "Sentient: daily digest", "instructions": "Summarise"}))["data"]
        assert service.call_args.args[0]["entity_id"] == "ai_task.fast"
    assert restarted._last_route["switched"]
    await restarted.async_flush()


async def test_failed_alternative_retries_primary_without_cloud_outage(hass):
    from unittest.mock import AsyncMock, patch

    from custom_components.sentient.ai import AIGate

    options = _options(ai_task_entity="ai_task.main", backup_ai_task="ai_task.backup")
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.fast", "idle")
    hass.states.async_set("ai_task.backup", "idle")
    gate = AIGate(hass, "fallback", options)
    for entity, samples in _observations().items():
        for ok, ms in samples:
            gate._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, ok, ms)
    called = []
    async def service(data):
        called.append(data["entity_id"])
        return {"data": "" if data["entity_id"] == "ai_task.fast" else "A quiet day."}

    with patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)):
        assert (await gate.async_call({"task_name": "Sentient: daily digest", "instructions": "Summarise"}))["data"] == "A quiet day."
    assert called == ["ai_task.fast", "ai_task.main"]
    assert gate.failed_today == gate.fails_in_row == 0
    assert gate.retry_attempts == 1
    assert gate._observed_by_entity["ai_task.fast"][-1][0] is False
    assert gate._last_route["reason"] == "alternative_failed_primary_retry"
    await gate.async_flush()


def test_low_thinking_explicit_provider_and_documented_prompt_control():
    from custom_components.sentient.model_routing import low_thinking_job, low_thinking_hint

    job = {"task_name": "Sentient: briefing", "entity_id": "ai_task.fast", "instructions": "Summarise"}
    options = _options(ai_task_entity="ai_task.main", ai_routing_low_thinking_entity="ai_task.fast",
                       ai_routing_low_thinking_hint="{reasoning effort: low}")
    assert low_thinking_job(options, job)["instructions"] == "Summarise\n{reasoning effort: low}"
    assert job["instructions"] == "Summarise"
    for change in ({"ai_routing_enabled": False}, {"ai_routing_low_thinking_entity": None},
                   {"ai_routing_alternative": "ai_task.other"}, {"ai_routing_low_thinking_hint": ""},
                   {"ai_routing_low_thinking_hint": "a" * 161}, {"ai_routing_low_thinking_hint": "a\nb"},
                   {"ai_routing_low_thinking_hint": True}):
        assert not low_thinking_hint({**options, **change})
        assert low_thinking_job({**options, **change}, job) == job
    for change in ({"entity_id": "ai_task.main"}, {"entity_id": "ai_task.backup"},
                   {"attachments": [{"media_content_type": "image/jpeg"}]}, {"structure": {"a": "b"}},
                   {"instructions": "x" * 5999}):
        original = {**job, **change}
        assert low_thinking_job(options, original) == original
    other = {**options, "ai_routing_low_thinking_hint": "/custom-low"}
    assert low_thinking_job(other, job)["instructions"] == "Summarise\n/custom-low"
    assert choose(options, {"task_name": "Sentient: briefing", "instructions": "x" * 5999},
                  _observations(), default_entity="ai_task.main")["reason"] == "long_text_job"


def test_low_thinking_requires_fresh_routing_calibration_after_change():
    from custom_components.sentient.model_routing import (
        restore_observations, routing_profile, saved_observations,
    )
    options = _options(ai_task_entity="ai_task.main")
    enabled = {**options, "ai_routing_low_thinking_entity": "ai_task.fast",
               "ai_routing_low_thinking_hint": "{reasoning effort: low}"}
    assert routing_profile(options) != routing_profile(enabled)
    samples = _observations()
    seen = dict.fromkeys(samples, 300)
    ordinary = saved_observations(options, samples, {}, seen, 300)
    assert restore_observations(enabled, ordinary, 300) == ({}, {}, {})
    low = saved_observations(enabled, samples, {}, seen, 300)
    assert "{reasoning effort: low}" not in str(low)
    assert restore_observations(enabled, low, 300)[0]
    assert restore_observations(options, low, 300) == ({}, {}, {})
    assert restore_observations({**enabled, "ai_routing_low_thinking_hint": "/other-low"}, low, 300) == ({}, {}, {})


async def test_low_thinking_only_routed_and_isolated_calibration_never_fallback(hass):
    from unittest.mock import AsyncMock, patch
    from custom_components.sentient.ai import AIGate

    options = _options(ai_task_entity="ai_task.main", backup_ai_task="ai_task.backup",
                       ai_routing_low_thinking_entity="ai_task.fast",
                       ai_routing_low_thinking_hint="{reasoning effort: low}")
    gate = AIGate(hass, "low-thinking", options)
    for entity, samples in _observations().items():
        hass.states.async_set(entity, "idle")
        for ok, ms in samples:
            gate._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, ok, ms,
                                 low_thinking=entity == "ai_task.fast")
    calls = []
    async def service(data):
        calls.append(dict(data))
        if data["task_name"] == "Sentient routing calibration":
            return {"data": "READY"}
        return {"data": "" if data["entity_id"] == "ai_task.fast" else "Summary"}
    with patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)):
        await gate.async_call({"task_name": "Sentient: daily digest", "instructions": "Summarise"})
        assert [(r["entity_id"], r["instructions"]) for r in calls] == [
            ("ai_task.fast", "Summarise\n{reasoning effort: low}"), ("ai_task.main", "Summarise")]
        assert gate.failed_today == 0
        calls.clear()
        for provider in ("ai_task.fast", "ai_task.main"):
            await gate.async_call({"task_name": "Sentient routing calibration", "instructions": "Reply READY",
                                   "entity_id": provider}, isolated_provider=True)
        assert [r["instructions"] for r in calls] == ["Reply READY\n{reasoning effort: low}", "Reply READY"]
        calls.clear()
        previous = list(gate._observed_by_entity["ai_task.fast"])
        await gate.async_call({"task_name": "Sentient: briefing", "instructions": "Explicit",
                               "entity_id": "ai_task.fast"})
        assert calls[0]["instructions"] == "Explicit"
        assert list(gate._observed_by_entity["ai_task.fast"]) == previous
    await gate.async_flush()


async def test_background_alternative_does_not_start_during_voice_or_another_local_job(hass):
    import asyncio
    from unittest.mock import AsyncMock, patch

    from custom_components.sentient.ai import AIGate

    gate = AIGate(hass, "foreground", _options(ai_task_entity="ai_task.main"))
    for entity, samples in _observations().items():
        hass.states.async_set(entity, "idle")
        for ok, ms in samples:
            gate._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, ok, ms)
    started, release = asyncio.Event(), asyncio.Event()
    called = []

    async def service(data):
        called.append(data["entity_id"])
        if data["entity_id"] == "ai_task.fast":
            started.set()
            await release.wait()
        return {"data": "A quiet day."}

    job = {"task_name": "Sentient: daily digest", "instructions": "Summarise"}
    with patch.object(gate, "_async_service", new=AsyncMock(side_effect=service)):
        for state in ("listening", "processing", "responding"):
            hass.states.async_set("assist_satellite.kitchen", state)
            await gate.async_call(job)
            assert called[-1] == "ai_task.main"
            assert gate._last_route["reason"] == "alternative_busy_or_voice_active"
        hass.states.async_set("assist_satellite.kitchen", "idle")
        first = asyncio.create_task(gate.async_call(job))
        await asyncio.wait_for(started.wait(), timeout=1)
        try:
            await gate.async_call(job)
            assert called[-2:] == ["ai_task.fast", "ai_task.main"]
        finally:
            release.set()
            await first
        await gate.async_call(job)
        assert called[-1] == "ai_task.fast"
    await gate.async_flush()


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())


def test_briefings_and_digests_stay_on_the_usual_ai(monkeypatch):
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset({"briefing", "daily digest"}))
    options = {"ai_routing_enabled": True, "ai_routing_alternative": "ai_task.local",
               "ai_routing_primary_cost": 1, "ai_routing_alternative_cost": 0}
    seen = {entity: [(True, 100)] * 20 for entity in ("ai_task.usual", "ai_task.local")}

    def pick(task, **extra):
        data = {"task_name": f"Sentient: {task}", "instructions": "Write it.", **extra}
        return model_routing.choose(options, data, seen, default_entity="ai_task.usual")["entity_id"]

    assert pick("briefing") == pick("daily digest") == "ai_task.usual"
    assert pick("welcome home") == "ai_task.local"
