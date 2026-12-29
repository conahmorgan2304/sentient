"""Alarms: a time, which days (or once), what to say, and actions — "5:45, weekdays: downstairs lights
on and the kettle on". Optionally more actions the first time someone walks into a room afterwards
("when someone gets to the kitchen, the radio on"). Alarms get through quiet hours: someone set them.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import re
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .items import Items
from .kinds import DAYS
from .presence import area_of, is_presence
from .shortcuts import async_run_actions

_LOGGER = logging.getLogger(__name__)
ROOM_WINDOW = timedelta(minutes=90)
HEATING_OFF = "heating schedules are switched off in Settings"


def due(alarm: dict[str, Any], local: datetime) -> bool:
    if not alarm.get("enabled", True):
        return False
    t = str(alarm.get("time") or "")[:5]
    if t != local.strftime("%H:%M"):
        return False
    rang = dt_util.parse_datetime(alarm.get("last_rang") or "")
    if rang and dt_util.as_local(rang).strftime("%Y-%m-%d %H:%M") == local.strftime("%Y-%m-%d %H:%M"):
        return False
    days = alarm.get("days") or []
    if days:
        return DAYS[local.weekday()] in days
    if alarm.get("date"):
        return str(alarm["date"])[:10] == local.date().isoformat()
    return True  # once, at the next time it comes round


def next_ring(alarm: dict[str, Any], now: datetime) -> datetime | None:
    """When it next goes off (local), for the page and for 'when's my alarm?'."""
    if not alarm.get("enabled", True):
        return None
    try:
        clock = datetime.strptime(str(alarm.get("time") or "")[:5], "%H:%M").time()
    except ValueError:
        return None
    local = dt_util.as_local(now)
    for add in range(0, 370):
        day = (local + timedelta(days=add)).date()
        days = alarm.get("days") or []
        if days and DAYS[day.weekday()] not in days:
            continue
        if not days and alarm.get("date") and str(alarm["date"])[:10] != day.isoformat():
            continue
        wall = datetime.combine(day, clock, local.tzinfo)
        rang = dt_util.parse_datetime(alarm.get("last_rang") or "")
        if rang and dt_util.as_local(rang).replace(tzinfo=None, second=0, microsecond=0) == wall.replace(tzinfo=None):
            continue
        for fold in (0, 1):
            at = wall.replace(fold=fold)
            utc = dt_util.as_utc(at)
            if utc > dt_util.as_utc(now) and dt_util.as_local(utc).replace(tzinfo=None) == wall.replace(tzinfo=None):
                return at
    return None



def exposed_to_voice(hass: HomeAssistant, entity_id: str) -> bool:
    """Exposed to Assist (Settings → Voice assistants → Expose). Unknown counts as no."""
    try:
        from homeassistant.components.homeassistant.exposed_entities import async_should_expose

        return bool(async_should_expose(hass, "conversation", entity_id))
    except (KeyError, ImportError):
        return False


def voice_power_target(hass: HomeAssistant, wanted: str) -> str | None:
    """Resolve one exact schedule target. A similar device must never inherit a future action."""
    from homeassistant.helpers import entity_registry

    from .entity_names import text_aliases

    key = wanted.strip().casefold()
    if not key:
        return None
    if (state := hass.states.get(key)) is not None:
        return state.entity_id
    if re.fullmatch(r"\w+\.\w+", key):
        return None
    registry = entity_registry.async_get(hass)
    matches = []
    for state in hass.states.async_all():
        aliases = text_aliases(hass, registry.async_get(state.entity_id))
        if any(isinstance(name, str) and name.casefold() in (key, key.removeprefix("the "))
               for name in (state.name, *aliases)):
            matches.append(state.entity_id)
            if len(matches) > 1:
                return None
    return matches[0] if matches else None


def voice_actions_problem(hass: HomeAssistant, actions: list[dict[str, Any]]) -> str | None:
    """Why an alarm made by voice can't do these, or None. The same limits as rules (rules.safe_actions), the
    never-touch list, and only entities exposed to voice assistants."""
    from .never import blocked
    from .rules import safe_actions

    if why := safe_actions(actions):
        return why.replace("rules", "alarms made by voice", 1)
    for action in actions:
        target = action.get("target") or {}
        ids = target.get("entity_id") if isinstance(target, dict) else None
        for eid in [ids] if isinstance(ids, str) else list(ids or []):
            st = hass.states.get(eid)
            name = st.name if st else eid
            if blocked(hass, eid):
                return f"{name} is on the never-touch list"
            if not exposed_to_voice(hass, eid):
                return f"{name} isn't exposed to voice assistants (Settings → Voice assistants → Expose)"
    return None


async def voice_control_allowed(hass: HomeAssistant, user_id: str | None, actions: list[dict[str, Any]]) -> bool:
    if user_id is None:
        return True
    from homeassistant.auth.permissions.const import POLICY_CONTROL

    user = await hass.auth.async_get_user(user_id)
    return bool(user and user.is_active and all(
        user.permissions.check_entity(action["target"]["entity_id"], POLICY_CONTROL) for action in actions
    ))


def _day_words(on: str | None) -> str:
    """'today', 'tomorrow' or 'on Wednesday 9 December' (live 7 Dec it read "on 2026-12-08" aloud)."""
    from datetime import date

    try:
        day = date.fromisoformat(str(on))
    except ValueError:
        return f"on {on}"
    today = dt_util.now().date()
    if day == today:
        return "today"
    if (day - today).days == 1:
        return "tomorrow"
    return f"on {day.strftime('%A')} {day.day} {day.strftime('%B')}"


def _number(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _doing(hass: HomeAssistant, action: dict[str, Any]) -> str:
    """'set the heating to 19 degrees', 'switch on the heated blanket', 'switch on the lamp at 35%'."""
    eid = (action.get("target") or {}).get("entity_id")
    st = hass.states.get(eid) if isinstance(eid, str) else None
    service = str(action.get("action") or "").split(".")[-1]
    verb = {"turn_on": "switch on", "turn_off": "switch off", "set_temperature": "set", "set_hvac_mode": "set",
            "select_option": "set", "set_value": "set", "set_percentage": "set", "open_cover": "open",
            "close_cover": "close", "media_pause": "pause", "media_play": "play", "return_to_base": "send back",
            }.get(service, service.replace("_", " "))
    name = (st.name if st else str(eid)).lower()
    data = dict(action.get("data") or {})
    extra = []
    if "temperature" in data:
        extra.append(f"to {_number(data.pop('temperature'))} degrees")
    if "hvac_mode" in data:
        extra.append(f"to {str(data.pop('hvac_mode')).replace('_', ' ')}")
    if "brightness_pct" in data:
        extra.append(f"at {_number(data.pop('brightness_pct'))}%")
    if "percentage" in data:
        extra.append(f"to {_number(data.pop('percentage'))}%")
    if "option" in data:
        extra.append(f"to {data.pop('option')}")
    rest = ", ".join(f"{key.replace('_', ' ')}: {value}" for key, value in data.items())
    text = f"send the {name} back" if verb == "send back" else f"{verb} the {name}"
    return " ".join([text, *extra]) + (f" ({rest})" if rest else "")


def describe_schedule(hass: HomeAssistant, name: str, at: str, days: list[str], on: str | None,
                      actions: list[dict[str, Any]], routine: str | None, silent: bool) -> str:
    """What's read back before an alarm made by voice is saved, as a person would say it.

    Live 7 Dec: "'Heating to 19 degrees': at 07:00 on 2026-12-08, set temperature the Heating (temperature: 19.0),
    and say it out loud." Now: "At 07:00 tomorrow, I'll set the heating to 19 degrees and announce it."
    """
    names = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
             "sat": "Saturday", "sun": "Sunday"}
    if days and len(days) == 7:
        when = "every day"
    elif days == DAYS[:5]:
        when = "on weekdays"
    elif days == DAYS[5:]:
        when = "at weekends"
    elif days:
        listed = [names[d] for d in days if d in names]
        when = "every " + (listed[0] if len(listed) == 1 else ", ".join(listed[:-1]) + " and " + listed[-1])
    else:
        when = _day_words(on) if on else "just once"
    doing = [_doing(hass, action) for action in actions]
    if routine:
        doing.append(f"run the routine '{routine}'")
    if not doing:
        what = "do nothing" if silent else f"say '{name}'"
    else:
        what = (", ".join(doing[:-1]) + " and " + doing[-1]) if len(doing) > 1 else doing[0]
        if not silent:
            what += " and announce it"
    return f"At {spoken_clock(at)} {when}, I'll {what}."


def spoken_clock(at: Any) -> str:
    """'15:00' -> '3 pm', '06:30' -> '6:30 am', '12:00' -> 'midday': how a person in the UK says it (live 14 Dec:
    the read-back said "At 15:00 today")."""
    try:
        hour, minute = (int(part) for part in str(at)[:5].split(":"))
    except ValueError:
        return str(at)[:5]
    if minute == 0 and hour in (0, 12):
        return "midnight" if hour == 0 else "midday"
    clock = str(hour % 12 or 12) + (f":{minute:02d}" if minute else "")
    return f"{clock} {'am' if hour < 12 else 'pm'}"


class Alarms:
    def __init__(self, hass: HomeAssistant, items: Items, runtime: Callable[[], Any]) -> None:
        self.hass = hass
        self.items = items
        self._rt = runtime
        self._room: dict[str, tuple[str, datetime, list]] = {}  # alarm id -> (area, until, actions)
        self._unsubs: list = []
        self._generation = 0

    @callback
    def async_start(self) -> None:
        self._unsubs.append(async_track_time_change(self.hass, self._tick, second=0))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._moved))

    @callback
    def async_stop(self) -> None:
        self._generation += 1
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _tick(self, now: datetime) -> None:
        local = dt_util.as_local(now)
        for alarm in list(self.items.items.values()):
            if due(alarm, local):
                self.hass.async_create_task(self._ring_due(alarm["id"], local, self._generation))

    async def _ring_due(self, item_id: str, local: datetime, generation: int) -> None:
        async with self.items.write_lock:
            alarm = self.items.items.get(item_id)
            if generation != self._generation or alarm is None or not due(alarm, local):
                return
            try:
                if not await self._claim(alarm):
                    return
            except OSError:
                _LOGGER.exception("Alarm %s could not record its dispatch", alarm["name"])
                return
        if generation == self._generation:
            await self.async_ring(alarm, claimed=True)

    async def _claim(self, alarm) -> bool:
        if alarm.get("heating"):
            from .heating_schedule import enabled

            if not enabled(self._rt().options):
                return False
        changes = {"last_rang": dt_util.utcnow().isoformat()}
        if not alarm.get("days"):
            changes["enabled"] = False
        if alarm.get("made_by") == "voice" and alarm.get("actions"):
            await self.items.async_commit(lambda: self.items.update(alarm["id"], **changes))
        else:
            self.items.update(alarm["id"], **changes)
        return True

    def _checked(self, alarm: dict[str, Any]) -> list[dict[str, Any]]:
        """The actions to run. Only alarms saved on the Alarms page by an admin run exactly as set; everything else —
        made by voice, or saved by a version before 0.88 that didn't record who made it — is checked again when it
        goes off (allowed actions, the never-touch list, exposed to voice assistants)."""
        actions = alarm.get("actions") or []
        if alarm.get("made_by") == "page":
            return actions
        device = [x for x in actions if x.get("action") != "sentient.run_routine"]
        if why := voice_actions_problem(self.hass, device):
            _LOGGER.warning("Alarm %s: not run — %s", alarm["name"], why)
            if (rt := self._rt()) is not None:
                if not alarm.get("made_by"):  # saved before 0.88: it may have been made on the page
                    why += " — if you made it on the Alarms page, open it there and save it once to keep it as it is"
                rt.timeline.add("health", f"Didn't run: {alarm['name']}", why)
            return [x for x in actions if x.get("action") == "sentient.run_routine"]
        return actions

    async def _ring_heating(self, alarm: dict[str, Any]) -> dict[str, Any]:
        """A heating schedule: its actions are rebuilt from the spec and only run while the feature is on."""
        from .heating_schedule import describe, enabled, heating_actions

        rt = self._rt()
        if not enabled(rt.options):
            return {"skipped": HEATING_OFF}
        actions, why = heating_actions(self.hass, rt.options, alarm.get("heating"))
        if why:
            _LOGGER.warning("Heating schedule %s: not run — %s", alarm["name"], why)
            rt.timeline.add("health", f"Didn't run: {alarm['name']}", why)
            return {"skipped": why}
        try:
            await async_run_actions(self.hass, actions, f"heating: {alarm['name']}")
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Heating schedule %s failed: %s", alarm["name"], err)
            rt.timeline.add("health", f"Heating schedule didn't run: {alarm['name']}", str(err)[:200])
            return {"skipped": "failed"}
        rt.timeline.add("heating", f"Schedule: {describe(self.hass, alarm['heating'])}", alarm["name"], feature="heating")
        return {"ran": alarm["name"]}

    async def async_ring(self, alarm: dict[str, Any], *, claimed: bool = False) -> dict[str, Any]:
        if not claimed:
            async with self.items.write_lock:
                if not await self._claim(alarm):
                    return {"skipped": HEATING_OFF}
        if alarm.get("heating"):
            return await self._ring_heating(alarm)
        rt = self._rt()
        local = dt_util.now()
        if alarm.get("silent"):
            rt.timeline.add("mode", alarm["name"], "schedule")
            try:
                await self._run_actions(alarm)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Alarm %s: actions failed: %s", alarm["name"], err)
            return {"spoken": False, "reason": "silent"}
        message = (alarm.get("message") or "").strip()
        if "{tomorrow:" in message or "{today:" in message:
            message = await self._fill_calendar(message, local)
            if not message:
                rt.timeline.add("noticed", f"Alarm skipped: {alarm['name']}", "nothing on the calendar")
                return {"skipped": "nothing on the calendar"}
        if not message:
            # Written in English like Sentient's other fixed sentences: the speech and phone paths put it in the house's
            # language through frontend/i18n/house/<language>.json ("It's {a}. {b}." — phrases.ALARM_TIME). Keep the two in step.
            message = f"It's {local:%-I:%M}. {alarm['name']}." + (f" {alarm['description']}." if alarm.get("description") else "")
        speakers = [s for s in alarm.get("speakers") or [] if self.hass.states.get(s)] or None
        rt.timeline.add("watch", f"Alarm: {alarm['name']}", alarm.get("description") or None)
        if alarm.get("room_area") and alarm.get("room_actions"):
            self._room[alarm["id"]] = (alarm["room_area"], dt_util.utcnow() + ROOM_WINDOW, alarm["room_actions"])
        result = await rt.speech.async_say(message, "urgent", speakers, source=f"alarm:{alarm['name']}")
        try:
            await self._run_actions(alarm)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Alarm %s: actions failed: %s", alarm["name"], err)
        return result.as_dict()

    async def _run_actions(self, alarm):
        actions = self._checked(alarm)
        user_id = alarm.get("voice_user_id") if alarm.get("made_by") == "voice" else None
        devices = [action for action in actions if action.get("action") != "sentient.run_routine"]
        if not await voice_control_allowed(self.hass, user_id, devices):
            self._rt().timeline.add("health", f"Didn't run: {alarm['name']}", "Entity control permission changed")
            return
        await async_run_actions(self.hass, actions, f"alarm: {alarm['name']}",
                                context=Context(user_id=user_id) if user_id else None)

    async def _fill_calendar(self, message: str, local: datetime) -> str:
        """{tomorrow:calendar.x} / {today:calendar.x} -> what's on it ("Recycling"); '' if nothing."""
        from .calendar_window import local_midnight, window_events

        out = message
        for when, cal in re.findall(r"\{(today|tomorrow):([a-z0-9_.]+)\}", message):
            offset = when == "tomorrow"
            start, end = local_midnight(local, offset), local_midnight(local, offset + 1)
            try:
                resp = await self.hass.services.async_call(
                    "calendar", "get_events",
                    {"entity_id": cal, "start_date_time": start.isoformat(), "end_date_time": end.isoformat()},
                    blocking=True, return_response=True,
                )
                valid = window_events((resp or {}).get(cal, {}).get("events", []), start, end)
                events = [e["summary"] for e in valid if e.get("summary")]
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Alarm couldn't read %s: %s", cal, err)
                events = []
            if not events:
                return ""
            out = out.replace("{" + f"{when}:{cal}" + "}", " and ".join(e for e in events if e))
        return out

    @callback
    def _moved(self, event: Event) -> None:
        if not self._room:
            return
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if new is None or new.state != "on" or (old is not None and old.state == "on") or not is_presence(self.hass, new):
            return
        area = area_of(self.hass, new.entity_id)
        now = dt_util.utcnow()
        for alarm_id, (want, until, actions) in list(self._room.items()):
            if now > until:
                self._room.pop(alarm_id, None)
            elif area == want:
                self._room.pop(alarm_id, None)
                name = (self.items.items.get(alarm_id) or {}).get("name", "alarm")
                self.hass.async_create_task(async_run_actions(self.hass, actions, f"{name} (room)"))

    # ----- by voice ------------------------------------------------------------------------
    def set(self, name: str, at: str, days: list[str] | None = None, on: str | None = None,
            description: str = "", routine: str | None = None, silent: bool = False,
            actions: list[dict[str, Any]] | None = None, made_by: str = "",
            voice_user_id: str | None = None, item_id: str | None = None) -> dict[str, Any]:
        """An alarm (said at a time) — or, silent, an automated routine (just done at a time)."""
        actions = list(actions or []) + ([{"action": "sentient.run_routine", "data": {"name": routine}}] if routine else [])
        item = {"name": name, "time": at if len(at) > 5 else f"{at}:00", "days": days or [], "date": on,
                "description": description, "actions": actions, "enabled": True, "silent": silent, "made_by": made_by,
                "voice_user_id": voice_user_id, "last_rang": None}
        existing = self.items.items.get(item_id) if item_id else next(
            (row for row in self.items.items.values() if row["name"].casefold() == name.strip().casefold()), None)
        if existing:
            item["id"] = existing["id"]
        return self.items.upsert(item)

    def listing(self) -> list[dict[str, Any]]:
        now = dt_util.utcnow()
        out = []
        for a in self.items.items.values():
            nxt = next_ring(a, now)
            out.append({"id": a["id"], "name": a["name"], "time": str(a.get("time"))[:5], "days": a.get("days") or [],
                        "description": a.get("description") or "", "on": a.get("enabled", True), "silent": bool(a.get("silent")),
                        "next": nxt.isoformat() if nxt else None})
        return sorted(out, key=lambda x: x["next"] or "9")
