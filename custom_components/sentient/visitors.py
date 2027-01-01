"""Visitors: a quiet log of who came to the door.

When a chosen doorbell (or any trigger the user picks) fires, Sentient takes
one AI look through the door camera and logs the visit — "2:02pm, a delivery
driver holding a small parcel". By default it says nothing about who is
there; voice agents can answer "who came earlier?" from the log. If the
visitor looked like a delivery, it looks again a few minutes later and can
say that a parcel has been left.

Optional doorstep sensors (e.g. a Frigate zone's person occupancy) catch the
deliveries that don't ring: when a visit there ends and the bell wasn't
pressed, one look checks for a parcel or post left behind. It only speaks
when a parcel appears that wasn't there at the last look.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
from pathlib import Path
import re
from typing import TYPE_CHECKING, Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED, STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import phrases
from .ai import async_generate
from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_ANNOUNCE_VISITORS,
    CONF_DOOR_CAMERA,
    CONF_DOOR_TRIGGERS,
    CONF_DOORSTEP_SENSORS,
    CONF_ZONE_DOOR_SENSORS,
    CONF_ZONE_VISITS,
    CONF_FACE_SENSOR,
    CONF_FACES,
    CONF_PARCEL_ALERTS,
    DEFAULT_ANNOUNCE_VISITORS,
    DEFAULT_PARCEL_ALERTS,
    DOMAIN,
    EVENT_VISITOR,
)
from .language import language_name, matches_spoken_language, spoken_language, written_language
from .request_evidence import privacy_stamp
from .watches import local_when

if TYPE_CHECKING:
    from .speech import SpeechRouter
    from .watches import WatchManager

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
COOLDOWN = timedelta(seconds=60)
PARCEL_RECHECK = 180  # seconds after a delivery
KEEP = 30
DOORSTEP_SETTLE = 10  # seconds after a doorstep visit ends, so the visitor has stepped away
DOORSTEP_COOLDOWN = timedelta(minutes=2)
DOOR_AFTER_ZONE = timedelta(seconds=6)  # the door opened this soon after the camera saw someone: from inside
SAME_SIGHTING = timedelta(seconds=15)  # a logged visit and a sighting this close together are the same one
FLICKER = timedelta(seconds=5)  # gone and back this quickly: the person sensor blinked, nobody left
ZONE_DOOR_WINDOW = timedelta(seconds=90)  # the front door opened this recently: the zone is someone coming or going
GRAB_WITHIN = 5  # seconds to get the door camera's picture the moment the visit starts
RANG_RECENTLY = timedelta(minutes=5)  # a doorbell visit already does its own parcel check
VISIT_LIFETIME = timedelta(minutes=5)  # maximum age for scoped evidence and pending work
FACE_FRESH = timedelta(minutes=2)
_NO_NAME = {"", "none", "unknown", "unavailable", "no face", "no_face", "nobody", "null"}
KINDS = ["delivery", "visitor", "neighbour", "child", "unknown", "nobody"]
SUMMARY_WAIT = timedelta(minutes=15)  # a door visit waits this long for Frigate's summary of it
SUMMARY_SLACK = timedelta(minutes=3)  # Frigate's review can start a little before the zone saw them
SUMMARY_SPAN = timedelta(minutes=5)  # ... or carry on a while: a visit this long after the review began is its own
# clip watch's kinds -> the visitor log's
FROM_CLIP_KIND = {"delivery": "delivery", "visitor": "visitor", "household": "household", "passer-by": "unknown",
                  "suspicious": "unknown", "animal": "nobody", "vehicle": "nobody", "nothing": "nobody"}
PARCEL_WORDS = re.compile(r"\b(parcels?|packages?|boxes|box)\b", re.I)
DELIVERY_WORDS = re.compile(r"\b(deliver(y|ing|s|ed)?|delivery driver|courier|postman|postwoman|postal worker)\b", re.I)
LOWER_FIRST = {"A", "An", "The", "Someone", "Somebody", "One", "Two", "Three", "Several", "Person", "People"}


def describe_visit(row: dict[str, Any]) -> str:
    """Format the selected log row, without substituting a different time or visit."""
    when = dt_util.parse_datetime(row.get("time") or "")
    who = f"{row['name']} — " if row.get("name") else ""
    line = f"{local_when(when) if when else ''}: {who}{row['description']}"
    if row.get("parcel_left"):
        line += " (left a parcel)"
    return line


@dataclass
class _DoorstepVisit:
    started: datetime
    before: tuple[int, int]
    entered: datetime | None = None
    left: datetime | None = None
    rang: bool = False
    looked: bool = False
    late: bool = False
    pending: tuple[str, bool] | None = None
    row: dict[str, Any] | None = None


class Visitors:
    """Watches the door triggers and keeps the log."""

    def __init__(
        self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], speech: SpeechRouter, watches: WatchManager
    ) -> None:
        self.hass = hass
        self.options = options
        self.speech = speech
        self.watches = watches
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.visitors")
        self.log: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self._last: datetime | None = None
        self._busy = False
        self._unsubs: list = []
        self._doorstep_last: datetime | None = None
        self._doorstep_timer: Callable[[], None] | None = None
        self._legacy_occupancy_revision = 0  # multi-zone clear evidence is transient
        self._zone_last: datetime | None = None
        self._door_opened: datetime | None = None
        self._visit: _DoorstepVisit | None = None
        self._visit_timer: Callable[[], None] | None = None
        self._timers: set[Callable[[], None]] = set()
        self._generation = 0
        self.parcel_waiting = False  # a parcel was there at the last look
        self.on_ring: Callable[[str], Any] | None = None  # set by the runtime: tablet pop-ups
        self.expecting: Callable[[], bool] = lambda: False  # set by the runtime: a parcel's out for delivery today
        self.on_household: Callable[[dict[str, Any]], Any] | None = None  # set by the runtime: a visit relabelled
        self.on_described: Callable[[dict[str, Any], str], Any] | None = None  # set by the runtime: (visit, line) once more is known
        self.on_visit: Callable[[str, str], Any] | None = None  # set by the runtime: (camera, text) for the security timeline
        # set by the runtime: Frigate writes the door camera's review summaries and clip watch reads them
        self.frigate_describes: Callable[[], bool] = lambda: False

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.log.extend(data.get("visits", [])[:KEEP])
        self.parcel_waiting = bool(data.get("parcel_waiting"))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_state_changed))

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()
        self.invalidate()

    @callback
    def invalidate(self) -> None:
        """Cancel queued work and prevent an old camera reply from recreating evidence."""
        self._generation += 1
        self._visit = None
        self._visit_timer = None
        self._last = self._zone_last = self._doorstep_last = self._door_opened = None
        self._doorstep_timer = None
        self._legacy_occupancy_revision += 1
        for cancel in self._timers:
            cancel()
        self._timers.clear()

    @callback
    def configure(self, options: dict[str, Any]) -> None:
        self.invalidate()
        self.options = options

    def _stamp(self) -> tuple[int, int]:
        return privacy_stamp(self)

    def _current(self, visit: _DoorstepVisit) -> bool:
        return (self._visit is visit and visit.before == self._stamp()
                and dt_util.utcnow() - visit.started < VISIT_LIFETIME)

    def _forget_scope(self) -> None:
        self._cancel_visit_timer()
        self._visit = self._zone_last = None

    def _new_visit(self, now: datetime) -> _DoorstepVisit:
        self._forget_scope()
        self._visit = _DoorstepVisit(now, self._stamp())
        return self._visit

    def _cancel_visit_timer(self) -> None:
        if cancel := self._visit_timer:
            cancel()
            self._timers.discard(cancel)
        self._visit_timer = None

    def _schedule(self, delay: int, run: Callable, *, visit: _DoorstepVisit | None = None) -> Callable[[], None]:
        if visit is not None:
            self._cancel_visit_timer()
        generation, stamp = self._generation, self._stamp()

        async def check() -> None:
            if generation == self._generation and stamp == self._stamp() and (visit is None or self._current(visit)):
                await run()

        @callback
        def due(_now: datetime) -> None:
            self._timers.discard(cancel)
            if self._visit_timer is cancel:
                self._visit_timer = None
            self.hass.async_create_task(check())

        cancel = async_call_later(self.hass, delay, due)
        self._timers.add(cancel)
        if visit is not None:
            self._visit_timer = cancel
        return cancel

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"visits": list(self.log), "parcel_waiting": self.parcel_waiting}, 2)
        self.hass.bus.async_fire(EVENT_VISITOR, {"count": len(self.log)})

    @property
    def camera(self) -> str | None:
        return self.options.get(CONF_DOOR_CAMERA)

    @property
    def triggers(self) -> set[str]:
        return set(self.options.get(CONF_DOOR_TRIGGERS) or [])

    @property
    def doorstep(self) -> set[str]:
        return set(self.options.get(CONF_DOORSTEP_SENSORS) or [])

    @property
    def zone_doors(self) -> set[str]:
        return set(self.options.get(CONF_ZONE_DOOR_SENSORS) or [])

    def records_for_day(self, day: date) -> list[dict[str, Any]]:
        """Retained records within the exact local calendar day, never future records."""
        start = dt_util.as_utc(dt_util.start_of_local_day(day))
        end = dt_util.as_utc(dt_util.start_of_local_day(day + timedelta(days=1)))
        now = dt_util.utcnow()
        matched = []
        for row in self.log:
            if row.get("household"):
                continue
            when = dt_util.parse_datetime(row.get("time") or "")
            if when is not None and when.tzinfo is not None:
                when = dt_util.as_utc(when)
                if start <= when < end and when <= now:
                    matched.append((when, row))
        return [row for _, row in sorted(matched, key=lambda item: item[0], reverse=True)]

    def today(self) -> list[dict[str, Any]]:
        return self.records_for_day(dt_util.now().date())

    def summary(self, limit: int = 8) -> list[str]:
        return [describe_visit(row) for row in [v for v in self.log if not v.get("household")][:limit]]

    def recognised_name(self) -> str | None:
        """A name from the face-recognition sensor, if one appeared just now."""
        if not self.options.get(CONF_FACES):
            return None  # Faces is off: names stay out of the timeline, notifications and summaries
        entity_id = self.options.get(CONF_FACE_SENSOR)
        st = self.hass.states.get(entity_id) if entity_id else None
        if st is None or st.state.strip().lower() in _NO_NAME:
            return None
        if dt_util.utcnow() - st.last_changed > FACE_FRESH:
            return None
        return st.state.strip().replace("_", " ").title()

    # ----- trigger -------------------------------------------------------------
    @callback
    def _on_state_changed(self, event: Event[EventStateChangedData]) -> None:
        new, old = event.data["new_state"], event.data["old_state"]
        if not self.camera:
            return
        doorstep = self.doorstep
        if len(doorstep) > 1 and event.data["entity_id"] in doorstep and (
                not self._legacy_report_known(old) or not self._legacy_report_known(new)):
            # A restored/assumed or missing report is not observed occupancy.
            # Invalidate even attribute-only changes and apparent recoveries.
            self._legacy_zone_changed()
            return
        if old is None:
            return
        single_zone = len(doorstep) == 1 and old.entity_id in doorstep
        if (new is None or new.state in (STATE_UNAVAILABLE, STATE_UNKNOWN) or old.state == STATE_UNAVAILABLE
                or (single_zone and old.state == STATE_UNKNOWN)):
            if single_zone:
                # A sensor losing contact does not show whether the visitor left.
                self._forget_scope()
            return
        if new.entity_id in self.zone_doors:
            if new.state == STATE_ON and old.state != STATE_ON:
                self._door_opened = dt_util.utcnow()
                self._door_after_zone(self._door_opened)
            if new.entity_id not in doorstep and new.entity_id not in self.triggers:
                return
        if single_zone:
            if new.state != old.state and STATE_ON in (new.state, old.state):
                self._zone_changed(new.entity_id, new.state == STATE_ON)
            return
        if new.entity_id in doorstep:
            if new.state != old.state:
                self._legacy_zone_changed()
            if new.state == STATE_ON and old.state != STATE_ON:
                self._zone_entered(new.entity_id)
            elif old.state == STATE_ON and new.state == STATE_OFF:
                self._doorstep_visit_ended()
            return
        if new.entity_id not in self.triggers:
            return
        if new.domain == "event":
            fired = old.state != new.state  # event entities change state to the time they fired
        else:
            fired = new.state == STATE_ON and old.state != STATE_ON
        if not fired:
            return
        if self.on_ring is not None:
            from .popups import is_bell

            if is_bell(self.hass, new.entity_id, doorstep):
                self.on_ring(new.entity_id)  # the tablets' pop-up, before any look or announcement
        now = dt_util.utcnow()
        if len(doorstep) == 1:
            self._doorbell_seen(new.entity_id, now)
            return
        if self._busy or (self._last and now - self._last < COOLDOWN):
            return
        if self.options.get(CONF_ZONE_VISITS, False) and self._zone_last and now - self._zone_last < RANG_RECENTLY:
            return  # the zone got there first: the bell is the same visit
        self._last = now
        self.hass.async_create_task(self.async_visit(new.entity_id))

    @callback
    def _doorbell_seen(self, trigger: str, now: datetime) -> None:
        visit = self._visit
        same = visit is not None and self._current(visit) and visit.left is None and (
            visit.entered is not None or (visit.rang and now - visit.started < COOLDOWN))
        if not same:
            visit = self._new_visit(now)
        visit.rang = True
        if visit.row is not None and not visit.row.get("doorbell_pressed"):
            visit.row["doorbell_pressed"] = True
            self._save()
        self._start_visit(trigger, visit)

    @callback
    def _zone_changed(self, trigger: str, present: bool) -> None:
        now = dt_util.utcnow()
        visit = self._visit
        if present:
            if (visit is not None and self._current(visit) and visit.entered is not None and visit.left is not None
                    and now - visit.left <= FLICKER):
                # 24 Dec, live: a flickering person sensor logged one caller three times in two seconds
                visit.left = None
                if not visit.looked or visit.late:
                    self._cancel_visit_timer()  # looked at again once they've really gone
                return
            if (visit is None or not self._current(visit) or not visit.rang or visit.entered is not None
                    or visit.left is not None or now - visit.started > timedelta(seconds=DOORSTEP_SETTLE)):
                visit = self._new_visit(now)
            visit.entered = now
            if self.options.get(CONF_ZONE_VISITS, False) and not self.door_opened_first(now):
                self._zone_last = now
                self._start_visit(trigger, visit, via_zone=True)
        else:
            if visit is None or not self._current(visit):
                visit = self._new_visit(now)
            visit.left = now
            if not self._parcel_alerts() or self._visit_timer:
                return
            if not visit.looked and not visit.rang:
                self._schedule(DOORSTEP_SETTLE, lambda: self.async_doorstep_check(visit), visit=visit)
            elif visit.late and visit.row is not None:
                # The late check fell due while someone was still in the zone.
                self._schedule(DOORSTEP_SETTLE, lambda: self._async_parcel_check(visit.row, visit), visit=visit)

    def _start_visit(self, trigger: str, visit: _DoorstepVisit, *, via_zone: bool = False) -> None:
        if visit.looked:
            return
        visit.looked = True
        visit.pending = (trigger, via_zone)
        self._resume_visit()

    def _resume_visit(self) -> None:
        visit = self._visit
        if not self._busy and visit is not None and visit.pending is not None and self._current(visit):
            (trigger, via_zone), visit.pending = visit.pending, None
            self.hass.async_create_task(self.async_visit(trigger, via_zone=via_zone, scope=visit))

    def _release_look(self) -> None:
        self._busy = False
        self._resume_visit()

    def _parcel_alerts(self) -> bool:
        return bool(self.options.get(CONF_PARCEL_ALERTS, DEFAULT_PARCEL_ALERTS) or self.expecting())

    def _zone_clear(self) -> bool:
        zone = self.hass.states.get(next(iter(self.doorstep), ""))
        return zone is not None and zone.state == STATE_OFF

    # ----- someone in the door camera's zone, without the bell ----------------------
    def door_opened_first(self, now: datetime) -> bool:
        """The front door is open, or was opened a moment ago: whoever the camera sees is coming or going."""
        if any((st := self.hass.states.get(e)) and st.state == STATE_ON for e in self.zone_doors):
            return True
        return self._door_opened is not None and now - self._door_opened < ZONE_DOOR_WINDOW

    def _household_passing(self, visit: _DoorstepVisit | None) -> bool:
        """Someone from the house was at the door around this visit, so nobody left a parcel unseen. 26 Dec, live:
        all 19 pictures of an empty doorstep in two days were taken as people went in and out. While a parcel is
        known to be waiting the picture is still taken: that is how it is seen to have been brought in."""
        if self.parcel_waiting:
            return False
        if self.door_opened_first(dt_util.utcnow()):
            return True
        return (visit is not None and visit.entered is not None and self._door_opened is not None
                and self._door_opened >= visit.entered - ZONE_DOOR_WINDOW)

    def _from_inside(self, now: datetime) -> bool:
        """The front door opened just after the camera saw someone, with no ring: someone from the house
        stepping out (20 Nov 07:53: the camera saw them 0.2 seconds before the door sensor did)."""
        return (self._zone_last is not None and timedelta(0) <= now - self._zone_last <= DOOR_AFTER_ZONE
                and not (self._visit and self._visit.rang)
                and not self._rang_since(self._zone_last))

    def _rang_since(self, since: datetime) -> bool:
        for entity_id in self.triggers:
            st = self.hass.states.get(entity_id)
            if st is not None and st.last_changed >= since and (st.domain == "event" or st.state == STATE_ON):
                return True
        return False

    @callback
    def _door_after_zone(self, now: datetime) -> None:
        if not self._from_inside(now) or not self.log:
            return
        if len(self.doorstep) == 1:
            if self._visit and self._current(self._visit) and self._visit.row is not None:
                self._cancel_visit_timer()
                self._visit.late = False
                self._mark_household(self._visit.row)
            return
        visit = self.log[0]
        when = dt_util.parse_datetime(visit.get("time") or "")
        if visit.get("trigger") in self.doorstep and when is not None and abs(when - self._zone_last) <= SAME_SIGHTING:
            self._mark_household(visit)

    def _mark_household(self, visit: dict[str, Any], seen: str | None = None) -> None:
        """Not a visitor after all: kept off the briefing, today's visitors and the phone."""
        if visit.get("household"):
            return
        visit["household"] = True
        visit["kind"] = "household"
        visit["description"] = seen or "someone from the house coming or going by the front door"
        visit.pop("written_caption", None)
        self._save()
        if self.on_household is not None:
            self.on_household(visit)

    @callback
    def _zone_entered(self, entity_id: str) -> None:
        """Whichever comes first, the bell or the zone, is the visit; the other is ignored."""
        if not self.options.get(CONF_ZONE_VISITS, False):
            return
        now = dt_util.utcnow()
        if self._busy or (self._last and now - self._last < RANG_RECENTLY):
            return  # the bell (or an earlier zone look) got there first: this is the same visit
        if self.door_opened_first(now):
            _LOGGER.debug("Zone %s ignored: the front door opened first", entity_id)
            return
        self._last = self._zone_last = now
        self.hass.async_create_task(self.async_visit(entity_id, via_zone=True))

    # ----- doorstep visits without the bell -------------------------------------
    @callback
    def _legacy_zone_changed(self) -> None:
        """The last all-clear observation cannot survive a returned/unknown person."""
        self._legacy_occupancy_revision += 1
        if self._doorstep_timer in self._timers:
            cancel = self._doorstep_timer
            cancel()
            self._timers.discard(cancel)
        self._doorstep_timer = None

    @staticmethod
    def _legacy_report_known(state: State | None) -> bool:
        return (state is not None and state.state in (STATE_ON, STATE_OFF)
                and not state.attributes.get("restored") and not state.attributes.get("assumed_state"))

    def _legacy_clear(self, revision: int) -> bool:
        # Only an unchanged observation of every configured zone being clear
        # justifies this scheduled, un-rung look; never infer from unavailable.
        return (revision == self._legacy_occupancy_revision and len(self.doorstep) > 1
                and all(self._legacy_report_known(state := self.hass.states.get(entity)) and state.state == STATE_OFF
                        for entity in self.doorstep))

    def _legacy_departure_current(self, revision: int) -> bool:
        return (self._legacy_clear(revision)
                and (self._last is None or dt_util.utcnow() - self._last >= RANG_RECENTLY))

    @callback
    def _doorstep_visit_ended(self) -> None:
        if not self._parcel_alerts() or self._doorstep_timer in self._timers:
            return
        now = dt_util.utcnow()
        if self._doorstep_last and now - self._doorstep_last < DOORSTEP_COOLDOWN:
            return
        if self._last and now - self._last < RANG_RECENTLY:
            return  # the bell rang: that visit has its own parcel check
        revision = self._legacy_occupancy_revision
        if not self._legacy_clear(revision):
            return  # someone's still there, or a sensor does not prove it is clear
        self._doorstep_timer = self._schedule(
            DOORSTEP_SETTLE, lambda: self.async_doorstep_check(legacy_revision=revision))

    async def async_doorstep_check(self, visit: _DoorstepVisit | None = None, *,
                                   legacy_revision: int | None = None) -> bool | None:
        """Look once for an unrung parcel delivery; None means we have no fresh answer."""
        if (self._busy or not self.camera or not self._parcel_alerts() or (visit is not None and (
                not self._current(visit) or visit.rang or visit.looked or visit.left is None or not self._zone_clear()))
                or (legacy_revision is not None and not self._legacy_departure_current(legacy_revision))
                or self._household_passing(visit) or not self.watches.spend("doorbell")):
            return None
        if visit is not None:
            visit.looked = True
        generation, stamp = self._generation, self._stamp()
        self._doorstep_last = dt_util.utcnow()
        self._busy = True
        language = written_language(self.hass, self.options)
        try:
            result = await self._look(
                "Sentient: anything left on the doorstep?",
                "This is the doorstep just after someone walked up to the house and left without "
                "ringing. Is a parcel, package, bag or post visibly left on the doorstep or by the "
                "door? If so, describe it in a few plain words (e.g. 'a small brown box'). "
                "Omit parcel_left if the doorstep cannot be seen clearly.",
                {
                    "parcel_left": {"description": "True for a visible parcel, false for a clear empty doorstep", "required": False,
                                    "selector": {"boolean": {}}},
                    "description": {"description": "What was left, a few plain words", "required": False,
                                    "selector": {"text": {}}},
                },
                caption_language=language,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Sentient could not check the doorstep: %s", err)
            return None
        finally:
            self._release_look()
        there = result.get("parcel_left")
        if (generation != self._generation or stamp != self._stamp() or not self._parcel_alerts()
                or (visit is not None and (not self._current(visit) or not self._zone_clear()))
                or (legacy_revision is not None and not self._legacy_departure_current(legacy_revision))
                or not isinstance(there, bool)):
            return None
        was = self.parcel_waiting
        self.parcel_waiting = there
        if there and not was:
            what = (result.get("description") or "a parcel").strip().rstrip(".")
            visit = {
                "name": None,
                "time": dt_util.now().isoformat(),
                "kind": "delivery",
                "description": f"someone left {what} without ringing",
                "parcel": True,
                "parcel_left": True,
                "trigger": "doorstep",
            }
            self._add_written_caption(visit, result, language)
            self.log.appendleft(visit)
            await self.speech.async_say("A parcel's been left at the front door.", "normal", None, source="visitors")
        self._save()
        return there

    # ----- looking ---------------------------------------------------------------
    async def _grab(self) -> tuple[str, Path] | None:
        """The door camera's picture right now, saved for the AI: by the time the AI fetched the live camera itself,
        a quick caller had often gone (live 14 Nov: "nobody at the door" for someone the announcement caught)."""
        from homeassistant.components.camera import async_get_image

        local = (self.hass.config.media_dirs or {}).get("local")
        if not local or not self.camera:
            return None
        try:
            async with asyncio.timeout(GRAB_WITHIN):
                content = (await async_get_image(self.hass, self.camera)).content
                from .stills import async_real_picture

                content = await async_real_picture(self.hass, self.camera, content)
        except Exception:  # noqa: BLE001 - the AI can still look at the live camera
            return None
        if not content:
            return None
        path = Path(local) / "sentient" / f"visitor_{dt_util.utcnow().strftime('%Y%m%d%H%M%S%f')}.jpg"

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

        await self.hass.async_add_executor_job(write)
        return f"media-source://media_source/local/sentient/{path.name}", path

    async def _look(self, task: str, instructions: str, structure: dict, picture: str | None = None, *,
                    caption_language: str | None = None, voice_language: str | None = None) -> dict[str, Any]:
        if caption_language:
            language = language_name(caption_language)
            instructions += (
                f" Also give a short, standalone caption in {language} in written_description when there is "
                "something to describe. Keep description in British English and fixed answers as requested. "
                "Keep names as they are."
            )
            structure = {**structure, "written_description": {
                "description": f"Standalone dashboard caption in {language}",
                "required": False, "selector": {"text": {}},
            }}
        if voice_language and voice_language != caption_language:
            language = language_name(voice_language)
            instructions += (
                f" Give the same observation as a brief, standalone spoken_description in {language}. "
                "Keep description in British English, preserve names, and do not add details."
            )
            structure = {**structure, "spoken_description": {
                "description": f"Standalone spoken caption in {language}",
                "required": False, "selector": {"text": {}},
            }}
        data: dict[str, Any] = {
            "task_name": task,
            "instructions": instructions,
            "structure": structure,
            "attachments": [
                {"media_content_id": picture or f"media-source://camera/{self.camera}", "media_content_type": "image/jpeg"}
            ],
        }
        if ai_entity := self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai_entity
        response = await async_generate(self.hass, data)
        result = response.get("data") if isinstance(response, dict) else None
        if not isinstance(result, dict):
            return {}
        # AI Task providers do not all enforce text selectors. The delivery
        # flags remain useful even when a caption is a list or a nested object.
        clean = dict(result)
        for key in ("description", "written_description", "spoken_description"):
            value = clean.get(key)
            if not isinstance(value, str) or not value.strip():
                clean.pop(key, None)
        # Both doorbell and no-ring visits use this read. Validate before
        # either path records model text as being in the requested language.
        if caption_language:
            caption = clean.get("written_description")
            if caption and (len(caption) > 300 or not any(c.isalpha() for c in caption)
                            or not await self.hass.async_add_executor_job(
                                matches_spoken_language, caption, caption_language)):
                clean.pop("written_description", None)
            if clean.get("parcel_left") is True and "written_description" not in clean:
                await phrases.async_load(self.hass, caption_language)
                event = "A parcel's been left at the front door."
                if (label := phrases.label(event, caption_language)) != event:
                    clean["written_description"] = label
        return clean

    @staticmethod
    def _add_written_caption(visit: dict[str, Any], result: dict[str, Any], language: str | None) -> None:
        caption = result.get("written_description")
        if language and isinstance(caption, str) and (caption := caption.strip()):
            visit["written_caption"] = {"language": language, "text": caption}

    def recent(self, limit: int) -> list[dict[str, Any]]:
        language = written_language(self.hass, self.options)
        rows = []
        for visit in list(self.log)[:limit]:
            row = dict(visit)
            caption = row.pop("written_caption", None)
            if (language and isinstance(caption, dict) and caption.get("language") == language
                    and isinstance(caption.get("text"), str) and caption["text"].strip()):
                row["written_description"] = caption["text"]
            rows.append(row)
        return rows

    async def async_visit(self, trigger: str | None = None, via_zone: bool = False, *,
                          scope: _DoorstepVisit | None = None) -> dict[str, Any] | None:
        if scope is not None and not self._current(scope):
            return None
        if self._busy:
            if scope is not None:
                scope.pending = (trigger, via_zone)
            return None
        generation, stamp = self._generation, self._stamp()

        def current() -> bool:
            return (generation == self._generation and stamp == self._stamp()
                    and (scope is None or self._current(scope)))

        # A queued look cannot describe a visitor who may already have left.
        fresh = scope is None or (scope.left is None and dt_util.utcnow() - scope.started <= timedelta(seconds=GRAB_WITHIN))
        # Someone reaching the door without ringing: Frigate's own summary of the same moment describes them
        # (summary_arrived), so there's no second AI look at the same visitor.
        from_frigate = via_zone and not (scope and scope.rang) and self.frigate_describes()
        look = fresh and not from_frigate and self.watches.spend("doorbell")
        self._busy = True
        language = written_language(self.hass, self.options)
        announce = self.options.get(CONF_ANNOUNCE_VISITORS, DEFAULT_ANNOUNCE_VISITORS)
        voice_language = spoken_language(self.hass, self.options) if announce else None
        shot = None
        try:
            shot = await self._grab() if look else None  # straight away, before a quick caller has gone
            if not current():
                return None
            result = {} if not look else await self._look(
                "Sentient: who's at the door",
                ("This is a doorbell camera picture taken as someone reached the front door. " if via_zone else "This is a doorbell camera picture taken as the bell rang. ") + "Describe who is at the door "
                "in a few plain words (e.g. 'a delivery driver holding a small parcel', 'a man in a "
                "red coat', 'two children'). The place is the front door: say 'at the front door' or 'by the "
                "front door' if you mention it, never 'yard', 'driveway' or 'garden'. Don't guess names. Set kind to the best match, and parcel "
                "to true if they are carrying or have put down a parcel or package.",
                {
                    "kind": {"description": "Best match", "required": True,
                             "selector": {"select": {"options": KINDS}}},
                    "description": {"description": "A few plain words", "required": True,
                                    "selector": {"text": {}}},
                    "parcel": {"description": "Carrying or put down a parcel", "required": False,
                               "selector": {"boolean": {}}},
                },
                shot[0] if shot else None,
                caption_language=language, voice_language=voice_language,
            )
        except HomeAssistantError as err:
            _LOGGER.info("Sentient couldn't look at the door, so it's plain: %s", err)
            result = {}
        finally:
            try:
                if shot:
                    await self.hass.async_add_executor_job(lambda: shot[1].unlink(missing_ok=True))
            finally:
                self._release_look()
        if not current():
            return None
        kind = result.get("kind") if result.get("kind") in KINDS else "unknown"
        name = self.recognised_name() if fresh else None
        visit = {
            "name": name,
            "time": dt_util.as_local(scope.started).isoformat() if scope else dt_util.now().isoformat(),
            "kind": kind,
            "description": (result.get("description") or "someone at the door").strip().rstrip("."),
            "parcel": result.get("parcel") is True,
            "parcel_left": False,
            "trigger": trigger,
        }
        if from_frigate:
            visit["summary_pending"] = True
        if via_zone and self._door_opened is not None and self._from_inside(self._door_opened):
            # the door opened while it was looking: someone from the house, not a visitor
            visit.update(household=True, kind="household", description="someone from the house coming or going by the front door")
        elif language:
            self._add_written_caption(visit, result, language)
            if result.get("description") and not visit.get("written_caption"):
                await phrases.async_load(self.hass, language)
                event = "Someone reached the front door" if via_zone and not (scope and scope.rang) else "Doorbell pressed"
                if (label := phrases.label(event, language)) != event:
                    visit["written_caption"] = {"language": language, "text": label}
            if not current():
                return None
        self.log.appendleft(visit)
        if scope is not None:
            scope.row = visit
            if scope.rang:
                visit["doorbell_pressed"] = True
        self._save()
        if self.on_visit is not None and self.camera:
            how = "Someone reached the front door" if via_zone and not (scope and scope.rang) else "Doorbell pressed"
            self.on_visit(self.camera, f"{how}: {visit['description']}")
        if announce and kind != "nobody":
            line = "Someone's at the door."
            if name:
                line = f"{name}'s at the door."
            elif voice_language:
                key = "written_description" if voice_language == language else "spoken_description"
                candidate = result.get(key)
                if (isinstance(candidate, str) and (caption := " ".join(candidate.split()).rstrip("."))
                        and len(caption) <= 300 and any(ch.isalpha() for ch in caption)):
                    await phrases.async_load(self.hass, voice_language)
                    # Translate the fixed prefix, not the model's text. If the caption is
                    # absent or in the wrong language, still deliver the fixed doorbell alert.
                    english_frame = "Someone's at the door: {a}."
                    frame = phrases.label(english_frame, voice_language)
                    if (frame != english_frame and "{a}" in frame
                            and await self.hass.async_add_executor_job(matches_spoken_language, caption, voice_language)):
                        line = frame.replace("{a}", caption)
            elif result.get("description"):
                line = f"Someone's at the door: {visit['description']}."
            if not current():
                return None
            await self.speech.async_say(line, "normal", None, source="visitors")
        if (not visit.get("household") and (kind == "delivery" or visit["parcel"]) and self._parcel_alerts()
                and current()):
            if scope is not None:
                scope.late = True
            requested = self._last
            self._schedule(PARCEL_RECHECK, lambda: self._async_parcel_check(visit, scope, requested), visit=scope)
        return visit

    def awaiting(self, camera: str) -> bool:
        """A door visit is waiting for Frigate's description from this camera."""
        if not self.camera or camera != self.camera.split(".", 1)[-1]:
            return False
        now = dt_util.utcnow()
        return any(v.get("summary_pending") and (t := dt_util.parse_datetime(v.get("time") or "")) and now - t <= SUMMARY_WAIT
                   for v in list(self.log)[:10])

    def _described(self, visit: dict[str, Any], line: str) -> None:
        if self.on_described is not None:
            self.on_described(visit, line)

    @callback
    def summary_arrived(self, item: dict[str, Any]) -> None:
        """Clip watch recorded a summary: describe the door visits that were waiting for Frigate's."""
        camera = self.camera
        if not camera or item.get("camera") != camera.split(".", 1)[-1]:
            return
        start = dt_util.parse_datetime(item.get("time") or "")
        summary = " ".join(str(item.get("summary") or "").split()).rstrip(".")
        if start is None or not summary:
            return
        now = dt_util.utcnow()
        described = []
        for visit in self.log:
            when = dt_util.parse_datetime(visit.get("time") or "")
            if when is None or now - when > SUMMARY_WAIT:
                break  # newest first: the rest are older still
            if visit.get("summary_pending") and start - SUMMARY_SLACK <= when <= start + SUMMARY_SPAN:
                described.append(visit)
        # A review is camera- and time-bound, but visit rows have no shared
        # Frigate ID. Leave ambiguous visits plain rather than guessing.
        if len(described) != 1:
            return
        kind = FROM_CLIP_KIND.get(item.get("kind"), "unknown")
        whose = item.get("whose") if kind == "household" else None
        if kind == "household" and not whose:
            kind = "unknown"  # "someone who lives there", without knowing who, isn't enough to drop a caller
        full = f"{summary}."
        if kind in ("visitor", "unknown") and DELIVERY_WORDS.search(summary):
            kind = "delivery"
        parcel = bool(PARCEL_WORDS.search(summary))
        first, _, rest = summary.partition(" ")
        if first in LOWER_FIRST:
            summary = f"{first.lower()} {rest}".strip()
        for visit in described:
            visit.pop("summary_pending", None)
            visit["described_by"] = "frigate"
            if visit.get("household"):
                continue  # the front door opened from inside: already relabelled
            if kind == "household":
                # The name goes to the phone and the camera notes only: this log is read out in briefings.
                self._described(visit, f"Probably {whose}, not a visitor. {full}")
                self._mark_household(visit, "someone from the house at the front door")
                continue
            visit.update(kind=kind, description=summary, parcel=parcel or visit.get("parcel") is True)
            visit.pop("written_caption", None)
            self._described(visit, full)
        self._save()
        newest = described[0]
        scope = self._visit if self._visit is not None and self._visit.row is newest and self._current(self._visit) else None
        if (not newest.get("household") and (newest["kind"] == "delivery" or newest["parcel"]) and self._parcel_alerts()
                and self.log and self.log[0] is newest):
            if scope is not None:
                scope.late = True
            requested = self._last
            self._schedule(PARCEL_RECHECK, lambda: self._async_parcel_check(newest, scope, requested), visit=scope)

    async def _async_parcel_check(self, visit: dict[str, Any], scope: _DoorstepVisit | None = None,
                                  requested: datetime | None = None) -> None:
        generation, stamp = self._generation, self._stamp()

        def current() -> bool:
            return (generation == self._generation and stamp == self._stamp() and self.log and self.log[0] is visit
                    and not visit.get("household") and self._parcel_alerts() and (
                        self._current(scope) if scope is not None else self._last == requested))

        if not current() or self._busy:
            return
        if scope is not None:
            if not self._zone_clear():
                return  # a departure can schedule the check once the doorstep is clear
            if scope.left is not None and dt_util.utcnow() - scope.left < timedelta(seconds=DOORSTEP_SETTLE):
                self._schedule(DOORSTEP_SETTLE, lambda: self._async_parcel_check(visit, scope), visit=scope)
                return
            scope.late = False
        if not self.watches.spend("doorbell"):
            return
        self._busy = True
        try:
            result = await self._look(
                "Sentient: parcel left?",
                "This is the doorstep after a possible delivery. Is a parcel, package or bag left on the doorstep "
                "or by the door? Omit parcel_left if the doorstep cannot be seen clearly.",
                {"parcel_left": {"description": "True for a visible parcel, false for a clear empty doorstep",
                                 "required": False, "selector": {"boolean": {}}}},
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Sentient could not check for a parcel: %s", err)
            return
        finally:
            self._release_look()
        there = result.get("parcel_left")
        if not current() or (scope is not None and not self._zone_clear()) or not isinstance(there, bool):
            return
        was = self.parcel_waiting
        self.parcel_waiting = there
        if there and not was:
            visit["parcel_left"] = True
            text = visit.get("description") or "someone at the door"
            self._described(visit, f"{text[0].upper()}{text[1:]}. A parcel has been left.")
        self._save()
        if there and not was:
            await self.speech.async_say("A parcel's been left at the front door.", "normal", None, source="visitors")
