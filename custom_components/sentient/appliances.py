"""Appliances: how long things normally run, when they've finished, and when one seems stuck.

Watches the appliances chosen in Settings — or, if none are chosen, every robot vacuum and any power
sensor whose name says washing machine, dryer or dishwasher. An appliance is running while:
* a power sensor reads more than a few watts (5 W by default) — finished once it has stayed below
  that for five minutes (so a pause mid-wash doesn't count; half a minute for short runs like a kettle);
* anything else is in a working state (on, running, cleaning, washing, heating…) — finished when it
  goes back to rest.

Each finished run's length is kept (the last 20). With three or more it knows the usual length:
* when a run finishes it says so, in plain words with no AI (the AI-driven noticer leaves these
  appliances alone, which saves calls);
* if a run goes on well past the usual (half as long again, and at least 20 minutes more), it says once
  that it seems stuck; a robot vacuum reporting an error says so straight away;
* voices know what's running and roughly when it'll be done, when at least three previous runs lasted
  longer than the current elapsed time; a time already passed is never offered as a prediction;
* start-of-run estimates are measured against later continuously observed completions, never against
  the old history that generated them; missing completion evidence is counted separately, and
  only a fresh running report beyond the recorded range proves an overrun.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
import hashlib
import logging
import re
from statistics import mean, median
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_APPLIANCE_ANNOUNCE,
    CONF_APPLIANCE_NAMES,
    CONF_APPLIANCE_WATTS,
    CONF_APPLIANCES,
    DEFAULT_APPLIANCE_WATTS,
    DOMAIN,
)
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

RESTING = {"off", "idle", "standby", "docked", "stopped", "done", "complete", "completed", "finished", "ready",
           "ready to start", "no program", "paused", "charging", "charged", "end", "none", "0",
           # how Home Connect, Miele and SmartThings say it isn't working: idle, over, or set to start later
           "inactive", "not running", "program ended", "programmed", "waiting to start", "delayedstart", "stop", "finish"}
IGNORED = {"unavailable", "unknown", "not connected"}
ERROR = {"error", "fault", "stuck", "jammed"}
MIN_RUN = timedelta(minutes=1)
POWER_SETTLE = timedelta(minutes=5)  # a long run (a wash) may pause: wait this long before calling it done
SHORT_SETTLE = timedelta(seconds=30)  # a short run (a kettle) is done when it's done
# 17 Nov live: driven by remote control, the vacuum went cleaning → idle → cleaning three times, then docked. Each idle
# was counted as stuck "away from its dock" and said "finished". A vacuum stopped off its dock is now a pause: the
# run is finished after VACUUM_PAUSE, and only counts as not making it back if it's still off its dock after VACUUM_LOST.
VACUUM_PAUSE = timedelta(minutes=10)
VACUUM_LOST = timedelta(minutes=60)
NEWS_HOURS, SHORT_NEWS_HOURS = 2, 0.25  # how long an unheard "finished" is worth passing on: a wash, a kettle
LONG_RUN = timedelta(minutes=15)
KEEP_RUNS = 20
MIN_FORECAST_RUNS = 3
KEEP_FORECAST_ERRORS = 20
FORECAST_OUTCOMES = ("within", "outside", "overrun", "unverified")
STUCK_FACTOR = 1.5
STUCK_EXTRA = timedelta(minutes=20)
AUTO_NAMES = re.compile(r"wash|dryer|drier|dishwasher|tumble", re.I)
MEASUREMENT = re.compile(r"\s+(power|energy|consumption|current|plug|outlet|socket|state|status)$", re.I)
DISCOVERY_ATTRIBUTES = ("friendly_name", "device_class", "unit_of_measurement")


def _plain(state: str) -> str:
    """'No Program' and 'no_program' are the same state: integrations write it either way."""
    return state.lower().replace("_", " ")


def appliance_pattern(extra: Any = None) -> re.Pattern[str]:
    """The built-in appliance words plus any the house added in its own language."""
    words = [AUTO_NAMES.pattern]
    for word in str(extra or "").replace("\n", ",").split(","):
        word = word.strip()
        if word:
            words.append(re.escape(word))
    return re.compile("|".join(words), re.I)


def _mins(td: timedelta | float) -> str:
    m = round(td.total_seconds() / 60 if isinstance(td, timedelta) else td)
    if m < 60:
        return f"{m} min"
    return f"{m // 60}h {m % 60:02d}m" if m % 60 else f"{m // 60}h"


@dataclass
class StartForecast:
    start: str
    estimate: float
    low: float
    high: float
    source: str | None
    overrun: bool = False

    @classmethod
    def from_saved(cls, raw: Any) -> StartForecast | None:
        if not isinstance(raw, dict):
            return None
        start, source, overrun = raw.get("start"), raw.get("source"), raw.get("overrun")
        low, estimate, high = (finite_float(raw.get(key)) for key in ("low", "estimate", "high"))
        if (not isinstance(start, str) or not dt_util.parse_datetime(start)
                or not isinstance(overrun, bool) or not _valid_source(source)
                or low is None or estimate is None or high is None or not 0 < low <= estimate <= high):
            return None
        return cls(start, estimate, low, high, source, overrun)


def _valid_source(value: Any) -> bool:
    return value is None or (isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None)


class Appliances:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.appliances")
        self.runs: dict[str, list[float]] = {}  # entity -> minutes of finished runs
        self.running: dict[str, str] = {}  # entity -> iso start
        self._low: dict[str, datetime] = {}  # power sensor -> since when it's been low mid-run
        self._stale_after: dict[str, float] = {}  # "The kettle's finished." -> hours it stays news
        self._warned: set[str] = set()  # stuck already said for this run
        self.last: dict[str, dict[str, Any]] = {}  # entity -> last finished run
        self.errors: dict[str, list[str]] = {}  # entity -> when it got stuck or didn't make it back to its dock
        self._paused: dict[str, datetime] = {}  # vacuum -> when it stopped away from its dock
        # These samples are out-of-sample: estimated before the run completes.
        # Persist pending forecasts only to account for lost coverage, not to resume scoring.
        self.forecast_errors: dict[str, list[float]] = {}
        self._start_forecasts: dict[str, StartForecast] = {}
        self.forecast_outcomes: dict[str, list[dict[str, Any]]] = {}
        self._uncertain_run: set[str] = set()
        self._unsubs: list = []
        self._ready = False
        self._pattern: re.Pattern[str] | None = None
        self._pattern_names: str | None = None
        self._automatic: dict[str, None] = {}
        self._chosen: tuple[str, ...] = ()
        self._handled: set[str] | None = None
        self._handled_devices: set[str] = set()

    @callback
    def async_listen(self) -> None:
        """Keep membership current as soon as Noticer can ask about it."""
        if not self._unsubs:
            self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed))
            self._unsubs.append(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed))

    async def async_start(self) -> None:
        self.async_listen()
        listener = self._unsubs[0]
        data = await self._store.async_load() or {}
        if not self._unsubs or self._unsubs[0] is not listener:
            return
        self.runs = {k: list(v) for k, v in (data.get("runs") or {}).items()}
        self.running = dict(data.get("running") or {})
        saved_errors = data.get("forecast_errors") or {}
        self.forecast_errors = {
            entity: [value for raw in values[-KEEP_FORECAST_ERRORS:]
                     if (value := finite_float(raw)) is not None and value >= 0]
            for entity, values in saved_errors.items() if isinstance(values, list)
        } if isinstance(saved_errors, dict) else {}
        self._start_forecasts.clear()
        saved_outcomes = data.get("forecast_outcomes") or {}
        self.forecast_outcomes = {
            entity: [row for row in rows[-KEEP_FORECAST_ERRORS:] if isinstance(row, dict)
                     and row.get("status") in FORECAST_OUTCOMES and _valid_source(row.get("source"))]
            for entity, rows in saved_outcomes.items() if isinstance(rows, list)
        } if isinstance(saved_outcomes, dict) else {}
        pending = data.get("pending_forecasts") or {}
        if isinstance(pending, dict):
            for entity, raw in pending.items():
                if (forecast := StartForecast.from_saved(raw)) is not None:
                    self._record_outcome(entity, forecast, "overrun" if forecast.overrun else "unverified")
        self._uncertain_run = set(self.running)  # runtime continuity across a restart cannot be established
        self.last = dict(data.get("last") or {})
        # "stuck" (1.12.9): the old "errors" counted every pause away from the dock (remote control), so they're dropped
        self.errors = {k: list(v) for k, v in (data.get("stuck") or {}).items()}
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))
        # anything that stopped while Home Assistant was off
        for entity_id in list(self.running):
            st = self.hass.states.get(entity_id)
            if st is not None and _plain(st.state) not in IGNORED and not self._working(st):
                self.running.pop(entity_id, None)
                self._uncertain_run.discard(entity_id)
        self._ready = True
        self._save()

    @callback
    def async_stop(self) -> None:
        self._ready = False
        while self._unsubs:
            self._unsubs.pop()()
        self._pattern = None
        self._automatic.clear()
        self._handled = None
        self._handled_devices.clear()
        if self._start_forecasts:
            for entity_id in list(self._start_forecasts):
                self._invalidate_forecast(entity_id)
        self._uncertain_run.clear()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"runs": self.runs, "running": self.running, "last": self.last,
                                               "stuck": self.errors, "forecast_errors": self.forecast_errors,
                                               "forecast_outcomes": self.forecast_outcomes,
                                               "pending_forecasts": {entity: asdict(forecast)
                                                                     for entity, forecast in self._start_forecasts.items()}}, 5)

    # ----- which, and whether it's working -----------------------------------------------
    def _watching(self) -> Collection[str]:
        selected = self.options.get(CONF_APPLIANCES)
        chosen = tuple(e for e in selected if self.hass.states.get(e)) if selected else ()
        if chosen != self._chosen:
            self._chosen = chosen
            self._handled = None
        if chosen:
            return chosen
        names = self.options.get(CONF_APPLIANCE_NAMES)
        if self._pattern is None or names != self._pattern_names:
            self._pattern_names = names
            self._pattern = appliance_pattern(names)
            self._automatic = dict.fromkeys(s.entity_id for s in self.hass.states.async_all("vacuum"))
            self._automatic.update(dict.fromkeys(
                s.entity_id for s in self.hass.states.async_all("sensor") if self._matches(s, self._pattern)
            ))
            self._handled = None
        return self._automatic

    def watched(self) -> list[str]:
        watched = self._watching()
        return list(watched) if self._chosen else sorted(watched, key=lambda entity: not entity.startswith("vacuum."))

    def _matches(self, state: State, pattern: re.Pattern[str]) -> bool:
        return state.domain == "vacuum" or bool(self._is_power(state) and pattern.search(f"{state.entity_id} {state.name}"))

    def _update_discovery(self, old: State | None, new: State | None) -> None:
        state = new or old
        if self._pattern is None or state is None or state.domain not in ("sensor", "vacuum"):
            return
        if old is not None and new is not None and (state.domain == "vacuum" or all(
            old.attributes.get(key) == new.attributes.get(key) for key in DISCOVERY_ATTRIBUTES
        )):
            return
        entity_id = state.entity_id
        matches = new is not None and self._matches(new, self._pattern)
        if matches == (entity_id in self._automatic):
            return
        if matches:
            self._automatic[entity_id] = None
        else:
            del self._automatic[entity_id]
        self._handled = None

    def handled(self) -> set[str]:
        """The appliances and every other entity on the same devices (a kettle's status sensor, say)."""
        return set(self._handled_members())

    def _handled_members(self) -> set[str]:
        watched = self._watching()
        if self._handled is not None:
            return self._handled
        reg = er.async_get(self.hass)
        self._handled_devices = {entry.device_id for entity_id in watched
                                 if (entry := reg.async_get(entity_id)) is not None and entry.device_id}
        self._handled = set(watched)
        for device in self._handled_devices:
            self._handled.update(entry.entity_id for entry in er.async_entries_for_device(reg, device))
        return self._handled

    def handles(self, event: Event[EventStateChangedData]) -> bool:
        """Apply the same event before Noticer, the earlier listener, decides."""
        new = event.data["new_state"]
        self._update_discovery(event.data["old_state"], new)
        return new is not None and new.entity_id in self._handled_members()

    @callback
    def _registry_changed(self, event: Event) -> None:
        data = event.data
        former_id = data.get("old_entity_id")
        for entity_id in (data.get("entity_id"), former_id):
            if (forecast := self._start_forecasts.get(entity_id)) is not None and forecast.source != self._source(entity_id):
                self._invalidate_forecast(entity_id)
        if self._handled is None:
            return
        if data["action"] == "update" and not former_id and not {"device_id", "disabled_by"} & data["changes"].keys():
            return
        entity_id = data["entity_id"]
        if entity_id in self._handled or former_id in self._handled:
            self._handled = None
        elif self._handled_devices and (entry := er.async_get(self.hass).async_get(entity_id)) is not None:
            if entry.device_id in self._handled_devices:
                self._handled = None

    @staticmethod
    def _is_power(st: State) -> bool:
        return st.domain == "sensor" and (
            st.attributes.get("device_class") == "power" or st.attributes.get("unit_of_measurement") in ("W", "kW")
        )

    def _watts(self, st: State) -> float | None:
        try:
            value = float(st.state)
        except ValueError:
            return None
        return value * 1000 if st.attributes.get("unit_of_measurement") == "kW" else value

    def _working(self, st: State) -> bool:
        if self._is_power(st):
            watts = self._watts(st)
            return watts is not None and watts > float(self.options.get(CONF_APPLIANCE_WATTS, DEFAULT_APPLIANCE_WATTS))
        state = _plain(st.state)
        return state not in RESTING and state not in IGNORED and state not in ERROR

    def _friendly(self, entity_id: str, name: str) -> str:
        """'Washing machine power' -> 'Washing machine'; the device's own name wins, in any language."""
        if device_name := self._device_name(entity_id):
            return device_name
        return MEASUREMENT.sub("", name.strip())

    def _device_name(self, entity_id: str) -> str | None:
        """The name the house gave the device this sensor belongs to ('Küche - Geschirrspüler')."""
        try:
            from homeassistant.helpers import device_registry as dr, entity_registry as er

            entry = er.async_get(self.hass).async_get(entity_id)
            if entry is None or not entry.device_id:
                return None
            device = dr.async_get(self.hass).async_get(entry.device_id)
        except Exception:  # noqa: BLE001 - a missing registry is no reason to stop the appliances
            return None
        return (getattr(device, "name_by_user", None) or getattr(device, "name", None) or "").strip() or None

    def _durations(self, entity_id: str) -> list[float]:
        return [value for raw in self.runs.get(entity_id, ())[-KEEP_RUNS:]
                if (value := finite_float(raw)) is not None and value > 0]

    def usual(self, entity_id: str) -> float | None:
        runs = self._durations(entity_id)
        return median(runs) if len(runs) >= MIN_FORECAST_RUNS else None

    def _source(self, entity_id: str) -> str | None:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None:
            return None
        identity = (entry.id, entry.unique_id, entry.platform, entry.config_entry_id, entry.device_id)
        return hashlib.sha256(repr(identity).encode()).hexdigest()

    def _record_outcome(self, entity_id: str, forecast: StartForecast, status: str) -> None:
        rows = self.forecast_outcomes.setdefault(entity_id, [])
        rows.append({"status": status, "source": forecast.source})
        del rows[:-KEEP_FORECAST_ERRORS]

    def _invalidate_forecast(self, entity_id: str) -> None:
        if (forecast := self._start_forecasts.pop(entity_id, None)) is not None:
            self._record_outcome(entity_id, forecast, "overrun" if forecast.overrun else "unverified")
            self._save()
        self._uncertain_run.add(entity_id)

    def _observe_overrun(self, entity_id: str, state: State | None, now: datetime) -> None:
        forecast = self._start_forecasts.get(entity_id)
        if forecast is None:
            return
        if forecast.source != self._source(entity_id):
            self._invalidate_forecast(entity_id)
            return
        if (forecast.overrun or entity_id in self._low or entity_id in self._paused
                or not self._forecast_readable(state) or not self._working(state)):
            return
        # Elapsed clock time alone is not proof of a running appliance: require a fresh report
        # from its actual source after its previously observed maximum run.
        started = dt_util.parse_datetime(forecast.start)
        reported = state.last_reported
        if (started is not None and reported <= now
                and round((reported - started).total_seconds() / 60, 1) > forecast.high):
            forecast.overrun = True
            self._save()

    def _forecast_readable(self, state: State | None) -> bool:
        return (state is not None and _plain(state.state) not in IGNORED | ERROR | {"pause", "paused"}
                and not state.attributes.get("restored") and not state.attributes.get("assumed_state")
                and (not self._is_power(state) or finite_float(state.state) is not None))

    def _forecast(self, entity_id: str, state: State | None, elapsed: float) -> dict[str, Any]:
        """Conditional estimate, not a promise: past shorter cycles no longer fit this run."""
        if (entity_id in self._uncertain_run or entity_id in self._low or entity_id in self._paused
                or not self._forecast_readable(state) or not self._working(state) or elapsed < 0):
            return {"forecast_status": "unknown_progress"}
        runs = self._durations(entity_id)
        if len(runs) < MIN_FORECAST_RUNS:
            return {"forecast_status": "learning"}
        comparable = [minutes for minutes in runs if minutes > elapsed]
        if len(comparable) < MIN_FORECAST_RUNS:
            return {"forecast_status": "too_few_longer_runs", "forecast_samples": len(comparable)}
        return {"forecast_status": "estimated", "forecast_samples": len(comparable),
                "forecast_minutes": median(comparable)}

    # ----- watching ----------------------------------------------------------------------
    @callback
    def _changed(self, event: Event) -> None:
        new, old = event.data.get("new_state"), event.data.get("old_state")
        self._update_discovery(old, new)
        if not self._ready:
            return
        if (state := new or old) is not None and state.entity_id in self.running and not self._forecast_readable(new):
            self._invalidate_forecast(state.entity_id)
        if new is None or _plain(new.state) in IGNORED or new.entity_id not in self._watching():
            return
        entity_id, now = new.entity_id, dt_util.utcnow()
        if new.state.lower() in ERROR and (old is None or old.state.lower() not in ERROR):
            self._error(entity_id)
            self.hass.async_create_task(self._async_say(f"{self._friendly(new.entity_id, new.name)} seems to be stuck.", "stuck", entity_id),
                                        eager_start=False)
        working = self._working(new)
        if new.domain == "vacuum" and new.state.lower() != "idle":
            self._paused.pop(entity_id, None)  # working again (same run) or back on its dock
        if working:
            self._low.pop(entity_id, None)
            if entity_id not in self.running:
                self.running[entity_id] = now.isoformat()
                self._warned.discard(entity_id)
                self._uncertain_run.discard(entity_id)
                # First seeing a device already running doesn't establish its start.
                if not self._forecast_readable(old) or self._working(old) or not self._forecast_readable(new):
                    self._invalidate_forecast(entity_id)
                elif (estimate := self.usual(entity_id)) is not None:
                    durations = self._durations(entity_id)
                    self._start_forecasts[entity_id] = StartForecast(
                        self.running[entity_id], estimate, min(durations), max(durations), self._source(entity_id))
                self._save()
            self._observe_overrun(entity_id, new, now)
            return
        if entity_id not in self.running:
            return
        if self._is_power(new):
            self._low.setdefault(entity_id, now)  # finished once it stays low (checked each minute)
            return
        if new.state.lower() in ERROR:
            return  # not finished: waiting to be helped
        if new.domain == "vacuum" and new.state.lower() == "idle":
            self._invalidate_forecast(entity_id)  # pause is not a verified completion
            self._paused.setdefault(entity_id, now)  # stopped off its dock: paused (remote control) or lost
            return
        self._finish(entity_id, now)

    def _error(self, entity_id: str) -> None:
        now = dt_util.utcnow()
        self.errors[entity_id] = [t for t in self.errors.get(entity_id, [])
                                  if now - dt_util.parse_datetime(t) < timedelta(days=14)][-20:] + [now.isoformat()]
        self._save()

    @callback
    def _tick(self, now: datetime) -> None:
        now = dt_util.as_utc(now)
        for entity_id, since in list(self._low.items()):
            started = dt_util.parse_datetime(self.running.get(entity_id) or "")
            settle = POWER_SETTLE if started is None or since - started > LONG_RUN else SHORT_SETTLE
            if now - since >= settle:
                self._low.pop(entity_id, None)
                if entity_id in self.running:
                    self._finish(entity_id, since)
        for entity_id, since in list(self._paused.items()):
            if entity_id in self.running and now - since >= VACUUM_PAUSE:
                self._finish(entity_id, since)  # it stopped then: that's when the run ended
            if now - since >= VACUUM_LOST:
                self._paused.pop(entity_id, None)
                self._error(entity_id)  # an hour off its dock: it didn't make it back
        if self._start_forecasts:
            watched = self._watching()
            for entity_id in list(self._start_forecasts):
                if entity_id not in watched:
                    self._invalidate_forecast(entity_id)
                else:
                    self._observe_overrun(entity_id, self.hass.states.get(entity_id), now)
        for entity_id, started in list(self.running.items()):
            usual = self.usual(entity_id)
            if usual is None or entity_id in self._warned or entity_id in self._low:
                continue
            ran = now - dt_util.parse_datetime(started)
            if ran > max(timedelta(minutes=usual * STUCK_FACTOR), timedelta(minutes=usual) + STUCK_EXTRA):
                self._warned.add(entity_id)
                st = self.hass.states.get(entity_id)
                name = self._friendly(entity_id, st.name if st else entity_id)
                self.hass.async_create_task(self._async_say(
                    f"{name} has been going {_mins(ran)}; it usually takes about {_mins(usual)}. It may be stuck.",
                    "stuck", entity_id), eager_start=False)

    def _finish(self, entity_id: str, ended: datetime) -> None:
        start_id = self.running.pop(entity_id, "") or ""
        started = dt_util.parse_datetime(start_id)
        forecast = self._start_forecasts.pop(entity_id, None)
        self._uncertain_run.discard(entity_id)
        self._warned.discard(entity_id)
        self._save()
        if started is None or ended - started < MIN_RUN:
            if forecast is not None:
                self._record_outcome(entity_id, forecast, "overrun" if forecast.overrun else "unverified")
            return  # a blip, or someone pressed it by mistake
        ran = ended - started
        usual = self.usual(entity_id)
        actual_minutes = ran.total_seconds() / 60
        if forecast is not None:
            if forecast.start != start_id or forecast.source != self._source(entity_id):
                self._record_outcome(entity_id, forecast, "overrun" if forecast.overrun else "unverified")
            else:
                # Score the prior forecast before adding the actual duration.
                within = forecast.low <= round(actual_minutes, 1) <= forecast.high
                self._record_outcome(entity_id, forecast, "within" if within else "outside")
                errors = self.forecast_errors.setdefault(entity_id, [])
                errors.append(round(abs(actual_minutes - forecast.estimate), 1))
                del errors[:-KEEP_FORECAST_ERRORS]
        self.runs.setdefault(entity_id, []).append(round(actual_minutes, 1))
        del self.runs[entity_id][:-KEEP_RUNS]
        self.last[entity_id] = {"ended": ended.isoformat(), "minutes": round(ran.total_seconds() / 60)}
        self._save()
        st = self.hass.states.get(entity_id)
        name = self._friendly(entity_id, st.name if st else entity_id)
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("appliance", f"{name} finished",
                            f"ran {_mins(ran)}" + (f" (usually {_mins(usual)})" if usual else ""))
        # 26 Dec, live: a boiled kettle was announced most of an hour late
        self._stale_after[f"{name}'s finished."] = NEWS_HOURS if ran > LONG_RUN else SHORT_NEWS_HOURS
        self.hass.async_create_task(self._async_say(f"{name}'s finished.", "finished", entity_id), eager_start=False)

    def news_hours(self, text: str) -> float:
        return self._stale_after.get(text, NEWS_HOURS)

    async def _async_say(self, text: str, what: str, entity_id: str) -> None:
        rt = self._rt()
        if rt is None or not self.options.get(CONF_APPLIANCE_ANNOUNCE, True):
            return
        if rt.speech.mutes is not None and rt.speech.mutes.entity_muted(entity_id):
            return
        try:
            said = await rt.speech.async_say(text, "normal", None, source=f"appliance:{what}")
            if not said.spoken and said.reason not in ("duplicate", "guest_mode") and hasattr(rt, "followyou"):
                rt.followyou.keep(text, source="appliance", hours=self.news_hours(text))
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Appliance remark not said: %s", err)

    # ----- reading -----------------------------------------------------------------------
    def listing(self) -> list[dict[str, Any]]:
        out = []
        now = dt_util.utcnow()
        for entity_id in self.watched():
            st = self.hass.states.get(entity_id)
            usual = self.usual(entity_id)
            item: dict[str, Any] = {
                "entity_id": entity_id, "name": self._friendly(entity_id, st.name) if st else entity_id,
                "running": entity_id in self.running, "usual_minutes": round(usual) if usual else None,
                "runs_seen": len(self._durations(entity_id)),
            }
            if errors := self.forecast_errors.get(entity_id):
                item["start_forecast_checks"] = len(errors)
                item["start_forecast_mean_error_minutes"] = round(mean(errors), 1)
            if rows := self.forecast_outcomes.get(entity_id):
                source = self._source(entity_id)
                counts = {status: sum(row["status"] == status and row.get("source") == source for row in rows)
                          for status in FORECAST_OUTCOMES}
                if sum(counts.values()):
                    item["start_forecast_outcomes"] = counts
            if started := self.running.get(entity_id):
                start = dt_util.parse_datetime(started)
                item["started"] = dt_util.as_local(start).strftime("%H:%M")
                elapsed = (now - start).total_seconds() / 60
                item["minutes_so_far"] = round(elapsed)
                estimate = self._forecast(entity_id, st, elapsed)
                if (minutes := estimate.pop("forecast_minutes", None)) is not None:
                    item["done_about"] = dt_util.as_local(start + timedelta(minutes=minutes)).strftime("%H:%M")
                item.update(estimate)
            if last := self.last.get(entity_id):
                item["last_finished"] = dt_util.as_local(dt_util.parse_datetime(last["ended"])).strftime("%a %H:%M")
                item["last_finished_at"] = last["ended"]
            out.append(item)
        return out

    def prompt_line(self) -> str | None:
        busy = [a for a in self.listing() if a["running"]]
        if not busy:
            return None
        return "Running now: " + "; ".join(
            f"{a['name']} since {a['started']}"
            + (f", estimated done about {a['done_about']} from {a['forecast_samples']} comparable runs"
               if a.get("done_about") else ", no reliable completion estimate")
            + (f" (start estimates missed by {a['start_forecast_mean_error_minutes']:g} min on average"
               f" across {a['start_forecast_checks']} checked runs)" if a.get("start_forecast_checks") else "")
            for a in busy
        ) + "."
