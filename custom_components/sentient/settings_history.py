"""Settings change history with undo.

Sentient has over 360 settings, changed from the Settings page, by voice ("turn off the camera pop-ups") and by its
own set-up wizard. Nothing said what had changed, when, or how to put it back: after a change that made the house
worse, the only way back was to remember the old value.

Every change to a Settings field (except password values) is now kept (the last 50): when, where it came from (the Settings page and who, by
voice, the set-up wizard, an undo, a restored backup), and each field's value before and after. "Undo" puts back the values from before, for
each field that hasn't been changed again since (those are left and named). Undoing is itself a change, so it can be
undone too.

Restoring a backup (Settings → Backup) is kept like any other change, so a restore can be undone the same way.

Only Settings fields are kept: not dashboards' layouts, learned notes or anything else stored with the settings.
Admins only. Settings → "Recent changes" (always there; nothing optional runs).
"""

from __future__ import annotations

import json
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_TANDOOR_TOKEN, DOMAIN

KEEP = 50
MAX_VALUE = 4000  # characters of JSON; a bigger value is listed as changed but can't be put back from here

# Where the change being saved came from: set by whatever saves the options, read by the options listener
CHANGED_BY: ContextVar[dict[str, Any] | None] = ContextVar("sentient_settings_changed_by", default=None)


@contextmanager
def changed_by(source: str, user: str | None = None, group: str | None = None):
    """Mark the options saved inside this block as coming from *source* ("settings", "voice", "wizard", "undo",
    "restore"). Home Assistant runs the options listener as a task started during the save, so it sees this."""
    token = CHANGED_BY.set({"source": source, "user": user, "group": group})
    try:
        yield
    finally:
        CHANGED_BY.reset(token)


def _fits(value: Any) -> bool:
    try:
        return len(json.dumps(value, default=str)) <= MAX_VALUE
    except (TypeError, ValueError):
        return False


@cache
def _passwords() -> frozenset[str]:
    """Keep the legacy key protected even if the corresponding selector is retired."""
    from .websocket import _all_fields

    keys = {key for key, (_, field) in _all_fields().items() if getattr(field, "config", {}).get("type") == "password"}
    return frozenset(keys | {CONF_TANDOOR_TOKEN})


def _clean(item: dict[str, Any]) -> dict[str, Any]:
    return {**item, "changes": [{"key": c["key"], "redacted": True} if c["key"] in _passwords() else c
                                for c in item["changes"] if isinstance(c, dict) and isinstance(c.get("key"), str)]}


def fields() -> set[str]:
    from .websocket import _all_fields

    return set(_all_fields())


class SettingsHistory:
    def __init__(self, hass: HomeAssistant, entry_id: str | None) -> None:
        self.hass = hass
        self.items: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self._store: Store[dict[str, Any]] | None = (
            Store(hass, 1, f"{DOMAIN}.{entry_id}.settings_history", private=True) if entry_id else None)
        self._next = 1

    async def async_load(self) -> None:
        if self._store is None:
            return
        data = await self._store.async_load() or {}
        for item in (data.get("items") or [])[-KEEP:]:
            if isinstance(item, dict) and isinstance(item.get("changes"), list):
                self.items.append(_clean(item))
        if list(self.items) != data.get("items", []):
            await self.async_save()  # discard legacy password values on disk as well
        self._next = max([int(i.get("id", 0)) for i in self.items] + [0]) + 1

    async def async_save(self) -> None:
        if self._store is not None:
            await self._store.async_save({"items": [_clean(i) for i in self.items]})

    def record(self, old: dict[str, Any], new: dict[str, Any], changed: set[str]) -> dict[str, Any] | None:
        """Keep one change: the Settings fields among *changed*, with their values before and after."""
        known = fields()
        keys = sorted(k for k in changed if k in known)
        if not keys:
            return None
        by = CHANGED_BY.get() or {"source": "other"}
        changes = []
        for key in keys:
            if key in _passwords():
                changes.append({"key": key, "redacted": True})
                continue
            before, after = old.get(key), new.get(key)
            row = {"key": key, "before": before, "after": after}
            if not (_fits(before) and _fits(after)):
                row = {"key": key, "too_big": True}
            changes.append(row)
        item = {"id": self._next, "time": dt_util.utcnow().isoformat(), "source": by.get("source", "other"),
                "user": by.get("user"), "group": by.get("group"), "changes": changes}
        self._next += 1
        self.items.append(item)
        return item

    def listing(self, limit: int = KEEP) -> list[dict[str, Any]]:
        return [_clean(i) for i in list(reversed(self.items))[:limit]]

    def find(self, item_id: int) -> dict[str, Any] | None:
        return next((i for i in self.items if i.get("id") == item_id), None)

    def later_fields(self, item_id: int) -> set[str]:
        """Fields touched after this record, even if their values later returned."""
        return {change["key"] for item in self.items if item["id"] > item_id
                for change in item["changes"]}


def undo_options(item: dict[str, Any], current: dict[str, Any],
                 first_setup: set[str] | frozenset[str] = frozenset(),
                 *, later: set[str] | frozenset[str] = frozenset()) -> tuple[dict[str, Any], list[str], list[str]]:
    """The options with *item*'s changes put back, the keys restored, and the keys left because they changed since.

    A field that had no value before is removed again, or set to None when first-time setup stored one (*first_setup*),
    which hides it the way the Settings page does."""
    options = dict(current)
    restored, skipped = [], []
    for change in item.get("changes", []):
        key = change["key"]
        if (key in later or key in _passwords() or change.get("redacted") or change.get("too_big")
                or current.get(key) != change.get("after")):
            skipped.append(key)
            continue
        if change.get("before") is None:
            if key in first_setup:
                options[key] = None
            else:
                options.pop(key, None)
        else:
            options[key] = change["before"]
        restored.append(key)
    return options, restored, skipped
