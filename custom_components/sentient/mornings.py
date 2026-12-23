"""Mornings that follow the phones' alarms.

The Home Assistant app on a phone reports its next alarm as a sensor (``sensor.<phone>_next_alarm``, a timestamp).
When it falls in a morning (03:00 to midday, house time), that morning:

* the heating is warm by the alarm, when "Warm the house before you're up" is on (``heating.wake_minute``);
* "Nobody's up yet" isn't noted until 90 minutes after the alarm (``innerlife.check_day``), and a morning the phones
  had no alarm for is a lie-in, not late;
* the Sentient Dashboard shows the next morning alarm on its status pane (the House sensor's ``next_alarm``);
* what someone chose under "When the alarm rings, do" is done as it rings (the kettle on, say), once a morning: a snooze
  or a second alarm does nothing more. If Home Assistant knows where that phone is, it has to be at home.

A phone moves its sensor on to the next alarm as soon as one rings, so each morning alarm seen is kept for that day
(in memory: after a restart, today's alarm is known again only if a phone still shows it). Nothing is polled, no AI
is used and nothing leaves the house.

Settings → Quiet & rooms: on or off (off by default), which sensors (every "next alarm" sensor when none are
chosen), and what to do when the alarm rings, with a switch of its own (off by default; the choice is kept while off).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CONF_MORNINGS = "morning_alarms"
CONF_ALARM_SENSORS = "alarm_sensors"
MORNING_FROM = 3 * 60  # an alarm from 03:00…
MORNING_UNTIL = 12 * 60  # …to midday is a getting-up alarm; an afternoon nap alarm isn't
CONF_RING = "alarm_ring"
CONF_RING_ACTIONS = "alarm_actions"
KEEP_DAYS = 3
LEAD = timedelta(seconds=5)  # a phone moves its sensor on in the very second it rings, so be just ahead of that


def _confirmed(hass: HomeAssistant, actions: list[dict[str, Any]], context: Context) -> bool:
    """Only simple power changes with a report tied to this run are verifiable here."""
    from .sleep import _targets

    for action in actions:
        service = action.get("action") or action.get("service")
        targets = _targets(action)
        if (not isinstance(service, str) or not targets or action.get("data") or action.get("data_template")
                or service.split(".")[0] not in {"light", "switch", "fan", "input_boolean"}
                or service.partition(".")[2] not in {"turn_on", "turn_off"}):
            return False
        for target in targets:
            state = hass.states.get(target)
            if (state is None or state.state != service.rsplit("_", 1)[1]
                    or context.id not in (state.context.id, state.context.parent_id)):
                return False
    return bool(actions)


class Mornings:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], entry_id: str = "",
                 rt_getter: Callable[[], Any] = lambda: None) -> None:
        self.hass = hass
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] | None = Store(hass, 1, f"{DOMAIN}.{entry_id}.mornings") if entry_id else None
        self._started = False
        self._generation = 0
        self._timer: Callable[[], None] | None = None
        self._ran_on = ""  # local date the alarm's actions last ran, kept across a restart
        self._handled: set[tuple[str, str]] = set()  # (sensor, alarm time) already dealt with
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
        if any(self._options.get(k) != value.get(k) for k in (CONF_MORNINGS, CONF_RING, CONF_RING_ACTIONS, CONF_ALARM_SENSORS)):
            self._generation += 1
        self._options = value
        if self.enabled != was:
            self._notify()  # switched on or off: the House sensor shows or drops the next alarm
        self._schedule()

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
        if self._store is not None:
            self._ran_on = str((await self._store.async_load() or {}).get("ran_on") or "")
        self._started = True
        self._schedule()

    @callback
    def async_stop(self) -> None:
        self._started = False
        self._generation += 1
        self._schedule()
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
        self._schedule()
        self._notify()

    def _alarms(self) -> list[datetime]:
        """Every phone's next alarm still to come, in house time."""
        return [when for when, _ in self._by_phone()]

    def _by_phone(self) -> list[tuple[datetime, str]]:
        now = dt_util.now()
        out = []
        for entity_id in self.sensors():
            state = self.hass.states.get(entity_id)
            when = dt_util.parse_datetime(state.state) if state is not None else None
            if when is not None and when.tzinfo is not None and when > now - timedelta(minutes=1):
                out.append((dt_util.as_local(when), entity_id))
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

    # ----- when it rings -----------------------------------------------------------------
    @callback
    def _schedule(self) -> None:
        """Be ready for the next morning alarm that has something to do. Called whenever a phone's alarm or the
        settings change, so an alarm moved or switched off on the phone takes its actions with it."""
        if self._timer is not None:
            self._timer()
            self._timer = None
        if not (self._started and self.enabled and self.options.get(CONF_RING) and self.options.get(CONF_RING_ACTIONS)):
            return
        for when, entity_id in self._by_phone():
            if (not MORNING_FROM <= when.hour * 60 + when.minute < MORNING_UNTIL
                    or when.date().isoformat() == self._ran_on or (entity_id, when.isoformat()) in self._handled):
                continue

            generation = self._generation

            @callback
            def ring(_now: datetime, when: datetime = when, entity_id: str = entity_id) -> None:
                if generation != self._generation:
                    return
                self._timer = None
                self._handled = {(entity, at) for entity, at in self._handled if at[:10] >= when.date().isoformat()}
                self._handled.add((entity_id, when.isoformat()))
                self.hass.async_create_task(self._ring(when, entity_id, generation))

            self._timer = async_track_point_in_time(self.hass, ring, when - LEAD)
            return

    def _phone_away(self, entity_id: str) -> bool:
        """Home Assistant tracks the phone this alarm is on, and it isn't known to be at home."""
        registry = er.async_get(self.hass)
        sensor = registry.async_get(entity_id)
        if sensor is None or sensor.device_id is None:
            return False
        trackers = [state.state for row in er.async_entries_for_device(registry, sensor.device_id)
                    if row.domain == "device_tracker" and (state := self.hass.states.get(row.entity_id)) is not None]
        return bool(trackers) and "home" not in trackers

    async def _ring(self, when: datetime, entity_id: str, generation: int) -> None:
        def current() -> bool:
            return (self._started and self.enabled and self.options.get(CONF_RING) and self._generation == generation
                    and (when, entity_id) in self._by_phone())

        if not current() or self._ran_on == when.date().isoformat():
            return
        if self._phone_away(entity_id):
            self._note("mode", "The morning alarm rang, but its phone isn't at home, so nothing was switched on")
            self._schedule()  # another phone may still have one this morning
            return
        previous = self._ran_on
        self._ran_on = when.date().isoformat()  # before running: a restart in the middle mustn't do it twice
        if self._store is not None:
            try:
                await self._store.async_save({"ran_on": self._ran_on})
            except OSError:
                _LOGGER.exception("Sentient couldn't note that the morning alarm rang")
        if not self._started:
            return  # the unloaded instance must not write over its replacement
        if not current() or self._phone_away(entity_id):
            # The reservation prevents duplicate starts during the write. No action
            # started, so a moved alarm can still run later this morning.
            self._ran_on = previous
            if self._store is not None:
                try:
                    await self._store.async_save({"ran_on": previous})
                except OSError:
                    _LOGGER.exception("Sentient couldn't clear a cancelled morning alarm")
            self._schedule()
            return
        self._schedule()
        from .never import names, touches
        from .own import own_context
        from .shortcuts import async_run_actions
        from .sleep import _targets

        actions = self.options.get(CONF_RING_ACTIONS) or []
        failed = "What you set for the morning alarm didn't run"
        if hit := touches(self.hass, actions):
            self._note("health", failed, names(self.hass, hit))
            return
        gone = [state.name if state else entity for action in actions for entity in _targets(action)
                if (state := self.hass.states.get(entity)) is None or state.state in ("unknown", "unavailable")]
        context = own_context(self.hass, "morning alarm")
        try:
            await async_run_actions(self.hass, actions, "morning alarm", context=context, before_run=lambda: (
                current() and not self._phone_away(entity_id) and not touches(self.hass, actions)))
        except Exception as err:  # noqa: BLE001
            if not current():
                return
            _LOGGER.warning("Sentient morning alarm actions failed: %s", err)
            self._note("health", failed, str(err)[:200])
            return
        if gone:
            self._note("health", "Something you set for the morning alarm was offline", ", ".join(gone))
        elif _confirmed(self.hass, actions, context):
            self._note("mode", "The morning alarm rang, so what you set for it was done")
        else:
            self._note("mode", "Home Assistant accepted the morning alarm actions. Device changes were not checked")

    def _note(self, kind: str, text: str, detail: str | None = None) -> None:
        if (rt := self._rt()) is not None:
            rt.timeline.add(kind, text, detail)
