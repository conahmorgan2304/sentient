"""Truth check before speaking: an AI-written sentence about a device's state is checked against the house first.

The briefing and the voice's replies are written by the AI from facts gathered moments, or hours, earlier. Live
14 Dec the morning briefing said the purifier "remains active" when it had been off since the night before. Here
every plain statement about one device, such as "the back door is open" or "the purifier remains on", is checked
against what Home Assistant reports right now. A statement that doesn't match is put right before it's said ("The
back door is closed."). The same parser as the nightly self-grading is used (`grading.claims`).

It's deliberately narrow, so it never corrects something that was true:

- Only English text is checked, because the sentence patterns are English.
- Only exposed devices are checked: lights, switches, fans, locks, covers, and door, window and gate sensors.
- Only one device in one plain present-tense sentence. Questions, "if", "was", "earlier" and negations are left
  alone.
- A device whose state changed in the last 30 seconds is left alone, because it may still be catching up with what
  was just asked.
- Unknown and unavailable readings are left alone.

No AI and no switch: it's a reliability fix. Each correction is noted on the Mind page under "Where the voice went
wrong", as something put right before it was said.
"""
from __future__ import annotations

from datetime import timedelta
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

SETTLE = timedelta(seconds=30)
_SENTENCE = re.compile(r"[^.!?]+[.!?]*\s*")
_UNKNOWN = {"unknown", "unavailable", ""}
# what "on" means for each kind of thing, in words
_OPEN = {"on": "open", "off": "closed"}
# "Yes." or "No." on its own before a statement that's put right would now say the opposite: it goes too
_ANSWER = re.compile(r"(?:yes|yep|yeah|no|nope)[.!]?", re.I)


def _english(language: str | None) -> bool:
    return not language or str(language).lower().replace("_", "-").split("-")[0] == "en"


def _word(entity_id: str, state: str) -> str | None:
    domain = entity_id.split(".", 1)[0]
    if domain == "binary_sensor":
        return _OPEN.get(state)
    if domain in ("cover", "lock"):
        return state.replace("_", " ")
    if domain in ("light", "switch", "fan"):
        return state if state in ("on", "off") else None
    return None


def _named(name: str) -> str:
    """'Back Door' -> 'The back door'; a name that's someone's ("Sam's lamp") keeps its capitals."""
    name = re.sub(r"\s+(sensor|contact|state)$", "", name.strip(), flags=re.I)
    if re.search(r"'s\b|’s\b", name) or name.lower().startswith("the "):
        return name[0].upper() + name[1:]
    return "The " + name.lower()


def _differs(hass: HomeAssistant, entity_id: str, expected: str, now) -> str | None:
    """The sentence to say instead, when the house says otherwise and has done for a while."""
    state = hass.states.get(entity_id)
    if state is None or state.state in _UNKNOWN or state.state == expected:
        return None
    if now - state.last_changed < SETTLE:
        return None  # still catching up with what was just asked, maybe: leave it
    if state.state.endswith("ing"):
        return None  # opening, closing, locking: on its way, so leave what was said

    word = _word(entity_id, state.state)
    if word is None:
        return None
    return f"{_named(state.name or entity_id)} is {word}."


def check(hass: HomeAssistant, text: str, language: str | None = None) -> tuple[str, list[dict[str, str]]]:
    """(the text with each wrong device statement put right, [{said, fixed, entity_id}])."""
    if not text or not _english(language):
        return text, []
    from .grading import _candidates, claims

    try:
        candidates = _candidates(hass)
    except KeyError:  # Home Assistant's exposure settings aren't loaded (start-up): nothing to check against
        return text, []
    if not candidates:
        return text, []
    now = dt_util.utcnow()
    out: list[str] = []
    fixes: list[dict[str, str]] = []
    for sentence in _SENTENCE.findall(text):
        found = claims(hass, sentence, candidates, live=True)
        fixed = _differs(hass, *found[0], now) if len(found) == 1 else None
        if fixed is None:
            out.append(sentence)
            continue
        fixes.append({"said": sentence.strip(), "fixed": fixed, "entity_id": found[0][0]})
        if out and _ANSWER.fullmatch(out[-1].strip()):
            out.pop()
        out.append(fixed + (" " if sentence != sentence.rstrip() else ""))
    if not fixes:
        return text, []
    return "".join(out).strip(), fixes


def note(rt: Any, fixes: list[dict[str, str]], where: str, asked: str = "") -> None:
    """Note each correction on the Mind page (never in guest mode: what was said stays out of the record)."""
    reliability = getattr(rt, "reliability", None)
    if not fixes or reliability is None or getattr(getattr(rt, "speech", None), "guest_mode", False):
        return
    for fix in fixes:
        reliability.add_put_right(asked=asked or where, said=fix["said"], detail=f"said instead: {fix['fixed']}")
