"""Asleep or awake: the house knows when everyone's gone to bed and when someone's up.

* **Asleep** — a bedtime routine ran ("goodnight"), or it's quiet hours and nothing inside has moved
  for a while (20 minutes by default).
* **Awake** — in the morning (from 05:00), movement (or a light switched on by hand) in two different
  rooms within ten minutes — one trip to the bathroom doesn't count.
* **Still up** — a "goodnight" said in the afternoon or early evening doesn't last until morning: movement in three
  rooms (or two and a light switched on by hand) well before the usual bedtime ends it. That isn't a morning: no
  morning card or briefing, and only what bedtime switched off is switched back on.

A sensor shows it, it goes on the timeline, voices know it ("the house is asleep — keep it down"),
and you can choose actions for each (screens off and the Echo speakers off at bedtime, the kettle
on when someone's up). Plain rules, no AI.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, time, timedelta
import logging
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BEDTIME_ROUTINES,
    CONF_SLEEP,
    CONF_SLEEP_ACTIONS,
    CONF_SLEEP_IGNORE,
    CONF_SLEEP_MINUTES,
    CONF_WAKE_ACTIONS,
    DEFAULT_SLEEP_MINUTES,
    DOMAIN,
)
from .own import is_own
from .presence import area_of, inside_sensors

_LOGGER = logging.getLogger(__name__)

EVENT_SLEEP = f"{DOMAIN}_sleep"
EARLIEST_UP = time(5, 0)
UP_WINDOW = timedelta(minutes=10)
# a sensor that is on for most of the day (a radar that sees a curtain, a PIR pointed at a heater)
# says nothing about whether anyone is up: judged on a day of once-a-minute samples
NEVER_RESTS = 0.8
SAMPLES = 1440
MIN_SAMPLES = 360
# back in bed within this long of getting up is the same night (up for the loo, a cat setting off the hall at 5am):
# one bedtime and one getting-up time, not a 5am "bedtime" (live 14 Nov: usual bedtime learned as 06:15)
BACK_TO_BED = timedelta(hours=3)
# 24 Dec, live: up, then marked asleep three more times that morning, each after about 20 quiet minutes, switching
# the speakers off and on. Once the house is up, a short quiet spell is someone sitting still.
UP_AGAIN_QUIET = timedelta(minutes=60)
# well before the usual getting-up time, two rooms isn't enough: the cats crossing the hall and kitchen at 5am did
# that three times on 14 Nov, switching the Echos back on each time. A person comes down through more rooms.
EARLY_MARGIN = timedelta(minutes=90)
EARLY_ROOMS = 3
# a sensor can be fine by day and never rest at night (a cat asleep in its view: the living room was "on" 98% of
# the time from 01:00 to 06:06 on 14 Nov, so the house was only marked asleep at 05:25). Judged on night-time
# samples alone (quiet hours, once a minute), kept across restarts.
NIGHT_SAMPLES = 600
MIN_NIGHT_SAMPLES = 120
# 22 Dec, live: "goodnight" at 16:54 kept the house asleep all evening, with its speakers off, because only a morning
# could end it
NOON = time(12, 0)
SETTLING = timedelta(minutes=15)  # after a goodnight people are still about, on their way to bed
BEFORE_BED = timedelta(hours=1)  # this close to the usual bedtime, moving about is going to bed
LATEST_STILL_UP = time(21, 0)  # while the usual bedtime isn't known


def _targets(action: Any) -> set[str]:
    """The entities one action names, or nothing when it does anything else besides (areas, devices, templates)."""
    if not isinstance(action, dict):
        return set()
    target = action.get("target") or {}
    data = action.get("data") or {}
    if not isinstance(target, dict) or not isinstance(data, dict) or set(target) - {"entity_id"}:
        return set()
    out: set[str] = set()
    for ids in (target.get("entity_id"), data.get("entity_id"), action.get("entity_id")):
        ids = [i.strip() for i in ids.split(",")] if isinstance(ids, str) else ids or []
        out |= {i for i in ids if isinstance(i, str)}
    return out if all("{" not in i and "." in i for i in out) else set()


def one_per_night(history: list[dict[str, str]]) -> list[dict[str, str]]:
    """Join a night's going back to bed onto the night it belongs to: first bedtime, last getting up."""
    out: list[dict[str, str]] = []
    for row in history:
        slept = dt_util.parse_datetime(row.get("slept") or "")
        woke = dt_util.parse_datetime(out[-1].get("woke") or "") if out else None
        if out and slept is not None and woke is not None and timedelta(0) <= slept - woke < BACK_TO_BED:
            merged = {"slept": out[-1]["slept"]}
            if row.get("woke"):
                merged["woke"] = row["woke"]
            out[-1] = merged
        else:
            out.append(dict(row))
    return out


class Sleep:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.sleep")
        self.asleep = False
        self.since: str | None = None
        self._moves: list[tuple[datetime, str]] = []
        self._samples: dict[str, deque[bool]] = {}
        self._night: dict[str, deque[bool]] = {}  # quiet-hours samples only
        self.history: list[dict[str, str]] = []
        self._restless_seen: frozenset[str] = frozenset()
        self._before: dict[str, str] = {}  # what bedtime's own actions were about to change -> its state then
        self.listeners: list[Callable[[], None]] = []  # told when the never-resting list changes
        self._unsubs: list = []

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.asleep, self.since = bool(data.get("asleep")), data.get("since")
        self.history: list[dict[str, str]] = one_per_night(data.get("history", []))  # [{"slept": iso, "woke": iso}]
        self._before = dict(data.get("before") or {})
        self._night = {e: deque((c == "1" for c in bits), maxlen=NIGHT_SAMPLES)
                       for e, bits in (data.get("night") or {}).items() if isinstance(bits, str)}
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed))
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_SLEEP, True))

    def woke_on(self, day) -> int | None:
        """Minutes after midnight the house got up on that date (local), or None."""
        for h in reversed(self.history):
            if (t := dt_util.parse_datetime(h.get("woke") or "")) is not None:
                local = dt_util.as_local(t)
                if local.date() == day:
                    return local.hour * 60 + local.minute
        return None

    def usual(self) -> dict[str, str | None]:
        """Usual bedtime and getting-up time over the last three weeks (median, local)."""
        from statistics import median

        def mins(key: str, shift: int) -> list[float]:
            out = []
            for h in self.history:
                if (t := dt_util.parse_datetime(h.get(key) or "")) is not None:
                    local = dt_util.as_local(t)
                    m = local.hour * 60 + local.minute
                    out.append(m + (1440 if shift and m < 12 * 60 else 0))  # after midnight counts as late, not early
            return out

        def fmt(values: list[float]) -> str | None:
            if len(values) < 3:
                return None
            m = int(median(values)) % 1440
            return f"{m // 60:02d}:{m % 60:02d}"

        return {"bedtime": fmt(mins("slept", 1)), "up": fmt(mins("woke", 0))}

    def forget_nights(self) -> int:
        """Forget the learned bedtimes and getting-up times (nights recorded wrongly, say by a sensor that never
        rested); tonight starts learning again. Whether the house is asleep now, and which sensors are restless at
        night, are kept."""
        dropped = len(self.history)
        self.history = []
        self._save()
        return dropped

    def describe(self) -> dict[str, Any]:
        since = dt_util.parse_datetime(self.since or "")
        return {"asleep": self.asleep, "since": dt_util.as_local(since).strftime("%H:%M") if since else None,
                "since_at": self.since, **{f"usual_{k}": v for k, v in self.usual().items()},
                "ignoring": self.never_rests()}

    # ----- sensors that never rest ---------------------------------------------------------
    def _sample(self, sensors: list[Any], night: bool = False) -> None:
        for s in sensors:
            self._samples.setdefault(s.entity_id, deque(maxlen=SAMPLES)).append(s.state == "on")
            if night:
                self._night.setdefault(s.entity_id, deque(maxlen=NIGHT_SAMPLES)).append(s.state == "on")

    def restless_at_night(self) -> list[dict[str, Any]]:
        """Sensors on for most of the night: at night they can't say whether anyone's up."""
        out = []
        for eid, d in self._night.items():
            if len(d) >= MIN_NIGHT_SAMPLES and (share := sum(d) / len(d)) >= NEVER_RESTS:
                st = self.hass.states.get(eid)
                out.append({"entity_id": eid, "name": st.name if st else eid, "on_share": round(share, 2)})
        return out

    def _in_use(self, room: str | None) -> bool:
        """A light on, or something playing, in this room: people, not a cat asleep in the dark.

        (A TV's own "idle" can't be trusted: the living room TV stayed "idle" until 03:39 after going off at 00:30.)"""
        if not room:
            return False
        for st in self.hass.states.async_all(("light", "media_player")):
            if area_of(self.hass, st.entity_id) != room:
                continue
            if st.domain == "light" and st.state == "on":
                return True
            if st.domain == "media_player" and (st.state == "playing" or (
                    st.state == "on" and st.attributes.get("device_class") == "tv")):
                return True
        return False

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {
            "asleep": self.asleep, "since": self.since, "history": self.history, "before": self._before,
            "night": {e: "".join("1" if x else "0" for x in d) for e, d in self._night.items()}}, 1)

    def never_rests(self) -> list[dict[str, Any]]:
        """Sensors on for most of the last day: they can't say whether the house is asleep or up."""
        out = []
        for eid, d in self._samples.items():
            if len(d) >= MIN_SAMPLES and (share := sum(d) / len(d)) >= NEVER_RESTS:
                st = self.hass.states.get(eid)
                out.append({"entity_id": eid, "name": st.name if st else eid, "on_share": round(share, 2)})
        return out

    def _restless(self) -> set[str]:
        return {r["entity_id"] for r in self.never_rests()}

    # ----- going to sleep ----------------------------------------------------------------
    def is_bedtime_routine(self, name: str) -> bool:
        chosen = [n.strip().lower() for n in (self.options.get(CONF_BEDTIME_ROUTINES) or "").split(",") if n.strip()]
        name = (name or "").lower()
        if chosen:
            return any(c in name for c in chosen)
        return "night" in name or "bed" in name

    @callback
    def routine_ran(self, name: str) -> None:
        if not self.enabled or not self.is_bedtime_routine(name):
            return
        if self.asleep:
            if self._slept_this_afternoon(dt_util.now()):  # said again later: this is the real bedtime
                self.since = dt_util.utcnow().isoformat()
                self._moves = []
                if self.history and "woke" not in self.history[-1]:
                    self.history[-1]["slept"] = self.since
                self._save()
                for cb in list(self.listeners):
                    cb()
        else:
            self.hass.async_create_task(self.async_set(True, f"the {name} routine"), eager_start=False)

    @callback
    def _tick(self, now: datetime) -> None:
        rt = self._rt()
        if not self.enabled or rt is None:
            return
        # a bedroom PIR that fires as people turn over says nothing about bedtime, and a sensor that is
        # offline says nothing at all
        ignore = set(self.options.get(CONF_SLEEP_IGNORE) or [])
        sensors = [s for e in inside_sensors(self.hass, self.options) if e not in ignore
                   and (s := self.hass.states.get(e)) and s.state not in ("unavailable", "unknown")]
        quiet = rt.speech.quiet_hours_now()
        self._sample(sensors, night=quiet)
        if quiet and now.minute % 30 == 0:
            self._save()  # the night's samples outlast a restart
        if (now_restless := frozenset(self._restless())) != self._restless_seen:
            self._restless_seen = now_restless
            for cb in list(self.listeners):
                cb()
        if self.asleep or not quiet:
            return
        restless = self._restless() | {r["entity_id"] for r in self.restless_at_night()}
        # set aside only while its room is dark and quiet: with the lamp or the TV on, it's people
        restless = {e for e in restless if not self._in_use(area_of(self.hass, e))}
        sensors = [s for s in sensors if s.entity_id not in restless]
        if not sensors or any(s.state == "on" for s in sensors):
            return
        quiet_for = now - max(s.last_changed for s in sensors)
        needed = timedelta(minutes=float(self.options.get(CONF_SLEEP_MINUTES, DEFAULT_SLEEP_MINUTES)))
        if self._up_this_morning(now):
            needed = max(needed, UP_AGAIN_QUIET)
        if quiet_for >= needed:
            self.hass.async_create_task(self.async_set(True, "nothing moving downstairs or up"), eager_start=False)

    def _up_this_morning(self, now: datetime) -> bool:
        """The house has already got up today, within the last few hours."""
        woke = dt_util.parse_datetime((self.history[-1] if self.history else {}).get("woke") or "")
        return woke is not None and timedelta(0) <= now - woke < BACK_TO_BED and dt_util.as_local(woke).time() >= EARLIEST_UP

    # ----- waking up -------------------------------------------------------------------
    @callback
    def _changed(self, event: Event) -> None:
        if not self.enabled or not self.asleep:
            return
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if new is None or old is None or new.state == old.state or old.state in ("unavailable", "unknown"):
            return  # back after a restart or a dropout: nobody moved
        now = dt_util.now()
        late = now.time() > NOON
        if now.time() < EARLIEST_UP or late and not self._could_be_still_up(now):
            return
        by_hand = new.domain == "light" and new.state == "on" and not new.context.parent_id
        if by_hand and late:  # nor Sentient's own motion lights, nor a group of lights that belongs to no room
            by_hand = not is_own(self.hass, new.context) and area_of(self.hass, new.entity_id) is not None
        if not by_hand and (new.state != "on" or new.entity_id not in inside_sensors(self.hass, self.options)
                            or new.entity_id in set(self.options.get(CONF_SLEEP_IGNORE) or [])
                            or new.entity_id in self._restless()
                            or new.entity_id in {r["entity_id"] for r in self.restless_at_night()}):
            return  # a bedroom sensor stirring isn't anyone up: it takes movement in two other rooms (or a light)
        area = area_of(self.hass, new.entity_id) or new.entity_id
        cutoff = now - UP_WINDOW
        self._moves = [(t, a) for t, a in self._moves if t > cutoff] + [(now, area)]
        if by_hand:
            self._by_hand = now
        rooms = len({a for _, a in self._moves})
        # a cat can't switch a light on: with one by hand, two rooms will do even early
        person = getattr(self, "_by_hand", None) is not None and self._by_hand > cutoff
        needed = EARLY_ROOMS if (late or self._early(now)) and not person else 2
        if rooms >= needed and late:
            self.hass.async_create_task(self.async_set(False, f"still moving about in {rooms} rooms", late=True), eager_start=False)
        elif rooms >= needed:
            why = f"moving about in {rooms} rooms" + (", well before the usual time" if needed == EARLY_ROOMS else "")
            self.hass.async_create_task(self.async_set(False, why), eager_start=False)

    def _slept_this_afternoon(self, now: datetime) -> bool:
        """Marked asleep today, after noon."""
        since = dt_util.parse_datetime(self.since or "")
        if since is None:
            return False
        since = dt_util.as_local(since)
        return since.date() == now.date() and since.time() >= NOON

    def _could_be_still_up(self, now: datetime) -> bool:
        """After noon: whether movement now means the house isn't really asleep, rather than people going to bed."""
        rt = self._rt()
        if rt is None or rt.speech.quiet_hours_now():
            return False
        if not self._slept_this_afternoon(now):
            return True  # still marked asleep from last night
        since = dt_util.parse_datetime(self.since or "")
        if since is None or now - since < SETTLING:
            return False
        bedtime = self.usual().get("bedtime")
        if bedtime is None:
            return now.time() < LATEST_STILL_UP
        hour, minute = (int(x) for x in bedtime.split(":"))
        usual = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if hour < NOON.hour:
            usual += timedelta(days=1)
        return now < usual - BEFORE_BED

    def _early(self, now: datetime) -> bool:
        """Well before the usual getting-up time (once it's known)."""
        up = self.usual().get("up")
        if not up:
            return False
        hour, minute = (int(x) for x in up.split(":"))
        usual = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return now < usual - EARLY_MARGIN

    # ----- changing --------------------------------------------------------------------
    def _undo_bedtime(self) -> list[Any]:
        """The getting-up actions that only switch back on what bedtime switched off. Never the rest: nobody wants the
        kettle on at 7 in the evening."""
        on_before = {e for e, state in self._before.items() if state == "on"}
        return [a for a in self.options.get(CONF_WAKE_ACTIONS) or []
                if str((a.get("action") or a.get("service") or "") if isinstance(a, dict) else "").endswith(".turn_on")
                and (ids := _targets(a)) and ids <= on_before]

    async def async_set(self, asleep: bool, why: str = "", late: bool = False) -> dict[str, Any]:
        """late: found still up in the afternoon or evening, which isn't a morning."""
        if asleep == self.asleep:
            return self.describe()
        now = dt_util.now()
        nap = (not asleep and (late or now.time() < LATEST_STILL_UP) and self._slept_this_afternoon(now)
               and bool(self.history) and self.history[-1].get("slept") == self.since)
        self.asleep = asleep
        self.since = dt_util.utcnow().isoformat()
        self._moves = []
        if asleep:
            last = self.history[-1] if self.history else {}
            woke = dt_util.parse_datetime(last.get("woke") or "")
            if woke is not None and dt_util.utcnow() - woke < BACK_TO_BED:
                last.pop("woke")  # back to bed: the same night carries on
            else:
                self.history.append({"slept": self.since})
        elif nap:
            self.history.pop()  # an early goodnight or a nap was no night: it mustn't teach a 5pm bedtime
        elif not late and self.history and "woke" not in self.history[-1]:
            self.history[-1]["woke"] = self.since
        del self.history[:-21]
        if asleep:
            self._before = {e: st.state for a in self.options.get(CONF_SLEEP_ACTIONS) or [] for e in _targets(a)
                            if (st := self.hass.states.get(e)) is not None}
        self._save()
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("mode", "House asleep" if asleep else "Up and about", why or None)
        self.hass.bus.async_fire(EVENT_SLEEP, {"asleep": asleep, "why": why, "morning": not asleep and not late})
        actions = self._undo_bedtime() if late else self.options.get(CONF_SLEEP_ACTIONS if asleep else CONF_WAKE_ACTIONS) or []
        if actions:
            from .shortcuts import async_run_actions

            try:
                await async_run_actions(self.hass, actions, "bedtime" if asleep else "morning")
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Sentient %s actions failed: %s", "bedtime" if asleep else "morning", err)
        return self.describe()
