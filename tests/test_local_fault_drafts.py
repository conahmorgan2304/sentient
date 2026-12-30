"""A real selected provider writes bounded, untried fault suggestions, not repairs."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import SupportsResponse

from custom_components.sentient import background_trial
from custom_components.sentient.background_trial import LOCAL_FAULT_TASK
from tests.test_writeups import ANSWER, _house, _row

PRIMARY = "ai_task.usual"
LOCAL = "ai_task.local"
HINT = "{reasoning effort: low}"


async def _ready(hass, **extra):
    options = {"ai_task_entity": PRIMARY, "ai_routing_enabled": True,
               "ai_routing_alternative": LOCAL, "ai_routing_alternative_cost": 0,
               "ai_routing_primary_cost": 0.01, "ai_routing_local_fault_drafts": True,
               "ai_routing_low_thinking_entity": LOCAL, "ai_routing_low_thinking_hint": HINT, **extra}
    hass.states.async_set(PRIMARY, "idle")
    hass.states.async_set(LOCAL, "idle")
    return await _house(hass, [_row("mark private-name off", "private-reply", "claimed_done",
                                    "private-error", ["sentient_lists"])], **options)


@pytest.mark.parametrize("extra", [{}, {"ai_routing_local_fault_drafts": False}, {"ai_routing_enabled": False}])
async def test_real_writeup_route_and_explicit_opt_in(hass, extra):
    rt = await _ready(hass, **extra)
    # Some AI Task entities naturally have the state 'unknown'; the service
    # itself is authoritative. Exercise the real Home Assistant dispatch.
    hass.states.async_set(LOCAL, "unknown")
    calls = []

    async def service(call):
        calls.append(dict(call.data))
        return {"data": ANSWER}

    hass.services.async_register("ai_task", "generate_data", service, supports_response=SupportsResponse.ONLY)
    assert await rt.writeups.async_look()
    assert len(calls) == 1 and await rt.writeups.async_look() is None
    job = calls[0]
    assert "private-" not in str(job)
    assert "Code, llm_api.py" in job["instructions"]
    assert "Answer with only a JSON object" in job["instructions"]
    item = rt.writeups.listing()[0]
    if extra:
        assert job["entity_id"] == PRIMARY and HINT not in job["instructions"]
        assert not item.get("local_draft") and item["sure"] == "high"
    else:
        assert job["entity_id"] == LOCAL and job["task_name"] == LOCAL_FAULT_TASK
        assert HINT in job["instructions"] and item["local_draft"] and item["sure"] == "low"
        assert "Local AI draft" in item["title"] and "Local AI draft" in item["text"]
        assert rt.ai.service_attempts == 1 and rt.ai.counts["fault write-up"] == 1
        usage = rt.ai.describe()["routing_usage"]["today"]
        assert usage["fault_draft_calls"] == usage["fault_draft_accepted"] == usage["fault_draft"] == usage["replaced"] == 1
        assert usage["zero_estimate_replacements"] == 1
        assert not rt.ai._observed_by_entity and not rt.ai.background_trial.report()["enabled"]
        assert rt.ai.sent[0]["to"] == LOCAL and rt.ai.sent[0]["feature"] == "local fault draft"
        # Drafts are not applied or promoted as quality evidence. Turning off
        # this route keeps existing reports, turning off write-ups clears them.
        rt.writeups.options = {**rt.writeups.options, "ai_routing_local_fault_drafts": False}
        rt.writeups.configure()
        assert rt.writeups.listing()[0]["local_draft"]
        rt.writeups.options = {**rt.writeups.options, "write_ups": False}
        rt.writeups.configure()
        assert not rt.writeups.listing()
    assert not rt.ai._routing_alternative_busy


@pytest.mark.parametrize("candidate", [
    {"data": {"where": "llm_api.py"}},
    {"data": {**ANSWER, "where": "reliability.py"}},
    {"data": {**ANSWER, "fix": "if this is not valid then return"}},
    {"data": {**ANSWER, "sure": "definitely"}},
    {"data": {**ANSWER, "cause": " "}},
    RuntimeError("Connection lost"),
])
async def test_invalid_local_draft_uses_ordinary_provider_without_local_control(hass, candidate):
    rt = await _ready(hass)
    with patch.object(rt.ai, "_async_service", AsyncMock(side_effect=[candidate, {"data": ANSWER}])) as service:
        assert await rt.writeups.async_look()
    local, ordinary = [c.args[0] for c in service.await_args_list]
    assert local["entity_id"] == LOCAL and ordinary["entity_id"] == PRIMARY
    assert HINT in local["instructions"] and HINT not in ordinary["instructions"]
    assert not rt.writeups.listing()[0].get("local_draft")
    assert rt.ai.service_attempts == 2 and rt.ai.counts["fault write-up"] == 1
    usage = rt.ai.describe()["routing_usage"]["today"]
    assert usage["fault_draft_calls"] == 1 and usage["fault_draft_accepted"] == usage["replaced"] == 0
    assert not rt.ai.failing and rt.ai.background_trial.recovery_until > 0


@pytest.mark.parametrize("cause", ["voice", "camera", "busy", "budget", "guest"])
async def test_ineligible_context_does_no_provider_work(hass, cause):
    rt = await _ready(hass, daily_ai_limit=1)
    if cause == "voice":
        hass.states.async_set("assist_satellite.kitchen", "listening")
    if cause == "busy":
        rt.ai._routing_alternative_busy = True
    if cause == "budget":
        assert rt.ai.spend("another job")
    if cause == "guest":
        rt.speech.guest_mode = True
    with patch.object(background_trial, "resources_ready", return_value=cause != "camera"), \
            patch.object(rt.ai, "_async_service", AsyncMock()) as service:
        assert await rt.writeups.async_look() is None
    service.assert_not_awaited()
    assert not rt.writeups.items


@pytest.mark.parametrize("cause", ["voice", "guest", "forget", "provider_settings", "camera"])
async def test_context_changes_cancel_or_discard_running_job_and_do_not_fall_back(hass, cause):
    rt = await _ready(hass)
    started, stopped = asyncio.Event(), asyncio.Event()
    headroom = True

    async def service(data):
        started.set()
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    with patch.object(background_trial, "resources_ready", side_effect=lambda *_: headroom), \
            patch.object(background_trial, "RESOURCE_POLL_SECONDS", 0.001), \
            patch.object(rt.ai, "_async_service", AsyncMock(side_effect=service)) as generate:
        task = asyncio.create_task(rt.writeups.async_look())
        await asyncio.wait_for(started.wait(), 3)
        assert rt.ai._routing_alternative_busy
        if cause == "voice":
            hass.states.async_set("assist_satellite.kitchen", "listening")
        elif cause == "guest":
            rt.speech.guest_mode = True
            rt.speech._guest_generation = getattr(rt.speech, "_guest_generation", 0) + 1
        elif cause == "forget":
            rt.writeups.clear()
        elif cause == "provider_settings":
            rt.ai.invalidate_requests()
        else:
            headroom = False
        assert await asyncio.wait_for(task, 3) is None
        assert stopped.is_set()
        generate.assert_awaited_once()
    assert not rt.writeups.items and not rt.ai._routing_alternative_busy
    assert rt.ai.background_trial.recovery_until > 0
    assert not rt.ai.failing


async def test_stall_watchdog_is_not_foreground_timeout_and_fallback_is_counted(hass):
    rt = await _ready(hass)

    async def service(job):
        if job["entity_id"] == LOCAL:
            await asyncio.Future()
        return {"data": ANSWER}

    assert background_trial.NO_RESULT_WATCHDOG_SECONDS == 600
    with patch.object(background_trial, "NO_RESULT_WATCHDOG_SECONDS", 0.001), \
            patch.object(rt.ai, "_async_service", AsyncMock(side_effect=service)) as generate:
        assert await rt.writeups.async_look()
    assert [c.args[0]["entity_id"] for c in generate.await_args_list] == [LOCAL, PRIMARY]
    assert rt.ai.service_attempts == 2 and not rt.ai.failing
    assert not rt.ai._routing_alternative_busy and rt.ai.background_trial.recovery_until > 0


@pytest.mark.parametrize("cost", [False, "0", 0.1])
async def test_unconfirmed_alternative_is_not_selected(hass, cost):
    rt = await _ready(hass, ai_routing_alternative_cost=cost)
    with patch.object(rt.ai, "_async_service", AsyncMock(return_value={"data": ANSWER})) as service:
        assert await rt.writeups.async_look()
    assert service.await_count == 1 and service.await_args.args[0]["entity_id"] == PRIMARY
    assert not rt.writeups.listing()[0].get("local_draft")


async def test_typed_conversation_cancels_real_fault_draft_without_cloud_retry(hass):
    from tests.test_voice_sessions_control import agent, request, response

    rt = await _ready(hass)
    obj, agent_rt = agent(hass, rt.ai.options)
    agent_rt.ai = rt.ai
    started = asyncio.Event()

    async def service(data):
        assert data["entity_id"] == LOCAL
        started.set()
        await asyncio.Future()

    async def process(user_input):
        assert rt.ai._voice_active()
        return response("Ready")

    with patch.object(rt.ai, "_async_service", AsyncMock(side_effect=service)) as call, \
            patch.object(obj, "_process_streaming_aware", side_effect=process):
        draft = asyncio.create_task(rt.writeups.async_look())
        await asyncio.wait_for(started.wait(), 2)
        await obj.async_process(request("What is happening?"))
        assert await asyncio.wait_for(draft, 2) is None
        call.assert_awaited_once()
    assert not rt.writeups.items
    assert not rt.ai._voice_active() and not rt.ai._routing_alternative_busy
    assert rt.ai.background_trial.recovery_until > 0
