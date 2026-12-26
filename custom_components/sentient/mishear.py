"""Ask again when a speaker heard only part of a sentence, with no AI call.

Live 19 Dec at 14:13 the kitchen speaker turned something into "I'm all I'm thinking about is I." The AI answered it
like a remark ("That sounds like a bit of a quiet moment for reflection. Is there something particular on your
mind…?") and the speaker kept listening. A sentence that stops on "the", "and" or "I", or is nothing but "um", wasn't
said like that: the speaker missed the end, or caught the television. Answering it costs a model call, says something
that makes no sense to the person, and an open microphone can pick up more of the same.

Now such a request gets "Sorry, I didn't catch that." and the conversation ends, so the person just asks again. It is
deliberately narrow: only a request that ends on a word a sentence can't end on, or is only filler, and only when it
came from a speaker (typed text isn't misheard) and isn't an answer to something the house just asked (those have
their own handling). English only: the word lists are English.

A whole sentence can be the television too. 26 Dec, live: film lines got chatty answers with a question on the end, and
the open microphone heard the next line. A plain statement to nobody in particular, with nothing about the house in it
(see ``overheard``), still goes to the AI, which may know better, but the answer is one short sentence that asks
nothing and the speaker stops listening afterwards.

There's a switch in Settings (on by default), for both. Nothing is stored apart from a count on the Mind page.
"""

from __future__ import annotations

import re

CONF_MISHEAR_GUARD = "mishear_guard"  # also the Settings key (config_flow, websocket GROUPS)
DEFAULT = True
REPLY = "Sorry, I didn't catch that."

# A sentence doesn't end on these: an article, a joining word, a possessive or "I" on its own.
DANGLING = {"the", "a", "an", "and", "or", "but", "my", "your", "our", "their",
            "i", "i'm", "i've", "i'll", "i'd"}
FILLER = {"um", "umm", "uh", "uhh", "er", "erm", "hmm", "hm", "mm", "mmm", "ah", "oh", "huh", "eh"}
# "Who am I", "Can I", "Shall I": a question may end on "I"
_QUESTION = re.compile(r"^\s*(?:who|what|where|when|why|how|which|whose|am|are|is|can|could|shall|should|will|"
                       r"would|do|does|did|may|might|have|has)\b", re.I)
_WORD = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?")


def unclear(text: str, language: str | None) -> bool:
    """True when *text* can't be what someone meant to say: it stops mid-sentence or is only filler."""
    if language and not language.lower().startswith("en"):
        return False
    words = _WORD.findall((text or "").replace("\u2019", "'"))
    if not words:
        return False  # nothing at all is handled where it always was (the conversation just ends)
    lowered = [w.lower() for w in words]
    if all(w in FILLER for w in lowered):
        return True
    last, raw = lowered[-1], words[-1]
    if last not in DANGLING:
        return False
    if raw == "A" and len(words) > 1:
        return False  # a name or label: "play Lady A", "block A"
    if last.startswith("i") and (text.rstrip().endswith("?") or _QUESTION.match(text)):
        return False
    return True


# What the AI is told for a line that sounds overheard. It decides: these rules can't know what a sentence means.
OVERHEARD_LINE = ("This may be the television or people talking to each other, not something said to you. If it's plainly "
                  "a request or a question for you, deal with it as usual. Otherwise reply with one short, plain sentence: "
                  "ask nothing, offer nothing and don't look anything up.")
# Said to the house: it speaks of or to someone here, or of something a house does.
_TO_THE_HOUSE = re.compile(
    r"\b(?:i|i'm|i've|i'll|i'd|me|my|mine|we|we're|we've|we'll|us|our|you|you're|you've|your|yours|please|thanks|thank|"
    r"hello|hi|hey|good (?:morning|afternoon|evening|night)|goodnight|goodbye|bye|yes|yeah|yep|no|nope|nah|okay|ok|sorry|"
    r"room|kitchen|bathroom|bedroom|hallway|landing|loft|garage|garden|shed|drive|driveway|gate|door|doorbell|window|"
    r"curtains?|blinds?|camera|heating|heater|boiler|radiator|thermostat|lights?|lamps?|plugs?|switch|fan|purifier|alarm|motion|parcel|"
    r"package|delivery|visitors?|kettle|washing|dishwasher|dryer|fridge|freezer|oven|cooker|tv|telly|television|speakers?|"
    r"weather|forecast|rain|news|radio|music|songs?|playlist|volume|timers?|reminders?|list|shopping|calendar|appointment|"
    r"temperature|degrees|battery|batteries|power|energy|electricity|scene|routine|bins?|bed|tablet|phone|here|"
    r"cold|hot|warm|freezing|chilly|dark|bright|loud|noisy|stuffy|smells?|today|tonight|tomorrow|percent)\b", re.I)
# Sentences that ask for something open like this (questions have their own list above).
_REQUEST = re.compile(
    r"^\s*(?:turn|switch|set|put|open|close|shut|lock|unlock|start|stop|play|pause|resume|skip|next|previous|tell|remind|"
    r"add|remove|delete|cancel|make|check|show|find|call|ask|send|say|repeat|read|give|get|let|dim|raise|lower|increase|"
    r"decrease|change|boost|run|wake|search|look|watch|remember|forget|announce|describe|explain|define|spell|translate|"
    r"calculate|convert|count|sing|help|leave|keep|try|go|come|be|don't|do|did|does|won't|isn't|aren't|wasn't|weren't|"
    r"who's|what's|where's|when's|how's|why's|anything|anyone|any|was|were|whether)\b", re.I)


# "That didn't work", "it's still on": about what the house has just done.
_ABOUT_JUST_NOW = re.compile(r"^\s*(?:(?:that|this|it|nothing|everything|still|not|wrong)(?:'\w+)?)\b", re.I)


def overheard(text: str, language: str | None) -> bool:
    """True for a plain statement that doesn't sound meant for the house: a film line, say. English only."""
    if language and not language.lower().startswith("en"):
        return False
    said = " ".join((text or "").replace("\u2019", "'").split())
    if len(_WORD.findall(said)) < 3 or "?" in said or any(c.isdigit() for c in said):
        return False
    if _ABOUT_JUST_NOW.match(said):
        return False
    return not (_QUESTION.match(said) or _REQUEST.match(said) or _TO_THE_HOUSE.search(said))
