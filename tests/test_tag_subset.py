"""Bounded local diagnostic subsets never reduce ordinary tagging coverage."""
import re

import pytest
from homeassistant.core import SupportsResponse

from custom_components.sentient.background_trial import MAX_PROMPT
from custom_components.sentient.model_routing import low_thinking_hint
from tests.test_background_fixtures import register_local
from tests.test_memory_tag_trial import ready, row
from tests.test_background_trial import finish


async def create_records(rt):
    # The same held-out facts used in the existing local tag fixtures, with
    # deliberately longer, distinct shelf notes to exceed a single prompt.
    facts = ["The kettle is beside the toaster", "Mugs are on the shelf",
             "Cardboard belongs in recycling", "The broom is stored in the cupboard"]
    labels = ("amber scarlet turquoise crimson orange indigo violet olive yellow emerald silver bronze "
              "gold copper white black pink green blue grey maroon teal mauve peach").split()
    records = [rt.memory.add(f"{facts[i % len(facts)]}. {label} shelf note. "
                             + "The label describes the ordinary placement of these objects and is mainly for reference. " * 5)
               for i, label in enumerate(labels)]
    from custom_components.sentient.upkeep import tidy_household_memory
    assert len(tidy_household_memory(rt)) == len(records) == 24
    return records




async def test_full_ordinary_tag_batch_then_exact_bounded_local_diagnostic(hass):
    rt = await ready(hass)
    hass.states.async_remove("ai_task.local")
    register_local(hass, rt)
    rt.options.update({"ai_routing_low_thinking_entity": "ai_task.local",
                       "ai_routing_low_thinking_hint": "No thinking; return the requested answer."})
    memories = await create_records(rt)
    private = rt.memory.add("Synthetic private ownership example.", owner="fictional resident")
    rt.ai.refresh_provider_identities()
    assert rt.ai.background_trial.review.arm("admin")
    calls, ids_seen = [], []

    async def service(call):
        data = dict(call.data)
        calls.append(data)
        local = data["entity_id"] == "ai_task.local"
        ids = ([key.removeprefix("m_") for key in data["structure"]] if local
               else re.findall(r"^([0-9a-f]+): ", data["instructions"], re.M))
        ids_seen.append(ids)
        answers = {m.id: ("brew" if "kettle" in m.text else "cups" if "Mugs" in m.text
                           else "boxes" if "Cardboard" in m.text else "sweep") for m in memories}
        return {"data": ({f"m_{mid}": answers[mid] for mid in ids} if local else
                         {"tags": "\n".join(f"{mid}: {answers[mid]}" for mid in ids)})}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    result = await rt.upkeep.async_tag_memories()
    assert result["tagged"] == len(memories) == 24
    assert all(m.tags for m in memories)
    assert len(calls[0]["instructions"]) + len(low_thinking_hint(rt.options)) + 1 > MAX_PROMPT
    assert rt.ai.background_trial.task is not None, rt.ai.background_trial.report()["skips"]
    await finish(rt.ai)
    assert [call["entity_id"] for call in calls] == ["ai_task.main", "ai_task.local"]
    assert len(ids_seen[0]) == 24 and len(ids_seen[1]) == 8
    assert ids_seen[1] == ids_seen[0][:8]
    assert set(calls[1]["structure"]) == {f"m_{mid}" for mid in ids_seen[1]}
    assert len(calls[1]["instructions"]) <= MAX_PROMPT
    for memory in memories:
        assert memory.text in calls[0]["instructions"]
        assert (memory.text in calls[1]["instructions"]) == (memory.id in ids_seen[1])
    report = rt.ai.background_trial.report()
    opportunities = report["opportunities"]["today"]["related words for memories"]
    assert opportunities["considered"] == 1 and opportunities["dispatched"] == 0
    assert opportunities["recorded_results"] == opportunities["valid"] == 0
    assert opportunities["subset_dispatched"] == opportunities["subset_recorded_results"] == opportunities["subset_valid"] == 1
    assert report["attempts_today"] == 1  # one real local dispatch, not a full-task comparison
    assert report["attempts_today_scope"] == "actual_local_dispatches_including_subsets"
    assert opportunities["subset_paired_checks"] == opportunities["subset_paired_passed"] == 1
    assert row(rt)["samples"] == row(rt)["checks"] == 0
    assert not row(rt)["eligible_to_serve"]
    assert rt.ai.background_trial.review.report("admin")["pending"]["state"] == "armed"
    assert not rt.ai.background_trial.review.saved()
    assert not private.tags and all(private.id not in c["instructions"] for c in calls)
    saved = rt.ai.background_trial.saved()
    from custom_components.sentient.background_trial import BackgroundTrial
    import json
    assert all(m.id not in json.dumps(saved) for m in memories)
    restored = BackgroundTrial(rt.ai)
    restored.restore(json.loads(json.dumps(saved)))
    restored_report = restored.report()
    assert restored_report["opportunities"] == report["opportunities"]
    restored_row = next(r for r in restored_report["readiness"] if r["job"] == "related words for memories")
    assert restored_row["samples"] == restored_row["checks"] == restored_row["accepted"] == 0
    assert not restored_row["eligible_to_serve"]
    assert restored_report["attempts_today"] == 1
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
    assert rt.ai.describe()["routing_usage"]["today"]["trial_calls"] == 1
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 0
    assert len(calls) == 2



@pytest.mark.parametrize("malformed", ["missing_outside_subset", "duplicate_outside_subset", "invented_id", "bad_words"])
async def test_malformed_full_primary_reference_never_creates_partial_evidence(hass, malformed):
    rt = await ready(hass)
    hass.states.async_remove("ai_task.local")
    register_local(hass, rt)
    memories = await create_records(rt)
    calls = []

    async def service(call):
        data = dict(call.data)
        calls.append(data)
        ids = re.findall(r"^([0-9a-f]+): ", data["instructions"], re.M)
        rows = [f"{mid}: storage" for mid in ids]
        if malformed == "missing_outside_subset":
            rows.pop()
        elif malformed == "duplicate_outside_subset":
            rows.append(rows[-1])
        elif malformed == "invented_id":
            rows.append("deadbeef: cupboard")
        else:
            rows[-1] = f"{ids[-1]}: two words"
        return {"data": {"tags": "\n".join(rows)}}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    await rt.upkeep.async_tag_memories()
    assert len(calls) == 1 and len(calls[0]["instructions"]) > MAX_PROMPT
    assert rt.ai.background_trial.task is None
    report = rt.ai.background_trial.report()
    assert report["opportunities"]["today"]["related words for memories"]["subset_dispatched"] == 0
    assert report["skips"]["invalid_reference"] == 1
    assert row(rt)["samples"] == row(rt)["checks"] == 0


@pytest.mark.parametrize("interruption", [None, "source", "privacy", "voice"])
async def test_deferred_partial_never_becomes_readiness_or_restarts_after_interruption(hass, interruption):
    import asyncio
    rt = await ready(hass)
    hass.states.async_remove("ai_task.local")
    register_local(hass, rt)
    memories = await create_records(rt)
    rt.timeline.add("health", "The room was at 21 degrees.")
    started, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def service(call):
        data = dict(call.data)
        name = data["task_name"]
        calls.append((name, data["entity_id"]))
        if name == "Sentient: background trial daily digest":
            started.set()
            await release.wait()
        if "related words" in name:
            if data["entity_id"] == "ai_task.local":
                answers = {m.id: ("brew" if "kettle" in m.text else "cups" if "Mugs" in m.text
                                   else "boxes" if "Cardboard" in m.text else "sweep") for m in memories}
                return {"data": {key: answers[key.removeprefix("m_")] for key in data["structure"]}}
            ids = re.findall(r"^([0-9a-f]+): ", data["instructions"], re.M)
            return {"data": {"tags": "\n".join(f"{mid}: storage" for mid in ids)}}
        return {"data": "The room was at 21 degrees."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    await rt.upkeep.async_digest()
    await asyncio.wait_for(started.wait(), 2)
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 24
    opportunity = rt.ai.background_trial.report()["opportunities"]["today"]["related words for memories"]
    assert opportunity["subset_deferred"] == 1 and opportunity["deferred"] == opportunity["subset_dispatched"] == 0
    first = rt.ai.background_trial.task
    if interruption == "source":
        rt.memory.update(memories[0].id, "A distinct edited shelf note.")
    elif interruption == "privacy":
        rt.ai.forget_sent()
    elif interruption == "voice":
        hass.states.async_set("assist_satellite.test", "listening")
    release.set()
    await asyncio.gather(first, return_exceptions=True)
    await asyncio.sleep(0)
    if rt.ai.background_trial.task is not None:
        await finish(rt.ai)
    assert len(calls) == (4 if interruption is None else 3)
    assert row(rt)["samples"] == row(rt)["checks"] == 0
    if interruption is None:
        opportunity = rt.ai.background_trial.report()["opportunities"]["today"]["related words for memories"]
        assert opportunity["subset_paired_passed"] == opportunity["subset_dispatched"] == 1
        assert opportunity["dispatched"] == opportunity["valid"] == opportunity["recorded_results"] == 0
    assert not rt.ai._routing_alternative_busy
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0



async def test_partial_candidate_with_outside_source_id_fails_guard_without_credit(hass):
    rt = await ready(hass)
    hass.states.async_remove("ai_task.local")
    register_local(hass, rt)
    memories = await create_records(rt)
    calls = []
    primary_ids = []

    async def service(call):
        data = dict(call.data)
        calls.append(data["entity_id"])
        if data["entity_id"] == "ai_task.main":
            ids = re.findall(r"^([0-9a-f]+): ", data["instructions"], re.M)
            primary_ids.extend(ids)
            return {"data": {"tags": "\n".join(f"{mid}: storage" for mid in ids)}}
        keys = list(data["structure"])
        # A plausible ID from the ordinary response, absent from the
        # local task, is now rejected by the exact keyed shape itself.
        assert f"m_{primary_ids[-1]}" not in keys
        keys[-1] = f"m_{primary_ids[-1]}"
        return {"data": {key: "storage" for key in keys}}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 24
    await finish(rt.ai)
    assert calls == ["ai_task.main", "ai_task.local"]
    opportunity = rt.ai.background_trial.report()["opportunities"]["today"]["related words for memories"]
    assert opportunity["subset_valid"] == opportunity["subset_paired_checks"] == 0
    assert opportunity["subset_paired_passed"] == 0 and opportunity["subset_recorded_results"] == 1
    assert row(rt)["samples"] == row(rt)["checks"] == 0
    assert all(m.tags == ["storage"] for m in memories)  # only the ordinary result applied
    assert not row(rt)["eligible_to_serve"]


async def test_large_record_does_not_block_smaller_exact_local_diagnostic(hass):
    rt = await ready(hass)
    hass.states.async_remove("ai_task.local")
    register_local(hass, rt)
    short = rt.memory.add("Mugs are on the shelf.")
    huge = rt.memory.add("The kettle is beside the toaster. " + "A long shelf placement note. " * 240)
    calls = []

    async def service(call):
        data = dict(call.data)
        calls.append(data)
        if data["entity_id"] == "ai_task.local":
            assert set(data["structure"]) == {f"m_{short.id}"}
            return {"data": {f"m_{short.id}": "cups"}}
        ids = re.findall(r"^([0-9a-f]+): ", data["instructions"], re.M)
        return {"data": {"tags": "\n".join(f"{mid}: {'brew' if mid == huge.id else 'cups'}" for mid in ids)}}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert (await rt.upkeep.async_tag_memories())["tagged"] == 2
    await finish(rt.ai)
    assert [c["entity_id"] for c in calls] == ["ai_task.main", "ai_task.local"]
    assert huge.text in calls[0]["instructions"] and huge.id not in calls[1]["instructions"]
    assert short.text in calls[1]["instructions"]
    opportunity = rt.ai.background_trial.report()["opportunities"]["today"]["related words for memories"]
    assert opportunity["subset_paired_passed"] == 1 and opportunity["dispatched"] == 0
    assert row(rt)["samples"] == row(rt)["checks"] == 0
