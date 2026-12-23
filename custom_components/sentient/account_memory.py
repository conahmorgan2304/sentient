"""Account-scoped memories for trusted external apps and signed-in Assist."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from homeassistant.components import websocket_api
from homeassistant.helpers import config_validation as cv
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import ACCOUNT_MEMORY_DEFAULT_LIMIT, ACCOUNT_MEMORY_MAX_LIMIT, DOMAIN, MEMORY_CATEGORIES
from .memory import _identity, _words
from .numeric import finite_float
from .storage import RecoveryStore

MAX_BATCH = 100
MAX_TEXT = 1000


def _snapshot(items: list[dict], query: str | None) -> dict:
    if query:
        terms = _words(query[:MAX_TEXT])
        matches = [(len(terms & _words(m["text"])), m) for m in items]
        matches.sort(key=lambda hit: (hit[0], hit[1]["created"]), reverse=True)
        items = [memory for score, memory in matches if score][:25]
    return {"version": 1, "memories": items}


def shared_snapshot(runtime, query: str | None) -> dict:
    if not runtime.options.get("shared_memory_api"):
        raise HomeAssistantError("The shared memory API is switched off.")
    items = [{"id": item.id, "text": item.text, "category": item.category, "created": item.created}
             for item in runtime.memory.household() if item.owner is None]
    return _snapshot(items, query)


class AccountMemory:
    def __init__(self, hass, entry_id: str, runtime) -> None:
        self.runtime = runtime
        self.store = RecoveryStore(hass, 1, f"sentient.{entry_id}.account_memory", private=True, atomic_writes=True)
        self._items = None
        self._lock = asyncio.Lock()
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True

    def _check(self) -> None:
        if self._stopped or not self.runtime.options.get("personal_memory_api"):
            raise HomeAssistantError("The Sentient memory API is switched off.")

    async def _load(self) -> dict:
        self._check()
        if self._items is None:
            self._items = (await self.store.async_load() or {}).get("accounts", {})
        self._check()
        return self._items

    async def _save(self, all_items: dict, user_id: str, items: list[dict]) -> None:
        self._check()
        updated = {**all_items, user_id: items}
        try:
            await self.store.async_save({"accounts": updated})
        except OSError as err:
            raise HomeAssistantError("Sentient could not save the memories.") from err
        self._items = updated

    async def async_read(self, user_id: str, query: str | None = None) -> dict:
        async with self._lock:
            all_items = await self._load()
            items = list(all_items.get(user_id) or [])
        return _snapshot(items, query)

    async def async_import(self, user_id: str, payload: dict) -> dict:
        if not isinstance(payload, dict) or type(payload.get("version")) is not int or payload["version"] != 1:
            raise ValueError("Use the memory export format with version 1.")
        rows = payload.get("memories")
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BATCH:
            raise ValueError(f"Supply 1 to {MAX_BATCH} memories per request.")
        incoming = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                raise ValueError("Every memory needs text.")
            text = " ".join(row["text"].split())
            category = row.get("category", "fact")
            if not 1 <= len(text) <= MAX_TEXT or not isinstance(category, str) or category not in MEMORY_CATEGORIES:
                raise ValueError("A memory has an invalid category or text length.")
            created = row.get("created")
            if created is not None:
                try:
                    if not isinstance(created, str) or (date := dt_util.parse_datetime(created)) is None or not date.tzinfo:
                        raise ValueError
                    created = dt_util.as_utc(date).isoformat()
                except (TypeError, ValueError, OverflowError) as err:
                    raise ValueError("Use a timestamp with a timezone for created.") from err
            memory = {
                "id": uuid4().hex, "text": text, "category": category,
                "created": created or dt_util.utcnow().isoformat(),
            }
            incoming.append(memory)
        async with self._lock:
            all_items = await self._load()
            items = list(all_items.get(user_id) or [])
            known = {(m["category"], _identity(m["text"])) for m in items}
            added = []
            for memory in incoming:
                key = (memory["category"], _identity(memory["text"]))
                if key not in known:
                    items.append(memory)
                    known.add(key)
                    added.append(memory)
            if added:
                limit = finite_float(self.runtime.options.get("personal_memory_limit"))
                if limit is None or not 1 <= limit <= ACCOUNT_MEMORY_MAX_LIMIT:
                    limit = ACCOUNT_MEMORY_DEFAULT_LIMIT
                if len(items) > int(limit):
                    raise ValueError(f"The personal memory store is full (limit: {int(limit)} per account).")
                await self._save(all_items, user_id, items)
        return {"added": len(added), "memories": added}

    async def async_delete(self, user_id: str, memory_id: str) -> bool:
        async with self._lock:
            all_items = await self._load()
            items = all_items.get(user_id) or []
            remaining = [m for m in items if m["id"] != memory_id]
            if len(remaining) == len(items):
                return False
            await self._save(all_items, user_id, remaining)
        return True


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/personal_memory",
    vol.Required("action"): vol.In(("export", "search", "import", "delete")),
    vol.Optional("query"): vol.All(cv.string, vol.Length(min=1, max=MAX_TEXT)),
    vol.Optional("version"): int,
    vol.Optional("memories"): [dict],
    vol.Optional("memory_id"): vol.All(cv.string, vol.Length(min=1, max=32)),
})
@websocket_api.async_response
async def ws_account_memory(hass, connection, msg) -> None:
    """Exchange the signed-in caller's own memories over Home Assistant's API."""
    user = connection.user
    if not user.is_active or user.system_generated:
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Sign in with a personal account.")
        return
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries or not entries[0].runtime_data.options.get("personal_memory_api"):
        connection.send_error(msg["id"], "disabled", "The Sentient memory API is switched off.")
        return
    memory = entries[0].runtime_data.account_memory
    action = msg["action"]
    try:
        if action == "import":
            result = await memory.async_import(user.id, msg)
        elif action == "delete":
            if not msg.get("memory_id") or not await memory.async_delete(user.id, msg["memory_id"]):
                connection.send_error(msg["id"], "not_found", "No matching personal memory.")
                return
            result = {"deleted": True}
        else:
            query = msg.get("query") if action == "search" else None
            if action == "search" and not query:
                raise ValueError("Supply a query for memory search.")
            result = await memory.async_read(user.id, query)
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
        return
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "unavailable", str(err))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/shared_memory",
    vol.Required("action"): vol.In(("export", "search")),
    vol.Optional("query"): vol.All(cv.string, vol.Length(min=1, max=MAX_TEXT)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_shared_memory(hass, connection, msg) -> None:
    """Read shared memories through the authenticated Home Assistant API."""
    if not connection.user.is_active or connection.user.system_generated:
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Sign in with a personal administrator account.")
        return
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries or not entries[0].runtime_data.options.get("shared_memory_api"):
        connection.send_error(msg["id"], "disabled", "The shared memory API is switched off.")
        return
    query = msg.get("query") if msg["action"] == "search" else None
    if msg["action"] == "search" and not query:
        connection.send_error(msg["id"], "invalid_format", "Supply a query for memory search.")
        return
    connection.send_result(msg["id"], shared_snapshot(entries[0].runtime_data, query))
