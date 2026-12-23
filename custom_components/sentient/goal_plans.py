"""Goals Sentient works at itself: "keep us warm, but under £4 a day" and "get the house ready for guests at 7".

Two kinds, both agreed out loud first (sentient_house_goal reads the plan back and waits for a yes):

* **comfort**: the main heating at a temperature during chosen hours, with an optional limit a day in money or in
  hours of heating. Every five minutes the house model (house_model.py) works out how much heating the rest of the
  day would take. When that is more than is left of the limit, the temperature comes down half a degree at a time
  until it fits, never below the night temperature. The limit is an estimate. The night minimum can take more.
* **ready**: a temperature and a few device steps by a time. The heating starts when the model says it has to, the
  steps run at the time, and it says what was and wasn't ready. Afterwards the heating goes back.

It checks what it did: the thermostat's own setting is read back, and after three tries it stops and says so. A person
always wins: when anyone changes the thermostat, the goal leaves it alone for as long as the heating schedule would.
While a goal has the heating, the schedule waits (HeatingProgrammes.held), and the heating goes back to the schedule,
or to what it was, when the goal ends. It gives way to an open window and to holiday mode.

Only the main heating and devices the voice may use. Never locks, alarms, scripts, anything on the never-touch list or
marked "ask first". No AI. Off until switched on; switching it off ends every goal and hands the heating back.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import Any
import uuid

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import thermal
from .const import DOMAIN
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

CONF_GOAL_PLANS = "goal_plans"
EVERY = 5  # minutes between looks
LONGEST_GAP = timedelta(minutes=15)  # a longer hole (a restart) isn't counted as heating
CONFIRM = timedelta(minutes=4)  # some thermostats report a change late
TRIES = 3
SPARE = 0.5  # hours early to start warming, because forecasts are out by a bit
UNLEARNED_LEAD = 2.0  # hours early when the house hasn't been learned yet
STEP = 0.5
MAX_GOALS = 4
KEEP_DAYS = 31
RAISE_AFTER = timedelta(hours=1)  # turned down for the limit: not straight back up on the next look


def minutes(text: Any) -> int | None:
    """'19:00' -> 1140, else None."""
    try:
        hour, minute = (int(x) for x in str(text).strip().split(":")[:2])
    except ValueError:
        return None
    return hour * 60 + minute if 0 <= hour < 24 and 0 <= minute < 60 else None


def clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def in_hours(start: int, end: int, minute: float) -> bool:
    return start <= minute < end if start < end else minute >= start or minute < end


def affordable(zone: thermal.Room, here: float, outside: Callable[[float], float], warm: float, floor: float,
               warm_at: Callable[[float], bool], hours: float, allowed: float) -> tuple[float, float]:
    """(the warmest setting whose heating fits in `allowed` hours, how many hours it needs). The floor when none does."""
    level = warm
    while True:
        def target(at: float, level: float = level) -> float:
            return level if warm_at(at) else min(level, floor)

        needs = float(thermal.look_ahead(zone, {}, {}, here, outside, target, hours)["hours_on"])
        if needs <= allowed or level <= floor:
            return level, needs
        level = max(floor, level - STEP)


class GoalPlans:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.goal_plans")
        self.goals: list[dict[str, Any]] = []
        self.control: dict[str, Any] = {}  # what it last asked the thermostat for, and what was there before
        self.today: dict[str, Any] = {}  # {"day", "hours_on", "coldest"}: measured, not forecast
        self._paused: str | None = None  # a person changed the thermostat: left alone until then
        self._last: datetime | None = None
        self._unsub: Callable[[], None] | None = None
        self._lock = asyncio.Lock()
        self._stopped = False

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_GOAL_PLANS) and self.options.get("house_model"))

    async def async_start(self) -> None:
        self._stopped = False
        data = await self._store.async_load() or {}
        self.goals = [g for g in data.get("goals") or [] if isinstance(g, dict) and g.get("id") and g.get("kind")]
        self.control, self.today, self._paused = dict(data.get("control") or {}), dict(data.get("today") or {}), data.get("paused")
        if self._unsub is None:
            self._unsub = async_track_time_change(self.hass, self._tick, minute=range(0, 60, EVERY), second=20)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        if self._unsub:
            self._unsub()
            self._unsub = None

    async def async_configure(self) -> None:
        """Settings changed: switched off, every goal ends and the heating goes back."""
        if self.enabled or not (self.goals or self.control):
            return
        async with self._lock:
            self.goals = []
            await self._release("goals were switched off")
            self._save()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"goals": self.goals, "control": self.control, "today": self.today,
                                              "paused": self._paused}, 5)

    # ----- what there is to go on -----------------------------------------------------------------------------
    def heater(self) -> tuple[str | None, str | None]:
        """(the main heating, None) or (None, why it can't be used)."""
        from .acting import exposed
        from .ask_label import asks_first
        from .never import blocked

        found = self._rt().house_model.main_heating()
        if len(found) != 1:
            return None, "Choose the one main heating in Settings first" if not found else "There's more than one main heating"
        heater = found[0]
        if heater not in (self.options.get("heating_entities") or []):
            return None, "Choose the main heating in Settings first"
        if blocked(self.hass, heater):
            return None, "The heating is on the never-touch list"
        if not exposed(self.hass, heater):
            return None, "The heating isn't one the voice is allowed to control"
        if asks_first(self.hass, self.options, heater):
            return None, "The heating is marked 'ask first', so it can't be adjusted for a goal"
        return heater, None

    def _here(self, heater: str) -> float | None:
        st = self.hass.states.get(heater)
        return finite_float(st.attributes.get("current_temperature")) if st is not None and st.state not in ("unknown", "unavailable") else None

    def _target(self, heater: str) -> float | None:
        st = self.hass.states.get(heater)
        return finite_float(st.attributes.get("temperature")) if st is not None and st.state not in ("off", "unknown", "unavailable") else None

    def _night(self) -> float:
        from .heating_schedule import night_temp

        return night_temp(self.options, self.hass)

    def _limit_hours(self, goal: dict[str, Any], heater: str) -> float | None:
        """The goal's limit as hours of heating a day (None: no limit)."""
        if goal.get("max_cost") is not None:
            cost, _ = self._rt().house_model.heating_cost_an_hour(heater)
            return goal["max_cost"] / cost if cost else None
        return goal.get("max_hours")

    def _limit_words(self, goal: dict[str, Any]) -> str:
        from .energy import money

        return money(self.hass, goal["max_cost"]) if goal.get("max_cost") is not None else f"{goal['max_hours']:g} hours of heating"

    # ----- agreeing one ---------------------------------------------------------------------------------------
    async def async_prepare(self, asked: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        """(the goal, how to read it back) or (None, why not)."""
        from . import what_if
        from .acting import build, words
        from .ask_label import asks_first
        from .heating_schedule import heating_actions

        if not self.enabled:
            return None, "Goals that act are switched off in Settings"
        if len(self.goals) >= MAX_GOALS:
            return None, f"There are already {MAX_GOALS} goals; stop one first"
        model, now = self._rt().house_model, dt_util.now()
        warm = finite_float(asked.get("temperature"))
        goal: dict[str, Any] = {"id": uuid.uuid4().hex[:8], "kind": asked["kind"], "title": str(asked["title"]).strip()[:80],
                                "warm": warm, "created": dt_util.utcnow().isoformat(), "days": []}
        heater = None
        if warm is not None:
            heater, why = self.heater()
            if heater is None:
                return None, str(why)
            if why := heating_actions(self.hass, self.options, {"entity_id": heater, "temperature": warm})[1]:
                return None, why
            if self._here(heater) is None:
                return None, "The thermostat isn't reporting a temperature right now"

        if asked["kind"] == "ready":
            if (by := minutes(asked.get("by"))) is None:
                return None, "Ask what time it should be ready by"
            when = now.replace(hour=by // 60, minute=by % 60, second=0, microsecond=0)
            if when <= now:
                when += timedelta(days=1)
            actions: list[dict[str, Any]] = []
            if asked.get("steps"):
                actions, why = build(self.hass, asked["steps"])
                if why:
                    return None, why
                for action in actions:
                    entity = action["target"]["entity_id"]
                    if entity.startswith("climate."):
                        return None, "Give the heating as the temperature, not as a step"
                    if asks_first(self.hass, self.options, entity):
                        return None, f"{self.hass.states.get(entity).name} is marked 'ask first', so leave it out"
            if warm is None and not actions:
                return None, "Ask what should be ready: a temperature, or devices"
            keep = max(0.5, min(12.0, finite_float(asked.get("keep_hours")) or 3.0))
            goal.update(by=dt_util.as_utc(when).isoformat(), keep_hours=keep, actions=actions, started=None, done=False)
            parts = []
            if heater and warm is not None:
                parts.append(f"have the heating at {warm:g}° by {when:%H:%M} and keep it there for {keep:g} hours")
                lead, _ = await self._lead(goal, heater, (when - now) / timedelta(hours=1))
                if lead is None:
                    parts[-1] += ", though it may not get there in time"
                elif model.zone(heater) is not None:
                    parts[-1] += f", starting at about {max(now, when - timedelta(hours=lead)):%H:%M}"
            if actions:
                parts.append(f"{words(self.hass, actions)} at {when:%H:%M}")
            return goal, f"I'll {', and '.join(parts)}."

        if heater is None or warm is None:
            return None, "Ask what temperature counts as warm"
        if any(g["kind"] == "comfort" for g in self.goals):
            return None, "There's already a goal for keeping the house warm; stop that one first"
        start, end = minutes(asked.get("from")), minutes(asked.get("until"))
        if start is None:
            start = minutes(self.options.get("quiet_end")) or 7 * 60
        if end is None:
            end = minutes(self.options.get("quiet_start")) or 22 * 60
        if start == end:
            start, end = 7 * 60, 22 * 60  # quiet hours that are all day or never say nothing about when people are up
        days = max(1, min(KEEP_DAYS, int(asked.get("for_days") or 7)))
        goal.update(start=start, end=end, max_cost=finite_float(asked.get("max_cost")), max_hours=finite_float(asked.get("max_hours")),
                    ends=dt_util.as_utc(dt_util.start_of_local_day(now + timedelta(days=days))).isoformat())
        text = f"I'll keep the heating at {warm:g}° from {clock(start)} to {clock(end)}"
        text += " today" if days == 1 else f" for {days} days"
        if goal["max_cost"] is None and goal["max_hours"] is None:
            return goal, text + "."
        zone = model.zone(heater)
        if zone is None:
            return None, "The house hasn't been learned well enough yet to hold to a limit"
        if (limit := self._limit_hours(goal, heater)) is None:
            return None, (f"What the heating costs isn't known: {model.heating_cost_an_hour(heater)[1]}. "
                          "They can set it in Settings, or give a limit in hours of heating instead")
        if limit <= 0:
            return None, "The limit has to be more than nothing"
        length = ((end - start) % 1440) / 60
        outside, _ = await what_if.async_outside(self.hass, model, length)
        if outside is None:
            return None, "There's no temperature for outside to work it out from"
        here = self._here(heater)
        if here is None:
            return None, "The thermostat is no longer reporting a temperature"
        # a whole day of it, from the temperature now, with the weather there is
        level, _ = affordable(zone, here, outside, warm, self._night(), lambda _at: True, length, limit)
        text += f", and turn it down when that's needed to stay under {self._limit_words(goal)} a day"
        if level < warm:
            text += f". In this weather that limit allows about {level:g}°"
        return goal, text + ". This is an estimate. Actual use can be higher."

    def add(self, goal: dict[str, Any]) -> None:
        self.goals.append(goal)
        self._paused = None  # they just asked for this
        self._note("mind", f"New goal: {goal['title']}", "agreed out loud")
        self._save()
        self.hass.async_create_task(self.async_look(), eager_start=False)

    async def async_end(self, words: str) -> dict[str, Any] | None:
        low = words.casefold().strip()
        found = [g for g in self.goals if low and (g["id"] == low or g["title"].casefold() == low)]
        found = found or [g for g in self.goals if low and low in g["title"].casefold()] or (self.goals if len(self.goals) == 1 else [])
        if len(found) != 1:
            return None
        async with self._lock:
            self._close(found[0], "stopped, as asked")
            if not self._wanted(dt_util.utcnow()):
                await self._release("the goal was stopped")
            self._save()
        return found[0]

    # ----- working at them ------------------------------------------------------------------------------------
    @callback
    def _tick(self, _now: datetime) -> None:
        if self.enabled and not self._stopped and (self.goals or self.control):
            self.hass.async_create_background_task(self.async_look(), "sentient_goals")

    async def async_look(self) -> None:
        """One look: count the heating used, start or finish what's due, set the heating, check it took."""
        if self._lock.locked():
            return
        async with self._lock:
            if self._stopped or not self.enabled:
                return
            now = dt_util.utcnow()
            heater, why = self.heater()
            if heater:
                self._count(heater, now)
            for goal in list(self.goals):
                try:
                    if goal["kind"] == "ready":
                        await self._ready(goal, heater, now)
                    elif now >= dt_util.parse_datetime(goal["ends"]):
                        self._close(goal, self.progress(goal) or "its days are over")
                except Exception:  # noqa: BLE001 - one goal's fault mustn't stop the others or leave the heating held
                    _LOGGER.warning("Sentient couldn't work at a goal", exc_info=True)
            if heater is None:
                if self.control:
                    self._note("health", "A goal had to let go of the heating", str(why))
                self.control = {}
            else:
                await self._heating(heater, now)
            self._save()

    def _count(self, heater: str, now: datetime) -> None:
        """How long the heating has been on today, from what the thermostat asks for, and the coldest it has been."""
        from .house_model import calling

        day = dt_util.as_local(now).date().isoformat()
        if self.today.get("day") != day:
            if self.today:
                self._keep_day()
            self.today = {"day": day, "hours_on": 0.0, "coldest": None}
        st = self.hass.states.get(heater)
        if self._last is None or now - self._last > LONGEST_GAP or st is None or st.state in ("unknown", "unavailable"):
            self.today["partial"] = True
        if self._last is not None and st is not None and st.state not in ("unknown", "unavailable") and calling(st):
            self.today["hours_on"] = round(self.today["hours_on"] + min(now - self._last, LONGEST_GAP) / timedelta(hours=1), 3)
        self._last = now
        minute = dt_util.as_local(now)
        here = self._here(heater)
        if here is not None and any(g["kind"] == "comfort" and in_hours(g["start"], g["end"], minute.hour * 60 + minute.minute)
                                    for g in self.goals):
            coldest = self.today.get("coldest")
            self.today["coldest"] = here if coldest is None else min(coldest, here)

    def _keep_day(self) -> None:
        for goal in self.goals:
            if goal["kind"] == "comfort":
                goal["days"] = [*goal["days"], {**self.today, "lowered": goal.pop("lowered", None)}][-KEEP_DAYS:]

    async def _lead(self, goal: dict[str, Any], heater: str, hours: float) -> tuple[float | None, str]:
        """How many hours before the time the heating has to start (None: it won't get there in time)."""
        from . import what_if

        model, here = self._rt().house_model, self._here(heater)
        zone = model.zone(heater)
        if here is None or zone is None:
            return UNLEARNED_LEAD, "the house isn't learned yet"
        reach = max(1.0, min(what_if.LONGEST, hours))
        outside, _ = await what_if.async_outside(self.hass, model, reach)
        if outside is None:
            return UNLEARNED_LEAD, "there's no temperature for outside"
        before, warm = what_if.as_set(self.hass, self._rt(), heater, reach), goal["warm"]

        def arrives(start: float) -> bool:
            """Warm in time if the heating is turned up in `start` hours? The house may well cool until then."""
            plan = thermal.look_ahead(zone, {}, {}, here, outside, lambda at: warm if at >= start else before(at), reach)
            return plan["zone"][-1] >= warm - 0.05

        if not arrives(0.0):
            return None, "it needs longer than that"
        low, high = 0.0, reach
        while high - low > thermal.STEP / 2:
            low, high = ((low + high) / 2, high) if arrives((low + high) / 2) else (low, (low + high) / 2)
        return reach - low + SPARE, ""

    async def _ready(self, goal: dict[str, Any], heater: str | None, now: datetime) -> None:
        by = dt_util.parse_datetime(goal["by"])
        if now >= by + timedelta(hours=goal["keep_hours"]):
            self._close(goal, goal.get("result") or "it was missed: Home Assistant wasn't running")
            return
        if not goal["done"] and now >= by:
            goal["done"] = True
            await self._arrived(goal, heater, now)
            if goal["warm"] is None:
                self._close(goal, goal["result"])
        elif goal["warm"] is not None and heater and not goal["started"]:
            hours = (by - now) / timedelta(hours=1)
            lead, _ = await self._lead(goal, heater, hours)
            # nothing is started a day early because the model says it can't be reached: then at most four hours before
            if hours <= (lead if lead is not None else 4.0):
                goal["started"] = now.isoformat()
                self._note("heating", f"Warming the house to {goal['warm']:g}° for {dt_util.as_local(by):%H:%M}", goal["title"])

    async def _arrived(self, goal: dict[str, Any], heater: str | None, now: datetime) -> None:
        """The time has come: do the steps, look at the heating, and say how it went."""
        from .acting import async_carry_out

        said, late = [], now - dt_util.parse_datetime(goal["by"]) > timedelta(minutes=30)
        if goal["warm"] is not None:
            here = self._here(heater) if heater else None
            if here is None:
                said.append("I can't tell how warm it is: the thermostat isn't reporting.")
            elif here >= goal["warm"] - 0.5:
                said.append(f"The house is ready: the heating says {here:.1f}°.")
            else:
                said.append(f"It's {here:.1f}°, not {goal['warm']:g}° yet.")
        if goal["actions"] and late:
            said.append("I didn't do the rest: Home Assistant wasn't running at the time.")
        elif goal["actions"]:
            outcome = await async_carry_out(self.hass, goal["actions"], f"goal: {goal['title'][:60]}")
            said.append(outcome["said"])
        goal["result"] = " ".join(said)
        self._note("mode", goal["title"], goal["result"])
        await self._say(goal["result"])

    def _wanted(self, now: datetime) -> dict[str, Any] | None:
        """Which goal has the heating now: one with a time to be ready by before the everyday one."""
        for goal in self.goals:
            if goal["kind"] == "ready" and goal.get("started"):
                return goal
        local = dt_util.as_local(now)
        return next((g for g in self.goals if g["kind"] == "comfort"
                     and in_hours(g["start"], g["end"], local.hour * 60 + local.minute)), None)

    def holding(self, heater: str) -> bool:
        """Does a goal have this thermostat now? (The heating schedule waits for it.)"""
        return self.enabled and bool(self.control) and self.control.get("heater") == heater

    async def _heating(self, heater: str, now: datetime) -> None:
        rt = self._rt()
        if self.control and self.control.get("heater") != heater:
            self.control = {}  # another main heating was chosen: the old one is the household's
        goal = self._wanted(now)
        window, holiday = getattr(rt, "window_heat", None), getattr(rt, "holiday", None)
        if (window is not None and window.holding(heater)) or (holiday is not None and holiday.active):
            self.control = {}  # they look after the thermostat themselves; taken up again afterwards
            return
        if goal is None:
            await self._release("the goal is over for now")
            return
        if self._paused:
            if now < dt_util.parse_datetime(self._paused):
                return
            self._paused = None
        st = self.hass.states.get(heater)
        if st is None or st.state in ("unknown", "unavailable"):
            return
        have = self._target(heater)
        if self.control and not self._ours(heater, have, now):
            return
        target = await self._level(goal, heater, now) if goal["kind"] == "comfort" else goal["warm"]
        if target is None or self._target(heater) != have or self._stopped or not self.enabled:
            return
        asked = self.control.get("set_to")
        if asked is not None and abs(asked - target) < 0.1 and have is not None and abs(have - target) <= 0.3:
            await self._reported(goal, target)
            return
        if asked is not None and target > asked and self.control.get("goal") == goal["id"] \
                and now - dt_util.parse_datetime(self.control["at"]) < RAISE_AFTER:
            return
        await self._set(heater, target, goal, now)

    def _ours(self, heater: str, have: float | None, now: datetime) -> bool:
        """Is the thermostat still where it was put? If not: a late report, one that didn't take, or a person."""
        control = self.control
        if have is not None and abs(have - control["set_to"]) <= 0.3:
            control["seen"], control["tries"] = True, 0
            return True
        st = self.hass.states.get(heater)
        if now - dt_util.parse_datetime(control["at"]) < CONFIRM or st is None or st.state in ("unknown", "unavailable"):
            return False  # not reported yet, or not reachable: look again next time
        boost = getattr(getattr(self._rt(), "heating", None), "_boosted", {}).get(heater) or {}
        if boost.get("origin") == "preheat":
            return True  # the morning warm-up raised it, not a person: the goal decides
        before = control.get("before")
        if not control.get("seen") and (have == before or have is not None and before is not None and abs(have - before) <= 0.3):
            if control["tries"] < TRIES:
                return True  # it never took: asked again below
            self._pause(now + timedelta(hours=1), "health", f"{st.name} didn't take {control['set_to']:g}° after {TRIES} tries",
                        "the goal tries again in an hour")
            return False
        heating = getattr(self._rt(), "heat_prog", None)
        hours = (heating.hold_hours(heater) if heating is not None else None) or 3.0
        self._pause(now + timedelta(hours=hours), "heating", f"{st.name} was changed, so the goal leaves it for {hours:g} hours",
                    "someone's own change comes first")
        return False

    def _pause(self, until: datetime, kind: str, text: str, why: str) -> None:
        self.control, self._paused = {}, until.isoformat()
        self._note(kind, text, why)

    async def _level(self, goal: dict[str, Any], heater: str, now: datetime) -> float | None:
        """The setting for a comfort goal now: what was asked for, or less when the day's limit won't stretch."""
        from . import what_if

        limit = self._limit_hours(goal, heater)
        if limit is None:
            # Never silently raise a cost-limited goal to unrestricted warmth.
            return goal["warm"] if goal.get("max_cost") is None else None
        model, here, floor = self._rt().house_model, self._here(heater), self._night()
        zone, spent = model.zone(heater), self.today.get("hours_on", 0.0)
        if here is None:
            return None
        local = dt_util.as_local(now)
        minute = local.hour * 60 + local.minute
        rest = 24 - minute / 60
        level = goal["warm"]
        if spent >= limit:
            level = min(level, floor)
        elif zone is not None:
            outside, _ = await what_if.async_outside(self.hass, model, rest)
            if outside is not None:
                level, _ = affordable(zone, here, outside, goal["warm"], floor,
                                      lambda at: in_hours(goal["start"], goal["end"], (minute + at * 60) % 1440), rest, limit - spent)
        return level

    async def _reported(self, goal: dict[str, Any], target: float) -> None:
        """Only a reported setpoint can count as a reduction, even on a later look."""
        if goal["kind"] != "comfort" or target >= goal["warm"]:
            return
        first = goal.get("lowered") is None
        goal["lowered"] = target if first else min(goal["lowered"], target)
        if first:
            await self._say(f"To stay under {self._limit_words(goal)} today I've set the heating to {target:g}° "
                            f"instead of {goal['warm']:g}°.")

    async def _set(self, heater: str, target: float, goal: dict[str, Any], now: datetime) -> None:
        from .acting import async_carry_out
        from .heating_schedule import heating_actions

        actions, why = heating_actions(self.hass, self.options, {"entity_id": heater, "temperature": target})
        if why:
            self._pause(now + timedelta(hours=1), "health", "A goal couldn't set the heating", why)
            return
        st = self.hass.states.get(heater)
        same = self.control.get("set_to") == target
        was = self.control.get("was") if self.control else {"temperature": self._target(heater), "off": st.state == "off"}
        self.control = {"heater": heater, "goal": goal["id"], "set_to": target, "at": now.isoformat(), "before": self._target(heater),
                        "was": was, "seen": False, "tries": self.control.get("tries", 0) + 1 if same else 1}
        self._save()
        outcome = await async_carry_out(self.hass, actions, f"goal: {goal['title'][:60]}", before_run=lambda: (
            not self._stopped and self.enabled and self.heater()[0] == heater and self.hass.states.get(heater) is st))
        if outcome.get("error"):
            if outcome["error"] in ("never-touch", "not exposed"):
                self.control = {}
            self._note("health", "A goal couldn't set the heating", outcome["said"])
            return
        actual = self._target(heater)
        if actual is None or abs(actual - target) > 0.3:
            self._note("heating", f"I asked the {st.name} for {target:g} degrees, but it hasn't changed yet.", goal["title"])
            return
        self.control["seen"] = True
        self._note("heating", f"{st.name} is set to {actual:g} degrees.", goal["title"])
        await self._reported(goal, target)

    async def _release(self, why: str) -> None:
        """Hand the heating back: to the schedule, or to what it was. Left alone if someone has changed it since."""
        control, self.control = self.control, {}
        if not control:
            return
        from .acting import async_carry_out
        from .heating_schedule import heating_actions

        heater = control["heater"]
        have, st = self._target(heater), self.hass.states.get(heater)
        if st is None or have is None or abs(have - control["set_to"]) > 0.3:
            return
        programmes, was = getattr(self._rt(), "heat_prog", None), control.get("was") or {}
        back = programmes.target_now(heater) if programmes is not None else None
        if back is None:
            back = "off" if was.get("off") else was.get("temperature")
        if back is None or (back != "off" and abs(back - have) < 0.1):
            return
        actions, problem = heating_actions(self.hass, self.options, {"entity_id": heater, "temperature": back})
        if problem:
            self._note("health", f"{st.name} wasn't put back after a goal", problem)
            return
        outcome = await async_carry_out(self.hass, actions, "goal finished", before_run=lambda: (
            self.heater()[0] == heater and self._target(heater) == have))
        actual = self._target(heater)
        confirmed = (getattr(self.hass.states.get(heater), "state", None) == "off" if back == "off"
                     else actual is not None and abs(actual - back) <= 0.3)
        if confirmed and not outcome.get("error"):
            self._note("heating", f"{st.name} back to {back if back == 'off' else f'{back:g}°'}", why)
        else:
            self._note("health", f"Heating restore unconfirmed for {st.name}", why)

    def _close(self, goal: dict[str, Any], how: str) -> None:
        self.goals = [g for g in self.goals if g is not goal]
        self._note("mind", f"Goal finished: {goal['title']}", how)

    # ----- telling --------------------------------------------------------------------------------------------
    def _note(self, kind: str, text: str, why: str) -> None:
        if (rt := self._rt()) is not None:
            rt.timeline.add(kind, text, why)

    async def _say(self, text: str) -> None:
        try:
            await self._rt().speech.async_say(text, "normal", None, source="goals")
        except Exception:  # noqa: BLE001 - it's on the timeline too
            _LOGGER.debug("Couldn't say how a goal went", exc_info=True)

    def progress(self, goal: dict[str, Any]) -> str | None:
        """How it's going, from what was measured."""
        from .energy import money

        if goal["kind"] == "ready":
            by = dt_util.as_local(dt_util.parse_datetime(goal["by"]))
            return goal.get("result") or (f"warming up for {by:%H:%M}" if goal.get("started") else f"for {by:%H:%M}")
        heater, why = self.heater()
        if heater is None:
            return why
        cost, _ = self._rt().house_model.heating_cost_an_hour(heater)

        def used(day: dict[str, Any]) -> str:
            hours = day["hours_on"]
            return f"{hours:.1f} h of heating" + (f", about {money(self.hass, hours * cost)}" if cost else "")

        parts = [f"today {used(self.today)}"] if self.today else []
        if self.today.get("partial"):
            parts.append("today's readings are incomplete")
        if goal["days"]:
            limit = self._limit_hours(goal, heater)
            days = [d for d in goal["days"] if not d.get("partial")]
            if len(days) != len(goal["days"]):
                parts.append("days with incomplete readings left out")
            if days and limit is not None:
                parts.append(f"estimated within the limit on {sum(d['hours_on'] <= limit * 1.02 for d in days)} of {len(days)} days")
            if (cold := [d["coldest"] for d in days if d.get("coldest") is not None]):
                parts.append(f"coldest {min(cold):.1f}°")
        if goal.get("max_cost") is not None and not cost:
            parts.append("the limit can't be kept: what the heating costs is no longer known")
        if goal.get("lowered") is not None:
            parts.append(f"down to {goal['lowered']:g}° today to stay within it")
        if self._paused and dt_util.utcnow() < (until := dt_util.parse_datetime(self._paused)):
            parts.append(f"waiting until {dt_util.as_local(until):%H:%M} after a change by hand")
        return " · ".join(parts) or None

    def listing(self) -> list[dict[str, Any]]:
        return [{"id": g["id"], "title": g["title"], "progress": self.progress(g), "follows": None, "acts": True,
                 "ends": g.get("ends") or g["by"]} for g in self.goals]

    def prompt_line(self) -> str | None:
        if not self.goals:
            return None
        return "Goals you are working at yourself (sentient_house_goal): " + "; ".join(
            g["title"] + (f" ({p})" if (p := self.progress(g)) else "") for g in self.goals) + "."
