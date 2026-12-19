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

There's a switch in Settings (on by default). Nothing is stored apart from a count on the Mind page.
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
