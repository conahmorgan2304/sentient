"""How people like it: the brightness and temperature they choose, learned from what they set. Plain rules, no AI.

Memory holds what people *say* they like. Most of what a house could know about its people is never said: the lamp goes
to about 40% every evening, the heating to 20 when it's put up. Each time someone picks a level themselves (on a
dashboard, or by voice with a number in it) and still has it five minutes later, that's one choice. Four or more, on
three or more days, near this time of day and close to each other, is what they usually choose.

* It's given to the voice when a light or the heating is asked for without a level ("a bit brighter", "warm it up"), as
  something to go by. A level someone says always wins, and nothing is changed by itself.
* What Sentient, an automation or a script set never counts, nor a level the AI made up, so it can't learn from itself.
* When a voice was recognised and "Speaker-aware memories" is on, that person's own choices come first.
* Every new choice is checked against what would have been said beforehand. A light where that's wrong more often than
  right is left out until it settles.

Setting "Learn how people like it" (Settings → Mind, on by default). Off: nothing is learned or used, and what was
learned is deleted. "Forget the last hours" forgets the choices made in them; nothing is learned with guests in.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import re
from statistics import median
from typing import Any

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .numeric import finite_float

CONF_TASTES = "learn_levels"
SETTLED = 300  # seconds a choice has to last
KEEP = timedelta(days=60)
MOST = 60  # choices kept for one device
NEAR = 180  # minutes either side of now
MIN_CHOICES, MIN_DAYS = 4, 3
CLOSE = {"light": 12.0, "climate": 1.0}  # percent, degrees: near enough to be the same choice
_NUMBER = re.compile(r"\d|\b(?:ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|half|full|"
                     r"(?:thir|four|fif|six|seven|eigh|nine)teen|maximum|minimum)\b", re.I)
_QUESTION = re.compile(r"^\s*(?:is|are|was|were|what|why|who|when|where|which|did|does|has|have|how)\b", re.I)
_ABOUT = {"light": re.compile(r"\b(?:lights?|lamps?|bright\w*|dim\w*|dark\w*|lighting)\b", re.I),
          "climate": re.compile(r"\b(?:heat\w*|warm\w*|cold|chilly|freezing|temperature|thermostat|radiators?|cosy|cool\w*)\b", re.I)}


def level_of(domain: str, state: Any) -> float | None:
    if state is None:
        return None
    if domain == "light":
        value = finite_float(state.attributes.get("brightness"))
        return None if value is None else round(value / 2.55)
    return finite_float(state.attributes.get("temperature"))


def _chosen(domain: str, service: str, data: dict[str, Any]) -> float | None:
    if domain == "light" and service == "turn_on":
        if (pct := finite_float(data.get("brightness_pct"))) is not None:
            return pct if pct > 0 else None
        raw = finite_float(data.get("brightness"))
        return round(raw / 2.55) if raw else None
    if domain == "climate" and service == "set_temperature":
        return finite_float(data.get("temperature"))
    return None


class Tastes:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt: Callable[[], Any]) -> None:
        self.hass, self.options, self._rt = hass, options, rt
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.tastes", private=True)
        self.choices: dict[str, list[dict[str, Any]]] = {}  # entity -> [{t, v, who, right}], oldest first
        self._waiting: dict[str, Callable[[], None]] = {}
        self._unsub: Callable[[], None] | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_TASTES, True))

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.choices = {e: [c for c in rows if isinstance(c, dict) and "t" in c and "v" in c]
                        for e, rows in (data.get("choices") or {}).items()}
        self.configure()

    def configure(self) -> None:
        if self.enabled:
            if self._unsub is None:
                self._unsub = self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._service)
            return
        self.async_stop()
        if self.choices:
            self.choices = {}
            self._save()

    @callback
    def async_stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        for cancel in self._waiting.values():
            cancel()
        self._waiting.clear()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"choices": self.choices}, 30)

    def forget(self, since: float, until: float | None = None) -> None:
        for cancel in self._waiting.values():
            cancel()
        self._waiting.clear()
        kept = {e: [c for c in rows if c["t"] < since or (until is not None and c["t"] > until)] for e, rows in self.choices.items()}
        self.choices = {e: rows for e, rows in kept.items() if rows}
        self._save()

    # ----- people profiles (members.py) -----------------------------------------------------------
    def rename(self, old: set[str], new: str) -> None:
        changed = False
        for rows in self.choices.values():
            for c in rows:
                if c.get("who") in old and c["who"] != new:
                    c["who"], changed = new, True
        if changed:
            self._save()

    def drop(self, who: set[str]) -> int:
        """Delete what these names chose, waiting ones too. Returns how many choices went."""
        for cancel in self._waiting.values():
            cancel()
        self._waiting.clear()
        before = sum(map(len, self.choices.values()))
        self.choices = {e: kept for e, rows in self.choices.items() if (kept := [c for c in rows if c.get("who") not in who])}
        gone = before - sum(map(len, self.choices.values()))
        if gone:
            self._save()
        return gone

    def held_for(self, who: str) -> list[dict[str, Any]]:
        """The levels this person has chosen lately, for their page: one line a device."""
        out = []
        for entity_id, rows in self.choices.items():
            if mine := [c for c in rows if c.get("who") == who]:
                state = self.hass.states.get(entity_id)
                out.append({"name": state.name if state is not None else entity_id, "level": round(median([c["v"] for c in mine]), 1),
                            "unit": "%" if entity_id.startswith("light.") else "°", "times": len(mine)})
        return sorted(out, key=lambda o: -o["times"])

    # ----- learning -----------------------------------------------------------------------------
    @callback
    def _service(self, event: Event) -> None:
        domain, service = event.data.get("domain"), event.data.get("service")
        if domain not in CLOSE:
            return
        data = dict(event.data.get("service_data") or {})
        value = _chosen(domain, service, data)
        rt = self._rt()
        if rt is None:
            return
        from .verify import targets

        found = targets(self.hass, domain, service, data)
        for entity_id in found:  # whatever is set now, an earlier choice didn't last
            if cancel := self._waiting.pop(entity_id, None):
                cancel()
        if value is None or not found or len(found) > 6 or rt.speech.guest_mode or not self._persons(rt, event):
            return
        who = self._speaker()
        for entity_id in found:
            self._waiting[entity_id] = async_call_later(self.hass, SETTLED, self._settled(entity_id, value, who))

    def _persons(self, rt: Any, event: Event) -> bool:
        """Whether a person picked this level themselves."""
        from .focus import current_request

        ledger = getattr(getattr(rt, "brain", None), "ledger", None)
        cause = ledger.cause_of(event.context)[0] if ledger is not None else None
        if (request := current_request.get()) or cause == "voice":
            return bool(_NUMBER.search(request or ""))  # otherwise the AI picked it
        if cause in ("sentient", "automation", "script"):
            return False
        return bool(event.context.user_id and event.context.parent_id is None)

    def _speaker(self) -> str | None:
        from . import voice_id

        from .members import CURRENT, UNSURE, active

        if active(self.hass) is not None:  # usual levels are everyday things: a likely match is enough
            turn = CURRENT.get()
            return turn.member.key if turn is not None and turn.member is not None and turn.level != UNSURE else None
        speaker = voice_id.current_speaker.get()
        if not self.options.get("speaker_memories") or speaker is None or speaker is voice_id.UNKNOWN_SPEAKER:
            return None
        return (voice_id.name_of(speaker) or "").casefold() or None

    def _settled(self, entity_id: str, value: float, who: str | None):
        @callback
        def keep(_now) -> None:
            self._waiting.pop(entity_id, None)
            domain = entity_id.split(".", 1)[0]
            level = level_of(domain, self.hass.states.get(entity_id))
            rt = self._rt()
            if level is None or abs(level - value) > CLOSE[domain] / 4 or rt is None or rt.speech.guest_mode:
                return
            before = self._worked_out(entity_id, who)
            now = dt_util.utcnow()
            oldest = (now - KEEP).timestamp()
            row = {"t": now.timestamp(), "v": value, "who": who,
                   "right": None if before is None else abs(before["level"] - value) <= CLOSE[domain]}
            self.choices[entity_id] = [c for c in self.choices.get(entity_id, []) if c["t"] >= oldest][-(MOST - 1):] + [row]
            self._save()

        return keep

    # ----- what they usually choose -------------------------------------------------------------
    def _worked_out(self, entity_id: str, who: str | None = None) -> dict[str, Any] | None:
        now = dt_util.now()
        minute, oldest = now.hour * 60 + now.minute, (now - KEEP).timestamp()
        near = []
        for c in self.choices.get(entity_id, []):
            when = dt_util.as_local(dt_util.utc_from_timestamp(c["t"]))
            gap = abs(when.hour * 60 + when.minute - minute)
            if c["t"] >= oldest and min(gap, 1440 - gap) <= NEAR:
                near.append((c, when.date()))
        for rows, name in (([n for n in near if who and n[0]["who"] == who], who), (near, None)):
            if len(rows) < MIN_CHOICES or len({day for _, day in rows}) < MIN_DAYS:
                continue
            level = median([c["v"] for c, _ in rows])
            close = sum(abs(c["v"] - level) <= CLOSE[entity_id.split(".", 1)[0]] for c, _ in rows)
            if close >= 0.7 * len(rows):
                return {"level": level, "times": len(rows), "who": name}
        return None

    def usual(self, entity_id: str, who: str | None = None) -> dict[str, Any] | None:
        """The level usually chosen around now, when there's enough to go on and it has been right more often than not."""
        checked = [c["right"] for c in self.choices.get(entity_id, []) if c.get("right") is not None][-10:]
        if not self.enabled or (len(checked) >= 4 and sum(checked) * 2 <= len(checked)):
            return None
        return self._worked_out(entity_id, who)

    def _say(self, entity_id: str, level: float) -> str:
        state = self.hass.states.get(entity_id)
        name = state.name if state is not None else entity_id
        return f"{name} {level:g}{'%' if entity_id.startswith('light.') else ' degrees'}"

    def prompt_line(self, asked: str, room: str | None = None) -> str | None:
        """For a request about a light or the heating with no level in it."""
        if not self.enabled or not self.choices or not asked or _NUMBER.search(asked) or _QUESTION.search(asked):
            return None
        rt = self._rt()
        if rt is None or rt.speech.guest_mode:
            return None
        links = rt.memory.links_for(asked)
        wanted = [e for e in links if e in self.choices]
        if not wanted:
            from homeassistant.helpers import area_registry as ar, entity_registry as er
            from homeassistant.helpers import device_registry as dr

            areas = {link[5:] for link in links if link.startswith("area:")}
            if not areas and room and (area := ar.async_get(self.hass).async_get_area_by_name(room)):
                areas = {area.id}
            registry, devices = er.async_get(self.hass), dr.async_get(self.hass)
            for entity_id in self.choices:
                domain = entity_id.split(".", 1)[0]
                if not _ABOUT[domain].search(asked):
                    continue
                entry = registry.async_get(entity_id)
                device = devices.async_get(entry.device_id) if entry and entry.device_id else None
                place = (entry.area_id if entry else None) or (device.area_id if device else None)
                if place in areas or (domain == "climate" and entity_id in (self.options.get("heating_entities") or [])):
                    wanted.append(entity_id)
        who = self._speaker()
        found = [self._say(e, u["level"]) for e in wanted[:6] if (u := self.usual(e, who)) is not None]
        if not found:
            return None
        return ("What people here usually choose around this time, learned from what they've set themselves: " + "; ".join(found)
                + ". Go by it when they ask without giving a level (brighter, warmer, cosy, as usual). A level they say wins.")

    def summary(self) -> list[dict[str, Any]]:
        """For the Mind page: what it has worked out for around now, and how often that has been right."""
        out = []
        for entity_id, rows in self.choices.items():
            if (found := self.usual(entity_id)) is None:
                continue
            checked = [c["right"] for c in rows if c.get("right") is not None]
            state = self.hass.states.get(entity_id)
            out.append({"entity_id": entity_id, "name": state.name if state is not None else entity_id, "level": found["level"],
                        "unit": "%" if entity_id.startswith("light.") else "°", "times": found["times"],
                        "checked": len(checked), "right": sum(checked)})
        return sorted(out, key=lambda o: -o["times"])
