"""A successful exact completion during collection can make a queued repeat redundant."""
import asyncio
from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.core import SupportsResponse
from tests.test_notice import _setup, _settle


@pytest.mark.parametrize("mode", ["repeat", "disabled", "different", "mixed", "held", "failed", "vague", "changed_setting", "new_generation"])
async def test_notice_repeat_rechecked_after_successful_pending_delivery(hass, freezer, mode):
    entry = await _setup(hass, grouped_noticing=True, chattiness="very_chatty",
                         remark_repeat_hours=0 if mode == "disabled" else 3)
    rt = entry.runtime_data
    calls, delivered = [], []
    first_started, release = asyncio.Event(), asyncio.Event()

    async def generate(call):
        if call.data["task_name"] != "Sentient: worth saying?":
            return {"data": {}}
        calls.append(call.data)
        if len(calls) == 1:
            first_started.set()
            await release.wait()
            return {"data": {"speak": True, "message": "Something happened." if mode == "vague"
                              else "The washing machine has finished.", "question": False}}
        if mode == "mixed":
            # Different actual safety-relevant topic remains eligible.
            import re
            topics = dict(re.findall(r"^Topic ([a-f0-9]+-\d+):\n((?:- [^\n]+\n?)+)",
                                      call.data["instructions"], re.M))
            return {"data": {"speak": True, "message": "The back door is open.", "question": False,
                              "topic_id": next(k for k, v in topics.items() if "Back door" in v)}}
        return {"data": {"speak": True, "message": "The machine has completed its cycle.", "question": False}}

    async def announce(call):
        delivered.append(call.data)
        if mode == "failed" and len(delivered) == 1:
            from homeassistant.exceptions import HomeAssistantError
            raise HomeAssistantError("Mock speaker failed before acceptance")

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("assist_satellite", "announce", announce)
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await asyncio.wait_for(first_started.wait(), 2)
    # A new running state arrives just inside the collector's existing 30s gap.
    freezer.tick(timedelta(seconds=1))
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    await asyncio.sleep(0)
    freezer.tick(timedelta(seconds=10))
    # This arrives before the first AI request has finished, then waits 20s.
    hass.states.async_set("sensor.washer", "complete" if mode == "different" else "finished",
                          {"friendly_name": "Washing machine"})
    if mode == "mixed":
        hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await asyncio.sleep(0)
    assert len(rt.noticer._pending) == (2 if mode == "mixed" else 1)
    if mode == "held":
        rt.speech.hold(5)  # held after the first model result, before delivery; expired by next batch
    release.set()
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert bool(delivered) is (mode != "held")
    if mode in ("held", "failed"):
        assert not rt.noticer._literal_completed
    if mode == "changed_setting":
        rt.noticer.options["remark_repeat_hours"] = 0
    elif mode == "new_generation":
        rt.ai.invalidate_requests()
    await _settle(hass, freezer)
    if mode in ("held", "failed"):
        # Ordinary case memory may reuse the previous wording; it must still
        # reach the normal delivery path because no first speech was accepted.
        assert rt.noticer.decisions[0]["result"] == "spoken", rt.noticer.decisions[0]
        assert len(delivered) == (1 if mode == "held" else 2) and len(calls) in (1, 2)
    else:
        assert len(calls) == (1 if mode == "repeat" else 2)
    if mode == "repeat":
        assert rt.noticer.decisions[0]["result"] == "skipped: another remark has already said this"
        assert len(delivered) == 1
        # Explicit automation/user notices never inherit the queued-event
        # dedupe receipt, even if they concern this same sensor.
        await rt.noticer.async_notice("Please report a separate appliance update.", entity_id="sensor.washer")
        assert len(calls) == 2
