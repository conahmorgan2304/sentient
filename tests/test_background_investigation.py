"""Exercise bounded, durable investigations through the existing Tasks inbox."""
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import EVENT_CALL_SERVICE
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import investigation, room_heating_history
from tests.test_reliability import _setup
from tests.test_room_heating_history import configure, register

OPTIONS = {"task_inbox": True, "background_investigations": True, "unified_evidence": True, "evidence_investigation": True}


async def _call(ws, i, operation, **fields):
    await ws.send_json({"id": i, "type": "sentient/tasks/inbox", "operation": operation, **fields})
    msg = await ws.receive_json()
    assert msg["success"], msg
    return msg["result"]


@pytest.mark.parametrize("partial", [False, True])
async def test_availability_restart_cancel_resume_and_once_only_completion(
    recorder_mock, hass, hass_ws_client, hass_admin_user, freezer, partial,
):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **OPTIONS)
    rt = entry.runtime_data
    living, _ = configure(hass, rt)
    entity = "sensor.test_meter"
    register(hass, living, entity, "sensor")
    hass.states.async_set(entity, "12", {"friendly_name": "Test meter"})
    start = dt_util.utcnow()
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")

    async def connect():
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    ws = await connect()
    req = {"question": "availability", "subject": "Test meter", "hours": 1}
    queued = await _call(ws, 1, "background", **req)
    job = queued["receipts"][0]
    assert queued["background_investigations"] and job["checkpoint"] == 0
    assert "binding" not in job and "owner" not in job
    assert len((await _call(ws, 2, "background", **req))["receipts"]) == 1
    freezer.move_to(start + timedelta(minutes=30, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    ws = await connect()
    assert (await _call(ws, 1, "list"))["receipts"][0]["checkpoint"] == 1
    # Reload a durably saved pending checkpoint using the normal integration lifecycle.
    await hass.config_entries.async_reload(entry.entry_id)
    rt = entry.runtime_data
    ready = (await _call(ws, 2, "list"))["receipts"][0]
    assert ready["status"] == "cancelled" and ready["checkpoint"] == 1
    assert (await _call(ws, 3, "resume", receipt_id=job["id"]))["receipts"][0]["status"] == "pending"
    freezer.move_to(start + timedelta(minutes=42))
    hass.states.async_set(entity, "unavailable", {"friendly_name": "Test meter"})
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(hours=1, seconds=1))
    calls = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    original_read = room_heating_history._read

    async def read(*args):
        result = await original_read(*args)
        return replace(result, issue="Part of the requested window is missing.") if partial else result

    with patch.object(room_heating_history, "_read", read):
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    ws = await connect()
    finished = (await _call(ws, 1, "list"))["receipts"]
    assert len(finished) == 1 and finished[0]["status"] == ("incomplete" if partial else "finished")
    assert ("could not be verified" in finished[0]["summary"]) == partial
    assert "1 unavailable reports" in finished[0]["summary"]
    assert finished[0]["checkpoint"] == 2 and not calls
    assert (await _call(ws, 2, "list"))["receipts"] == finished
    unsubscribe()


async def test_energy_task_keeps_aggregate_evidence_and_never_exports_device_details(hass, hass_ws_client):
    await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    result = investigation.Finding("Grid imports were high.", (investigation.Source(
        "Grid import", "available", "Three comparable days."),), ("private device details",), "Reason unknown.")
    with patch.object(investigation, "async_investigate", AsyncMock(return_value=result)) as collect:
        await _call(ws, 1, "background", question="electricity")
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        jobs = (await _call(ws, 2, "list"))["receipts"]
    assert jobs[0]["status"] == "finished" and jobs[0]["summary"] == "Grid imports were high. Three comparable days. Reason unknown."
    collect.assert_awaited_once()
