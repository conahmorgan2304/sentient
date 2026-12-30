"""Welcome home: when someone gets back, a short word on what happened while they were out.

Triggered by a person entity — or a phone's tracker, for a house whose people are always "home" —
coming home after being away a while. It waits a moment
for them to get inside, then speaks in the busiest room: "Welcome back" — plus, if
anything notable happened (visitors, watches, problems), one or two sentences from the
timeline written by the AI. No names, nothing in quiet hours (unless "welcome until" allows the evening), hush or guest mode.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any, Callable

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .language import write_in
from .request_evidence import privacy_stamp
from .ai import async_generate
from .const import (
    DOMAIN, CONF_WELCOME, CONF_WELCOME_MIN_AWAY, CONF_WELCOME_PEOPLE, CONF_WELCOME_UNTIL, DEFAULT_WELCOME_MIN_AWAY,
    personality_line,
)

_LOGGER = logging.getLogger(__name__)

SETTLE_SECONDS = 75
ONCE_PER = timedelta(minutes=10)
NOTABLE = ["visitor", "watch", "health"]


@dataclass
class _Arrival:
    entity: str
    since: datetime
    arrived: datetime
    stamp: tuple[int, int]
    valid: bool = True


class Welcome:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any], entry_id: str | None = None) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._unsub = None
        self._last: datetime | None = None
        self._pending = None
        self._arrivals: dict[str, _Arrival] = {}
        self._active: _Arrival | None = None
        # when each person actually left: a restart resets a tracker's last_changed, so "away since" can't be
        # read from the state alone (someone out all evening looked away for ten minutes after an update)
        self.left: dict[str, str] = {}
        self._store: Store[dict[str, Any]] | None = Store(hass, 1, f"{DOMAIN}.{entry_id}.welcome") if entry_id else None
        self._loaded = False

    async def async_load(self) -> None:
        if self._store is not None and not self._loaded:
            self.left = {**dict((await self._store.async_load() or {}).get("left") or {}), **self.left}
        self._loaded = True

    def _save(self) -> None:
        if self._store is not None:
            self._store.async_delay_save(lambda: {"left": self.left}, 5)

    @callback
    def async_start(self) -> None:
        self.async_stop()
        if not self.options.get(CONF_WELCOME):
            return
        people = set(self.options.get(CONF_WELCOME_PEOPLE) or [])

        @callback
        def _wanted(event_data) -> bool:
            entity_id = event_data["entity_id"]
            return entity_id in people if people else entity_id.startswith("person.")

        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed, event_filter=_wanted)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._pending:
            self._pending()
            self._pending = None
        for arrival in self._arrivals.values():
            arrival.valid = False
        if self._arrivals:
            self._last = None  # the delayed welcome was never dispatched
        self._arrivals.clear()
        if self._active is not None:
            self._active.valid = False

    @property
    def min_away(self) -> timedelta:
        try:
            minutes = float(self.options.get(CONF_WELCOME_MIN_AWAY) or DEFAULT_WELCOME_MIN_AWAY)
        except (TypeError, ValueError):
            minutes = DEFAULT_WELCOME_MIN_AWAY
        return timedelta(minutes=max(5.0, minutes))

    def _evening_allowed(self) -> bool:
        """True in the evening before the 'welcome until' time, when quiet hours would otherwise hold it back."""
        until = dt_util.parse_time(str(self.options.get(CONF_WELCOME_UNTIL) or ""))
        now = dt_util.now().time()
        return bool(until and now.hour >= 12 and now < until)

    @staticmethod
    def _known(state: State | None) -> bool:
        return (state is not None and state.state not in ("unknown", "unavailable")
                and not state.attributes.get("restored") and not state.attributes.get("assumed_state"))

    def _arrival_current(self, arrival: _Arrival) -> bool:
        people = self.options.get(CONF_WELCOME_PEOPLE) or []
        state = self.hass.states.get(arrival.entity)
        return (arrival.valid and self.options.get(CONF_WELCOME) and self._unsub is not None
                and (arrival.entity in people if people else arrival.entity.startswith("person."))
                and self._known(state) and state.state == "home" and state.last_changed == arrival.arrived
                and privacy_stamp(self._rt()) == arrival.stamp)

    @callback
    def _invalidate_arrival(self, entity: str) -> None:
        if self._active is not None and self._active.entity == entity:
            self._active.valid = False
        if (arrival := self._arrivals.pop(entity, None)) is None:
            return
        arrival.valid = False
        if self._pending is not None:
            self._pending()
            self._pending = None
        if self._arrivals:
            self._schedule_arrival()
        else:
            self._last = None  # no genuine welcome yet: don't suppress a later arrival

    @callback
    def _schedule_arrival(self) -> None:
        if self._pending is not None or not self._arrivals:
            return
        first = min(a.arrived for a in self._arrivals.values())
        delay = max(0.0, SETTLE_SECONDS - (dt_util.utcnow() - first).total_seconds())
        self._pending = async_call_later(self.hass, delay, self._settled)

    @callback
    def _settled(self, _now: datetime) -> None:
        self._pending = None
        self._arrivals = {entity: a for entity, a in self._arrivals.items() if self._arrival_current(a)}
        if not self._arrivals:
            self._last = None
            return
        first = min(self._arrivals.values(), key=lambda a: a.arrived)
        if (dt_util.utcnow() - first.arrived).total_seconds() < SETTLE_SECONDS:
            self._schedule_arrival()
            return
        # Arriving together still produces just one welcome, based on a
        # tracker that really stayed home throughout the settle.
        self._arrivals.clear()
        self._active = first
        self._last = first.arrived

        async def deliver():
            try:
                result = await self.async_welcome(first.since, current=lambda: self._arrival_current(first))
                if result.get("reason") == "arrival changed" and self._active is first:
                    self._last = None
            finally:
                if self._active is first:
                    self._active = None

        self.hass.async_create_background_task(deliver(), "sentient_welcome")

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        entity_id = event.data["entity_id"]
        if not self._known(old) or not self._known(new):
            # Losing reliable source evidence, even with an attribute-only
            # change, cannot be repaired by a later unqualified home report.
            self._invalidate_arrival(entity_id)
            return
        if old.state == "home" and new.state != "home":
            self._invalidate_arrival(entity_id)
            self.left[entity_id] = new.last_changed.isoformat()  # gone out: remember when, across restarts
            self._save()
            return
        if new.state != "home" or old.state == "home":
            return
        away_since = old.last_changed
        if (left := dt_util.parse_datetime(self.left.pop(entity_id, "") or "")) is not None:
            away_since = min(away_since, left)
            self._save()
        if dt_util.utcnow() - away_since < self.min_away:
            return
        if self._active is not None:
            return
        if not self._arrivals and self._last and dt_util.utcnow() - self._last < ONCE_PER:
            return
        if not self._arrivals:
            self._last = dt_util.utcnow()
        self._arrivals[entity_id] = _Arrival(entity_id, away_since, new.last_changed, privacy_stamp(self._rt()))
        self._schedule_arrival()

    async def async_welcome(self, since: datetime, *, current: Callable[[], bool] | None = None) -> dict[str, Any]:
        if current is not None and not current():
            return {"spoken": False, "reason": "arrival changed"}
        rt = self._rt()
        speech = rt.speech
        if speech.guest_mode or (speech.quiet_now() and not self._evening_allowed()):
            why = "guest mode" if speech.guest_mode else "quiet hours"
            rt.timeline.add("system", f"Didn't welcome anyone home: {why}", "welcome home")
            return {"spoken": False, "reason": "quiet"}
        hours = max(0.25, (dt_util.utcnow() - since).total_seconds() / 3600)
        items = list(reversed(rt.timeline.since(hours, NOTABLE, 30)))
        message = "Welcome back."
        if items:
            lines = [
                f"{dt_util.as_local(dt_util.parse_datetime(i['time'])):%H:%M} {i['text']}" for i in items
            ]
            data: dict[str, Any] = {
                "task_name": "Sentient: welcome home",
                "instructions": (
                    "Someone has just come home. In at most two short spoken sentences, starting with "
                    "'Welcome back.', tell them what's worth knowing from this log of while they were out "
                    "(visitors, parcels, things that finished, problems). No names, no times unless useful, "
                    f"Write in {write_in(self.hass, self.options, spoken=True)}. Never say or imply the house was empty. " + personality_line(self.options)
                    + "\n\n" + "\n".join(lines)
                ),
            }
            # The AI gate chooses the configured default or a measured text-only alternative.
            # plain version, used if the AI can't be (today's limit, an outage)
            message = "Welcome back. While you were out: " + "; ".join(i["text"].rstrip(".") for i in items[-3:]) + "."
            try:
                if not rt.watches.spend("welcome"):
                    raise HomeAssistantError("today's AI limit is used up")
                response = await async_generate(self.hass, data)
                text = str((response or {}).get("data") or "").strip()
                if text:
                    message = text
            except Exception as err:  # noqa: BLE001 - a plain welcome is fine
                _LOGGER.debug("Welcome summary failed: %s", err)
        if current is not None and not current():
            return {"spoken": False, "reason": "arrival changed"}
        result = await speech.async_say(message, "normal", source="welcome")
        return result.as_dict()
