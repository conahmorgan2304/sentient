"""Tidy checks: is the house tidy? Each zone is a camera (or one spot of its picture, like the play area
or the drive) that is looked at when its room goes quiet, at set times, or when someone asks
"is the house tidy?". A messy zone goes on the timeline and can be said out loud, with a few reminders
until it's tidy again — and a thank-you once it is.

Optional (Settings › Cameras › Tidy checks, off by default). One AI look per check, counted against the
daily AI limit; a picture that hasn't changed since the last look reuses that answer instead.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import logging
import re
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.util import dt as dt_util

from .ai import async_generate
from .const import CONF_AI_TASK_ENTITY, CONF_TIDY
from .items import Items
from .kinds import in_windows

_LOGGER = logging.getLogger(__name__)

PURPOSE = "tidy checks"
MAX_REMINDERS = 3  # reminders per messy spell, so a room nobody tidies doesn't cost an AI look all evening
DEFAULT_MESS = "toys, clothes, shoes, bags, dishes, cups, food, rubbish or clutter left out of place"


def check_times(text: str | None) -> set[str]:
    """'17:30, 19:00' -> {'17:30', '19:00'}."""
    out = set()
    for h, m in re.findall(r"\b(\d{1,2})[:.](\d{2})\b", text or ""):
        if int(h) < 24 and int(m) < 60:
            out.add(f"{int(h):02d}:{m}")
    return out


def matches(zone: dict[str, Any], wanted: str | None) -> bool:
    """'the living room' finds the zone called 'Living room'; nothing asked for means every zone."""
    if not wanted:
        return True
    filler = r"\b(the|my|our|is|are|it|if|check|whether|tidy|tidied|untidy|messy|mess|clean|whole|entire|up)\b"
    norm = lambda s: re.sub(filler + r"|[^a-z0-9 ]", " ", str(s or "").lower()).split()  # noqa: E731
    want, name = norm(wanted), norm(zone.get("name"))
    if not want or want in (["house"], ["home"], ["everywhere"], ["all"], ["everything"]):
        return True
    return bool(name) and (" ".join(want) in " ".join(name) or " ".join(name) in " ".join(want))


class TidyChecks:
    def __init__(self, hass: HomeAssistant, items: Items, options: dict[str, Any],
                 runtime: Callable[[], Any]) -> None:
        self.hass = hass
        self.items = items
        self._options = options
        self._rt = runtime
        self._unsubs: list[CALLBACK_TYPE] = []
        self._quiet: dict[str, CALLBACK_TYPE] = {}  # zone id -> pending "room has gone quiet" check
        self._busy: set[str] = set()
        self._generation = 0

    @property
    def options(self) -> dict[str, Any]:
        return self._options

    @options.setter
    def options(self, options: dict[str, Any]) -> None:
        self._options = options
        if not self.enabled:
            self._cancel_quiet()  # switched off: nothing waits to look
            self._generation += 1

    @property
    def enabled(self) -> bool:
        return bool(self._options.get(CONF_TIDY))

    async def async_start(self) -> None:
        if self._unsubs:
            return
        self._unsubs = [
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed),
            async_track_time_change(self.hass, self._tick, second=0),
        ]

    @callback
    def async_stop(self) -> None:
        self._generation += 1
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        self._cancel_quiet()

    def _cancel_quiet(self, zone_id: str | None = None) -> None:
        for zid in [zone_id] if zone_id else list(self._quiet):
            if (cancel := self._quiet.pop(zid, None)) is not None:
                cancel()

    def zones(self) -> list[dict[str, Any]]:
        return self.items.enabled()

    # ----- when to look -----
    @callback
    def _changed(self, event: Event) -> None:
        if not self.enabled:
            return
        entity_id = event.data.get("entity_id")
        new = event.data.get("new_state")
        for zone in self.zones():
            sensors = zone.get("motion") or []
            if entity_id not in sensors or new is None:
                continue
            self._cancel_quiet(zone["id"])
            if new.state == "on" or any((s := self.hass.states.get(e)) is not None and s.state == "on" for e in sensors):
                continue  # someone's still in there
            old = event.data.get("old_state")
            if old is None or old.state != "on":
                continue  # only movement stopping counts, not a sensor coming back from unavailable
            zone_id, generation = zone["id"], self._generation
            minutes = max(1.0, float(zone.get("after_minutes") or 10))

            @callback
            def _quiet(_now: datetime, zone_id: str = zone_id, generation: int = generation) -> None:
                self._quiet.pop(zone_id, None)
                if generation == self._generation and (z := self.items.items.get(zone_id)) is not None:
                    self.hass.async_create_task(self.async_check(z, "quiet"))

            self._quiet[zone_id] = async_call_later(self.hass, timedelta(minutes=minutes), _quiet)

    @callback
    def _tick(self, now: datetime) -> None:
        if not self.enabled:
            return
        local = dt_util.as_local(now)
        hhmm = local.strftime("%H:%M")
        for zone in self.zones():
            if hhmm in check_times(zone.get("check_at")):
                self.hass.async_create_task(self.async_check(zone, "time"))
            elif self._reminder_due(zone, now):
                self.hass.async_create_task(self.async_check(zone, "reminder"))

    def _reminder_due(self, zone: dict[str, Any], now: datetime) -> bool:
        every = float(zone.get("remind_minutes") or 0)
        if not every or not zone.get("say") or not zone.get("messy") or int(zone.get("reminders") or 0) >= MAX_REMINDERS:
            return False
        said = dt_util.parse_datetime(zone.get("last_said") or "")
        return said is not None and now - said >= timedelta(minutes=every)

    # ----- looking -----
    async def async_check(self, zone: dict[str, Any], reason: str = "voice", force: bool = False) -> dict[str, Any]:
        """One look at one zone. reason: quiet, time, reminder, voice or try. Asked for (force) skips the
        time window, guest mode and the daily limit, as a person asking always does."""
        rt = self._rt()
        name = str(zone.get("name") or "That zone")
        camera = zone.get("camera")
        if not isinstance(camera, str) or self.hass.states.get(camera) is None:
            return {"zone": name, "error": "That camera is not available"}
        if not force:
            if not self.enabled or not zone.get("enabled", True):
                return {"zone": name, "skipped": "tidy checks are off"}
            if getattr(rt.speech, "guest_mode", False):
                return {"zone": name, "skipped": "guest mode"}
            if not in_windows(zone.get("times"), dt_util.now()):
                return {"zone": name, "skipped": "outside its times"}
            gate = getattr(rt.watches, "gate", None)
            if gate is not None and (gate.capped or gate.over_budget(PURPOSE)):
                return {"zone": name, "skipped": "daily AI limit reached"}
        if zone["id"] in self._busy:
            return {"zone": name, "skipped": "already looking"}
        generation, spot = self._generation, zone.get("spot") or None
        identity = json.dumps([camera, spot, zone.get("look_for")], sort_keys=True, default=str)
        key = f"tidy:{zone['id']}:{hashlib.sha256(identity.encode()).hexdigest()[:16]}"

        def valid() -> bool:
            return generation == self._generation and self.items.items.get(zone["id"]) is zone

        self._busy.add(zone["id"])
        try:
            if zone.get("messy") is not None and await rt.watches.unchanged(key, camera, spot):
                if not valid():
                    return {"zone": name, "skipped": "changed while looking"}
                tidy, mess = not zone["messy"], str(zone.get("mess") or "")  # nothing has moved: same answer
            else:
                attachment = await rt.watches._attachment(camera, spot)
                if not valid():
                    return {"zone": name, "skipped": "changed while looking"}
                if not rt.watches.spend(PURPOSE, force=force):
                    return {"zone": name, "skipped": "daily AI limit reached"}
                data = {
                    "task_name": f"Sentient tidy check: {name}"[:100],
                    "instructions": (
                        f"This home camera picture shows {name}. Is it tidy? Count as mess only things clearly left out "
                        f"of place: {str(zone.get('look_for') or '').strip() or DEFAULT_MESS}. Furniture, people, pets, "
                        "decorations and things kept where they belong are not mess. Set tidy to false only if you can "
                        "clearly see mess. If it's messy, name the main things in a few plain words, e.g. 'toys on the "
                        "floor and cups on the table'."
                    ),
                    "structure": {
                        "tidy": {"description": "False only if mess is clearly visible", "required": True, "selector": {"boolean": {}}},
                        "mess": {"description": "The main mess, in a few plain words", "required": False, "selector": {"text": {}}},
                    },
                    "attachments": [attachment],
                }
                if ai := rt.options.get(CONF_AI_TASK_ENTITY):
                    data["entity_id"] = ai
                response = await async_generate(self.hass, data)
                if not valid():
                    return {"zone": name, "skipped": "changed while waiting for the AI"}
                result = response.get("data") if isinstance(response, dict) else None
                if not isinstance(result, dict) or type(result.get("tidy")) is not bool:
                    self.items.update(zone["id"], last=dt_util.utcnow().isoformat(), last_answer="unknown: invalid AI result")
                    rt.watches._prints.pop(key, None)  # look again next time
                    return {"zone": name, "error": "The tidy check returned an invalid result"}
                tidy, mess = result["tidy"], str(result.get("mess") or "").strip().rstrip(".")
            return await self._result(zone, name, tidy, "" if tidy else mess, reason)
        except Exception as err:  # noqa: BLE001
            rt.watches._prints.pop(key, None)
            _LOGGER.warning("Tidy check %s failed: %s", name, err)
            return {"zone": name, "error": (str(err) or type(err).__name__)[:200]}
        finally:
            self._busy.discard(zone["id"])

    async def _result(self, zone: dict[str, Any], name: str, tidy: bool, mess: str, reason: str) -> dict[str, Any]:
        rt = self._rt()
        now = dt_util.utcnow()
        was_messy = bool(zone.get("messy"))
        changes: dict[str, Any] = {"last": now.isoformat(), "messy": not tidy, "mess": mess,
                                   "last_answer": "tidy" if tidy else f"messy: {mess or 'needs a tidy'}"}
        speak = bool(zone.get("say")) and reason not in ("voice", "try")  # asked: the reply says it
        speakers = [s for s in zone.get("speakers") or [] if self.hass.states.get(s)] or None
        camera = self.hass.states.get(zone["camera"])
        line = None
        if tidy:
            changes.update(reminders=0)
            if was_messy:
                rt.timeline.add("watch", f"{name} is tidy again", camera.name if camera else None)
                line = f"Thank you, {name} looks tidy now."
        else:
            changes.update(reminders=int(zone.get("reminders") or 0) + 1 if reason == "reminder" else
                           (int(zone.get("reminders") or 0) if was_messy else 0))
            if not was_messy or reason in ("time", "reminder"):
                rt.timeline.add("watch", f"{name} needs a tidy: {mess or 'mess seen'}", camera.name if camera else None)
                line = (f"Reminder: {name} still needs a tidy" if reason == "reminder" else f"{name} could do with a tidy") \
                    + (f": {mess}." if mess else ".")
                changes["last_said"] = now.isoformat()
        self.items.update(zone["id"], **changes)
        if speak and line:
            await rt.speech.async_say(line, "normal", speakers, source=f"tidy:{name}")
        return {"zone": name, "tidy": tidy, **({"mess": mess} if not tidy else {})}

    async def async_check_all(self, wanted: str | None = None) -> dict[str, Any]:
        """'Is the house tidy?' — every zone (or the ones named), looked at now."""
        zones = [z for z in self.zones() if matches(z, wanted)]
        if not zones:
            names = [str(z.get("name")) for z in self.zones()]
            return {"error": f"No tidy check is set up for {wanted}" if wanted and names else
                    "No tidy checks are set up yet (Settings › Security › Camera set-up › Tidy checks)",
                    **({"zones": names} if names else {})}
        results = [await self.async_check(z, "voice", force=True) for z in zones]
        messy = [r["zone"] for r in results if r.get("tidy") is False]
        return {"all_tidy": not messy and all(r.get("tidy") is True for r in results),
                "needs_a_tidy": messy, "zones": results}
