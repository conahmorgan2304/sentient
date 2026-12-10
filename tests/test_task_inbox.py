"""Run the dashboard inbox command through the real Home Assistant websocket."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import pytest
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.recorder import get_instance, history
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient.privacy import async_forget_recent
from custom_components.sentient.switch import set_guest_mode
from custom_components.sentient.task_inbox import TaskInbox
from tests.test_phase3 import _setup

METER = "sensor.heating_kwh"
CHANGED = datetime(2026, 10, 5, tzinfo=timezone.utc)
OPTIONS = {"task_inbox": True, "heating_energy_sensor": METER, "heating_measurement_date": CHANGED.date().isoformat()}


@pytest.fixture
def ready(monkeypatch):
    """Focus lifecycle tests on an accepted request without requiring Recorder."""
    monkeypatch.setattr(TaskInbox, "prerequisite", lambda self: None)


async def _request(ws, operation="list", key=None):
    await ws.send_json_auto_id({"type": "sentient/tasks/inbox", "operation": operation,
                                **({"receipt_id": key} if key else {})})
    return await ws.receive_json()


async def _rows(ws, operation="list", key=None):
    result = await _request(ws, operation, key)
    assert result["success"], result
    return result["result"]["receipts"]


async def _settle(entry):
    tasks = list(entry.runtime_data.task_inbox._tasks.values())
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def _samples(matched):
    rows = []
    for offset in range(matched):
        for day, delta in [(-14 + offset, 4), (offset, 2)]:
            start = CHANGED + timedelta(days=day)
            rows += [Mock(last_updated=start, state="42", attributes={"unit_of_measurement": "kWh"}),
                     Mock(last_updated=start + timedelta(hours=20), state=str(42 + delta),
                          attributes={"unit_of_measurement": "kWh"})]
    return rows


@pytest.mark.parametrize(("matched", "status", "reason"), [
    (5, "finished", None), (2, "failed", "insufficient_history"), (0, "failed", "meter_unreadable"),
])
async def test_requested_comparison_uses_local_history_once_and_receipt_survives_reload(
    hass, hass_ws_client, matched, status, reason,
):
    entry = await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    assert await _rows(ws) == []
    hass.config.components.add("recorder")
    calls = []
    waiting, proceed = asyncio.Event(), asyncio.Event()

    async def read(job):
        calls.append(job)
        waiting.set()
        await proceed.wait()
        return job()

    ai = async_mock_service(hass, "ai_task", "generate_data")
    control = async_mock_service(hass, "climate", "set_temperature")
    outreach = async_mock_service(hass, "notify", "notify")
    with (patch("homeassistant.components.recorder.get_instance", return_value=Mock(async_add_executor_job=read, entity_filter=None, auto_purge=False)),
          patch.object(history, "get_significant_states", return_value={METER: _samples(matched)}) as recorder):
        pending, = await _rows(ws, "start")
        assert pending["status"] == "pending"
        await asyncio.wait_for(waiting.wait(), 2)
        assert await _rows(ws, "start") == [pending]
        assert await _rows(ws) == [pending]
        proceed.set()
        await _settle(entry)
        receipt, = await _rows(ws)
        assert receipt["id"] == pending["id"] and receipt["status"] == status
        if reason:
            assert receipt["reason"] == reason and "observed_change_kwh_per_day" not in receipt
        else:
            assert receipt["matched_days"] == 5 and receipt["observed_change_kwh_per_day"] == -2
        assert "owner" not in receipt and METER not in str(receipt)
        assert recorder.call_args.args[3] == [METER]
        hass.config.components.remove("recorder")  # Only the comparison uses the synthetic Recorder.
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert await _rows(ws) == [receipt]
        assert await _rows(ws, "start") == [receipt]  # short-window dedupe also survives reload
    assert len(calls) == 1 and not ai and not control and not outreach


async def test_private_to_owner_even_when_another_admin_knows_receipt_id(
    hass, hass_ws_client, hass_read_only_access_token, ready,
):
    entry = await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    pending, = await _rows(ws, "start")
    await _settle(entry)
    terminal, = await _rows(ws)
    assert terminal["status"] == "failed" and terminal["reason"] == "unavailable"  # no Recorder

    other = await hass.auth.async_create_user("Other admin", group_ids=[GROUP_ID_ADMIN])
    refresh = await hass.auth.async_create_refresh_token(other, "http://example.com")
    other_ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    assert await _rows(other_ws) == []
    assert not (await _request(other_ws, "dismiss", pending["id"]))["success"]
    assert not (await _request(other_ws, "cancel", pending["id"]))["success"]
    restricted = await hass_ws_client(hass, hass_read_only_access_token)
    for operation in ("list", "start", "cancel", "dismiss"):
        assert not (await _request(restricted, operation, pending["id"]))["success"]
    assert await _rows(ws, "dismiss", pending["id"]) == []
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert await _rows(ws) == []


@pytest.mark.parametrize("interrupt", ["cancel", "guest", "forget", "reload", "disable", "source"])
async def test_interrupted_job_does_not_publish_late_data_or_restart(hass, hass_ws_client, monkeypatch, interrupt, ready):
    entry = await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    entered, left = asyncio.Event(), asyncio.Event()
    runs = []

    async def slow_read(self, *, inbox):
        runs.append(True)
        entered.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            # An executor read can finish even after the receipt is cancelled.
            return {"status": "measured", "matched_days": 5, "observed_change_kwh_per_day": 124}
        finally:
            left.set()

    monkeypatch.setattr(type(entry.runtime_data.heating), "async_energy_comparison", slow_read)
    pending, = await _rows(ws, "start")
    await asyncio.wait_for(entered.wait(), 2)
    if interrupt == "cancel":
        await _rows(ws, "cancel", pending["id"])
    elif interrupt == "guest":
        set_guest_mode(hass, entry, True)
        assert not (await _request(ws))["success"]
        set_guest_mode(hass, entry, False)
    elif interrupt == "forget":
        assert (await async_forget_recent(entry.runtime_data))["task_receipts"] == 1
    elif interrupt == "reload":
        assert await hass.config_entries.async_reload(entry.entry_id)
    else:
        option = {"task_inbox": False} if interrupt == "disable" else {"heating_energy_sensor": "sensor.new_meter"}
        hass.config_entries.async_update_entry(entry, options=option)
        await hass.async_block_till_done()
    await asyncio.wait_for(left.wait(), 2)
    if interrupt == "disable":
        assert not (await _request(ws))["success"]
        assert (await entry.runtime_data.task_inbox._store.async_load())["receipts"] == []
    elif interrupt in ("forget", "source"):
        assert await _rows(ws) == []
    else:
        receipt, = await _rows(ws)
        assert receipt["status"] == "cancelled" and "observed_change_kwh_per_day" not in receipt
    assert runs == [True]


async def test_unavailable_or_invalid_result_never_claims_success(hass, hass_ws_client, monkeypatch, ready):
    entry = await _setup(hass, **OPTIONS)
    bad = {"status": "measured", "matched_days": 6, "observed_change_kwh_per_day": float("nan"), "note": "private"}
    ws = await hass_ws_client(hass)
    async def unavailable(self, *, inbox):
        return bad
    monkeypatch.setattr(type(entry.runtime_data.heating), "async_energy_comparison", unavailable)
    await _rows(ws, "start")
    await _settle(entry)
    receipt, = await _rows(ws)
    assert receipt["status"] == "failed" and receipt["reason"] == "unavailable"
    assert "private" not in str(receipt)


async def test_restart_marks_saved_pending_job_interrupted_and_drops_old_and_bad_records(
    hass, hass_ws_client, monkeypatch,
):
    entry = await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    await _rows(ws, "start")
    await _settle(entry)
    inbox = entry.runtime_data.task_inbox
    row, = inbox._rows.values()
    now = dt_util.utcnow()
    await inbox._store.async_save({
        "receipts": [
            {"id": "pending", "owner": row["owner"], "requested_at": now.isoformat(), "status": "pending"},
            {**row, "id": "old", "requested_at": (now - timedelta(days=8)).isoformat()},
            {**row, "id": "bad", "requested_at": "2026-15-08T00:00:00Z"},
        ],
    })
    async def no_retry(self, *, inbox):
        raise HomeAssistantError("must not restart the job")
    monkeypatch.setattr(type(entry.runtime_data.heating), "async_energy_comparison", no_retry)
    assert await hass.config_entries.async_reload(entry.entry_id)
    receipt, = await _rows(ws)
    assert receipt["id"] == "pending" and receipt["status"] == "cancelled" and receipt["reason"] == "interrupted"


async def test_receipt_reads_a_real_local_recorder_database(recorder_mock, hass, hass_ws_client, hass_admin_user, freezer):
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    start = dt_util.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    changed = start + timedelta(days=15)
    value = 40
    for offset in [-14, -13, -12, -11, -10, 0, 1, 2, 3, 4]:
        day = changed + timedelta(days=offset, hours=1)
        freezer.move_to(day)
        hass.states.async_set(METER, str(value), {"unit_of_measurement": "kWh"})
        freezer.move_to(day + timedelta(hours=20))
        value += 4 if offset < 0 else 2
        hass.states.async_set(METER, str(value), {"unit_of_measurement": "kWh"})
        value += 1
    await async_wait_recording_done(hass)
    get_instance(hass).keep_days = 30  # This synthetic instance has enough raw history.
    freezer.move_to(changed + timedelta(days=6))
    entry = await _setup(hass, **{**OPTIONS, "heating_measurement_date": changed.date().isoformat()})
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await _rows(ws, "start")
    await _settle(entry)
    receipt, = await _rows(ws)
    assert receipt["status"] == "finished", receipt
    assert (receipt["matched_days"], receipt["observed_change_kwh_per_day"]) == (5, -2)


async def test_failed_pending_write_does_not_accept_or_run_a_job(hass, hass_ws_client):
    from homeassistant.util.file import WriteError

    entry = await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    inbox = entry.runtime_data.task_inbox
    with (patch.object(inbox._store, "_async_write_data", side_effect=WriteError("injected failure")),
          patch.object(entry.runtime_data.heating, "async_energy_comparison") as read):
        failure = await _request(ws, "start")
        assert not failure["success"] and failure["error"]["code"] == "storage_unavailable"
        assert await _rows(ws) == [] and not inbox._tasks
        read.assert_not_called()
    await inbox.async_flush()


async def test_expiry_removes_a_saved_receipt_without_another_request(hass, hass_ws_client, freezer):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    from custom_components.sentient.task_inbox import RETENTION

    entry = await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    await _rows(ws, "start")
    await _settle(entry)
    freezer.tick(RETENTION + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    inbox = entry.runtime_data.task_inbox
    await inbox.async_flush()
    assert (await inbox._store.async_load())["receipts"] == []
    assert inbox._expiry is None


async def test_full_inbox_keeps_existing_receipts(hass, hass_ws_client, monkeypatch, freezer):
    from custom_components.sentient import task_inbox

    monkeypatch.setattr(task_inbox, "MAX_RECEIPTS", 1)
    entry = await _setup(hass, **OPTIONS)
    ws = await hass_ws_client(hass)
    await _rows(ws, "start")
    await _settle(entry)
    first, = await _rows(ws)
    freezer.tick(task_inbox.DUPLICATE_WINDOW + timedelta(seconds=1))
    retry = await _request(ws, "start")
    assert not retry["success"] and retry["error"]["message"] == "Task inbox is full"
    assert await _rows(ws) == [first]
    await _rows(ws, "dismiss", first["id"])
    next_row, = await _rows(ws, "start")
    assert next_row["id"] != first["id"]
    await _settle(entry)


@pytest.mark.parametrize("scenario", [
    "short_retention", "not_configured", "meter_unreadable", "window_in_progress",
])
async def test_dashboard_reports_prerequisite_without_queuing(
    recorder_mock, hass, hass_ws_client, hass_admin_user, freezer, scenario,
):
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    now = dt_util.utcnow().replace(hour=23, minute=0, second=0, microsecond=0)
    recorder = get_instance(hass)
    assert recorder.auto_purge and recorder.keep_days == 10
    for days in range(9, -1, -1):  # raw history remaining after a normal ten-day purge
        recent = now - timedelta(days=days)
        for report_at in (recent - timedelta(hours=20), recent):
            freezer.move_to(report_at)
            hass.states.async_set(METER, str(report_at.timestamp()), {"unit_of_measurement": "kWh"})
    await async_wait_recording_done(hass)
    options = {**OPTIONS, "heating_measurement_date": (now - timedelta(days=7)).date().isoformat()}
    if scenario != "short_retention":
        recorder.keep_days = 30
    if scenario == "not_configured":
        options.pop("heating_energy_sensor")
    elif scenario == "meter_unreadable":
        recorder.entity_filter = lambda eid: eid != METER
    elif scenario == "window_in_progress":
        options["heating_measurement_date"] = (now - timedelta(days=2)).date().isoformat()
    entry = await _setup(hass, **options)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    response = await _request(ws)
    assert response["success"] and response["result"] == {"receipts": [], "prerequisite": scenario}
    with patch.object(entry.runtime_data.heating, "async_energy_comparison") as compare:
        receipt, = await _rows(ws, "start")
        assert receipt["status"] == "failed" and receipt["reason"] == scenario
        assert not entry.runtime_data.task_inbox._tasks
        compare.assert_not_called()
    assert "observed_change_kwh_per_day" not in receipt
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert await _rows(ws) == [receipt]


async def test_mature_enough_to_start_but_real_pairs_are_still_possible(hass, hass_ws_client, hass_admin_user, freezer):
    freezer.move_to(CHANGED + timedelta(days=6, hours=23))
    entry = await _setup(hass, **OPTIONS)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    start_rows = _samples(2) + [row for row in _samples(12)[8:] if row.last_updated < CHANGED]
    recorder = Mock(entity_filter=None, auto_purge=True, keep_days=30)

    async def read(job):
        return job()

    recorder.async_add_executor_job = read
    with (patch("homeassistant.components.recorder.get_instance", return_value=recorder),
          patch.object(history, "get_significant_states", return_value={METER: start_rows})):
        hass.config.components.add("recorder")
        try:
            await _rows(ws, "start")
            await _settle(entry)
            receipt, = await _rows(ws)
            assert receipt["status"] == "failed" and receipt["reason"] == "window_in_progress"
        finally:
            hass.config.components.remove("recorder")
