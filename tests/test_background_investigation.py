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


@pytest.mark.parametrize("missing", [False, True])
async def test_electricity_waits_for_fixed_post_request_window_through_midnight(
    hass, hass_ws_client, hass_admin_user, freezer, missing,
):
    freezer.move_to("2026-12-16T22:40:00Z")
    await _setup(hass, **OPTIONS)
    start = dt_util.parse_datetime("2026-12-16T23:00:00Z")
    hour = timedelta(hours=1)
    end = start + 3 * hour
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")

    async def connect():
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    grid = "sensor.grid_import"
    rows = [{"start": (start - day * timedelta(days=1) + offset * hour).timestamp(),
             "change": 2 if day == 0 else 1}
            for day in range(4) for offset in range(3)
            if not (missing and day == 0 and offset == 1)]
    rows.extend({"start": at.timestamp(), "change": 99} for at in (start - hour, end))
    prefs = {"energy_sources": [{"type": "grid", "flow_from": [{"stat_energy_from": grid}]}]}

    with (patch.object(investigation.energy, "enabled", return_value=True),
          patch.object(investigation.energy, "_prefs", AsyncMock(return_value=prefs)),
          patch.object(investigation, "_meters_allowed", side_effect=lambda hass, ids, readable: set(ids)),
          patch.object(investigation, "_energy_rows", AsyncMock(return_value={grid: rows})) as collect):
        ws = await connect()
        job = (await _call(ws, 1, "background", question="electricity", hours=3))["receipts"][0]
        assert dt_util.parse_datetime(job["window_start"]) == start
        assert dt_util.parse_datetime(job["window_end"]) == end
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        collect.assert_not_awaited()
        if missing:
            entry = hass.config_entries.async_entries("sentient")[0]
            await hass.config_entries.async_reload(entry.entry_id)
            interrupted = (await _call(ws, 2, "list"))["receipts"][0]
            assert interrupted["status"] == "cancelled" and interrupted["window_start"] == job["window_start"]
            resumed = (await _call(ws, 3, "resume", receipt_id=job["id"]))["receipts"][0]
            assert resumed["status"] == "pending" and resumed["window_end"] == job["window_end"]

        freezer.move_to(end + timedelta(minutes=4))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        collect.assert_not_awaited()

        freezer.move_to(end + timedelta(minutes=5, seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        ws = await connect()
        first = (await _call(ws, 1, "list"))["receipts"][0]
        collect.assert_awaited_once()
        assert collect.await_args.args[2] == start - timedelta(days=investigation.energy.DAYS)
        assert collect.await_args.args[3] == end
        if missing:
            assert first["status"] == "pending" and first["checkpoint"] == 1
            freezer.move_to(end + timedelta(minutes=10, seconds=1))
            async_fire_time_changed(hass)
            await hass.async_block_till_done(wait_background_tasks=True)
            ws = await connect()
            final = (await _call(ws, 1, "list"))["receipts"][0]
            assert final["status"] == "incomplete"
            assert collect.await_count == 2 and collect.await_args.args[3] == end
            assert final["window_start"] == first["window_start"]
        else:
            assert first["status"] == "finished"
            assert "6.00 kWh" in first["summary"] and "3.00 kWh" in first["summary"]
            assert "same UTC hours" in first["summary"] and "99" not in first["summary"]


async def test_past_device_investigation_fixed_window_and_private_correlated_records(
    recorder_mock, hass, hass_ws_client, hass_admin_user, freezer,
):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, **OPTIONS)
    rt = entry.runtime_data
    living, _ = configure(hass, rt)
    entity = "sensor.test_meter"
    register(hass, living, entity, "sensor")
    hass.states.async_set(entity, "12", {"friendly_name": "Test meter"})
    freezer.tick(1800)
    hass.states.async_set(entity, "unavailable", {"friendly_name": "Test meter"})
    await async_wait_recording_done(hass)
    freezer.tick(600)
    rt.timeline.add("health", "PRIVATE actor detail", entity_id=entity, decision={"kind": "request_evidence"})
    rt.timeline.add("health", "Other device", entity_id="sensor.other", decision={"kind": "request_evidence"})
    freezer.tick(1)
    now = dt_util.utcnow()
    stamp = (now - timedelta(minutes=10)).timestamp()
    ledger_row = {"entity": entity, "ts": stamp, "old": "12", "new": "unavailable", "cause": "person",
                  "who": "PRIVATE actor detail"}
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    with patch.object(investigation.scoped_history, "ledger_rows", AsyncMock(return_value=[ledger_row, ledger_row,
                      {**ledger_row, "entity": "sensor.other"}])) as ledger:
        job = (await _call(ws, 1, "background", question="availability_history", subject="Test meter", hours=1))["receipts"][0]
        assert dt_util.parse_datetime(job["window_start"]) == now - timedelta(hours=1)
        assert dt_util.parse_datetime(job["window_end"]) == now
        # Window is the hour before the click, not the next hour.
        freezer.tick(1)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        finished = (await _call(ws, 2, "list"))["receipts"][0]
        assert finished["status"] in ("finished", "incomplete"), finished
        assert "1 attributed change timestamps" in finished["summary"]
        # Only the exact device is included; no raw actor or request details.
        assert "1 unconfirmed request timestamps" in finished["summary"]
        assert "PRIVATE" not in finished["summary"]
        assert finished["timeline_context_available"] is True and "timeline_anchor" not in finished
        assert ledger.await_args.args[1:] == (entity, (now - timedelta(hours=1)).timestamp(), now.timestamp())
    # Simulate a retained source surviving shutdown: Timeline uses delayed
    # writes, independently of the synchronously persisted task receipt.
    from custom_components.sentient.storage import async_flush_pending

    await async_flush_pending([rt.timeline._store])
    await hass.config_entries.async_reload(entry.entry_id)
    stored = (await _call(ws, 3, "list"))["receipts"][0]
    assert stored["id"] == job["id"] and stored["summary"] == finished["summary"]
    assert stored["timeline_context_available"] is True

    request = {"type": "sentient/timeline/context", "receipt_id": job["id"]}
    await ws.send_json({"id": 4, **request})
    replay = await ws.receive_json()
    assert replay["success"], replay
    assert [row["text"] for row in replay["result"]["items"] if row.get("anchor")] == ["PRIVATE actor detail"]
    assert any(row["text"] == "Other device" and not row.get("anchor") for row in replay["result"]["items"])
    assert "digest" not in str(replay["result"])

    # Another administrator still cannot use the owner's private receipt.
    from homeassistant.auth.const import GROUP_ID_ADMIN
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    other = await hass.auth.async_create_user("Other admin", group_ids=[GROUP_ID_ADMIN])
    other_token = await hass.auth.async_create_refresh_token(other, "http://example.com")
    other_ws = await hass_ws_client(hass, hass.auth.async_create_access_token(other_token))
    await other_ws.send_json({"id": 1, **request})
    assert not (await other_ws.receive_json())["success"]
    rt = entry.runtime_data
    rt.speech.guest_mode = True
    await ws.send_json({"id": 5, **request})
    assert not (await ws.receive_json())["success"]
    rt.speech.guest_mode = False
    async_expose_entity(hass, "conversation", entity, False)
    await ws.send_json({"id": 6, **request})
    assert not (await ws.receive_json())["success"]
    async_expose_entity(hass, "conversation", entity, True)
    selected = next(row for row in rt.timeline.items if row.get("entity_id") == entity and row.get("decision", {}).get("kind") == "request_evidence")
    selected["text"] = "Replacement at the same timestamp"
    assert "timeline_context_available" not in (await _call(ws, 7, "list"))["receipts"][0]
    await ws.send_json({"id": 8, **request})
    assert not (await ws.receive_json())["success"]
    # Forgetting the historical window must also remove the receipt made later.
    assert entry.runtime_data.task_inbox.forget(now - timedelta(minutes=50), (now - timedelta(minutes=20)).timestamp()) == 1
    assert (await _call(ws, 9, "list"))["receipts"] == []
