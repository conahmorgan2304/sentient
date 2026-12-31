"""How many times, when, how long, how warm: worked out from Home Assistant's own history, without the AI.

One engine for three users: a question asked aloud ("how long was the heating on yesterday?"), a short follow-up to it
("and today?"), and the `sentient_history` tool, whose AI must never count for itself. The question is read by plain
patterns. Anything that doesn't fit one exactly, or names something this can't pin down to one device, returns None and
goes on to the AI: this never refuses and never guesses.

Counting rules: a use is a change from a known state to a different known state. Dropping offline and coming back the same
isn't one. Where the record has a real hole the answer says "at least".
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from functools import partial
import re
from typing import Any

from homeassistant.helpers import area_registry, entity_registry
from homeassistant.util import dt as dt_util

from . import current_facts, humidity_facts, light_facts, media_facts, motion_history, power_facts, room_air_facts, room_heating_history as heating
from .const import CONF_HEATING_ENTITIES, CONF_OUTDOOR_AREAS
from .door_history import WRAPPERS, active_recorder, history_origin
from .entity_names import text_aliases
from .evidence import visible_for_monitoring
from .numeric import finite_float, percentage
from .presence import area_of
from .request_evidence import privacy_stamp
from .temperature import CELSIUS, FAHRENHEIT, display_unit, from_celsius, ha_unit, to_celsius
from .voice_id import private_history
from .voice_locale import clean

CONF_HOUSEHOLD_FACTS = "household_facts"
DEFAULT = True
FOLLOW_TIME = timedelta(minutes=2)
LOOKBACK = timedelta(days=10)  # Home Assistant keeps ten days unless told otherwise
TIMEOUT = 3
HOLE = 600  # seconds missing before a count or a time is only "at least"
STALE_READING = timedelta(hours=6)  # sensors report on change, so a steady room can be quiet for hours

DEAD = {"unknown", "unavailable", "", None}
CONTACTS = {"door", "garage_door", "opening", "window"}
DOORS = {"door", "garage_door", "opening"}
SWITCHED = {"light", "switch", "fan", "input_boolean", "humidifier", "media_player", "climate"}
WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_PLAYING = {"playing", "on", "buffering"}
_ACTIVE = {"heating", "preheating", "cooling", "drying", "fan", "defrosting"}


# --- the time asked about -------------------------------------------------------------------------------------------

_CLOCK = r"(?:noon|midday|midnight|[0-9]{1,2}(?: [0-9]{2})?(?: ?(?:am|pm|o'clock))?)"
_NUMBER = r"(?:[0-9]{1,3}|one|two|three|four|five|six|seven|eight|nine|ten|twelve)"
_WORDS = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
_WINDOW = re.compile(
    r"\b(?:"
    rf"between (?P<a>{_CLOCK}) and (?P<b>{_CLOCK})(?: (?P<ab_day>today|yesterday))?"
    rf"|(?:(?P<before_day>today|yesterday) )?since (?P<since>{_CLOCK}|yesterday|this morning)"
    rf"|(?:in|over|during) the (?:last|past) (?:(?P<n>{_NUMBER}) )?(?P<unit>minutes?|hours?|days?|week)"
    rf"|(?:the )?(?:last|past) (?P<n2>{_NUMBER}) (?P<unit2>minutes|hours|days)"
    r"|(?P<named>(?:today|yesterday|this) (?:morning|afternoon|evening)|last night|overnight|tonight|this week|today|yesterday)"
    rf"|on (?P<weekday>{'|'.join(WEEKDAYS)})"
    r")\b"
)


@dataclass(frozen=True, slots=True)
class Window:
    start: datetime
    end: datetime
    said: str
    day: str = ""  # "today" or "yesterday" when it's exactly that


def _at(day: date, clock: time, zone) -> datetime:
    return dt_util.as_utc(datetime.combine(day, clock, zone))


def _clock(words: str) -> tuple[int, int, bool] | None:
    """(hour, minute, whether am/pm is known)."""
    words = words.strip()
    if words in ("noon", "midday"):
        return 12, 0, True
    if words == "midnight":
        return 0, 0, True
    match = re.fullmatch(r"([0-9]{1,2})(?: ([0-9]{2}))?(?: ?(am|pm|o'clock))?", words)
    if match is None:
        return None
    hour, minute, half = int(match[1]), int(match[2] or 0), match[3]
    if hour > 23 or minute > 59 or half in ("am", "pm") and not 1 <= hour <= 12:
        return None
    if half in ("am", "pm"):
        return hour % 12 + (12 if half == "pm" else 0), minute, True
    return hour, minute, hour > 12 or hour == 0


def _say(at: datetime, now: datetime, said: str = "") -> str:
    """16:40, yesterday at 16:40, or on Monday at 16:40. *said* is the time already named in the sentence."""
    local, here = dt_util.as_local(at), dt_util.as_local(now)
    days = (here.date() - local.date()).days
    clock = f"{local:%H:%M}"
    if days == 0 or days == 1 and said.startswith("yesterday") or f"on {local:%A}" == said:
        return f"at {clock}"
    if days == 1:
        return f"yesterday at {clock}"
    if days < 7:
        return f"on {local:%A} at {clock}"
    return f"on {local.day} {local:%B} at {clock}"


def window(words: str, now: datetime) -> Window | None:
    """The one stretch of time a phrase names, or None."""
    match = _WINDOW.fullmatch(words.strip())
    return _window(match, now) if match else None


def _window(match: re.Match, now: datetime) -> Window | None:
    here = dt_util.as_local(now)
    today, zone = here.date(), here.tzinfo
    midnight = _at(today, time.min, zone)
    said = match[0]

    def cut(start, end, words=said, day=""):
        return Window(start, min(end, now), words, day) if start < min(end, now) else None

    if match["a"]:
        a, b = _clock(match["a"]), _clock(match["b"])
        if a is None or b is None:
            return None
        day = today - timedelta(days=match["ab_day"] == "yesterday")
        (ah, am, _), (bh, bm, b_known) = a, b
        if (bh, bm) <= (ah, am) and not b_known and bh < 12:
            bh += 12  # nine to five
        end_day = day + timedelta(days=(bh, bm) <= (ah, am))
        start, end = _at(day, time(ah, am), zone), _at(end_day, time(bh, bm), zone)
        words = f"between {ah:02d}:{am:02d} and {bh:02d}:{bm:02d}" + (" yesterday" if day != today else "")
        return cut(start, end, words)
    if since := match["since"]:
        if since == "yesterday":
            return cut(_at(today - timedelta(days=1), time.min, zone), now)
        if since == "this morning":
            return cut(midnight, now)
        clock = _clock(since)
        if clock is None:
            return None
        hour, minute, known = clock
        yesterday = match["before_day"] == "yesterday"
        day = today - timedelta(days=yesterday)
        if not known and hour < 12 and not yesterday:  # "since 3" at 20:00 is this afternoon; "since 9" at 11:00 is this morning
            later = _at(day, time(hour + 12, minute), zone) if hour else now
            hour += 12 if later < now else 0
        start = _at(day, time(hour, minute), zone)
        if start >= now and not yesterday:
            start = _at(day - timedelta(days=1), time(hour, minute), zone)
        return cut(start, now, f"since {_say(start, now).removeprefix('at ')}")
    if unit := match["unit"] or match["unit2"]:
        raw = match["n"] or match["n2"] or "1"
        count = _WORDS.get(raw) or (int(raw) if raw.isdigit() else 0)
        kind = "days" if unit == "week" else unit.rstrip("s") + "s"
        span = timedelta(**{kind: count * (7 if unit == "week" else 1)})
        if not timedelta(0) < span <= LOOKBACK:
            return None
        return cut(now - span, now, said if match["unit"] else f"in the last {raw} {unit}")
    if weekday := match["weekday"]:
        back = (today.weekday() - WEEKDAYS.index(weekday)) % 7 or 7
        day = today - timedelta(days=back)
        return cut(_at(day, time.min, zone), _at(day + timedelta(days=1), time.min, zone), f"on {weekday.capitalize()}")
    named = match["named"]
    if named == "today":
        return cut(midnight, now, day="today")
    if named == "yesterday":
        return cut(_at(today - timedelta(days=1), time.min, zone), midnight, day="yesterday")
    if named == "this week":
        return cut(_at(today - timedelta(days=today.weekday()), time.min, zone), now)
    if named in ("last night", "overnight"):
        # before evening it's the night just gone; "last night" at 23:00 is still the one before
        return cut(_at(today - timedelta(days=1), time(18), zone), _at(today, time(7), zone), named)
    if named == "tonight":
        return cut(_at(today, time(17), zone), now)
    which, part = named.split()
    day = today - timedelta(days=which == "yesterday")
    begin, end = {"morning": (0, 12), "afternoon": (12, 18), "evening": (17, 24)}[part]
    finish = _at(day + timedelta(days=1), time.min, zone) if end == 24 else _at(day, time(end), zone)
    return cut(_at(day, time(begin), zone), finish, named)


# --- the question ---------------------------------------------------------------------------------------------------

_NAME = r"(?:the |my |our )?(?P<name>[\w' ]{1,48}?)"
_ON = r"(?:come on|came on|go on|went on|turn(?:ed)? on|switch(?:ed)? on|be on|on|used|start(?:ed)?|run|running)"
_OFF = r"(?:go off|went off|gone off|turn(?:ed)? off|switch(?:ed)? off|stop(?:ped)?|off)"
_OPEN = r"(?:opened|open)"
_SHUT = r"(?:closed|close|shut)"
_VERB = rf"(?P<verb>{_ON}|{_OFF}|{_OPEN}|{_SHUT})"
_AUX = r"(?:did|has|have|was|were|had)"
_COUNT = re.compile(rf"how (?:many times|often) {_AUX} {_NAME}(?: been| get| got)?(?: turned| switched)? {_VERB}")
_LAST = re.compile(rf"(?:when|what time) {_AUX} {_NAME}(?P<last>(?: been)? last)?(?: been| get| got)? {_VERB}(?: (?:last|again))?")
_DID = re.compile(rf"(?:has|have|did|was|were) {_NAME}(?: been| get| got)? {_VERB}(?: at all)?")
_LONG = re.compile(rf"how long (?P<aux>was|were|has|have|did) {_NAME}(?: been| stay| left)?(?: left| running)? (?P<verb>on|off|open|closed|shut|running)(?: for)?")
_MORE = re.compile(rf"(?:was|were|has|have|did|is) {_NAME}(?: been| come| go)?(?: {_VERB})? (?P<how>more(?: often| times)?|less(?: often)?|fewer times|longer|for longer)")
_COMPARE = re.compile(r"compare (?:the )?(?P<name>[\w' ]{1,48}?) (?P<noun>openings|closings)")
_WARMER = re.compile(r"(?P<which>which )?is (?:the )?(?P<name>[\w' ]{1,40}?) (?P<how>warmer|hotter|colder|cooler) than (?:the )?(?P<other>[\w' ]{1,40}?)(?: right now| now)?")
_ROOM_DIFFERENCE = re.compile(
    r"what is (?:the )?temperature difference between (?:the )?(?P<a>[\w' ]{1,40}?) and (?:the )?(?P<b>[\w' ]{1,40}?)"
    r"(?: right now| now| at the moment)?"
)
_ROOM_DIFFERENCE_HOW = re.compile(
    r"how much (?:warmer|hotter|colder|cooler) is (?:the )?(?P<a>[\w' ]{1,40}?) than (?:the )?(?P<b>[\w' ]{1,40}?)"
    r"(?: right now| now| at the moment)?"
)
_HUMIDITY_EXTREME = re.compile(
    r"(?:which|what) room (?:has (?:the )?(?P<level>highest|lowest) (?:relative )?humidity|"
    r"is (?:the )?(?P<degree>most|least) humid)(?: right now| now| at the moment)?"
)
_HUMIDITY_DIFFERENCE = re.compile(
    r"what is (?:the )?(?:relative )?humidity difference between (?:the )?(?P<a>[\w' ]{1,40}?)"
    r" and (?:the )?(?P<b>[\w' ]{1,40}?)(?: right now| now| at the moment)?"
)
_EXTREME_ROOM = re.compile(r"(?:which|what)(?: is|'s)?(?: the)? (?P<swap>(?:coldest|coolest|warmest|hottest) )?room(?: in the house)?(?: is)?(?: the)?"
                           r"(?P<how> ?(?:coldest|coolest|warmest|hottest))?(?: right now| now| at the moment)?")
# A frequent two-part question: extrema and their measured spread, not two AI lookups.
_EXTREME = r"(?:warmest|hottest|coldest|coolest)"
_ROOM_RANGE = re.compile(
    rf"(?:which room is(?: the)? (?P<a>{_EXTREME})(?: and)? which(?: room)? is(?: the)? (?P<b>{_EXTREME})"
    rf"|which rooms? (?:is|are)(?: the)? (?P<c>{_EXTREME}) and(?: the)? (?P<d>{_EXTREME})"
    rf"|what are(?: the)? (?P<e>{_EXTREME}) and(?: the)? (?P<f>{_EXTREME}) rooms)"
    r"(?: in the house)?(?: right now| now| at the moment)?"
    r"(?: and (?:what is(?: the)?(?: temperature)? difference(?: between them)?|by how much|how much (?:warmer|colder)))?"
)
_HOTTEST = {"warmest", "hottest"}
# Explicit electrical current sensor readings, not a device power estimate.
_NAMED_CURRENT = re.compile(
    r"(?:what is (?:the )?(?P<direct>[\w' ]{1,48}? current sensor) (?:reading|reporting)"
    r"|what is (?:the )?(?:electrical |electric )?current(?: reading)? (?:from|of|on) (?:the )?(?P<source>[\w' ]{1,48}? current sensor)"
    r"|what is (?:the )?(?:current )?reading (?:from|of) (?:the )?(?P<reading>[\w' ]{1,48}? current sensor)"
    r"|how many (?:amps|amperes) is (?:the )?(?P<how>[\w' ]{1,48}? current sensor) (?:reading|reporting))"
    r"(?: right now| now| at the moment)?"
)
# A named humidity sensor is different from a room's authoritative selected
# sensor. "In the kitchen" remains the existing room query.
_NAMED_HUMIDITY = re.compile(
    r"(?:what is (?:the )?(?P<direct>[\w' ]{1,48}? humidity sensor) (?:reading|reporting)"
    r"|what is (?:the )?(?:current )?(?:relative )?humidity(?: reading| level)? (?:from|on) (?:the )?(?P<source>[\w' ]{1,48}? sensor)"
    r"|what is (?:the )?(?:current )?(?:relative )?humidity(?: reading| level)? of (?:the )?(?P<of>[\w' ]{1,48}? sensor)"
    r"|what is (?:the )?(?:current )?reading (?:from|of) (?:the )?(?P<reading>[\w' ]{1,48}? humidity sensor)"
    r"|what humidity is (?:the )?(?P<how>[\w' ]{1,48}? humidity sensor) (?:reading|reporting))"
    r"(?: right now| now| at the moment)?"
)
# Current indoor comfort readings, not a diagnosis of air quality or a forecast.
_ROOM_CONDITION = re.compile(
    r"(?:what (?:is|are) (?:the )?(?:current )?"
    r"(?P<measure>temperature and (?:relative )?humidity|(?:relative )?humidity and temperature|(?:relative )?humidity(?: level)?)"
    r" (?:in|of) (?:the )?(?P<name>[\w' ]{1,40}?)"
    r"|how humid is (?:it in )?(?:the )?(?P<how>[\w' ]{1,40}?))"
    r"(?: right now| now| at the moment)?"
)
# A thermostat target is not a room reading or actual heating activity. Keep
# this grammar narrow: no commands, hypothetical settings or unnamed pronouns.
_TARGET_TEMP = re.compile(
    r"(?:(?P<lead>what (?:is|temperature is|temp is|degrees is)|how high is) (?:(?:the|my|our) )?"
    r"(?P<name>[\w' ]{1,48}?) set (?:to|at)"
    r"|what is (?:the )?(?:target temperature|temperature setting) (?:of|for|on) (?:the )?(?P<target>[\w' ]{1,48}?))"
    r"(?: right now| now| at the moment)?"
)
_CLIMATE_WORD = re.compile(r"\b(?:heating|heater|thermostat|boiler|radiator|air conditioning)\b")
# Current HVAC activity is distinct from the enabled mode or a setpoint.
_HEAT_ACTIVITY = re.compile(
    r"is (?:(?:the|my|our) )?(?P<name>[\w' ]{1,48}?) "
    r"(?:(?:actually|actively|currently|really) )?(?P<action>heating|running)"
    r"(?: right now| now| at the moment)?"
)
_OTHER_SETTING = re.compile(r"\b(?:schedule|timer|program|automation|preset|mode|profile|brightness|volume)\b")
_GENERIC_HEATING = frozenset({"heating", "central heating", "thermostat", "boiler"})
_ROOM_HEATING = re.compile(r"(?:heating|thermostat) in (?:the )?(?P<room>[\w' ]{1,40})")

# A present measured electrical power reading, not energy in kWh, cost, a
# typical consumption estimate or a claim that a particular appliance is on.
_POWER_READING = re.compile(
    r"(?:how (?:much power|many watts) is (?:(?:the|my|our) )?(?P<draw>[\w' ]{1,48}?) (?:using|drawing|pulling)"
    r"|what is (?:the )?(?:current )?power(?: (?:draw|reading|usage|consumption))? (?:of|for|on) "
    r"(?:(?:the|my|our) )?(?P<of>[\w' ]{1,48}?)"
    r"|what is (?:(?:the|my|our) )?(?P<own>[\w' ]{1,48}?)'s (?:current )?power(?: (?:draw|reading|usage|consumption))?)"
    r"(?: right now| now| at the moment)?"
)
# Exact playback reports; an enabled/buffering player is not active playback.
_MEDIA_REPORT = re.compile(
    r"(?:is (?:(?:the|my|our) )?(?P<status>[\w' ]{1,48}?) (?:(?:currently|actually|still) )?playing(?: anything)?"
    r"|what is (?:currently )?playing (?:on|through) (?:(?:the|my|our) )?(?P<title>[\w' ]{1,48}?))"
    r"(?: right now| now| at the moment)?"
)
# A reported dimmer setting, not a request to change it or a lux measurement.
_LIGHT_BRIGHTNESS = re.compile(
    r"(?:what is (?:the )?(?:current )?brightness(?: setting| level)? (?:of|for|on) (?:the )?(?P<of>[\w' ]{1,48}?)"
    r"|what is (?:the )?(?P<own>[\w' ]{1,48}?)'s (?:current )?brightness(?: setting| level)?"
    r"|what (?:percentage )?brightness is (?:the )?(?P<set>[\w' ]{1,48}?) (?:set to|set at|at)"
    r"|how bright is (?:the )?(?P<how>[\w' ]{1,48}?))"
    r"(?: right now| now| at the moment)?"
)
# Specific current reports only: CO2 and PM2.5 are different measurements;
# neither alone establishes whether the room's air is safe or healthy.
_CO2 = r"(?:co2|co 2|carbon dioxide)"
_PM25 = r"(?:pm25|pm2 5|pm 2 5|pm2 point 5|pm 2 point 5|pm2 point five|pm two point five|fine particles?|fine particulate matter)"
_ROOM_AIR = re.compile(
    rf"(?:what (?:is|are) (?:the )?(?:current )?(?P<measure>{_CO2}(?: and {_PM25})?|{_PM25}(?: and {_CO2})?)"
    r"(?: (?:reading|readings|level|levels|concentration|concentrations))? (?:in|of) (?:the )?(?P<name>[\w' ]{1,40}?)"
    rf"|how much (?P<amount>{_CO2}|{_PM25}) is (?:there )?in (?:the )?(?P<room>[\w' ]{{1,40}}?))"
    r"(?: right now| now| at the moment)?"
)
# A last verified motion detection, not a claim about who was there or occupancy.
_MOTION_LAST = re.compile(
    r"(?:when|what time) (?:was motion last detected in|was the last motion detected in|"
    r"was the last motion detection in|did motion last occur in) (?:the )?(?P<room>[\w' ]{1,40}?)"
    r"|(?:when|what time) did (?:the )?(?P<sensor>[\w' ]{1,48}?) last detect motion"
)
_CONDITION_TIME = re.compile(r"\b(?:tomorrow|next|later|earlier|before|after|usually|average|forecast)\b")
_TEMP_AT = re.compile(rf"(?:what|how (?:warm|cold|hot)) was (?:the (?:temperature|temp) (?:in|of) )?(?:the )?(?P<name>[\w' ]{{1,40}}?)(?: temperature)? at (?P<at>{_CLOCK})")
_TEMP_GOT = re.compile(r"how (?P<how>cold|cool|warm|hot) (?:did|has) (?:the )?(?P<name>[\w' ]{1,40}?) (?:get|got|gotten)(?: to)?")
_TEMP_EXTREME = re.compile(r"what was the (?P<how>lowest|minimum|coldest|highest|maximum|warmest) (?:temperature|temp) (?:in|of) (?:the )?(?P<name>[\w' ]{1,40}?)")
_LIST = re.compile(r"(?:(?P<any>are|is|did i leave|have i left|did we leave|have we left)(?: there)?(?: any)?(?: of the)?|(?P<which>which|what)|(?P<many>how many)) "
                   r"(?P<kind>lights?|doors?|windows?)(?: (?:are|is|have been|did i leave|have i left))?(?: left)?(?: still| currently)? (?P<verb>on|open)"
                   r"(?: right now| now| at the moment| in the house)?")
_ALL = re.compile(r"are all (?:of )?(?:the |my |our )?(?P<kind>lights|doors|windows) (?P<verb>on|off|open|closed|shut)(?: right now| now)?")
_NOT_A_NAME = re.compile(r"\b(?:and|or|then|not|never|who|why|while|when|if|because|any|anyone|someone|everything|all|every|both|last|there)\b")
_TEMPERATURES = ("temp_at", "temp_low", "temp_high")
_PRONOUN = {"it", "that", "that one", "this", "they", "them"}


@dataclass(frozen=True, slots=True)
class Question:
    kind: str  # count, last, did, long, more, longer, warmer, room, temp_at, temp_low, temp_high, list, thermostat_target
    subject: str = ""
    change: str = ""  # on, off, open, closed
    window: str = ""  # the words, so a follow-up works out its own dates
    other: str = ""
    current: bool = False
    scope: str = ""  # an explicit current room/floor list; never inferred from context
    preposition: str = ""


def _change(verb: str | None) -> str:
    if verb is None:
        return ""
    if re.fullmatch(_OPEN, verb):
        return "open"
    if re.fullmatch(_SHUT, verb):
        return "closed"
    return "off" if re.fullmatch(_OFF, verb) else "on"


def _split(text: str) -> tuple[str, str] | None:
    """(the question without its time, the time). None when two times are named."""
    found = list(_WINDOW.finditer(text))
    if not found:
        return text, ""
    if len(found) > 1:
        return None
    rest = f"{text[:found[0].start()]} {text[found[0].end():]}"
    return " ".join(rest.split()), found[0][0]


_SOMEONE = r"(?:we|i|you|anyone|anybody|someone|somebody)"
_DOES = r"(?:use|open|close|shut|turn on|turn off|switch on|switch off)"
# other ways of putting the same questions, rewritten to the plain one before it's read
_REWORDED = (
    (re.compile(r"^(?:when|what time) was the last time (.+?) (?:was |were |got )?(\w+(?: on| off)?)$"), r"when was \1 last \2"),
    (re.compile(rf"^(how many times|how often) (?:did|have|has) {_SOMEONE} ({_DOES}) (.+)$"), r"\1 was \3 \2"),
    (re.compile(rf"^(?:did|have|has) {_SOMEONE} ({_DOES}) (.+)$"), r"was \2 \1"),
    (re.compile(rf"^(?:when|what time) did {_SOMEONE} (?:last )?({_DOES}) (.+)$"), r"when was \2 last \1"),
    (re.compile(r"^how many (?:hours|minutes) (was|were|has|have) "), r"how long \1 "),
    (re.compile(r"^how long did (.+?) (?:run|stay on|come on|go on)(?: for)?\b"), r"how long was \1 on"),
    (re.compile(r"^how long did (.+?) stay (open|closed|shut|off)(?: for)?\b"), r"how long was \1 \2"),
    (re.compile(r"^(?:which|what) is (warmer|hotter|colder|cooler) (?:out of )?(.+?) or (.+)$"), r"which is \2 \1 than \3"),
    (re.compile(r"^(how (?:cold|cool|warm|hot)) (did|has) it (get|got) in (.+)$"), r"\1 \2 \4 \3"),
    (re.compile(r"^(?:what was|how) (?:the )?(coldest|warmest) (?:it got|it was|it has been) in (.+)$"), r"what was the \1 temperature in \2"),
    (re.compile(r"^what temperature was (.+)$"), r"what was the temperature in \1"),
    (re.compile(r"^(which|what) room's "), r"\1 room is "),
)


def requested(text: str) -> Question | None:
    """The question asked, or None when it isn't exactly one of these."""
    asked = clean(text).replace("which's", "which is").replace("what's", "what is")
    if not 0 < len(asked) <= 160:
        return None
    asked = re.sub(r"^(?:(?:hey|please|so|and|ok|okay|can you tell me|tell me|do you know) )+|(?: please)$", "", asked)
    for pattern, plain in _REWORDED:
        asked = pattern.sub(plain, asked)
    asked = re.sub(r"\b(turn|switch|use)(?= on\b| off\b| today\b| yesterday\b| more\b| this\b|$)", lambda m: {"use": "used"}.get(m[1], m[1]), asked)
    for lead in ("today", "yesterday"):  # "did it open more today than yesterday" compares, so take both out together
        if lead not in asked:
            break
    else:
        both = re.sub(r"(?: today)?( more(?: often| times)?| less(?: often)?| fewer times| longer| for longer)?(?: today)? than(?: it was)? yesterday$", r"\1", asked)
        both = re.sub(r"(?: for)? today (?:and|with|to|versus|against) yesterday$", "", both)
        if both == asked:
            return None
        return _comparison(both)
    if re.search(r" than(?: it was)? yesterday$", asked):
        return _comparison(re.sub(r" than(?: it was)? yesterday$", "", asked))
    if (split := _split(asked)) is None:
        return None
    core, when = split
    question = _core(core, when)
    if question is None:
        return None
    for name in () if question.kind == "list" else (question.subject, question.other):
        if name and (_NOT_A_NAME.search(name) or len(name.split()) > 6):
            return None
    return question


def _comparison(core: str) -> Question | None:
    match = _MORE.fullmatch(core) or _COMPARE.fullmatch(core)
    if match is None or _NOT_A_NAME.search(match["name"]):
        return None
    groups = match.groupdict()
    if noun := groups.get("noun"):
        return Question("more", match["name"], "open" if noun == "openings" else "closed", "today", other="compare")
    # "has the heating been on more than yesterday?" is about how long; "opened more" is about how often
    longer = "longer" in groups["how"] or groups.get("verb") in ("on", "off") and "times" not in groups["how"] and "often" not in groups["how"]
    if not longer and groups.get("verb") is None and match["name"] not in _PRONOUN:
        return None
    return Question("longer" if longer else "more", match["name"], _change(groups.get("verb")), "today",
                    other="less" if re.match("less|fewer", groups["how"]) else "more")


def _core(core: str, when: str) -> Question | None:
    from .scoped_states import requested as state_list

    if (scoped := state_list(core)) is not None:
        kind, want, mode, scope, preposition = scoped
        return None if when else Question("list", kind, want, other=mode, current=True,
                                          scope=scope, preposition=preposition)
    if match := _ALL.fullmatch(core):
        change = _change(match["verb"])
        if when or (match["kind"] == "lights") != (change in ("on", "off")):
            return None
        return Question("list", match["kind"][:-1], change, other="all")
    if match := _LIST.fullmatch(core):
        kind = match["kind"].rstrip("s")
        if when or (kind == "light") != (match["verb"] == "on"):
            return None
        return Question("list", kind, match["verb"], other="many" if match["many"] else "any" if match["any"] else "which")
    if match := _MOTION_LAST.fullmatch(core):
        name = match["room"] or match["sensor"]
        if (when or _CONDITION_TIME.search(name)
                or name in _PRONOUN | {"here", "this room", "that room", "room", "house", "outside"}):
            return None
        return Question("motion_last", name, "room" if match["room"] else "sensor", current=True)
    if match := _ROOM_AIR.fullmatch(core):
        name = match["name"] or match["room"]
        measure = match["measure"] or match["amount"]
        if when or _CONDITION_TIME.search(name) or name in _PRONOUN | {"here", "this room", "that room", "room", "house", "outside"}:
            return None
        return Question("room_air", name, "both" if " and " in measure else "co2" if re.fullmatch(_CO2, measure) else "pm25", current=True)
    if match := _MEDIA_REPORT.fullmatch(core):
        name = match["status"] or match["title"]
        if when or _CONDITION_TIME.search(name) or name in media_facts.GENERIC:
            return None
        return Question("media_report", name, "title" if match["title"] else "status", current=True)
    if match := _LIGHT_BRIGHTNESS.fullmatch(core):
        name = match["of"] or match["own"] or match["set"] or match["how"]
        if when or _CONDITION_TIME.search(name) or name in light_facts.GENERIC:
            return None
        return Question("light_brightness", name, current=True)
    if match := _POWER_READING.fullmatch(core):
        name = match["draw"] or match["of"] or match["own"]
        if when or _CONDITION_TIME.search(name) or name in power_facts._GENERIC:
            return None
        return Question("current_power", name, current=True)
    if match := _HEAT_ACTIVITY.fullmatch(core):
        name = match["name"]
        if (when or _CONDITION_TIME.search(name) or _OTHER_SETTING.search(name)
                or name in _PRONOUN | {"here", "this room", "that room", "room", "house", "outside"}
                or not _CLIMATE_WORD.search(name)):
            return None
        return Question("thermostat_activity", name, current=True)
    if match := _TARGET_TEMP.fullmatch(core):
        name = match["name"] or match["target"]
        if (when or _CONDITION_TIME.search(name) or _OTHER_SETTING.search(name)
                or name in _PRONOUN | {"here", "this room", "that room", "room", "house", "outside"}
                or (match["lead"] in ("what is", "how high is") and not _CLIMATE_WORD.search(name))):
            return None
        return Question("thermostat_target", name, current=True)
    if match := _NAMED_CURRENT.fullmatch(core):
        name = next(value for value in match.groups() if value)
        if (when or _CONDITION_TIME.search(name)
                or current_facts.sensor_name(name) in current_facts.GENERIC):
            return None
        return Question("named_current", name, current=True)
    if match := _NAMED_HUMIDITY.fullmatch(core):
        name = next(value for value in match.groups() if value)
        if (when or _CONDITION_TIME.search(name)
                or humidity_facts.sensor_name(name) in humidity_facts.GENERIC):
            return None
        return Question("named_humidity", name, current=True)
    if match := _ROOM_CONDITION.fullmatch(core):
        name = match["name"] or match["how"]
        if (when or _CONDITION_TIME.search(name)
                or name in _PRONOUN | {"here", "this room", "that room", "room", "house", "outside"}):
            return None
        measure = "both" if "temperature" in (match["measure"] or "") else "humidity"
        return Question("room_conditions", name, measure, current=True)
    if match := _HUMIDITY_EXTREME.fullmatch(core):
        if when:
            return None
        return Question("humidity_compare", change="highest" if (match["level"] or match["degree"]) in
                        ("highest", "most") else "lowest", current=True)
    if match := _HUMIDITY_DIFFERENCE.fullmatch(core):
        if when or any(_CONDITION_TIME.search(match[key]) for key in ("a", "b")):
            return None
        return Question("humidity_compare", match["a"], "difference", other=match["b"], current=True)
    if match := _ROOM_DIFFERENCE.fullmatch(core) or _ROOM_DIFFERENCE_HOW.fullmatch(core):
        if when or any(_CONDITION_TIME.search(match[key]) for key in ("a", "b")):
            return None
        return Question("warmer", match["a"], "difference", other=match["b"], current=True)
    if match := _WARMER.fullmatch(core):
        return None if when else Question("warmer", match["name"], match["how"], other=match["other"], current=bool(match["which"]))
    if (match := _ROOM_RANGE.fullmatch(core)) and not when:
        first, second = [word for word in match.groups() if word]
        if (first in _HOTTEST) != (second in _HOTTEST):
            return Question("room_range", current=True)
    if (match := _EXTREME_ROOM.fullmatch(core)) and bool(match["swap"]) != bool(match["how"]):
        return None if when else Question("room", change=(match["swap"] or match["how"]).strip())
    if match := _TEMP_AT.fullmatch(core):
        return Question("temp_at", match["name"], other=match["at"], window=when) if when in ("", "today", "yesterday", "last night") else None
    if (match := _TEMP_GOT.fullmatch(core) or _TEMP_EXTREME.fullmatch(core)) and when:
        low = match["how"] in ("cold", "cool", "lowest", "minimum", "coldest")
        return Question("temp_low" if low else "temp_high", match["name"], window=when)
    if match := _COUNT.fullmatch(core):
        return Question("count", match["name"], _change(match["verb"]), when) if when else None
    if match := _LONG.fullmatch(core):
        if not when and match["aux"] not in ("has", "have"):
            return None
        verb = "on" if match["verb"] == "running" else match["verb"]
        return Question("long", match["name"], _change(verb), when, current=not when)
    if match := _LAST.fullmatch(core):
        return Question("last", match["name"], _change(match["verb"]), when)
    if (match := _DID.fullmatch(core)) and when:
        return Question("did", match["name"], _change(match["verb"]), when)
    return None


_LEAD = re.compile(r"^(?:and what about|and how about|what about|how about|and|what was it|how about it) ")
_LAST_TIME = re.compile(r"when was (?:the last (?:time|one)|that|the most recent(?: one)?)")
_THAN = re.compile(r"(?:is|was) (?:that|it) (?P<how>more|less|fewer|longer|shorter)(?: often)?")


_EXTREME_FOLLOWUP = re.compile(
    r"(?:and what about|and how about|what about|how about|and) (?:the )?"
    r"(?P<level>highest|lowest|most humid|least humid|warmest|hottest|coldest|coolest)(?: room)?"
    r"(?: right now| now| at the moment)?"
)
_CONDITION_FOLLOWUP = re.compile(
    r"(?:and what about|and how about|what about|how about|and) (?:in )?(?:the )?"
    r"(?P<name>[\w' ]{1,40}?)(?: right now| now| at the moment)?"
)
_FOLLOW_COMMAND = re.compile(
    r"\b(?:turn|switch|set|start|stop|open|close|shut|lock|unlock|raise|lower|change|tell|show|play)\b"
)


def follow_up(text: str, prior: Question) -> Question | None:
    """A short question that only makes sense after *prior*."""
    asked = clean(text)
    if re.fullmatch(r"(?:and what about|and how about|what about|how about|and) (?:right )?now", asked):
        # Re-read the exact current question rather than treating "now" as a
        # device/room label. The caller already checks the recent owner and
        # privacy stamp; async_answer resolves the same scope against fresh
        # permissions and evidence. Never reinterpret a historical question.
        return prior if not prior.window and prior.kind in (
            "list", "room_conditions", "humidity_compare", "room", "room_range", "warmer",
            "thermostat_target", "thermostat_activity", "current_power", "room_air",
            "light_brightness", "media_report", "named_humidity", "named_current",
        ) else None
    if prior.kind == "list" and prior.scope:
        from .scoped_states import follow_scope

        if requested(asked) is None and (place := follow_scope(asked, prior)) is not None:
            return replace(prior, scope=place[0], preposition=place[1])
        return None  # never turn an earlier room/floor aggregate into an unscoped device query
    if not 0 < len(asked) <= 90:
        return None
    if prior.kind in ("room_conditions", "humidity_compare", "room", "room_range"):
        # Carry only a current measurement category, never the earlier reading or
        # device. The caller already enforces session, owner and privacy scope;
        # async_answer resolves and rechecks the named room and fresh sensor.
        if requested(asked) is not None:
            return None  # an explicit new question always wins
        if prior.kind == "room_conditions":
            if (match := _CONDITION_FOLLOWUP.fullmatch(asked)):
                name = match["name"]
                if (name not in _PRONOUN | {"here", "this room", "that room", "outside", "upstairs", "downstairs"}
                        and not (_NOT_A_NAME.search(name) or _CONDITION_TIME.search(name)
                                 or _FOLLOW_COMMAND.search(name) or len(name.split()) > 4 or _split(name) != (name, ""))):
                    return replace(prior, subject=name)
            return None
        if (match := _EXTREME_FOLLOWUP.fullmatch(asked)):
            level = match["level"]
            if prior.kind == "humidity_compare" and prior.change in ("highest", "lowest"):
                if level in ("highest", "most humid", "lowest", "least humid"):
                    return Question("humidity_compare", change="highest" if level in ("highest", "most humid") else "lowest",
                                    current=True)
            if prior.kind in ("room", "room_range") and level in ("warmest", "hottest", "coldest", "coolest"):
                return Question("room", change=level, current=True)
        return None
    if prior.kind in ("thermostat_target", "thermostat_activity", "current_power", "room_air", "motion_last", "light_brightness", "media_report", "named_humidity", "named_current"):
        return None
    if match := _THAN.fullmatch(re.sub(r" than (?:it was )?yesterday$", "", asked)):
        if not asked.endswith("yesterday") or prior.kind not in ("count", "did", "long", "more", "longer") or prior.window != "today":
            return None
        how = match["how"]
        return replace(prior, kind="longer" if prior.kind in ("long", "longer") else "more",
                       other="less" if how in ("less", "fewer", "shorter") else "more")
    if _LAST_TIME.fullmatch(asked):
        return Question("last", prior.subject, prior.change) if prior.kind in ("count", "did", "last", "more") else None
    whole = requested(asked)
    if whole is not None and whole.kind == "list" and whole.scope:
        return None  # a new explicit scope never inherits an earlier device or history
    if whole is not None and whole.kind in ("room_conditions", "humidity_compare", "thermostat_target", "thermostat_activity", "current_power", "room_air", "motion_last", "light_brightness", "media_report", "named_humidity", "named_current"):
        return None  # an explicit new reading is not a continuation of an earlier history/count question
    if whole is not None and whole.subject in _PRONOUN:
        if (whole.kind in _TEMPERATURES) != (prior.kind in _TEMPERATURES):
            return None
        change = whole.change or prior.change
        if change == "on" and prior.change in ("open", "closed") or change in ("open", "closed") and prior.change in ("on", "off"):
            return None
        return replace(whole, subject=prior.subject, change=change)
    rest = _LEAD.sub("", asked + " ", count=1).strip()
    if rest == asked or not rest:
        return None  # it has to lean on the last question: "and …", "what about …"
    if (split := _split(rest)) is None:
        return None
    name, when = split
    if when and not name:
        if prior.kind in ("list", "warmer", "room", "room_range", "temp_at") or prior.current:
            return None
        if prior.kind in ("more", "longer"):
            return None
        return replace(prior, window=when)
    name = re.sub(r"^(?:in )?(?:the |my |our )", "", name)
    if (not name or name in _PRONOUN or _NOT_A_NAME.search(name) or len(name.split()) > 4
            or prior.kind in ("list", "warmer", "room", "room_range")):
        return None
    return replace(prior, subject=name, window=when or prior.window)


# --- which device ---------------------------------------------------------------------------------------------------

_FILLER = re.compile(r" (?:sensor|contact|state|plug|switch|socket)$")


def _label(value: str) -> str:
    return re.sub(r"^(?:the|my|our) ", "", clean(value))


def _fits(state, change: str) -> bool:
    if state.domain == "binary_sensor":
        return state.attributes.get("device_class") in CONTACTS and change in ("open", "closed")
    if state.domain == "cover":
        return change in ("open", "closed")
    return state.domain in SWITCHED and change in ("on", "off")


def device(hass, rt, name: str, change: str, readable: Callable[[str], bool]):
    """The one shared device with that name, or None. Two that answer to it, even a hidden one, is None."""
    name = _label(name)
    if not name:
        return None
    registry = entity_registry.async_get(hass)
    exact, loose, heaters = [], [], []
    for state in hass.states.async_all():
        if not _fits(state, change):
            continue
        entry = registry.async_get(state.entity_id)
        if state.domain == "climate" and _allowed(hass, rt, state, entry, readable):
            heaters.append(state)
        labels = {_label(label) for label in (state.name, *text_aliases(hass, entry))}
        if name in labels:
            exact.append((state, entry))
        elif _FILLER.sub("", name) in {_FILLER.sub("", label) for label in labels}:
            loose.append((state, entry))
    found = exact or loose
    if not found and name in ("heating", "central heating", "boiler", "heat"):
        chosen = [s for s in heaters if s.entity_id in (rt.options.get("heating_entities") or ())] or heaters
        return chosen[0] if len(chosen) == 1 else None
    if len(found) != 1:
        return None
    state, entry = found[0]
    return state if _allowed(hass, rt, state, entry, readable) else None


def _allowed(hass, rt, state, entry, readable, *, right_now: bool = False) -> bool:
    """Whether it may be told. A private room keeps its past to itself, but not whether its light is on right now."""
    from .llm_api import _exposed

    if entry is not None and (entry.disabled_by or entry.platform in WRAPPERS):
        return False
    if any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group", "assumed_state")):
        return False
    return (_exposed(hass, state.entity_id) and readable(state.entity_id) and visible_for_monitoring(state, True)
            and (right_now or not heating._private_area(rt, area_of(hass, state.entity_id))))


# --- what the record says -------------------------------------------------------------------------------------------

def _is_on(domain: str, value: str | None, attributes: dict[str, Any]) -> bool | None:
    """On or open, off or shut, or None when that can't be told."""
    if value in DEAD or attributes.get("restored"):
        return None
    if domain == "climate":
        if value == "off":
            return False
        action = attributes.get("hvac_action")
        return action in _ACTIVE if action else None  # set to heat isn't heating
    if domain == "media_player":
        return value in _PLAYING
    if domain == "cover":
        return value != "closed"
    return value == "on" if value in ("on", "off") else None


@dataclass(frozen=True, slots=True)
class Record:
    entity_id: str
    name: str
    start: datetime
    end: datetime
    changes: tuple[tuple[datetime, bool], ...]  # every change to on/open (True) or off/shut (False)
    seconds: float  # on or open
    known: float  # seconds the state is known for
    partial: bool
    began: datetime | None  # when the record starts, if that's inside the window
    now_on: bool | None
    since: datetime | None  # of the present state

    def times(self, on: bool) -> list[datetime]:
        return [when for when, state in self.changes if state is on]


async def _rows(hass, entity: str, start: datetime, end: datetime):
    if (recorder := active_recorder(hass, entity)) is None:
        return None
    from homeassistant.components.recorder import history

    read = partial(history.get_significant_states, hass, start, end, [entity], include_start_time_state=True,
                   significant_changes_only=False, minimal_response=False, no_attributes=False)
    try:
        async with asyncio.timeout(TIMEOUT):
            return (await recorder.async_add_executor_job(read)).get(entity) or []
    except Exception:  # noqa: BLE001 - busy or starting: the AI can still try
        return None


def _downtime(hass, start: datetime, end: datetime) -> float:
    """The longest stretch between *start* and *end* that Home Assistant wasn't recording at all."""
    from homeassistant.components.recorder.db_schema import RecorderRuns
    from homeassistant.components.recorder.util import session_scope

    with session_scope(hass=hass, read_only=True) as session:
        runs = sorted((dt_util.as_utc(run.start.replace(tzinfo=run.start.tzinfo or dt_util.UTC)),
                       dt_util.as_utc(run.end.replace(tzinfo=run.end.tzinfo or dt_util.UTC)) if run.end else end)
                      for run in session.query(RecorderRuns.start, RecorderRuns.end))
    return max((((min(after[0], end)) - max(before[1], start)).total_seconds() for before, after in zip(runs, runs[1:])), default=0)


def fold(domain: str, rows, start: datetime, end: datetime) -> dict[str, Any] | None:
    """Changes and time on between *start* and *end*. *rows* oldest first; the first may be from before."""
    changes: list[tuple[datetime, bool]] = []
    on_for = known = missing = 0.0
    state: bool | None = None  # the last one known
    at = start
    began = lost = None
    for row in [*rows, None]:
        when = end if row is None else min(max(row.last_updated, start), end)
        span = (when - at).total_seconds()
        if lost is None and state is not None:
            known += span
            on_for += span if state else 0
        if row is None:
            break
        value = _is_on(domain, row.state, row.attributes)
        at = when
        if value is None:
            if state is not None and lost is None:
                lost = when
            continue
        if state is None:
            began = when if (when - start).total_seconds() > HOLE else None
        else:
            gap = (when - lost).total_seconds() if lost is not None else 0
            if gap > HOLE:
                missing += gap
            elif gap and value is state:  # a short drop-out: it was still as it was
                known += gap
                on_for += gap if state else 0
            if value is not state and lost is not None:
                missing += HOLE + 1  # it changed while it couldn't be seen: when, and how often, isn't known
            elif value is not state and when > start:
                changes.append((when, value))
        state, lost = value, None
    if state is None:
        return None
    if lost is not None and (end - lost).total_seconds() > HOLE:
        missing += (end - lost).total_seconds()
    return {"changes": tuple(changes), "seconds": on_for, "known": known, "partial": bool(began or missing), "began": began}


async def record(hass, state, start: datetime, end: datetime) -> Record | None:
    rows = await _rows(hass, state.entity_id, start, end)
    if not rows or (found := fold(state.domain, rows, start, end)) is None:
        return None
    try:
        async with asyncio.timeout(TIMEOUT):
            down = await active_recorder(hass, state.entity_id).async_add_executor_job(_downtime, hass, start, end)
    except Exception:  # noqa: BLE001 - can't tell, so don't claim it's all there
        down = HOLE + 1
    if down > HOLE:
        found["partial"] = True
    now = hass.states.get(state.entity_id)
    on = _is_on(state.domain, now.state, now.attributes) if now else None
    since = found["changes"][-1][0] if found["changes"] and found["changes"][-1][1] is on else None
    return Record(state.entity_id, state.name, start, end, now_on=on, since=since, **found)


# --- saying it ------------------------------------------------------------------------------------------------------

_TIMES = "zero one two three four five six seven eight nine ten".split()


def times(count: int) -> str:
    return {0: "not at all", 1: "once", 2: "twice"}.get(count) or f"{_TIMES[count] if count < 11 else count} times"


def spell(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    hours, rest = divmod(minutes, 60)
    parts = [f"{hours} hour{'s' * (hours != 1)}"] if hours else []
    if rest:
        parts.append(f"{rest} minute{'s' * (rest != 1)}")
    return " and ".join(parts)


def _the(name: str) -> str:
    from .truth import _named

    return _named(name)


_PAST = {"on": "came on", "off": "went off", "open": "opened", "closed": "closed"}
_BE = {"on": "on", "off": "off", "open": "open", "closed": "closed"}


def _wanted(change: str) -> bool:
    return change in ("on", "open")


def _note(rec: Record, now: datetime) -> str:
    return f" The records only start {_say(rec.began, now)}." if rec.began else " Part of the record is missing." if rec.partial else ""


async def _answer_device(hass, rt, q: Question, readable, now: datetime) -> str | None:
    state = device(hass, rt, q.subject, q.change, readable)
    if state is None:
        return None
    name, on = _the(state.name), _wanted(q.change)
    win = window(q.window, now) if q.window else None
    if q.window and (win is None or now - win.start > LOOKBACK):
        return None
    if q.kind in ("more", "longer"):
        return await _compare_days(hass, state, name, q, now)
    rec = await record(hass, state, win.start if win else now - LOOKBACK, win.end if win else now)
    if rec is None:
        return None
    did = rec.times(on)
    least = "at least " if rec.partial else ""
    if q.kind == "last":
        if not did:
            if win is None or rec.partial:
                return None
            return f"{name} didn't {_base(q.change)} {win.said}."
        if win is None:
            return f"{name} last {_PAST[q.change]} {_say(did[-1], now)}."
        if len(did) == 1:
            return f"{name} {_PAST[q.change]} {_say(did[0], now)}."
        return f"{name} {_PAST[q.change]} {least}{times(len(did))} {win.said}: first {_say(did[0], now, win.said)}, and last {_say(did[-1], now, win.said)}."
    if q.kind == "long" and q.current:
        if rec.now_on is not on:
            return f"{name} isn't {_BE[q.change]} at the moment." if rec.now_on is not None else None
        if rec.since is None:
            return None
        return f"{name} has been {_BE[q.change]} for {spell((now - rec.since).total_seconds())}, since {_say(rec.since, now).removeprefix('at ')}."
    if q.kind == "long":
        seconds = rec.seconds if on else rec.known - rec.seconds
        if not seconds:
            return None if rec.partial else f"{name} wasn't {_BE[q.change]} {win.said}."
        word = "heating" if state.domain == "climate" and on and state.name.lower() != "heating" else _BE[q.change]
        still = f" It's {_BE[q.change]} now." if rec.now_on is on and win.end == now else ""
        return f"{name} was {word} for {least}{spell(seconds)} {win.said}.{still}{_note(rec, now)}"
    if not did:
        if rec.partial:
            return None
        lead = "No, " + name[0].lower() + name[1:] if q.kind == "did" else name
        extra = f" It's been {_BE[q.change]} the whole time." if rec.now_on is on and rec.seconds and win.end == now and on else ""
        return f"{lead} didn't {_base(q.change)} {win.said}.{extra}"
    last = _say(did[-1], now, win.said)
    if q.kind == "did":
        lead = "Yes, " + name[0].lower() + name[1:]
        tail = f", {last}" if len(did) == 1 else f", the last time {last}"
        return f"{lead} {_PAST[q.change]} {least}{times(len(did))} {win.said}{tail}.{_note(rec, now)}"
    return f"{name} {_PAST[q.change]} {least}{times(len(did))} {win.said}, {'' if len(did) == 1 else 'most recently '}{last}.{_note(rec, now)}"


def _base(change: str) -> str:
    return {"on": "come on", "off": "go off", "open": "open", "closed": "close"}[change]


async def _compare_days(hass, state, name: str, q: Question, now: datetime) -> str | None:
    today, before = window("today", now), window("yesterday", now)
    if today is None or before is None:
        return None
    a, b = await record(hass, state, today.start, today.end), await record(hass, state, before.start, before.end)
    if a is None or b is None or a.partial or b.partial:
        return None  # two part-records can't be set against each other
    on = _wanted(q.change)
    if q.kind == "longer":
        x, y = (r.seconds if on else r.known - r.seconds for r in (a, b))
        same = abs(x - y) < 60
        words = f"{name} was {_BE[q.change]} for {spell(x) if x else 'no time'} so far today and {spell(y) if y else 'no time'} yesterday."
    else:
        x, y = len(a.times(on)), len(b.times(on))
        same = x == y
        words = f"{name} {_PAST[q.change]} {times(x)} so far today and {times(y)} yesterday."
    if q.other == "compare":
        return words
    if same:
        return f"It's the same. {words}"
    return f"{'Yes' if (x > y) == (q.other != 'less') else 'No'}. {words}"


# --- rooms and temperatures -----------------------------------------------------------------------------------------

def _figure(value: float, unit: str) -> str:
    return f"{round(value, 1):g}{unit}"


def _target_thermostat(hass, rt, name, readable):
    """One configured generic/room thermostat, or a uniquely named climate entity."""
    configured = rt.options.get(CONF_HEATING_ENTITIES) or ()
    name = _label(name)
    explicit = name in _GENERIC_HEATING or bool(_ROOM_HEATING.fullmatch(name))
    if explicit and (not isinstance(configured, (list, tuple)) or not all(isinstance(eid, str) for eid in configured)):
        return True, None
    if name in _GENERIC_HEATING:
        candidates = set(configured)
    elif match := _ROOM_HEATING.fullmatch(name):
        area = heating._named_area(hass, match["room"])
        if area is None or heating._private_area(rt, area.id):
            return True, None
        candidates = {eid for eid in configured if area_of(hass, eid) == area.id}
    else:
        # Include registered climate entities with no live state in ambiguity
        # checks, and detect duplicates before restricting access.
        registry = entity_registry.async_get(hass)
        candidates = set()
        for entry in registry.entities.values():
            if entry.domain != "climate":
                continue
            st = hass.states.get(entry.entity_id)
            labels = {_label(label) for label in (entry.name, entry.original_name,
                      st.name if st else None, *text_aliases(hass, entry)) if isinstance(label, str) and label}
            if name in labels:
                candidates.add(entry.entity_id)
        candidates.update(st.entity_id for st in hass.states.async_all("climate")
                          if registry.async_get(st.entity_id) is None and _label(st.name) == name)
    if len(candidates) != 1:
        return explicit or bool(candidates), None
    entity = next(iter(candidates))
    if heating._private_area(rt, area_of(hass, entity)):
        return True, None
    source = heating._source(hass, entity, "climate", readable)
    return True, hass.states.get(source.entity) if source else None


def _answer_thermostat_target(hass, rt, q, readable, now):
    """Use only the recent reported setpoint in HA units, never imply heating is on."""
    recognised, state = _target_thermostat(hass, rt, q.subject, readable)
    if not recognised:
        return None  # e.g. the temperature setting on a non-thermostat appliance
    if state is None:
        return "I can't identify one authorised thermostat for that request."
    attrs = state.attributes
    unavailable = "I don't have a recent usable target temperature reading for that thermostat."
    if (state.state in DEAD or attrs.get("restored") or attrs.get("assumed_state")
            or not timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= heating.WARMING_STALE):
        return unavailable
    native, shown = ha_unit(hass), display_unit(hass, rt.options)

    def target(key):
        raw = attrs.get(key)
        if isinstance(raw, bool):
            return None
        value = finite_float(raw)
        if value is None or not -100 <= to_celsius(value, native) <= 100:
            return None
        # HA climate attributes use the installed system temperature unit.
        # Reject an internally inconsistent report instead of clipping it.
        low, high = finite_float(attrs.get("min_temp")), finite_float(attrs.get("max_temp"))
        if low is not None and value < low or high is not None and value > high:
            return None
        return from_celsius(to_celsius(value, native), shown)

    if state.state == "heat_cool":
        from homeassistant.components.climate.const import ClimateEntityFeature

        features = attrs.get("supported_features")
        scalar_only = (isinstance(features, int) and not isinstance(features, bool) and features >= 0
                       and bool(features & ClimateEntityFeature.TARGET_TEMPERATURE)
                       and not bool(features & ClimateEntityFeature.TARGET_TEMPERATURE_RANGE))
        # Some integrations use heat_cool as an automatic mode but advertise
        # only a scalar setting (e.g. feature mask 405). Only that declared
        # capability and the absence of both range values permit using it.
        if scalar_only:
            if attrs.get("target_temp_low") is not None or attrs.get("target_temp_high") is not None:
                return unavailable  # a contradictory/partial range is not a scalar report
        else:
            low, high = target("target_temp_low"), target("target_temp_high")
            if low is None or high is None or low > high:
                return unavailable
            return f"The thermostat last reported a target range of {_figure(low, shown)} to {_figure(high, shown)}."
    value = target("temperature")
    if value is None:
        return unavailable
    detail = " Its mode is off." if state.state == "off" else ""
    return f"The thermostat last reported a target of {_figure(value, shown)}.{detail}"


# Restrict positive activity and negative idle/cooling/off reports to coherent
# HA mode/action pairs. A contradictory report can't establish heating.
_HEAT_MODES = {"heat", "heat_cool", "auto"}
_ACTION_MODES = {
    "heating": _HEAT_MODES,
    "preheating": _HEAT_MODES,
    "cooling": {"cool", "heat_cool", "auto"},
    "idle": _HEAT_MODES | {"cool", "dry", "fan_only"},
    "off": _HEAT_MODES | {"off", "cool", "dry", "fan_only"},
}


def _answer_thermostat_activity(hass, rt, q, readable, now):
    """A fresh thermostat activity report, not a claim of measured heat output."""
    recognised, state = _target_thermostat(hass, rt, q.subject, readable)
    if not recognised:
        return None
    unavailable = "I don't have a recent usable heating activity report for that thermostat."
    if state is None:
        return "I can't identify one authorised thermostat for that request."
    from homeassistant.helpers import device_registry
    from .evidence import sensitive_reading

    entry = entity_registry.async_get(hass).async_get(state.entity_id)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    labels = (state.name, state.entity_id, getattr(entry, "name", None),
              getattr(entry, "original_name", None), getattr(device, "name", None),
              getattr(device, "name_by_user", None), *text_aliases(hass, entry))
    if ((device and heating._private_area(rt, device.area_id))
            or any(sensitive_reading(clean(label)) for label in labels if isinstance(label, str))):
        return "I can't identify one authorised thermostat for that request."
    attrs = state.attributes
    if (state.state in DEAD or attrs.get("restored") or attrs.get("assumed_state")
            or not timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= heating.WARMING_STALE):
        return unavailable
    action = attrs.get("hvac_action")
    if not isinstance(action, str) or state.state not in _ACTION_MODES.get(action, ()):
        return unavailable
    if action == "heating":
        return "The thermostat last reported actively heating."
    if action == "preheating":
        return "The thermostat last reported preheating. That doesn't confirm active heating."
    if action == "cooling":
        return "The thermostat last reported cooling, not heating."
    if action == "idle":
        return "The thermostat last reported being idle, not actively heating."
    detail = " Its mode is off." if state.state == "off" else " Its mode is still enabled."
    return "The thermostat last reported its activity was off." + detail


def room_sensor_candidates(hass, area, sensor_class) -> list[str]:
    """Potential ambient area measurements before permission or availability filtering."""
    from .glance import CHIP_WORDS, _chip

    registry = entity_registry.async_get(hass)
    found = []
    for entry in registry.entities.values():
        if (entry.domain != "sensor" or entry.entity_category
                or area_of(hass, entry.entity_id) != area.id):
            continue
        state = hass.states.get(entry.entity_id)
        classes = (entry.device_class, entry.original_device_class,
                   state.attributes.get("device_class") if state else None)
        if sensor_class not in classes:
            continue
        # Preserve the existing instant room-temperature exclusion for internal
        # device/chip/appliance readings. A missing registry-known ambient
        # sensor still counts for ambiguity, even without a current state.
        if sensor_class == "temperature":
            names = " ".join(str(value or "") for value in (entry.entity_id, entry.name, entry.original_name))
            words = names.lower().replace(".", " ").replace("_", " ").split()
            if any(word in CHIP_WORDS for word in words) or state is not None and _chip(state):
                continue
        found.append(entry.entity_id)
    return found


def _current_room_sensor(hass, rt, area, readable, now, sensor_class, *, max_age=STALE_READING):
    """One fresh, readable sensor selected by area configuration or unique device class."""
    if heating._private_area(rt, area.id):
        return None
    # An explicit sensor that is inaccessible or ambiguous must not silently be
    # replaced by a different sensor. Without a chosen sensor, require one
    # candidate before checking exposure and permissions, not one visible candidate.
    if getattr(area, f"{sensor_class}_entity_id", None):
        source = heating._room_sensor(hass, area, readable, sensor_class)
    else:
        candidates = room_sensor_candidates(hass, area, sensor_class)
        source = (heating._source(hass, candidates[0], "sensor", readable, sensor_class=sensor_class)
                  if len(candidates) == 1 else None)
    state = hass.states.get(source.entity) if source else None
    if state is None or state.attributes.get("restored") or state.attributes.get("assumed_state"):
        return None
    # Entity-specific area overrides must not expose readings from a private
    # device area. Use only the existing authorised source, never a substitute.
    from homeassistant.helpers import device_registry
    from .evidence import sensitive_reading

    entry = entity_registry.async_get(hass).async_get(state.entity_id)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    labels = (state.name, state.entity_id, getattr(entry, "name", None),
              getattr(entry, "original_name", None), getattr(device, "name", None),
              getattr(device, "name_by_user", None), *text_aliases(hass, entry))
    if (heating._private_area(rt, area_of(hass, state.entity_id))
            or device and heating._private_area(rt, device.area_id)
            or any(sensitive_reading(clean(label)) for label in labels if isinstance(label, str))):
        return None
    if not timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= max_age:
        return None
    return state


def _temperature_now(hass, rt, area, readable, now, unit, *, max_age=STALE_READING) -> float | None:
    state = _current_room_sensor(hass, rt, area, readable, now, "temperature", max_age=max_age)
    return _reading(state, unit) if state is not None else None


def _humidity_now(hass, rt, area, readable, now) -> float | None:
    # Use the same 30-minute freshness as native named room comparisons.
    state = _current_room_sensor(hass, rt, area, readable, now, "humidity", max_age=heating.WARMING_STALE)
    return percentage(state.state, state.attributes.get("unit_of_measurement")) if state is not None else None


def _answer_humidity_compare(hass, rt, q, readable, now) -> str | None:
    """Compare fresh relative humidity reports, not moisture or mould risk estimates."""
    missing = "I don't have usable humidity readings for both rooms to compare them right now."
    if q.change == "difference":
        a, b = (heating._named_area(hass, _label(name)) for name in (q.subject, q.other))
        if a is None or b is None or a.id == b.id:
            return None  # ambiguous or unknown rooms need the existing clarification
        values = [_humidity_now(hass, rt, area, readable, now) for area in (a, b)]
        if any(value is None for value in values):
            return missing
        first, second = (round(value, 1) for value in values)
        if first == second:
            return f"Both {a.name} and {b.name} last reported {_figure(first, '%')} relative humidity."
        higher = a if first > second else b
        delta = round(abs(first - second), 1)
        return (f"{a.name} is at {_figure(first, '%')} and {b.name} at {_figure(second, '%')} relative humidity. "
                f"{higher.name} is {delta:g} percentage {'point' if delta == 1 else 'points'} higher.")
    outdoor = set(rt.options.get(CONF_OUTDOOR_AREAS) or [])
    readings = [(round(value, 1), area.name) for area in area_registry.async_get(hass).async_list_areas()
                if area.id not in outdoor and (value := _humidity_now(hass, rt, area, readable, now)) is not None]
    if not readings:
        return "I don't have any usable room humidity readings to compare right now."
    if len(readings) == 1:
        value, name = readings[0]
        return f"I only have a usable humidity reading for {name}, at {_figure(value, '%')}. I can't compare rooms right now."
    extreme = (max if q.change == "highest" else min)(value for value, _ in readings)
    if len({value for value, _ in readings}) == 1:
        return f"All {len(readings)} rooms with usable readings last reported {_figure(extreme, '%')} relative humidity."
    tied = sorted(name for value, name in readings if value == extreme)
    return (f"Of the rooms I can read, {_listed(tied)} {'has' if len(tied) == 1 else 'have'} the {q.change} "
            f"relative humidity, at {_figure(extreme, '%')}.")


def _answer_conditions(hass, rt, q, readable, now) -> str | None:
    area = heating._named_area(hass, _label(q.subject))
    if area is None:
        return None  # not an area we can name uniquely; let the next route clarify
    # Never name hidden sources or infer a physical reading from an unavailable sensor.
    humidity = _humidity_now(hass, rt, area, readable, now)
    if q.change == "humidity":
        if humidity is None:
            return "I don't have a usable humidity reading for that room right now."
        return f"The last reported relative humidity in {_room(area.name)} was {_figure(humidity, '%')}."
    unit = display_unit(hass, rt.options)
    temperature = _temperature_now(hass, rt, area, readable, now, unit, max_age=heating.WARMING_STALE)
    if temperature is None and humidity is None:
        return "I don't have usable temperature or humidity readings for that room right now."
    if humidity is None:
        return (f"The last reported temperature in {_room(area.name)} was {_figure(temperature, unit)}. "
                "I don't have a usable humidity reading right now.")
    if temperature is None:
        return (f"The last reported relative humidity in {_room(area.name)} was {_figure(humidity, '%')}. "
                "I don't have a usable temperature reading right now.")
    return (f"In {_room(area.name)}, the last reported temperature was {_figure(temperature, unit)} "
            f"and relative humidity was {_figure(humidity, '%')}.")


def _reading(row, unit: str) -> float | None:
    value, raw = finite_float(row.state), row.attributes.get("unit_of_measurement")
    if value is None or raw not in (CELSIUS, FAHRENHEIT) or row.attributes.get("restored"):
        return None
    return from_celsius(to_celsius(value, raw), unit)


def _only_sensor(hass, area, readable) -> str | None:
    """The room's one temperature sensor, when Home Assistant hasn't been told which to use."""
    from .llm_api import _exposed

    registry = entity_registry.async_get(hass)
    found = [s.entity_id for s in hass.states.async_all("sensor")
             if s.attributes.get("device_class") == "temperature" and area_of(hass, s.entity_id) == area.id
             and _exposed(hass, s.entity_id) and readable(s.entity_id)
             and not getattr(registry.async_get(s.entity_id), "entity_category", None)]
    return found[0] if len(found) == 1 else None


async def _answer_room(hass, rt, q: Question, readable, now: datetime) -> str | None:
    unit = display_unit(hass, rt.options)
    areas = area_registry.async_get(hass).async_list_areas()
    if q.kind in ("room", "room_range"):
        # A whole-house room comparison follows Settings → Outdoor areas,
        # just like the dashboard. Explicitly named areas below still work.
        outdoor = set(rt.options.get(CONF_OUTDOOR_AREAS) or [])
        found = [(round(value, 1), area.name) for area in areas if area.id not in outdoor
                 and (value := _temperature_now(hass, rt, area, readable, now, unit)) is not None]
        if len(found) < 2:
            # Exact comparison: asking a model cannot fill in missing, private,
            # stale or ambiguous temperature evidence.
            if not found:
                return "I don't have any usable room temperature readings to compare right now."
            value, name = found[0]
            return (f"I only have a usable temperature reading for {name}, at {_figure(value, unit)}. "
                    "I can't compare rooms right now.")
        found.sort()
        cold, warm = found[0][0], found[-1][0]
        if q.kind == "room_range":
            if cold == warm:
                return (f"All {len(found)} rooms with usable readings report {_figure(warm, unit)} "
                        "to the nearest tenth of a degree. There's no measured difference.")
            warmest = _listed([name for value, name in found if value == warm])
            coldest = _listed([name for value, name in found if value == cold])
            return (f"Of the rooms I can read, {warmest} {'is' if sum(v == warm for v, _ in found) == 1 else 'are'} "
                    f"warmest at {_figure(warm, unit)}, and {coldest} "
                    f"{'is' if sum(v == cold for v, _ in found) == 1 else 'are'} coldest at {_figure(cold, unit)}. "
                    f"The difference is {_figure(warm - cold, unit)}.")
        # The requested extreme is only established among readable rooms.
        if q.change in _HOTTEST:
            found.reverse()
        value = found[0][0]
        tied = [name for reading, name in found if reading == value]
        if len(tied) > 1:
            return f"Of the rooms I can read, {_listed(tied)} are the {q.change}, at {_figure(value, unit)}."
        second, other = found[1]
        return (f"Of the rooms I can read, {tied[0]} is the {q.change}, at {_figure(value, unit)}. "
                f"Next is {other} at {_figure(second, unit)}.")
    area = heating._named_area(hass, _label(q.subject))
    if area is None:
        return None
    if heating._private_area(rt, area.id):
        return ("I don't have usable temperature readings for both rooms to compare them right now."
                if q.kind == "warmer" and q.change == "difference" else None)
    if q.kind == "warmer":
        other = heating._named_area(hass, _label(q.other))
        if other is None or other.id == area.id:
            return None
        a, b = (_temperature_now(hass, rt, room, readable, now, unit) for room in (area, other))
        if a is None or b is None:
            if q.change == "difference":
                return "I don't have usable temperature readings for both rooms to compare them right now."
            return None
        a, b = round(a, 1), round(b, 1)
        words = f"{area.name} is {_figure(a, unit)} and {other.name} is {_figure(b, unit)}."
        if a == b:
            return f"They're the same: both {_figure(a, unit)}."
        if q.change == "difference":
            return f"{words} {(area if a > b else other).name} is {_figure(abs(a - b), unit)} warmer."
        if q.current:
            return f"{(area if (a > b) == (q.change in ('warmer', 'hotter')) else other).name} is {q.change}. {words}"
        return f"{'Yes' if (a > b) == (q.change in ('warmer', 'hotter')) else 'No'}. {words}"
    source = heating._room_temperature(hass, area, readable)
    entity = source.entity if source else _only_sensor(hass, area, readable)
    if entity is None:
        return None
    if q.kind == "temp_at":
        return await _temperature_at(hass, area, entity, q, unit, now)
    win = window(q.window, now)
    if win is None or now - win.start > LOOKBACK:
        return None
    readings = [(value, max(row.last_updated, win.start)) for row in await _rows(hass, entity, win.start, win.end) or []
                if (value := _reading(row, unit)) is not None]
    if not readings or all(when == win.start for _, when in readings) and win.end - win.start > STALE_READING:
        return None  # one old reading isn't a day's temperatures
    value, when = (min if q.kind == "temp_low" else max)(readings, key=lambda item: item[0])
    lowest = "lowest" if q.kind == "temp_low" else "highest"
    return f"The {lowest} in {_room(area.name)} {win.said} was {_figure(value, unit)}, {_say(when, now, win.said)}."


def _room(name: str) -> str:
    return name if name.lower().startswith("the ") or "'" in name else f"the {name.lower()}"


def moment(q: Question, now: datetime) -> datetime | None:
    """The time a temp_at question is about, or None when it could be morning or afternoon."""
    clock = _clock(q.other)
    if clock is None:
        return None
    hour, minute, known = clock
    here = dt_util.as_local(now)
    day = here.date()
    if not known:
        return None  # "at 3": morning or afternoon?
    if q.window == "yesterday":
        day -= timedelta(days=1)
    elif q.window == "last night" and hour >= 12:
        day -= timedelta(days=1)
    when = _at(day, time(hour, minute), here.tzinfo)
    if when > now:
        when = _at(day - timedelta(days=1), time(hour, minute), here.tzinfo)
    return when


async def _temperature_at(hass, area, entity: str, q: Question, unit: str, now: datetime) -> str | None:
    when = moment(q, now)
    return await _temperature_when(hass, area, entity, when, unit, now) if when else None


async def _temperature_when(hass, area, entity, when, unit, now) -> str | None:
    if when > now or now - when > LOOKBACK:
        return None
    rows = [r for r in await _rows(hass, entity, when - STALE_READING, when + timedelta(seconds=1)) or [] if r.last_updated <= when]
    if not rows or (value := _reading(rows[-1], unit)) is None:
        return None
    return f"It was {_figure(value, unit)} in {_room(area.name)} {_say(when, now)}."


def _answer_list(hass, rt, q: Question, readable) -> str | None:
    registry = entity_registry.async_get(hass)
    classes = {"door": DOORS, "window": {"window"}}.get(q.subject)
    seen, found, unread = 0, [], []
    for state in hass.states.async_all("light" if classes is None else "binary_sensor"):
        if classes is not None and state.attributes.get("device_class") not in classes:
            continue
        entry = registry.async_get(state.entity_id)
        if not _allowed(hass, rt, state, entry, readable, right_now=True) or entry is not None and (entry.hidden_by or entry.entity_category):
            continue
        name = re.sub(r"\s+(sensor|contact)$", "", state.name, flags=re.I)
        if (on := _is_on(state.domain, state.state, state.attributes)) is None:
            unread.append(name)  # an unreadable device is not known to be off or shut
            continue
        seen += 1
        if on:
            found.append(name)
    if not seen:
        return f"I can't read {_listed(unread)}." if unread else None
    if not unread:
        return _list_words(q, seen, found)
    missing = f"I can't read {_listed(unread)}."
    if q.other == "all" and len(found) == (seen if _wanted(q.change) else 0):
        return f"The {q.subject}s I can read are all {q.change}, but {missing}"
    if not found and q.other != "all" and _wanted(q.change):
        return f"None of the {q.subject}s I can read are {q.change}. {missing}"
    return f"{_list_words(q, seen, found)} {missing}"


def _listed(names: list[str]) -> str:
    names = sorted(names, key=str.casefold)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def _list_words(q: Question, seen: int, found: list[str]) -> str:
    kind, verb = q.subject, q.change
    if q.other == "all" and _wanted(verb):
        if len(found) == seen:
            return f"Yes, all {seen} {kind}s are {verb}." if seen > 1 else f"Yes, the {kind} is {verb}."
        return f"No, {len(found) or 'none'} of the {seen} {kind}s {'is' if len(found) == 1 else 'are'} {verb}."
    if q.other == "all":
        if not found:
            return f"Yes, all the {kind}s are {verb}."
        verb = {"off": "on", "closed": "open"}[verb]
    if not found:
        return f"{'No, none' if q.other == 'any' else 'None'} of the {kind}s {'is' if kind == 'light' else 'are'} {verb}."
    count = _TIMES[len(found)].capitalize() if len(found) < 11 else str(len(found))
    lead = {"any": "Yes. ", "all": "No. "}.get(q.other, "")
    return f"{lead}{count} {kind}{'s' * (len(found) != 1)} {'is' if len(found) == 1 else 'are'} {verb}: {_listed(found)}."


# --- the way in -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Followup:
    question: Question
    at: datetime
    stamp: tuple
    options: Any
    speaker: str | None
    conversation: str | None


async def async_answer(hass, rt, q: Question, context, device_id=None, satellite_id=None) -> str | None:
    """The answer, or None for the next route: not allowed here, not one device, or not in the record."""
    options, stamp = rt.options, privacy_stamp(rt)

    def allowed() -> bool:
        return (rt.options is options and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT) and privacy_stamp(rt) == stamp
                and not private_history(rt, device_id, satellite_id=satellite_id)
                and history_origin(options, context, device_id, satellite_id, hass=hass))

    if not allowed():
        if q.kind == "list" and q.scope and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return ("I can't share those device readings here." if private_history(rt, device_id, satellite_id=satellite_id)
                    else "Please sign in to Home Assistant to check those device readings.")
        if (q.kind in ("room", "room_range") or q.kind == "warmer" and q.change == "difference") and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return ("I can't share that room temperature comparison here." if private_history(rt, device_id, satellite_id=satellite_id)
                    else "Please sign in to Home Assistant to compare room temperatures.")
        if q.kind == "humidity_compare" and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return ("I can't share that room humidity comparison here." if private_history(rt, device_id, satellite_id=satellite_id)
                    else "Please sign in to Home Assistant to compare room humidity.")
        if q.kind == "thermostat_activity" and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            # Use the same origin/privacy rules as other native household facts.
            return ("I can't share that heating activity reading here." if private_history(rt, device_id, satellite_id=satellite_id)
                    else "Please sign in to Home Assistant to check that heating activity.")
        if q.kind == "named_current" and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return current_facts.PRIVATE if private_history(rt, device_id, satellite_id=satellite_id) else current_facts.SIGNED_OUT
        if q.kind == "named_humidity" and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return humidity_facts.PRIVATE if private_history(rt, device_id, satellite_id=satellite_id) else humidity_facts.SIGNED_OUT
        if q.kind == "media_report" and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return media_facts.PRIVATE if private_history(rt, device_id, satellite_id=satellite_id) else media_facts.SIGNED_OUT
        if q.kind == "light_brightness" and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return light_facts.PRIVATE if private_history(rt, device_id, satellite_id=satellite_id) else light_facts.SIGNED_OUT
        if q.kind == "motion_last" and options.get(CONF_HOUSEHOLD_FACTS, DEFAULT):
            return motion_history.PRIVATE if private_history(rt, device_id, satellite_id=satellite_id) else "Please sign in to Home Assistant to look up motion history."
        return None
    from .llm_api import _entity_read_permission

    readable = await _entity_read_permission(hass, context)
    now = dt_util.utcnow()
    if q.kind == "list":
        if q.scope:
            from .scoped_states import answer as scoped_state_answer

            said = scoped_state_answer(hass, rt, q, readable, now)
        else:
            said = _answer_list(hass, rt, q, readable)
    elif q.kind == "motion_last":
        said = await motion_history.answer(hass, rt, q.subject, q.change, readable, now, context, allowed)
    elif q.kind == "room_air":
        said = room_air_facts.answer(hass, rt, q.subject, q.change, readable, now)
    elif q.kind == "named_current":
        said = current_facts.answer(hass, rt, q.subject, readable, now)
    elif q.kind == "named_humidity":
        said = humidity_facts.answer(hass, rt, q.subject, readable, now)
    elif q.kind == "media_report":
        said = media_facts.answer(hass, rt, q.subject, q.change, readable, now)
    elif q.kind == "light_brightness":
        said = light_facts.answer(hass, rt, q.subject, readable, now)
    elif q.kind == "current_power":
        said = power_facts.answer(hass, rt, q.subject, readable, now)
    elif q.kind == "thermostat_activity":
        said = _answer_thermostat_activity(hass, rt, q, readable, now)
    elif q.kind == "thermostat_target":
        said = _answer_thermostat_target(hass, rt, q, readable, now)
    elif q.kind == "humidity_compare":
        said = _answer_humidity_compare(hass, rt, q, readable, now)
    elif q.kind == "room_conditions":
        said = _answer_conditions(hass, rt, q, readable, now)
    elif q.kind in ("room", "room_range", "warmer", "temp_at", "temp_low", "temp_high"):
        said = await _answer_room(hass, rt, q, readable, now)
    else:
        said = await _answer_device(hass, rt, q, readable, now)
    return said if allowed() else None  # guest mode can come on while the record is being read


async def async_measure(hass, rt, what: str, period: str, summary: str | None, readable: Callable[[str], bool]) -> dict[str, Any] | None:
    """The same figures for the AI's history tool, for a named stretch of time. None when it isn't one device or room."""
    now = dt_util.utcnow()
    split = _split(clean(period))
    win = window(split[1], now) if split and split[1] and not split[0] else None
    if win is None:
        return {"error": f"Can't read '{period}' as a time. Use today, yesterday, this morning, last night, this week, since 15:00, "
                         "between 09:00 and 17:00, on Monday or in the last 3 hours."}
    if now - win.start > LOOKBACK:
        return None  # further back than Home Assistant's own history: the ledger has it
    unit = display_unit(hass, rt.options)
    covers = {"from": _say(win.start, now), "to": "now" if win.end == now else _say(win.end, now)}
    if summary == "temperature":
        area = heating._named_area(hass, _label(what), temperature_subject=True)
        if area is None or heating._private_area(rt, area.id):
            return None
        source = heating._room_temperature(hass, area, readable)
        entity = source.entity if source else _only_sensor(hass, area, readable)
        rows = await _rows(hass, entity, win.start, win.end) if entity else None
        readings = [(value, max(row.last_updated, win.start)) for row in rows or [] if (value := _reading(row, unit)) is not None]
        if not readings:
            return {"error": f"No temperature readings for {area.name} in that time."}
        low, high = min(readings, key=lambda r: r[0]), max(readings, key=lambda r: r[0])
        return {"room": area.name, **covers, "lowest": f"{_figure(low[0], unit)} {_say(low[1], now)}",
                "highest": f"{_figure(high[0], unit)} {_say(high[1], now)}"}
    states = [(state, change) for change in ("on", "open") if (state := device(hass, rt, what, change, readable)) is not None]
    if len(states) != 1:
        return None
    (state, change), other = states[0], None
    rec = await record(hass, state, win.start, win.end)
    if rec is None:
        return {"error": "Home Assistant has no readable history for it in that time. Say so; don't guess."}
    other = {"on": "off", "open": "closed"}[change]
    started, stopped = rec.times(True), rec.times(False)
    out: dict[str, Any] = {"device": state.name, **covers, f"times_it_{_PAST[change].replace(' ', '_')}": len(started),
                           f"total_time_{change}": spell(rec.seconds) if rec.seconds else "none",
                           f"{change}_now": rec.now_on}
    if started:
        out[f"{_PAST[change].replace(' ', '_')}"] = [_say(when, now) for when in started[-12:]]
    if stopped:
        out[f"{_PAST[other].replace(' ', '_')}"] = [_say(when, now) for when in stopped[-12:]]
    if len(started) > 12:
        out["note"] = "Only the last 12 times are listed; the count is complete."
    if rec.partial:
        out["incomplete"] = f"Part of the record is missing, so say 'at least'.{_note(rec, now) if rec.began else ''}"
    return out
