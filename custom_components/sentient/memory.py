"""Long-term memory for Sentient.

Memories are short, durable facts ("the rabbits live in the hutch by the shed",
"Alex likes the kitchen light at 60% in the evening"). They are stored in Home
Assistant's own storage, shared by every voice and automation, and surfaced to
any conversation agent that uses the Sentient LLM API.

Memory 2.0, all plain rules (no AI):
* **Dated things expire.** "The boiler engineer's coming on Thursday" is kept until the day after
  Thursday, then let go. Habits ("every Thursday", "on Thursdays") never expire. Pinned ones never do.
* **Newer replaces older.** "The heating's comfortable at 21" replaces "...at 20"; "the cooler is no
  longer used" replaces "the cooler is used". Only when the wording is the same apart from numbers,
  on/off or a negation, so different facts never overwrite each other, and never when an overnight
  inference would overwrite something a person said. What changed is kept briefly for the Mind page.
* **Linked to the house.** A memory that names a device, a room or a person is linked to it, so asking
  about "the lamp in the living room" finds a memory about "the living room lamp", and everyday
  synonyms (lamp/light, telly/TV, heating/thermostat) match.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
import re
from typing import Any
import uuid
import unicodedata

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    EVENT_MEMORY_CHANGED,
    MEMORY_CATEGORIES,
    MEMORY_MAX_ITEMS,
    MEMORY_STORAGE_VERSION,
)

_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*", re.UNICODE)
_STOP = {
    "the", "a", "an", "is", "are", "was", "to", "of", "and", "in", "on", "at",
    "it", "my", "me", "i", "you", "do", "does", "what", "who", "when", "where",
    "for", "with", "that", "this", "about", "like", "likes",
}


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(_normalise(text)) if w not in _STOP and (len(w) > 1 or w.isdigit())}


# everyday words for the same thing (both ways), so recall isn't defeated by a choice of word
_SYNONYMS = [
    {"lamp", "light", "lights", "lamps"}, {"telly", "tv", "television"}, {"heating", "thermostat", "radiator", "radiators", "boiler"},
    {"lounge", "living"}, {"bins", "bin", "rubbish", "refuse", "recycling"}, {"fridge", "refrigerator"},
    {"hoover", "vacuum", "hoovering"}, {"car", "vehicle"}, {"kids", "children"}, {"mum", "mother"}, {"dad", "father"},
    {"parcel", "package", "delivery"}, {"broken", "damaged"},
    {"sofa", "settee", "couch"}, {"washer", "washing"}, {"broadband", "internet", "wifi"}, {"toilet", "loo"},
    {"holiday", "vacation"},
]


def _expand(words: set[str]) -> set[str]:
    out = set(words)
    for group in _SYNONYMS:
        if words & group:
            out |= group
    return out


# Words that say little by themselves: what sort of thing it is, or when. "Light" alone doesn't tell one note from another.
KIND_WORDS = {"light", "lamp", "switch", "plug", "socket", "speaker", "media", "player", "colour", "color"}
_DULL_WORDS = KIND_WORDS | {"camera", "sensor", "screen", "door", "window", "front", "back", "side", "room"}
_WEAK_WORDS = {"play", "open", "close", "closed", "start", "stop", "run", "find", "come", "came", "read", "help", "happen",
               "morning", "afternoon", "evening", "night", "tonight", "today", "tomorrow", "yesterday", "day", "week",
               "weekend", "month", "year", "time", "hour", "minute", "last", "next", "earlier", "later", "soon", "ago",
               "good", "nice", "much", "many", "more", "less", "long", "know", "think", "please", "thank", "hello", "did",
               "had", "his", "her", "him", "your", "were", "am", "let", "really", "something", "anything", "happened",
               "who's", "what's", "where's", "when's", "how's", "there's", "here", "here's", "let's", "it'll", "i'll", "i've"}
EVENT_SOURCES = ("briefing", "calendar", "notification")  # what was announced once: never given as something known


def prompt_note(memory: "Memory") -> str:
    """What has to be said with a memory: that it's a guess, and the day it's about when it has one."""
    notes = ["a guess"] if memory.basis == "guess" else []
    # a guess is let go of after two months: that date says nothing about what the memory is about
    if memory.expires and (memory.basis != "guess" or expiry_for(memory.text)):
        try:
            day = date.fromisoformat(memory.expires) - timedelta(days=1)
        except ValueError:
            pass
        else:
            past = day < dt_util.now().date()
            notes.append(f"{'about' if past else 'up to'} {day.strftime('%A')} {day.day} {day.strftime('%B %Y')}")
    return f" ({'; '.join(notes)})" if notes else ""


def relevant_text(asked: str, text: str) -> bool:
    """A passive recall needs two independent concepts, not a shared word or stem."""
    query = _words(asked) - {"check", "look", "tell", "show", "did", "can", "today", "tomorrow", "earlier"}
    subject = _words(text)
    concepts = {frozenset(_expand({word})) for word in query}
    return sum(bool(concept & subject) for concept in concepts) >= 2


_DAYNAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_HABIT = re.compile(r"\b(every|each|usually|always|normally|most)\b")
_RECURRING = re.compile(r"\b(?:mornings|evenings|nights|afternoons|weekends|weekdays|mondays|tuesdays|wednesdays|"
                        r"thursdays|fridays|saturdays|sundays|daily|weekly|whenever|when(?:ever)? (?:it|someone|we|i|they))\b")


_RELATIVE_DAY = re.compile(r"\b(?:earlier )?(?:today|tonight|this (?:morning|afternoon|evening))\b", re.IGNORECASE)


def dated_text(text: str, expires: str | None) -> str:
    """'…today' as '…on 10 November 2026', for a memory about one day (*expires* is the day after it)."""
    if not expires or not _RELATIVE_DAY.search(text):
        return text
    try:
        day = date.fromisoformat(expires) - timedelta(days=1)
    except ValueError:
        return text
    return _RELATIVE_DAY.sub(f"on {day.day} {day:%B %Y}", text, count=1)


def expiry_for(text: str, today: date | None = None) -> str | None:
    """The day after the date a memory is about ("on Thursday", "tomorrow", "12th November"), or None for
    anything that isn't tied to a day — including habits like "every Thursday" or "on Thursdays"."""
    t = _normalise(text)
    if _HABIT.search(t) or _RECURRING.search(t):  # "on Thursday nights" is every week, not this Thursday
        return None
    today = today or dt_util.now().date()
    when: date | None = None
    if re.search(r"\b(today|tonight|this (morning|afternoon|evening))\b", t):
        when = today
    elif re.search(r"\btomorrow\b", t):
        when = today + timedelta(days=1)
    elif m := re.search(r"\b(this|next)?\s*(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b(?!s)", t):
        ahead = (_DAYNAMES.index(m.group(2)) - today.weekday()) % 7
        if m.group(1) == "next" and ahead == 0:
            ahead = 7
        when = today + timedelta(days=ahead)
    elif re.search(r"\bthis (week|weekend)\b", t):
        when = today + timedelta(days=(6 - today.weekday()))
    elif m := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + "|".join(_MONTHS) + r")\b", t):
        day, month = int(m.group(1)), _MONTHS.index(m.group(2)) + 1
        try:
            when = date(today.year, month, day)
            if (today - when).days > 30:
                when = date(today.year + 1, month, day)
        except ValueError:
            when = None
    return (when + timedelta(days=1)).isoformat() if when else None


_FOR_NOW = re.compile(r"\b(?:for now|for the time being|for the moment|at the moment|right now|temporarily)\b")
_FOR_SPAN = re.compile(r"\bfor (?:the next )?(a|an|one|two|three|four|five|six|seven|\d{1,2}) (day|days|week|weeks)\b")
_NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
# something done once ("Conah turned the heating on himself", "I've switched the fan off"): true on the day only
_DONE_ONCE = re.compile(r"\b(?:turned|switched|plugged|unplugged|boosted|cranked)\b[^.]*\b(?:on|off|up|down|in|out)\b")


def temporary_expiry(text: str, today: date | None = None) -> tuple[str | None, bool]:
    """For "memory that understands time": (the day after it stops being true, whether it was a one-off).

    "Kayleigh's away till Friday" already has a day (expiry_for). This covers what has none: "for now", "at the
    moment" (a week), "for two weeks", and something done once ("I turned the heating on") — true that day only.
    Habits ("every night", "usually") are never temporary."""
    t = _normalise(text)
    if _HABIT.search(t) or _RECURRING.search(t):
        return None, False
    today = today or dt_util.now().date()
    if m := _FOR_SPAN.search(t):
        n = int(m.group(1)) if m.group(1).isdigit() else _NUMBERS.get(m.group(1), 1)
        days = n * (7 if m.group(2).startswith("week") else 1)
        return (today + timedelta(days=days + 1)).isoformat(), False
    if _FOR_NOW.search(t):
        return (today + timedelta(days=8)).isoformat(), False
    if _DONE_ONCE.search(t):
        return (today + timedelta(days=1)).isoformat(), True
    return None, False


_NEGATION = re.compile(r"\b(?:not|never|no longer|don't|dont|doesn't|shouldn't|mustn't|won't|stop)\b")
_CHANGEABLE = re.compile(r"^(\d+(?:\.\d+)?|on|off|not|no|never|longer|anymore|now|yes|open|closed|up|down|\w+n't|cannot)$")


_CLOCK = re.compile(r"\b(?:\d{1,2}[:.]\d{2}|\d{1,2}\s?(?:am|pm)|half[- ]past|quarter (?:past|to)|o'clock|"
                    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve) (?:o'clock|"
                    r"(?:ten|fifteen|twenty|thirty|forty|fifty)(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?))\b",
                    re.IGNORECASE)
_ONE_DAY = re.compile(r"\b(?:this (?:morning|afternoon|evening)|last night|yesterday|today|tonight|earlier|"
                      r"on \d{1,2} (?:january|february|march|april|may|june|july|august|september|october|november|december))\b",
                      re.IGNORECASE)


# 9 Dec (live): "The living room heater has no fixed schedule" sat beside "…is meant to come on by itself at ten
# o'clock" and "…turns it off at seven o'clock", and the check-up showed nothing, so the voice asked about it again
_AT_TIME = re.compile(_CLOCK.pattern + r"|\b(?:at|around|about|by) (?:one|two|three|four|five|six|seven|eight|nine|ten|"
                      r"eleven|twelve|midnight|midday|noon|\d{1,2})\b", re.IGNORECASE)
_NO_SCHEDULE = re.compile(r"\b(?:no (?:fixed |set |regular )?(?:schedule|timer|routine|set time)|"
                          r"only (?:comes|goes|turns|switches) (?:on|off) when (?:someone|somebody|a person|we|you)|"
                          r"(?:switched|turned) (?:on|off) by hand|not by itself|never (?:comes|goes) (?:on|off) by itself)\b",
                          re.IGNORECASE)
_GENERIC = {"comes", "come", "goes", "go", "turns", "turn", "switches", "on", "off", "by", "itself", "someone",
            "only", "schedule", "fixed", "no", "not", "never", "it", "its", "at", "o'clock", "meant", "usually",
            "sometimes", "always", "every", "day", "night", "morning", "evening", "seven", "ten", "conah"}


_BY_HAND = re.compile(r"\b(?:manually|by hand|someone (?:switched|turned|put))\b", re.IGNORECASE)


def _habit_conflict(a: str, b: str) -> bool:
    """One says a thing happens at a time of day, the other that it has no schedule: they can't both stand."""
    for timed, untimed in ((a, b), (b, a)):
        if _ONE_DAY.search(timed) or _BY_HAND.search(timed):
            continue  # 14 Dec: "someone switched it on by hand at quarter past four yesterday" agrees with "no schedule"
        if _AT_TIME.search(timed) and not _NO_SCHEDULE.search(timed) and _NO_SCHEDULE.search(untimed):
            shared = (_words(timed) & _words(untimed)) - _GENERIC
            if len(shared) >= 2:
                return True
    return False


# The user should review two otherwise identical weekly household facts
# that name different days. This is not proof that either day is wrong;
# something may happen twice a week. In particular, don't treat two dated
# appointments or two different bins as the same recurring fact.
_WEEKDAY_TOKEN = re.compile(r"^(?:" + "|".join(_DAYNAMES) + r")s?$")
_WEEKDAY_ONE_OFF = re.compile(r"\b(?:this|next|last|today|tomorrow|yesterday|tonight|once|appointment|booked|will|" + "|".join(_MONTHS) + r")\b|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:" + "|".join(_MONTHS) + r")\b", re.I)
_BIN_WEEKLY = re.compile(r"\b(?:bins?|recycling|refuse|rubbish|waste)(?: collection)?\s+(?:go(?:es)? out|(?:is|are|gets?) collected|(?:is|are) due)\b", re.I)


def weekday_review_signature(text: str) -> tuple[tuple[str, ...], str] | None:
    """The exact recurring statement, with its single weekday kept separate."""
    if _WEEKDAY_ONE_OFF.search(text):
        return None
    words = _identity(text)
    days = [word for word in words if _WEEKDAY_TOKEN.fullmatch(word)]
    if len(words) < 4 or len(days) != 1:
        return None
    if not (_HABIT.search(_normalise(text)) or _RECURRING.search(_normalise(text)) or _BIN_WEEKLY.search(text)):
        return None
    return tuple("<weekday>" if _WEEKDAY_TOKEN.fullmatch(word) else word for word in words), days[0].removesuffix("s")


def weekday_alternative(a: str, b: str) -> bool:
    """A narrow possible schedule change; only a human may resolve it."""
    left, right = weekday_review_signature(a), weekday_review_signature(b)
    return bool(left and right and left[0] == right[0] and left[1] != right[1])


def _stem(word: str) -> str:
    word = word.removesuffix("'s")
    for end in ("ing", "ed", "s"):
        if len(word) > len(end) + 2 and word.endswith(end):
            return word[: -len(end)]
    return word


def _near_same(a: str, b: str) -> bool:
    """The same fact in other words ("parks on the drive" / "usually parked on the drive")."""
    wa, wb = ({_stem(w) for w in _words(t) - _GENERIC} for t in (a, b))
    return bool(wa and wb) and len(wa & wb) >= 5 and len(wa & wb) / len(wa | wb) >= 0.7


def one_off_event(text: str) -> bool:
    """Something that happened once at a time on a day ("Kayleigh's car left the drive at nine thirty-four this
    morning"): the timeline's job, not a memory. A habit ("leaves for work about 7 every morning") isn't one."""
    return bool(_CLOCK.search(text) and _ONE_DAY.search(text) and not _HABIT.search(text))


GUESS_DAYS = 60  # an overnight guess nobody has confirmed is let go after this, unless it is worked out again


_STRENGTH = {"confirmed": 3, "told": 2, "said": 1, "guess": 0}


def old_is_said(m: "Memory") -> bool:
    return m.source not in (None, "reflection")


def _subject(text: str) -> tuple[str, ...]:
    """The wording with the parts that change (numbers, on/off, negations) taken out."""
    return tuple(w for w in _identity(text) if not _CHANGEABLE.match(w))


def _normalise(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold().replace("’", "'")


def _owner_key(owner: str | None) -> str:
    return (owner or "").strip().casefold()


def _whose(memory: "Memory") -> str:
    """Whose it is, for keeping one person's memories apart from another's: the profile, else the name it was saved under."""
    return memory.person or _owner_key(memory.owner)


def _identity(text: str) -> tuple[str, ...]:
    # Order, targets, numbers and negation all carry meaning. Only ignore articles and punctuation.
    return tuple(w for w in _WORD.findall(_normalise(text)) if w not in {"the", "a", "an"})


def event_day(text: str, now, *, overnight: bool = False):
    """The day a one-off happened. Live 14 Dec: the 04:30 reflection saved a 13 Dec event as "(on 14 December)" —
    overnight it is looking back over the day before, and "yesterday" / "last night" always mean the day before."""
    from datetime import timedelta

    low = text.casefold()
    if re.search(r"\b(?:yesterday|last night)\b", low):
        return now.date() - timedelta(days=1)
    if re.search(r"\b(?:today|this (?:morning|afternoon|evening)|tonight)\b", low):
        return now.date()
    return now.date() - timedelta(days=1) if overnight and now.hour < 12 else now.date()


@dataclass
class Memory:
    """A single remembered item."""

    text: str
    category: str = "fact"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    created: str = field(default_factory=lambda: dt_util.now().isoformat())
    source: str | None = None
    origin: str | None = None  # explicit wording or a subsequent edit
    owner: str | None = None  # explicitly attributed household voice profile, not inferred from text
    hits: int = 0
    pinned: bool = False  # always given to the voice, never tidied away
    used: str | None = None  # last time it was recalled or matched what was asked
    expires: str | None = None  # a date (the day after the one it's about); gone after that unless pinned
    links: list[str] = field(default_factory=list)  # entities, rooms (area:...) and people it names
    tags: list[str] = field(default_factory=list)  # related words worked out overnight ("kettle" → brew, tea, cuppa)
    enforced: int = 0  # a correction: times the AI went against it and it was put right (lessons.py)
    person: str | None = None  # the profile it belongs to, by its lasting id (members.py); None: the household's
    level: str = "personal"  # for one that belongs to somebody: everyday, personal or private
    settled: bool = False  # a person said it's the household's, although it names somebody

    @property
    def basis(self) -> str:
        """How it's known: "confirmed" (pinned, or put right by a person), "told" (typed into Sentient), "said" (a
        person said it in a conversation) or "guess" (worked out overnight from what happened — check before
        relying on it)."""
        if self.pinned or self.origin in ("edit", "edited"):
            return "confirmed"
        if self.source == "reflection":
            return "guess"
        if self.source in ("service", "settings"):
            return "told"
        return "said"

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "basis": self.basis}


REVIEW_QUEUE_LIMIT = 40


class MemoryStore:
    """Persisted, de-duplicated memory list."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(
            hass, MEMORY_STORAGE_VERSION, f"{DOMAIN}.{entry_id}.memory"
        )
        self._items: list[Memory] = []
        self.changed: list[dict[str, str]] = []  # recent replacements and expiries, newest last (for the Mind page)
        self.reviewed: list[str] = []  # memory pairs someone said are both fine
        self.suggested: list[str] = []  # pairs the weekly tidy thinks say the same thing, for a person to decide
        self._index: tuple[float, list[tuple[str, str]]] | None = None
        self.use_tags = False  # setting "Recall by meaning": match the related words too
        self.time_aware = False  # setting "Memory that understands time": temporary things end by themselves
        self.profiles_on = False  # setting "People profiles": what belongs to somebody stays out of what's for everyone

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        known = set(Memory.__dataclass_fields__)
        self._items = [Memory(**{k: v for k, v in item.items() if k in known}) for item in data.get("items", [])]
        self.changed = list(data.get("changed") or [])[-30:]
        self.reviewed = list(data.get("reviewed") or [])[-300:]
        self.suggested = list(data.get("suggested") or [])[-REVIEW_QUEUE_LIMIT:]
        self.apply_guess_expiry()
        for memory in self._items:  # pinned before the day was written in
            if memory.pinned and (dated := dated_text(memory.text, memory.expires)) != memory.text:
                memory.text = dated
                self._save()

    @staticmethod
    def _guess_until(day: date) -> str:
        return (day + timedelta(days=GUESS_DAYS)).isoformat()

    def _specific_expiry(self, memory: Memory) -> str | None:
        """The expiry due to the wording, separate from the lifetime of an unconfirmed guess.

        Anchor relative dates and durations to the day this memory was first saved. An identical
        overnight inference does not prove that a dated event has moved or a duration has restarted.
        """
        made = dt_util.parse_datetime(memory.created)
        day = dt_util.as_local(made).date() if made else dt_util.now().date()
        expires = expiry_for(memory.text, day)
        if expires is None and self.time_aware and memory.category != "correction":
            expires, once = temporary_expiry(memory.text, day)
            if once and memory.category not in ("fact", "note"):
                expires = None
        return expires

    def apply_guess_expiry(self) -> None:
        """Guesses saved before they could fade get the same stretch, counted from the day they were made."""
        for memory in self._items:
            if memory.source == "reflection" and not memory.expires and not memory.pinned and memory.origin not in ("edit", "edited"):
                made = dt_util.parse_datetime(memory.created)
                memory.expires = self._guess_until(dt_util.as_local(made).date() if made else dt_util.now().date())
                self._save()

    @callback
    def _save(self) -> None:
        self._write()
        self.hass.bus.async_fire(EVENT_MEMORY_CHANGED, {"count": len(self._items)})

    @callback
    def _write(self) -> None:
        self._store.async_delay_save(
            lambda: {"items": [m.as_dict() for m in self._items], "changed": self.changed[-30:], "reviewed": self.reviewed[-300:],
                     "suggested": self.suggested[-REVIEW_QUEUE_LIMIT:]}, 5
        )

    @property
    def items(self) -> list[Memory]:
        """Every memory except the private ones, which nothing but their owner's own page may read: they are never
        spoken, given to an AI or listed, with people profiles on or off."""
        return [m for m in self._items if m.level != "private"]

    @property
    def all_items(self) -> list[Memory]:
        return list(self._items)

    def household(self) -> list[Memory]:
        """What may be used for everybody (announcements, the overnight look back, sensors): with people profiles on,
        nothing that belongs to one person."""
        if not self.profiles_on:
            return self.items
        from .members import active

        members = active(self.hass)
        return [m for m in self.items if not m.person and not m.owner and (members is None or members.owner_of(m) is None)]

    def claim(self, person: str, owner: str, theirs) -> int:
        """Give a profile the memories that are its person's, kept under the name they have now as well."""
        found = [m for m in self._items if m.person == person or (m.person is None and not m.settled and theirs(m))]
        for m in found:
            m.person, m.owner = person, owner
        if found:
            self._save()
        return len(found)

    def assign(self, memory_id: str, person: str | None, owner: str | None, level: str | None = None) -> Memory | None:
        """Move a memory to somebody, or to the household (person None)."""
        memory = self.get(memory_id)
        if memory is None:
            return None
        memory.person, memory.owner = person, owner
        memory.level = (level or memory.level) if person else "personal"
        memory.settled = person is None
        if person:
            self._forget_changes({memory.text})
        self._save()
        return memory

    def _forget_changes(self, texts: set[str]) -> None:
        self.changed = [row for row in self.changed if not texts & {row.get("old"), row.get("new")}]

    def drop(self, ids: list[str]) -> int:
        """Delete memories with every trace of them kept here. Returns how many."""
        gone = {m.id: m for m in self._items if m.id in set(ids)}
        if not gone:
            return 0
        self._items = [m for m in self._items if m.id not in gone]
        self._forget_changes({m.text for m in gone.values()})
        self.reviewed = [p for p in self.reviewed if not set(gone) & set(p.split("|"))]
        self.suggested = [p for p in self.suggested if not set(gone) & set(p.split("|"))]
        self._save()
        return len(gone)

    def add(self, text: str, category: str = "fact", source: str | None = None, *,
            origin: str | None = None, owner: str | None = None, person: str | None = None,
            level: str = "personal") -> Memory:
        """Add a memory; reuse only a wording-equivalent item, preserving meaningful differences."""
        text = " ".join(text.split()).strip()
        if not text:
            raise ValueError("Nothing to remember")
        if category not in MEMORY_CATEGORIES:
            category = "fact"
        identity = _identity(text)
        owner_key = person or _owner_key(owner)
        for existing in self._items:
            if _whose(existing) != owner_key or existing.level == "private":
                continue
            if existing.category == category and identity and self.live(existing) and _identity(existing.text) == identity:
                # A repeated inference must not rewrite an explicit fact, or make old facts look new.
                if origin == "explicit" or (source and source != "reflection" and existing.source in (None, "reflection")):
                    if existing.basis == "guess" and source != "reflection":
                        # A person has now told us this: remove only the guess's lifetime, never the
                        # expiry intrinsic to a dated or temporary fact.
                        existing.expires = self._specific_expiry(existing)
                    existing.source = source
                    existing.origin = origin
                    self._save()
                if source == "reflection" and existing.basis == "guess" and existing.expires:
                    # Only an undated, unconfirmed guess earns another stretch.
                    expires = self._specific_expiry(existing) or self._guess_until(dt_util.now().date())
                    if existing.expires != expires:
                        existing.expires = expires
                        self._save()
                return existing
        if len(self._items) >= MEMORY_MAX_ITEMS:
            candidates = [m for m in self._items if not m.pinned and m.level != "private"]
            if not candidates:
                raise ValueError("Memory is full of pinned items; unpin or forget one before adding another")
            drop = min(candidates, key=lambda m: (m.category != "note", m.hits, m.created))
            self._items.remove(drop)
        expires = expiry_for(text)
        if self.time_aware and expires is None and category != "correction":
            expires, once = temporary_expiry(text)
            if once and category not in ("fact", "note"):
                expires, once = None, False  # "likes the lamp turned down low" is a preference, not something done once
            if once:  # "…turned the heating on" — say which day, so it isn't read as today's news later
                day = event_day(text, dt_util.now(), overnight=source == "reflection")
                text = f"{text.rstrip('.')} (on {day.day} {day:%B %Y})."
        if source == "reflection" and expires is None:
            expires = self._guess_until(dt_util.now().date())
        memory = Memory(text=text, category=category, source=source, origin=origin, owner=owner,
                        expires=expires, links=self.links_for(text), person=person, level=level)
        # newer replaces older: same wording apart from numbers, on/off or a negation
        subject = _subject(text)
        if len(subject) >= 3:
            # an overnight inference never overwrites something a person said; a person can overwrite anything
            for old in [m for m in self._items if m.category == category and _whose(m) == owner_key
                        and not m.pinned and m.level != "private" and _subject(m.text) == subject
                        and not (source == "reflection" and old_is_said(m))]:
                self._items.remove(old)
                if person is None:  # what one person changed about themselves isn't news for the house
                    self._note("replaced", old.text, text)
        self._items.append(memory)
        self._save()
        return memory

    def _note(self, kind: str, old: str, new: str = "") -> None:
        self.changed.append({"kind": kind, "old": old, "new": new, "time": dt_util.now().isoformat()})
        self.changed = self.changed[-30:]

    # ----- check-up: pairs a person should look at -------------------------------------
    @staticmethod
    def _pair(a: Memory, b: Memory) -> str:
        return "|".join(sorted((a.id, b.id)))

    @staticmethod
    def _review_related(a: Memory, b: Memory) -> bool:
        """A bounded local reason to ask a person, not proof of equal meaning."""
        if (a.id == b.id or _whose(a) != _whose(b) or a.level != b.level
                or a.level == "private"):
            return False
        if ((_identity(a.text) and _identity(a.text) == _identity(b.text)) or _habit_conflict(a.text, b.text)
                or weekday_alternative(a.text, b.text)):
            return True
        # Generic headings can make unrelated facts look similar ("Household
        # fact 1: ..."). Require corroborating content, not a shared heading.
        generic = {"unique", "household", "fact", "number", "record", "memory", "note"}
        wa, wb = (_words(text) - generic for text in (a.text, b.text))
        shared = wa & wb
        return bool(shared and (
            (len(shared) >= 3 and len(shared) / min(len(wa), len(wb)) >= 0.6)
            or (len(shared) >= 2 and len(shared) / min(len(wa), len(wb)) >= 2 / 3
                and len(shared) / len(wa | wb) >= 0.5)
            or _near_same(a.text, b.text)
        ))

    def review(self, limit: int = 8) -> list[dict[str, Any]]:
        """Memories that say opposite things, or the same thing twice (often filed under two categories by the voice).
        Plain rules, no AI; pairs someone said are both fine aren't shown again."""
        out: list[dict[str, Any]] = []
        twice: dict[str, dict[str, Any]] = {}  # corrections someone has had to give more than once
        items = [m for m in self.items if self.live(m)]
        by_id = {m.id: m for m in items}
        self.suggested = [p for p in self.suggested
                          if len(ids := p.split("|")) == 2 and all(i in by_id for i in ids)
                          and p not in self.reviewed and self._review_related(by_id[ids[0]], by_id[ids[1]])]
        for pair in self.suggested:
            a, b = (by_id[i] for i in pair.split("|"))
            if _whose(a) != _whose(b):
                continue
            newer, older = (a, b) if a.created >= b.created else (b, a)
            out.append({"kind": "possible", "pair": pair, "newer": newer.as_dict(), "older": older.as_dict(),
                        "why": "to look at"})
            if len(out) >= limit:
                return out
        from .lessons import Finder, WHY_TWICE

        finder = Finder(self, items)
        said = [m for m in finder.rules if m.basis != "guess"]
        for i, a in enumerate(said):
            for b in said[i + 1:]:
                pair = self._pair(a, b)
                if pair in self.reviewed or pair in self.suggested or not finder.same_thing(a, b):
                    continue
                newer, older = (a, b) if a.created >= b.created else (b, a)
                twice[pair] = {"kind": "duplicate", "pair": pair, "newer": newer.as_dict(), "older": older.as_dict(),
                               "why": WHY_TWICE}
        weekdays = {item.id: weekday_review_signature(item.text) for item in items}
        for i, a in enumerate(items):
            wa, sa = _words(a.text), _subject(a.text)
            for b in items[i + 1:]:
                if self._pair(a, b) in self.reviewed or self._pair(a, b) in self.suggested:
                    continue
                if _whose(a) != _whose(b):
                    # one person's note and a household one can still disagree about the house (14 Dec: Conah's
                    # "the heater comes on by itself at ten" against the house's "it has no fixed schedule")
                    if (_whose(a) and _whose(b)) or not _habit_conflict(a.text, b.text):
                        continue
                    newer, older = (a, b) if a.created >= b.created else (b, a)
                    out.append({"kind": "conflict", "pair": self._pair(a, b), "newer": newer.as_dict(),
                                "older": older.as_dict()})
                    if len(out) >= limit:
                        return out
                    continue
                wb = _words(b.text)
                day_a, day_b = weekdays[a.id], weekdays[b.id]
                if day_a and day_b and day_a[0] == day_b[0] and day_a[1] != day_b[1] and a.level == b.level and a.level != "private":
                    kind = "possible"  # the two days may both be correct; ask instead of choosing
                elif len(sa) >= 3 and sa == _subject(b.text) and _identity(a.text) != _identity(b.text):
                    kind = "conflict"
                elif _identity(a.text) == _identity(b.text) or (wa and wb and len(wa & wb) / len(wa | wb) >= 0.75):
                    kind = "duplicate"
                elif (_NEGATION.search(_normalise(a.text)) or _NEGATION.search(_normalise(b.text))) and (
                    len(wa & wb) >= 4 and len(wa & wb) / len(wa | wb) >= 0.3
                ):
                    kind = "conflict"  # different words, same subject, and one says not to: worth a person's look
                elif _habit_conflict(a.text, b.text):
                    kind = "conflict"  # a time of day against "no fixed schedule"
                elif a.category == b.category and _near_same(a.text, b.text):
                    kind = "duplicate"
                else:
                    continue
                newer, older = (a, b) if a.created >= b.created else (b, a)
                out.append({"kind": kind, "pair": self._pair(a, b), "newer": newer.as_dict(), "older": older.as_dict()})
                if len(out) >= limit:
                    return out
        shown = {o["pair"] for o in out}
        return (out + [t for pair, t in twice.items() if pair not in shown])[:limit]

    def suggest(self, a: str, b: str) -> bool:
        """The weekly tidy thinks *a* and *b* say the same thing but may not merge them itself (one is pinned, or
        they're filed differently): put the pair in the check-up for a person."""
        first, second = self.get(a), self.get(b)
        if (first is None or second is None or not self.live(first) or not self.live(second)
                or not self._review_related(first, second) or len(self.suggested) >= REVIEW_QUEUE_LIMIT):
            return False
        pair = "|".join(sorted((a, b)))
        if pair in self.suggested or pair in self.reviewed:
            return False
        self.suggested.append(pair)
        self._save()
        return True

    def drop_exact_household_duplicate(self, keep: Memory, drop: Memory) -> bool:
        """Remove a redundant record only when every non-ID field is identical.

        The weekly tidy supplies its already privacy-scoped household records.
        Do not aggregate identical usage counters or rewrite the survivor; do
        not delete a record someone has explicitly kept in a review.
        """
        if (keep is drop or self.get(keep.id) is not keep or self.get(drop.id) is not drop
                or keep.pinned or drop.pinned or _whose(keep) or _whose(drop)
                or keep.level == "private" or drop.level == "private"
                or not self.live(keep) or not self.live(drop)
                or any(drop.id in pair.split("|") for pair in self.reviewed)):
            return False
        a, b = keep.as_dict(), drop.as_dict()
        a.pop("id")
        b.pop("id")
        if a != b:
            return False
        self._items.remove(drop)
        self.suggested = [pair for pair in self.suggested if drop.id not in pair.split("|")]
        self._note("merged", drop.text, keep.text)
        self._save()
        return True

    def merge_duplicates(self, *, candidates: list[Memory] | None = None) -> list[str]:
        """Nightly, plain rules: only wording-equivalent memories become one.

        Differing words or provenance may change meaning even when nearly every word overlaps.
        Keep separately confirmed or reviewed records and leave differing metadata to the check-up.
        For equivalent metadata preserve both usage counters and latest recall. Returns what was dropped."""
        dropped: list[str] = []
        # A background caller can limit the operation to its household pool;
        # the original equivalence and survivor selection still applies.
        eligible = None if candidates is None else {m.id for m in candidates}
        for _ in range(20):
            pair = None
            items = [m for m in self.items if self.live(m) and (eligible is None or m.id in eligible)]
            identities = {m.id: _identity(m.text) for m in items}
            protected = {m.id for m in items if m.pinned}
            protected.update(mid for review in self.reviewed for mid in review.split("|"))
            # A surviving record cannot silently lose the other's category,
            # expiry, provenance, tags, attribution or entity links. Relative
            # dates also depend on when the record was made.
            def compatible(a, b):
                for row in (a, b):
                    if _ONE_DAY.search(row.text) or row.expires:
                        if a.created != b.created:
                            return False
                ignored = {"id", "text", "created", "hits", "used"}
                first, second = (row.as_dict() for row in (a, b))
                return all(first[key] == second[key] for key in first.keys() - ignored)

            for i, a in enumerate(items):
                for b in items[i + 1:]:
                    if (not identities[a.id] or identities[a.id] != identities[b.id]
                            or (a.id in protected and b.id in protected)
                            or not compatible(a, b)):
                        continue
                    pair = (a, b)
                    break
                if pair:
                    break
            if pair is None:
                break
            a, b = pair
            keep, drop = sorted(pair, key=lambda m: (m.id not in protected, m.created))
            keep.hits += drop.hits
            if drop.used and (not keep.used or drop.used > keep.used):
                keep.used = drop.used
            self._items.remove(drop)
            self.suggested = [review for review in self.suggested if drop.id not in review.split("|")]
            self._note("merged", drop.text, keep.text)
            dropped.append(drop.text)
        if dropped:
            self._save()
        return dropped

    def resolve(self, pair: str, keep: str | None) -> bool:
        """Keep one of a pair (the other is forgotten), or with keep=None say both are fine."""
        ids = pair.split("|")
        if len(ids) != 2 or any(self.get(i) is None for i in ids):
            return False
        if keep is None:
            self.reviewed.append(pair)
            self._save()
            return True
        if keep not in ids:
            return False
        drop = self.get(ids[0] if ids[1] == keep else ids[1])
        self._items.remove(drop)
        if drop.person:
            self._save()
            return True
        # "merged", not "replaced": choosing between two copies isn't something newly learned, so it isn't
        # announced in the evening as "I've updated what I know" (19 Nov, after a duplicate clean-up)
        self._note("merged", drop.text, self.get(keep).text)
        self._save()
        return True

    # ----- linking to the house ---------------------------------------------------------
    def _names(self) -> list[tuple[str, str]]:
        """(lower-case name, link) for devices, rooms and people, longest first; rebuilt every ten minutes."""
        now = dt_util.utcnow().timestamp()
        if self._index and now - self._index[0] < 600:
            return self._index[1]
        from homeassistant.helpers import area_registry as ar

        names: list[tuple[str, str]] = []
        for st in self.hass.states.async_all(("light", "switch", "climate", "fan", "cover", "media_player", "lock", "vacuum", "person", "camera")):
            name = _normalise(str(st.name or ""))  # composed name (2026.11 naming), not the attribute
            if len(name) >= 4:
                names.append((name, st.entity_id))
        for area in ar.async_get(self.hass).async_list_areas():
            for alias in {area.name, *(area.aliases or [])}:
                if len(alias or "") >= 4:
                    names.append((_normalise(alias), f"area:{area.id}"))
        names.sort(key=lambda n: -len(n[0]))
        self._index = (now, names)
        return names

    def links_for(self, text: str) -> list[str]:
        t = " " + " ".join(_WORD.findall(_normalise(text))) + " "
        found: list[str] = []
        for name, link in self._names():
            words = " " + " ".join(_WORD.findall(name)) + " "
            if words.strip() and words in t and link not in found:
                found.append(link)
        return found[:6]

    # ----- expiry ----------------------------------------------------------------------
    def live(self, memory: Memory, today: date | None = None) -> bool:
        if memory.pinned or not memory.expires:
            return True
        return (today or dt_util.now().date()).isoformat() < memory.expires

    def prune_expired(self, today: date | None = None) -> list[Memory]:
        """Let go of memories whose day has passed (pinned ones stay)."""
        gone = [m for m in self._items if not self.live(m, today)]
        for m in gone:
            self._items.remove(m)
            if m.person is None:
                self._note("expired", m.text)
        if gone:
            self._save()
        return gone

    def get(self, memory_id: str) -> Memory | None:
        return next((m for m in self._items if m.id == memory_id), None)

    def update(self, memory_id: str, text: str, category: str | None = None) -> Memory | None:
        """Edit a memory in place (keeps its id and usage count)."""
        memory = self.get(memory_id)
        text = " ".join(text.split()).strip()
        if memory is None or not text:
            return None
        if memory.text != text:
            memory.origin = "edited"
            memory.tags = []  # worked out for the old wording: worked out again overnight
        memory.text = text
        memory.expires = expiry_for(text)
        memory.links = self.links_for(text)
        if category in MEMORY_CATEGORIES:
            memory.category = category
        self._save()
        return memory

    def forget_candidates(self, query: str, pool: list[Memory] | None = None) -> list[Memory]:
        """Prefer an exact ID or exact wording. A fuzzy tie needs clarification. *pool*: the only ones to look in."""
        if (target := self.get(query)) and (pool is None or target in pool):
            return [target]
        pool = self.items if pool is None else pool
        if not _words(query):
            return []
        wording = _normalise(query).strip().rstrip(".?!")
        exact = [m for m in pool if _normalise(m.text).rstrip(".?!") == wording]
        return exact or self.search(query, count_hits=False, candidates=pool)

    def forget(self, memory_id_or_text: str, pool: list[Memory] | None = None) -> Memory | None:
        candidates = self.forget_candidates(memory_id_or_text, pool)
        target = candidates[0] if len(candidates) == 1 else None
        if target is not None:
            self._items.remove(target)
            self.changed = [row for row in self.changed if target.text not in (row.get("old"), row.get("new"))]
            self.reviewed = [pair for pair in self.reviewed if target.id not in pair.split("|")]
            self._save()
        return target

    def forget_changes_since(self, since: datetime, until: float | None = None) -> int:
        """Clear copies of memory text in the requested interval."""
        before = len(self.changed)
        self.changed = [
            row for row in self.changed
            if (when := dt_util.parse_datetime(row.get("time") or "")) is not None
            and (dt_util.as_utc(when) < since
                 or (until is not None and dt_util.as_utc(when).timestamp() > until))
        ]
        removed = before - len(self.changed)
        if removed:
            self._save()
        return removed

    def _words_of(self, memory: Memory) -> set[str]:
        words = _words(memory.text)
        if self.use_tags and memory.tags:
            words |= {t for t in memory.tags if isinstance(t, str)}
        return words

    def untagged(self, limit: int = 40) -> list[Memory]:
        """Memories with no related words yet (newest first): what tonight's tagging looks at."""
        return [m for m in reversed(self.items) if not m.tags and m.category != "correction" and self.live(m)][:limit]

    def set_tags(self, memory_id: str, tags: list[str]) -> bool:
        memory = self.get(memory_id)
        if memory is None:
            return False
        own = _words(memory.text)
        clean = []
        for t in tags:
            for w in _words(str(t)):
                if w not in own and w not in clean and len(w) <= 24:
                    clean.append(w)
        memory.tags = clean[:12] or ["-"]  # "-": looked at, nothing to add — not asked again
        self._save()
        return True

    def clear_tags(self) -> int:
        cleared = sum(1 for m in self._items if m.tags)
        for m in self._items:
            m.tags = []
        if cleared:
            self._save()
        return cleared

    def search(self, query: str, limit: int = 8, count_hits: bool = True, *,
               candidates: list[Memory] | None = None) -> list[Memory]:
        """Keyword-ranked recall. Good enough for hundreds of short facts."""
        q = _expand(_words(query))
        if not q:
            return self.recent(limit, candidates=candidates)
        asked_links = set(self.links_for(query))
        scored: list[tuple[float, Memory]] = []
        for memory in (self.items if candidates is None else candidates):
            if not self.live(memory):
                continue
            words = self._words_of(memory)
            score = len(q & words) + 2 * len(asked_links & set(memory.links))
            # partial matches (rabbit / rabbits)
            # (both words longer than three letters: "up" isn't part of "cuppa")
            score += 0.5 * sum(
                1 for a in q for b in words if a != b and (a in b or b in a) and len(a) > 3 and len(b) > 3
            )
            if score:
                scored.append((score, memory))
        scored.sort(key=lambda s: (s[0], s[1].created), reverse=True)
        result = [m for _, m in scored[:limit]]
        if count_hits and result:
            now = dt_util.now().isoformat()
            for m in result:
                m.hits += 1
                m.used = now
            self._save()
        return result

    def pin(self, memory_id: str, pinned: bool = True) -> Memory | None:
        memory = self.get(memory_id)
        if memory is not None:
            memory.pinned = pinned
            if pinned and (dated := dated_text(memory.text, memory.expires)) != memory.text:
                # a pinned memory never expires, so "today" would stay "today" for good (16 Nov: "Conah set up
                # a new voice ID integration today", pinned on 10 Nov): say the day instead
                memory.text = dated
            self._save()
        return memory

    def always(self, memories: list[Memory] | None = None) -> list[Memory]:
        """Pinned: given every time, whatever was asked, oldest first. One about a day that has passed ("the battery was
        changed on 30 November") is only given when it's asked about, and a pinned event from the calendar never is."""
        today = dt_util.now().date().isoformat()
        return [m for m in (self.items if memories is None else memories)
                if m.pinned and m.category != "correction" and m.source not in EVENT_SOURCES
                and (not m.expires or today < m.expires)]

    def matching(self, asked: str, memories: list[Memory] | None = None, owner: str | None = None, *,
                 population: list[Memory] | None = None) -> list[Memory]:
        """The memories about what was asked, best first. Plain rules, no AI.

        One telling word is enough ("are the rabbits all right?"); a word lots of memories share needs a second one, and
        a room or the sort of device isn't enough however many there are ("the front door"). The related words worked
        out overnight ("kids" for "Alex is the oldest son") count for less than the memory's own, so by themselves they
        have to be most of what was asked. *population* is the full authorised
        recall corpus, not just the candidates left after a prompt budget.

        22 Dec, live: two shared words were needed, and only from the memory's own wording. Half the pinned memories
        had never been given to the voice, nor anything with a date or worked out overnight."""
        from .lessons import _FILLER

        pool = [m for m in (self.items if memories is None else memories)
                if self.live(m) and m.source not in EVENT_SOURCES]
        words = {w.removesuffix("'s") for w in _words(asked)} - _FILLER - _WEAK_WORDS
        concepts = {frozenset(_stem(w) for w in _expand({word})) for word in words if _stem(word) not in _WEAK_WORDS}
        if not concepts or not pool:
            return []
        places = {_stem(w) for name, link in self._names() if link.startswith("area:") for w in _WORD.findall(name)}
        dull = _DULL_WORDS | places
        # Private, withheld and announcement-only records cannot decide
        # whether a concept is rare enough for this person's everyday recall.
        known = [m for m in (self.items if population is None else population)
                 if m.category != "correction" and m.source not in EVENT_SOURCES and self.live(m)]
        texts = {m.id: {_stem(w) for w in _words(m.text)} for m in [*known, *pool]}
        tags = {m.id: {_stem(t) for t in m.tags if isinstance(t, str)} if self.use_tags else set() for m in [*known, *pool]}
        rare = max(3, len(known) * 0.15)
        devices = {link for name, link in self._names() if not link.startswith(("area:", "person."))
                   and not {_stem(w) for w in _WORD.findall(name)} <= places
                   and f" {' '.join(_WORD.findall(name))} " in " " + " ".join(_WORD.findall(_normalise(asked))) + " "}
        scored = []
        for order, m in enumerate(pool):
            score = 2.0 if devices & set(m.links) else 0.0
            hits = [(c, bool(c & texts[m.id])) for c in concepts if c & (texts[m.id] | tags[m.id])]
            for concept, own in hits:
                seen = sum(1 for k in known if concept & (texts[k.id] if own else texts[k.id] | tags[k.id]))
                telling = seen <= rare and not concept & dull and (own or len(hits) * 2 >= len(concepts))
                score += 2.0 if telling else 1.0
            if score >= 2 and (devices & set(m.links) or any(not concept & dull for concept, _own in hits)):
                scored.append((score, bool(owner and (m.owner or "").casefold() == owner.casefold()),
                               _STRENGTH.get(m.basis, 0), order, m))
        scored.sort(key=lambda s: s[:4], reverse=True)
        return [m for *_, m in scored]

    def for_prompt(self, asked: str, limit: int, owner: str | None = None, *, strict: bool = False,
                   count: bool = True, pool: list[Memory] | None = None) -> list[Memory]:
        """What the voice is given: pinned ones, the speaker's own (when *owner* is known), then those matching
        what was asked (words and word stems), then the most used lately, then the newest — never more than
        *limit*. *strict*: only the pinned ones and those about what was asked. *count* off: just looking, so
        nothing is marked as used. *pool*: the only ones this person may have (people profiles)."""
        everything = [m for m in (self.items if pool is None else pool) if m.category != "correction" and self.live(m)]
        if limit <= 0:
            return []
        if strict:
            # something personal comes up only when it's about what was asked, pinned or not
            always = [m for m in self.always(everything) if pool is None or not m.person or m.level == "everyday"]
            matched = [m for m in self.matching(asked, everything, owner, population=everything) if m not in always]
            always = always[-max(1, limit - min(len(matched), limit // 2)):]  # a very small limit still leaves room for both
            matched = matched[: limit - len(always)]
            if count:
                about = {m.id for m in self.matching(asked, always, owner, population=everything)} if always else set()
                self.note_used([*(m for m in always if m.id in about), *matched])
            return always + matched
        pinned = [m for m in everything if m.pinned][:limit]
        rest = [m for m in everything if not m.pinned]
        if owner:
            # the person talking: what they said about themselves comes before the rest of the house
            mine = [m for m in reversed(rest) if (m.owner or "").casefold() == owner.casefold()]
            mine = mine[: max(0, (limit - len(pinned)) // 3)]
            pinned = pinned + mine
            rest = [m for m in rest if m not in mine]
        q = _expand(_words(asked))
        asked_links = set(self.links_for(asked)) if asked else set()
        matched: list[Memory] = []
        if q or asked_links:
            scored = []
            for i, m in enumerate(rest):
                words = self._words_of(m)
                score = len(q & words) + 2 * len(asked_links & set(m.links)) + 0.5 * sum(1 for a in q for b in words if a != b and len(a) > 3 and len(b) > 3 and (a in b or b in a))
                if score:
                    scored.append((score, i, m))
            scored.sort(key=lambda t: (-t[0], -_STRENGTH.get(t[2].basis, 0), -t[1]))
            matched = [m for _, _, m in scored][: max(0, (limit - len(pinned)) // 2)]
        chosen = pinned + matched
        left = [m for m in rest if m not in chosen]
        used = sorted((m for m in left if m.used), key=lambda m: (m.used, m.hits), reverse=True)
        newest = list(reversed(left))
        for m in used[: max(0, (limit - len(chosen)) // 2)] + newest:
            if len(chosen) >= limit:
                break
            if m not in chosen:
                chosen.append(m)
        if count:
            self.note_used(matched)
        return chosen

    def note_used(self, memories: list[Memory]) -> None:
        """These were put in front of the voice for a request: what's used is kept longest when memory is full.

        Saved without telling the pages, as nothing they show as a memory's wording has changed."""
        if memories:
            now = dt_util.now().isoformat()
            for m in {m.id: m for m in memories}.values():
                m.used = now
                m.hits += 1
            self._write()

    def note_enforced(self, memory_id: str) -> Memory | None:
        memory = self.get(memory_id)
        if memory is not None:
            memory.enforced += 1
            self._save()
        return memory

    def recent(self, limit: int, *, candidates: list[Memory] | None = None) -> list[Memory]:
        pool = self.items if candidates is None else candidates
        return sorted((m for m in pool if self.live(m)), key=lambda m: (m.hits, m.created), reverse=True)[:limit]
