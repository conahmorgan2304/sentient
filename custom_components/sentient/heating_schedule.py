"""Heating schedules: set a thermostat to a temperature (or off) at a time, on chosen days.

The programme scheduler runs from a minute timer. Older single heating times still use the
alarms store. Both rebuild climate commands from validated settings and check Never touch.
When a thermostat confirms that the programme switched it on, the scheduler records the
requested controls so it can safely catch a missed switch-off after a restart.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import re
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_HEATING_ENTITIES,
    CONF_HEATING_NIGHT_TEMP,
    CONF_HEATING_REVERT,
    CONF_HEATING_REVERT_DAY,
    CONF_HEATING_REVERT_NIGHT,
    CONF_HEATING_SCHEDULE, CONF_HEATING_SCENARIOS,
    CONF_NEVER_ENTITIES,
    DEFAULT_HEATING_NIGHT_TEMP,
    DEFAULT_HEATING_REVERT_DAY,
    DEFAULT_HEATING_REVERT_NIGHT,
    DOMAIN,
)
from .never import blocked
from .temperature import delta_ha, to_ha

_LOGGER = logging.getLogger(__name__)

MIN_TEMP = 5.0  # °C; bounds() gives them in the thermostats' own unit
MAX_TEMP = 28.0
CHECK_AFTER = 20  # seconds before looking whether a thermostat asked to heat did (some report a change 20 s late)
VERIFY_WAIT = 30  # seconds to give a thermostat to answer a mode change before trying another
ON_MODES = ("heat_cool", "heat", "auto")  # what to wake an 'off' thermostat into: the modes that hold a temperature first.
# "auto" is last because a thermostat in auto follows its own app schedule (Smart Life) and sets its own targets,
# and a temperature sent to it drops it out of auto into a hold anyway.


def on_own_schedule(state: Any) -> bool:
    """In 'auto' on a thermostat that also offers a hold: the app's own schedule is in charge there, and that cannot be
    switched off in the app, so Sentient puts it back in a hold after a few minutes (live 14 Nov: it left the hold by
    itself at 04:54 and its own programme undid the morning warm-up)."""
    return state is not None and state.state == "auto" and wake_mode(state) not in (None, "auto")


def wake_mode(state: Any) -> str | None:
    """The mode to wake a thermostat that is off into; None when it offers none (then it is left as it is)."""
    modes = list(state.attributes.get("hvac_modes") or []) if state is not None else []
    return next((m for m in ON_MODES if m in modes), None)


def enabled(options: dict[str, Any]) -> bool:
    return bool(options.get(CONF_HEATING_SCHEDULE, False)) and not options.get(CONF_HEATING_SCENARIOS, False)


def bounds(hass: HomeAssistant | None) -> tuple[float, float]:
    """The lowest and highest a schedule may set, in the unit the thermostats use (5–28 °C, 41–82.4 °F)."""
    if hass is None:
        return MIN_TEMP, MAX_TEMP
    return to_ha(hass, MIN_TEMP), to_ha(hass, MAX_TEMP)


def night_temp(options: dict[str, Any], hass: HomeAssistant | None = None) -> float:
    """Where the heating drops to when a period ends. The schedule never switches a thermostat off.

    Kept in Celsius in the settings; with hass it comes back in the unit the thermostats use."""
    try:
        degrees = min(max(float(options.get(CONF_HEATING_NIGHT_TEMP, DEFAULT_HEATING_NIGHT_TEMP)), MIN_TEMP), MAX_TEMP)
    except (TypeError, ValueError):
        degrees = DEFAULT_HEATING_NIGHT_TEMP
    return to_ha(hass, degrees) if hass is not None else degrees


def revert_hours(options: dict[str, Any], daytime: bool) -> float:
    """How long a change made by hand stays, before the schedule takes the thermostat back (0 = never)."""
    if not options.get(CONF_HEATING_REVERT, True):
        return 0.0
    key, default = (CONF_HEATING_REVERT_DAY, DEFAULT_HEATING_REVERT_DAY) if daytime else (CONF_HEATING_REVERT_NIGHT, DEFAULT_HEATING_REVERT_NIGHT)
    try:
        return max(float(options.get(key, default)), 0.0)
    except (TypeError, ValueError):
        return default


def heating_actions(hass: HomeAssistant, options: dict[str, Any], spec: Any) -> tuple[list[dict[str, Any]], str | None]:
    """(the actions, None) or ([], why not)."""
    if not isinstance(spec, dict):
        return [], "No heating instructions"
    entity_id = str(spec.get("entity_id") or "")
    if entity_id not in (options.get(CONF_HEATING_ENTITIES) or []):
        return [], "That thermostat isn't one of the heating zones chosen in Sentient"
    if not entity_id.startswith("climate."):
        return [], "Only thermostats can be scheduled"
    if blocked(hass, entity_id) or entity_id in (options.get(CONF_NEVER_ENTITIES) or []):
        return [], "That thermostat is on the never-touch list"
    target = {"entity_id": entity_id}
    temperature = spec.get("temperature")
    if temperature in (None, "", "off"):
        return [{"action": "climate.turn_off", "target": target}], None
    try:
        degrees = float(temperature)
    except (TypeError, ValueError):
        return [], "The temperature must be a number"
    low, high = bounds(hass)
    if not low <= degrees <= high:
        return [], f"The temperature must be between {low:g}° and {high:g}°"
    data: dict[str, Any] = {"temperature": degrees}
    st = hass.states.get(entity_id)
    if st is not None and (st.state == "off" or on_own_schedule(st)) and (mode := wake_mode(st)):
        # a temperature alone doesn't wake a thermostat that is off. One that is already on is sent the temperature
        # only: a mode sent with it would flip a thermostat in a hold in and out of its own schedule
        data["hvac_mode"] = mode
    return [{"action": "climate.set_temperature", "target": target, "data": data}], None


def describe(hass: HomeAssistant, spec: dict[str, Any]) -> str:
    st = hass.states.get(str(spec.get("entity_id") or ""))
    zone = st.name if st else str(spec.get("entity_id"))
    t = spec.get("temperature")
    return f"{zone} off" if t in (None, "", "off") else f"{zone} to {float(t):g}°"


# ----- programmes: a proper schedule ------------------------------------------------------------
# A programme is a set of heaters, the days it runs, and any number of on/off periods a day, each with
# its own temperature: on 06:00 off 09:00 at 21°, on 15:00 off 17:00, on 20:00 off 21:00. At each "on"
# the heaters are set to the temperature (and switched on if they are off); at each "off" they drop to the
# night temperature, never off, unless another period still wants that heater on. A period that ends after midnight
# ("on 22:00 off 01:00") ends on the next morning.

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _minute(text: str) -> int:
    h, m = str(text)[:5].split(":")
    return int(h) * 60 + int(m)


def clean_programme(options: dict[str, Any], data: dict[str, Any], hass: HomeAssistant | None = None) -> dict[str, Any]:
    """A programme from the page, checked; raises ValueError with words a person can read."""
    zones = list(options.get(CONF_HEATING_ENTITIES) or [])
    raw_heaters, raw_days, raw_periods = (data.get(key) for key in ("heaters", "days", "periods"))
    if not isinstance(raw_heaters, list) or any(not isinstance(h, str) for h in raw_heaters):
        raise ValueError("Choose the heaters from the list")
    if not isinstance(raw_days, list):
        raise ValueError("Choose the days from the list")
    if not isinstance(raw_periods, list) or any(not isinstance(period, dict) for period in raw_periods):
        raise ValueError("Each period needs an on and an off time")
    if type(data.get("enabled", True)) is not bool:
        raise ValueError("Enabled must be true or false")
    heaters = list(dict.fromkeys(raw_heaters))
    if not heaters:
        raise ValueError("Choose at least one heater")
    if bad := [h for h in heaters if h not in zones or not h.startswith("climate.")]:
        raise ValueError(f"{bad[0]} isn't one of the heating zones chosen in Sentient")
    days = [d for d in DAYS if d in raw_days]
    if not days:
        raise ValueError("Choose at least one day")
    periods = []
    for p in raw_periods:
        on, off = str(p.get("on") or "")[:5], str(p.get("off") or "")[:5]
        if not TIME.match(on) or not TIME.match(off):
            raise ValueError("Each period needs an on and an off time")
        if on == off:
            raise ValueError(f"The period at {on} switches on and off at the same time")
        try:
            temp = float(p.get("temp"))
        except (TypeError, ValueError):
            raise ValueError("Each period needs a temperature") from None
        low, high = bounds(hass)
        if not low <= temp <= high:
            raise ValueError(f"Temperatures must be between {low:g}° and {high:g}°")
        periods.append({"on": on, "off": off, "temp": temp})
    if not periods:
        raise ValueError("Add at least one on/off period")
    periods.sort(key=lambda p: p["on"])
    name = str(data.get("name") or "").strip() or "Heating"
    return {"name": name, "heaters": heaters, "days": days, "periods": periods, "enabled": bool(data.get("enabled", True))}


DAY_MINUTES = 1440
WEEK_MINUTES = 7 * DAY_MINUTES


def _weekly_periods(programme):
    """Start and exclusive end in minutes from Monday, including overnight endings."""
    for day in programme["days"]:
        base = DAYS.index(day) * DAY_MINUTES
        for period in programme["periods"]:
            on, off = _minute(period["on"]), _minute(period["off"])
            yield base + on, base + off + (DAY_MINUTES if off < on else 0), period


def _overlap(first, second) -> bool:
    start, end, period = first
    other_start, other_end, other = second
    if float(period["temp"]) == float(other["temp"]):
        return False
    # Check either side of the Sunday/Monday boundary as well as the same week.
    return any(start < other_end + shift and other_start + shift < end
               for shift in (0, -WEEK_MINUTES, WEEK_MINUTES))


def programme_conflict(programme, others) -> str | None:
    """Why this programme cannot be enabled alongside the others."""
    if not programme.get("enabled", True):
        return None
    windows = list(_weekly_periods(programme))
    for index, window in enumerate(windows):
        if any(_overlap(window, other) for other in windows[index + 1:]):
            return "This programme has overlapping periods with different temperatures"
    for other in others:
        if not other.get("enabled", True):
            continue
        if programme.get("id") and programme["id"] == other.get("id"):
            continue
        shared = set(programme["heaters"]) & set(other["heaters"])
        if shared and any(_overlap(a, b) for b in _weekly_periods(other) for a in windows):
            return f"Conflicts with {other['name']} on {', '.join(sorted(shared))}: overlapping times have different temperatures"
    return None


def _week_minute(when: datetime) -> int:
    return when.weekday() * DAY_MINUTES + when.hour * 60 + when.minute


def _active_period(programmes, heater, when):
    """Most recently started period wins for existing overlaps. Saved order breaks ties."""
    now = _week_minute(when)
    best = None
    for programme in programmes:
        if not programme.get("enabled", True) or heater not in programme["heaters"]:
            continue
        for start, end, period in _weekly_periods(programme):
            elapsed = (now - start) % WEEK_MINUTES
            if elapsed < end - start and (best is None or elapsed < best[2]):
                best = programme, period, elapsed
    return best


OWN_SCHEDULE_WAIT = timedelta(minutes=10)  # the thermostat itself went back to its app schedule: not a person, so no long wait
SOON_MINUTES = 30  # a period starting this soon: a thermostat found away from the schedule is left for it


def _starts_within(programmes, heater, when, minutes) -> bool:
    """Does one of this thermostat's periods start in the next few minutes?"""
    now = _week_minute(when)
    return any(0 < (start - now) % WEEK_MINUTES <= minutes
               for p in programmes if p.get("enabled", True) and heater in p["heaters"]
               for start, _end, _period in _weekly_periods(p))


def wanted_on(programmes: list[dict[str, Any]], heater: str, when: datetime) -> dict[str, Any] | None:
    """The same winning period used to plan thermostat commands."""
    active = _active_period(programmes, heater, when)
    return active[1] if active else None


def due(programmes: list[dict[str, Any]], when: datetime, *, by_id: bool = False) -> list[tuple[str, str, float | None, str]]:
    """Return at most one command per thermostat at a programme boundary."""
    minute = _week_minute(when)
    heaters: dict[str, None] = {}
    for programme in programmes:
        if programme.get("enabled", True) and any(
            minute in (start, end % WEEK_MINUTES) for start, end, _ in _weekly_periods(programme)
        ):
            heaters.update(dict.fromkeys(programme["heaters"]))
    out = []
    for heater in heaters:
        before = _active_period(programmes, heater, when - timedelta(minutes=1))
        after = _active_period(programmes, heater, when)
        if after:
            programme, period, elapsed = after
            temp = float(period["temp"])
            if before and elapsed and float(before[1]["temp"]) == temp:
                continue
            what = "on"
        elif before:
            programme, _, _ = before
            what, temp = "off", None
        else:
            continue
        key = programme.get("id", programme["name"]) if by_id else programme["name"]
        out.append((heater, what, temp, key))
    return out


def next_change(programmes: list[dict[str, Any]], now: datetime) -> dict[str, Any] | None:
    """Check the actual programme boundaries in the next week."""
    base = now.replace(second=0, microsecond=0)
    minute = _week_minute(base)
    offsets = {
        (boundary - minute) % WEEK_MINUTES or WEEK_MINUTES
        for programme in programmes if programme.get("enabled", True)
        for start, end, _ in _weekly_periods(programme)
        for boundary in (start, end)
    }
    for offset in sorted(offsets):
        when = base + timedelta(minutes=offset)
        if events := due(programmes, when):
            _, what, temp, name = events[0]
            return {"time": when.isoformat(), "what": what, "temp": temp, "name": name, "count": len(events)}
    return None


def changes_ahead(programmes: list[dict[str, Any]], now: datetime, night: float, hours: float = 24) -> list[dict[str, Any]]:
    """Each real change in what a thermostat is asked for over the next hours, night drops included, and never a
    boundary where nothing changes (live 14 Dec: "next: 14:00 on 18" while it was already at 18, and the voice
    missed the 20:00 drop to the night 15)."""
    base = now.replace(second=0, microsecond=0)
    minute = _week_minute(base)
    live = [p for p in programmes if p.get("enabled", True)]
    offsets = sorted({
        (boundary - minute) % WEEK_MINUTES or WEEK_MINUTES
        for programme in live for start, end, _ in _weekly_periods(programme) for boundary in (start, end)
    })
    out = []
    for offset in offsets:
        if offset > hours * 60:
            break
        when = base + timedelta(minutes=offset)
        for heater, what, temp, name in due(live, when):
            before = wanted_on(live, heater, when - timedelta(minutes=1))
            was = float(before["temp"]) if before else night
            now_temp = float(temp) if what == "on" and temp is not None else night
            if abs(was - now_temp) < 0.05:
                continue
            out.append({"at": when.strftime("%H:%M"), "day": "today" if when.date() == now.date() else "tomorrow",
                        "heater": heater, "to": now_temp, "night": what != "on", "programme": name})
    return out


class HeatingProgrammes:
    """Runs the programmes each minute. Switched off in Settings (Heating → heating schedule), they stay
    saved and nothing runs."""

    def __init__(self, hass: HomeAssistant, items: Any, rt_getter: Any, entry_id: str) -> None:
        self.hass = hass
        self.items = items
        self._rt = rt_getter
        self._unsubs: list = []
        self._stopped = False
        self._lock = asyncio.Lock()
        self._store = Store(hass, 1, f"{DOMAIN}.{entry_id}.heating_programme_ownership")
        self._owned: dict[str, dict[str, Any]] = {}
        self._pending: dict[str, dict[str, Any]] = {}
        self._manual: dict[str, dict[str, Any]] = {}  # heater -> when it was first found off the schedule
        # heater -> the temperature this schedule last asked for: found at something else since, a person changed it
        self._last_set: dict[str, float] = {}
        self._later: set = set()  # pending "did it start?" checks
        self.last_tick: str | None = None
        self.ran: dict[str, dict[str, Any]] = {}

    async def async_start(self) -> None:
        from homeassistant.helpers.event import async_track_time_change

        stored = await self._store.async_load() or {}
        self._owned = dict(stored.get("owned") or {})
        self._stopped = False
        self._unsubs = [
            async_track_time_change(self.hass, self._tick, second=0),
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._state_changed),
        ]

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        while self._later:
            self._later.pop()()
        self._pending.clear()
        while self._unsubs:
            self._unsubs.pop()()

    def programmes(self) -> list[dict[str, Any]]:
        return self.items.listing()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"owned": self._owned}, 1)

    def _drop(self, heater: str) -> None:
        if self._owned.pop(heater, None) is not None:
            self._save()

    @staticmethod
    def _controls(state) -> tuple:
        return state.state, state.attributes.get("temperature"), state.attributes.get("preset_mode")

    def _observe(self, heater: str, state) -> None:
        if state is None or state.state in ("unknown", "unavailable"):
            return
        controls = self._controls(state)
        if pending := self._pending.get(heater):
            if dt_util.utcnow() > pending["confirm_by"]:
                self._pending.pop(heater)
            elif pending["context"] in (state.context.id, state.context.parent_id):
                if controls[:2] == (pending["mode"], pending["temperature"]):
                    self._owned[heater] = {"key": pending["key"], "end": pending["end"], "controls": list(controls)}
                    self._pending.pop(heater)
                    self._save()
                    return
        if (owned := self._owned.get(heater)) and list(controls) != owned["controls"]:
            self._drop(heater)

    @callback
    def _state_changed(self, event) -> None:
        heater = event.data["entity_id"]
        if heater not in self._owned and heater not in self._pending:
            return
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if old is not None and new is not None and self._controls(old) != self._controls(new):
            if heater in self._pending and new.context.user_id is not None:
                self._pending.pop(heater)
            self._observe(heater, new)

    def _prepare_ownership(self, heater, key, local, action, context) -> None:
        programme = self.items.items.get(key)
        state = self.hass.states.get(heater)
        if programme is None or state is None or state.state in ("unknown", "unavailable"):
            return
        mode = action["data"].get("hvac_mode", state.state)
        if mode not in ON_MODES or (state.state != "off" and heater not in self._owned):
            return
        active = _active_period([programme], heater, local)
        if active is None:
            return
        _, period, elapsed = active
        on, off = _minute(period["on"]), _minute(period["off"])
        remaining = (off - on) % DAY_MINUTES - elapsed
        end = local.replace(second=0, microsecond=0) + timedelta(minutes=remaining)
        self._pending[heater] = {
            "mode": mode, "temperature": action["data"]["temperature"], "key": key,
            "context": context.id, "confirm_by": dt_util.utcnow() + timedelta(minutes=2),
            "end": dt_util.as_utc(end).isoformat(),
        }

    @callback
    def _tick(self, now: datetime) -> None:
        rt = self._rt()
        if self._stopped or rt is None or not enabled(rt.options):
            return
        self.last_tick = now.isoformat()
        self._pending = {heater: row for heater, row in self._pending.items() if now <= row["confirm_by"]}
        local = dt_util.as_local(now)
        programmes = self.programmes()
        events = due(programmes, local, by_id=True)
        scheduled = {heater for heater, *_ in events}
        if held := [e for e in events if self.held(e[0], now)]:
            # someone's own change still has time to run: the period waits; reconcile puts it right afterwards
            events = [e for e in events if e not in held]
            for heater, *_ in held:
                state = self.hass.states.get(heater)
                rt.timeline.add("heating", f"Heating schedule waited: {state.name if state else heater}",
                                "a change made by hand or by voice still has time to run; the schedule takes over after")
        for heater, record in list(self._owned.items()):
            programme = self.items.items.get(record["key"])
            if programme is None or not programme.get("enabled", True) or heater not in programme["heaters"]:
                self._drop(heater)
                continue
            if heater in scheduled or wanted_on(programmes, heater, local):
                continue
            end = dt_util.parse_datetime(record["end"])
            if end is not None and dt_util.as_utc(local) >= end and not self.held(heater, now):
                state = self.hass.states.get(heater)
                self._observe(heater, state)
                if heater in self._owned and state is not None and state.state not in ("unknown", "unavailable"):
                    events.append((heater, "recover_off", None, record["key"]))
        events.extend(self.reconcile(local, exclude=scheduled))
        if events:
            self.hass.async_create_background_task(self.async_run(events, local, revalidate=True), "sentient_heating_programme")

    def held(self, heater: str, now: datetime) -> bool:
        """Is someone's own change to this thermostat still within its time? Then a period starting or ending waits.

        23 Nov: turned up by voice at 11:05, the next period's start would have put it straight back. A change made
        by hand or by voice now lasts its full time (Settings: 3 hours by day, 1 at night), and only then does the
        schedule take over, at whatever it wants by then."""
        rt = self._rt()
        if rt is None:
            return False
        window = getattr(rt, "window_heat", None)
        if window is not None and window.holding(heater):
            return True  # turned down for an open window: it puts it back itself when the window's shut
        if (goals := getattr(rt, "goal_plans", None)) is not None and goals.holding(heater):
            return True  # a goal has it, and hands it back
        boost = getattr(getattr(rt, "heating", None), "_boosted", {}).get(heater)
        if boost and boost.get("status") in ("active", "pending", "unseen"):
            until = dt_util.parse_datetime(boost.get("until") or "")
            if until is not None and dt_util.as_utc(now) < until:
                return True
        record = self._manual.get(heater)
        state = self.hass.states.get(heater)
        try:
            have = float(state.attributes.get("temperature")) if state is not None else None
        except (TypeError, ValueError):
            have = None
        asked = self._last_set.get(heater)
        # only a change away from what the schedule itself last set counts as someone's: a thermostat found at
        # another temperature that Sentient never set (after a restart, say) is simply taken over as before
        changed_by_someone = asked is not None and (have is None or abs(have - asked) > 0.3 or state.state == "off")
        if record and changed_by_someone and rt.options.get(CONF_HEATING_REVERT, True):
            since = dt_util.parse_datetime(record.get("since") or "")
            hours = revert_hours(rt.options, bool(record.get("day")))
            if since is not None and hours > 0 and dt_util.as_utc(now) - since < timedelta(hours=hours):
                return True
        return False

    def target_now(self, heater: str) -> float | None:
        """What the schedule wants this thermostat at right now: the period's temperature, or the night temperature."""
        rt = self._rt()
        if rt is None or not self.covers(heater):
            return None
        active = _active_period(self.programmes(), heater, dt_util.now())
        return float(active[1]["temp"]) if active else night_temp(rt.options, self.hass)

    def hold_hours(self, heater: str) -> float | None:
        """How long someone's own change to a scheduled thermostat lasts now (None: not scheduled, or never put back)."""
        rt = self._rt()
        if rt is None or not self.covers(heater) or not rt.options.get(CONF_HEATING_REVERT, True):
            return None
        return revert_hours(rt.options, not self._night(rt.options, dt_util.now())) or None

    def covers(self, heater: str) -> bool:
        """Is this thermostat run by an enabled schedule (so it is never left off)?"""
        rt = self._rt()
        return bool(rt is not None and enabled(rt.options) and any(
            p.get("enabled", True) and heater in p["heaters"] for p in self.programmes()))

    def reconcile(self, local: datetime, *, exclude: set[str] | None = None) -> list[tuple[str, str, float | None, str]]:
        """Thermostats found away from the schedule (turned up, down or off by hand, or by the device itself) are
        left alone for a while, 3 hours by day and 1 at night, then put back: a period's temperature, or the
        night temperature outside the periods. "off" here runs as the night temperature."""
        from .never import blocked

        rt = self._rt()
        if rt is None or not enabled(rt.options) or not rt.options.get(CONF_HEATING_REVERT, True):
            self._manual.clear()
            return []
        programmes = self.programmes()
        heaters = dict.fromkeys(h for p in programmes if p.get("enabled", True) for h in p["heaters"])
        for gone in [h for h in self._manual if h not in heaters]:
            self._manual.pop(gone)
        night, now, out = night_temp(rt.options, self.hass), dt_util.as_utc(local), []
        for heater in heaters:
            if exclude and heater in exclude:
                continue  # a boundary already owns this turn; do not invent a manual hold
            state = self.hass.states.get(heater)
            if state is None or state.state in ("unknown", "unavailable") or blocked(self.hass, heater) \
                    or heater in (rt.options.get(CONF_NEVER_ENTITIES) or []) \
                    or getattr(getattr(rt, "heating", None), "_boosted", {}).get(heater) is not None \
                    or (getattr(rt, "window_heat", None) is not None and rt.window_heat.holding(heater)) \
                    or (getattr(rt, "goal_plans", None) is not None and rt.goal_plans.holding(heater)):
                self._manual.pop(heater, None)
                continue
            active = _active_period(programmes, heater, local)
            if active:
                programme, period, _ = active
                want = float(period["temp"])
            else:
                mine = [p for p in programmes if p.get("enabled", True) and heater in p["heaters"]]
                today = DAYS[local.weekday()]
                # named after today's programme, not whichever was saved first ("Weekdays" on a Saturday)
                programme = next((p for p in mine if today in p["days"]), mine[0])
                want = night
            try:
                have = float(state.attributes.get("temperature"))
            except (TypeError, ValueError):
                have = None
            if state.state != "off" and not on_own_schedule(state) and (have is None or abs(have - want) <= 0.3):
                self._manual.pop(heater, None)
                continue
            record = self._manual.setdefault(heater, {"since": now.isoformat(), "day": not self._night(rt.options, local)})
            since = dt_util.parse_datetime(record["since"]) or now
            hours = revert_hours(rt.options, bool(record["day"]))
            wait = OWN_SCHEDULE_WAIT if on_own_schedule(state) else timedelta(hours=hours)
            if not active and _starts_within(programmes, heater, local, SOON_MINUTES):
                continue  # a period starts in a few minutes: putting it back to the night temperature first is pointless
            if hours > 0 and now - since >= wait:
                self._manual.pop(heater, None)
                out.append((heater, "on" if active else "off", want if active else None, programme.get("id", programme["name"])))
        return out

    @staticmethod
    def _night(options: dict[str, Any], local: datetime) -> bool:
        """Night is the house's quiet hours (Settings), which is when a thermostat found off or changed is put back sooner."""
        from .const import CONF_QUIET_END, CONF_QUIET_START, DEFAULT_QUIET_END, DEFAULT_QUIET_START
        from .speech import _parse_time, in_quiet_hours

        return in_quiet_hours(local, _parse_time(options.get(CONF_QUIET_START), DEFAULT_QUIET_START),
                              _parse_time(options.get(CONF_QUIET_END), DEFAULT_QUIET_END))

    def _is_on(self, heater: str) -> bool:
        state = self.hass.states.get(heater)
        return state is None or state.state != "off"  # unavailable is the thermostat's own problem, reported elsewhere

    def _check_later(self, heater: str, temperature: float, context, key: str, label: str, name: str) -> None:
        """A few seconds after asking a thermostat to heat, look: it has to have started."""
        from homeassistant.helpers.event import async_call_later

        async def check(_now) -> None:
            self._later.discard(cancel)
            if not self._stopped:
                await self.async_verify(heater, temperature, context, key, label, name)

        cancel = async_call_later(self.hass, CHECK_AFTER, check)
        self._later.add(cancel)

    async def async_verify(self, heater: str, temperature: float, context, key: str, label: str, name: str) -> bool:
        """Some thermostats take the temperature and ignore the mode sent with it, and stay off (06:00 on
        10 November). One that is still off is told its mode on its own, trying each way of being on, and
        if it still won't start that is said plainly instead of logging a success."""
        state = self.hass.states.get(heater)
        own = on_own_schedule(state)
        if self._is_on(heater) and not own:
            return True
        # Off, or still running its own programme: some thermostats (a Smart Life one, 14 Nov) ignore a mode sent
        # with the temperature and only take it on its own. Its own programme ("auto") is never tried here.
        for mode in [m for m in ON_MODES if m in (state.attributes.get("hvac_modes") or []) and not (own and m == "auto")]:
            try:
                async with asyncio.timeout(30):
                    await self.hass.services.async_call(
                        "climate", "set_hvac_mode", {"entity_id": heater, "hvac_mode": mode}, blocking=True, context=context)
            except Exception as err:  # noqa: BLE001 - try the next way of being on
                _LOGGER.debug("Sentient could not set %s to %s: %s", heater, mode, err)
                continue
            def held() -> bool:
                return self._is_on(heater) and not on_own_schedule(self.hass.states.get(heater))

            for _ in range(VERIFY_WAIT // 3):
                if held():
                    break
                await asyncio.sleep(3)
            if held():
                state = self.hass.states.get(heater)
                try:
                    have = float(state.attributes.get("temperature")) if state is not None else None
                except (TypeError, ValueError):
                    have = None
                if have is None or abs(have - temperature) > delta_ha(self.hass, 0.3):  # only if it needs it: setting it again drops a thermostat out of auto
                    try:
                        await self.hass.services.async_call(
                            "climate", "set_temperature", {"entity_id": heater, "temperature": temperature}, blocking=True, context=context)
                    except Exception:  # noqa: BLE001 - it is on; the next pass checks the temperature
                        pass
                return True
        if own and self._is_on(heater):
            msg = f"{label} stayed on its own programme"
            rt = self._rt()
            if rt is not None:
                rt.timeline.add("health", f"{label} stayed on its own programme",
                                "It was asked to hold the schedule's temperature and went back to its own programme.")
            return False
        msg = f"{label} stayed off after being asked to heat"
        _LOGGER.warning("Sentient heating schedule %s: %s", name, msg)
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("health", f"{label} didn't start", "It was asked to heat and stayed off. Check the thermostat.")
        if (row := self.ran.get(key)) and (zone := row["zones"].get(heater)):
            zone.update(ok=False, why=msg)
            row["ok"], row["why"] = False, " · ".join(z["why"] for z in row["zones"].values())
        return False

    async def async_run(self, events: list[tuple[str, str, float | None, str]], local: datetime, *, revalidate: bool = False) -> list[str]:
        async with self._lock:
            return await self._async_run(events, local, revalidate=revalidate)

    async def _async_run(self, events: list[tuple[str, str, float | None, str]], local: datetime, *, revalidate: bool = False) -> list[str]:
        from .own import own_context

        rt = self._rt()
        done: list[str] = []
        rows: dict[str, dict[str, Any]] = {}
        for heater, what, temp, key in events:
            if self._stopped or rt is None or not enabled(rt.options):
                break
            programme = self.items.items.get(key)
            current = dt_util.now() if revalidate else local
            if programme is not None and not programme.get("enabled", True) and what != "recover_off":
                continue
            if revalidate:
                if programme is None or heater not in programme["heaters"]:
                    continue
                # Boundary heaters were excluded from reconciliation, so a hold
                # here cannot be invented by the same tick merely seeing a new target.
                if self.held(heater, current):
                    continue
                active = _active_period(self.programmes(), heater, current)
                if what == "on" and (active is None or active[0].get("id", active[0]["name"]) != key
                                     or float(active[1]["temp"]) != temp):
                    continue
                if what != "on" and active is not None:
                    continue
            name = programme["name"] if programme else key
            state = self.hass.states.get(heater)
            label = state.name if state else heater
            row = rows.setdefault(key, {"time": dt_util.as_utc(local).isoformat(), "zones": {}})
            zone = row["zones"].setdefault(heater, {"name": label, "ok": None, "why": "running"})
            self.ran[key] = row
            if what != "on" and wanted_on(self.programmes(), heater, local):
                zone.update(ok=True, why="left on: another period wants it")
                continue
            if what == "recover_off":
                if programme is None or not programme.get("enabled", True) or heater not in programme["heaters"]:
                    self._drop(heater)
                    continue
                record = self._owned.get(heater)
                if state is None or state.state in ("unknown", "unavailable"):
                    zone.update(ok=None, why="waiting for thermostat state")
                    continue
                if not record or list(self._controls(state)) != record["controls"]:
                    self._drop(heater)
                    zone.update(ok=None, why="left alone: thermostat settings changed")
                    continue
            night = night_temp(rt.options, self.hass)
            setback = what != "on"  # the end of a period is the night temperature: the schedule never switches off
            actions, why = heating_actions(self.hass, rt.options, {"entity_id": heater, "temperature": night if setback else temp})
            if why:
                zone.update(ok=False, why=why)
                if what == "recover_off":
                    self._drop(heater)
                rt.timeline.add("health", f"Heating schedule didn't change {heater}", why)
                continue
            action = actions[0]
            domain, service = action["action"].split(".", 1)
            context = own_context(self.hass, f"heating schedule: {name}")
            if what == "on":
                self._prepare_ownership(heater, key, current, action, context)
            try:
                async with asyncio.timeout(30):
                    await self.hass.services.async_call(
                        domain, service, {**action.get("data", {}), **action["target"]},
                        blocking=True, context=context,
                    )
            except Exception as err:  # noqa: BLE001 - one heater failing shouldn't stop the others
                self._pending.pop(heater, None)
                getattr(getattr(rt, "heating", None), "_asked", {}).pop(heater, None)  # reported below, once
                msg = "the thermostat didn't answer within 30 seconds" if isinstance(err, TimeoutError) else str(err)[:120]
                zone.update(ok=False, why=msg)
                _LOGGER.warning("Sentient heating schedule %s couldn't change %s: %s", name, heater, msg)
                rt.timeline.add("health", f"Heating schedule couldn't change {heater}", msg)
                if what == "recover_off" or (what == "off" and isinstance(err, TimeoutError)):
                    self._drop(heater)  # do not repeatedly dispatch an uncertain request
                continue
            self._manual.pop(heater, None)
            self._last_set[heater] = night if setback else temp
            if what != "on":
                self._pending.pop(heater, None)
                self._drop(heater)
            self._check_later(heater, night if setback else temp, context, key, label, name)
            heating = getattr(rt, "heating", None)
            if heating is not None and (boost := getattr(heating, "_boosted", {}).get(heater)) is not None:
                heating._drop(heater, boost)
            requested = f"on to {temp:g}°" if what == "on" else f"back to the night temperature ({night:g}°)"
            result = f"{label}: requested {requested}"
            if what == "recover_off":
                result += " after a missed switch-off"
            done.append(result)
            zone.update(ok=True, why=result)
        for key, row in rows.items():
            results = list(row["zones"].values())
            if any(zone["ok"] is False for zone in results):
                row["ok"] = False
            elif all(zone["ok"] is True for zone in results):
                row["ok"] = True
            else:
                row["ok"] = None
            row["why"] = " · ".join(zone["why"] for zone in results)
            accepted = [zone["why"] for zone in results if zone["ok"] is True]
            if accepted:
                rt.timeline.add("mode", "Heating schedule: " + ", ".join(accepted), (self.items.items.get(key) or {}).get("name", key),
                                feature="heating")
        return done


def suggest(zones: list[str], wake: dict[str, int | None], learned: dict[str, dict[str, Any]],
            hass: HomeAssistant | None = None) -> list[dict[str, Any]]:
    """A starting schedule from what's been learned: warm by when people usually get up (started early enough for
    how fast the house warms), off a couple of hours later on weekdays, back on for the evening. A suggestion only:
    nothing is saved until someone says so."""
    if not zones:
        return []
    rates = [r for z in zones if (r := (learned.get(z) or {}).get("rate"))]
    comforts = [c for z in zones if (c := (learned.get(z) or {}).get("comfort"))]
    # the thermostats' own unit: 19 and 20 °C are 66.2 and 68 °F, and a degree of warming is a smaller step in °F
    unit = (lambda c: to_ha(hass, c)) if hass is not None else (lambda c: c)
    step = (lambda c: delta_ha(hass, c)) if hass is not None else (lambda c: c)
    temp = max(unit(19.0), round(sum(comforts) / len(comforts) * 2) / 2) if comforts else unit(20.0)
    rate = sum(rates) / len(rates) if rates else step(1.0)
    lead = max(30, min(90, round(step(2) / max(rate, step(0.3)) * 60 / 15) * 15))  # about two degrees' warming, to the quarter-hour

    def hhmm(minute: int) -> str:
        minute %= 1440
        return f"{minute // 60:02d}:{minute % 60:02d}"
    wd = wake.get("weekdays") or 6 * 60 + 30
    we = wake.get("weekends") or 8 * 60
    return [
        {"name": "Weekdays (suggested)", "heaters": list(zones), "days": list(DAYS[:5]), "enabled": True,
         "periods": [{"on": hhmm(wd - lead), "off": hhmm(wd + 120), "temp": temp}, {"on": "17:00", "off": "22:00", "temp": temp}]},
        {"name": "Weekends (suggested)", "heaters": list(zones), "days": list(DAYS[5:]), "enabled": True,
         "periods": [{"on": hhmm(we - lead), "off": "22:00", "temp": temp}]},
    ]
