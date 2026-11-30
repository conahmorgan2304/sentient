"""Answers to the house's own questions, read by plain rules before any AI.

"Fancy a brew?", "Want me to do that for you from now on?" — the reply is nearly always a yes or a no, so
it's read here first: cheaper and faster than the AI, and it can't mistake "it already does that" for a yes.
Only a reply these rules can't place goes to the AI, which then asks again if it's still unclear.
"""

from __future__ import annotations

import re

# "it already does that", "that's already set up", "we've got one for that"
DONE = re.compile(r"\b(?:already|got (?:one|that|it) (?:for|set)|it does (?:that|it)|that'?s (?:set up|sorted|done)|"
                  r"no need,? it)\b", re.I)
NO = re.compile(r"^(?:no|nope|nah|not (?:now|today|tonight|really|yet|at the moment|right now)|no thanks?|no thank you|"
                r"don'?t|do not|leave it|leave that|i'?m (?:ok|okay|fine|good)|it'?s (?:ok|okay|fine)|we'?re (?:ok|fine|good)|"
                r"no need|maybe later|later|another time|never ?mind|forget it|stop)\b", re.I)
YES = re.compile(r"^(?:yes|yeah|yep|yup|yea|aye|sure|ok|okay|alright|all right|please|go on|go ahead|do it|"
                 r"sounds good|why not|definitely|of course|please do|that'?d be (?:great|good|lovely)|lovely|great|"
                 r"perfect|go for it)\b", re.I)
# Positive replies must consist entirely of assent and optional thanks.
# A qualifier such as "yes, but tomorrow" needs clarification, never execution.
PLAIN_YES = re.compile(r"(?:(?:" + YES.pattern.removeprefix("^").removesuffix(r"\b")
                       + r")(?:\s+|$))+(?:thanks|thank you)?", re.I)
NEGATED = re.compile(r"\b(?:no|not|don'?t|never|n'?t)\b", re.I)
MAX_WORDS = 8  # longer replies are more than a yes or a no: the AI reads those
# "Shall I turn it up to 20?" — "Yeah, stick the heating up": a yes that only repeats the question back
# (with a verb of its own) adds nothing new, so it's still a yes. Anything else after the yes goes to the AI.
ECHO_FILLERS = {"put", "stick", "stay", "whack", "bang", "pop", "turn", "set", "switch", "get", "go", "ahead", "do",
                "it", "that", "them", "the", "on", "up", "in", "please", "then", "and", "now", "mate", "love", "thanks",
                "thank", "you"}
ECHO_STOP = {"but", "instead", "except", "only", "just", "tomorrow", "later", "first", "after", "before", "not"}


def _bare(word: str) -> str:
    return word.removesuffix("'s").removesuffix("s'") if len(word) > 3 else word


def classify(text: str, language: str | None = None, asked: str | None = None) -> str | None:
    """'done', 'no', 'yes', or None when it isn't a plain answer.

    With the question that was asked, a yes that only repeats it back is a yes too.
    """
    from .voice_locale import answer

    if local := answer(text, language):
        return local
    words = re.sub(r"[^\w\s']", " ", (text or "").lower()).split()
    if not words:
        return None
    said = " ".join(words)
    if DONE.search(said):
        return "done"
    if len(words) > MAX_WORDS:
        return None
    if NO.match(said):
        return "no"
    if PLAIN_YES.fullmatch(said) and not NEGATED.search(" ".join(words[1:]).replace("why not", "")):
        return "yes"
    if asked and YES.match(said) and not NEGATED.search(" ".join(words[1:])):
        question = {_bare(w) for w in re.sub(r"[^\w\s']", " ", asked.lower()).split()}
        lead = YES.match(said).end()
        rest = [_bare(w) for w in said[lead:].split()]
        if rest and not ECHO_STOP & set(rest) and all(w in question or w in ECHO_FILLERS for w in rest):
            return "yes"
    return None
