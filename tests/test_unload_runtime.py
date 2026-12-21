"""An unsuccessful unload must not leave the still-loaded runtime stopped."""

from unittest.mock import AsyncMock, patch

from custom_components.sentient import async_unload_entry
from tests.test_phase3 import _setup


async def test_refused_platform_unload_does_not_stop_task_inbox(hass):
    entry = await _setup(hass)
    with patch.object(hass.config_entries, "async_unload_platforms", new=AsyncMock(return_value=False)):
        assert await async_unload_entry(hass, entry) is False
    assert not entry.runtime_data.task_inbox._stopped


async def test_failed_watch_flush_leaves_runtime_intact(hass, caplog):
    entry = await _setup(hass)
    rt = entry.runtime_data
    with (
        patch.object(rt.watches, "async_flush", new=AsyncMock(side_effect=OSError("disk unavailable"))),
        patch.object(rt.ai, "invalidate_requests") as invalidate,
        patch.object(hass.config_entries, "async_unload_platforms", new=AsyncMock()) as platforms,
    ):
        assert await async_unload_entry(hass, entry) is False
    invalidate.assert_not_called()
    platforms.assert_not_awaited()
    assert not rt.task_inbox._stopped
    assert "could not save pending settings or watch data" in caplog.text


async def test_successful_unload_stops_task_inbox(hass):
    entry = await _setup(hass)
    inbox = entry.runtime_data.task_inbox
    assert await hass.config_entries.async_unload(entry.entry_id) is True
    assert inbox._stopped
