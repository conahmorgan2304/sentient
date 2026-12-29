"""Automatic provider choice only when explicit and backed by measured samples."""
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
