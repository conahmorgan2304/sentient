"""One explicitly armed, transient review of real trial output, no serving."""
import asyncio
import json
from unittest.mock import AsyncMock, patch

from tests.test_background_trial import JOB, MATCH, PRIMARY, setup, finish
from tests.test_phase3 import _setup


async def test_next_comparison_review_opt_in_is_private_and_never_served(hass):
    gate, rt = setup(hass)
    review = gate.background_trial.review
    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(return_value=MATCH)) as service:
        gate.background_trial.consider(JOB, PRIMARY)
        await finish(gate)
        assert review.pending is None
        assert review.arm("admin-one")
        assert not review.arm("admin-two")
        gate.background_trial.consider(JOB, PRIMARY)
        await finish(gate)
    assert service.await_count == 2
    item = review.report("admin-one")["pending"]
    assert item["state"] == "ready" and item["prompt"] == JOB["instructions"]
    assert item["reference"] == PRIMARY["data"] and item["candidate"] == MATCH["data"]
    assert review.report("admin-two")["pending"] == {"state": "busy"}
    assert not review.act("admin-two", "accept", item["token"])
    assert "Private sample" not in json.dumps(gate.background_trial.saved())
    assert "Washing" not in json.dumps(gate.background_trial.saved())
    assert review.act("admin-one", "unsure", item["token"])
    assert not review.act("admin-one", "accept", item["token"])
    assert review.pending is None
    assert review.report("admin-one")["jobs"][0]["unsure"] == 1
    assert not gate.background_trial.report()["serving"]
    stored = json.loads(json.dumps(gate.background_trial.saved()))
    gate.background_trial.clear()
    gate.background_trial.restore(stored)
    assert review.report("admin-one")["jobs"][0]["unsure"] == 1
    assert review.pending is None


async def test_expired_or_invalidated_review_never_receives_completed_payload(hass):
    gate, rt = setup(hass)
    review = gate.background_trial.review
    start, release = asyncio.Event(), asyncio.Event()

    async def service(_):
        start.set()
        await release.wait()
        return MATCH

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch.object(gate, "_async_service", AsyncMock(side_effect=service)):
        assert review.arm("admin")
        gate.background_trial.consider(JOB, PRIMARY)
        await asyncio.wait_for(start.wait(), 3)
        review.clear_pending()
        assert review.arm("admin")
        release.set()
        await finish(gate)
    assert review.report("admin")["pending"]["state"] == "armed"
    gate.invalidate_requests()
    assert review.pending is None


async def test_admin_websocket_workflow_is_review_only(hass, hass_ws_client):
    entry = await _setup(hass, ai_task_entity="ai_task.main", ai_routing_enabled=True,
                         ai_routing_alternative="ai_task.local", ai_routing_alternative_cost=0,
                         ai_routing_background_trial=True)
    rt = entry.runtime_data
    ws = await hass_ws_client(hass)
    with patch.object(rt.ai, "_async_service", AsyncMock()) as service:
        await ws.send_json({"id":1, "type":"sentient/ai/background_review", "action":"arm"})
        reply = await ws.receive_json()
        assert reply["success"]
        token = reply["result"]["pending"]["token"]
        await ws.send_json({"id":2, "type":"sentient/ai/background_review", "action":"accept", "token": token})
        assert not (await ws.receive_json())["success"]
        await ws.send_json({"id":3, "type":"sentient/ai/background_review", "action":"cancel", "token": token})
        assert (await ws.receive_json())["result"]["pending"] is None
        rt.speech.guest_mode = True
        await ws.send_json({"id":4, "type":"sentient/ai/background_review", "action":"arm"})
        assert not (await ws.receive_json())["success"]
    service.assert_not_awaited()

def test_review_expiry_clears_payload_even_if_timer_has_not_run(hass):
    gate, _ = setup(hass)
    review = gate.background_trial.review
    assert review.arm("admin")
    token = review.claim()
    review.finish(token, "briefing", "private prompt", {"message": "private reference"},
                  {"message": "private candidate"}, True, None)
    review.pending["expires_at"] = 0
    assert review.report("admin")["pending"] is None
    assert not review.act("admin", "accept", token)
    assert review.timer is None and not review.rows


async def test_guest_switch_clears_pending_comparison_and_cancels_trial(hass):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass, ai_task_entity="ai_task.main", ai_routing_enabled=True,
                         ai_routing_alternative="ai_task.local", ai_routing_alternative_cost=0,
                         ai_routing_background_trial=True)
    rt = entry.runtime_data
    trial = rt.ai.background_trial
    review = trial.review
    assert review.arm("admin")
    token = review.claim()
    review.finish(token, "briefing", "private prompt", {"message": "private reference"},
                  {"message": "private candidate"}, True, None)
    assert review.report("admin")["pending"]["state"] == "ready"
    with patch.object(trial, "cancel") as cancel:
        set_guest_mode(hass, entry, True)
        assert rt.speech.guest_mode
        cancel.assert_called_once()
    assert review.pending is None and review.timer is None
    set_guest_mode(hass, entry, False)
    assert review.report("admin")["pending"] is None
