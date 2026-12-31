"""Actual replacement dispatch accounting, not hypothetical or billed savings."""
import pytest
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.ai import AIGate
from custom_components.sentient.routing_usage import RoutingUsage, zero_estimate_replacement
from tests.test_phase2_model_routing import _options, _observations

JOB = {"task_name": "Sentient: daily digest", "instructions": "private content"}


def ready(hass):
    gate = AIGate(hass, "routing-usage", _options(ai_task_entity="ai_task.main", ai_routing_alternative_cost=0))
    for entity, samples in _observations().items():
        hass.states.async_set(entity, "idle")
        for ok, ms in samples:
            gate._record_outcome({"entity_id":entity,"task_name":"Sentient routing calibration"}, ok, ms)
    return gate


async def test_replacements_count_actual_success_not_explicit_or_failed_dispatches(hass):
    gate = ready(hass)
    dispatched = []
    responses = iter([{"data":"ok"}, {"data":"ok"}, {"data":""}, {"data":"cloud"}])

    async def service(data):
        dispatched.append(data["entity_id"])
        return next(responses)

    with patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        await gate.async_call(JOB)
        await gate.async_call({**JOB, "entity_id":"ai_task.fast"})
        await gate.async_call(JOB)
    assert dispatched == ["ai_task.fast","ai_task.fast","ai_task.fast","ai_task.main"]
    usage = gate.describe()["routing_usage"]["today"]
    assert usage["replaced"] == usage["zero_estimate_replacements"] == usage["text_response"] == 1
    assert usage["routed_fallbacks"] == 1 and usage["trial_calls"] == 0
    assert "private content" not in str(gate.routing_usage.saved())
    await gate.async_flush()
    restored = AIGate(hass,"routing-usage",gate.options)
    await restored.async_start()
    assert restored.describe()["routing_usage"]["today"] == usage
    restored.forget_sent()
    assert restored.describe()["routing_usage"]["today"]["replaced"] == 0
    await restored.async_flush()


async def test_camera_headroom_defers_to_original_provider_without_claiming_savings(hass):
    gate = ready(hass)
    MockConfigEntry(domain="frigate", title="Frigate").add_to_hass(hass)
    with patch.object(gate,"_async_service",AsyncMock(return_value={"data":"cloud"})) as service:
        await gate.async_call(JOB)
    assert service.await_args.args[0]["entity_id"] == "ai_task.main"
    usage = gate.describe()["routing_usage"]["today"]
    assert usage["camera_headroom_deferrals"] == 1 and usage["replaced"] == 0
    # A failing health reading must also leave the ordinary provider usable.
    with patch("custom_components.sentient.background_trial.resources_ready", side_effect=RuntimeError("health unavailable")), \
            patch.object(gate, "_async_service", AsyncMock(return_value={"data":"cloud"})) as service:
        await gate.async_call(JOB)
    assert service.await_args.args[0]["entity_id"] == "ai_task.main"
    assert gate.describe()["routing_usage"]["today"]["camera_headroom_deferrals"] == 2
    await gate.async_flush()


async def test_cache_and_non_primary_never_count_as_replacement(hass):
    from types import SimpleNamespace

    gate = ready(hass)
    gate.cases = SimpleNamespace(case_get=lambda _:{"data":"cached"})
    with patch.object(gate,"_async_service",AsyncMock()) as service:
        assert await gate.async_call(JOB) == {"data":"cached"}
        service.assert_not_awaited()
    gate.note_routing_usage("fault_draft","ai_task.smart","ai_task.fast")
    gate.note_routing_usage("text_response","ai_task.fast","ai_task.fast")
    assert gate.describe()["routing_usage"]["today"]["replaced"] == 0
    await gate.async_flush()


def test_retention_and_estimates_are_conservative():
    usage = RoutingUsage()
    today = dt_util.now().date()
    usage.restore({today.isoformat(): {"text_response": 2, "zero_estimate_replacements": 99, "trial_calls":True,
                                       "private prompt": 4},
                   (today-timedelta(days=6)).isoformat(): {"trial_calls": 5},
                   (today-timedelta(days=7)).isoformat(): {"trial_calls":100}})
    report = usage.report()
    assert report["today"]["zero_estimate_replacements"] == 2
    assert report["last_7_days"]["trial_calls"] == 5
    assert not report["billed_savings_known"] and "private prompt" not in str(usage.saved())
    assert zero_estimate_replacement(_options(ai_task_entity="ai_task.main",ai_routing_alternative_cost=0),
                                     "ai_task.main","ai_task.fast")
    assert not zero_estimate_replacement(_options(ai_task_entity="ai_task.main",ai_routing_alternative_cost=False),
                                         "ai_task.main","ai_task.fast")


def test_family_receipts_are_private_bounded_and_do_not_infer_old_attribution():

    usage = RoutingUsage()
    usage.count("trial_calls", job="daily digest")
    usage.count("quality_deferrals", job="daily digest")
    usage.count("text_response", True, job="briefing")
    usage.count("text_response", True, job="Private household question")
    usage.count("fault_draft_calls")
    usage.count("fault_draft", True)
    report = usage.report()
    assert report["today"]["replaced"] == 3  # one dynamic job is aggregate only
    assert report["by_job"]["daily digest"]["today"]["replaced"] == 0
    assert report["by_job"]["daily digest"]["today"]["trial_calls"] == 1
    assert report["by_job"]["briefing"]["today"]["zero_estimate_replacements"] == 1
    assert report["by_job"]["write up a fault"]["today"]["fault_draft"] == 1
    stored = usage.saved()
    assert "Private household question" not in str(stored)
    fresh = RoutingUsage()
    fresh.restore(stored)
    assert fresh.report() == report

    today = dt_util.now().date().isoformat()
    fresh.restore({today: {"text_response": 2, "zero_estimate_replacements": 1, "by_job": {
        "daily digest": {"text_response": 1, "zero_estimate_replacements": 999},
        "briefing": {"text_response": 999, "zero_estimate_replacements": 999},
        "Private question": {"text_response": 999}}}})
    cleaned = fresh.report()
    assert sum(row["today"]["replaced"] for row in cleaned["by_job"].values()) <= 2
    assert sum(row["today"]["zero_estimate_replacements"] for row in cleaned["by_job"].values()) <= 1
    assert "Private question" not in str(cleaned)
    fresh.restore({today: {"text_response": 2, "trial_calls": 4}})
    assert fresh.report()["by_job"] == {}  # do not invent a family for old totals
    fresh.clear()
    assert fresh.report()["by_job"] == {}

async def test_ordinary_coverage_survives_profile_reset_without_retaining_content(hass):
    from tests.test_background_trial import setup, JOB as STRUCTURED, PRIMARY, MATCH, finish

    gate, rt = setup(hass)
    async def service(data):
        return MATCH if data["entity_id"] == "ai_task.local" else PRIMARY

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)) as call:
        await gate.async_call(STRUCTURED)
        await finish(gate)
        await gate.async_call({**STRUCTURED, "attachments": [{"media_content_type": "image/jpeg"}]})
        await gate.async_call({**STRUCTURED, "task_name": "Sentient: private example"})
        # A profile change correctly resets model-specific comparison evidence,
        # but not the anonymous history of ordinary completed tasks.
        gate.background_trial.clear()
        gate.options["ai_routing_background_trial"] = False
        await gate.async_call(STRUCTURED)
        await gate.async_call(STRUCTURED, isolated_provider=True)
    assert call.await_count == 6
    usage = gate.routing_usage.report()["today"]
    assert usage["ordinary_trial_family"] == 2
    assert usage["ordinary_media"] == usage["ordinary_other"] == usage["ordinary_without_trial_profile"] == 1
    assert usage["trial_calls"] == 1 and usage["replaced"] == 0
    assert "private example" not in str(gate.routing_usage.saved())
    restored = RoutingUsage()
    restored.restore(gate.routing_usage.saved())
    assert restored.report()["today"] == usage
    gate.forget_sent()
    assert gate.routing_usage.report()["today"]["ordinary_trial_family"] == 0
    await gate.async_flush()

async def test_coverage_diagnostic_failure_cannot_discard_completed_primary_answer(hass):
    from tests.test_background_trial import setup, JOB as STRUCTURED, PRIMARY, MATCH, finish

    gate, rt = setup(hass)
    original_count = gate.routing_usage.count

    def broken_counter(key, *args, **kwargs):
        if key.startswith("ordinary_"):
            raise RuntimeError("optional coverage failure")
        return original_count(key, *args, **kwargs)

    async def service(data):
        return MATCH if data["entity_id"] == "ai_task.local" else PRIMARY

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate.routing_usage, "count", side_effect=broken_counter), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)) as call:
        assert await gate.async_call(STRUCTURED) == PRIMARY
        await finish(gate)
        assert call.await_count == 2
    assert gate.routing_usage.report()["today"]["trial_calls"] == 1
    assert not gate.failing
    await gate.async_flush()


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())
