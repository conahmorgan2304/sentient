"""Check what the AI is about to say against what it was just told.

The AI looks something up, gets "opened 3 times, last at 16:40", and now and then says "twice" or "at 4:20". Here every
sentence that states a count, a time, a length of time, a temperature or a percentage is compared with that turn's own
tool results before it's spoken. Plain rules, no second AI. A figure nothing supports holds back only its own sentence:
the records are read once more (household_facts.py), and it's said with the right figure, or as not certain.

Only English, only after something was looked up, and only plain statements about what is or was. Advice, questions,
offers and plans are left alone. A device's present state is checked separately, with or without a lookup (truth.py).
Settings → Voice: "Check figures before speaking". Off: no figures are checked. Nothing extra is stored beyond the usual
voice check note.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import lru_cache
import re
from typing import Any

from homeassistant.util import dt as dt_util

CONF_FACT_CHECK = "fact_check"
DEFAULT = True
MAX_LEAVES = 6000  # a tool result bigger than this isn't walked to the end

_UNITS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: n * 10 for n, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_WORDS = re.compile(rf"\b(?:({'|'.join(_TENS)})(?:[- ]({'|'.join(list(_UNITS)[1:10])}))?|({'|'.join(_UNITS)}))\b", re.I)
_PAST_TO = re.compile(r"\b(?:(5|10|20|25)(?: minutes)?|(quarter)|(half)) (past|to) (1[0-2]|[1-9])\b", re.I)
_CLOCK = re.compile(r"\b([01]?[0-9]|2[0-3])[:.]([0-5][0-9])(?!\s*(?:°|degrees|%|per ?cent|hours|kwh|kw|litres))\s*(am|pm|a\.m\.|p\.m\.)?(?![\d:])", re.I)
_HOUR = re.compile(r"\b(1[0-2]|[1-9])\s*(am|pm|a\.m\.|p\.m\.|o'?clock)(?!\w)", re.I)
_DAYPART = r"(?:(?:this|in the|yesterday|tomorrow) (morning|afternoon|evening)|(tonight|last night|at night))\b"
# "between eight and nine this evening": hours only, and only when something says they're hours
_BETWEEN = re.compile(rf"\bbetween (1[0-2]|[1-9]) ?(am|pm|o'?clock)? and (1[0-2]|[1-9])(?: ?(am|pm|o'?clock)\b(?: {_DAYPART})?| {_DAYPART})", re.I)
# "at eight this evening", "at four thirteen", "at eight oh five": no "pm" or "o'clock" to go by
_SAID = re.compile(rf"\b(at|since|until|around|about|by|before|after) (1[0-2]|[1-9])(?: (?:(?:oh|o) ([1-9])|([1-5]\d)))?"
                   rf"(?: {_DAYPART}|(?=\s*(?:[,.;!?]|$)))", re.I)
_NAMED = re.compile(r"\b(?:at|since|until|around|about|by) (midnight|noon|midday)\b", re.I)
_TEMP = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:°\s*[CF]?|degrees?\b)", re.I)
_GAP = re.compile(r"\b(?:differ\w*|gap|apart|than|warmer|hotter|cooler|colder|higher|lower|more|less|above|below|up|down|by|rose|risen|"
                  r"fell|fallen|dropped|climbed|gained|lost|swing|spread|range)\b", re.I)
_NONE = re.compile(r"\b(?:no|nobody|nothing|none|never|not|neither|\w+n't)\b", re.I)
_DEGREES = re.compile(r"^\s*unit_of_measurement: ['\"]?°[CF]\b", re.M)  # Home Assistant's live context, one block for each device
_READING = re.compile(r"^\s*state: ['\"]?(-?\d+(?:\.\d+)?)['\"]?\s*$", re.M)
_SET_AT = re.compile(r"^\s*(?:current_|target_)?temp(?:erature)?(?:_high|_low)?: ['\"]?(-?\d+(?:\.\d+)?)['\"]?\s*$", re.M)
_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent\b)", re.I)
_LENGTH = re.compile(
    r"(?:(\d+(?:\.\d+)?)|\b(an|half an)) ?(hours?|hrs?|h)\b(?:(?: and|,)? ?(?:(\d+) ?(?:minutes?|mins?|min|m)\b|(a half)|(a quarter)))?"
    r"|(\d+) ?(?:minutes?|mins?)\b", re.I)
_TIMES = re.compile(r"\b(\d+) (?:separate |different )?times\b|\b(once|twice)\b(?! (?:it|the|you|we|i|they|he|she|that|your|a week|a day|an? )\b)", re.I)
_THINGS = re.compile(r"\b(\d+) (?:of the |of your |other |different )?(?:\w+ )?(lights?|doors?|windows?|devices?|people|visitors?|visits?|events?|"
                     r"parcels?|openings?|closings?|rooms?|sensors?|cameras?|detections?|reminders?|timers?|alarms?)\b", re.I)
_ISO = re.compile(r"\b\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:?\d\d)?")
_ROUGH = re.compile(r"\b(?:about|around|roughly|nearly|almost|just (?:over|under|before|after)|over|under|approximately|or so|ish|more than|less than)\b", re.I)
_LEAVE = re.compile(r"\?|\b(?:if|should|shall|would|could|might|may|will|i'll|we'll|it'll|let me|let's|i can|want me|usually|normally|typically|"
                    r"tomorrow|recommend|suggest|try|remember to|about to|going to|unless|every|worth|takes)\b", re.I)
_STATES = re.compile(r"\b(?:is|are|was|were|has|have|had|been|did|didn't|it's|there's|there're|that's|they're|opened|closed|shut|came|went|turned|"
                     r"switched|started|stopped|finished|ran|got|dropped|reached|rose|fell|hit|left|arrived|rang|recorded|used|\w+'s)\b", re.I)
_AT_LEAST = re.compile(r"\bat least\b", re.I)
_TOTAL = re.compile(r"\b(?:total|altogether|in all|combined|between them|overall)\b", re.I)
_KINDS_OF_THING = re.compile(r"\b(?:lights?|doors?|windows?|devices?|people|rooms?|sensors?|cameras?)$", re.I)
_OF_ONE = re.compile(r"\s+(?:for|by|with|on|from|in|at)\s+(?:the |your )?")
_AND = re.compile(r"\s*(?:,|&|,?\s*and\b|,?\s*or\b)\s*(?:the |your )?")
_IN_A_ROW = re.compile(r"(?:\b\d+(?:, and |, | and ))+$")
_SUBJECT_KEYS = ("device", "name", "friendly_name", "room", "camera", "area")
_NOT_COUNTS = {"hours", "limit", "version", "id", "battery", "surprise", "confidence", "entity_id", "device_id", "port"}
_COUNTED = re.compile(r"count|times|number|total|_used$|^all_")
# Typed counts from household_facts.async_measure, not unrelated numeric
# totals, visit-list sizes or broad ledger summaries.
_DAY_COUNT = re.compile(r"^times_it_(?:opened|closed|came_on|went_off)$")
_DAY_WORD = re.compile(r"\b(today|yesterday)\b(?! (?:morning|afternoon|evening|night)\b)", re.I)
_EVENT_COUNT = re.compile(r"\b(?:times|once|twice|openings?|closings?)\b", re.I)
_DAY_WINDOWS = {"today": ("today 00:00", "now"), "yesterday": ("yesterday 00:00", "today 00:00")}


def _day_window(when, now):
    """An exact retained full day (today so far), not just a date mentioned."""
    if isinstance(when, str):
        return when.strip().casefold() if when.strip().casefold() in _DAY_WINDOWS else None
    if not isinstance(when, tuple) or len(when) != 2:
        return None
    local = dt_util.as_local(now)

    def midnight(value):
        text = " ".join(value.casefold().split())
        if text in ("at 00:00", "today 00:00", "today at 00:00"):
            return "today"
        if text in ("yesterday 00:00", "yesterday at 00:00"):
            return "yesterday"
        parsed = dt_util.parse_datetime(text)
        if parsed is not None and parsed.tzinfo is not None:
            here = dt_util.as_local(parsed)
            if (here.hour, here.minute, here.second, here.microsecond) == (0, 0, 0, 0):
                if here.date() == local.date():
                    return "today"
                if here.date() == local.date() - timedelta(days=1):
                    return "yesterday"
        return None

    start, end = when
    first = midnight(start)
    if first == "yesterday" and midnight(end) == "today":
        return "yesterday"
    if first == "today":
        if end.strip().casefold() == "now":
            return "today"
        parsed = dt_util.parse_datetime(end)
        if (parsed is not None and parsed.tzinfo is not None
                and dt_util.as_local(parsed).date() == local.date()
                and timedelta(0) <= now - parsed <= timedelta(minutes=1)):
            return "today"
    return None


_BOUNDS = {"from", "to", "period", "record_starts", "hours"}  # what was asked for, not what happened...
_ITS_OWN = {"from", "to"}  # ...except in one row of a list, or as a figure: when a visit began, what a room warmed from
_MAY_COUNT = re.compile(r"\d|\b(?:once|twice|hour|midnight|noon|midday|half|quarter)", re.I)  # anything below can only match with one of these
_SENTENCE = re.compile(r".+?(?:[.!?]+(?=\s|$)|$)\s*", re.S)


def _digits(text: str) -> str:
    """'twenty-one degrees' -> '21 degrees'."""
    def number(m: re.Match) -> str:
        return str(_TENS[m[1].lower()] + _UNITS.get((m[2] or "zero").lower(), 0)) if m[1] else str(_UNITS[m[3].lower()])

    return _WORDS.sub(number, text.replace("’", "'"))


@dataclass(frozen=True, slots=True)
class Figure:
    kind: str  # time, between, ago, temp, percent, length, count
    values: tuple[float, ...]  # minutes of the day (both halves when am or pm isn't said), degrees, percent, minutes, number
    said: str
    start: int = 0  # offset in the digit-normalised sentence


@lru_cache(maxsize=2048)  # a list of changes repeats the same few names and times over and over
def figures(text: str) -> tuple[Figure, ...]:
    """Every count, time, length of time, temperature and percentage stated in *text*."""
    text = _digits(text)
    if not _MAY_COUNT.search(text):
        return ()
    out: list[Figure] = []

    def take(pattern: re.Pattern, make) -> None:
        nonlocal text
        def seen(m: re.Match) -> str:
            made = make(m)
            if made is None:
                return m[0]
            out.append(Figure(*made, m[0].strip(), m.start()))
            return " " * len(m[0])
        text = pattern.sub(seen, text)

    def halves(hour: int, minute: int, half: str | None, exact: bool = False) -> tuple[float, ...]:
        if half and half[0].lower() in "ap" and hour <= 12:
            return (float((hour % 12 + (12 if half[0].lower() == "p" else 0)) * 60 + minute),)
        first = hour * 60 + minute
        return (float(first),) if exact or hour > 12 or hour == 0 else (float(first % 720), float(first % 720 + 720))

    def half(part: str | None, night: str | None) -> str | None:
        """am or pm, from "this evening". "At night" and "last night" can be either."""
        return "am" if (part or "").lower() == "morning" else "pm" if part or (night or "").lower() == "tonight" else None

    def between(m: re.Match):
        known = m[4] if m[4] and m[4][0].lower() in "ap" else half(m[5] or m[7], m[6] or m[8])
        ends = halves(int(m[3]), 0, known)
        first = halves(int(m[1]), 0, m[2] if m[2] and m[2][0].lower() in "ap" else None)
        # the last such hour before the end: "between 11 and 1" goes over midnight or midday
        return ("between", tuple(x for end in ends for x in (min(first, key=lambda a: (end - a) % 1440), end)))

    def said(m: re.Match):
        if not (m[3] or m[4] or m[5] or m[6]):
            return None  # "at eight." could be anything
        if (m[3] or m[4]) and not (m[5] or m[6]) and m[1].lower() not in ("at", "since", "until"):
            return None  # "about four thirteen" with nothing to say it's a time
        return ("time", halves(int(m[2]), int(m[3] or m[4] or 0), half(m[5], m[6])))

    take(_BETWEEN, between)
    take(_SAID, said)
    take(_TEMP, lambda m: ("temp", (float(m[1]),)))
    take(_PERCENT, lambda m: ("percent", (float(m[1]),)))
    take(_PAST_TO, lambda m: ("time", tuple(
        (int(m[5]) % 12 * 60 + (1 if m[4].lower() == "past" else -1) * (int(m[1] or 0) or (15 if m[2] else 30)) + half) % 1440 for half in (0.0, 720.0))))
    take(_CLOCK, lambda m: ("time", halves(int(m[1]), int(m[2]), m[3], m[1].startswith("0"))))
    take(_HOUR, lambda m: ("time", halves(int(m[1]), 0, m[2] if m[2][0].lower() in "ap" else None)))
    take(_NAMED, lambda m: ("time", (0.0 if m[1].lower() == "midnight" else 720.0,)))

    def length(m: re.Match):
        if m[7]:
            minutes = float(m[7])
        else:
            minutes = 60 * (float(m[1]) if m[1] else 0.5 if m[2].lower().startswith("half") else 1.0)
            minutes += float(m[4] or 0) + (30 if m[5] else 0) + (15 if m[6] else 0)
        ago = re.match(r"\s*ago\b", m.string[m.end():], re.I)
        return ("ago" if ago else "length", (minutes,))

    take(_LENGTH, length)
    take(_TIMES, lambda m: ("count", (float(m[1]) if m[1] else 1.0 if m[2].lower() == "once" else 2.0,)))
    take(_THINGS, lambda m: ("count", (float(m[1]),)))
    return tuple(out)


@dataclass(slots=True)
class Evidence:
    """The figures in what a turn looked up, all together and by the thing they're about."""

    times: set[float] = field(default_factory=set)
    temps: set[float] = field(default_factory=set)
    percents: set[float] = field(default_factory=set)
    lengths: set[float] = field(default_factory=set)
    numbers: set[float] = field(default_factory=set)
    counts: set[float] = field(default_factory=set)  # numbers the tool calls a count
    # {(what was counted, the time it covers): {device: its counts}}, and counts that are for no one device: for totals
    tally: dict[tuple[str, Any], dict[str, set[float]]] = field(default_factory=dict)
    # Include missing bounds so a day-specific claim cannot borrow an
    # unscoped count. Keep separate from the existing aggregate/totals logic.
    day_counts: dict[tuple[str, str, Any], set[float]] = field(default_factory=dict)
    overall: set[float] = field(default_factory=set)
    partial: set[tuple[str, Any]] = field(default_factory=set)  # (device, time) with part of its record missing
    sizes: set[float] = field(default_factory=set)  # how long its lists are: only a guide when it gives no count
    about: dict[str, Evidence] = field(default_factory=dict)
    leaves: int = 0

    def add(self, value: Any, key: str = "") -> None:
        self._walk(value, key, [self])

    def _walk(self, value: Any, key: str, into: list[Evidence], row: bool = False, who: str | None = None, when: Any = None) -> None:
        self.leaves += 1
        if self.leaves > MAX_LEAVES:
            return
        if isinstance(value, dict):
            name = next((str(value[k]) for k in _SUBJECT_KEYS if isinstance(value.get(k), str) and value[k].strip()), None)
            if value.get("from") is not None and value.get("to") is not None:
                when = (str(value["from"]), str(value["to"]))
            elif isinstance(value.get("period"), str):
                when = value["period"]
            if name and len(into) < 3:
                who = _name(name)
                into = [*into, self.about.setdefault(who, Evidence())]
                if value.get("incomplete"):
                    self.partial.add((who, when))
            if str(value.get("unit_of_measurement") or value.get("unit") or "").strip() in ("°C", "°F"):
                for shown in (value.get("state"), value.get("value")):
                    if isinstance(shown, (str, int, float)) and re.fullmatch(r"-?\d+(?:\.\d+)?", str(shown).strip()):
                        for each in into:
                            each.temps.add(float(shown))
            for k, v in value.items():
                if k in _BOUNDS and not (k in _ITS_OWN and (row or not isinstance(v, str))):
                    continue
                self._walk(v, str(k), into, row, who, when)
        elif isinstance(value, (list, tuple)):
            for each in into:
                each.sizes.add(float(len(value)))
            for v in value:
                self._walk(v, key, into, True, who, when)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (int, float)):
            for each in into:
                each._number(float(value), key.lower())
            if who is not None and _DAY_COUNT.fullmatch(key.lower()):
                bucket = self.day_counts.setdefault((key.lower(), who, when), set())
                number = float(value)
                if number >= 0 and number.is_integer():
                    bucket.add(number)
            if key.lower() not in _NOT_COUNTS and _COUNTED.search(key.lower()):
                if who is None:
                    self.overall.add(float(value))
                elif when is not None:
                    self.tally.setdefault((key.lower(), when), {}).setdefault(who, set()).add(float(value))
        else:
            for each in into:
                each._text(str(value), key.lower())

    def _number(self, value: float, key: str) -> None:
        if value > 1e9:
            self._moment(dt_util.utc_from_timestamp(value / (1000 if value > 1e12 else 1)))
        elif key.endswith(("seconds", "_s")):
            self.lengths.add(value / 60)
        elif key.endswith("minutes"):
            self.lengths.add(value)
        elif key == "brightness":
            self.percents.add(value / 2.55)
        elif key.endswith("_hours"):
            self.lengths.add(value * 60)
        elif key not in _NOT_COUNTS:
            self.numbers.add(value)
            if "temperature" in key:
                self.temps.add(value)
            if _COUNTED.search(key):
                self.counts.add(value)
        elif key == "battery":
            self.percents.add(value)

    def _moment(self, when: datetime) -> None:
        local = dt_util.as_local(when)
        self.times.add(float(local.hour * 60 + local.minute))

    def _text(self, value: str, key: str = "") -> None:
        for match in _ISO.finditer(value):
            if (when := dt_util.parse_datetime(match[0])) is not None:
                self._moment(when if when.tzinfo else when.replace(tzinfo=dt_util.get_default_time_zone()))
        value = _ISO.sub(" ", value)
        if "temp" in value or "°" in value:
            for block in re.split(r"^- ", value, flags=re.M):  # the reading and its unit are on lines of their own
                self.temps.update(float(n) for n in _SET_AT.findall(block))
                if _DEGREES.search(block):
                    self.temps.update(float(n) for n in _READING.findall(block))
        rest = _digits(value)
        for found in figures(value):
            rest = rest.replace(found.said, " ", 1)
            {"time": self.times, "between": self.times, "temp": self.temps, "percent": self.percents, "length": self.lengths, "ago": self.lengths,
             "count": self.numbers}[found.kind].update(found.values)
        if key not in _NOT_COUNTS:
            for number in re.findall(r"(?<![\w:.-])-?\d+(?:\.\d+)?(?![\w:-])", rest):
                self._number(float(number), key)

    def totals(self, names: Iterable[str] = ()) -> set[float]:
        """What the counts come to: several devices over the same time, or one device over times that follow on from each
        other. Only whole records and one count for each are added up. No *names*: everything that was looked up."""
        names, out = set(names), set()
        periods: dict[tuple[str, str], dict[Any, float]] = {}
        for (key, when), by in self.tally.items():
            sure = {name: next(iter(n)) for name, n in by.items() if len(n) == 1 and (name, when) not in self.partial}
            wanted = names or set(by)
            if len(wanted) > 1 and wanted <= set(sure):
                out.add(sum(sure[name] for name in wanted))
            for name, count in sure.items():
                if isinstance(when, tuple) and (not names or names == {name}):
                    periods.setdefault((key, name), {})[when] = count
        for spans in periods.values():
            firsts = [w for w in spans if not any(other[1] == w[0] for other in spans)]
            if len(spans) < 2 or len(firsts) != 1:
                continue
            at, seen = firsts[0], []
            while at is not None and at not in seen:
                seen.append(at)
                at = next((w for w in spans if w[0] == at[1]), None)
            if len(seen) == len(spans):
                out.add(sum(spans.values()))
        return out

    def supports(self, figure: Figure, *, rough: bool, now: datetime) -> bool:
        if figure.kind == "between":
            slack = 15 if rough else 5
            return any((t - start + slack) % 1440 <= (end - start) % 1440 + 2 * slack
                       for start, end in zip(figure.values[::2], figure.values[1::2]) for t in self.times)
        return any(self._one(figure.kind, value, rough, now) for value in figure.values)

    def _one(self, kind: str, value: float, rough: bool, now: datetime) -> bool:
        if kind == "count":
            pool = self.counts or self.numbers | self.sizes
            return value in pool or rough and any(
                abs(value - n) <= max(1, 0.1 * n) for n in pool)
        if kind == "temp":
            return any(abs(value - n) <= (1.5 if rough else 0.55) for n in self.temps | self.numbers)
        if kind == "percent":
            return any(abs(value - n) <= (5 if rough else 1) for n in self.percents | self.numbers)
        if kind == "time":
            slack = 15 if rough else 7 if value % 30 == 0 else 3 if value % 5 == 0 else 1
            return any(min(d := abs(value - t), 1440 - d) <= slack for t in self.times)
        local = dt_util.as_local(now)
        clock = local.hour * 60 + local.minute
        slack = max(2, value * (0.2 if rough else 0.06))
        since = {(clock - t) % 1440 for t in self.times}
        if kind == "ago":
            return any(abs(value - s) <= slack for s in since | self.lengths)
        if any(abs(value - n) <= slack for n in self.lengths | since):
            return True
        return any(abs(value - (a - b) % 1440) <= 2 for a in self.times for b in self.times if a != b)

    def apart(self, figure: Figure, rough: bool) -> bool:
        """A stated number of degrees is how far apart two of the temperatures are."""
        value = abs(figure.values[0])
        slack = 0.55 if rough or value == int(value) else 0.15  # "nine degrees" for 8.8
        return any(abs(value - (a - b)) <= slack for a in self.temps for b in self.temps if a > b)

    def has(self, kind: str) -> bool:
        return bool({"count": self.numbers | self.sizes, "temp": self.temps | self.numbers, "percent": self.percents | self.numbers,
                     "time": self.times, "between": self.times, "ago": self.times | self.lengths, "length": self.lengths | self.times}[kind])


def _name(value: str) -> str:
    value = re.sub(r"[^\w' ]", " ", value.casefold().replace("’", "'"))
    return re.sub(r"\s+(?:sensor|contact|state)$", "", " ".join(value.split()).removeprefix("the "))


class Checker:
    """One voice turn: what it was told, and whether each sentence keeps to it."""

    def __init__(self, asked: str = "") -> None:
        self.evidence = Evidence()
        self.looked = False
        self.asked = Evidence()
        self.asked._text(asked)
        self._question = _name(asked)
        self.background = Evidence()
        self._read: set[str] = set()

    def told(self, payload: Any, *, looked: bool = True) -> None:
        """What a tool gave back. One that only did something (*looked* False) adds its figures, but isn't a lookup: a
        remark beside "I've turned it on" has nothing to be held against."""
        self.evidence.add(payload)
        self.looked = self.looked or looked

    def knows(self, texts: Iterable[str]) -> None:
        """The instructions and the conversation so far: a time or a temperature given there is a fair one to repeat."""
        for text in texts:
            if text and text not in self._read:
                self._read.add(text)
                self.background._text(text)

    @staticmethod
    def _day_for(sentence, counts, figure):
        """Bind explicit days to counts, only when the clause order is clear."""
        spoken = _digits(sentence).casefold()
        days = [m for m in _DAY_WORD.finditer(spoken)
                if not re.search(r"\b(?:since|before|after|until|from) $", spoken[:m.start()])]
        events = sorted((f for f in counts if _EVENT_COUNT.search(f.said)), key=lambda f: f.start)
        if not days or figure not in events:
            return None
        unique = tuple(dict.fromkeys(m[1] for m in days))
        if len(unique) == 1:
            return unique
        if len(events) == 1 and _TOTAL.search(spoken):
            return unique
        if len(days) != 2:
            return ()
        if len(events) not in (2, 3):
            return ()
        pairs = list(zip(days, events[:2]))
        ends = [max(m.end(), f.start + len(f.said)) for m, f in pairs]
        begins = [min(m.start(), f.start) for m, f in pairs]
        if ends[0] > begins[1] and not re.search(r"\brespectively\b", spoken):
            return ()
        if len(events) == 3:
            last = events[-1]
            if last.start < ends[1] or not _TOTAL.search(spoken[ends[1]:]):
                return ()
            if figure is last:
                return unique
        return (days[events.index(figure)][1],)

    def _day_projection(self, days, now, *, lower_bound=False):
        """Only non-conflicting typed records with the exact matching window."""
        out = Evidence()
        buckets = {}
        incomplete = set()
        for (key, who, when), values in self.evidence.day_counts.items():
            day = _day_window(when, now)
            if day not in days:
                continue
            scope = key, who, day
            buckets.setdefault(scope, set()).update(values)
            if (who, when) in self.evidence.partial:
                incomplete.add(scope)
        for (key, who, day), values in buckets.items():
            if len(values) != 1 or not lower_bound and (key, who, day) in incomplete:
                continue
            value = next(iter(values))
            about = out.about.setdefault(who, Evidence())
            about.counts.add(value)
            about.numbers.add(value)
            out.counts.add(value)
            out.numbers.add(value)
            out.tally.setdefault((key, _DAY_WINDOWS[day]), {}).setdefault(who, set()).add(value)
        return out

    def _day_result(self, sentence, named, counts, figure, rough, total, now):
        """True/False if exact history-day evidence governs this claim; None otherwise."""
        subjects = {who for _, who, _ in self.evidence.day_counts}
        if not subjects:
            return None
        # Do not apply the narrow measured-history rule to unrelated device or
        # object counts in mixed replies. An unnamed count can use the single
        # measured device, or a clearly stated aggregate of measured devices.
        if named and not set(named) <= subjects:
            return None
        days = self._day_for(sentence, counts, figure)
        if days is None:
            return None
        if not days:
            return False
        if not named:
            asked = [who for who in subjects if re.search(rf"\b{re.escape(who)}\b", self._question)]
            if len(asked) == 1:
                named = asked
            elif len(subjects) == 1:
                named = list(subjects)
            elif not total:
                return False
            # A sentence naming an unlooked-up device cannot borrow the
            # sole device's history. Pronouns and terse count fragments are
            # fine; an explicit different subject is not.
            head = _name(sentence)
            if (change := _DO.search(head)) and change.start() > 0:
                subject = re.sub(r"\b(?:today|yesterday|has|have|had|was|were|is|been|only|also|last)\b", "", head[:change.start()]).strip()
                if subject and subject not in {"it", "they", "that", "this", "there"} and not any(
                        re.search(rf"\b{re.escape(who)}\b", subject) or "".join(who.split()) == "".join(subject.split())
                        for who in subjects):
                    return None if total else False
        # A lower bound is supportable from a matching partial count, but
        # never from the other day, a missing window or contradictory results.
        lower_bound = bool(_AT_LEAST.search(sentence))
        projection = self._day_projection(days, now, lower_bound=lower_bound)
        if len(days) > 1:
            # Explicit combined-day total must come from both adjacent
            # complete records, not one day's equal-looking count.
            if not total or lower_bound:
                return False
            wanted = named or list(subjects)
            for key, _ in projection.tally:
                rows = [projection.tally.get((key, _DAY_WINDOWS[day]), {}) for day in days]
                if all(all(who in row for who in wanted) for row in rows):
                    amount = sum(next(iter(row[who])) for row in rows for who in wanted)
                    if amount in figure.values:
                        return True
            return False
        if lower_bound and len(named) == 1:
            pool = projection.about.get(named[0], Evidence()).counts
            return bool(pool) and any(value <= n for value in figure.values for n in pool)
        if len(named) > 1:
            if any(name not in projection.about for name in named):
                return False
            return figure not in self._misplaced(sentence, named, counts, rough, total, now, evidence=projection)
        if total and self._adds_up(sentence, named, counts, figure, evidence=projection):
            return True
        if len(named) == 1:
            return projection.about.get(named[0], Evidence()).supports(figure, rough=rough, now=now)
        return False

    def day_bound(self, sentence, figure):
        """Whether this exact history-day count is being checked, for a recheck."""
        named = [name for name in self.evidence.about if len(name) > 2 and re.search(rf"\b{re.escape(name)}\b", _name(sentence))]
        named = [name for name in named if not any(name != other and name in other for other in named)]
        counts = [f for f in figures(sentence) if f.kind == "count"]
        return self._day_result(sentence, named, counts, figure, bool(_ROUGH.search(sentence)),
                                bool(_TOTAL.search(sentence)), dt_util.utcnow()) is not None

    def doubtful(self, sentence: str, now: datetime | None = None) -> list[Figure]:
        """The figures in *sentence* that nothing looked up supports."""
        if not self.looked or _LEAVE.search(sentence) or (
                not _STATES.search(sentence) and not (self.evidence.day_counts and _DAY_WORD.search(sentence))):
            return []
        now = now or dt_util.utcnow()
        low = _name(sentence)
        named = [name for name in self.evidence.about if len(name) > 2 and name in low and re.search(rf"\b{re.escape(name)}\b", low)]
        named = [name for name in named if not any(name != other and name in other for other in named)]
        rough, total = bool(_ROUGH.search(sentence)), bool(_TOTAL.search(sentence))
        out = []
        stated = figures(sentence)
        counts = [figure for figure in stated if figure.kind == "count"]
        misplaced = self._misplaced(sentence, named, counts, rough, total, now) if len(named) > 1 and any(
            self.evidence.about[name].counts for name in named) else None
        for figure in stated:
            if figure.kind == "count":
                day = self._day_result(sentence, named, counts, figure, rough, total, now)
                if day is not None:
                    if not day:
                        out.append(figure)
                    continue
                if _AT_LEAST.search(sentence):
                    continue
                if misplaced is not None:
                    if figure in misplaced:
                        out.append(figure)
                    continue
                if total and self._adds_up(sentence, named, counts, figure):
                    continue
            if figure.kind == "between" and _NONE.search(sentence):
                continue  # "nobody came between eight and nine": there's nothing in those hours to find
            if figure.kind == "temp" and _GAP.search(sentence) and self.evidence.apart(figure, rough):
                continue  # "8.8 degrees warmer than the kitchen": worked out from two readings
            own = self.evidence.about[named[0]] if len(named) == 1 else None
            if own is not None and own.has(figure.kind) and (not total or figure.kind == "count"):
                if not own.supports(figure, rough=rough, now=now):
                    out.append(figure)
                continue
            if self.evidence.supports(figure, rough=rough, now=now) or self.asked.supports(figure, rough=False, now=now):
                continue
            if figure.kind != "count" and self.background.supports(figure, rough=rough, now=now):
                continue
            out.append(figure)
        return out

    def _adds_up(self, sentence: str, named: list[str], counts: list[Figure], figure: Figure, *, evidence=None) -> bool:
        """A stated total, with one device named or none. "The kitchen light came on 43 times in total" is about that light
        alone; "it came on 32 times, so 43 times in total" and "43 times, with the kitchen light" are about all of them."""
        evidence = self.evidence if evidence is None else evidence
        right = evidence.totals(named) if named else evidence.totals() | evidence.overall
        if len(asked := {name for name in evidence.about if len(name) > 2 and re.search(rf"\b{re.escape(name)}\b", self._question)}) > 1:
            right |= evidence.totals(asked)
        if named and (counts[0] is not figure or min(self._places(sentence, named), default=(0,))[0] > figure.start):
            right |= evidence.totals() | evidence.overall
            if len(counts) > 1 and counts[0] is figure:
                right |= evidence.counts  # "it came on 32 times, so with the kitchen light that's 43 in total"
        return any(value in right for value in figure.values)

    @staticmethod
    def _places(sentence: str, named: Iterable[str]) -> list[tuple[int, int, str]]:
        """Where each device is named, by the offsets figures() uses."""
        spoken = _digits(sentence).casefold()
        return sorted((m.start(), m.end(), name) for name in named for m in re.finditer(rf"\b{re.escape(_digits(name))}\b", spoken))

    def _misplaced(self, sentence: str, named: list[str], counts: list[Figure], rough: bool, total: bool, now: datetime,
                   *, evidence=None) -> list[Figure]:
        """The counts in a sentence about several devices that aren't the count of the one they're said of, nor their total."""
        evidence = self.evidence if evidence is None else evidence
        spoken, places = _digits(sentence).casefold(), self._places(sentence, named)
        sums = evidence.totals(named) | (evidence.overall if total else set())

        def fits(figure: Figure, name: str) -> bool:
            about = evidence.about[name]
            return bool(about.counts) and about.supports(figure, rough=rough, now=now)

        def right(figure: Figure) -> bool:
            if total and any(value in sums for value in figure.values):
                return True
            if _KINDS_OF_THING.search(figure.said):  # "2 lights": how many of them, not how often
                return figure.values[0] == len(named) or evidence.supports(figure, rough=rough, now=now)
            if not places:
                return any(fits(figure, name) for name in named)
            after = _OF_ONE.match(spoken, figure.start + len(figure.said))
            if after and (name := next((n for start, _, n in places if start == after.end()), None)):
                return fits(figure, name)  # "11 times for the kitchen light"
            before = [place for place in places if place[1] <= figure.start]
            if not before:
                return fits(figure, places[0][2])
            together = [before[-1]]  # "the kitchen light and the hallway light"
            for place in reversed(before[:-1]):
                if not _AND.fullmatch(spoken[place[1]:together[0][0]]):
                    break
                together.insert(0, place)
            names = [name for _, _, name in together]
            if len(names) > 1:
                following = min((start for start, _, _ in places if start > figure.start), default=len(spoken))
                these = [c for c in counts if together[-1][1] <= c.start < following]
                if (row := _IN_A_ROW.search(spoken[:figure.start])) and len(numbers := re.findall(r"\d+", row[0])) + 1 == len(names):
                    return all(float(n) in evidence.about[name].counts for n, name in zip(numbers, names)) and fits(figure, names[-1])
                if len(these) == len(names):  # "... came on 11 times and 32 times"
                    return fits(figure, names[these.index(figure)])
                return not total and (any(value in sums for value in figure.values) or all(fits(figure, name) for name in names))
            if re.search(r"\b(?:each|both)\b", spoken):
                return all(fits(figure, name) for name in named)
            if re.search(r"\bit\b", spoken[before[-1][1]:figure.start]):
                return any(fits(figure, name) for name in named)  # whichever "it" is
            than = len(before) > 1 and re.search(r"\bthan (?:the |your )?$", spoken[before[-2][1]:before[-1][0]])
            return fits(figure, names[0]) or bool(than) and fits(figure, before[-2][2])

        return [figure for figure in counts if not right(figure)]


def sentences(text: str) -> list[str]:
    """Each sentence with the space after it, so they join back to exactly *text*. "19.5" and "16.40" aren't ends."""
    return _SENTENCE.findall(text)


UNSURE = {"count": "I can't confirm the exact number.", "time": "I can't confirm the exact time.", "between": "I can't confirm the exact time.",
          "ago": "I can't confirm exactly how long ago.",
          "length": "I can't confirm exactly how long.", "temp": "I can't confirm the exact temperature.",
          "percent": "I can't confirm the exact percentage."}
_DO = re.compile(r"\b(?P<open>open(?:ed|ings?)?)\b|\b(?P<closed>clos(?:ed?|ings?)|shut)\b|\b(?P<off>(?:went|turned|switched|been|was|is) off|stopped)\b|"
                 r"\b(?P<on>(?:came|went|turned|switched|been|was|is|ran|running) on|started|used|on|ran|running)\b", re.I)
_LOW = re.compile(r"\b(?:dropped|fell|got down|down to|lowest|coldest|coolest|minimum)\b", re.I)
_HIGH = re.compile(r"\b(?:reached|rose|hit|got up|up to|highest|warmest|hottest|maximum|peaked)\b", re.I)


def as_question(sentence: str, asked: str, figure: Figure, about: Iterable[str] = ()):
    """The question whose answer *sentence* claims to be, for one more look at the records. None when it isn't clear.
    *about* are the things that were looked up: with just one, "it" is that."""
    from . import household_facts as facts

    if figure.kind == "count" and sum(bool(re.search(rf"\b{re.escape(name)}\b", _name(sentence)))
                                     for name in about) > 1:
        return None  # no single-device recheck can establish a compound count
    before = facts.requested(asked)
    kinds = {"count": ("count", "did", "more"), "time": ("last",), "between": ("last",), "ago": ("last",), "length": ("long", "longer"),
             "temp": ("temp_at", "temp_low", "temp_high", "warmer", "room")}
    if before is not None and before.kind in kinds.get(figure.kind, ()):
        return before
    text = facts.clean(sentence)
    # "open since nine" and "between two and four" are the claim itself, not the day it's about
    named = facts._WINDOW.search(text)
    if named and (named["since"] or named["a"]):
        text, named = f"{text[:named.start()]} {text[named.end():]}", None
    when = named or facts._WINDOW.search(facts.clean(asked))
    words = when[0] if when else ""
    if named:
        text = f"{text[:named.start()]} {text[named.end():]}"
    text = re.sub(r"^(?:(?:yes|no|well|so|in total|altogether|overall|and|then) )+", "", " ".join(text.split()))
    known = list(about)
    only = known[0] if len(known) == 1 else before.subject if before else ""
    if figure.kind == "temp":
        room = next((name for name in known if re.search(rf"\b{re.escape(name)}\b", text)), only)
        kind = "temp_low" if _LOW.search(sentence) else "temp_high" if _HIGH.search(sentence) else ""
        return facts.Question(kind, room, window=words) if kind and room and words else None
    change = _DO.search(text)
    if change is None or figure.kind not in ("count", "time", "between", "ago", "length") or figure.kind in ("count", "length") and not words:
        return None
    head = re.match(r"(?:the |your |our )?(?P<name>[\w' ]{2,40}?) (?:has |was |is |have |been |last |also |only |then |first )*" +
                    re.escape(change[0].casefold()), text)
    name = head["name"] if head else only
    if not name or name in facts._PRONOUN or name in ("there", "that", "it's", "it was") or re.match(r"(?:it|they)\b", name):
        name = only
    if not name:
        return None
    return facts.Question({"count": "count", "length": "long"}.get(figure.kind, "last"), name, change.lastgroup, words)


async def async_check(hass, checker: Checker, text: str, asked: str, ask, keep: Iterable[str] = ()) -> tuple[str, list[dict[str, str]]]:
    """(*text* with each unsupported sentence put right or left as uncertain, [{said, fixed}]). *ask* reads the records
    for a question and may return None. *keep* are sentences already heard, which stay as they were."""
    from . import truth

    heard = {" ".join(s.split()) for s in keep}
    out: list[str] = []
    fixes: list[dict[str, str]] = []
    asked_already: set[Any] = set()
    for sentence in sentences(text):
        plain = " ".join(sentence.split())
        doubtful = [] if plain in heard or truth.confirmed(hass, plain) else checker.doubtful(sentence)
        if not doubtful:
            out.append(sentence)
            continue
        said = None
        day_bound = checker.day_bound(sentence, doubtful[0])
        # One recheck cannot establish a compound multi-day statement.
        question = (None if day_bound and len({m[1].casefold() for m in _DAY_WORD.finditer(sentence)}) > 1
                    else as_question(plain, asked, doubtful[0], checker.evidence.about))
        if question is not None and question not in asked_already:
            asked_already.add(question)  # one different look, never a second go at the same one
            said = await ask(question)
            if said:
                record = Checker(asked)
                record.told(said)
                if not day_bound and not record.doubtful(plain):
                    out.append(sentence)  # the records agree with it after all
                    continue
        said = said or UNSURE[doubtful[0].kind]
        if said in (s.strip() for s in out):
            fixes.append({"said": plain, "fixed": ""})
            continue
        if out and re.fullmatch(r"(?:yes|yep|yeah|no|nope)[.!,]?", out[-1].strip(), re.I) and said.startswith(("Yes", "No")):
            out.pop()
        fixes.append({"said": plain, "fixed": said})
        out.append(said + (sentence[len(sentence.rstrip()):] or ""))
    return ("".join(out).strip(), fixes) if fixes else (text, [])
