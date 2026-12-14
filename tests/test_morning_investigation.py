"""Morning investigation calendar bounds and asynchronous receipt lifecycle."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from homeassistant.util import dt as dt_util

from custom_components.sentient import morning_investigation as morning
from custom_components.sentient.task_inbox import TaskInbox


def test_three_future_full_local_mornings_across_dst(monkeypatch):
    from zoneinfo import ZoneInfo
    zone = ZoneInfo("Europe/London")
    monkeypatch.setattr(dt_util, "as_local", lambda at: at.astimezone(zone))
    windows = morning.windows(datetime(2026, 3, 27, 21, tzinfo=timezone.utc))
    assert [(a.astimezone(zone).day, b.astimezone(zone).hour) for a, b in windows] == [
        (28, 12), (29, 12), (30, 12)]
    assert (windows[1][1] - windows[1][0]).total_seconds() == 11 * 3600


async def test_morning_receipt_resumes_and_only_owner_can_cancel(monkeypatch):
    from custom_components.sentient import task_inbox

    cache = {}

    class Store:
        async def async_load(self):
            return cache.get("snapshot")

        def async_delay_save(self, get_snapshot, _delay):
            cache["snapshot"] = get_snapshot()

    monkeypatch.setattr(task_inbox, "Store", lambda *_, **_kw: Store())
    monkeypatch.setattr(task_inbox, "async_track_point_in_utc_time", lambda *_: lambda: None)
    monkeypatch.setattr(task_inbox, "async_flush_pending", AsyncMock())
    hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}))
    runtime = SimpleNamespace(options={"task_inbox": True, "room_heating_history": True},
                              speech=SimpleNamespace(guest_mode=False))
    entry = SimpleNamespace(entry_id="test", runtime_data=runtime)
    inbox = TaskInbox(hass, entry)
    monkeypatch.setattr(morning, "room_for", lambda *_: SimpleNamespace(id="living"))
    row, = await inbox.async_change("owner", "investigate", room="living room")
    assert row["kind"] == "morning" and row["status"] == "pending"
    assert "owner" not in row and "binding" not in row and "room" not in row
    assert not inbox.listing("other")
    from homeassistant.exceptions import HomeAssistantError
    import pytest
    with pytest.raises(HomeAssistantError):
        await inbox.async_change("other", "cancel", row["id"])
    inbox.stop()
    resumed = type(inbox)(hass, entry)
    await resumed.async_load()
    assert resumed.listing("owner") == [row]
    collect = AsyncMock(return_value="Recorded reports only.")
    monkeypatch.setattr(morning, "collect", collect)
    await resumed._run_morning(resumed._rows[row["id"]])
    assert resumed.listing("owner")[0]["summary"] == "Recorded reports only."
    assert collect.await_count == 1
    resumed.stop()


async def test_morning_collect_rechecks_scope_between_reads(monkeypatch):
    room = SimpleNamespace(thermostat=SimpleNamespace(entity="climate.example"), temperature=None)
    runtime = SimpleNamespace(options={}, speech=SimpleNamespace(guest_mode=False))
    user = SimpleNamespace(is_active=True, is_admin=True, system_generated=False)
    auth = SimpleNamespace(async_get_user=AsyncMock(return_value=user))
    monkeypatch.setattr(morning.history, "_entity_read_permission", AsyncMock(return_value=lambda _: True))
    monkeypatch.setattr(morning, "privacy_stamp", lambda _: "stable")
    monkeypatch.setattr(morning, "room_for", lambda *_: room)
    allowed = True

    async def read(*_):
        nonlocal allowed
        allowed = False

    service = AsyncMock()
    hass = SimpleNamespace(auth=auth, services=SimpleNamespace(async_call=service))
    monkeypatch.setattr(morning.history, "_read", read)
    periods = morning.windows(datetime(2026, 9, 1, tzinfo=timezone.utc))
    assert await morning.collect(hass, runtime, "owner", "room", morning.fingerprint(room), periods,
                                 lambda: allowed) is None
    service.assert_not_awaited()
