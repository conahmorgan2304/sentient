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
