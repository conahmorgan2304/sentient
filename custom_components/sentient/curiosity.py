"""Curiosity: ask about things it can't explain, and remember the answer.

Questions come from patterns Sentient can see but not explain:
* someone unnamed coming to the door on the same weekday, week after week;
* the overnight reflection, which may come up with one thing it's wondering about.

At most one question a day, in the daytime, out of quiet hours, only when someone's about and
nothing else has been said for a while, never with guests in. Each question is asked once. The
voice agent is told to save what it learns with sentient_remember, so every voice knows it.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, time, timedelta
import hashlib
import logging
import re
from typing import Any, Callable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .reasons import because
from .const import CONF_CURIOSITY, CONF_QUIET_START, DEFAULT_QUIET_START, DOMAIN

PRIVATE = re.compile(r"\b(who (was|were|is|are|came|visited)|visitors?|foot traffic|strangers?|where .* went)\b", re.I)

_LOGGER = logging.getLogger(__name__)

EARLIEST = time(10, 0)
QUIET_FOR = timedelta(minutes=10)  # nothing said for this long before asking
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _key(text: str) -> str:
    return hashlib.sha1(text.lower().encode()).hexdigest()[:8]


_FILLER = {"the", "a", "an", "is", "was", "were", "did", "do", "does", "you", "your", "it", "its", "at", "on", "in",
           "to", "of", "and", "or", "for", "this", "that", "there", "who", "what", "why", "when", "how", "any",
           "anyone", "someone", "something", "about", "know", "happen", "happened", "just", "earlier", "today",
           "yesterday", "morning", "night", "evening", "afternoon", "i", "me", "we", "us", "be", "been", "has", "have"}


def _content(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9:']+", text.lower()) if w not in _FILLER}


def _alike(a: set[str], b: set[str]) -> bool:
    return bool(a and b) and len(a & b) / len(a | b) >= 0.6


SAME_DEVICE_DAYS = 14  # one question about a device a fortnight, however it's worded
_DEVICE_DOMAINS = ("switch", "light", "climate", "fan", "cover", "lock", "media_player", "humidifier",
                   "water_heater", "vacuum", "input_boolean")


class Curiosity:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.curiosity")
        self.queue: list[dict[str, Any]] = []
        self.asked: dict[str, dict[str, Any]] = {}  # key -> {question, time}
        self.last_day: str | None = None
        self._unsub = None
        self._busy = False
        self._stopped = False

    async def async_start(self) -> None:
        self._stopped = False
        data = await self._store.async_load() or {}
        self.queue = data.get("queue", [])
        self.asked = data.get("asked", {})
        self.last_day = data.get("last_day")
        self._unsub = async_track_time_change(self.hass, self._tick, minute=list(range(0, 60, 15)), second=30)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"queue": self.queue, "asked": self.asked, "last_day": self.last_day}, 5
        )

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_CURIOSITY, True))

    def wonder(self, question: str, why: str = "", source: str = "", extra: str = "") -> bool:
        """Add something to ask about (once ever)."""
        question = " ".join((question or "").split())
        if len(question) < 8:
            return False
        if PRIVATE.search(question):
            return False  # never about who people are, who visited or where they went
        key = _key(question)
        if key in self.asked or any(q["key"] == key for q in self.queue):
            return False
        words = _content(question)
        if any(_alike(words, _content(a.get("question", ""))) for a in self.asked.values()) or any(
                _alike(words, _content(q["question"])) for q in self.queue):
            return False  # 13–14 Dec: the same 04:15 heater question, worded a little differently, two days running
        if (devices := self._devices(question)) and self._recently_asked_about(devices):
            # 18 Dec: "Was the living room heater turned on manually at around five to three?" after the same
            # heater at 04:15 on other days, worded too differently for the check above
            return False
        self.queue.append({"key": key, "question": question, "why": why, "source": source,
                           "added": dt_util.utcnow().isoformat(), **({"extra": extra} if extra else {})})
        del self.queue[:-5]  # only the freshest few
        self._save()
        return True

    def _devices(self, text: str) -> set[str]:
        """The devices a question names (by their names in Home Assistant), longest names first so "Living room
        heater" doesn't also count as the "Living room" speaker."""
        low = f" {' '.join(re.findall(r'[a-z0-9]+', text.lower()))} "
        found: list[tuple[str, str]] = []
        for state in self.hass.states.async_all(_DEVICE_DOMAINS):
            name = " ".join(re.findall(r"[a-z0-9]+", str(state.name or "").lower()))
            if len(name) >= 5 and f" {name} " in low:
                found.append((name, state.entity_id))
        found.sort(key=lambda f: -len(f[0]))
        kept: list[tuple[str, str]] = []
        for name, entity_id in found:
            if not any(f" {name} " in f" {longer} " for longer, _ in kept):
                kept.append((name, entity_id))
        return {entity_id for _, entity_id in kept}

    def _recently_asked_about(self, devices: set[str]) -> bool:
        cutoff = dt_util.utcnow() - timedelta(days=SAME_DEVICE_DAYS)
        for item in (*self.asked.values(), *self.queue):
            when = dt_util.parse_datetime(item.get("time") or item.get("added") or "")
            if when is not None and when >= cutoff and devices & self._devices(item.get("question", "")):
                return True
        return False

    def listing(self) -> dict[str, Any]:
        recent = sorted(self.asked.values(), key=lambda a: a.get("time", ""), reverse=True)
        recent = [a for a in recent if not a.get("dismissed")][:5]
        return {"wondering": [q["question"] for q in self.queue], "asked": [a["question"] for a in recent]}

    def dismiss(self, words: str) -> bool:
        needle = words.lower()
        before = len(self.queue)
        if not needle.strip():
            return False
        dismissed = [q for q in self.queue if needle in q["question"].lower()]
        for q in dismissed:
            self.asked[q["key"]] = {"question": q["question"], "time": dt_util.utcnow().isoformat(), "dismissed": True}
        self.queue = [q for q in self.queue if needle not in q["question"].lower()]
        if len(self.queue) != before:
            self._save()
            return True
        return False

    # ----- finding things to wonder about -----------------------------------------------
    def find_regular_callers(self) -> None:
        """Unnamed callers at the door on the same weekday, three of the last four weeks."""
        rt = self._rt()
        if rt is None:
            return
        cutoff = dt_util.utcnow() - timedelta(days=28)
        seen: Counter[tuple[int, int]] = Counter()
        weeks: dict[tuple[int, int], set[int]] = {}
        for v in rt.visitors.log:
            when = dt_util.parse_datetime(v.get("time") or "")
            if when is None or when < cutoff or v.get("name") or v.get("kind") == "delivery":
                continue
            local = dt_util.as_local(when)
            slot = (local.weekday(), local.hour // 3)  # same weekday, same part of the day
            weeks.setdefault(slot, set()).add(local.isocalendar().week)
            seen[slot] += 1
        for slot, wks in weeks.items():
            if len(wks) >= 3:
                day, part = slot
                start = part * 3
                when = f"{start % 12 or 12}{'am' if start < 12 else 'pm'}"
                self.wonder(
                    f"Someone's been coming to the door on {DAYS[day]}s, around {when}, for a few weeks now. "
                    "Do you know who that is?",
                    why="regular unnamed caller", source="visitors",
                )

    # ----- asking ----------------------------------------------------------------------------
    @callback
    def _tick(self, now: datetime) -> None:
        if self._stopped or not self.enabled:
            return
        local = dt_util.as_local(now)
        if local.minute == 0 and local.hour == 9:
            self.find_regular_callers()
        if not self.queue or self.last_day == local.date().isoformat() or local.time() < EARLIEST:
            return
        try:
            quiet = time.fromisoformat(self.options.get(CONF_QUIET_START) or DEFAULT_QUIET_START)
        except ValueError:
            quiet = time(21, 0)
        if (datetime.combine(local.date(), quiet) - datetime.combine(local.date(), local.time())) < timedelta(hours=1):
            return
        self.hass.async_create_task(self.async_ask(), eager_start=False)

    async def async_ask(self, force: bool = False) -> dict[str, Any]:
        if self._busy or self._stopped or (not force and not self.enabled):
            return {"asked": None, "why": "curiosity is off or already asking"}
        self._busy = True
        try:
            return await self._async_ask(force)
        finally:
            self._busy = False

    async def _async_ask(self, force: bool) -> dict[str, Any]:
        rt = self._rt()
        if rt is None or not self.queue:
            return {"asked": None, "why": "nothing to ask"}
        speech = rt.speech
        options = self.options
        stamp = (getattr(speech, '_privacy_generation', 0), getattr(speech, '_guest_generation', 0))
        if not force:
            if self.last_day == dt_util.now().date().isoformat():
                return {"asked": None, "why": "already asked today"}
            if speech.guest_mode or speech.quiet_now():
                return {"asked": None, "why": "not a good time"}
            if rt.tracker.best_area() is None:
                return {"asked": None, "why": "nobody about"}
            said = speech._said[0][0] if speech._said else None
            if said and dt_util.utcnow() - said < QUIET_FOR:
                return {"asked": None, "why": "just spoke"}
        item = self.queue[0]
        if PRIVATE.search(item["question"]):
            self.dismiss(item["question"])
            return {"asked": None, "why": "the question was private"}
        with because(f"I was curious: {item['why']}" if item.get("why") else None):
            result = await speech.async_ask(
                item["question"], "low" if not force else "normal", source="curious",
                extra_prompt=(
                    "You asked because you were curious. When they answer, save what you learned with "
                    "sentient_remember as one plain, durable fact (category fact) — e.g. 'The Tuesday morning "
                    "caller is the window cleaner.' Then thank them in a few words. If they don't know or would "
                    "rather not say, just say no problem and save nothing. If you were checking something you worked "
                    "out and they say it's wrong, use sentient_correction to record the correction. "
                    "Keep the answer scoped to the question and never infer an action from it."
                ) + (" " + item["extra"] if item.get("extra") else ""),
            )
        if (self._stopped or self.options is not options or (not force and not self.enabled)
                or stamp != (getattr(speech, '_privacy_generation', 0), getattr(speech, '_guest_generation', 0))
                or not self.queue or self.queue[0] is not item):
            return {"asked": None, "why": "the question was invalidated while asking"}
        if not result.spoken:
            return {"asked": None, "why": result.reason}
        self.queue.pop(0)
        self.asked[item["key"]] = {"question": item["question"], "time": dt_util.utcnow().isoformat()}
        self.last_day = dt_util.now().date().isoformat()
        self._save()
        rt.timeline.add("mind", item["question"], "asked out of curiosity")
        return {"asked": item["question"]}
