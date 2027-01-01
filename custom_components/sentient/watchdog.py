"""Watchdog: things wearing out, automations fighting, frozen cameras. Plain rules, no AI.

* **Wearing out** — learned slowly from the house's own records:
  - an appliance taking longer and longer to finish (recent runs a third longer than it used to);
  - a robot vacuum getting stuck, or finishing away from its dock, three times in a week;
  - a battery running down at least twice as fast as it used to (daily readings, a month to learn);
  - a device dropping offline four or more times in a week;
  - the heating warming up markedly slower than it did a month ago.
* **Automations fighting** — the same thing switched one way by one automation (or Sentient's auto-off)
  and back by another, within ten minutes, three times in a day. Both are named.
* **Frozen cameras** — a camera that says it's fine but whose picture hasn't changed at all for three
  hours (checked every half hour; only live cameras, not snapshot ones).

Each shows in house health — the overview, the briefing and voices — and on the timeline when it starts.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import logging
from statistics import median
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_change, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_BATTERY_FORECAST, CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD, DOMAIN, EVENT_HEALTH_CHANGED
from .numeric import percentage
from .dropout_forecasts import DropoutForecasts

_LOGGER = logging.getLogger(__name__)

SLOWER_BY = 1.3
SLOWER_MIN = 10  # minutes
STUCK_TIMES = 3
DROPS = 4
HEATING_SLOWER = 0.7
FIGHT_WINDOW = timedelta(minutes=10)
FIGHTS = 3
FROZEN_FOR = timedelta(hours=3)
CAMERA_INTERVAL = timedelta(minutes=30)
MAX_CAMERA_GAP = CAMERA_INTERVAL * 2
FIGHT_DOMAINS = {"light", "switch", "fan", "climate", "cover", "media_player", "input_boolean", "humidifier", "water_heater"}
WEEK = timedelta(days=7)
BATTERY_LOOKAHEAD_DAYS = 7
BATTERY_PLAN_KEEP = 20
BATTERY_OUTCOMES = ("hit", "false_alarm", "miss", "correct_clear", "unverified")
BATTERY_REBOUND = 5  # percentage points of recovery that start a new discharge cycle


def recent_drop_times(times: list[str], now: datetime) -> list[str]:
    """The observed drops in the last seven days, oldest first, not future or invalid rows."""
    recent: list[tuple[datetime, str]] = []
    for stamp in times:
        if not isinstance(stamp, str):
            continue
        try:
            when = dt_util.parse_datetime(stamp)
            if when is not None and when.tzinfo is not None and timedelta(0) <= now - when < WEEK:
                recent.append((when, stamp))
        except (TypeError, ValueError, OverflowError):
            continue
    return [stamp for _, stamp in sorted(recent, key=lambda row: row[0])]


def _days_ago(iso_day: str, today: datetime) -> int:
    try:
        return (today.date() - datetime.fromisoformat(iso_day).date()).days
    except (TypeError, ValueError):
        return 9999


def _discharge_window(samples: list[list], newest_days: int, oldest_days: int, today: datetime) -> list[tuple[int, float]]:
    """Distinct daily readings since the last large rebound, newest reading last."""
    daily = {}
    for sample in samples:
        if not isinstance(sample, (list, tuple)) or len(sample) != 2:
            continue
        day, value = sample
        age = _days_ago(day, today)
        if newest_days <= age <= oldest_days and (level := percentage(value)) is not None:
            daily[age] = level
    window = sorted(daily.items(), reverse=True)
    start = 0
    for index, ((_, before), (_, after)) in enumerate(zip(window, window[1:]), start=1):
        if after - before >= BATTERY_REBOUND:
            start = index
    return window[start:]


def drain_rate(samples: list[list], newest_days: int, oldest_days: int, today: datetime) -> float | None:
    """Net percent lost per day since the latest charge, replacement or large rebound."""
    window = _discharge_window(samples, newest_days, oldest_days, today)
    if len(window) < 5 or (span := window[0][0] - window[-1][0]) < 4:
        return None
    return max(0.0, window[0][1] - window[-1][1]) / span


def _when(days: float) -> str:
    if days < 2:
        return "a day"
    if days < 13:
        return f"{round(days)} days"
    weeks = round(days / 7)
    return f"{weeks} week{'s' if weeks != 1 else ''}"


class Watchdog:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.watchdog")
        self.batteries: dict[str, list[list]] = {}  # entity -> [[day, level]]
        self.battery_sources: dict[str, str | None] = {}
        self.battery_legacy_days: dict[str, list[str]] = {}
        self.battery_plan_samples: dict[str, dict[str, Any]] = {}  # fresh-day evidence for existing battery rows
        self.battery_plans: dict[str, dict[str, Any]] = {}
        self.battery_plan_outcomes: dict[str, list[dict[str, Any]]] = {}
        self.heating: dict[str, list[list]] = {}  # entity -> [[day, rate]]
        self.dropout_forecasts = DropoutForecasts()
        self.drops: dict[str, list[str]] = {}  # device name -> [iso]
        self.fights: dict[str, list[str]] = {}  # "a|b|entity" -> [iso]
        self.cams: dict[str, dict[str, str]] = {}  # camera -> {hash, since}
        self._ctx: dict[str, tuple[str, datetime]] = {}  # context id -> (automation name, when)
        self._last: dict[str, tuple[str, str, datetime]] = {}  # entity -> (who, state, when)
        self._offline: set[str] | None = None
        self._unsubs: list = []

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        for key in ("batteries", "heating", "drops", "fights", "cams", "battery_plans", "battery_plan_outcomes", "battery_plan_samples"):
            setattr(self, key, dict(data.get(key) or {}))
        self._load_battery_sources(data)
        self.dropout_forecasts = DropoutForecasts(data.get("dropout_forecasts"))
        if not self.options.get("offline_cases", True):
            self.dropout_forecasts.clear()
        if data.get("dropout_forecasts") != self.dropout_forecasts.rows and data.get("dropout_forecasts"):
            self._save()  # settle pre-restart pending recurrence forecasts once
        self._unsubs += [
            self.hass.bus.async_listen("automation_triggered", self._automation),
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed),
            self.hass.bus.async_listen(EVENT_HEALTH_CHANGED, self._health),
            async_track_time_change(self.hass, self._daily, hour=10, minute=15, second=0),
            async_track_time_interval(self.hass, self._cameras, CAMERA_INTERVAL),
        ]

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {
            "batteries": self.batteries, "battery_sources": self.battery_sources,
            "battery_legacy_days": self.battery_legacy_days,
            "heating": self.heating, "drops": self.drops,
            "fights": self.fights, "cams": self.cams,
            "battery_plans": self.battery_plans, "battery_plan_outcomes": self.battery_plan_outcomes,
            "battery_plan_samples": self.battery_plan_samples,
            "dropout_forecasts": self.dropout_forecasts.rows,
        }, 10)

    # ----- automations fighting ----------------------------------------------------------
    @callback
    def _automation(self, event: Event) -> None:
        now = dt_util.utcnow()
        self._ctx[event.context.id] = (str(event.data.get("name") or event.data.get("entity_id")), now)
        if len(self._ctx) > 200:
            self._ctx = {k: v for k, v in self._ctx.items() if now - v[1] < timedelta(minutes=5)}

    def _who(self, ctx) -> str | None:
        if ctx.id in self._ctx:
            return self._ctx[ctx.id][0]
        if ctx.parent_id and ctx.parent_id in self._ctx:
            return self._ctx[ctx.parent_id][0]
        rt = self._rt()
        parent = getattr(getattr(rt, "autooff", None), "_parent", None)
        if ctx.parent_id and parent is not None and ctx.parent_id == parent.id:
            return "Sentient auto-off"
        return None

    @callback
    def _changed(self, event: Event) -> None:
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if (new is not None and new.domain == "sensor" and new.attributes.get("device_class") == "battery"
                and new.entity_id in self.batteries):
            self._battery_source_changed(new)
        if new is None or old is None or new.domain not in FIGHT_DOMAINS or new.state == old.state:
            return
        if new.state in ("unavailable", "unknown") or old.state in ("unavailable", "unknown"):
            return
        who = self._who(new.context)
        now = dt_util.utcnow()
        before = self._last.get(new.entity_id)
        if who is None:
            self._last.pop(new.entity_id, None)  # a person or the device: not a fight
            return
        self._last[new.entity_id] = (who, new.state, now)
        if before is None or before[0] == who or before[1] == new.state or now - before[2] > FIGHT_WINDOW:
            return
        key = "|".join(sorted((before[0], who))) + "|" + new.entity_id
        times = [t for t in self.fights.get(key, []) if now - dt_util.parse_datetime(t) < timedelta(days=1)]
        self.fights[key] = times + [now.isoformat()]
        self._save()
        if len(self.fights[key]) == FIGHTS and (rt := self._rt()) is not None:
            rt.health.async_check()  # show it now, not at the next five-minute check

    # ----- devices dropping offline --------------------------------------------------------
    @callback
    def _health(self, event: Event) -> None:
        now_names = {k.split(":", 1)[1] for k in (event.data.get("problems") or {}) if k.startswith("offline:")}
        if self._offline is None:
            self._offline = now_names  # the first look after a start: nothing has "just" dropped
            return
        new = now_names - self._offline - set(event.data.get("offline_resumed") or [])
        self._offline = now_names
        if not new:
            return
        now = dt_util.utcnow()
        for name in new:
            self.drops[name] = recent_drop_times(self.drops.get(name, []), now) + [now.isoformat()]
        self._save()

    def observe_dropouts(self, now: datetime, observations, excluded: set[str], *, paused: bool = False) -> None:
        if not self.options.get("offline_cases", True):
            changed = self.dropout_forecasts.clear()
        else:
            changed = self.dropout_forecasts.observe(now, observations, excluded, paused=paused)
        if changed:
            self._save()

    def dropout_planning(self) -> dict[str, Any]:
        rt = self._rt()
        if not self.options.get("offline_cases", True) or getattr(getattr(rt, "speech", None), "guest_mode", False):
            return {}
        from homeassistant.helpers import device_registry as dr
        from .health import health_ignore_entities, health_ignore_devices

        ignore = health_ignore_entities(self.hass, self.options)
        devices = dr.async_get(self.hass)
        registry = er.async_get(self.hass)
        excluded = set(health_ignore_devices(self.options))
        for device_id in self.dropout_forecasts.tracked:
            device = devices.async_get(device_id)
            if (device is None or device.disabled_by or device_id in ignore
                    or any(e.entity_id in ignore for e in er.async_entries_for_device(registry, device_id))):
                excluded.add(device_id)
        return self.dropout_forecasts.report(dt_util.utcnow(), excluded)

    # ----- daily readings ------------------------------------------------------------------
    @callback
    def _daily(self, _now: datetime) -> None:
        self.sample()

    def sample(self, day: str | None = None) -> None:
        day = day or dt_util.now().date().isoformat()
        for st in self.hass.states.async_all("sensor"):
            if st.attributes.get("device_class") != "battery":
                continue
            level = percentage(st.state, st.attributes.get("unit_of_measurement", "%"))
            if (level is None or st.attributes.get("restored") or st.attributes.get("assumed_state")
                    or not self._ensure_battery_source(st.entity_id)):
                continue
            rows = [r for r in self.batteries.get(st.entity_id, [])
                    if isinstance(r, (list, tuple)) and len(r) == 2 and r[0] != day]
            rows = self._after_battery_replacement(st, rows, dt_util.now())
            rows.append([day, level])
            self.batteries[st.entity_id] = rows[-60:]
            older = set(self.battery_legacy_days.get(st.entity_id, ()))
            if self.battery_sources.get(st.entity_id) is None:
                older.add(day)
            else:
                older.discard(day)
            older.intersection_update(row[0] for row in self.batteries[st.entity_id])
            if older:
                self.battery_legacy_days[st.entity_id] = sorted(older)
            else:
                self.battery_legacy_days.pop(st.entity_id, None)
        rt = self._rt()
        if rt is not None:
            for entity_id, zone in rt.heating.zones.items():
                if zone.get("rate"):
                    rows = [r for r in self.heating.get(entity_id, []) if r[0] != day] + [[day, zone["rate"]]]
                    self.heating[entity_id] = rows[-90:]
        # One forecast opportunity per device per week, from the same daily readings; no additional polling.
        if day == dt_util.now().date().isoformat():
            self._battery_planning()
        self._save()

    # ----- frozen cameras --------------------------------------------------------------------
    @callback
    def _cameras(self, _now: datetime) -> None:
        self.hass.async_create_background_task(self.async_check_cameras(), "sentient_camera_watchdog")

    def _webrtc_only(self, entity_id: str) -> bool:
        """True for a camera that can only stream over WebRTC (a Nest): its snapshots are cached or placeholders."""
        try:
            from homeassistant.components.camera import DATA_COMPONENT

            entity = self.hass.data[DATA_COMPONENT].get_entity(entity_id)
            types = {str(t) for t in entity.camera_capabilities.frontend_stream_types}
        except Exception:  # noqa: BLE001 - an older or odd camera: check it as before
            return False
        return bool(types) and types <= {"web_rtc"}

    def _snapshot_cameras(self) -> set[str]:
        from homeassistant.components.camera import CameraEntityFeature

        from .cameras import cameras as real_cameras

        return {
            st.entity_id for st in real_cameras(self.hass, self.options)
            if st.state not in ("unavailable", "unknown")
            and int(st.attributes.get("supported_features", 0)) & CameraEntityFeature.STREAM
            and not self._webrtc_only(st.entity_id)
        }

    async def async_check_cameras(self) -> None:
        from homeassistant.components.camera import async_get_image

        eligible = self._snapshot_cameras()
        for entity_id in self.cams.keys() - eligible:
            self.cams.pop(entity_id)
        for entity_id in sorted(eligible):
            seen = self.cams.get(entity_id) or {}
            checked = dt_util.parse_datetime(seen.get("checked") or "")
            try:
                image = await async_get_image(self.hass, entity_id, timeout=10)
            except Exception:  # noqa: BLE001 - a failed snapshot cannot establish that a stream is frozen
                now = dt_util.utcnow()
                failures = seen.get("failures", 0) if checked and now - checked <= MAX_CAMERA_GAP else 0
                self.cams[entity_id] = {"failures": min(2, failures + 1), "checked": now.isoformat()}
                continue
            now = dt_util.utcnow()
            digest = hashlib.md5(image.content).hexdigest()  # noqa: S324 - not for security
            since = seen.get("since") if seen.get("hash") == digest and checked and now - checked <= MAX_CAMERA_GAP else None
            self.cams[entity_id] = {"hash": digest, "since": since or now.isoformat(), "checked": now.isoformat()}
        self._save()

    # ----- batteries: when they'll run out ------------------------------------------------------
    def battery_forecasts(self, within_days: int = 60) -> list[dict[str, Any]]:
        """Batteries that will run out within about two months at their recent rate, soonest first."""
        today = dt_util.now()
        out = []
        for entity_id, rows in self.batteries.items():
            st = self.hass.states.get(entity_id)
            if (st is None or st.attributes.get("device_class") != "battery"
                    or st.attributes.get("restored") or st.attributes.get("assumed_state")):
                continue
            level = percentage(st.state, st.attributes.get("unit_of_measurement", "%"))
            source = self._battery_source(entity_id)
            if level is None or not self._battery_history_matches(entity_id, source):
                continue
            rows = self._after_battery_replacement(st, rows, today)
            legacy = self._battery_legacy_dates(entity_id, source, rows)
            current_day = today.date().isoformat()
            current_row = [current_day, level]
            bound = source is not None and self.battery_sources.get(entity_id) == source
            # Honour a rebound even if that reading came from the older, unbound history.
            # Selecting bound rows first could accidentally discard the very evidence of a new cycle.
            cycle = [[(today.date() - timedelta(days=age)).isoformat(), value]
                     for age, value in _discharge_window([*rows, current_row], 0, 30, today)]
            unverified = {row[0] for row in cycle if row[0] in legacy and row[0] != current_day}
            known_rows = [row for row in cycle if row[0] not in unverified]
            known_rate = drain_rate(known_rows, 0, 30, today) if bound else None
            from_legacy = known_rate is None and (bool(unverified) or not bound)
            rate = known_rate if known_rate is not None else drain_rate(cycle, 0, 30, today)
            if not rate:
                continue
            days = level / rate
            if days <= within_days:
                text = f"{st.name}: about {_when(days)} left ({round(level)}%)"
                if from_legacy:
                    text += " · older readings lack a verified source"
                out.append({"entity_id": entity_id, "name": st.name, "level": round(level), "days": round(days),
                            "text": text, "source_unverified": from_legacy})
        return sorted(out, key=lambda b: b["days"])

    def _battery_source(self, entity_id: str) -> str | None:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None:
            return None
        identity = (entry.id, entry.platform, entry.unique_id, entry.config_entry_id, entry.device_id)
        return hashlib.sha256(repr(identity).encode()).hexdigest()

    @staticmethod
    def _valid_battery_source(source: Any) -> bool:
        return source is None or (isinstance(source, str) and len(source) == 64
                                  and all(c in "0123456789abcdef" for c in source))

    def _battery_evidence_sources(self, entity_id: str) -> set[str]:
        samples, plan = self.battery_plan_samples.get(entity_id), self.battery_plans.get(entity_id)
        outcomes = self.battery_plan_outcomes.get(entity_id)
        evidence = [samples, plan, *(outcomes if isinstance(outcomes, list) else [])]
        return {source for row in evidence if isinstance(row, dict) and (source := row.get("source")) is not None
                and self._valid_battery_source(source)}

    def _source_dates(self, entity_id: str, source: str | None) -> set[str]:
        if source is None:
            return set()
        evidence = self.battery_plan_samples.get(entity_id)
        if not isinstance(evidence, dict) or evidence.get("source") != source:
            return set()
        days = evidence.get("days")
        return {day for day in days if isinstance(day, str)} if isinstance(days, list) else set()

    def _battery_legacy_dates(self, entity_id: str, source: str | None, rows: list) -> set[str]:
        if source is None or self.battery_sources.get(entity_id) != source:
            return {row[0] for row in rows if isinstance(row, (list, tuple)) and len(row) == 2 and isinstance(row[0], str)}
        return set(self.battery_legacy_days.get(entity_id, ()))

    def _battery_history_matches(self, entity_id: str, current: str | None) -> bool:
        old = self.battery_sources.get(entity_id)
        if old is not None:
            return current == old
        # A pre-upgrade history can already contain an identifiable source from the
        # threshold trial. Do not lend that data to a different or absent source.
        sources = self._battery_evidence_sources(entity_id)
        return not sources or current is not None and sources == {current}

    def _bind_old_battery_rows(self, entity_id: str, current: str | None) -> None:
        known = self._battery_evidence_sources(entity_id)
        source = current or (next(iter(known)) if len(known) == 1 else None)
        dates = self._source_dates(entity_id, source)
        rows = self.batteries.get(entity_id, [])
        if known - {source}:  # there is evidence that another source supplied part of this aggregate
            rows = [row for row in rows if row[0] in dates]
            self.batteries[entity_id] = rows
        self.battery_sources[entity_id] = source
        older = [row[0] for row in rows if row[0] not in dates]
        if older:
            self.battery_legacy_days[entity_id] = older[-60:]
        else:
            self.battery_legacy_days.pop(entity_id, None)

    def _load_battery_sources(self, data: dict[str, Any]) -> None:
        raw, older = data.get("battery_sources"), data.get("battery_legacy_days")
        raw = raw if isinstance(raw, dict) else {}
        older = older if isinstance(older, dict) else {}
        self.battery_sources = {entity: source for entity, source in raw.items() if self._valid_battery_source(source)}
        self.battery_legacy_days = {}
        for entity_id, values in list(self.batteries.items()):
            rows = [[row[0], level] for row in values[-60:] if isinstance(row, (list, tuple)) and len(row) == 2
                    and isinstance(row[0], str) and (level := percentage(row[1])) is not None] if isinstance(values, list) else []
            self.batteries[entity_id] = rows
            if entity_id not in self.battery_sources:
                self._bind_old_battery_rows(entity_id, self._battery_source(entity_id))
                continue
            days = older.get(entity_id)
            if isinstance(days, list):
                dates = {row[0] for row in rows}
                retained = [day for day in days[-60:] if isinstance(day, str) and day in dates]
                if retained:
                    self.battery_legacy_days[entity_id] = retained
            self._ensure_battery_source(entity_id)
        if self.batteries and (raw != self.battery_sources or older != self.battery_legacy_days):
            self._save()

    def _ensure_battery_source(self, entity_id: str) -> bool:
        current = self._battery_source(entity_id)
        if entity_id not in self.battery_sources:
            # A stable identity can follow an entity rename while the integration was unloaded.
            former = next((entity for entity, source in self.battery_sources.items()
                           if current is not None and source == current and self._battery_source(entity) != current), None)
            if former is not None and entity_id not in self.batteries:
                for history in (self.batteries, self.battery_legacy_days, self.battery_sources):
                    if former in history:
                        history[entity_id] = history.pop(former)
            else:
                self._bind_old_battery_rows(entity_id, current)
        old = self.battery_sources.get(entity_id)
        if current == old:
            return True
        if current is None:
            return False  # registry source missing: retain but do not append unknown readings to its history
        if old is None:
            self._bind_old_battery_rows(entity_id, current)  # unknown legacy source, no proof of replacement
        else:
            # A different registry identity is proven. Keep only separately bound, fresh
            # readings of the current source if the threshold learner has any from before migration.
            dates = self._source_dates(entity_id, current)
            self.batteries[entity_id] = [row for row in self.batteries.get(entity_id, []) if row[0] in dates]
            self.battery_legacy_days.pop(entity_id, None)
            self.battery_sources[entity_id] = current
        return True

    def _battery_source_changed(self, state) -> None:
        """Reuse the existing state listener for a newly proven replacement, even before tomorrow."""
        entity_id = state.entity_id
        current = self._battery_source(entity_id)
        old = self.battery_sources.get(entity_id)
        changed = entity_id not in self.battery_sources or current is not None and old != current
        if changed:
            self._ensure_battery_source(entity_id)
        now = dt_util.now()
        replacement = self._battery_replacement_day(state, now)
        plan = self.battery_plans.get(entity_id)
        if self._valid_plan(plan) and (plan["source"] != current or replacement and replacement >= plan["start"]):
            self._settle_battery_plan(entity_id, plan, "unverified")
            changed = True
        if replacement:
            rows = self._after_battery_replacement(state, self.batteries.get(entity_id, []), now)
            if rows != self.batteries.get(entity_id, []):
                self.batteries[entity_id] = rows
                retained = {row[0] for row in rows}
                self.battery_legacy_days[entity_id] = [day for day in self.battery_legacy_days.get(entity_id, []) if day in retained]
                changed = True
        if changed:
            self._save()

    @staticmethod
    def _battery_replacement_day(state, today: datetime) -> str | None:
        """Only explicit replacement metadata on this exact source. Ignore invalid or future dates."""
        value = state.attributes.get("battery_last_replaced") if state is not None else None
        if not isinstance(value, str):
            return None
        try:
            at = dt_util.parse_datetime(value)
            if at is not None:
                if at.tzinfo is None:
                    at = at.replace(tzinfo=today.tzinfo)
                if at > today:
                    return None
                date = dt_util.as_local(at).date()
            else:
                date = dt_util.parse_date(value)
        except (ValueError, TypeError, OverflowError):
            return None
        return date.isoformat() if date is not None and date <= today.date() else None

    def _after_battery_replacement(self, state, rows: list, today: datetime) -> list:
        since = self._battery_replacement_day(state, today)
        valid = [row for row in rows if isinstance(row, (list, tuple)) and len(row) == 2 and isinstance(row[0], str)]
        # The replacement day itself may include the old battery's daily reading; don't reuse it.
        return [row for row in valid if row[0] > since] if since else valid

    def _battery_threshold(self) -> float | None:
        if not self.options.get(CONF_BATTERY_FORECAST, True):
            return None
        threshold = percentage(self.options.get(CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD))
        return threshold if threshold is not None and 0 < threshold < 100 else None

    def _battery_reading(self, state, now: datetime) -> tuple[float, str] | None:
        if (state is None or state.attributes.get("device_class") != "battery"
                or state.attributes.get("restored") or state.attributes.get("assumed_state")):
            return None
        level = percentage(state.state, state.attributes.get("unit_of_measurement", "%"))
        # A stale cached percentage is not a new observation.
        if level is None or not timedelta(0) <= now - state.last_reported <= timedelta(days=1):
            return None
        return level, state.last_reported.isoformat()

    def _valid_plan(self, plan: Any) -> bool:
        if not isinstance(plan, dict):
            return False
        start = dt_util.parse_date(str(plan.get("start") or ""))
        due = dt_util.parse_date(str(plan.get("due") or ""))
        last_day = dt_util.parse_date(str(plan.get("last_day") or ""))
        return bool(start and due and last_day and due - start == timedelta(days=BATTERY_LOOKAHEAD_DAYS)
                    and start <= last_day <= due and isinstance(plan.get("predicted"), bool)
                    and type(plan.get("threshold")) in (int, float) and percentage(plan["threshold"]) is not None
                    and type(plan.get("level")) in (int, float) and percentage(plan["level"]) is not None
                    and isinstance(plan.get("days_seen"), int) and 0 <= plan["days_seen"] <= BATTERY_LOOKAHEAD_DAYS
                    and "source" in plan and isinstance(plan.get("last_report"), str)
                    and (plan.get("source") is None or isinstance(plan["source"], str)))

    def _settle_battery_plan(self, entity_id: str, plan: dict[str, Any], outcome: str) -> None:
        self.battery_plans.pop(entity_id, None)
        rows = self.battery_plan_outcomes.setdefault(entity_id, [])
        if not isinstance(rows, list):
            rows = self.battery_plan_outcomes[entity_id] = []
        rows.append({"outcome": outcome, "source": plan["source"], "threshold": plan["threshold"]})
        del rows[:-BATTERY_PLAN_KEEP]

    def _battery_ignored(self) -> set[str]:
        from .health import _personal_device, health_ignore_entities
        ignored = health_ignore_entities(self.hass, self.options)
        registry = er.async_get(self.hass)
        for entity_id in set(self.batteries) | self.battery_plans.keys() | self.battery_plan_outcomes.keys():
            state, entry = self.hass.states.get(entity_id), registry.async_get(entity_id)
            if (entry is not None and (entry.platform == "mobile_app" or entry.device_id in ignored)
                    or state is not None and _personal_device(self.hass, state, entry, registry)):
                ignored.add(entity_id)
        return ignored

    def _battery_planning(self) -> None:
        threshold = self._battery_threshold()
        if threshold is None:
            self.battery_plans.clear()
            self.battery_plan_outcomes.clear()
            self.battery_plan_samples.clear()
            return
        rt = self._rt()
        now, today = dt_util.utcnow(), dt_util.now().date()
        ignored = self._battery_ignored()
        guest = bool(getattr(getattr(rt, "speech", None), "guest_mode", False))
        for entity_id, plan in list(self.battery_plans.items()):
            if not self._valid_plan(plan) or entity_id in ignored:
                self.battery_plans.pop(entity_id, None)
                continue
            if guest or threshold != plan["threshold"] or self._battery_source(entity_id) != plan["source"]:
                self._settle_battery_plan(entity_id, plan, "unverified")
                continue
            due = dt_util.parse_date(plan["due"])
            state = self.hass.states.get(entity_id)
            reading = self._battery_reading(state, now)
            if (replaced := self._battery_replacement_day(state, dt_util.now())) and replaced >= plan["start"]:
                self._settle_battery_plan(entity_id, plan, "unverified")
                continue
            if today > due:
                self._settle_battery_plan(entity_id, plan, "unverified")
                continue
            if reading is not None and reading[1] != plan["last_report"] and today.isoformat() != plan["last_day"]:
                level, stamp = reading
                if level - plan["level"] >= BATTERY_REBOUND:
                    self._settle_battery_plan(entity_id, plan, "unverified")
                    continue
                plan.update(level=level, last_report=stamp, last_day=today.isoformat(),
                            days_seen=plan["days_seen"] + 1)
                if level < threshold:
                    self._settle_battery_plan(entity_id, plan, "hit" if plan["predicted"] else "miss")
                    continue
            if today == due:
                # No reported low level is a verified non-crossing only with every day's fresh reading.
                outcome = ("false_alarm" if plan["predicted"] else "correct_clear") if (
                    plan["days_seen"] == BATTERY_LOOKAHEAD_DAYS) else "unverified"
                self._settle_battery_plan(entity_id, plan, outcome)
        if guest:
            return
        for entity_id, rows in self.batteries.items():
            if entity_id in ignored:
                self.battery_plan_samples.pop(entity_id, None)
                continue
            state = self.hass.states.get(entity_id)
            reading = self._battery_reading(state, now)
            source = self._battery_source(entity_id)
            if reading is None or not self._battery_history_matches(entity_id, source):
                continue
            level, stamp = reading
            evidence = self.battery_plan_samples.get(entity_id, {})
            if not isinstance(evidence, dict) or evidence.get("source") != source:
                evidence = {}
            days = evidence.get("days")
            days = {day for day in days if isinstance(day, str) and 0 <= _days_ago(day, dt_util.now()) <= 30} if isinstance(days, list) else set()
            if stamp != evidence.get("stamp"):
                days.add(today.isoformat())
            self.battery_plan_samples[entity_id] = {"source": source, "stamp": stamp, "days": sorted(days)}
            if entity_id in self.battery_plans or level < threshold or today.isoformat() not in days:
                continue
            # Keep dates, not a duplicate battery history. Legacy/cached/replaced readings cannot train this plan.
            verified_rows = [r for r in self._after_battery_replacement(state, rows, dt_util.now()) if r[0] in days]
            rate = drain_rate(verified_rows, 0, 30, dt_util.now())
            if rate is None:
                continue
            # A steady battery supplies a negative trial, not an assurance. This lets sudden drops
            # count as misses even when the earlier samples had shown no decline.
            predicted = rate > 0 and (level - threshold) / rate < BATTERY_LOOKAHEAD_DAYS
            self.battery_plans[entity_id] = {"start": today.isoformat(),
                                            "due": (today + timedelta(days=BATTERY_LOOKAHEAD_DAYS)).isoformat(),
                                            "last_day": today.isoformat(), "last_report": stamp,
                                            "level": level, "days_seen": 0, "threshold": threshold,
                                            "predicted": predicted,
                                            "source": self._battery_source(entity_id)}

    def battery_planning(self) -> dict[str, Any]:
        """Private planning hints and daily observed outcomes, never new health issues."""
        threshold = self._battery_threshold()
        if threshold is None or getattr(getattr(self._rt(), "speech", None), "guest_mode", False):
            return {}
        ignored = self._battery_ignored()
        today, now = dt_util.now().date(), dt_util.utcnow()
        upcoming = []
        totals = dict.fromkeys(BATTERY_OUTCOMES, 0)
        for entity_id, rows in self.battery_plan_outcomes.items():
            if entity_id in ignored or self.hass.states.get(entity_id) is None or not isinstance(rows, list):
                continue
            source = self._battery_source(entity_id)
            for row in rows[-BATTERY_PLAN_KEEP:]:
                if (isinstance(row, dict) and row.get("threshold") == threshold and row.get("source") == source
                        and row.get("outcome") in BATTERY_OUTCOMES):
                    totals[row["outcome"]] += 1
        for entity_id, plan in self.battery_plans.items():
            if entity_id in ignored or not self._valid_plan(plan) or not plan["predicted"] or plan["threshold"] != threshold:
                continue
            state = self.hass.states.get(entity_id)
            reading = self._battery_reading(state, now)
            due = dt_util.parse_date(plan["due"])
            replaced = self._battery_replacement_day(state, dt_util.now())
            if (reading is not None and threshold <= reading[0] < plan["level"] + BATTERY_REBOUND
                    and (replaced is None or replaced < plan["start"])
                    and self._battery_source(entity_id) == plan["source"] and today <= due):
                upcoming.append({"name": state.name, "level": round(reading[0]), "through": due.isoformat()})
        return {"threshold": threshold, "horizon_days": BATTERY_LOOKAHEAD_DAYS, "upcoming": upcoming[:6],
                "outcomes": totals} if upcoming or any(totals.values()) else {}

    # ----- what to report -------------------------------------------------------------------
    def _device_id(self, name: str) -> str | None:
        from homeassistant.helpers import device_registry as dr

        from homeassistant.helpers import entity_registry as er

        reg = dr.async_get(self.hass)
        ents = er.async_get(self.hass)
        if (entity := ents.async_get(name)) is not None and entity.device_id:
            device = reg.async_get(entity.device_id)
            if device is not None and not (device.name_by_user or device.name):
                return device.id  # House health uses the registry entity ID for an unnamed device
        best: tuple[int, str] | None = None
        for item in reg.devices:  # newer Home Assistant iterates the devices themselves, older ones their ids
            device = item if hasattr(item, "name_by_user") else reg.async_get(item)
            if device is not None and (device.name_by_user or device.name) == name:
                # two devices can share a name (a plug in Tuya Local and an empty copy from Tuya's cloud): the one
                # with entities is the one that drops offline and the one that can be ignored
                count = len(er.async_entries_for_device(ents, device.id))
                if best is None or count > best[0]:
                    best = (count, device.id)
        return best[1] if best else None

    def _is_gone(self, name: str) -> bool:
        """A device that was removed from Home Assistant (sent back, replaced): nothing is left to ignore or fix, so
        its drop history is forgotten rather than flagged for a week. House health names a device by its device name,
        or by an entity id when the device has none, so a name matching neither a device nor an entity is gone."""
        if self._device_id(name) is not None or self.hass.states.get(name) is not None:
            return False
        return not any(st.name == name for st in self.hass.states.async_all())

    def ignores(self, name: str) -> bool:
        return name in self._ignored_devices([name])

    def _ignored_devices(self, names: list[str] | None = None) -> set[str]:
        """Device names with an entity on House health's ignore list (Settings → House health), as House health reads it."""
        from homeassistant.helpers import entity_registry as er

        from .const import CONF_HEALTH_IGNORE
        from .health import health_ignore_devices

        ignore = set(self.options.get(CONF_HEALTH_IGNORE) or [])
        if not ignore:
            return set()
        ents = er.async_get(self.hass)
        ignored_devices = health_ignore_devices(self.options)
        out = set()
        for name in self.drops if names is None else names:
            device_id = self._device_id(name)
            entities = [e.entity_id for e in er.async_entries_for_device(ents, device_id)] if device_id else []
            if device_id in ignored_devices or device_id in ignore or any(e in ignore for e in entities):
                out.add(name)
        return out

    def issues(self) -> list[dict[str, Any]]:
        rt = self._rt()
        now = dt_util.utcnow()
        today = dt_util.now()
        out: list[dict[str, Any]] = []

        def name(entity_id: str) -> str:
            st = self.hass.states.get(entity_id)
            return st.name if st else entity_id

        if rt is not None:
            for entity_id in rt.appliances.runs:
                runs = rt.appliances.duration_samples(entity_id)
                if len(runs) >= 8:
                    recent, before = median(runs[-3:]), median(runs[:-3])
                    if recent >= before * SLOWER_BY and recent - before >= SLOWER_MIN:
                        out.append({"kind": "wear", "entity_id": entity_id, "name": f"{name(entity_id)} slower",
                                    "text": f"{name(entity_id)} is taking longer to finish than it used to "
                                            f"(about {round(recent)} min, was {round(before)})"})
            for entity_id, times in rt.appliances.errors.items():
                week = [t for t in times if now - dt_util.parse_datetime(t) < WEEK]
                if len(week) >= STUCK_TIMES:
                    out.append({"kind": "wear", "entity_id": entity_id, "name": f"{name(entity_id)} stuck",
                                "text": f"{name(entity_id)} has got stuck or not made it back {len(week)} times this week"})
        # 22 Nov: "running down faster than it used to" is no longer a House health problem — the battery forecast
        # already says when each one will need changing, and a faster drain on its own isn't something to fix
        ignored = self._ignored_devices()
        for dev in [d for d in self.drops if d in ignored or self._is_gone(d)]:
            self.drops.pop(dev, None)  # "stop flagging it": its history goes too, not just the warning
        for dev, times in self.drops.items():
            week = recent_drop_times(times, now)
            if self._offline and dev in self._offline:
                continue  # offline right now: House health already says so, once
            if len(week) >= DROPS:
                out.append({"kind": "wear", "name": f"{dev} dropping", "device": dev, "device_id": self._device_id(dev),
                            "text": f"{dev} has dropped offline {len(week)} times this week"})
        for entity_id, rows in self.heating.items():
            old = [r[1] for r in rows if 28 <= _days_ago(r[0], today) <= 60]
            if len(old) >= 3 and rows and rows[-1][1] <= median(old) * HEATING_SLOWER:
                out.append({"kind": "wear", "entity_id": entity_id, "name": f"{name(entity_id)} warming",
                            "text": f"{name(entity_id)} is warming up slower than a month ago "
                                    f"({rows[-1][1]:.1f}° an hour, was {median(old):.1f}°)"})
        for key, times in self.fights.items():
            day = [t for t in times if now - dt_util.parse_datetime(t) < timedelta(days=1)]
            if len(day) >= FIGHTS:
                a, b, entity_id = key.split("|", 2)
                out.append({"kind": "fight", "entity_id": entity_id, "name": f"{name(entity_id)} fight",
                            "text": f"{a} and {b} keep switching {name(entity_id)} back and forth ({len(day)} times today)"})
        eligible = self._snapshot_cameras() if self.cams else set()
        for entity_id, seen in self.cams.items():
            if entity_id not in eligible:
                continue
            checked = dt_util.parse_datetime(seen.get("checked") or "")
            if checked is None or now - checked > MAX_CAMERA_GAP:
                continue
            if seen.get("failures", 0) >= 2:
                out.append({"kind": "snapshot_failed", "entity_id": entity_id,
                            "name": f"{name(entity_id)} snapshots unavailable",
                            "text": f"{name(entity_id)} did not return a picture on the last two checks"})
                continue
            since = dt_util.parse_datetime(seen.get("since") or "")
            if since and now - since >= FROZEN_FOR:
                hours = int((now - since).total_seconds() // 3600)
                out.append({"kind": "frozen", "entity_id": entity_id, "name": f"{name(entity_id)} frozen",
                            "text": f"{name(entity_id)}'s picture hasn't changed for {hours} hours — it may be frozen",
                            "since": since.isoformat()})
        return out
