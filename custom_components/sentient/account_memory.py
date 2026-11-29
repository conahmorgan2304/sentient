"""Account-scoped memories for trusted external apps and signed-in Assist."""

from __future__ import annotations

import asyncio
from http import HTTPStatus
from uuid import uuid4

from aiohttp import web
from homeassistant.components.http import HomeAssistantView, KEY_HASS, KEY_HASS_USER
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import DOMAIN, MEMORY_CATEGORIES
from .memory import _identity, _words
from .storage import RecoveryStore

MAX_MEMORIES = 500
MAX_BATCH = 100
MAX_TEXT = 1000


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
        if query:
            terms = _words(query[:MAX_TEXT])
            matches = [(len(terms & _words(m["text"])), m) for m in items]
            matches.sort(key=lambda hit: (hit[0], hit[1]["created"]), reverse=True)
            items = [memory for score, memory in matches if score][:25]
        return {"version": 1, "memories": items}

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
            if len(items) > MAX_MEMORIES:
                raise ValueError("The personal memory store is full.")
            if added:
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


class AccountMemoryView(HomeAssistantView):
    url = "/api/sentient/memories"
    name = "api:sentient:account_memory"
    extra_urls = ["/api/sentient/memories/{memory_id}"]
    requires_auth = True

    @staticmethod
    def _access(request):
        user = request[KEY_HASS_USER]
        if not user.is_active or user.system_generated:
            raise web.HTTPForbidden()
        hass = request.app[KEY_HASS]
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries or not entries[0].runtime_data.options.get("personal_memory_api"):
            raise web.HTTPNotFound()
        return entries[0].runtime_data.account_memory, user.id

    def _private(self, data, status=HTTPStatus.OK):
        response = self.json(data, status_code=status)
        response.headers["Cache-Control"] = "no-store"
        return response

    async def get(self, request, memory_id=None):
        memory, user_id = self._access(request)
        if memory_id is not None:
            raise web.HTTPMethodNotAllowed("GET", ["DELETE"])
        return self._private(await memory.async_read(user_id, request.query.get("q")))

    async def post(self, request, memory_id=None):
        memory, user_id = self._access(request)
        if memory_id is not None:
            raise web.HTTPMethodNotAllowed("POST", ["DELETE"])
        try:
            data = await request.json()
            result = await memory.async_import(user_id, data)
        except ValueError as err:
            return self._private({"error": str(err)}, HTTPStatus.BAD_REQUEST)
        return self._private(result, HTTPStatus.CREATED)

    async def delete(self, request, memory_id=None):
        memory, user_id = self._access(request)
        if memory_id is None:
            raise web.HTTPMethodNotAllowed("DELETE", ["GET", "POST"])
        if not await memory.async_delete(user_id, memory_id):
            raise web.HTTPNotFound()
        return self._private({"deleted": True})
