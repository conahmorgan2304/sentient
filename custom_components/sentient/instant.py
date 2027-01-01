"""Instant answers: everyday questions answered straight from the house, before any AI. No AI, nothing stored.

A cheap model still takes two or three seconds a turn. Plenty of what's asked needs no thinking at all:

* "What time is it?" — the clock;
* "What's the temperature outside?" / "How cold is it outside?" — the weather the house already uses;
* "What's the weather like tomorrow?" / "Will it rain today?" — the same weather's daily forecast;
* "What did you say?" — its own last words here;
* "Is the kitchen light on?" / "Is the back door open?" — one device, named exactly or by its alias, optionally in a named room, that voice may use;
* "How warm is it in the bedroom?" — the room's own temperature sensor (or its thermostat's reading);
* "When's my next alarm?", "Did anyone come round?", "Is the house locked up?" — Sentient's own records;
* "What's on my calendar this week?" / "Have I got anything on tomorrow?" — the calendars shared with the voice.

Only questions, never anything that could be a command; only a single device that clearly matches, never a guess
between several; only entities exposed to voice assistants. Anything else, or any doubt, goes to the AI as before.
The question and answer are added to the conversation, so a follow-up ("turn it off") still knows what "it" is.
Guests get the clock, the weather and device states, not the household's alarms, calendar or visitors.
Off: every question goes to the AI.
"""

from __future__ import annotations

import re
import math
from collections.abc import Callable
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.util import dt as dt_util

from .temperature import ha_unit

CONF_INSTANT = "instant_answers"

WEATHER = re.compile(r"^\s*(?:what(?:['’]s| is) the weather(?: like)?|how is the weather)(?: (?:outside|now|right now))?\s*\??\s*$", re.I)
POLISH_WEATHER = re.compile(r"(?:jaka jest (?:teraz )?(?:pogoda|temperatura)(?: na zewnątrz)?|ile (?:jest )?stopni na zewnątrz)[? .]*", re.I)
POLISH_TIME = re.compile(r"(?:która (?:jest )?godzina|jaka jest godzina)[? .]*", re.I)
POLISH_DATE = re.compile(r"(?:jaka (?:jest )?(?:dzisiaj |dziś )?data|który (?:jest )?(?:dziś |dzisiaj )?dzień)[? .]*", re.I)
DATE = re.compile(r"^(?:what(?:[’']s| is) (?:today[’']s|the) date|what (?:date|day) is it(?: today)?)[?]?$", re.I)
TIME = re.compile(r"^\s*(?:what(?:'s| is) the time|what time is it)(?: (?:now|please|right now))?\s*\??\s*$", re.I)
OUTSIDE = re.compile(r"^\s*(?:what(?:'s| is) the (?:temperature|temp)|how (?:cold|warm|hot) is it)(?: like)? outside"
                     r"(?: (?:now|today|right now))?\s*\??\s*$", re.I)
STATE = re.compile(r"^\s*(?:is|are) (?:the )?(?P<name>[\w' -]{2,40}?) (?:still |currently )?(?P<want>on|off|open|closed|shut|"
                   r"locked|unlocked)(?: (?:now|right now|at the moment))?\s*[?.!]?\s*$", re.I)
# Both read as a state question about a "device" called "anything" or "alarm", so they are matched first (31 Dec, live).
ANYTHING_OPEN = re.compile(r"^(?:is|are) (?:there )?(?:anything|any (?:doors? or windows?|windows? or doors?|doors?|windows?))"
                           r"(?: left)? open(?: (?:now|right now|at the moment))?[?.!]?$", re.I)
# "my alarm" may be the wake-up alarm, and so may "set": neither is matched
HOUSE_ALARM = re.compile(r"^is (?:the )?(?:(?:house|burglar|security) )?alarm (?P<want>on|off|armed|disarmed)"
                         r"(?: (?:now|right now|at the moment))?[?.!]?$", re.I)


def _house_alarm(hass: HomeAssistant, want: str, readable: Callable[[str], bool]) -> str | None:
    panels = [st for st in hass.states.async_all("alarm_control_panel") if readable(st.entity_id)]
    if len(panels) != 1:
        return None  # none, or several that might each be meant
    state = panels[0].state
    if state in ("triggered", "pending", "arming", "disarming"):
        return f"The alarm is {state}."
    armed = state.startswith("armed_")
    if not armed and state != "disarmed":
        return "I can't tell: the alarm isn't reporting right now."
    now = f"set ({state.removeprefix('armed_').replace('_', ' ')})" if armed else "off"
    return f"{'Yes' if armed == (want in ('on', 'armed')) else 'No'}, the alarm is {now}."


# This is a request for one recorded state, not a choice of device or action.
# Only the two complementary aperture or bolt states form a valid pair.
CONTACT_CHOICE = re.compile(
    r"^(?:is|are) (?:the )?(?P<name>[\w' -]{2,40}?) (?:currently )?"
    r"(?P<want>open|closed|shut|locked|unlocked) or (?P<other>open|closed|shut|locked|unlocked)"
    r"(?: (?:now|right now|at the moment))?[?.!]?$", re.I,
)


def contact_choice(text: str):
    match = CONTACT_CHOICE.fullmatch(text)
    if match and {match["want"].casefold(), match["other"].casefold()} in (
        {"open", "closed"}, {"open", "shut"}, {"locked", "unlocked"},
    ):
        return match
    return None


ROOM_TEMP = re.compile(r"^\s*(?:what(?:'s| is) the (?:temperature|temp) in (?:the )?(?P<a>[\w' -]{2,30}?)|how (?:warm|cold|hot) "
                       r"is (?:it in )?(?:the )?(?P<b>[\w' -]{2,30}?))(?: (?:now|right now))?\s*\??\s*$", re.I)
CALENDAR = re.compile(r"^\s*(?:(?P<past>what was on)|what(?:['’]s| is) on|(?:have|has) (?:i|we) got anything(?: on)?|do (?:i|we) have anything(?: on)?|"
                      r"is there anything on)(?: (?:my|the|our) (?:calendar|diary))?"
                      r"(?: (?P<when>today|earlier today|so far today|(?:for )?(?:the )?rest of today|tomorrow|this week))?"
                      r"(?: on (?:my|the|our) (?:calendar|diary))?\s*\??\s*$", re.I)
_EVENT_SUBJECT = r"(?:the |my |our )?(?P<subject>(?:[\w'-]+ ){0,5}(?:delivery|appointment|meeting|event))"
SCHEDULED_EVENT = re.compile(
    r"^(?:(?:when is|what date is) " + _EVENT_SUBJECT
    + r"|(?P<challenge>why did you say) (?P<earlier>.+?) (?:was|is) (?:today|tomorrow))\??$", re.I
)

ON = {"on", "open", "unlocked", "playing", "home", "heat", "cool", "heat_cool", "auto"}
OPENISH = {"open": "open", "closed": "closed", "shut": "closed", "locked": "locked", "unlocked": "unlocked"}


def _exposed(hass: HomeAssistant, entity_id: str) -> bool:
    from .llm_api import _exposed as exposed

    return exposed(hass, entity_id)


def _say_state(st, want: str, language: str | None = None) -> str | None:
    from .phrases import label

    domain = st.domain
    state = str(st.state)
    if state in ("unavailable", "unknown"):
        if language:
            return f"{st.name}: {label(state, language)}."
        return f"I can't tell: the {st.name} isn't reporting right now."
    if domain == "lock":
        if want not in ("locked", "unlocked"):
            return None
        now = "locked" if state == "locked" else "unlocked" if state == "unlocked" else None
    elif domain in ("binary_sensor", "cover") and want in OPENISH:
        if domain == "binary_sensor" and st.attributes.get("device_class") not in (
                "door", "window", "garage_door", "opening", "lock"):
            return None
        if state not in ("on", "off", "open", "closed"):
            return None  # moving or unknown position is not a confirmed open/closed state
        is_open = state in ("on", "open")
        if st.attributes.get("device_class") == "lock" and domain == "binary_sensor":
            if want not in ("locked", "unlocked"):
                return None
            now = "unlocked" if is_open else "locked"
        else:
            if want in ("locked", "unlocked"):
                return None
            now = "open" if is_open else "closed"
    elif domain in ("light", "switch", "fan", "input_boolean", "media_player", "climate", "vacuum"):
        if want not in ("on", "off"):
            return None
        if state in ON or (domain == "vacuum" and state == "cleaning"):
            now = "on"
        elif state == "off":
            now = "off"
        else:
            return None  # idle, paused, docked and custom states are not necessarily off
    else:
        return None
    if now is None:
        return None
    wanted = OPENISH.get(want, want)
    yes = now == wanted
    if language:
        return f"{label('Yes' if yes else 'No', language)}. {st.name}: {label(now, language)}."
    return f"{'Yes' if yes else 'No'}, the {st.name} is {now}."


POWER_DOMAINS = ("light", "switch", "fan", "input_boolean", "media_player", "climate", "vacuum")
# These cannot establish an on/off answer, but a coincident name is still
# ambiguous. Keep them in candidate resolution, not in the answer domain.
_STATE_CANDIDATE_DOMAINS = (*POWER_DOMAINS, "binary_sensor", "cover", "lock")
_GENERIC_POWER_NAMES = {name: name for name in ("light", "switch", "fan", "vacuum")}
_POWER_NAME_IN_ROOM = re.compile(r"(?P<name>.+?) in (?:the )?(?P<room>.+)")
_POWER_AFTER_ROOM = re.compile(
    r"^\s*is (?:the )?(?P<name>[\w' -]{2,40}?) (?:still |currently )?(?P<want>on|off)"
    r" in (?:the )?(?P<room>[\w' -]{2,40}?)(?: (?:now|right now|at the moment))?\s*[?.!]?\s*$", re.I,
)
_UNSCOPED_NAMES = {"it", "this", "that", "them", "those", "all", "everything"}


def _one_entity(hass: HomeAssistant, rt: Any, name: str, room: str | None = None) -> Any | None:
    """Resolve one exact state query, including a registered alias or explicitly named room.

    No fuzzy matching, no inference from the satellite's room, and no selection
    between several devices. Restrict state scans to applicable domains.
    """
    from homeassistant.helpers import device_registry, entity_registry, floor_registry

    from .entity_names import text_aliases
    from .evidence import sensitive_reading
    from .presence import area_of
    from .room_heating_history import _named_area, _private_area
    from .voice_locale import clean

    def key(value: str) -> str:
        return clean(value).removeprefix("the ")

    wanted = key(name)
    if room is None and (qualified := _POWER_NAME_IN_ROOM.fullmatch(wanted)):
        wanted, room = qualified["name"], qualified["room"]
    if wanted in _UNSCOPED_NAMES:
        return None
    area = _named_area(hass, key(room)) if room else None
    if room and area is None:
        return None

    if area is None and any(wanted == key(label) for item in (
            *ar.async_get(hass).async_list_areas(), *floor_registry.async_get(hass).async_list_floors())
            for label in (item.name, *item.aliases)):
        return None  # an area/floor name is not proof of a single device

    registry = entity_registry.async_get(hass)
    room_names = {key(label) for label in (area.name, *area.aliases)} if area else set()

    def matches(entity: str, domain: str, labels: list) -> bool:
        if area is not None and area_of(hass, entity) != area.id:
            return False
        names = {key(label) for label in labels if isinstance(label, str)}
        if area is not None:
            # Both "Kitchen lamp" and "Lamp" may be the registered name.
            names |= {label.removeprefix(prefix + " ") for label in names for prefix in room_names
                      if label.startswith(prefix + " ")}
            # A room's generic "light" means one light, not an arbitrary
            # member or group in a room containing several lights.
            if wanted in _GENERIC_POWER_NAMES and domain == _GENERIC_POWER_NAMES[wanted]:
                return True
        return wanted in names

    found = []
    states = hass.states.async_all(_STATE_CANDIDATE_DOMAINS)
    present = {st.entity_id for st in states}
    for st in states:
        if area is not None and area_of(hass, st.entity_id) != area.id:
            continue
        entry = registry.async_get(st.entity_id)
        labels = [st.name, st.entity_id.split(".", 1)[1].replace("_", " "), *text_aliases(hass, entry)]
        if matches(st.entity_id, st.domain, labels):
            found.append((st, entry, labels))
    if len(found) != 1:
        return None
    # A second registered candidate with no current state is still a
    # collision. Do not select a different device just because it is online.
    for entry in registry.entities.values():
        if entry.domain not in _STATE_CANDIDATE_DOMAINS or entry.entity_id in present:
            continue
        labels = [entry.name, entry.original_name, entry.entity_id.split(".", 1)[1].replace("_", " "),
                  *text_aliases(hass, entry)]
        if matches(entry.entity_id, entry.domain, labels):
            return None

    st, entry, labels = found[0]
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    if (st.domain not in POWER_DOMAINS or not _exposed(hass, st.entity_id)
            or entry is not None and (entry.disabled_by or entry.hidden_by)
            or _private_area(rt, area_of(hass, st.entity_id))
            or device is not None and _private_area(rt, device.area_id)
            or any(sensitive_reading(key(label)) for label in labels if isinstance(label, str))
            or any(st.attributes.get(attr) for attr in ("assumed_state", "restored", "entity_id", "group_members", "is_group"))):
        return None
    return st


def _room_temperature(hass: HomeAssistant, rt: Any, room: str, readable: Callable[[str], bool]) -> str | None:
    """The same explicit or unique fresh room source as current comfort facts."""
    from . import household_facts as facts, room_heating_history as heating
    from .temperature import display_unit
    from .voice_locale import clean

    name = clean(room).removeprefix("the ")
    area = heating._named_area(hass, name)
    unavailable = "I don't have a recent usable temperature reading for that room."
    if area is None:
        # A known but ambiguous area must not be handed over for guessing.
        # Unrecognised names (including a floor rather than a room) stay on
        # the existing clarification route.
        known = any(name in {clean(label).removeprefix("the ") for label in (item.name, *item.aliases)}
                    for item in ar.async_get(hass).async_list_areas())
        return unavailable if known else None
    unit = display_unit(hass, getattr(rt, "options", {}) or {})
    value = facts._temperature_now(hass, rt, area, readable, dt_util.utcnow(), unit, max_age=heating.WARMING_STALE)
    if value is None:
        return unavailable
    return f"It's {round(value, 1):g}{unit} in the {area.name}."


def _outside(hass: HomeAssistant, options: dict[str, Any], readable: Callable[[str], bool]) -> str | None:
    weather_id = options.get("briefing_weather")
    weather = hass.states.get(weather_id) if weather_id else next(
        (w for w in hass.states.async_all("weather") if w.attributes.get("temperature") is not None), None)
    if (weather is None or not readable(weather.entity_id) or weather.state in ("unknown", "unavailable")
            or weather.attributes.get("temperature") is None):
        return None
    unit = weather.attributes.get("temperature_unit") or ha_unit(hass)
    sky = str(weather.state).replace("partlycloudy", "partly cloudy").replace("-", " ")
    value = float(weather.attributes["temperature"])
    return f"It's {value:g}{unit} outside and {sky}." if math.isfinite(value) else None


async def _calendar(hass: HomeAssistant, when: str, readable: Callable[[str], bool]) -> str | None:
    """What's on today, tomorrow or this week, from the calendars shared with the voice."""
    from .llm_api import _voice_calendars
    from .skills import async_calendar_events

    calendars = [entity_id for entity_id in _voice_calendars(hass) if readable(entity_id)]
    if not calendars:
        return None
    windows = {"today": "today", "earlier today": "earlier_today", "so far today": "earlier_today"}
    days = 2 if when == "tomorrow" else 7 if when == "this week" else 1
    if when == "tomorrow":
        found = await async_calendar_events(hass, calendars, days, start_day=1)
    else:
        found = await async_calendar_events(hass, calendars, days, window=windows.get(when, "upcoming"))
    if "error" in found:
        return None
    from .calendar_window import INCOMPLETE_CALENDARS

    events = found.get("events") or []
    incomplete = found.get("coverage") in {"partial", "unavailable"}
    label = "for the rest of today" if when == "the rest of today" else when
    if not events:
        return INCOMPLETE_CALENDARS if incomplete else f"There's nothing on your calendar {label}."
    said = [f"{e.get('what') or 'something'}, {e.get('when')}" for e in events[:4]]
    more = f", and {len(events) - 4} more" if len(events) > 4 else ""
    return f"On your calendar {label}: " + "; ".join(said) + more + "." + (f" {INCOMPLETE_CALENDARS}" if incomplete else "")


async def _scheduled_event(hass: HomeAssistant, match: re.Match, readable: Callable[[str], bool]) -> str | None:
    """Match a named event in the exposed calendar, independently of earlier speech."""
    from .llm_api import _voice_calendars
    from .memory import _words
    from .skills import async_calendar_events

    target = match["subject"] or match["earlier"]
    terms = _words(target)
    if not terms or not terms.intersection({"delivery", "appointment", "meeting", "event"}):
        return None
    calendars = [entity_id for entity_id in _voice_calendars(hass) if readable(entity_id)]
    if not calendars:
        return None
    found = await async_calendar_events(hass, calendars, 31)
    if "error" in found:
        return "I couldn't verify the date on the calendar."
    matches = [event for event in found["events"] if terms <= _words(str(event.get("what") or ""))]
    from .calendar_window import INCOMPLETE_CALENDARS

    incomplete = found.get("coverage") in {"partial", "unavailable"}
    if not matches:
        return INCOMPLETE_CALENDARS if incomplete else "I couldn't verify that event on the shared calendars for the next 31 days."
    listed = [f"{event['what']}, {event['when']}" for event in matches[:4]]
    remainder = f", and {len(matches) - 4} more" if len(matches) > 4 else ""
    return "The current calendar shows " + "; ".join(listed) + remainder + "." + (f" {INCOMPLETE_CALENDARS}" if incomplete else "")


LOCK = re.compile(r"^(?:(?:can|could|would|will) you |please |hey \w+,? )*(?P<verb>lock|unlock)(?: up)? (?P<what>(?:the |my |our )?[\w' -]{2,40}?)(?: for me| please| now)?[?.!]*$",
                  re.I)


def _no_lock_reply(hass: HomeAssistant, what: str, guest: bool, readable: Callable[[str], bool]) -> str | None:
    """'Lock the front door' in a house with no smart lock the voice may use: the plain truth, every time.

    23 Nov: the voice kept saying "this house doesn't have locks on the doors", which isn't true — they're ordinary
    locks, just not connected. A fixed reply can't get that wrong."""
    if any(_exposed(hass, st.entity_id) for st in hass.states.async_all("lock")):
        return None  # there is a smart lock: the AI and its tools handle it
    reply = "There's no smart lock I can use, so that one needs doing by hand."
    if guest:
        return reply
    wanted = " ".join(what.casefold().removeprefix("the ").removeprefix("my ").removeprefix("our ").split())
    doors = [st for st in hass.states.async_all("binary_sensor")
             if st.attributes.get("device_class") in ("door", "garage_door", "opening")
             and readable(st.entity_id) and _exposed(hass, st.entity_id)]
    match = [st for st in doors if wanted and wanted in " ".join((st.name or "").casefold().split())]
    if len(match) != 1 or match[0].state not in ("on", "off"):
        return reply
    door = match[0]
    state = "shut" if door.state == "off" else "open"
    return f"There's no smart lock I can use, so that one needs doing by hand — the {door.name} is {state}."


# ----- household families (Friday plan, step 6 stage A): read-only, each answers only when it knows ---------------
BINS = re.compile(r"^\s*(?:(?:which|what) bins? (?:is |are |goes |go |gets |get )?(?:out|going out|put out|collected|"
                  r"being collected|emptied|being emptied|due)? ?tomorrow|is (?:it|tomorrow) (?:a )?bin day(?: tomorrow)?|"
                  r"(?:what|which) bins? (?:is it|are they) tomorrow)\s*[?.!]*\s*$", re.I)
LIST = re.compile(r"^\s*what(?:['’]s| is) on (?:the |my |our )?(?:(?P<name>[\w' -]{1,30}?) )?list\s*[?.!]*\s*$", re.I)
APPLIANCE = re.compile(r"^\s*(?:has|is) (?:the )?(?P<name>[\w' -]{2,30}?) (?:finished|done|still (?:on|going|running)|"
                       r"running|on)(?: yet)?\s*[?.!]*\s*$", re.I)
# Live 7 Dec: "when did the kettle finish?" went to the AI, which said "ten past six" (it was 18:40).
APPLIANCE_WHEN = re.compile(r"^\s*when (?:did|has) (?:the )?(?P<name>[\w' -]{2,30}?) (?:last )?(?:finish|finished|stop|"
                            r"stopped|end|ended|get done)(?: last)?\s*[?.!]*\s*$", re.I)
# Future completion estimates are intentionally different from recorded finish times.
APPLIANCE_ETA = re.compile(
    r"^\s*(?:(?:when|what time) will (?:the )?(?P<when>[\w' -]{2,48}?) (?:finish|end|be (?:done|finished))"
    r"|how long (?:until|till) (?:the )?(?P<until>[\w' -]{2,48}?) (?:finishes|ends|is (?:done|finished))"
    r"|how (?:long|much time) (?:has|does) (?:the )?(?P<left>[\w' -]{2,48}?) (?:got|have) left"
    r"|how much longer will (?:the )?(?P<longer>[\w' -]{2,48}?) take)\s*[?.!]*\s*$", re.I)
_ETA_BAD_NAME = re.compile(r"\b(?:and|or|not|never|if|when|after|before|tomorrow|yesterday|next|then|all|every)\b")
_ETA_GENERIC = {"it", "this", "that", "this one", "that one", "they", "them", "appliance", "machine"}
_ETA_UNKNOWN = "I don't have a reliable completion estimate for that appliance."
_ETA_REPLY = "Based on {a} comparable verified runs, I estimate about {b} left, finishing {c}."
WATCHING = re.compile(r"^\s*what (?:are you|is sentient|things are you) (?:keeping an eye on|watching(?: out)?(?: for)?|"
                      r"monitoring|looking out for)(?: (?:right )?now| at the moment)?\s*[?.!]*\s*$", re.I)
LIST_LIMIT = 10


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


async def _bins(hass: HomeAssistant, rt: Any, context: Context | None, readable: Callable[[str], bool]) -> str | None:
    from .calendar_window import INCOMPLETE_CALENDARS
    from .llm_api import _entity_read_permission, _voice_calendars
    from .request_evidence import privacy_stamp

    bins = getattr(rt, "bins", None)
    configured = list(dict.fromkeys(bins.calendars())) if bins is not None else []
    if not configured:
        return None  # no bin calendar: nothing definite to say
    options, stamp = rt.options, privacy_stamp(rt)

    def shared(cal, permission, exposed):
        return (cal in exposed and permission(cal) and (state := hass.states.get(cal)) is not None
                and state.state not in ("unknown", "unavailable"))

    exposed = set(_voice_calendars(hass))
    allowed = [cal for cal in configured if shared(cal, readable, exposed)]
    if not allowed or getattr(getattr(rt, "speech", None), "guest_mode", False):
        return INCOMPLETE_CALENDARS
    what, complete = await bins.async_voice_collection_tomorrow(allowed, context)
    # Recheck privacy and current permissions/exposure after awaiting HA. Do
    # not repeat evidence that may have become private during this lookup.
    current_readable = await _entity_read_permission(hass, context)
    current_exposed = set(_voice_calendars(hass))
    if (rt.options is not options or privacy_stamp(rt) != stamp
            or getattr(getattr(rt, "speech", None), "guest_mode", False)
            or list(dict.fromkeys(bins.calendars())) != configured
            or any(not shared(cal, current_readable, current_exposed) for cal in allowed)):
        return INCOMPLETE_CALENDARS
    complete = complete and len(allowed) == len(configured)
    if what:
        return f"Tomorrow's collection is {what}." + (f" {INCOMPLETE_CALENDARS}" if not complete else "")
    return "There's no bin collection on the calendar for tomorrow." if complete else INCOMPLETE_CALENDARS


async def _list(hass: HomeAssistant, name: str | None, context: Context | None,
                readable: Callable[[str], bool]) -> str | None:
    from .lists import _items, pick_list

    chosen, _choices = pick_list(hass, (name or "").strip() or None, allowed=readable)
    if chosen is None:
        return None  # several lists, or none by that name: the AI can ask which
    items = [i["summary"] for i in await _items(hass, chosen.entity_id, context) if i.get("status") == "needs_action"]
    title = chosen.name if chosen.name.casefold().endswith("list") else f"{chosen.name} list"
    if not items:
        return f"The {title} is empty."
    shown = items[:LIST_LIMIT]
    more = f", and {len(items) - LIST_LIMIT} more" if len(items) > LIST_LIMIT else ""
    return f"The {title} has {_and(shown)}{more}."


def _said_when(item: dict[str, Any]) -> str:
    """'at 17:13 today', 'at 07:40 yesterday' or 'on Friday at 21:05': how a person says it (live 7 Dec it read
    "It last finished Mon 17:13" aloud)."""
    from homeassistant.util import dt as dt_util

    ended = dt_util.parse_datetime(str(item.get("last_finished_at") or ""))
    if ended is None:
        return str(item["last_finished"])
    local, today = dt_util.as_local(ended), dt_util.now().date()
    clock = local.strftime("%H:%M")
    if local.date() == today:
        return f"at {clock} today"
    if (today - local.date()).days == 1:
        return f"at {clock} yesterday"
    if (today - local.date()).days >= 7:
        return f"on {local.day} {local:%B} at {clock}"
    return f"on {local.strftime('%A')} at {clock}"


def _appliance(hass: HomeAssistant, rt: Any, name: str, readable: Callable[[str], bool], *, when: bool = False, estimate: bool = False,
               evidence: dict[str, bool] | None = None) -> str | None:
    from homeassistant.helpers import device_registry, entity_registry
    from .entity_names import text_aliases
    from .evidence import sensitive_reading
    from .presence import area_of
    from .room_heating_history import _private_area
    from .door_history import WRAPPERS
    from .voice_locale import clean

    appliances = getattr(rt, "appliances", None)
    if appliances is None:
        return None
    registry = entity_registry.async_get(hass)
    wanted = clean(name).removeprefix("the ")
    found = []
    for item in (appliances.voice_targets() if estimate else appliances.listing()):
        entity = item["entity_id"]
        entry = registry.async_get(entity)
        labels = [item["name"], getattr(entry, "name", None), getattr(entry, "original_name", None),
                  entity, *text_aliases(hass, entry)]
        names = {clean(label).removeprefix("the ") for label in labels if isinstance(label, str)}
        if wanted and (wanted in names if estimate else any(f" {wanted} " in f" {label} " for label in names)):
            found.append((item, entry))
    if not found:
        return None  # unknown appliance name retains the existing clarification route
    refusal = "I can't identify one authorised appliance for that request."
    if len(found) != 1:
        return refusal  # ambiguity is resolved before access filtering
    item, entry = found[0]
    entity = item["entity_id"]
    state = hass.states.get(entity)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    labels = (item["name"], entity, getattr(entry, "name", None), getattr(entry, "original_name", None),
              getattr(device, "name", None), getattr(device, "name_by_user", None), *text_aliases(hass, entry))
    if (entry is None or entry.disabled_by or entry.hidden_by or entry.platform in WRAPPERS
            or not readable(entity) or not _exposed(hass, entity) or _private_area(rt, area_of(hass, entity))
            or device and _private_area(rt, device.area_id)
            or state is not None and any(state.attributes.get(k) for k in ("entity_id", "group_members", "is_group"))
            or any(sensitive_reading(clean(label)) for label in labels if isinstance(label, str))):
        return refusal
    if estimate:
        from math import ceil

        forecast = appliances.voice_completion_estimate(entity)
        if forecast is None:
            return _ETA_UNKNOWN
        finished = dt_util.as_local(forecast["finish_at"])
        today = dt_util.now().date()
        if finished.date() == today:
            day = "today"
        elif (finished.date() - today).days == 1:
            day = "tomorrow"
        else:
            day = finished.strftime("on %d %B")
        clock = f"at {finished:%H:%M} {day}"
        minutes = ceil(forecast["remaining_seconds"] / 60)
        duration = f"{minutes} {'minute' if minutes == 1 else 'minutes'}"
        return _ETA_REPLY.format(a=forecast["samples"], b=duration, c=clock)
    verified = appliances.voice_evidence(entity)
    title = f"The {item['name'].lower()}"
    last = verified.get("last_finished_at")
    finish = f"It last finished {_said_when({'last_finished_at': last})}." if last else ""
    if when:
        if last and evidence is not None:
            # voice_evidence has already checked the same registered source,
            # a continuously observed finish and an actual historical timestamp.
            evidence["from_records"] = True
        return f"{title} last finished {_said_when({'last_finished_at': last})}." if last else (
            "I don't have a verified recorded finish time for that appliance.")
    activity = verified.get("activity")
    if activity == "active":
        if verified.get("start_verified") and item.get("started"):
            return (f"{title} is still running, since {item['started']}"
                    + (f", and is usually done about {item['done_about']}." if item.get("done_about") else "."))
        return f"{title} last reported activity, but I can't verify when this run started."
    if activity == "low_power":
        if not item["running"] and finish:
            return f"{title} last reported low power. {finish}"
        return f"{title} last reported low power, but I can't confirm it's finished."
    if activity == "paused":
        return f"{title} last reported being paused. I can't confirm it's finished."
    if activity == "resting":
        return f"{title} isn't running. {finish}" if finish and not item["running"] else (
            f"{title} last reported resting, but I can't confirm a completed run.")
    return "I don't have a recent usable activity report for that appliance."


def _watching(rt: Any) -> str | None:
    watches = getattr(rt, "watches", None)
    if watches is None:
        return None
    current = watches.watches() if callable(watches.watches) else watches.watches
    things = [w.what for w in current if w.kind != "reminder"]
    if not things:
        return "I'm not keeping an eye on anything at the moment."
    more = len(things) - 8
    eyes: list[str] = []
    tells: list[str] = []
    for what in things[:8]:
        # a watch is often saved as it was asked ("tell me when the back door closes"): don't read that back as a noun
        what = " ".join(what.split()).rstrip(".!?")
        if m := ASKED_FOR.match(what):
            tells.append(what[m.end():])
        else:
            eyes.append(what)
    parts = []
    if eyes:
        parts.append(f"I'm keeping an eye on {_and(eyes)}")
    if tells:
        parts.append(("and I'll" if eyes else "I'll") + f" tell you {_and(tells)}")
    return ", ".join(parts) + (f", and {more} more." if more > 0 else ".")


ASKED_FOR = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|will) you\s+)?(?:tell|let|notify|warn|alert|ping|remind)(?:\s+(?:me|us))?"
    r"(?:\s+know)?\s+(?=(?:when|if|once|as soon as)\b)", re.I)


async def household_answer(hass: HomeAssistant, rt: Any, text: str, context: Context | None,
                           readable: Callable[[str], bool], *,
                           evidence: dict[str, bool] | None = None) -> str | None:
    """Bins, lists, appliances and watches from Sentient's own records, or None. Never for guests (callers check)."""
    if BINS.match(text):
        return await _bins(hass, rt, context, readable)
    if m := LIST.match(text):
        return await _list(hass, m.group("name"), context, readable)
    if WATCHING.match(text):
        return _watching(rt)
    if m := APPLIANCE_ETA.fullmatch(text):
        from .voice_locale import clean

        name = clean(m["when"] or m["until"] or m["left"] or m["longer"])
        if name not in _ETA_GENERIC and not _ETA_BAD_NAME.search(name):
            return _appliance(hass, rt, name, readable, estimate=True)
        return None
    if m := APPLIANCE_WHEN.match(text):
        return _appliance(hass, rt, m.group("name"), readable, when=True, evidence=evidence)
    if m := APPLIANCE.match(text):
        return _appliance(hass, rt, m.group("name"), readable)
    return None


# ----- today's and tomorrow's weather, and "what did you say?" (26 Dec: asked every day, two seconds each from the AI) --
_DAY = r"(?P<day>today|tomorrow)"
_ASK = r"(?:(?:can|could) you tell me |tell me |do you know )?(?:about )?"
_SKY = r"(?:weather(?: forecast)?|forecast|temperature)"
FORECAST = tuple(re.compile(rf"^(?:hey,? )?{pattern}(?:,? please)?\s*[?.!]*$", re.I) for pattern in (
    rf"{_ASK}(?:what(?:['’]s| is| will)? )?the {_SKY}(?: (?:is|be|will be))?(?: (?:going to|gonna) be)?(?: like)?(?: for)? {_DAY}",
    rf"{_ASK}what(?:['’]s| is) {_DAY}['’]s {_SKY}(?: like)?",
    rf"{_ASK}how (?:warm|cold|hot) (?:will it be|is it (?:going to|gonna) be) {_DAY}",
    rf"what(?:['’]s| is) it (?:going to|gonna) be like (?:outside )?{_DAY}"))
RAIN = re.compile(rf"^(?:(?:will it|is it (?:going to|gonna)) rain(?: at all)?|do (?:i|we) need (?:an umbrella|a coat for the rain)|"
                  rf"is there (?:any )?rain(?: forecast| due| coming)?) {_DAY}\s*[?.!]*$", re.I)
SKY = {"sunny": "sunny", "clear": "clear", "clear-night": "clear", "partlycloudy": "partly cloudy", "cloudy": "cloudy",
       "rainy": "rainy", "pouring": "very wet", "lightning": "stormy", "lightning-rainy": "stormy and wet", "fog": "foggy",
       "snowy": "snowy", "snowy-rainy": "sleety", "hail": "wet with hail", "windy": "windy", "windy-variant": "windy"}
_WET_SKY = {"rainy", "pouring", "lightning-rainy", "snowy-rainy", "hail"}
FORECAST_WITHIN = 5  # seconds
SAID = re.compile(r"^(?:sorry,? )?(?:what did you (?:just )?say|(?P<did>did you (?:just )?say something)|what was that you said)\s*[?.!]*$", re.I)


async def _forecast(hass: HomeAssistant, options: dict[str, Any], day: str, rain_only: bool,
                    readable: Callable[[str], bool]) -> str | None:
    """What the house's own weather forecast says of today or tomorrow; None when it has no entry for that day."""
    import asyncio
    from datetime import timedelta

    from .numeric import finite_float

    weather_id = options.get("briefing_weather") or next((w.entity_id for w in hass.states.async_all("weather")), None)
    if not weather_id or not readable(weather_id) or not hass.services.has_service("weather", "get_forecasts"):
        return None
    async with asyncio.timeout(FORECAST_WITHIN):
        reply = await hass.services.async_call("weather", "get_forecasts", {"entity_id": weather_id, "type": "daily"},
                                               blocking=True, return_response=True)
    wanted = (dt_util.now() + timedelta(days=1 if day == "tomorrow" else 0)).date()
    entry = None
    for row in ((reply or {}).get(weather_id) or {}).get("forecast") or []:
        when = dt_util.parse_datetime(str(row.get("datetime") or ""))
        if when is not None and dt_util.as_local(when).date() == wanted:
            entry = row
            break
    if entry is None or (sky := SKY.get(entry.get("condition"))) is None:
        return None
    chance = finite_float(entry.get("precipitation_probability"))
    chance = round(chance) if chance is not None and 0 <= chance <= 100 else None
    wet = entry["condition"] in _WET_SKY
    if rain_only:
        odds = f", with {_a(chance)} {chance}% chance" if chance is not None else ""
        if wet and (chance is None or chance >= 50):
            return f"Yes, rain is forecast {day}{odds}."
        if chance is None:
            amount = finite_float(entry.get("precipitation"))
            return None if amount is None or amount > 0 else f"No, it should stay dry {day}."
        if chance < 25 and not wet:
            return f"No, it should stay dry {day}."
        return f"It might: there's {_a(chance)} {chance}% chance of rain {day}."
    high, low = finite_float(entry.get("temperature")), finite_float(entry.get("templow"))
    parts = [f"a high of {round(high)} degrees" if high is not None else "",
             f"a low of {round(low)}" + ("" if high is not None else " degrees") if low is not None else ""]
    parts = [p for p in parts if p]
    text = f"{'Tomorrow will be' if day == 'tomorrow' else "Today's forecast is"} {sky}" + (f", with {' and '.join(parts)}" if parts else "") + "."
    if chance is not None and chance >= 30:
        text += f" There's {_a(chance)} {chance}% chance of rain."
    return text


def _a(number: int | None) -> str:
    return "an" if number in (8, 11, 18) or 80 <= (number or 0) <= 89 else "a"


def _said(hass: HomeAssistant, rt: Any, device_id: str | None, last_reply: str, did: bool) -> str | None:
    """The last thing said here: this conversation's own reply, else the last announcement in the room in the last hour."""
    from .llm_api import _last_said_in

    if last_reply:
        return None if did else f"I said: {last_reply}"
    from homeassistant.helpers import device_registry as dr

    device = dr.async_get(hass).async_get(device_id) if device_id else None
    area = ar.async_get(hass).async_get_area(device.area_id) if device is not None and device.area_id else None
    if area is None or (last := _last_said_in(rt, area.name)) is None:
        return None
    return f"{'Yes' if did else 'At ' + last[0]}, I said: {last[1]}"


# Read-only compound requests, deliberately not the command-composition path.
# Every clause has to be an independent known question. No implicit targets,
# broad pattern searches, writes, forecasts or other service calls.
_COMPOUND_JOIN = re.compile(r"\s*,?\s+and\s+", re.I)
_ROOM_FOLLOWUP = re.compile(r"(?:and|what about) in (?:the )?(?P<room>[\w' -]{2,30})[?]?", re.I)
ROOM_TOPIC = "room_temperature"
_COMPOUND_PATTERNS = (TIME, DATE, ROOM_TEMP, _POWER_AFTER_ROOM, STATE)


def compound_questions(text: str) -> tuple[str, ...] | None:
    """Recognise two or three independently answerable current questions."""
    parts = tuple(part.strip() for part in _COMPOUND_JOIN.split(" ".join(text.split())))
    if (2 <= len(parts) <= 3 and all(any(pattern.fullmatch(part) for pattern in _COMPOUND_PATTERNS)
                                    for part in parts)):
        return parts
    return None


def room_followup(text: str) -> str | None:
    """A fresh, explicitly named room, never a carried entity or reading."""
    if match := _ROOM_FOLLOWUP.fullmatch(" ".join(text.split())):
        return f"How warm is it in {match['room']}?"
    return None


async def current_questions(hass, rt, questions, context, *, current, device_id=None, satellite_id=None) -> str | None:
    """One permission lookup, then synchronous fresh readings; all or nothing.

    Use the same exact target resolvers as standalone questions. An unavailable,
    stale, ambiguous or unauthorised result never becomes a partial answer.
    """
    from .contact_state import answer as opening_answer
    from .door_history import history_origin
    from .evidence import current_report
    from .llm_api import _entity_read_permission, clock_words

    try:
        readable = await _entity_read_permission(hass, context)
        if not current():
            return None
        now = dt_util.utcnow()
        replies = []
        for question in questions:
            if TIME.fullmatch(question):
                said = f"It's {clock_words(dt_util.as_local(now))}."
            elif DATE.fullmatch(question):
                day = dt_util.as_local(now)
                said = f"Today is {day:%A} {day.day} {day:%B %Y}."
            elif match := ROOM_TEMP.fullmatch(question):
                room = match["a"] or match["b"] or ""
                if room.casefold() in ("outside", "it outside"):
                    return None
                said = _room_temperature(hass, rt, room, readable)
                if not said or not said.startswith("It's "):
                    return None
            elif match := _POWER_AFTER_ROOM.fullmatch(question) or STATE.fullmatch(question):
                want = match["want"].casefold()
                if want in OPENISH:
                    said = opening_answer(hass, rt, match["name"], want, readable,
                                          allow_private_contact=history_origin(rt.options, context, device_id,
                                                                              satellite_id, hass=hass))
                else:
                    state = _one_entity(hass, rt, match["name"], match.groupdict().get("room"))
                    if (state is None or not readable(state.entity_id)
                            or not current_report(state, now)):
                        return None
                    said = _say_state(state, want)
                if not said or not said.startswith(("Yes, ", "No, ")):
                    return None
            else:
                return None
            replies.append(said)
        return " ".join(replies) if current() else None
    except Exception:  # noqa: BLE001 - the original whole question remains available to AI
        return None


async def async_answer(hass: HomeAssistant, rt: Any, text: str, context: Context | None,
                       device_id: str | None = None, *, satellite_id: str | None = None, public_only: bool = False,
                       language: str | None = None, last_reply: str = "") -> str | None:
    """An instant answer, or None for the AI to answer as usual."""
    options = getattr(rt, "options", {}) or {}
    if not options.get(CONF_INSTANT) or not text:
        return None
    from .llm_api import _entity_read_permission
    from .local_answers import COMING, VISITOR_LOG, VISITORS, _coming_up, _visitors, current_house_security, is_question
    from .request_evidence import privacy_stamp
    from .voice_id import private_history

    stamp = privacy_stamp(rt)

    def restricted_now():
        try:
            return privacy_stamp(rt) != stamp or private_history(rt, device_id, satellite_id=satellite_id)
        except Exception:  # noqa: BLE001 - cannot establish origin/privacy
            return True
    text = " ".join(text.split())
    polish = (language or "").lower().split("-")[0] == "pl"
    lock = LOCK.match(text)
    english = (language or "en").lower().replace("_", "-").split("-")[0] == "en"
    rain = RAIN.match(text) if english else None
    ahead = rain or (next((m for pattern in FORECAST if (m := pattern.match(text))), None) if english else None)
    if not lock and not ahead and not is_question(text) and not (
        polish and any(pattern.fullmatch(text) for pattern in (POLISH_WEATHER, POLISH_TIME, POLISH_DATE))
    ):
        return None
    guest = restricted_now()
    if lock:
        if public_only:
            return None
        try:
            readable = await _entity_read_permission(hass, context)
            return _no_lock_reply(hass, lock.group("what"), guest or restricted_now(), readable)
        except Exception:  # noqa: BLE001
            return None
    try:
        if polish and (TIME.fullmatch(text) or POLISH_TIME.fullmatch(text)):
            return f"Jest {dt_util.now():%H:%M}."
        if polish and (DATE.fullmatch(text) or POLISH_DATE.fullmatch(text)):
            return f"Dzisiaj jest {dt_util.now():%Y-%m-%d}."
        if TIME.match(text):
            from .llm_api import clock_words

            return f"It's {clock_words(dt_util.now())}."
        if DATE.fullmatch(text):
            today = dt_util.now()
            return f"Today is {today:%A} {today.day} {today:%B %Y}."
        readable = await _entity_read_permission(hass, context)
        guest = guest or restricted_now()  # permissions may have awaited a privacy transition
        if OUTSIDE.match(text) or WEATHER.match(text) or (polish and POLISH_WEATHER.fullmatch(text)):
            return _outside(hass, options, readable)
        if ahead:
            return await _forecast(hass, options, ahead["day"].casefold(), rain is not None, readable)
        if public_only:
            return None
        if english and not guest and (m := SAID.match(text)):
            return _said(hass, rt, device_id, last_reply, bool(m["did"]))
        if english and (ANYTHING_OPEN.fullmatch(text) or HOUSE_ALARM.fullmatch(text)):
            if guest:
                return None
            if alarm := HOUSE_ALARM.fullmatch(text):
                return _house_alarm(hass, alarm["want"].casefold(), readable)
            from .security import check_for_voice

            report = await check_for_voice(hass, context)
            return None if restricted_now() else report.get("summary")
        choice = contact_choice(text) if english else None
        if m := choice or _POWER_AFTER_ROOM.fullmatch(text) or STATE.fullmatch(text):
            want = m.group("want").casefold()
            if language and language.lower().split("-")[0] != "en":
                from .phrases import async_load

                await async_load(hass, language)
            if want in OPENISH:
                from .contact_state import answer as opening_answer

                from .door_history import history_origin

                # Permissions and translation may have awaited: recheck the
                # origin privacy immediately before allowing the target's
                # current contact report. A guest/private turn never gains it.
                allow_private_contact = (not guest and not restricted_now()
                                         and history_origin(options, context, device_id, satellite_id, hass=hass))
                return opening_answer(hass, rt, m.group("name"), want, readable, language,
                                      allow_private_contact=allow_private_contact, either=choice is not None)
            st = _one_entity(hass, rt, m.group("name"), m.groupdict().get("room"))
            if st is None or not readable(st.entity_id):
                return None
            return _say_state(st, want, language if language and language.lower().split("-")[0] != "en" else None)
        if m := ROOM_TEMP.match(text):
            room = m.group("a") or m.group("b") or ""
            return None if room.casefold() in ("outside", "it outside") else _room_temperature(hass, rt, room, readable)
        if guest or restricted_now():
            return None
        if english:
            from .room_trackers import answer as tracker_answer
            if (tracked := tracker_answer(hass, rt, text, readable)) is not None:
                return tracked
        if (language or "en").lower().partition("-")[0] == "en":
            from .batteries import LEVEL_QUESTION, LOW_QUESTION, TYPE_QUESTION, answer_level, answer_low, answer_type

            if battery := TYPE_QUESTION.fullmatch(text):
                return answer_type(hass, rt, readable, battery.group("name"))
            if battery := LEVEL_QUESTION.fullmatch(text):
                return answer_level(hass, rt, readable, battery)
            if LOW_QUESTION.fullmatch(text):
                return answer_low(hass, rt, readable, options)
        if current_house_security(text):
            from .security import check_for_voice

            report = await check_for_voice(hass, context)
            return None if restricted_now() else report.get("summary")
        if (m := CALENDAR.match(text)) and (m.group("when") or re.search(r"calendar|diary", text, re.I)):
            when = (m.group("when") or "this week").casefold()
            if "rest of today" in when:
                when = "the rest of today"
            if m.group("past"):
                if when == "today":
                    when = "earlier today"
                elif when not in {"earlier today", "so far today"}:
                    return None
            calendar = await _calendar(hass, when, readable)
            return None if restricted_now() else calendar
        if m := SCHEDULED_EVENT.fullmatch(text):
            scheduled = await _scheduled_event(hass, m, readable)
            if restricted_now():
                return None
            if scheduled:
                return scheduled
        if COMING.search(text):
            return _coming_up(rt, text)
        if VISITORS.fullmatch(text):
            return None if restricted_now() else _visitors(rt, empty_ok=bool(VISITOR_LOG.search(text)), question=text)
        if (language or "en").lower().partition("-")[0] == "en" and (
                household := await household_answer(hass, rt, text, context, readable)):
            if restricted_now():
                # The bin lookup already discarded its private evidence and
                # returned this fixed limitation. Keep it local instead of
                # causing a needless provider retry after a guest change.
                from .calendar_window import INCOMPLETE_CALENDARS

                return household if BINS.match(text) and household == INCOMPLETE_CALENDARS else None
            return household
    except Exception:  # noqa: BLE001 - an instant answer is a bonus; the AI is always there behind it
        return None
    return None
