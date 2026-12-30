"""Exact retained digest receipts prevent duplicate paid requests, not fresh work."""
import asyncio
from unittest.mock import patch

import pytest
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from tests.test_digest_trial import ready, row
from tests.test_brain import _setup


async def install_service(hass, calls, down=None):
    async def service(call):
        calls.append(dict(call.data))
        if down and call.data.get("entity_id") in down:
            raise HomeAssistantError("Connection lost")
        return {"data": "A device was unavailable."}
    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)


async def test_exact_digest_repeat_uses_retained_result_no_second_call_or_budget(hass):
    entry = await _setup(hass, ai_task_entity="ai_task.cloud", daily_ai_limit=1)
    rt = entry.runtime_data
    hass.states.async_set("ai_task.cloud", "idle")
    rt.timeline.add("health", "A device was unavailable.")
    calls = []
    await install_service(hass, calls)
    first = await rt.upkeep.async_digest(owner="same-user")
    assert rt.ai.used == 1 and rt.ai.service_attempts == 1
    # Cache hit remains possible even after the one-call daily budget.
    assert await rt.upkeep.async_digest(owner="same-user") == first
    assert len(calls) == rt.ai.used == rt.ai.service_attempts == 1
    assert len(rt.timeline.since(1, ["digest"], 5)) == 1
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0
    assert "A device was unavailable" not in str(rt.upkeep._digest_receipt)


@pytest.mark.parametrize("change", ["source", "record", "owner", "hours", "language", "provider", "unavailable", "privacy", "guest_cycle", "expiry"])
async def test_digest_receipt_invalidated_by_source_record_owner_settings_provider_or_age(hass, change):
    rt = await ready(hass, trial=False)
    source = rt.timeline.add("health", "A device was unavailable.")
    calls = []
    await install_service(hass, calls)
    await rt.upkeep.async_digest(owner="same-user")
    assert rt.upkeep._digest_receipt is not None
    owner, hours = "same-user", 24
    clock = rt.upkeep._digest_receipt["until"] - 1
    if change == "source":
        source["text"] = "The device has recovered."
    elif change == "record":
        rt.timeline.since(1, ["digest"], 1)[0]["text"] = "The digest was corrected."
    elif change == "owner":
        owner = "another-user"
    elif change == "hours":
        hours = 12
    elif change == "language":
        hass.config.language = "it"
        rt.options["automatic_language"] = True
    elif change == "provider":
        hass.states.async_set("ai_task.other", "idle")
        rt.options["ai_task_entity"] = "ai_task.other"
    elif change == "unavailable":
        hass.states.async_set("ai_task.cloud", "unavailable")
    elif change == "privacy":
        rt.speech._privacy_generation += 1
    elif change == "guest_cycle":
        from custom_components.sentient.switch import set_guest_mode
        entry = hass.config_entries.async_entries("sentient")[0]
        set_guest_mode(hass, entry, True)
        set_guest_mode(hass, entry, False)
    elif change == "expiry":
        clock += 2
    with patch("custom_components.sentient.upkeep.monotonic", return_value=clock):
        await rt.upkeep.async_digest(hours, owner=owner)
    assert len(calls) == 2 and rt.ai.service_attempts == 2
    assert len(rt.timeline.since(1, ["digest"], 5)) == 2
    if change == "provider":
        assert calls[-1]["entity_id"] == "ai_task.other"


async def test_concurrent_exact_digest_requests_share_one_actual_dispatch(hass):
    rt = await ready(hass, trial=False)
    rt.timeline.add("health", "A device was unavailable.")
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def service(call):
        calls.append(dict(call.data))
        entered.set()
        await release.wait()
        return {"data": "A device was unavailable."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    one = asyncio.create_task(rt.upkeep.async_digest(owner="same-user"))
    await asyncio.wait_for(entered.wait(), 2)
    two = asyncio.create_task(rt.upkeep.async_digest(owner="same-user"))
    await asyncio.sleep(0)
    assert len(calls) == 1
    release.set()
    assert await one == await two
    assert len(calls) == rt.ai.service_attempts == 1
    assert len(rt.timeline.since(1, ["digest"], 5)) == 1


async def test_digest_backup_or_retry_result_cannot_be_cached_for_ordinary_provider(hass):
    entry = await _setup(hass, ai_task_entity="ai_task.cloud", backup_ai_task="ai_task.local")
    rt = entry.runtime_data
    hass.states.async_set("ai_task.cloud", "idle")
    hass.states.async_set("ai_task.local", "idle")
    rt.timeline.add("health", "A device was unavailable.")
    calls, down = [], {"ai_task.cloud"}
    await install_service(hass, calls, down)
    await rt.upkeep.async_digest(owner="same-user")
    assert [c["entity_id"] for c in calls] == ["ai_task.cloud", "ai_task.local"]
    assert rt.upkeep._digest_receipt is None
    down.clear()
    await rt.upkeep.async_digest(owner="same-user")
    assert calls[-1]["entity_id"] == "ai_task.cloud" and len(calls) == 3


async def test_exact_digest_repeat_does_not_start_a_second_learn_only_comparison(hass):
    from tests.test_background_trial import finish
    rt = await ready(hass)
    rt.timeline.add("health", "A device was unavailable.")
    calls = []
    await install_service(hass, calls)
    first = await rt.upkeep.async_digest(owner="same-user")
    await finish(rt.ai)
    assert [c["entity_id"] for c in calls] == ["ai_task.cloud", "ai_task.local"]
    assert row(rt)["samples"] == 1
    assert await rt.upkeep.async_digest(owner="same-user") == first
    assert len(calls) == 2 and row(rt)["samples"] == 1
    assert rt.ai.describe()["routing_usage"]["today"]["trial_calls"] == 1


async def test_exact_digest_reuse_requires_current_routing_choice_not_previous_provider(hass):
    rt = await ready(hass, trial=False)
    rt.timeline.add("health", "A device was unavailable.")
    calls = []
    await install_service(hass, calls)
    await rt.upkeep.async_digest(owner="same-user")
    assert [c["entity_id"] for c in calls] == ["ai_task.cloud"]
    for entity in ("ai_task.cloud", "ai_task.local"):
        for _ in range(20):
            rt.ai._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, True, 100)
    # New, measured routing eligibility changes the provider even though
    # source, settings and caller have not changed. Do not reuse old cloud prose.
    await rt.upkeep.async_digest(owner="same-user")
    assert [c["entity_id"] for c in calls] == ["ai_task.cloud", "ai_task.local"]
    replaced = rt.ai.describe()["routing_usage"]["today"]["replaced"]
    assert replaced == 1
    await rt.upkeep.async_digest(owner="same-user")
    assert len(calls) == 2 and rt.ai.service_attempts == 2
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == replaced
