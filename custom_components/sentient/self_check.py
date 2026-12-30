"""Checking itself: a reply is compared with what was really done before it's said, with one more try when it falls short.

For two weeks to 21 Dec about one voice answer in ten went wrong in one of two ways: it said something was done when no
tool had done it, or it answered a question about what had happened without looking it up. The first was already caught
before it was spoken, but all the household heard was "I couldn't confirm that an action was completed", and the job
still wasn't done. Now the AI gets one more go, told exactly what was missing: do it, or look it up, or say plainly
that it can't. Whatever comes back is checked again as before, so a false "done" is still never said.

The rules that decide are plain ones; there's one extra AI call, and only for a reply that fell short. Never when
anything may already have been done this turn, so nothing is done twice, and never once the reply is being spoken.
Settings → Voice: "Check its answers before speaking" (on by default). Off: no second try, and the older safeguards
stay. Nothing extra is stored beyond the usual voice check note.
"""

from __future__ import annotations

import re
from typing import Any

CONF_SELF_CHECK = "voice_self_check"  # also the Settings key (config_flow, websocket GROUPS)
DEFAULT = True

CLAIM, PAST, ASK_FIRST, CORRECTED = "claim", "past", "ask_first", "corrected"
_READ_ONLY = re.compile(r"^(?:get|list|search|read|fetch|query|browse)_")
_NOT_ACTIONS = {"ai_task", "conversation", "tts", "stt", "recorder", "system_log", "logger", "persistent_notification"}
# About this house and the people in it, rather than the world ("when was the Battle of Hastings?")
_HOUSE = re.compile(
    r"\b(?:i|we|us|my|our|you|anyone|anybody|someone|somebody|who|house|home|here|room|kitchen|bathroom|bedroom|"
    r"living room|hallway|landing|loft|garage|garden|drive|driveway|gate|door|doorbell|window|camera|heating|heater|"
    r"boiler|thermostat|lights?|lamp|alarm|motion|parcel|package|delivery|post|postman|visitors?|kettle|washing|"
    r"dishwasher|dryer|fridge|freezer|oven|tv|speaker|car|dog|cat|kids|children)\b", re.I)
_WORLD = re.compile(r"\b(?:who|what|when|where) (?:was|were|did|has|had)\b.*\b(?:war|battle|king|queen|president|"
                    r"prime minister|invented|discovered|born|died|world cup|olympics|film|movie|song|album|book)\b", re.I)


# "why is the kitchen cold?" is about now, but the reason is in the records: guessed, it was an invented heating schedule
_WHY_COLD = re.compile(r"^\s*why(?:'s|’s| is| was| does| has)\b.*\b(?:cold|chilly|freezing)\b", re.I)


def is_action(domain: str, service: str) -> bool:
    """Whether a service call can have changed something (so the turn must not be tried again)."""
    return domain not in _NOT_ACTIONS and not _READ_ONLY.match(service or "")


def about_the_house(asked: str) -> bool:
    """A question about something that happened here, which has to be looked up."""
    from .reliability import needs_evidence

    return (needs_evidence(asked) or bool(_WHY_COLD.search(asked))) and bool(_HOUSE.search(asked)) and not _WORLD.search(asked)


def historical_lookup(content: dict[str, Any]) -> bool:
    """A reported successful historical lookup, not merely the end of a tool call.

    This is the minimum gate before historical speech can start. The camera
    and numeric evidence checkers still validate the details of the answer.
    """
    from .conversations import SENTIENT_ACTIONS
    from .reliability import NOT_DONE, _tool_outcome, is_evidence, tool_payload

    name, error, _ = _tool_outcome(content)
    payload = tool_payload(content)
    result, legacy = content.get("result"), content.get("tool_result")
    if (isinstance(result, dict) and isinstance(result.get("data"), dict)
            and isinstance(legacy, dict) and legacy != payload):
        return False  # conflicting modern/legacy result envelopes are not proof
    if (error or not payload or not is_evidence(name) or name in SENTIENT_ACTIONS
            or payload.get("response_type") == "action_done" or payload.get("skipped")
            or str(payload.get("status") or "").casefold() in NOT_DONE):
        return False
    if name == "sentient_evidence":
        sources = payload.get("sources")
        return isinstance(sources, dict) and any(isinstance(source, dict) and source.get("available") is True
                                                 for source in sources.values())
    return True


def falls_short(asked: str, said: str, *, looked: bool, history_missing: bool = False) -> str | None:
    """Why this reply shouldn't be said as it is, for a turn in which nothing was done: CLAIM, PAST or None."""
    from .reliability import actionable_offer, explicit_completion
    from .security_offers import sentences

    if any(explicit_completion(part) and not actionable_offer(part) for part in sentences(said)):
        return CLAIM
    if history_missing or (not looked and about_the_house(asked)):
        return PAST
    return None


def nudge(why: str, asked: str, said: str, names: list[str] | None = None,
          lessons: list[str] | None = None) -> str:
    """What the AI is told for its one more try. English: it answers in the language of the request."""
    said = " ".join((said or "").split())[:300]
    if why == ASK_FIRST:
        what = (f"You changed {', '.join(names or [])}, which is set to ask first and wasn't asked for. It has been put "
                "back. Do what was asked without it, with the right device. If nothing else fits, say so.")
    elif why == CORRECTED:
        what = (f"You changed {', '.join(names or [])}, and you've been corrected on that before: \"{' '.join(lessons or [])}\" "
                "It has been put back. Do what was asked with the right device. If nothing else fits, say so.")
    elif why == PAST:
        what = (f"Your answer was \"{said}\", but it's about something that happened here and you didn't look it up. "
                "Look it up with the right tool first and answer only from what it returns. If it has no record, say so.")
    else:
        what = (f"Your answer was \"{said}\", but no tool did anything, so that isn't true yet. If they asked for "
                "something to be done, do it now with the right tool and then say it's done. If you can't, say so and "
                "why in one sentence. If you were describing something that happened earlier, look it up first.")
    return f"{asked}\n(Check before this is spoken: {what} Reply once, to the person, without mentioning this check.)"

