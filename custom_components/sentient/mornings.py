"""Mornings that follow the phones' alarms.

The Home Assistant app on a phone reports its next alarm as a sensor (``sensor.<phone>_next_alarm``, a timestamp).
When it falls in a morning (03:00 to midday, house time), that morning:

* the heating is warm by the alarm, when "Warm the house before you're up" is on (``heating.wake_minute``);
* "Nobody's up yet" isn't noted until 90 minutes after the alarm (``innerlife.check_day``), and a morning the phones
  had no alarm for is a lie-in, not late;
* the Sentient Dashboard shows the next morning alarm on its status pane (the House sensor's ``next_alarm``).

A phone moves its sensor on to the next alarm as soon as one rings, so each morning alarm seen is kept for that day
(in memory: after a restart, today's alarm is known again only if a phone still shows it). Nothing is polled, no AI
is used and nothing leaves the house.

Settings → Quiet & rooms: on or off (off by default) and which sensors (every "next alarm" sensor when none are
chosen).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

CONF_MORNINGS = "morning_alarms"
CONF_ALARM_SENSORS = "alarm_sensors"
MORNING_FROM = 3 * 60  # an alarm from 03:00…
MORNING_UNTIL = 12 * 60  # …to midday is a getting-up alarm; an afternoon nap alarm isn't
KEEP_DAYS = 3


class Mornings:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any]) -> None:
        self.hass = hass
        self.listeners: list[Callable[[], None]] = []  # the House sensor, to show the next alarm
        self._options: dict[str, Any] = {}
        self.options = options
        self.seen: dict[str, int] = {}  # local date -> earliest morning alarm minute seen for it
        self._unsub = None

    @property
    def options(self) -> dict[str, Any]:
        return self._options

    @options.setter
    def options(self, value: dict[str, Any]) -> None:
        was = self.enabled
        self._options = value
        if self.enabled != was:
            self._notify()  # switched on or off: the House sensor shows or drops the next alarm

    @property
    def enabled(self) -> bool:
        return bool(self._options.get(CONF_MORNINGS))

    @callback
    def _notify(self) -> None:
        for listener in list(self.listeners):
            listener()

    def sensors(self) -> list[str]:
        """The chosen alarm sensors, else every timestamp sensor called "next alarm"."""
        chosen = self.options.get(CONF_ALARM_SENSORS) or []
        if chosen:
            return [entity_id for entity_id in chosen if isinstance(entity_id, str)]
        return [state.entity_id for state in self.hass.states.async_all("sensor")
                if state.attributes.get("device_class") == "timestamp" and "next_alarm" in state.entity_id]

    async def async_start(self) -> None:
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed, event_filter=self._wanted)
        self._read_all()

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        self.seen.clear()

    @callback
    def _wanted(self, data: dict[str, Any]) -> bool:
        # runs for every state change in the house: string checks only
        if not self.enabled:
            return False
        entity_id = data["entity_id"]
        chosen = self.options.get(CONF_ALARM_SENSORS) or []
        return entity_id in chosen if chosen else entity_id.startswith("sensor.") and "next_alarm" in entity_id

    @callback
    def _changed(self, _event: Event) -> None:
        self._read_all()
        self._notify()

    def _alarms(self) -> list[datetime]:
        """Every phone's next alarm still to come, in house time."""
        now = dt_util.now()
        out = []
        for entity_id in self.sensors():
            state = self.hass.states.get(entity_id)
            when = dt_util.parse_datetime(state.state) if state is not None else None
            if when is not None and when.tzinfo is not None and when > now - timedelta(minutes=1):
                out.append(dt_util.as_local(when))
        return sorted(out)

    @callback
    def _read_all(self) -> None:
        """Note each morning alarm the phones show. One still to come that a phone no longer shows was switched off or
        moved, so it is dropped; one that has rung is kept for the rest of its day."""
        now = dt_util.now()
        today, minute_now = now.date().isoformat(), now.hour * 60 + now.minute
        keep_from = (now.date() - timedelta(days=KEEP_DAYS)).isoformat()
        seen = {day: minute for day, minute in self.seen.items()
                if keep_from <= day and (day < today or (day == today and minute <= minute_now))}
        for when in self._alarms():
            minute = when.hour * 60 + when.minute
            if MORNING_FROM <= minute < MORNING_UNTIL:
                day = when.date().isoformat()
                seen[day] = min(minute, seen.get(day, minute))
        self.seen = seen

    def alarm_minute(self, day: date | datetime) -> int | None:
        """That morning's alarm (minutes after midnight), when a phone has one for it."""
        if not self.enabled:
            return None
        day = day.date() if isinstance(day, datetime) else day
        self._read_all()
        return self.seen.get(day.isoformat())

    def lie_in(self, day: date | datetime) -> bool:
        """True when the phones are known to have had no alarm this morning: their next alarm is after it."""
        if not self.enabled:
            return False
        day = day.date() if isinstance(day, datetime) else day
        if self.alarm_minute(day) is not None:
            return False
        alarms = self._alarms()
        return bool(alarms) and all(when.date() > day for when in alarms)

    def next_alarm(self) -> datetime | None:
        """The next morning alarm (for the dashboard, which shows it from the evening before), else None."""
        if not self.enabled:
            return None
        for when in self._alarms():
            if MORNING_FROM <= when.hour * 60 + when.minute < MORNING_UNTIL:
                return when
        return None
