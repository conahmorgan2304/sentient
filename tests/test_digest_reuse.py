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


@pytest.mark.parametrize("failure", ["empty", "error", "timeout"])
async def test_failed_local_route_recovery_does_not_retry_same_job_as_trial(hass, failure):
    from tests.test_background_trial import finish

    rt = await ready(hass)
    rt.options["ai_routing_max_p95_ms"] = 500
    rt.timeline.add("health", "A device was unavailable.")
    for entity in ("ai_task.cloud", "ai_task.local"):
        for _ in range(20):
            rt.ai._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, True, 100)
    calls = []

    async def service(call):
        calls.append((call.data["task_name"], call.data["entity_id"]))
        if len(calls) == 1:
            if failure == "error":
                raise HomeAssistantError("Connection lost")
            if failure == "timeout":
                await asyncio.sleep(10)
            return {"data": ""}
        return {"data": "A device was unavailable."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    from contextlib import nullcontext

    # p95 is an admission criterion, not a deadline. Simulate the actual
    # no-result watchdog without waiting its full production duration.
    with (patch("custom_components.sentient.background_trial.NO_RESULT_WATCHDOG_SECONDS", 0.05)
          if failure == "timeout" else nullcontext()):
        result = await rt.upkeep.async_digest(owner="same-user")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert result["digest"] == "A device was unavailable."
    assert calls == [("Sentient: daily digest", "ai_task.local"), ("Sentient: daily digest", "ai_task.cloud")]
    assert rt.ai.service_attempts == 2 and rt.ai.counts["upkeep"] == 1
    assert rt.ai.background_trial.skips["alternative_already_attempted"] == 1
    assert rt.ai.background_trial.report()["attempts_today"] == 0
    assert not rt.ai.background_trial.report()["jobs"]
    usage = rt.ai.describe()["routing_usage"]["today"]
    assert usage["routed_fallbacks"] == 1 and usage["trial_calls"] == usage["replaced"] == 0

    # A later distinct ordinary cloud job, where routing didn't try the
    # alternative, still supplies a real learn-only comparison.
    for _ in range(12):
        rt.ai._record_outcome({"entity_id": "ai_task.local", "task_name": "Sentient: daily digest"}, False, 100)
    rt.timeline.add("health", "Another device was unavailable.")
    recovery = rt.ai.background_trial.recovery_until
    assert bool(recovery) == (failure == "timeout")
    # The model's HA request was interrupted only in the timeout case.
    # A distinct trial remains eligible after that bounded recovery period.
    with patch("custom_components.sentient.background_trial.monotonic", return_value=recovery + 1) if recovery else nullcontext():
        await rt.upkeep.async_digest(owner="same-user")
        await finish(rt.ai)
    assert calls[-2:] == [("Sentient: daily digest", "ai_task.cloud"),
                          ("Sentient: background trial daily digest", "ai_task.local")]
    assert rt.ai.background_trial.report()["attempts_today"] == 1 and row(rt)["samples"] == 1


@pytest.mark.parametrize("interruption", ["timeout", "cancel"])
async def test_interrupted_local_route_shares_recovery_before_another_local_runner(
        hass, interruption):
    rt = await ready(hass)
    rt.options["ai_routing_max_p95_ms"] = 500 if interruption == "timeout" else 30000
    rt.timeline.add("health", "The first device was unavailable.")
    # One failure cannot disqualify an otherwise well-measured provider.
    for entity in ("ai_task.cloud", "ai_task.local"):
        for _ in range(100):
            rt.ai._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, True, 100)
    release, entered = asyncio.Event(), asyncio.Event()
    remote = None
    calls = []

    async def service(call):
        nonlocal remote
        entity = call.data["entity_id"]
        calls.append(entity)
        if entity == "ai_task.local":
            if remote is None:
                # An external provider can continue computing after HA stops
                # waiting. Shield represents that separate runner.
                remote = asyncio.create_task(release.wait())
                entered.set()
                await asyncio.shield(remote)
            else:
                assert remote.done(), "must not start another local job while the cancelled runner may still be working"
        return {"data": "A device was unavailable."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)

    async def run_first():
        from contextlib import nullcontext

        # Exercise the real stall watchdog rather than letting CI wait for
        # the production ten-minute safety boundary.
        with (patch("custom_components.sentient.background_trial.NO_RESULT_WATCHDOG_SECONDS", 0.05)
              if interruption == "timeout" else nullcontext()):
            return await rt.upkeep.async_digest(owner="same-user")

    first = asyncio.create_task(run_first())
    try:
        await asyncio.wait_for(entered.wait(), 2)
        if interruption == "cancel":
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert calls == ["ai_task.local"]
        else:
            await first
            assert calls == ["ai_task.local", "ai_task.cloud"]
        assert remote and not remote.done()
        recovery = rt.ai.background_trial.recovery_until
        assert recovery > 0 and not rt.ai._routing_alternative_busy
        rt.timeline.add("health", "Another device was unavailable.")
        await rt.upkeep.async_digest(owner="same-user")
        await hass.async_block_till_done()
        assert calls == (["ai_task.local", "ai_task.cloud"] if interruption == "cancel"
                         else ["ai_task.local", "ai_task.cloud", "ai_task.cloud"])
        assert not rt.ai.background_trial.report()["jobs"]
        assert rt.ai.background_trial.skips.get("provider_recovery") == 1

        release.set()
        await remote
        rt.timeline.add("health", "A third device was unavailable.")
        with patch("custom_components.sentient.ai.monotonic", return_value=recovery + 1), \
                patch("custom_components.sentient.background_trial.monotonic", return_value=recovery + 1):
            await rt.upkeep.async_digest(owner="same-user")
        assert calls[-1] == "ai_task.local"  # measured routing becomes eligible again
    finally:
        release.set()
        if remote is not None:
            await remote
        if not first.done():
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)

async def test_background_digest_can_take_longer_than_admission_p95_without_cloud_retry(hass):
    rt = await ready(hass)
    rt.options["ai_routing_max_p95_ms"] = 500
    rt.timeline.add("health", "A device was unavailable.")
    for entity in ("ai_task.cloud", "ai_task.local"):
        for _ in range(20):
            rt.ai._record_outcome({"entity_id": entity, "task_name": "Sentient routing calibration"}, True, 100)
    calls = []

    async def service(call):
        calls.append(call.data["entity_id"])
        await asyncio.sleep(0.6)  # exceeds p95, but returns before the actual watchdog
        return {"data": "A device was unavailable."}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    with patch("custom_components.sentient.background_trial.NO_RESULT_WATCHDOG_SECONDS", 2.0):
        result = await rt.upkeep.async_digest(owner="same-user")
    assert result["digest"] == "A device was unavailable."
    assert calls == ["ai_task.local"]
    assert rt.ai.describe()["routing_usage"]["today"]["routed_fallbacks"] == 0
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 1
    assert not rt.ai.background_trial.recovery_until


@pytest.fixture(autouse=True)
def routable_long_jobs(monkeypatch):
    """These tests exercise the routing machinery with the briefing and digest, which stay on the usual AI."""
    from custom_components.sentient import model_routing

    monkeypatch.setattr(model_routing, "USUAL_ONLY", frozenset())
