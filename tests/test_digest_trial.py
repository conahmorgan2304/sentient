"""A real written digest can be compared locally; never serve its candidate."""
import asyncio
import json

import pytest
from homeassistant.core import SupportsResponse

from tests.test_brain import _setup
from tests.test_background_trial import finish


async def ready(hass, trial=True):
    entry = await _setup(hass, ai_task_entity="ai_task.cloud", ai_routing_enabled=True,
                         ai_routing_alternative="ai_task.local", ai_routing_alternative_cost=0,
                         ai_routing_primary_cost=.01, ai_routing_background_trial=trial)
    rt = entry.runtime_data
    hass.states.async_set("ai_task.cloud", "idle")
    hass.states.async_set("ai_task.local", "idle")
    return rt


def row(rt):
    return next(item for item in rt.ai.background_trial.report()["readiness"]
                if item["job"] == "daily digest")


@pytest.mark.parametrize("trial,candidate,passed,valid", [
    (True, "The room reported 21 degrees.", 1, 1),
    (True, "The room reported 99 degrees.", 0, 1),
    (True, "I opened the back door.", 0, 1),
    (True, " ", 0, 0),
    (False, "The room reported 21 degrees.", 0, 0),
])
async def test_real_written_digest_uses_same_plain_prompt_but_only_ordinary_result(hass, trial, candidate, passed, valid):
    rt = await ready(hass, trial)
    rt.timeline.add("health", "The room was at 21 degrees.")
    calls = []
    primary = "The room was at 21 degrees."

    async def service(call):
        calls.append(dict(call.data))
        return {"data": primary if call.data["entity_id"] == "ai_task.cloud" else candidate}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_digest()
    assert result == {"digest": primary, "entries": 1}
    if trial:
        await finish(rt.ai)
        assert [c["entity_id"] for c in calls] == ["ai_task.cloud", "ai_task.local"]
        assert calls[0]["instructions"] == calls[1]["instructions"]
        assert all("structure" not in c for c in calls)
        assert row(rt)["samples"] == 1 and row(rt)["valid"] == valid
        assert row(rt)["candidate_passed"] == passed and row(rt)["checks"] == valid
        assert not row(rt)["eligible_to_serve"]
        assert rt.ai.describe()["routing_usage"]["today"]["trial_calls"] == 1
        assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
        assert primary not in json.dumps(rt.ai.background_trial.saved())
    else:
        assert [c["entity_id"] for c in calls] == ["ai_task.cloud"]
    assert [i["text"] for i in rt.timeline.since(1, ["digest"], 5)] == [primary]


async def test_empty_digest_does_not_create_a_trial_or_model_request(hass):
    rt = await ready(hass)
    calls = []

    async def service(call):
        calls.append(call)
        return {"data": "Unexpected"}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert (await rt.upkeep.async_digest())["entries"] == 0
    assert not calls and rt.ai.background_trial.task is None


async def test_changed_digest_source_does_not_dispatch_queued_candidate(hass):
    rt = await ready(hass)
    source = rt.timeline.add("health", "The device was unavailable.")
    calls = []

    async def service(call):
        calls.append(call.data["entity_id"])
        return {"data": "The device was unavailable."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    await rt.upkeep.async_digest()
    assert rt.ai.background_trial.task is not None
    source["text"] = "The device was actually available."
    await finish(rt.ai)
    assert calls == ["ai_task.cloud"]
    assert row(rt)["samples"] == 0 and rt.ai.background_trial.report()["attempts_today"] == 0


async def test_inflight_digest_comparison_review_discarded_after_source_correction(hass):
    rt = await ready(hass)
    source = rt.timeline.add("health", "The device was unavailable.")
    started, release = asyncio.Event(), asyncio.Event()
    calls = []
    assert rt.ai.background_trial.review.arm("admin")

    async def service(call):
        calls.append(call.data["entity_id"])
        if call.data["entity_id"] == "ai_task.local":
            started.set()
            await release.wait()
        return {"data": "The device was unavailable."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    await rt.upkeep.async_digest()
    await asyncio.wait_for(started.wait(), 2)
    source["text"] = "The device was actually available."
    release.set()
    await finish(rt.ai)
    assert calls == ["ai_task.cloud", "ai_task.local"]
    assert row(rt)["samples"] == 0
    assert rt.ai.background_trial.review.report("admin")["pending"] is None


async def test_known_bad_digest_stays_on_primary_even_after_service_calibration(hass):
    """Fast valid-format text cannot override a real evidence-check failure."""
    rt = await ready(hass)
    rt.timeline.add("health", "The room was at 21 degrees.")
    calls = []

    async def service(call):
        job = call.data
        calls.append((job["task_name"], job["entity_id"]))
        return {"data": "The room was at 21 degrees." if job["entity_id"] == "ai_task.cloud"
                else "The room was at 99 degrees."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    await rt.upkeep.async_digest()
    await finish(rt.ai)
    assert row(rt)["primary_passed"] == 1 and row(rt)["candidate_passed"] == 0
    for provider in ("ai_task.cloud", "ai_task.local"):
        for _ in range(24):
            rt.ai._record_outcome({"entity_id": provider, "task_name": "Sentient routing calibration"}, True, 100)
    rt.timeline.add("health", "The room was still at 21 degrees.")
    calls.clear()
    assert (await rt.upkeep.async_digest())["digest"] == "The room was at 21 degrees."
    await finish(rt.ai)
    assert calls == [("Sentient: daily digest", "ai_task.cloud"), ("Sentient: background trial daily digest", "ai_task.local")]
    # This does not affect another family or grant new serving authority.
    calls.clear()
    await rt.ai.async_call({"task_name": "Sentient: briefing", "instructions": "A short fictional briefing."})
    assert calls == [("Sentient: briefing", "ai_task.local")]
    usage = rt.ai.describe()["routing_usage"]
    assert usage["today"]["replaced"] == 1 and usage["today"]["trial_calls"] == 2
    digest = usage["by_job"]["daily digest"]["today"]
    briefing = usage["by_job"]["briefing"]["today"]
    assert digest["quality_deferrals"] == 1 and digest["trial_calls"] == 2 and digest["replaced"] == 0
    assert briefing["replaced"] == briefing["zero_estimate_replacements"] == 1
    assert not usage["billed_savings_known"]


@pytest.mark.parametrize("change", [{"ai_routing_background_trial": False},
                                    {"ai_routing_alternative": "ai_task.new"}])
async def test_quality_hold_is_cleared_when_trial_disabled_or_provider_changes(hass, change):
    from collections import deque
    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, ai_task_entity="ai_task.cloud", ai_routing_enabled=True,
                         ai_routing_alternative="ai_task.local", ai_routing_alternative_cost=0,
                         ai_routing_primary_cost=.01, ai_routing_background_trial=True)
    trial = entry.runtime_data.ai.background_trial
    stamp = dt_util.utcnow().timestamp()
    trial.rows["daily digest"] = deque([(stamp, True, None, 100)])
    trial.checks["daily digest"] = deque([(stamp, True, False)])
    job = {"task_name": "Sentient: daily digest"}
    assert trial.routing_hold(job) == "guard_failed"
    hass.config_entries.async_update_entry(entry, options={**entry.options, **change})
    await hass.async_block_till_done()
    current = entry.runtime_data.ai.background_trial
    assert current.routing_hold(job) is None
    assert not current.quality_holds and not current.rows and not current.checks
    saved = current.saved()
    if "ai_routing_background_trial" in change:
        assert saved is None
    else:
        assert saved["profile"][1] == "ai_task.new" and not saved["quality_holds"]


@pytest.mark.parametrize("trial", [True, False])
@pytest.mark.parametrize("local", ["The house was empty.", "The room was at 99 degrees.", "I opened the door.",
                                    "The room was at 21 degrees."])
async def test_routed_digest_checks_answer_before_claiming_paid_replacement(hass, trial, local):
    """Calibrated transport alone doesn't make a real local summary factual."""
    rt = await ready(hass, trial=trial)
    rt.timeline.add("health", "The room was at 21 degrees.")
    for provider in ("ai_task.cloud", "ai_task.local"):
        for _ in range(24):
            rt.ai._record_outcome({"entity_id": provider, "task_name": "Sentient routing calibration"}, True, 100)
    calls = []

    async def service(call):
        target = call.data["entity_id"]
        calls.append(target)
        return {"data": local if target == "ai_task.local" else "The room was at 21 degrees."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_digest()
    assert result["digest"] == "The room was at 21 degrees."
    accepted = local == result["digest"]
    assert calls == (["ai_task.local"] if accepted else ["ai_task.local", "ai_task.cloud"])
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == int(accepted)
    if trial:
        assert row(rt)["samples"] == 0
    assert [item["text"] for item in rt.timeline.since(1, ["digest"], 5)] == ["The room was at 21 degrees."]


async def test_routed_digest_does_not_retry_or_credit_stale_local_input(hass):
    from custom_components.sentient.ai import AIUnavailable

    rt = await ready(hass, trial=True)
    source = rt.timeline.add("health", "The room was at 21 degrees.")
    for provider in ("ai_task.cloud", "ai_task.local"):
        for _ in range(24):
            rt.ai._record_outcome({"entity_id": provider, "task_name": "Sentient routing calibration"}, True, 100)
    calls = []

    async def service(call):
        calls.append(call.data["entity_id"])
        source["text"] = "The room was at 20 degrees."
        return {"data": "The room was at 21 degrees."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    with pytest.raises(AIUnavailable):
        await rt.upkeep.async_digest()
    assert calls == ["ai_task.local"]
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
    assert not rt.timeline.since(1, ["digest"], 5)


@pytest.mark.parametrize("interrupt", [None, "source", "voice", "load", "forget", "error"])
async def test_simultaneous_real_digest_and_tag_jobs_use_only_one_exact_current_pending_trial(hass, interrupt):
    rt = await ready(hass, trial=True)
    rt.options["memory_tags"] = True
    rt.timeline.add("health", "The room was at 21 degrees.")
    memory = rt.memory.add("The garden tools live in the box.")
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def service(call):
        name, entity = call.data["task_name"], call.data["entity_id"]
        calls.append((name, entity))
        if name == "Sentient: background trial daily digest":
            started.set()
            await release.wait()
            if interrupt == "error":
                raise RuntimeError("Synthetic local failure")
        return {"data": {"tags": f"{memory.id}: storage"} if "related words" in name
                else "The room was at 21 degrees."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert (await rt.upkeep.async_digest())["digest"] == "The room was at 21 degrees."
    await asyncio.wait_for(started.wait(), 2)
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 1
    assert memory.tags == ["storage"]
    assert len(calls) == 3  # no competing local request, no extra primary call
    queued = rt.ai.background_trial.report()["opportunities"]["today"]["related words for memories"]
    assert queued["considered"] == queued["deferred"] == 1
    assert queued["dispatched"] == 0
    assert memory.id not in json.dumps(rt.ai.background_trial.saved())
    first = rt.ai.background_trial.task
    if interrupt == "source":
        rt.memory.update(memory.id, "The bicycle is beside the shed.")
    elif interrupt == "voice":
        hass.states.async_set("assist_satellite.test", "listening")
    elif interrupt == "load":
        from pytest_homeassistant_custom_component.common import MockConfigEntry
        MockConfigEntry(domain="frigate", data={}).add_to_hass(hass)  # no verified headroom
    elif interrupt == "forget":
        rt.ai.forget_sent()
    release.set()
    await asyncio.gather(first, return_exceptions=True)
    await asyncio.sleep(0)
    if rt.ai.background_trial.task is not None:
        await finish(rt.ai)
    assert len(calls) == (4 if interrupt is None else 3)
    assert calls[-1] == (("Sentient: background trial related words for memories", "ai_task.local") if interrupt is None
                         else ("Sentient: related words for memories", "ai_task.cloud"))
    report = rt.ai.background_trial.report()
    row = next(r for r in report["readiness"] if r["job"] == "related words for memories")
    assert row["samples"] == (1 if interrupt is None else 0)
    assert not row["eligible_to_serve"]
    assert not rt.ai._routing_alternative_busy
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
    assert memory.id not in json.dumps(rt.ai.background_trial.saved())


async def test_pending_shadow_slot_bounded_and_requires_exact_source(hass):
    from custom_components.sentient.background_trial import evidence_check
    from tests.test_background_trial import JOB, MATCH, PRIMARY, setup
    from unittest.mock import AsyncMock, patch

    gate, rt = setup(hass)
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def service(data):
        calls.append((data["entity_id"], data["instructions"]))
        if data["entity_id"] == "ai_task.local" and "first" in data["instructions"]:
            started.set()
            await release.wait()
        return MATCH if data["entity_id"] == "ai_task.local" else PRIMARY

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), patch.object(
            gate, "_async_service", AsyncMock(side_effect=service)):
        assert await gate.async_call({**JOB, "instructions": "first"}) == PRIMARY
        await asyncio.wait_for(started.wait(), 2)
        # No source guard means no extra memory retention while local is busy.
        assert await gate.async_call({**JOB, "instructions": "unguarded"}) == PRIMARY
        # Guard without freshness proof also cannot queue.
        with evidence_check("worth saying?", lambda v: True):
            assert await gate.async_call({**JOB, "instructions": "without freshness"}) == PRIMARY
        with evidence_check("worth saying?", lambda v: True, current=lambda: True):
            assert await gate.async_call({**JOB, "instructions": "queued"}) == PRIMARY
            assert await gate.async_call({**JOB, "instructions": "too many"}) == PRIMARY
        assert len([c for c in calls if c[0] == "ai_task.local"]) == 1
        assert "queued" not in json.dumps(gate.background_trial.saved())
        release.set()
        await finish(gate)
        if gate.background_trial.task is not None:
            await finish(gate)
    local = [prompt for provider, prompt in calls if provider == "ai_task.local"]
    assert len(local) == 2 and local[1].startswith("queued")
    opportunity = gate.background_trial.report()["opportunities"]["today"]["worth saying?"]
    assert opportunity["considered"] == 5 and opportunity["deferred"] == 1
    assert opportunity["dispatched"] == 2 and opportunity["skipped_by_reason"]["busy_or_voice_active"] == 3
    assert not gate._routing_alternative_busy


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())
