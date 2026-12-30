"""Ideas: what the background thinker and self-repair would do, waiting for a yes.

One short list, whoever had the idea. Each one says what it would do and the evidence behind it, and waits on the
Mind page (and for "any ideas?" by voice). Nothing is done without a yes. A no is remembered for a month. What was done
is kept with what it replaced, so it can be put back, and with whether it helped once that has been checked.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

MAX_OPEN = 4
MAX_AGE = timedelta(days=7)  # an idea still true after this is had again, with fresh evidence
ASK_AGAIN_AFTER = timedelta(days=30)
KEEP_DONE = 40

Handler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class Ideas:
    def __init__(self, hass: HomeAssistant, entry_id: str, rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.ideas")
        self.open: list[dict[str, Any]] = []
        self.declined: dict[str, str] = {}
        self.done: list[dict[str, Any]] = []
        self._do: dict[str, Handler] = {}
        self._undo: dict[str, Handler] = {}
        self._busy: set[str] = set()
        self.freedom: Any = None  # set by the runtime: how much of this it may do without asking

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.open = [i for i in data.get("open") or [] if self._valid(i)]
        self.declined = dict(data.get("declined") or {})
        self.done = [d for d in data.get("done") or [] if isinstance(d, dict) and d.get("id") and d.get("kind")]

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 2)

    def _data(self) -> dict[str, Any]:
        return {"open": self.open, "declined": self.declined, "done": self.done[-KEEP_DONE:]}

    async def async_flush(self) -> None:
        await self._store.async_save(self._data())

    def handle(self, kind: str, do: Handler, undo: Handler | None = None) -> None:
        """What a yes (and a "put that back") does for one kind of idea."""
        self._do[kind] = do
        if undo is not None:
            self._undo[kind] = undo

    @staticmethod
    def _valid(item: Any) -> bool:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("id", "kind", "change", "because", "made")):
            return False
        made = dt_util.parse_datetime(item["made"])
        return made is not None and dt_util.utcnow() - dt_util.as_utc(made) < MAX_AGE

    # ----- having them ------------------------------------------------------------------------
    def wanted(self, idea_id: str) -> bool:
        """False while it's already waiting, or was turned down in the last month."""
        if any(i["id"] == idea_id for i in self.open):
            return False
        when = dt_util.parse_datetime(self.declined.get(idea_id) or "")
        return when is None or dt_util.utcnow() - when >= ASK_AGAIN_AFTER

    def add(self, idea_id: str, kind: str, change: str, because: str, data: dict[str, Any]) -> bool:
        self.open = [i for i in self.open if self._valid(i)]
        if len(self.open) >= MAX_OPEN or not self.wanted(idea_id):
            return False
        self.open.append({"id": idea_id, "kind": kind, "change": change, "because": because, "data": data,
                          "made": dt_util.utcnow().isoformat()})
        self._note(f"I have an idea: {change[0].lower()}{change[1:]}", f"because {because}")
        self._save()
        return True

    def replace(self, idea_id: str, kind: str, change: str, because: str, data: dict[str, Any]) -> None:
        """One somebody asked for: it takes the place of an earlier version, and is never left out for want of room."""
        self.open = [i for i in self.open if self._valid(i) and i["id"] != idea_id]
        self.open.append({"id": idea_id, "kind": kind, "change": change, "because": because, "data": data,
                          "made": dt_util.utcnow().isoformat()})
        self._note(f"I have an idea: {change[0].lower()}{change[1:]}", f"because {because}")
        self._save()

    def drop(self, kinds: set[str], keep: set[str] | None = None) -> None:
        """Let go of waiting ideas of these kinds that no longer apply (or whose feature was switched off)."""
        left = [i for i in self.open if i["kind"] not in kinds or i["id"] in (keep or set())]
        if len(left) != len(self.open):
            self.open = left
            self._save()

    def listing(self) -> list[dict[str, Any]]:
        return [{k: i[k] for k in ("id", "change", "because")} for i in self.open if self._valid(i)]

    # ----- answering --------------------------------------------------------------------------
    async def async_answer(self, idea_id: str, yes: bool) -> dict[str, Any]:
        item = next((i for i in self.open if i["id"] == idea_id and self._valid(i)), None)
        if item is None or idea_id in self._busy:
            return {"error": "That suggestion has gone — it may already have been answered"}
        if not yes:
            self.open.remove(item)
            self.declined[idea_id] = dt_util.utcnow().isoformat()
            self._note(f"Left as it is: {item['change'][0].lower()}{item['change'][1:]}", "you said no")
            if self.freedom is not None:
                self.freedom.no(item["kind"])
            self._save()
            return {"changed": False}
        return await self.async_do(item)

    def level(self, kind: str) -> str:
        return self.freedom.level(kind) if self.freedom is not None else "suggest"

    async def async_by_itself(self, idea_id: str) -> bool:
        """Do a waiting one without asking, when that type of job has earned it. It can still be put back."""
        item = next((i for i in self.open if i["id"] == idea_id and self._valid(i)), None)
        if item is None or idea_id in self._busy or self.level(item["kind"]) != "do":
            return False
        return bool((await self.async_do({**item, "by_itself": True})).get("changed"))

    async def async_do(self, item: dict[str, Any]) -> dict[str, Any]:
        """Carry one out. It leaves the list only once it's settled, and what it replaced is kept."""
        idea_id = item["id"]
        self._busy.add(idea_id)
        try:
            result = await self._do[item["kind"]](item["data"])
        except Exception as err:  # noqa: BLE001 - reported to whoever said yes
            _LOGGER.warning("Sentient couldn't carry out an idea (%s)", item["kind"], exc_info=True)
            result = {"error": f"It didn't work: {err}"}
        finally:
            self._busy.discard(idea_id)
        self.open = [i for i in self.open if i["id"] != idea_id]
        if "error" in result:
            self._note(f"Couldn't do it: {item['change'][0].lower()}{item['change'][1:]}", result["error"])
            self._save()
            return result
        self.done.append({"id": idea_id, "kind": item["kind"], "change": item["change"], "data": item["data"],
                          "undo": result.get("undo"), "time": dt_util.utcnow().isoformat(), "outcome": None,
                          "by_itself": bool(item.get("by_itself"))})
        self.done = self.done[-KEEP_DONE:]
        self._note(f"Done: {item['change'][0].lower()}{item['change'][1:]}", result.get("note") or ("by myself: this has gone well before" if item.get("by_itself") else "you said yes"))
        self._save()
        return {"changed": True, **({"note": result["note"]} if result.get("note") else {})}

    def record(self, kind: str, change: str, data: dict[str, Any], undo: dict[str, Any]) -> None:
        """Something a person asked for outright and has already been done: kept so it can be put back."""
        now = dt_util.utcnow().isoformat()
        self.done.append({"id": f"{kind}:{data.get('automation')}:{now}", "kind": kind, "change": change, "data": data,
                          "undo": undo, "time": now, "outcome": None, "by_itself": False})
        self.done = self.done[-KEEP_DONE:]
        self._note(change, "you asked, and it can be put back")
        self._save()

    def undoable(self) -> list[dict[str, Any]]:
        """Newest first: what can still be put back."""
        return [d for d in reversed(self.done) if d.get("undo") is not None and d["kind"] in self._undo]

    async def async_undo(self, idea_id: str | None = None) -> dict[str, Any]:
        item = next((d for d in self.undoable() if idea_id in (None, d["id"])), None)
        if item is None:
            return {"error": "There's nothing of mine to put back"}
        try:
            result = await self._undo[item["kind"]](item["undo"])
        except Exception as err:  # noqa: BLE001
            return {"error": f"I couldn't put it back: {err}"}
        if "error" in result:
            return result
        item["undo"] = None
        item["outcome"] = "put back"
        self.declined[item["id"]] = dt_util.utcnow().isoformat()  # put back: not suggested again for a month
        self._note(f"Put back: {item['change'][0].lower()}{item['change'][1:]}", "you asked")
        if self.freedom is not None:
            self.freedom.bad(item["kind"], "you put one back")
        self._save()
        return {"changed": True, "put_back": item["change"]}

    def settle(self, item: dict[str, Any], outcome: str, why: str) -> None:
        """What came of something that was done, once it could be told."""
        item["outcome"] = outcome
        if outcome == "unverified":
            # Missing evidence is neither success nor failure, and cannot train autonomy.
            self._note(f"Outcome unverified: {item['change'][0].lower()}{item['change'][1:]}", why)
        else:
            if self.freedom is not None:
                (self.freedom.good if outcome == "helped" else self.freedom.bad)(item["kind"], why)
            self._note(f"{'It helped' if outcome == 'helped' else 'It did not help'}: {item['change'][0].lower()}{item['change'][1:]}", why)
        self._save()

    def results(self) -> dict[str, int]:
        out = {"done": len(self.done)}
        for item in self.done:
            if item.get("outcome"):
                out[item["outcome"]] = out.get(item["outcome"], 0) + 1
        return out

    def _note(self, text: str, why: str) -> None:
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("mind", text, why)
