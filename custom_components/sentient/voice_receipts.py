"""Keep read-only voice requests and claims tied to the current turn's evidence."""
from __future__ import annotations

import re

from .voice_locale import clean


def recorded_display(text: str) -> bool:
    """A request to show a past event is not a request to open a live feed."""
    words = clean(text or "").removeprefix("can you ").removeprefix("could you ").removeprefix("please ")
    if not re.match(r"(?:show|display|play)\b", words):
        return False
    return bool(re.search(
        r"\b(?:last|latest|earlier|previous|recorded|saved)\b.*"
        r"\b(?:person|visitor|detection|event|clip|footage|recording|snapshot)\b", words))


def screen_claim(text: str) -> bool:
    """Catch common unsupported camera display claims, not other uses of 'put'."""
    return bool(re.search(
        r"\b(?:i(?:'ve|’ve| have)? (?:just |now )?(?:put|shown|showed|displayed|opened|pulled up)|"
        r"(?:is|are) now (?:on|showing))\b[^.!?]*\b(?:screen|tablet|display)\b",
        text, re.I))


def system_status(text: str) -> bool:
    """Recognise explicit health questions, not social greetings or appliance queries."""
    return bool(re.search(
        r"\b(?:is everything (?:ok(?:ay)?|working|running)|are (?:all )?(?:the )?systems (?:ok(?:ay)?|working|running)|"
        r"how(?:'s| is) (?:sentient|home assistant|the system|everything running)|"
        r"(?:check|report on) (?:sentient|home assistant|the system)(?: health| status)?|"
        r"are you running (?:fine|fire|ok(?:ay)?))\b", text, re.I))


def health_claim(text: str) -> bool:
    return bool(re.search(
        r"\b(?:everything(?:'s| is) (?:running|working|operating) (?:fine|well|normally|correctly)|"
        r"(?:all )?(?:the )?systems (?:are|look) (?:fine|healthy|normal|ok(?:ay)?)|"
        r"no (?:issues?|problems?|faults?)(?= on| with| detected| found| reported|[.!?]|$))\b",
        text, re.I))


def wants_question(text: str) -> bool:
    if system_status(text) and re.search(r"[.!?]\s*asked me a question[.!?\s]*$", text, re.I):
        return True  # common clipped imperative, only after a status request
    return bool(re.search(
        r"(?:^|[.!?]\s*)(?:(?:can|could) you |please |(?:you (?:were|was)|he was) meant to )?"
        r"ask me (?:a |one )?question(?: (?:also|too|as well|please))?[.!?\s]*$", text.strip(), re.I))
