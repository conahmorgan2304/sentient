"""Corrections that hold: finding the right one for a request, and keeping to it. Plain rules, no AI.

22 Dec, live: three dozen corrections were saved, and the one about the heating had been given three times. Two reasons.
A correction was only put in front of the voice when the request shared two words of three letters or more with it, so
"put the heating on" never brought up '"the heating" means the central heating, not the living room heater'. And even
when it was there, nothing held the voice to it.

* **Finding** (`pick`): words someone put in quotes, a device the correction is about, a word that few corrections use,
  or two ordinary ones. A room by itself isn't enough: every request in the living room would bring all of its notes.
* **Keeping to it** (`avoided`, `breaks`): a correction that says which device *not* to use ("not the …", "rather than
  the …", "do not turn the … on", "… is no longer in use") is checked against what the AI switched on or turned up. A
  device it rules out, that nobody named, is put straight back the way an "ask first" device is (ask_label.py), and
  the AI gets one more go with the correction in front of it. A guess made overnight is never held to, nor a
  correction with a condition in it ("don't … if", "unless"): those need judgement, so they're only shown.
* **Told more than once** (`repeats`): corrections about the same thing are counted, come first, and are offered on the
  Memory page to be made into one.

Setting "Hold it to your corrections" (Settings → Mind, on by default). Off: corrections are found and shown to the AI
as above, and nothing is put back. How often each was used or had to be enforced is kept with the correction itself.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
import re
from typing import Any

from .memory import KIND_WORDS, Memory, _expand, _normalise, _stem, _WORD, _words

CONF_KEEP_CORRECTIONS = "keep_corrections"
LEFT_ALONE = "I've left the {a} as it was, because you've told me not to use it for that."
WHY_TWICE = "you've had to say this more than once; one clear note works better"
LIMIT = 5
MIN_SCORE = 2.0
QUOTED, DEVICE = 5.0, 3.0
POWER = {"light", "switch", "fan", "climate", "input_boolean", "humidifier", "siren"}

_FILLER = {
    "someone", "somebody", "anyone", "people", "person", "user", "house", "home", "room", "say", "says", "said", "saying",
    "tell", "tells", "told", "ask", "asks", "asked", "asking", "mean", "means", "meant", "refer", "refers", "referring",
    "call", "called", "turn", "turns", "turned", "turning", "switch", "switched", "switching", "set", "setting", "put",
    "make", "get", "go", "going", "use", "used", "using", "give", "provide", "check", "look", "show", "want", "wants",
    "need", "needs", "can", "could", "would", "should", "will", "please", "hey", "not", "no", "yes", "never", "always",
    "only", "just", "don't", "doesn't", "isn't", "rather", "than", "instead", "if", "or", "but", "by", "up", "down",
    "off", "out", "over", "again", "still", "already", "right", "now", "then", "one", "any", "all", "some", "there",
    "their", "they", "them", "he", "she", "we", "us", "our", "be", "been", "being", "is", "are", "has", "have", "had",
    "from", "into", "as", "so", "it's", "that's", "i'm", "you're", "same", "new", "other", "without", "after", "before",
    "device", "devices", "work", "works", "working", "worked", "how", "why", "which", "thing", "things", "keep", "main", "first", "back",
}
_RULE = re.compile(r"^(?:[\w'-]+: )?(?:when|whenever|never|always|do not|don't|if)\b|\b(?:do not|don't|never)\b")
_QUOTE = re.compile(r"[\"“”]([^\"“”]{2,60})[\"“”]|(?<!\w)['‘]([^'‘’]{3,60})['’](?!\w)")
# What a correction rules out, up to the end of that part of the sentence
_NOT = re.compile(r"\b(?P<how>not|rather than|instead of|never|don't)\s+(?P<what>[^.,;:!?]+)")
_RETIRED = re.compile(r"\b(?:no longer (?:in use|used|works?|working|here)|should be ignored|not in use|isn't used any ?more)\b")
# "never say…", "don't offer…" are about talking; "don't turn … off" rules out the opposite
_NOT_DOING = re.compile(r"\b(?:say|claim|mention|offer|ask|tell|announce|suggest|assume|wonder|remind|report|off|down|"
                        r"leave|stop|close|lower|dim)\b")
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|until|while|after|before|during|except|at night|overnight|"
                        r"without|more than|less than|above|below|over|for longer)\b|\d")
# A request mentioning a condition is not proof that it is true. Unlike task
# scoping ("when turning the heating up"), these need actual judgement.
_EXPLICIT_CONDITION = re.compile(r"\b(?:if|unless|except|until|while|after|before|during|at night|overnight|"
                                 r"without|more than|less than|above|below|for longer)\b")
_CLAUSE_BOUNDARY = re.compile(r"[,.;:!?]|\bbut\b")


def is_rule(memory: Memory) -> bool:
    """A correction, or a preference or fact worded as an instruction ("When turning the heating up, do not…")."""
    return memory.category == "correction" or (
        memory.category in ("preference", "fact") and bool(_RULE.search(_normalise(memory.text))))


def _plain(text: str) -> str:
    return " " + " ".join(_WORD.findall(_normalise(text))) + " "


def _quoted(text: str) -> list[str]:
    found = [" ".join(_WORD.findall(_normalise(a or b))) for a, b in _QUOTE.findall(text)]
    return [re.sub(r"^(?:the|a|an|my|our) ", "", q) for q in found if q]


def _concepts(text: str, places: Iterable[str]) -> set[str]:
    """What it's about: its words without the everyday ones or the names of rooms, in their plain form."""
    plain = _plain(text)
    for place in places:
        plain = plain.replace(f" {place} ", " ")
    return {_stem(w) for w in _words(plain) if w not in _FILLER}


class Finder:
    """The house's corrections, ready to be matched with what was asked."""

    def __init__(self, store: Any, memories: Iterable[Memory]) -> None:
        self.store = store
        self.names = store._names()
        self.places = [" ".join(_WORD.findall(n)) for n, link in self.names if link.startswith("area:")]
        self.rules = [m for m in memories if is_rule(m) and store.live(m)]
        self.about = {m.id: _concepts(m.text, self.places) for m in self.rules}
        self.common = Counter(w for words in self.about.values() for w in words)
        self.rare = max(3, len(self.rules) * 0.15)

    def score(self, asked: str, memory: Memory, text: str | None = None) -> float:
        """How surely *memory* (or the part of it in *text*) is about what was asked."""
        body = memory.text if text is None else text
        plain = _plain(asked)
        total = QUOTED if any(f" {q} " in plain for q in _quoted(body)) else 0.0
        # a speaker called "Kitchen" isn't what "the kitchen light" is about
        links = {link for name, link in self.names if not link.startswith(("area:", "person."))
                 and (called := " ".join(_WORD.findall(name))) not in self.places and called and f" {called} " in plain}
        theirs = memory.links if text is None else self.store.links_for(text)
        if links & set(theirs):
            total += DEVICE
        wanted = {_stem(w) for w in _expand({w for w in _words(asked) if w not in _FILLER})}
        for place in self.places:
            if f" {place} " in plain:
                wanted -= {_stem(w) for w in place.split()}
        about = self.about.get(memory.id, set()) if text is None else _concepts(text, self.places)
        for word in wanted & about:
            # "light" alone would bring every note about a light to every light
            total += MIN_SCORE if self.common[word] <= self.rare and word not in KIND_WORDS else 1.0
        return total

    def pick(self, asked: str, limit: int = LIMIT) -> list[Memory]:
        found = []
        for i, m in enumerate(self.rules):
            if (score := self.score(asked, m)) >= MIN_SCORE:
                found.append((score + min(2, len(self.repeats(m))) + (0 if m.basis == "guess" else 1), i, m))
        found.sort(key=lambda f: (f[0], f[1]), reverse=True)
        return [m for *_, m in found[:limit]]

    # ----- told more than once ------------------------------------------------------------------
    def same_thing(self, a: Memory, b: Memory) -> bool:
        if a.owner and b.owner and a.owner.casefold() != b.owner.casefold():
            return False
        rooms = [{link for link in m.links if link.startswith("area:")} for m in (a, b)]
        if all(rooms) and not rooms[0] & rooms[1]:
            return False
        devices = {link for link in set(a.links) & set(b.links) if not link.startswith(("area:", "person."))}
        # what they share beyond the device's own name: two notes about one device can be about different things
        name = {_stem(w) for n, link in self.names if link in devices for w in n.split()}
        wa, wb = self.about.get(a.id, set()), self.about.get(b.id, set())
        if len(devices) < 2:
            wa, wb = wa - name, wb - name
        shared = len(wa & wb)
        if len(devices) >= 2 and shared >= 1:
            return True
        return shared >= (2 if devices else 4) and shared >= 0.5 * min(len(wa), len(wb))

    def repeats(self, memory: Memory) -> list[Memory]:
        """Other corrections a person gave about the same thing: each is a time the first one didn't hold."""
        return [m for m in self.rules if m.id != memory.id and m.basis != "guess" and self.same_thing(memory, m)]

    # ----- what a correction rules out -----------------------------------------------------------
    def _devices(self, text: str) -> list[str]:
        """Devices named in *text*, the longest name winning ("the bedroom lamp" isn't also "the lamp")."""
        plain, found = _plain(text), []
        for name, link in self.names:
            words = f" {' '.join(_WORD.findall(name))} "
            if len(words) > 2 and words in plain:
                plain = plain.replace(words, " | ")
                if link.split(".", 1)[0] in POWER:
                    found.append(link)
        return found

    def avoided(self, memory: Memory) -> dict[str, str | None]:
        """Devices this correction says not to use: {entity id: the rest of the correction, which says when}. None as
        the "when" means whatever was asked."""
        if memory.basis == "guess":
            return {}
        text = _normalise(memory.text)
        if _EXPLICIT_CONDITION.search(text):
            return {}
        if _RETIRED.search(text):
            if re.search(r"\b(?:when|whenever)\b", text):
                return {}
            retired = {}
            for marker in _RETIRED.finditer(text):
                # The subject is before this retirement claim, not every
                # device mentioned in the memory (including its replacement).
                subject = _CLAUSE_BOUNDARY.split(text[:marker.start()])[-1]
                devices = self._devices(subject)
                if (len(devices) == 1 and not _NOT_DOING.search(subject) and not _NOT.search(subject)
                        and not re.search(r"\b(?:not|never|don't)\s*$", subject)):
                    retired[devices[0]] = None
            return retired
        out: dict[str, str | None] = {}
        for clause in _NOT.finditer(text):
            what = clause["what"]
            if _NOT_DOING.search(what) or _CONDITION.search(what):
                continue
            rest = text[:clause.start()] + " . " + text[clause.end():]
            for entity_id in self._devices(what):
                if entity_id not in self._devices(rest):  # "the lamp, not the lamp's timer": can't tell them apart
                    out[entity_id] = rest
        return out

    def breaks(self, said: Iterable[str], entity_id: str, room: str | None = None) -> Memory | None:
        """The correction that using *entity_id* for this request goes against, if there is one."""
        said = [s for s in said if s]
        for m in reversed(self.rules):  # the newest first
            avoided = self.avoided(m)
            if entity_id not in avoided:
                continue
            when = avoided[entity_id]
            if when is None:
                return m
            place = re.match(r"^in the ([\w' ]+?),", when)
            if place and room and place[1] in self.places and _plain(room).strip() != place[1] \
                    and not any(f" {place[1]} " in _plain(s) for s in said):
                continue  # what "the light" means in another room
            if any(self.score(s, m, when) >= MIN_SCORE for s in said):
                return m
        return None


def for_prompt(store: Any, memories: Iterable[Memory], asked: str) -> tuple[list[Memory], list[str]]:
    """The corrections to put in front of the voice for this request, and their lines."""
    finder = Finder(store, memories)
    chosen = finder.pick(asked) if asked else [m for m in finder.rules if m.category == "correction"][-LIMIT:]
    lines = []
    for m in chosen:
        note = " (a guess)" if m.basis == "guess" else " (you've been told this more than once)" if finder.repeats(m) else ""
        lines.append(f"- {m.text[:240]}{note}")
    return chosen, lines
