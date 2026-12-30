"""Real nightly recall-word jobs: source and format checks, no candidate authority."""
import asyncio
import json

import pytest
from homeassistant.core import SupportsResponse

from custom_components.sentient.upkeep import tag_evidence_check
from tests.test_brain import _setup
from tests.test_background_trial import finish


async def ready(hass, trial=True):
    entry = await _setup(hass, ai_task_entity="ai_task.cloud", ai_routing_enabled=True,
                         ai_routing_alternative="ai_task.local", ai_routing_alternative_cost=0,
                         ai_routing_primary_cost=.01, ai_routing_background_trial=trial, memory_tags=True)
    rt = entry.runtime_data
    hass.states.async_set("ai_task.cloud", "idle")
    hass.states.async_set("ai_task.local", "idle")
    return rt


def row(rt):
    return next(item for item in rt.ai.background_trial.report()["readiness"]
                if item["job"] == "related words for memories")


@pytest.mark.parametrize("candidate,valid", [
    ("aaaa: brew, cuppa\nbbbb:", True),
    ("aaaa: brew, brew\nbbbb:", False),
    ("aaaa: brew\naaaa: cuppa\nbbbb:", False),
    ("aaaa: brew\ncccc: drinks", False),
    ("aaaa: brew", False),
    ("aaaa: brew\nbbbb: refuse collection", False),
    ("aaaa: kettle\nbbbb:", False),
    ("aaaa: brew, tea, cuppa, coffee, mug, water, hot, drink, steep\nbbbb:", False),
    ("aaaa: brew,\nbbbb:", False),
    ("aaaa: 1234\nbbbb:", False),
])
def test_tag_format_check_is_bounded_and_frozen(candidate, valid):
    texts = {"aaaa": "The kettle starts every morning", "bbbb": "The bins go out"}
    check = tag_evidence_check(texts)
    texts["aaaa"] = "Now it says brew"
    assert check({"tags": candidate}) is valid


@pytest.mark.parametrize("trial", [True, False])
async def test_real_nightly_related_words_ordinary_and_candidate_have_distinct_authority(hass, trial):
    rt = await ready(hass, trial=trial)
    first = rt.memory.add("The kettle starts every morning.")
    second = rt.memory.add("The bins go out on Thursday.")
    calls = []

    async def service(call):
        calls.append(dict(call.data))
        if call.data["entity_id"] == "ai_task.cloud":
            return {"data": {"tags": f"{first.id}: brew, cuppa\n{second.id}:"}}
        return {"data": {"tags": f"{first.id}: hot, drink\n{second.id}: refuse"}}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 2
    if trial:
        await finish(rt.ai)
        assert [c["entity_id"] for c in calls] == ["ai_task.cloud", "ai_task.local"]
        assert calls[0]["instructions"] == calls[1]["instructions"]
        assert calls[0]["structure"] == calls[1]["structure"]
        assert row(rt)["samples"] == row(rt)["checks"] == 1
        assert row(rt)["primary_passed"] == row(rt)["candidate_passed"] == 1
        assert not row(rt)["eligible_to_serve"]
        assert rt.ai.describe()["routing_usage"]["today"]["trial_calls"] == 1
        assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
        saved = json.dumps(rt.ai.background_trial.saved())
        assert first.id not in saved and "cuppa" not in saved
    else:
        assert [c["entity_id"] for c in calls] == ["ai_task.cloud"]
    assert first.tags == ["brew", "cuppa"] and second.tags == ["-"]


@pytest.mark.parametrize("change", ["edit", "private", "forget", "already_tagged", "privacy", "guest"])
async def test_primary_tag_result_only_applies_to_current_source_and_trial_cannot_send_stale_input(hass, change):
    rt = await ready(hass)
    first = rt.memory.add("The kettle starts every morning.")
    second = rt.memory.add("The bins go out on Thursday.")
    calls = []

    async def service(call):
        calls.append(call.data["entity_id"])
        if change == "edit":
            rt.memory.update(first.id, "The bicycle is kept in the shed.")
        elif change == "private":
            first.level = "private"
        elif change == "forget":
            rt.memory.forget(first.id)
        elif change == "already_tagged":
            rt.memory.set_tags(first.id, ["fresh"])
        elif change == "privacy":
            rt.speech._privacy_generation += 1
        elif change == "guest":
            rt.speech.guest_mode = True
        return {"data": {"tags": f"{first.id}: brew, cuppa\n{second.id}: refuse"}}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_tag_memories()
    if change == "already_tagged":
        # The source wording is still current; the trial may compare it.
        await finish(rt.ai)
        assert first.tags == ["fresh"] and second.tags == ["refuse"]
        assert calls == ["ai_task.cloud", "ai_task.local"]
    else:
        assert calls == ["ai_task.cloud"] and rt.ai.background_trial.task is None
        assert result["tagged"] == (0 if change in ("privacy", "guest") else 1)
        assert first.tags == []
        assert second.tags == ([] if change in ("privacy", "guest") else ["refuse"])


async def test_queued_tag_trial_cannot_dispatch_after_source_changes(hass):
    rt = await ready(hass)
    memory = rt.memory.add("The kettle starts every morning.")
    calls = []

    async def service(call):
        calls.append(call.data["entity_id"])
        return {"data": {"tags": f"{memory.id}: brew, cuppa"}}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 1
    assert rt.ai.background_trial.task is not None
    rt.memory.update(memory.id, "The bicycle is kept in the shed.")
    await finish(rt.ai)
    assert calls == ["ai_task.cloud"] and memory.tags == []
    assert row(rt)["samples"] == 0 and rt.ai.background_trial.report()["attempts_today"] == 0


async def test_tag_trial_loses_authority_and_review_if_source_edited_during_inference(hass):
    rt = await ready(hass)
    memory = rt.memory.add("The kettle starts every morning.")
    started, release = asyncio.Event(), asyncio.Event()
    calls = []
    assert rt.ai.background_trial.review.arm("admin")

    async def service(call):
        calls.append(call.data["entity_id"])
        if call.data["entity_id"] == "ai_task.local":
            started.set()
            await release.wait()
        return {"data": {"tags": f"{memory.id}: brew, cuppa"}}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 1
    await asyncio.wait_for(started.wait(), 2)
    rt.memory.update(memory.id, "The bicycle is kept in the shed.")
    release.set()
    await finish(rt.ai)
    assert calls == ["ai_task.cloud", "ai_task.local"]
    assert memory.tags == [] and row(rt)["samples"] == 0
    assert rt.ai.background_trial.review.report("admin")["pending"] is None
