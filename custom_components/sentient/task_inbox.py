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
_STATES = {"pending", "finished", "failed", "cancelled", "incomplete", "expired"}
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
        self._timers = {}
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
            if row.get("kind") == "investigation":
                if self._load_investigation(row, receipt, now):
                    self._rows[receipt["id"]] = receipt
                continue
            if row.get("kind") == "morning":
                if self._load_morning(row, receipt, now):
                    self._rows[receipt["id"]] = receipt
                continue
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
        for row in self._rows.values():
            if row.get("kind") == "morning" and row["status"] == "pending":
                self._schedule_morning(row)

    def listing(self, owner, user=None):
        cutoff = dt_util.utcnow() - RETENTION
        result = []
        for row in reversed(self._rows.values()):
            if row["owner"] != owner or _time(row["requested_at"]) <= cutoff:
                continue
            if row.get("kind") == "morning" and not self._morning_visible(row):
                continue
            if row.get("kind") == "investigation":
                if not user or not self.investigations_on():
                    continue
                if row["question"] in ("availability", "availability_history"):
                    source = self._investigation_source(row, user)
                    if not source or self._binding(source) != row["binding"]:
                        continue
            item = {k: v for k, v in row.items() if k not in {"owner", "room", "binding", "periods", "timeline_anchor"}}
            if row.get("timeline_anchor") and self.timeline_anchor(row["id"], user):
                item["timeline_context_available"] = True
            result.append(item)
        return result

    def timeline_anchor(self, key, user):
        """Return only the exact, still-retained record from this owner's receipt."""
        from .investigation import request_anchor, unconfirmed_requests

        row = self._rows.get(key)
        if (not self.visible() or not self.investigations_on() or not user or not user.is_active
                or not user.is_admin or user.system_generated or row is None or row["owner"] != user.id
                or row.get("kind") != "investigation" or row.get("question") not in ("availability", "availability_history")
                or row["status"] not in ("finished", "incomplete") or not row.get("timeline_anchor")
                or dt_util.utcnow() - _time(row["requested_at"]) >= RETENTION):
            return None
        source = self._investigation_source(row, user)
        if not source or self._binding(source) != row["binding"]:
            return None
        start, end = _time(row.get("window_start") or row["requested_at"]), _time(row["window_end"])
        matches = [event for _, event in unconfirmed_requests(source.entity, start, end, self.entry.runtime_data.timeline)
                   if event.get("time") == row["timeline_anchor"]["time"] and request_anchor(event) == row["timeline_anchor"]]
        return matches[0] if len(matches) == 1 else None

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
        if timer := self._timers.pop(key, None):
            timer()
        if task := self._tasks.pop(key, None):
            task.cancel()
        self._rows.pop(key, None)

    def _end(self, key, status, **fields):
        self._rows[key] = {**self._rows[key], "status": status, "ended_at": dt_util.utcnow().isoformat(), **fields}
        self._save()

    @callback
    def cancel_pending(self, *, preserve_mornings=False):
        for key, row in tuple(self._rows.items()):
            if row["status"] != "pending":
                continue
            if timer := self._timers.pop(key, None):
                timer()
            if task := self._tasks.pop(key, None):
                task.cancel()
            if not preserve_mornings or row.get("kind") != "morning":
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
            overlaps_morning = False
            if row.get("kind") == "morning":
                from .morning_investigation import windows

                overlaps_morning = any(
                    end >= since and (until is None or start.timestamp() <= until)
                    for start, end in windows(_time(row["requested_at"]))
                )
            overlaps_investigation = False
            if row.get("kind") == "investigation":
                start = _time(row.get("window_start") or row["requested_at"])
                end = _time(row.get("window_end"))
                overlaps_investigation = bool(start and end and end >= since
                                              and (until is None or start.timestamp() <= until))
            if overlaps_morning or overlaps_investigation or any(
                when and when >= since and (until is None or when.timestamp() <= until) for when in times
            ):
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
        self.cancel_pending(preserve_mornings=True)

    async def async_change(self, owner, operation, key=None, *, room=None, question=None, subject=None, hours=1, user=None):
        async with self._lock:
            if not self.visible():
                raise HomeAssistantError("Task inbox is unavailable")
            if operation == "list":
                return self.listing(owner, user)
            if operation == "start":
                await self._start(owner)
            elif operation == "investigate":
                await self._start_morning(owner, room)
            elif operation == "background":
                await self._start_investigation(owner, question, subject, hours)
            else:
                row = self._rows.get(key)
                if row is None or row["owner"] != owner or (row["status"] == "pending") != (operation == "cancel"):
                    raise HomeAssistantError("Task receipt is unavailable")
                if operation == "cancel":
                    if timer := self._timers.pop(key, None):
                        timer()
                    if task := self._tasks.pop(key, None):
                        task.cancel()
                    self._end(key, "cancelled", reason="cancelled")
                elif operation == "resume":
                    await self._resume_investigation(row)
                else:
                    self._remove(key)
                    self._save()
                await self.async_flush()
            return self.listing(owner, user) if self.visible() else []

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

    def _morning_visible(self, row):
        from .morning_investigation import fingerprint, room_for

        room = room_for(self.hass, self.entry.runtime_data, row["room"], lambda _: True)
        return room is not None and fingerprint(room) == row["binding"]

    def _load_morning(self, row, receipt, now):
        from .morning_investigation import MAX_SUMMARY, name_for, windows

        name = name_for(row.get("room"))
        binding = row.get("binding")
        due = _time(row.get("due"))
        periods = windows(_time(receipt["requested_at"]))
        if (not name or not isinstance(binding, str) or len(binding) != 64
                or due != periods[-1][1]):
            return False
        receipt.update(kind="morning", room=name, binding=binding, due=due.isoformat())
        if row["status"] == "finished":
            summary = row.get("summary")
            if not isinstance(summary, str) or not 1 <= len(summary) <= MAX_SUMMARY:
                return False
            receipt["summary"] = summary
        elif isinstance(row.get("reason"), str) and row["reason"] in _REASONS:
            receipt["reason"] = row["reason"]
        if row["status"] == "pending" and due < now - timedelta(days=1):
            receipt.update(status="failed", reason="unavailable", ended_at=now.isoformat())
        return True

    async def _start_morning(self, owner, room_name):
        from .morning_investigation import fingerprint, name_for, room_for, windows

        name = name_for(room_name)
        room = room_for(self.hass, self.entry.runtime_data, name, lambda _: True) if name else None
        if room is None or "recorder" not in self.hass.config.components:
            raise HomeAssistantError("Choose an authorised room with heating history enabled")
        if any(row["owner"] == owner and row.get("kind") == "morning" and row["status"] == "pending"
               for row in self._rows.values()):
            return
        if (sum(row["status"] == "pending" for row in self._rows.values()) >= MAX_PENDING
                or len(self._rows) >= MAX_RECEIPTS):
            raise HomeAssistantError("Task inbox is busy")
        key, now = uuid4().hex, dt_util.utcnow()
        row = self._rows[key] = {"id": key, "owner": owner, "requested_at": now.isoformat(),
                                 "status": "pending", "kind": "morning", "room": name,
                                 "binding": fingerprint(room), "due": windows(now)[-1][1].isoformat()}
        self._save()
        try:
            await self.async_flush()
        except (OSError, asyncio.CancelledError):
            if self._rows.get(key) is row:
                self._remove(key)
                self._save()
            raise
        if self._rows.get(key) is row and self.visible():
            self._schedule_morning(row)

    def _schedule_morning(self, row):
        key = row["id"]

        @callback
        def start(_now):
            self._timers.pop(key, None)
            if self.visible() and self._rows.get(key) is row:
                self._tasks[key] = self.entry.async_create_background_task(
                    self.hass, self._run_morning(row), "Sentient morning heating investigation", eager_start=False,
                )

        self._timers[key] = async_track_point_in_utc_time(
            self.hass, start, max(dt_util.utcnow(), _time(row["due"])),
        )

    async def _run_morning(self, row):
        from .morning_investigation import collect, windows

        key, rt = row["id"], self.entry.runtime_data

        def current():
            return self.visible() and self._rows.get(key) is row

        try:
            summary = None
            try:
                async with asyncio.timeout(TIMEOUT):
                    summary = await collect(self.hass, rt, row["owner"], row["room"], row["binding"],
                                            windows(_time(row["requested_at"])), current)
            except Exception:  # Never persist raw exceptions or retry unattended.
                pass
            if current():
                if summary:
                    self._end(key, "finished", summary=summary)
                else:
                    self._end(key, "failed", reason="unavailable")
        finally:
            self._tasks.pop(key, None)
            try:
                await self.async_flush()
            except OSError:
                _LOGGER.warning("Sentient could not save a morning investigation receipt")

    def investigations_on(self):
        opts = self.entry.runtime_data.options
        return (not self._stopped and opts.get(CONF_TASK_INBOX) and opts.get("background_investigations")
                and opts.get("unified_evidence") and opts.get("evidence_investigation"))

    @callback
    def clear_investigations(self):
        removed = [key for key, row in self._rows.items() if row.get("kind") == "investigation"]
        for key in removed:
            self._remove(key)
        if removed:
            self._save()
        return bool(removed)

    async def _investigation_user(self, owner):
        user = await self.hass.auth.async_get_user(owner)
        return user if user and user.is_active and user.is_admin and not user.system_generated else None

    def _investigation_source(self, row, user):
        from homeassistant.auth.permissions.const import POLICY_READ

        from .investigation import availability_source

        return availability_source(self.hass, self.entry.runtime_data, row["subject"],
                                   lambda entity: user.permissions.check_entity(entity, POLICY_READ))

    @staticmethod
    def _binding(source):
        return [source.entity, source.binding[0], source.registered_at.isoformat()]

    def _load_investigation(self, row, receipt, now):
        if not self.investigations_on() or row.get("question") not in ("availability", "availability_history", "electricity"):
            return False
        start, due, end, deadline = (_time(row.get(key)) for key in ("requested_at", "due", "window_end", "deadline"))
        step = row.get("checkpoint")
        if not (start and due and end and deadline and start <= due <= deadline <= start + timedelta(hours=14)
                and type(step) is int and 0 <= step <= 2):
            return False
        if row["question"] == "electricity":
            window_start = _time(row.get("window_start"))
            hour = timedelta(hours=1)
            if not (window_start and start <= window_start < start + hour
                    and window_start.replace(minute=0, second=0, microsecond=0) == window_start
                    and hour <= end - window_start <= 12 * hour and (end - window_start) % hour == timedelta(0)
                    and end <= due <= deadline <= end + timedelta(minutes=15)):
                return False
            receipt["window_start"] = window_start.isoformat()
        elif row["question"] == "availability_history":
            window_start = _time(row.get("window_start"))
            hour = timedelta(hours=1)
            if not (window_start and end == start and hour <= end - window_start <= 12 * hour
                    and (end - window_start) % hour == timedelta(0)
                    and start <= due <= deadline <= start + timedelta(minutes=15)):
                return False
            receipt["window_start"] = window_start.isoformat()
        elif not due <= end <= deadline <= start + timedelta(hours=13):
            return False
        receipt.update(kind="investigation", question=row["question"], due=due.isoformat(),
                       deadline=deadline.isoformat(), window_end=end.isoformat(), checkpoint=step)
        if row["question"] in ("availability", "availability_history"):
            name = row.get("subject")
            binding = row.get("binding")
            if (not isinstance(name, str) or not 1 <= len(name) <= 64 or not isinstance(binding, list)
                    or len(binding) != 3 or not all(isinstance(part, str) for part in binding)):
                return False
            receipt.update(subject=name, binding=binding)
        if receipt["status"] == "pending":
            receipt.update(status="expired" if now > deadline else "cancelled", reason="interrupted",
                           ended_at=now.isoformat())
        if receipt["status"] in ("finished", "incomplete") and isinstance(row.get("summary"), str):
            receipt["summary"] = row["summary"][:800]
            anchor = row.get("timeline_anchor")
            if row["question"] in ("availability", "availability_history") and isinstance(anchor, dict):
                at = _time(anchor.get("time"))
                begin = _time(receipt.get("window_start")) or start
                digest = anchor.get("digest")
                if (at is not None and begin <= at < end and isinstance(digest, str)
                        and len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)):
                    receipt["timeline_anchor"] = {"time": anchor["time"], "digest": digest}
        return True

    async def _start_investigation(self, owner, question, subject, hours):
        from .voice_locale import clean

        if not self.investigations_on() or question not in ("availability", "availability_history", "electricity"):
            raise HomeAssistantError("Background investigations are turned off")
        user = await self._investigation_user(owner)
        if user is None:
            raise HomeAssistantError("The investigation is private")
        name = clean(subject or "").removeprefix("the ") if question in ("availability", "availability_history") else ""
        now = dt_util.utcnow()
        key = uuid4().hex
        row = {"id": key, "owner": owner, "requested_at": now.isoformat(), "status": "pending",
               "kind": "investigation", "question": question, "checkpoint": 0}
        if question in ("availability", "availability_history"):
            row["subject"] = name
            if not name or (source := self._investigation_source(row, user)) is None:
                raise HomeAssistantError("Choose one exact, exposed device you have permission to read")
            row["binding"] = self._binding(source)
        if not self.visible() or not self.investigations_on():
            raise HomeAssistantError("The investigation is private")
        if any(r["owner"] == owner and r.get("kind") == "investigation" and r.get("question") == question
               and r.get("subject", "") == name and (r["status"] == "pending"
                   or now - _time(r["requested_at"]) < DUPLICATE_WINDOW)
               for r in self._rows.values()):
            return
        if self._investigation_busy() or len(self._rows) >= MAX_RECEIPTS:
            raise HomeAssistantError("Task inbox is busy")
        if question == "availability":
            end = now + timedelta(hours=hours)
            due, deadline = now + (end - now) / 2, end + timedelta(minutes=5)
        elif question == "availability_history":
            row["window_start"] = (now - timedelta(hours=hours)).isoformat()
            end = due = now
            deadline = now + timedelta(minutes=15)
        else:
            start = now.replace(minute=0, second=0, microsecond=0)
            if start < now:
                start += timedelta(hours=1)
            end = start + timedelta(hours=hours)
            due, deadline = end + timedelta(minutes=5), end + timedelta(minutes=15)
            row["window_start"] = start.isoformat()
        row.update(due=due.isoformat(), window_end=end.isoformat(), deadline=deadline.isoformat())
        self._rows[key] = row
        await self._persist_investigation(row)

    def _investigation_busy(self):
        return sum(row["status"] == "pending" for row in self._rows.values()) >= MAX_PENDING

    async def _persist_investigation(self, row):
        key = row["id"]
        self._save()
        try:
            await self.async_flush()
        except (OSError, asyncio.CancelledError):
            if self._rows.get(key) is row:
                self._end(key, "cancelled", reason="interrupted")
            raise
        if self._rows.get(key) is row and self.visible() and self.investigations_on():
            self._schedule_investigation(row)

    async def _resume_investigation(self, row):
        if row.get("kind") != "investigation" or row["status"] != "cancelled" or not self.investigations_on():
            raise HomeAssistantError("This investigation cannot be resumed")
        now = dt_util.utcnow()
        if now > _time(row["deadline"]):
            self._end(row["id"], "expired")
            await self.async_flush()
            return
        if self._investigation_busy():
            raise HomeAssistantError("Task inbox is busy")
        revived = {k: v for k, v in row.items() if k not in {"ended_at", "reason", "summary"}}
        revived["status"] = "pending"
        self._rows[row["id"]] = revived
        await self._persist_investigation(revived)

    def _schedule_investigation(self, row):
        key = row["id"]

        @callback
        def wake(_now):
            self._timers.pop(key, None)
            if self._rows.get(key) is row and self.visible() and self.investigations_on():
                self._tasks[key] = self.entry.async_create_background_task(
                    self.hass, self._run_investigation(row), "Sentient background investigation", eager_start=False,
                )
        self._timers[key] = async_track_point_in_utc_time(self.hass, wake, max(dt_util.utcnow(), _time(row["due"])))

    async def _run_investigation(self, row):
        from types import SimpleNamespace

        from homeassistant.core import Context

        from . import investigation, room_heating_history
        from .request_evidence import privacy_stamp

        key, rt = row["id"], self.entry.runtime_data
        stamp = privacy_stamp(rt)

        def current():
            return (self._rows.get(key) is row and self.visible() and self.investigations_on()
                    and privacy_stamp(rt) == stamp)

        def source_for(user):
            if user is None:
                return None
            source = self._investigation_source(row, user)
            return source if source and self._binding(source) == row["binding"] else None

        try:
            deadline = _time(row["deadline"])
            now = dt_util.utcnow()
            if now > deadline:
                self._end(key, "expired")
                return
            user = await self._investigation_user(row["owner"])
            if user is None or not current():
                return
            start, end = _time(row.get("window_start") or row["requested_at"]), _time(row["window_end"])
            anchor = None
            if row["question"] in ("availability", "availability_history"):
                source = source_for(user)
                if source is None:
                    return
                if now < end:
                    checkpoint = {**row, "checkpoint": 1, "due": end.isoformat()}
                    self._rows[key] = checkpoint
                    await self._persist_investigation(checkpoint)
                    return
                ledger = getattr(getattr(rt, "brain", None), "ledger", None)
                read, records = await asyncio.gather(
                    room_heating_history._read(self.hass, source, start, end),
                    investigation.scoped_history.ledger_rows(ledger, source.entity, start.timestamp(), end.timestamp()),
                )
                if not current() or source_for(await self._investigation_user(row["owner"])) != source or not current():
                    return
                read = room_heating_history._recheck(self.hass, source.entity, read)
                proof = investigation.availability_records(read, start, end)
                unavailable, usable = len(proof["unavailable"]), len(proof["observed"])
                status = "finished" if (unavailable or usable) and not read.issue else "incomplete"
                summary = (f"Recorder kept {unavailable} unavailable reports and {usable} usable reports in the window. "
                           "The reports cannot establish continuous availability between readings.")
                if read.issue:
                    summary += " Part of the window could not be verified."
                if ledger is not None and (not ledger.enabled or getattr(getattr(rt, "brain", None), "ledger", None) is not ledger):
                    records = None
                if proof["unavailable"]:
                    summary += f" Latest unavailable report at {room_heating_history._clock(proof['unavailable'][-1])}."
                if proof["observed"]:
                    summary += f" Latest usable report at {room_heating_history._clock(proof['observed'][-1])}."
                context, anchor = investigation.availability_context(source.entity, start, end, records, rt.timeline,
                                                                     proof["unavailable"])
                summary += context
            else:
                plan = investigation.Plan("electricity", "electricity use", "window", ("Energy dashboard grid import",))
                request = SimpleNamespace(context=Context(user_id=user.id), device_id=None, satellite_id=None)
                result = await investigation.async_investigate(self.hass, rt, request, plan,
                                                               energy_bounds=(_time(row["window_start"]), end))
                if not current() or not await self._investigation_user(row["owner"]) or not current():
                    return
                if isinstance(result, investigation.Finding):
                    status = "finished" if result.coverage[0].status == "available" else "incomplete"
                    # Only the aggregate grid conclusion, its coverage and its uncertainty survive.
                    summary = f"{result.report} {result.coverage[0].detail} {result.unknown}"
                else:
                    status, summary = "incomplete", "No authorised electricity evidence was available for this window."
                if status == "incomplete" and row["checkpoint"] == 0:
                    retry = max(dt_util.utcnow() + timedelta(minutes=1), end + timedelta(minutes=10))
                    if retry < deadline:
                        checkpoint = {**row, "checkpoint": 1, "due": retry.isoformat()}
                        self._rows[key] = checkpoint
                        await self._persist_investigation(checkpoint)
                        return
            if current():
                if dt_util.utcnow() > deadline:
                    self._end(key, "expired")
                else:
                    self._end(key, status, checkpoint=2, summary=summary[:800],
                              **({"timeline_anchor": anchor} if anchor else {}))
        except asyncio.CancelledError:
            raise
        except Exception:  # no provider strings, credentials or raw evidence in a task receipt
            if current():
                self._end(key, "incomplete", reason="unavailable")
        finally:
            if self._tasks.get(key) is asyncio.current_task():
                self._tasks.pop(key, None)
            if self._rows.get(key) is row:
                self._end(key, "cancelled", reason="interrupted")
            try:
                await self.async_flush()
            except OSError:
                _LOGGER.warning("Sentient could not save a background investigation receipt")
