"""Independent memory tidy evidence: no candidate can rewrite the house's memory."""
import asyncio
import json
from dataclasses import replace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.sentient.memory import Memory
from custom_components.sentient.upkeep import tidy_evidence_check
from tests.test_background_trial import finish
from tests.test_mind import _setup


def test_tidy_guard_only_proves_exact_retained_duplicates():
    first = Memory("The bins go out on Friday", id="00000001", source="service")
    duplicate = replace(first, id="00000002")
    another = replace(first, id="00000003")
    unique = replace(first, text="The bins go out on Thursday", id="00000004")
    private = replace(first, id="00000005", person="one-person", level="private")
    pinned = replace(first, id="00000006", pinned=True)
    tagged = replace(first, id="00000007", tags=["refuse"])
    corrected = replace(first, id="00000008", origin="edit")
    check = tidy_evidence_check([first, duplicate, another, unique, private, pinned, tagged, corrected])
    assert check({})
    assert check({"remove": "00000002, 00000003", "merge": ""})
    assert check({"merge": "00000001,00000002 => The bins go out on Friday"})
    # All duplicate copies must not disappear, and the weekly budget is two.
    assert not check({"remove": "00000001,00000002,00000003"})
    for mid in (unique.id, private.id, pinned.id, tagged.id, corrected.id, "ffffffff"):
        assert not check({"remove": mid})
        assert not check({"merge": f"00000001,{mid} => The bins go out on Friday"})
    assert not check({"merge": "00000001,00000002 => The bins go out on Thursday"})
    assert not check({"merge": "00000001,00000002 => The bins go out on Friday", "remove": first.id})
    assert not check({"remove": f"Delete {duplicate.id}"})
    assert not check({"remove": f"{duplicate.id},{duplicate.id}"})
    # This is a snapshot: ordinary AI changes after dispatch do not change
    # the original, known evidence for either competing proposal.
    first.text = "Changed later"
    assert check({"remove": duplicate.id})
    # The production parser strips surrounding quotation marks and normalises
    # whitespace when rewriting, so even a quoted exact copy may change.
    quoted = replace(first, text='"Quoted memory"')
    assert not tidy_evidence_check([quoted, replace(quoted, id=duplicate.id)])({
        "merge": f'{quoted.id},{duplicate.id} => "Quoted memory"'})


@pytest.mark.parametrize("candidate_ok", [True, False])
async def test_real_weekly_tidy_compares_original_snapshot_without_using_candidate(hass, candidate_ok):
    entry = await _setup(hass, ai_task_entity="ai_task.main", ai_routing_enabled=True,
                         ai_routing_alternative="ai_task.local", ai_routing_alternative_cost=0,
                         ai_routing_background_trial=True)
    rt = entry.runtime_data
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    first = rt.memory.add("Private sample of an ordinary household fact", source="service")
    # Near-identical restored records with different metadata cannot be
    # deduplicated locally; the optional trial observes the review-only path.
    duplicate = replace(first, id="01234567", tags=["different-provenance"])
    rt.memory._items.append(duplicate)
    for fact in ("The back fence is painted green", "The boiler was installed in July",
                 "The bins are collected on Friday", "The kettle is on the worktop",
                 "The dishwasher uses eco mode", "The rabbit hutch is in the shed",
                 "The windows were cleaned yesterday"):
        rt.memory._items.append(Memory(fact, source="service"))
    unique = rt.memory.items[-1]
    rt.memory._items.append(Memory("A private memory never given to either model", level="private"))
    assert len(rt.memory.items) == 9
    start, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def service(data):
        calls.append(data)
        if data["entity_id"] == "ai_task.main":
            return {"data": {"remove": "", "merge": ""}}
        start.set()
        await release.wait()
        return {"data": {"remove": "" if candidate_ok else unique.id, "merge": ""}}

    with patch.object(rt.ai, "_async_service", new=AsyncMock(side_effect=service)):
        result = await rt.upkeep.async_tidy()
        await asyncio.wait_for(start.wait(), 2)
        assert result["result"] == "merged 0, removed 0"
        assert rt.memory.get(duplicate.id) is duplicate
        assert rt.memory.get(first.id) is first
        assert rt.memory.get(unique.id) is unique
        release.set()
        await finish(rt.ai)
    row = next(r for r in rt.ai.background_trial.report()["readiness"] if r["job"] == "tidy memory")
    assert row["checks"] == row["primary_passed"] == 1
    assert row["candidate_passed"] == int(candidate_ok)
    assert row["reason"] == ("more_comparisons" if candidate_ok else "guard_failed")
    assert not row["eligible_to_serve"]
    assert rt.memory.get(first.id) is first and rt.memory.get(unique.id) is unique
    assert len(calls) == 2
    assert all("A private memory" not in call["instructions"] for call in calls)
    saved = json.dumps(rt.ai.background_trial.saved())
    assert first.text not in saved and first.id not in saved and duplicate.id not in saved
