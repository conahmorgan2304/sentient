"""Private receipts for an explicitly requested, local heating energy comparison."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import logging
from uuid import uuid4

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.file import WriteError

from .const import CONF_TASK_INBOX, DOMAIN
from .heating_energy import MIN_MATCHED_DAYS, PAIR_GAP_DAYS
from .storage import async_flush_pending

_LOGGER = logging.getLogger(__name__)
RETENTION = timedelta(days=7)
DUPLICATE_WINDOW = timedelta(seconds=30)
MAX_RECEIPTS = 40
MAX_PENDING = 3
TIMEOUT = 30
_STATES = {"pending", "finished", "failed", "cancelled"}
_REPORT_REASONS = {
    "insufficient_comparable_days": "insufficient_history",
    "meter_unreadable": "meter_unreadable",
    "window_in_progress": "window_in_progress",
}
_REASONS = {"unavailable", "interrupted", "cancelled", "not_configured", "short_retention", *_REPORT_REASONS.values()}


def source(options):
    return options.get("heating_energy_sensor"), options.get("heating_measurement_date")


def _time(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return stamp if stamp.tzinfo else None


def _evidence(result):
    days = result.get("matched_days")
    value = result.get("observed_change_kwh_per_day")
    if (type(days) is int and MIN_MATCHED_DAYS <= days <= PAIR_GAP_DAYS
            and type(value) in (int, float) and -1e9 <= value <= 1e9):
        return {"matched_days": days, "observed_change_kwh_per_day": value}
    return {}


class TaskInbox:
    """Owns a small queue of cancellable reads, and a bounded local store of receipts."""

    def __init__(self, hass, entry) -> None:
        self.hass, self.entry = hass, entry
        self._store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.task_inbox", private=True, atomic_writes=True)
        self._rows = {}
        self._snapshot = {"receipts": []}
        self._tasks = {}
        self._lock = asyncio.Lock()
        self._expiry = None
        self._stopped = False

    def visible(self):
        rt = self.entry.runtime_data
        return not self._stopped and bool(rt.options.get(CONF_TASK_INBOX)) and not rt.speech.guest_mode

    def prerequisite(self):
        entity_id, day = source(self.entry.runtime_data.options)
        if not isinstance(entity_id, str) or not entity_id.startswith("sensor."):
            return "not_configured"
        try:
            changed = date.fromisoformat(str(day))
        except ValueError:
            return "not_configured"
        if "recorder" not in self.hass.config.components:
            return "unavailable"
        from homeassistant.components.recorder import get_instance, is_entity_recorded

        try:
            recorder = get_instance(self.hass)
            if not is_entity_recorded(self.hass, entity_id):
                return "meter_unreadable"
        except (KeyError, RuntimeError):
            return "unavailable"
        # Five pairs 14 days apart need at least 18 days plus most of one
        # more day. Allow for the extra time between daily automatic purges.
        if recorder.auto_purge and recorder.keep_days < PAIR_GAP_DAYS + MIN_MATCHED_DAYS - 1:
            return "short_retention"
        if changed > dt_util.utcnow().date() - timedelta(days=MIN_MATCHED_DAYS):
            return "window_in_progress"
        return None

    async def async_load(self):
        now = dt_util.utcnow()
        data = await self._store.async_load()
        stored = data.get("receipts", []) if isinstance(data, dict) else []
        for row in stored[:MAX_RECEIPTS] if isinstance(stored, list) else []:
            if not isinstance(row, dict) or not all(isinstance(row.get(field), str) and row[field]
                                                    for field in ("id", "owner", "status")):
                continue
            if (stamp := _time(row.get("requested_at"))) is None or not timedelta(0) <= now - stamp < RETENTION:
                continue
            if row["status"] not in _STATES:
                continue
            receipt = {key: row[key] for key in ("id", "owner", "status", "requested_at")}
            if (ended := _time(row.get("ended_at"))) is not None and stamp <= ended <= now:
                receipt["ended_at"] = ended.isoformat()
            if row["status"] == "pending":
                receipt.update(status="cancelled", reason="interrupted", ended_at=now.isoformat())
            elif row["status"] == "finished":
                receipt.update(_evidence(row) or {"status": "failed", "reason": "unavailable"})
            elif isinstance(reason := row.get("reason"), str) and reason in _REASONS:
                receipt["reason"] = reason
            self._rows[receipt["id"]] = receipt
        if not self.entry.runtime_data.options.get(CONF_TASK_INBOX):
            self._rows.clear()
        if stored:
            self._save()

    def listing(self, owner):
        cutoff = dt_util.utcnow() - RETENTION
        return [{k: v for k, v in row.items() if k != "owner"}
                for row in reversed(self._rows.values())
                if row["owner"] == owner and _time(row["requested_at"]) > cutoff]

    def _save(self):
        # Older Home Assistant versions call the save function from a thread.
        # Prepare an immutable-by-replacement snapshot on the event loop.
        self._snapshot = {"receipts": list(self._rows.values())}
        self._store.async_delay_save(lambda: self._snapshot, 1)
        if self._expiry:
            self._expiry()
            self._expiry = None
        if self._rows and not self._stopped:
            expires = min(_time(row["requested_at"]) for row in self._rows.values()) + RETENTION
            self._expiry = async_track_point_in_utc_time(self.hass, self._expire, expires)

    @callback
    def _expire(self, now):
        self._expiry = None
        for key, row in tuple(self._rows.items()):
            if now - _time(row["requested_at"]) >= RETENTION:
                self._remove(key)
        self._save()

    async def async_flush(self):
        try:
            await async_flush_pending([self._store])
        except WriteError as err:
            raise OSError("Task inbox storage is unavailable") from err

    def _remove(self, key):
        if task := self._tasks.pop(key, None):
            task.cancel()
        self._rows.pop(key, None)

    def _end(self, key, status, **fields):
        self._rows[key] = {**self._rows[key], "status": status, "ended_at": dt_util.utcnow().isoformat(), **fields}
        self._save()

    @callback
    def cancel_pending(self):
        for key, row in tuple(self._rows.items()):
            if row["status"] != "pending":
                continue
            if task := self._tasks.pop(key, None):
                task.cancel()
            self._end(key, "cancelled", reason="interrupted")

    @callback
    def clear(self):
        if self._rows:
            for key in tuple(self._rows):
                self._remove(key)
            self._save()

    @callback
    def forget(self, since, until):
        removed = 0
        for key, row in tuple(self._rows.items()):
            times = (_time(row.get("requested_at")), _time(row.get("ended_at")))
            if any(when and when >= since and (until is None or when.timestamp() <= until) for when in times):
                self._remove(key)
                removed += 1
        if removed:
            self._save()
        return removed

    @callback
    def stop(self):
        self._stopped = True
        if self._expiry:
            self._expiry()
            self._expiry = None
        self.cancel_pending()

    async def async_change(self, owner, operation, key=None):
        async with self._lock:
            if not self.visible():
                raise HomeAssistantError("Task inbox is unavailable")
            if operation == "list":
                return self.listing(owner)
            if operation == "start":
                await self._start(owner)
            else:
                row = self._rows.get(key)
                if row is None or row["owner"] != owner or (row["status"] == "pending") != (operation == "cancel"):
                    raise HomeAssistantError("Task receipt is unavailable")
                if operation == "cancel":
                    if task := self._tasks.pop(key, None):
                        task.cancel()
                    self._end(key, "cancelled", reason="cancelled")
                else:
                    self._remove(key)
                    self._save()
                await self.async_flush()
            return self.listing(owner) if self.visible() else []

    async def _start(self, owner):
        rt = self.entry.runtime_data
        configured = source(rt.options)
        blocker = self.prerequisite()
        now = dt_util.utcnow()
        if any(
            row["owner"] == owner and (
                row["status"] == "pending"
                or (row["status"] != "cancelled" and now - _time(row["requested_at"]) < DUPLICATE_WINDOW)
            )
            for row in self._rows.values()
        ):
            return
        if not blocker and sum(row["status"] == "pending" for row in self._rows.values()) >= MAX_PENDING:
            raise HomeAssistantError("Task inbox is busy")
        if len(self._rows) >= MAX_RECEIPTS:
            raise HomeAssistantError("Task inbox is full")
        key = uuid4().hex
        row = self._rows[key] = {"id": key, "owner": owner, "requested_at": now.isoformat(), "status": "pending"}
        if blocker:
            row.update(status="failed", reason=blocker, ended_at=now.isoformat())
        self._save()
        try:
            await self.async_flush()
        except (OSError, asyncio.CancelledError):
            if self._rows.get(key) is row:
                self._remove(key)
                self._save()
            raise
        if not blocker and self._rows.get(key) is row and self.visible():
            self._tasks[key] = self.entry.async_create_background_task(
                self.hass, self._run(row, configured), "Sentient heating energy receipt", eager_start=False,
            )

    async def _run(self, row, configured):
        key, rt = row["id"], self.entry.runtime_data

        def current():
            return (self.visible() and self._rows.get(key) is row
                    and source(rt.options) == configured == source(rt.heating.options))

        async def allowed():
            user = await self.hass.auth.async_get_user(row["owner"])
            return bool(user and user.is_active and user.is_admin and not user.system_generated)

        try:
            if not await allowed() or not current():
                return
            if blocker := self.prerequisite():
                self._end(key, "failed", reason=blocker)
                return
            try:
                async with asyncio.timeout(TIMEOUT):
                    result = await rt.heating.async_energy_comparison(inbox=True)
            except Exception:  # The read failed; never retain the exception or retry it.
                result = None
            if not await allowed() or not current():
                return
            status = result.get("status") if isinstance(result, dict) else None
            if status == "measured" and (proof := _evidence(result)):
                self._end(key, "finished", **proof)
            else:
                reason = _REPORT_REASONS.get(status, "unavailable") if isinstance(status, str) else "unavailable"
                self._end(key, "failed", reason=reason)
        finally:
            self._tasks.pop(key, None)
            if self._rows.get(key) is row:
                self._end(key, "cancelled", reason="interrupted")
            try:
                await self.async_flush()
            except OSError:
                _LOGGER.warning("Sentient could not save a task inbox receipt")
