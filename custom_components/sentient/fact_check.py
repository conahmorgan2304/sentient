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
from datetime import datetime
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
_NAMED = re.compile(r"\b(?:at|since|until|around|about|by) (midnight|noon|midday)\b", re.I)
_TEMP = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:°\s*[CF]?|degrees?\b)", re.I)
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
_SUBJECT_KEYS = ("device", "name", "friendly_name", "room", "camera", "area")
_NOT_COUNTS = {"hours", "limit", "version", "id", "battery", "surprise", "confidence", "entity_id", "device_id", "port"}
_COUNTED = re.compile(r"count|times|number|total|_used$|^all_")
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
    kind: str  # time, ago, temp, percent, length, count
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
    counts_by_key: dict[str, set[float]] = field(default_factory=dict)
    count_windows: set[tuple[str | None, str | None]] = field(default_factory=set)
    incomplete: bool = False
    sizes: set[float] = field(default_factory=set)  # how long its lists are: only a guide when it gives no count
    about: dict[str, Evidence] = field(default_factory=dict)
    leaves: int = 0

    def add(self, value: Any, key: str = "") -> None:
        self._walk(value, key, [self])

    def _walk(self, value: Any, key: str, into: list[Evidence], row: bool = False) -> None:
        self.leaves += 1
        if self.leaves > MAX_LEAVES:
            return
        if isinstance(value, dict):
            name = next((str(value[k]) for k in _SUBJECT_KEYS if isinstance(value.get(k), str) and value[k].strip()), None)
            if name and len(into) < 3:
                subject = self.about.setdefault(_name(name), Evidence())
                subject.count_windows.add(tuple(str(value[k]) if value.get(k) is not None else None for k in ("from", "to")))
                subject.incomplete |= bool(value.get("incomplete"))
                into = [*into, subject]
            for k, v in value.items():
                if k in _BOUNDS and not (k in _ITS_OWN and (row or not isinstance(v, str))):
                    continue
                self._walk(v, str(k), into, row)
        elif isinstance(value, (list, tuple)):
            for each in into:
                each.sizes.add(float(len(value)))
            for v in value:
                self._walk(v, key, into, True)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (int, float)):
            for each in into:
                each._number(float(value), key.lower())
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
            if _COUNTED.search(key):
                self.counts.add(value)
                self.counts_by_key.setdefault(key, set()).add(value)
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
        rest = _digits(value)
        for found in figures(value):
            rest = rest.replace(found.said, " ", 1)
            {"time": self.times, "temp": self.temps, "percent": self.percents, "length": self.lengths, "ago": self.lengths,
             "count": self.numbers}[found.kind].update(found.values)
        if key not in _NOT_COUNTS:
            for number in re.findall(r"(?<![\w:.-])-?\d+(?:\.\d+)?(?![\w:-])", rest):
                self._number(float(number), key)

    def supports(self, figure: Figure, *, rough: bool, now: datetime, total: bool = False) -> bool:
        return any(self._one(figure.kind, value, rough, now, total) for value in figure.values)

    def _one(self, kind: str, value: float, rough: bool, now: datetime, total: bool) -> bool:
        if kind == "count":
            pool = self.counts or self.numbers | self.sizes
            return value in pool or rough and any(
                abs(value - n) <= max(1, 0.1 * n) for n in pool)
        if kind == "temp":
            return any(abs(value - n) <= (1.5 if rough else 0.55) for n in self.temps | self.numbers) or any(
                abs(value - abs(a - b)) <= 0.15 for a in self.temps for b in self.temps if a != b)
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

    def has(self, kind: str) -> bool:
        return bool({"count": self.numbers | self.sizes, "temp": self.temps | self.numbers, "percent": self.percents | self.numbers,
                     "time": self.times, "ago": self.times | self.lengths, "length": self.lengths | self.times}[kind])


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

    def doubtful(self, sentence: str, now: datetime | None = None) -> list[Figure]:
        """The figures in *sentence* that nothing looked up supports."""
        if not self.looked or _LEAVE.search(sentence) or not _STATES.search(sentence):
            return []
        now = now or dt_util.utcnow()
        low = _name(sentence)
        named = [name for name in self.evidence.about if len(name) > 2 and name in low and re.search(rf"\b{re.escape(name)}\b", low)]
        named = [name for name in named if not any(name != other and name in other for other in named)]
        rough, total = bool(_ROUGH.search(sentence)), bool(_TOTAL.search(sentence))
        out = []
        stated = figures(sentence)
        # Explicit history counts describe individual devices. Do not borrow a different
        # device's number just because both names occur in the same sentence.
        scoped = {name: self.evidence.about[name] for name in named}
        count_scoped = len(scoped) > 1 and any(item.counts for item in scoped.values())
        spoken = _digits(sentence).casefold()
        positions = sorted((m.start(), m.end(), name) for name in scoped
                           for m in re.finditer(rf"\b{re.escape(_digits(name))}\b", spoken))
        count_figures = [figure for figure in stated if figure.kind == "count"]
        totals = set()
        windows = set.union(*(item.count_windows for item in scoped.values())) if scoped else set()
        if (total and count_scoped and len(count_figures) == 1 and len(windows) == 1
                and all(start is not None and end is not None for start, end in windows)
                and all(item.counts and not item.incomplete for item in scoped.values())):
            # Sum only one explicit, same-kind count per distinct named device.
            common = set.intersection(*(set(item.counts_by_key) for item in scoped.values()))
            for key in common:
                values = [item.counts_by_key[key] for item in scoped.values()]
                if all(len(value) == 1 for value in values):
                    totals.add(sum(next(iter(value)) for value in values))
        for figure in stated:
            if figure.kind == "count" and count_scoped:
                if total and len(count_figures) == 1:
                    if not any(value in totals for value in figure.values):
                        out.append(figure)
                    continue
                if len(count_figures) == 1:
                    # A single number describing more than one device is ambiguous
                    # unless it explicitly applies to each of them.
                    if not re.search(r"\beach\b", sentence, re.I) or not all(
                        item.counts and item.supports(figure, rough=rough, now=now) for item in scoped.values()
                    ):
                        out.append(figure)
                    continue
                previous = [name for _, end, name in positions if end <= figure.start]
                if not previous or not scoped[previous[-1]].counts or not scoped[previous[-1]].supports(figure, rough=rough, now=now):
                    out.append(figure)
                continue
            if figure.kind == "count" and _AT_LEAST.search(sentence):
                continue
            own = self.evidence.about[named[0]] if len(named) == 1 else None
            if own is not None and own.has(figure.kind) and (not total or figure.kind == "count"):
                if not own.supports(figure, rough=rough, now=now):
                    out.append(figure)
                continue
            if self.evidence.supports(figure, rough=rough, now=now, total=total) or self.asked.supports(figure, rough=False, now=now):
                continue
            if figure.kind != "count" and self.background.supports(figure, rough=rough, now=now):
                continue
            out.append(figure)
        return out


def sentences(text: str) -> list[str]:
    """Each sentence with the space after it, so they join back to exactly *text*. "19.5" and "16.40" aren't ends."""
    return _SENTENCE.findall(text)


UNSURE = {"count": "I can't confirm the exact number.", "time": "I can't confirm the exact time.", "ago": "I can't confirm exactly how long ago.",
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
    kinds = {"count": ("count", "did", "more"), "time": ("last",), "ago": ("last",), "length": ("long", "longer"),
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
    if change is None or figure.kind not in ("count", "time", "ago", "length") or figure.kind in ("count", "length") and not words:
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
        question = as_question(plain, asked, doubtful[0], checker.evidence.about)
        if question is not None and question not in asked_already:
            asked_already.add(question)  # one different look, never a second go at the same one
            said = await ask(question)
            if said:
                record = Checker(asked)
                record.told(said)
                if not record.doubtful(plain):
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
