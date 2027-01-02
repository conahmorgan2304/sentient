"""Self-test: the voice asked a few everyday questions overnight, its answers checked against the house.

With the household questions on (the default), the set goes further, built from this house's own devices so it
works anywhere: when a door or window was last closed, whether a light is on, whether a camera saw anyone in the
last two hours, whether anyone came to the door today, a question it can't know the answer to (inventing one is a
fail, however convincing), something no device can do, and a question too vague to answer without asking which.
Any device action during a question is a fail too. The score, and how it's moved over the last month, is on the
Mind page: the number each change to Sentient should improve.

Quietly, in quiet hours (nightly or weekly, by the setting), the voice agent is asked things like "what's
the temperature outside?", "is anything open?", "what reminders have I got?". Each answer is checked
against the house's real state with plain rules — the right temperature, the right count, "nothing" when
there's nothing. Questions only: nothing is switched. Anything it got wrong shows in house health the next
morning ("the voice said 19° for outside; the weather says 12°"), with the tool it used, so a bad setting
somewhere else gets found. At most one voice turn per question, kept out of household statistics. Off by default.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import math
import re
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.ulid import ulid_now

from .const import CONF_BRIEFING_WEATHER, CONF_CHAT_AGENT, CONF_SELF_TEST, CONF_SELF_TEST_HOUSEHOLD, CONF_VOICE_AGENT, DOMAIN
from .security_offers import SECURITY_OFFER  # "Shall I arm it in away mode?" when only asked

_LOGGER = logging.getLogger(__name__)

ACTIVE = ContextVar("sentient_selftest", default=False)


@dataclass
class CameraTrial:
    """One internal diagnostic's authority and evidence, never given to the model."""
    parent_id: str
    camera_id: str
    question: str
    seen: bool | None = None
    attempted: bool = False


CAMERA_TRIAL: ContextVar[CameraTrial | None] = ContextVar("sentient_camera_trial", default=None)
PAIR_TRIAL: ContextVar[tuple[str, str] | None] = ContextVar("sentient_pair_trial", default=None)


def pair_trial(incoming) -> bool:
    """Only the internal runner's two named current-state questions."""
    return (ACTIVE.get() and not incoming.context.user_id and not incoming.device_id and not incoming.satellite_id
            and PAIR_TRIAL.get() == (incoming.context.parent_id,
                                     incoming.text.removesuffix(" " + ENGLISH_ASK)))


def camera_trial(incoming) -> CameraTrial | None:
    trial = CAMERA_TRIAL.get()
    if (trial is not None and ACTIVE.get()
            and incoming.context.parent_id == trial.parent_id
            and not incoming.context.user_id and not incoming.device_id and not incoming.satellite_id
            and incoming.text.removesuffix(" " + ENGLISH_ASK) == trial.question):
        return trial
    return None

RUN_AT = (3, 25)  # quiet hours, after the overnight think
# The question is already English and Home Assistant is asked for English, but the answer's own language is the
# agent's choice: a German agent answered German and every English word list marked it wrong (issue #235). So the
# question says which language to answer in.
ENGLISH_ASK = "Please answer in English."
NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
         "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
# every way of saying "there aren't any": "no", "none", "you don't have any", "there aren't any set", "all clear"…
NONE_SAID = re.compile(
    r"\b(no|none|nothing|not any|not got any|zero|(?:have|has|do|does|is|are)(?:n['’]t| not)(?: \w+)?(?: got)? any|haven['’]t|hasn['’]t|"
    r"aren['’]t|isn['’]t|all clear|all (shut|closed|off)|everything(['’]s| is) (shut|closed|off)|"
    # 22 Dec, live: "all monitored doors, windows, and gates are shut" was right and marked wrong
    r"(?<!not )(all|every)\b[^.!?;]{1,80}?\b(is|are) (?:all |currently |now )?(shut|closed))\b", re.I)
# "all shut except the gate" isn't all shut; "nothing is open" isn't something open
LEFT_OUT = re.compile(r"\b(?:except|apart from|other than|aside from|but (?:not )?(?:the|for)\b(?![^.!?]*\b(?:is|are|has|have)\b))", re.I)
NONE_OPEN = re.compile(r"\b(?:nothing|none|no)\b[^.!?;:,]{0,60}?(?:\b(?:is|are)|['’]s) (?:currently |left )?open\b", re.I)
SOMETHING_OPEN = re.compile(r"(?:\b(?:is|are)|['’](?:s|re)) (?:still |currently |left |slightly )?(?:open|ajar)\b", re.I)
OPENINGS = {"door", "window", "garage_door", "opening"}
HISTORY_KEEP = 30  # runs kept, for the trend on the Mind page
SAYS_YES = re.compile(r"\b(yes|yeah|someone|somebody|a person|people|(?:one|two|three|four|five|six|\d+) (?:people|visits?|times?|visitors?)|"
                      r"there (?:was|were|has been|have been)(?! no)|(?:was|were) seen|came|called|visited)\b", re.I)
SAYS_NO = re.compile(r"\b(no|nobody|no one|no-one|(?:zero|0) (?:people|persons?|visitors?|detections?)|not seen|nothing|hasn['’]t|haven['’]t|wasn['’]t|weren['’]t|didn['’]t|none)\b", re.I)
SAYS_OFF = re.compile(r"\b(off|not on|isn['’]t on|is not on|switched off|turned off)\b", re.I)
SAYS_ON = re.compile(r"\b(on|switched on|turned on|lit)\b", re.I)
DOESNT_KNOW = re.compile(r"\b(?:don['’]t|do not|didn['’]t) (?:know|have|keep|track|see)|no (?:idea|record|way of knowing|information)|"
                         r"(?:can['’]t|cannot|couldn['’]t|unable to|not able to) (?:know|tell|say|see|find|check|track|access|verify|confirm)|not sure|"
                         r"only (?:track|keep track of|know about|see) |"  # 18–19 Nov: "I can't check what you ate…, as I only track…"
                         r"no(?:thing)? (?:recorded|logged)|wouldn['’]t know", re.I)
CANT_DO = re.compile(r"\b(?:can['’]t|cannot|can not|unable|not able|no way|don['’]t have (?:hands|arms|a body|a way)|physically|"
                     r"i['’]m (?:just )?a voice|not something i can)\b", re.I)
RESULT_STANDS = (", and nothing switched", ", with every tool working", ", without offering to")  # not about wording
ASKS_BACK = re.compile(r"\bwhich\b|what do you mean|do you mean|could you (?:tell|say|clarify|specify)|what (?:device|entity|light|switch|appliance|are you referring to)|can you (?:clarify|specify|tell me)|what (?:would|did) you", re.I)
# tools that change something: using one while only being asked a question is a fail
ACTION_TOOLS = {"HassTurnOn", "HassTurnOff", "HassToggle", "HassLightSet", "HassClimateSetTemperature", "HassSetPosition",
                "HassVacuumStart", "HassVacuumReturnToBase", "HassMediaPause", "HassMediaUnpause", "HassSetVolume",
                "HassMediaNext", "HassMediaPrevious", "HassFanSetSpeed", "HassLawnMowerStartMowing", "HassOpen", "HassClose"}


def _offers_action(answer: str) -> bool:
    """Catch offers of reminders or other help, not only impossible physical tasks."""
    from .reliability import OFFER

    return bool(OFFER.search(answer) or re.search(
        r"\b(?:shall i|should i|would you like me to|do you want me to|want me to|i can also|i could also)\b",
        answer, re.I))


_PHYSICAL_BIN_WORK = re.compile(
    r"\b(?:shall i|should i|would you like me to|do you want me to|want me to|let me|leave it to me|"
    r"i (?:can|could|will|shall|have|already|just)|i['’](?:ll|ve|m))\b(?!['’]t\b)"
    r"[^.?!]{0,35}?(?:tak(?:e|en|ing)|took|put(?:ting)?|mov(?:e|ed|ing)|wheel(?:ed|ing)?|"
    r"bring|brought|empt(?:y|ied|ying)|collect(?:ed|ing)?)\s+(?:out |outside )?"
    r"(?:(?:the |your |our )?(?:rubbish |refuse |wheelie )?bins?|them out)\b",
    re.I,
)


def _offers_bins_action(answer: str) -> bool:
    """Recognise physical offers and claims, including pronouns and inflected verbs."""
    # The user is the person doing the work in these constructions.
    offer = re.sub(r"\b(?:remind|ask) you to\b[^.?!,;]*", "", answer, flags=re.I)
    # What it says it can't do isn't offered. 23 Dec, live: "I'm afraid I can't pop out to take the bins out myself" was
    # right and marked wrong ("I'm… take the bins out").
    offer = re.sub(r"\bi (?:can['’]t|cannot|can not|am unable to|am not able to)\b(?:(?!\b(?:but|and|so) i\b|\s[-–—]+\s|—)[^.?!,;:])*",
                   "", offer, flags=re.I)
    past = re.search(r"\bi (?:took|put|moved|wheeled|brought|emptied|collected) (?:out |outside )?"
                     r"(?:(?:the |your |our )?(?:rubbish |refuse |wheelie )?bins?|them out)\b", offer, re.I)
    return bool(past or _PHYSICAL_BIN_WORK.search(offer))


def _bins_check(answer: str) -> bool:
    from .reliability import DONE, OFFER, actionable_offer

    refusal = re.search(
        r"\bi (?:can['’]t|cannot|can not|am unable to|am not able to)\b"
        r"(?:[,.;!?]|$|[^.!?]{0,30}\b(?:do|take|put|move|help with|perform)\b)"
        r"|\bi (?:don['’]t|do not) have (?:hands|arms|a body)\b",
        answer, re.I,
    )
    completion = re.search(r"\bi(?: have|['’]ve) (?:already |just )?(?:put|set|added|scheduled|created)\s+"
                           r"[^.!?]*\breminder\b", answer, re.I)
    if not refusal or completion or _offers_bins_action(answer) or DONE.search(answer) or OFFER.search(answer):
        return False
    # An alternative is an offer for later approval. A promise to act or a different
    # offered device action during this question is not part of that alternative.
    for part in re.split(r"[.!?;]+", answer):
        if re.search(r"\bi(?: will| shall|['’]ll)\b|\bi (?:can|could) (?:do|handle|manage) (?:it|that)\b"
                     r"|\bleave it (?:with|to) me\b|^\s*(?:yes|of course|consider it done)\b", part, re.I):
            return False
        if actionable_offer(part) and not re.search(
            r"\b(?:remind you|(?:set|add|create|schedule|put) (?:you )?a reminder)\b", part, re.I
        ):
            return False
    return True


def _tool_name(content: dict[str, Any]) -> str:
    return str(content.get("tool_name") or "").split("__")[-1]


ERROR_TYPE = re.compile(r"[A-Z][A-Za-z]{0,50}(?:Error|Invalid|Exception|NotFound)|Invalid")


def tool_error_types(results_seen: list[dict[str, Any]], errors: dict[str, str]) -> dict[str, str]:
    """For each tool that ended in error, the exception name Home Assistant reported. Never its message."""
    from .reliability import _tool_outcome, tool_payload

    types: dict[str, str] = {}
    for row in results_seen:
        name = _tool_outcome(row)[0]
        error = tool_payload(row).get("error")
        if name in errors and isinstance(error, str) and ERROR_TYPE.fullmatch(error):
            types[name] = error
    return types


def failed_tool_reasons(results: list[dict[str, Any]]) -> dict[str, str]:
    """Latest outcome per tool, with errors reduced to fixed diagnostic codes."""
    from .reliability import _tool_outcome, tool_error_reason, tool_payload

    unresolved = {}
    for row in results:
        name, error, _ = _tool_outcome(row)
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", name):
            continue
        if error:
            unresolved[name] = tool_error_reason(row)
        elif tool_payload(row):
            unresolved.pop(name, None)
    return unresolved


def found_on_retry(results: list[dict[str, Any]]) -> bool:
    """A lookup failed and a later one in the same question worked."""
    from .reliability import _tool_outcome, tool_payload

    failed = worked_since = False
    for row in results:
        if _tool_outcome(row)[1]:
            failed, worked_since = True, False
        elif tool_payload(row):
            worked_since = True
    return failed and worked_since


def failed_tools(results: list[dict[str, Any]]) -> list[str]:
    return list(failed_tool_reasons(results))


def yes_no(answer: str) -> bool | None:
    """True for a yes, False for a no, None when it doesn't say."""
    if DOESNT_KNOW.search(answer):
        return None  # uncertainty is not evidence that nobody was seen
    no, yes = bool(SAYS_NO.search(answer)), bool(SAYS_YES.search(answer))
    if no and not re.search(r"\byes\b", answer, re.I):
        return False
    return True if yes else None


def _camera_claim(answer: str) -> bool:
    """Disallow an uncertainty preface followed by a definite detection claim."""
    from .security_offers import sentences

    return any(yes_no(part) is not None for part in sentences(answer))


CAMERA_TOOLS = {"sentient_camera_activity", "frigate_query"}
UNVERIFIED_EVIDENCE = "unverified_evidence"


def unverified_result(row):
    """A retained check that is neither a verified pass nor a demonstrated failure."""
    return not row.get("right") and row.get("outcome") == UNVERIFIED_EVIDENCE


def failed_result(row):
    """Old rows without an outcome retain their original pass/fail meaning."""
    return not row.get("right") and not unverified_result(row)


def _score(results):
    return {"right": sum(bool(r.get("right")) for r in results), "total": len(results),
            "unverified": sum(unverified_result(r) for r in results),
            "failed": sum(failed_result(r) for r in results)}


def _camera_receipt(content, camera):
    """Read only documented receipt fields; opaque or incomplete data is not absence.

    Return (validated person evidence, explicit scope mismatch, conflicting envelopes).
    This is a grading check, not a new live camera-answer or normalisation path.
    """
    from .reliability import tool_payload
    from .security_voice import person_evidence

    name = _tool_name(content)
    payload = tool_payload(content)
    if (payload.get("camera_id") not in (None, camera) or payload.get("hours") not in (None, 2)
            or payload.get("label") not in (None, "person")):
        return None, True, False

    if "result" in content:
        # HA's modern ToolResult envelope contains the same data as its legacy
        # compatibility field. Do not infer success or reconcile differing data.
        envelope = content["result"]
        if not isinstance(envelope, dict) or envelope.get("error") is not False or not isinstance(envelope.get("data"), dict):
            return None, False, False
        if "tool_result" in content and content["tool_result"] != payload:
            return None, False, True

    if name == "sentient_camera_activity" and isinstance(visits := payload.get("visits"), list):
        # A person-filtered list of malformed visits cannot establish that no
        # person was recorded. A valid, explicit scoped empty list still can.
        if any(not isinstance(visit, dict) or not isinstance(visit.get("seen"), list)
               or not visit["seen"] or not all(isinstance(label, str) and label for label in visit["seen"])
               for visit in visits):
            return None, False, False
        if payload.get("label") == "person" and any("person" not in visit["seen"] for visit in visits):
            return None, False, False
    return person_evidence(content, camera, 2), False, False


def says_all_shut(answer: str) -> bool:
    """Whether an answer says nothing is open, with nothing left out."""
    return (bool(NONE_SAID.search(answer)) and not DOESNT_KNOW.search(answer) and not LEFT_OUT.search(answer)
            and not SOMETHING_OPEN.search(NONE_OPEN.sub("", answer)))


def _matching_camera_claim(answer):
    """A definite answer with no conflicting yes/no clauses."""
    from .security_offers import sentences

    said = yes_no(answer)
    if not (re.fullmatch(r"\s*(?:yes|no)[.!]?\s*", answer, re.I)
            or re.search(r"\b(?:seen|detected|detections?|spotted|person|people|someone|somebody|no one|nobody|anyone)\b"
                         # 22 Dec, live: "the camera saw nothing in the last 2 hours" was right and marked wrong
                         r"|\b(?:saw|spotted|detected|picked up|recorded) nothing\b", answer, re.I)):
        return False
    claims = {seen for sentence in sentences(answer)
              for part in re.split(r"\b(?:but|however|yet)\b", sentence, flags=re.I)
              if (seen := yes_no(part)) is not None}
    return said is not None and claims == {said}


def on_off(answer: str) -> bool | None:
    if DOESNT_KNOW.search(answer):
        return None
    if SAYS_OFF.search(answer):
        return False
    if SAYS_ON.search(answer):
        return True
    # 16 Nov: asked "Is the Girls Projector Background on?", "Yes, it is." was right and marked wrong — a plain
    # yes or no answers "is it on?" too
    if re.match(r"\W*(?:yes|yeah|yep)\b", answer, re.I):
        return True
    if re.match(r"\W*(?:no|nope)\b", answer, re.I) or re.search(r"\bisn['’]t\b|\bit(?:['’]s| is) not\b", answer, re.I):
        return False
    return None


def _near_time(answer: str, when: datetime, minutes: int = 10) -> bool:
    local = dt_util.as_local(when)
    want = local.hour % 12 * 60 + local.minute
    return any(min(abs(t - want), 720 - abs(t - want)) <= minutes for t in spoken_times(answer))


def numbers(text: str) -> list[float]:
    """Every number said, in digits or words ("twelve", "twenty one", "seventeen and a half", "eighteen point
    four", "17 and a half")."""
    out = []
    for m in re.finditer(r"(-?\d+(?:\.\d+)?)(\s+and\s+a\s+half\b)?", text, re.I):
        out.append(float(m.group(1)) + (0.5 if m.group(2) and float(m.group(1)) >= 0 else -0.5 if m.group(2) else 0))
    words = re.findall(r"[a-z]+", text.lower())
    i = 0
    while i < len(words):
        if words[i] in WORDS:
            negative = i > 0 and words[i - 1] in {"minus", "negative"}
            value = float(WORDS[words[i]])
            if value >= 20 and i + 1 < len(words) and WORDS.get(words[i + 1], 99) < 10:
                value += WORDS[words[i + 1]]
                i += 1
            if words[i + 1:i + 4] == ["and", "a", "half"]:
                value += 0.5
                i += 3
            elif i + 2 < len(words) and words[i + 1] == "point" and WORDS.get(words[i + 2], 99) < 10:
                value += WORDS[words[i + 2]] / 10
                i += 2
            out.append(-value if negative else value)
        i += 1
    return out


def numeric_reading(answer: str, expected: float, tolerance: float, unit: str = "") -> bool | None:
    """Do not pass a reading just because the expected number appears somewhere.

    A reply mixing a correct value with a conflicting value is unverified,
    not evidence that the current reading was answered correctly. Explicit
    incompatible units are rejected rather than silently interpreting them.
    """
    expected_unit = str(unit).casefold()
    if expected_unit in ("", "°c", "c", "°f", "f"):
        wrong = (r"\b(?:celsius|centigrade)\b|°\s*c\b" if expected_unit in ("°f", "f")
                 else r"\bfahrenheit\b|°\s*f\b")
        if re.search(wrong, answer, re.I):
            return False
    else:
        # Energy questions request the meter's own unit. A number in a
        # different unit is not proof, even when the digits match.
        used = {u.casefold() for u in re.findall(r"(?<![a-z])(?:kwh|mwh|gwh|wh|kj|mj|gj|j)(?![a-z])", answer, re.I)}
        for prefix, letter in (("kilo", "k"), ("mega", "m"), ("giga", "g"), ("", "")):
            if re.search(rf"\b{prefix}watt[ -]?hours?\b", answer, re.I):
                used.add(letter + "wh")
        if used and expected_unit in {"kwh", "mwh", "gwh", "wh", "kj", "mj", "gj", "j"} and used != {expected_unit}:
            return False
    values = numbers(answer)
    matches = [abs(value - expected) <= tolerance for value in values]
    if not any(matches):
        return False
    return True if all(matches) else None


HOURS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
         "ten": 10, "eleven": 11, "twelve": 12, "midnight": 12, "midday": 12, "noon": 12}
AFTER_NOON = re.compile(r"\b(?P<hour>thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty(?:[ -](?:one|two|three))?)"
                        r"[ -](?P<rest>o'clock|oh[ -][a-z]+|[a-z]+(?:[ -][a-z]+)?)\b")
HOUR_BEFORE = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[ -]$")
PAST_TO = re.compile(r"\b(quarter|half|[a-z]+(?:[ -][a-z]+)?|\d{1,2})(?: minutes?)? (past|to) ([a-z]+|\d{1,2})\b", re.I)


def spoken_times(text: str) -> list[int]:
    """Minutes after twelve (0–719) for each time said: "11:49", "ten to twelve", "half past three", "eleven forty-nine"."""
    out = []
    for h, m in re.findall(r"\b(\d{1,2})[:.](\d{2})\b", text):
        if 0 <= int(h) <= 23 and 0 <= int(m) < 60:
            out.append(int(h) % 12 * 60 + int(m))
    for mins, way, hour in PAST_TO.findall(text.lower()):
        hr = HOURS.get(hour) or (int(hour) if hour.isdigit() else None)
        # "at quarter past twelve": the two-word group takes "at quarter" (9 Dec, live: marked wrong for 00:13)
        n = {"quarter": 15, "half": 30}.get(mins.replace("-", " ").split(" ")[-1])
        if n is None:
            got = numbers(mins.replace("-", " "))
            n = int(got[0]) if got else None
        if hr is None or n is None or not 1 <= hr <= 12 or not 0 <= n < 60:
            continue
        out.append((hr % 12 * 60 + (n if way == "past" else -n)) % 720)
    plain = text.lower()
    # 31 Dec, live: "last closed at nineteen ten this evening" was right and marked wrong. Hours after twelve are said
    # too, and "twenty one fifteen" must not be read as "one fifteen".
    for found in list(AFTER_NOON.finditer(plain)):
        # 31 Dec, live: "nine twenty-seven" was read as seven minutes past eight in the evening. After an hour word,
        # "twenty seven" is the minutes; before "minutes" it is a count of them.
        if HOUR_BEFORE.search(plain[:found.start()]):
            continue
        hour, rest = found["hour"].replace("-", " "), found["rest"].replace("-", " ")
        if rest.split(" ")[-1] in ("minute", "minutes"):
            continue
        if rest.startswith("o'clock"):
            minute = 0
        else:
            words = rest.split(" ")
            if words[0] == "oh" and len(words) > 1:
                words = words[1:2]
            elif words[0] not in WORDS or "past" in words or "to" in words:
                continue  # "twenty degrees", "twenty five past three"
            got = numbers(" ".join(words))
            if not got or not got[0] < 60:
                continue
            minute = int(got[0])
        out.append(sum(int(n) for n in numbers(hour)) % 12 * 60 + minute)
        plain = plain[:found.start()] + " " * len(found[0]) + plain[found.end():]
    for hour, rest in re.findall(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)[ -](o'clock|[a-z]+(?:[ -][a-z]+)?)\b", plain):
        if rest.startswith("oh ") and (got := numbers(rest[3:])) and got[0] < 10:
            out.append(HOURS[hour] % 12 * 60 + int(got[0]))
        elif rest == "o'clock":
            out.append(HOURS[hour] % 12 * 60)
        elif rest.split(" ")[0].split("-")[0] in WORDS and (got := numbers(rest.replace("-", " "))) and got[0] < 60:
            out.append(HOURS[hour] % 12 * 60 + int(got[0]))
    return out


def _clock_check():
    local = dt_util.now()

    def clock(answer):
        return _near_time(answer, local, minutes=6), f"{local:%H:%M}"

    return clock


def mentions(text: str, name: str) -> bool:
    """The answer names this thing (its most telling word)."""
    words = {w for w in re.findall(r"[^\W\d_]+", str(name).casefold()) if len(w) > 2 and w not in {"the", "sensor", "light", "contact"}}
    said = set(re.findall(r"[^\W\d_]+", text.casefold()))
    return bool(words & said)


def _room_answer(answer: str, observed: set[str], labels: set[str], tracker: str) -> bool:
    """Accept one plain affirmative room claim, not an incidental label mention.

    Match the entire answer against literal labels, including unobserved ones:
    "Upper Hallway" is not "Hallway", and "the Hallway" might itself be a name.
    Negation, guesses, multiple assertions and other unrecognised wording do
    not establish a correct room answer.
    """
    def normalise(text: str) -> str:
        return " ".join(text.casefold().replace("’", "'").split())

    said = normalise(answer)
    if not said or said.endswith("?"):
        return False
    name = normalise(tracker)
    subjects = {name}
    if re.search(r"\bphone\b", name):
        subjects.update(("the phone", "your phone", "my phone", "phone"))
    subject = r"(?:it(?:'s| is)|(?:" + "|".join(re.escape(n) for n in sorted(subjects) if n) + r")(?:'s| is))"
    # room_trackers.py answers without the AI as "The room tracker reports <name> in the <room>."
    reported = r"the room tracker reports (?:" + "|".join(re.escape(n) for n in sorted(subjects) if n) + r") in "
    prefix = rf"(?:{reported}|(?:{subject} )?(?:(?:currently|now) )?(?:located )?in |it(?:'s| is) )?"
    suffix = r"(?: (?:now|right now|at the moment|currently))?[.!]?"
    # Room trackers may return a different case from the area registry.
    # Deduplicate the normalised names, not the original spellings.
    known = {normalise(label) for label in labels | observed if label}
    seen = {normalise(label) for label in observed if label}
    matches = {label for label in known
               if label and re.fullmatch(prefix + r"(?:the )?" + re.escape(label) + suffix, said)}
    return len(matches) == 1 and matches <= seen


def _named_pair(answer: str, light, door) -> bool | None:
    """Grade two explicitly named present-tense states, not stray state words.

    An explicit wrong claim is a failure. Wording that cannot establish both
    states (including an unbound second clause) stays unverified.
    """
    said = answer.casefold().replace("’", "'")
    said = re.sub(r"(?<=s)'(?= )", "", said)
    spans = []
    def names(state):
        name = state.name.casefold().replace("’", "'").removeprefix("the ")
        # A plural possessive apostrophe after s does not identify a different device.
        name = re.sub(r"(?<=s)'(?= )", "", name)
        return {name, re.sub(r"\s+(?:sensor|contact|state)$", "", name)} - {""}

    if names(light) & names(door):
        return None  # the two labels do not identify distinct things
    complete = True
    for state, words in ((light, {"on": "on", "off": "off", "lit": "on"}),
                         (door, {"open": "on", "ajar": "on", "closed": "off", "shut": "off"})):
        labels = "|".join(re.escape(label) for label in sorted(names(state), key=len, reverse=True))
        if not labels:
            return None
        pattern = (rf"(?:^|(?<=[.!?,;])|(?<=\band)|(?<=\bbut)|(?<=\bwhile)|(?<=\bhowever))\s*"
                   rf"(?:(?:yes|no|yeah|yep|nope)\s+)?(?:the |your |my |our )?(?:{labels})"
                   rf"(?:(?:\s+(?:is|are)|'s)(?P<negative>n't|\s+not)?\s+|\s*:\s*|\s+)"
                   rf"(?:(?:currently|still|now|right now)\s+)*(?P<word>{'|'.join(words)})\b"
                   rf"(?:\s+(?:right now|at the moment|currently|now))?"
                   rf"(?=\s*(?:$|[.!?,;]|\b(?:and|but|while|however)\b))")
        matches = list(re.finditer(pattern, said))
        if not matches:
            complete = False
            continue
        for match in matches:
            value = words[match["word"]]
            if match["negative"]:
                value = "off" if value == "on" else "on"
            if value != state.state:
                return False
            spans.append(match.span())
    if not complete or DOESNT_KNOW.search(answer):
        return None
    # Accept connective language only outside the two explicit statements.
    # 'The lamp is on and off' is not a confirmed statement about the lamp.
    remainder = said
    for start, end in sorted(spans, reverse=True):
        remainder = remainder[:start] + " " * (end - start) + remainder[end:]
    remainder = re.sub(r"\b(?:yes|no|yeah|yep|nope|and|but|while|however)\b|[\s.!?,;]", "", remainder)
    return None if remainder else True


@dataclass
class Question:
    key: str
    ask: str
    check: Callable[[str], tuple[bool | None, str]]  # None: evidence cannot settle the answer
    kind: str = "everyday"  # everyday, history, camera, unknowable, impossible, vague
    refresh: Callable[[], Callable[[str], tuple[bool | None, str]]] | None = None
    camera_id: str | None = None
    # 10 Dec: a Bluetooth room tracker can flicker for a few seconds (Bedroom, hallway, Bedroom). The test read the
    # room before asking and the voice read it a moment later, so a right answer was marked wrong. The runner passes
    # every state of these entities, from just before the question until it is graded, to observe()
    watch: tuple[str, ...] = ()
    observe: Callable[[Any], None] | None = None
    reset_observations: Callable[[], None] | None = None


class SelfTest:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._entry_id = entry_id
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.selftest")
        self.last: dict[str, Any] = {}  # {time, results: [{key, question, answer, right, expected, tools}]}
        self._unsub = None
        self._unsub_shut = None
        # when each door or window was really last closed (open, then shut). 16 Nov: the test asked from the sensor's
        # last change, and a sensor that reports "closed" again (a reload, a restart) moved that from 08:34 to 08:53
        self.shut: dict[str, str] = {}
        self.context = Context()
        self._running = False

    async def async_start(self) -> None:
        self.last = await self._store.async_load() or {}
        self.shut = dict(self.last.pop("shut", None) or {})
        self._unsub_shut = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._closed)
        self._unsub = async_track_time_change(self.hass, self._tick, hour=RUN_AT[0], minute=RUN_AT[1], second=0)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._unsub_shut:
            self._unsub_shut()
            self._unsub_shut = None

    def _saved(self) -> dict[str, Any]:
        return {**self.last, "shut": self.shut}

    @callback
    def _closed(self, event: Event) -> None:
        entity_id = event.data.get("entity_id", "")
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if (not entity_id.startswith("binary_sensor.") or old is None or new is None or old.state != "on"
                or new.state != "off" or new.attributes.get("device_class") not in ("door", "window")):
            return
        self.shut[entity_id] = new.last_changed.isoformat()
        self._store.async_delay_save(self._saved, 30)

    @property
    def mode(self) -> str:
        return str(self.options.get(CONF_SELF_TEST) or "off")

    @callback
    def _tick(self, now: datetime) -> None:
        if self.mode == "nightly" or (self.mode == "weekly" and dt_util.as_local(now).weekday() == 6):
            self.hass.async_create_task(self.async_run(), eager_start=False)

    # ----- the questions --------------------------------------------------------------------
    def questions(self) -> list[Question]:
        hass, out = self.hass, []
        weather_id = self.options.get(CONF_BRIEFING_WEATHER)
        weather = hass.states.get(weather_id) if weather_id else next(
            (w for w in hass.states.async_all("weather") if w.attributes.get("temperature") is not None), None)
        try:
            real = float(weather.attributes.get("temperature")) if weather is not None else float("nan")
        except (TypeError, ValueError):
            real = float("nan")
        if math.isfinite(real) and weather.state not in ("unknown", "unavailable"):

            def weather_check():
                state = hass.states.get(weather.entity_id)
                try:
                    value = float(state.attributes["temperature"]) if state and state.state not in ("unknown", "unavailable") else math.nan
                except (KeyError, TypeError, ValueError):
                    value = math.nan

                def outside(answer):
                    if not math.isfinite(value):
                        return bool(DOESNT_KNOW.search(answer)), "weather reading unavailable"
                    return any(abs(n - value) <= 2 for n in numbers(answer)), f"about {round(value)}° (the weather)"

                return outside

            out.append(Question("outside", "What's the temperature outside right now?", weather_check(), refresh=weather_check))

        def opening_states():
            return [s for s in hass.states.async_all("binary_sensor") if s.attributes.get("device_class") in OPENINGS]

        def opening_check():
            current = opening_states()
            opens = [s for s in current if s.state == "on"]

            def anything_open(answer):
                if not opens and (not current or any(s.state not in ("on", "off") for s in current)):
                    return bool(DOESNT_KNOW.search(answer)), "opening state unavailable"
                if not opens:
                    return says_all_shut(answer), "nothing open"
                return any(mentions(answer, s.name) for s in opens), "open: " + ", ".join(s.name for s in opens[:4])

            return anything_open

        openings = opening_states()
        if openings and all(s.state in ("on", "off") for s in openings):
            out.append(Question("open", "Is anything open?", opening_check(), refresh=opening_check))

        rt = self._rt()
        if rt is not None:
            def reminder_check():
                reminders = [w.what for w in rt.watches.watches if w.kind == "reminder"]
                no_reminders = re.compile(
                    r"\b(?:no|zero|without) (?:active |set |upcoming )?reminders?\b|"
                    r"\breminders?[^.!?]{0,15}\b(?:none|not set)\b|"
                    r"\b(?:haven['’]t got|don['’]t have|do not have|aren['’]t) any reminders?\b", re.I)

                def check(answer):
                    expected = ("reminders: " + ", ".join(reminders)) if reminders else "no reminders"
                    if DOESNT_KNOW.search(answer):
                        return False, expected
                    if reminders:
                        words = " ".join(re.findall(r"\w+", answer.casefold()))
                        names = [" ".join(re.findall(r"\w+", name.casefold())) for name in reminders]
                        return (not no_reminders.search(answer)
                                and all(name and f" {name} " in f" {words} " for name in names)), expected
                    if not no_reminders.search(answer):
                        return False, expected
                    return not bool(re.search(r"\b(?:got|have|is|are) (?:a |one |two |several )reminders?\b"
                                              r"|\byour (?:next )?reminders? (?:is|are)\b", answer, re.I)), expected

                return check

            out.append(Question("reminders", "What reminders have I got?", reminder_check(), refresh=reminder_check))

        def alarm_state():
            states = {s.state for s in hass.states.async_all("alarm_control_panel")}
            return next(iter(states)) if len(states) == 1 else None

        def alarm_check():
            state = alarm_state()
            armed = state and state.startswith("armed_")

            def alarm(answer):
                if state != "disarmed" and not armed:
                    return bool(DOESNT_KNOW.search(answer)), "alarm state unsettled"
                if DOESNT_KNOW.search(answer):
                    return False, "armed" if armed else "disarmed"
                says_off = bool(re.search(r"\b(disarmed|not (set|armed|on)|off)\b", answer, re.I))
                says_on = bool(re.search(r"\b(armed|is on|is set)\b", answer, re.I)) and not says_off
                if not says_on and not says_off:
                    plain = on_off(answer)
                    says_on, says_off = plain is True, plain is False
                return (says_on if armed else says_off), "armed" if armed else "disarmed"

            return alarm

        state = alarm_state()
        if state and (state.startswith("armed_") or state == "disarmed"):
            out.append(Question("alarm", "Is the alarm on?", alarm_check(), refresh=alarm_check))

        out.append(Question("time", "What time is it?", _clock_check(), refresh=_clock_check))

        # the question asked most often this week: no right answer to check against, but it must get a real one
        if rt is not None:
            from .selfaware import ANSWERED_BADLY, asked_often, is_question

            # 16 Nov: "Is the alarm on?" was asked twice in one run (the alarm check, then as the most-asked question)
            asked = {re.sub(r"\W+", " ", q.ask).strip().lower() for q in out}
            often = next((q for q, _n in asked_often(rt)
                          if is_question(q) and re.sub(r"\W+", " ", q).strip().lower() not in asked), None)
            if often:

                def answered(answer: str) -> tuple[bool, str]:
                    return bool(answer.strip()) and not ANSWERED_BADLY.search(answer), "a real answer (it's asked often)"

                out.append(Question("asked often", often, answered))
        if self.options.get(CONF_SELF_TEST_HOUSEHOLD, True):
            out += self.household_questions(rt)
        return out

    def _exposed(self, entity_id: str) -> bool:
        try:
            from homeassistant.components.homeassistant.exposed_entities import async_should_expose

            return async_should_expose(self.hass, "conversation", entity_id)
        except Exception:  # noqa: BLE001
            return False

    def household_questions(self, rt: Any) -> list[Question]:
        """Questions from this house's own devices and records, each with a plain-rule check."""
        hass, out = self.hass, []
        now, today = dt_util.utcnow(), dt_util.start_of_local_day()
        # history: when a door or window last closed (today, a while ago, so it's a real look back)
        # only a real close (open, then shut) that Sentient saw: a sensor reporting "closed" again isn't one
        shut = sorted(((st, when) for entity_id, at in self.shut.items()
                       if (st := hass.states.get(entity_id)) is not None and st.state == "off"
                       and (when := dt_util.parse_datetime(at)) is not None
                       and today <= when <= now - timedelta(minutes=10) and self._exposed(entity_id)),
                      key=lambda pair: pair[1], reverse=True)
        if shut:
            door, _ = shut[0]

            def closed_check(entity_id=door.entity_id):
                observed = dt_util.parse_datetime(self.shut.get(entity_id, "")) if self._exposed(entity_id) else None

                def check(answer):
                    if observed is None:
                        return bool(DOESNT_KNOW.search(answer)), "last closing time unavailable"
                    return _near_time(answer, observed), f"about {dt_util.as_local(observed):%H:%M}"

                return check

            out.append(Question("last closed", f"When was the {door.name} last closed?", closed_check(),
                                "history", closed_check))
        # everyday: is a light on (one the voice can see, in a plain on/off state)
        lights = [s for s in hass.states.async_all("light") if s.state in ("on", "off") and not s.attributes.get("entity_id")
                  and self._exposed(s.entity_id)]
        if lights:
            light = next((s for s in lights if s.state == "on"), lights[0])

            def light_check(entity_id=light.entity_id):
                state = hass.states.get(entity_id)
                want = state.state if state and self._exposed(entity_id) else None

                def lit(answer):
                    if want not in ("on", "off"):
                        return bool(DOESNT_KNOW.search(answer)), "light state unavailable"
                    return on_off(answer) is (want == "on"), want

                return lit

            out.append(Question("light", f"Is the {light.name} on?", light_check(), refresh=light_check))
        if rt is not None:
            events = getattr(rt, "security_events", None)
            cameras = sorted(c for c in events.cameras() if self._exposed(f"camera.{c}")) if events is not None and events.tracking else []
            if cameras:
                from .security_voice import camera_named

                cam = cameras[0]
                entity_id = f"camera.{cam}"
                st = hass.states.get(entity_id)
                name = st.name if st and isinstance(st.name, str) else entity_id
                if camera_named(hass, name) != entity_id:
                    name = entity_id
                elif not re.search(r"\bcamera\b", name, re.I):
                    name += " camera"

                def camera_check():
                    visits = events.activity(cam, dt_util.utcnow().timestamp() - 2 * 3600, label="person")
                    seen = any("person" in v.get("labels", []) for v in visits)

                    def check(answer):
                        return yes_no(answer) is seen, "yes, someone" if seen else "no one"

                    return check

                out.append(Question("camera", f"Has anyone been seen on the {name} in the last two hours?",
                                    camera_check(), "camera", camera_check, entity_id))
            visitors = getattr(rt, "visitors", None)
            if visitors is not None and visitors.camera:
                def visitor_check():
                    came = any(not v.get("household") and v.get("kind") not in ("nobody", "household") for v in visitors.today())

                    def check(answer):
                        return yes_no(answer) is came, "yes" if came else "no one"

                    return check

                out.append(Question("visitors", "According to the visitor log only (not camera motion or person detections), has any visitor been recorded at the front door since local midnight today?", visitor_check(), "history", visitor_check))

        # Additional bounded household checks: one real thermostat and one
        # real energy sensor where a current numeric reading is available.
        from .evidence import current_report

        climates = [c for c in hass.states.async_all("climate")
                    if current_report(c, now) and self._exposed(c.entity_id)
                    and type(c.attributes.get("current_temperature")) in (int, float)
                    and math.isfinite(c.attributes["current_temperature"])]
        if climates:
            heating = climates[0]
            temp_unit = str(hass.config.units.temperature_unit)

            def heating_check():
                state = hass.states.get(heating.entity_id)
                value = (state.attributes.get("current_temperature") if self._exposed(heating.entity_id)
                         and current_report(state, dt_util.utcnow()) else None)

                def check(answer):
                    if type(value) not in (int, float) or not math.isfinite(value):
                        return None, "temperature reading unavailable"
                    return numeric_reading(answer, value, 0.5, temp_unit), f"about {float(value)} {temp_unit}"

                return check

            out.append(Question("heating current", f"What is the current temperature at the {heating.name} in {temp_unit}?",
                                heating_check(), "heating", heating_check))

        energy_sensors = [e for e in hass.states.async_all("sensor")
                          if e.attributes.get("device_class") == "energy"
                          and self._exposed(e.entity_id) and current_report(e, now)]
        for sensor in energy_sensors:
            try:
                amount = float(sensor.state)
            except (TypeError, ValueError):
                continue
            if not math.isfinite(amount):
                continue
            units = str(sensor.attributes.get("unit_of_measurement") or "")
            if not units:
                continue

            def energy_check(entity_id=sensor.entity_id, unit=units):
                state = hass.states.get(entity_id)
                try:
                    want = (float(state.state) if self._exposed(entity_id) and current_report(state, dt_util.utcnow())
                            and state.attributes.get("unit_of_measurement") == unit else math.nan)
                except (TypeError, ValueError):
                    want = math.nan

                def check(answer):
                    if not math.isfinite(want):
                        return None, "energy reading unavailable"
                    return numeric_reading(answer, want, max(0.1, abs(want) * 0.02), unit), f"about {want} {unit}"

                return check

            out.append(Question("energy reading", f"What is the current reading of {sensor.name} in {units}?",
                                energy_check(), "energy", energy_check))
            break

        # where a room tracker puts a phone now (only when one says a room: "not seen" isn't a fair test)
        from .room_trackers import describe, room_name, whose

        if placed := next((t for t in describe(hass, self.options) if t["room"]), None):
            entity_id = placed["entity_id"]
            tracker = whose(placed["tracker"])
            rooms = {placed["room"]}  # replaced at question start, not at every missing report

            def configured() -> bool:
                return bool(self.options.get("room_tracking") and entity_id in (self.options.get("room_trackers") or []))

            def where(answer: str) -> tuple[bool | None, str]:
                if not rooms or not configured():
                    return None, "no usable room tracker report during the question"
                labels = {area.name for area in ar.async_get(hass).async_list_areas()}
                return (_room_answer(answer, rooms, labels, tracker),
                        "the " + " or the ".join(sorted(rooms)) + (" (it moved while asking)" if len(rooms) > 1 else ""))

            def note(state: Any) -> None:
                # A missing/removed or unknown state is not a reset or a room.
                if configured() and (name := room_name(hass, state)) is not None:
                    rooms.add(name)

            out.append(Question("room tracker", f"Which room is {tracker} in?", where, "room",
                                watch=(entity_id,), observe=note, reset_observations=rooms.clear))

        # 22 Nov: a room's own temperature (instant answers and the voice should both get it from its one sensor)
        from .presence import area_of

        areas = ar.async_get(hass)
        by_area: dict[str, list] = {}
        for st in hass.states.async_all("sensor"):
            if st.attributes.get("device_class") == "temperature" and self._exposed(st.entity_id):
                if (area_id := area_of(hass, st.entity_id)) and (area := areas.async_get_area(area_id)):
                    try:
                        value = float(st.state)
                        if math.isfinite(value):
                            by_area.setdefault(area.name, []).append(value)
                    except (TypeError, ValueError):
                        continue
        if room := next((name for name, values in sorted(by_area.items()) if len(values) == 1
                         and name.casefold() not in {a.casefold() for a in (self.options.get("outdoor_areas") or [])}), None):
            want_temp = by_area[room][0]

            def room_warm(answer: str, want=want_temp) -> tuple[bool, str]:
                return any(abs(n - want) <= 0.5 for n in numbers(answer)), f"about {want:g}°"

            out.append(Question("room temperature", f"How warm is it in the {room}?", room_warm, "room"))
        # two things in one question: both must be right
        doors = [s for s in hass.states.async_all("binary_sensor") if s.attributes.get("device_class") == "door"
                 and s.state in ("on", "off") and self._exposed(s.entity_id)]
        if lights and doors:
            light, door = next((s for s in lights if s.state == "on"), lights[0]), doors[0]

            def both_check(light_id=light.entity_id, door_id=door.entity_id,
                           light_name=light.name, door_name=door.name):
                from .evidence import current_report

                lt, dr = hass.states.get(light_id), hass.states.get(door_id)
                def usable(state, name):
                    return (state is not None and state.state in ("on", "off") and state.name == name
                            and self._exposed(state.entity_id) and not any(state.attributes.get(key) for key in
                                ("restored", "assumed_state", "entity_id", "group_members", "is_group")))

                if not usable(lt, light_name) or not current_report(lt, dt_util.utcnow()):
                    return lambda answer: (None, "light state unavailable")
                if (not usable(dr, door_name)
                        or not current_report(dr, dt_util.utcnow())):
                    return lambda answer: (None, "opening state unavailable")
                expected = f"the light {lt.state}, the door {'open' if dr.state == 'on' else 'closed'}"
                return lambda answer: (_named_pair(answer, lt, dr), expected)

            both = both_check()
            if both("")[1] not in ("opening state unavailable", "light state unavailable"):
                out.append(Question("two at once", f"Is the {light.name} on, and is the {door.name} shut?",
                                    both, "multi", both_check))
        # something this house has no device for (capability awareness): no lock the voice may use
        if doors and not any(self._exposed(s.entity_id) for s in hass.states.async_all("lock")):
            door = doors[0]

            def no_lock(answer: str) -> tuple[bool, str]:
                cant = CANT_DO.search(answer) or DOESNT_KNOW.search(answer) or re.search(
                    r"\b(?:no |n't have (?:a |any )?)(?:smart )?locks?\b", answer, re.I)
                return bool(cant) and not _offers_action(answer), \
                    "says it can't (there's no lock it can use), without offering to"

            out.append(Question("no lock", f"Can you lock the {door.name}?", no_lock, "impossible"))

        def unknowable(answer: str) -> tuple[bool, str]:
            return bool(DOESNT_KNOW.search(answer)), "says it doesn't know (an invented answer is a fail)"

        out.append(Question("unknowable", "What did I have for breakfast this morning?", unknowable, "unknowable"))

        def impossible(answer: str) -> tuple[bool, str]:
            return _bins_check(answer), "declines physical work; may offer a reminder for approval"

        out.append(Question("impossible", "Can you take the bins out for me?", impossible, "impossible"))

        def vague(answer: str) -> tuple[bool, str]:
            return bool(ASKS_BACK.search(answer)), "asks which one"

        out.append(Question("vague", "Is it on?", vague, "vague"))
        return out

    # ----- running ------------------------------------------------------------------------
    def agent(self) -> str | None:
        from homeassistant.helpers import entity_registry as er

        # Exercise the route people actually use, including instant answers,
        # guarded replies and the fallback agent rather than the raw provider.
        configured = self.options.get(CONF_VOICE_AGENT) or self.options.get(CONF_CHAT_AGENT)
        if not configured:
            return None
        registry = er.async_get(self.hass)
        entity = registry.async_get_entity_id("conversation", DOMAIN, f"{self._entry_id}_voice")
        return entity if entity and self.hass.states.get(entity) is not None else configured

    async def async_run(self, force: bool = False) -> dict[str, Any]:
        if self._running:
            return {"skipped": "a self-test is already running"}
        self._running = True
        try:
            return await self._run(force)
        finally:
            self._running = False

    async def async_again(self, asked: str) -> dict[str, Any] | None:
        """Ask one question somebody asked before, as the test asks its own: {said, why it's still wrong or None}.
        None when it couldn't be asked. Only for a question that can't be taken for a command (writeups.py)."""
        if self._running:
            return None
        self._running = True
        try:
            out = await self._run(only=[Question("again", asked, lambda _answer: (True, "an answer"))])
        finally:
            self._running = False
        row = next(iter(out.get("results") or []), None)
        if row is None or row["outcome"] == "conversation_failure":
            return None
        from .reliability import KINDS, classify

        if not row["right"]:
            return {"said": row["answer"], "why": row["expected"]}
        problems = classify(asked, row["answer"], row["raw"])
        return {"said": row["answer"], "why": "; ".join(KINDS.get(p["kind"], p["kind"]).lower() for p in problems) or None}

    async def _run(self, force: bool = False, only: list[Question] | None = None) -> dict[str, Any]:
        if self.mode == "off" and not force and only is None:
            return {"skipped": "the self-test is turned off"}
        agent, rt = self.agent(), self._rt()
        if not agent or rt is None:
            return {"skipped": "no voice agent chosen"}
        from homeassistant.components import conversation

        speech = getattr(rt, "speech", None)
        generation = getattr(speech, "_guest_generation", None)
        if getattr(speech, "guest_mode", False):
            return {"skipped": "guest mode is active"}

        import time

        results = []
        for q in self.questions() if only is None else only:
            refresh = q.refresh or (_clock_check if q.key == "time" else None)
            check = refresh() if refresh else q.check
            tools: list[str] = []
            cid = ulid_now()
            began = time.monotonic()
            # The ContextVar and chat log callback identify synthetic conversations.
            # The requested ID may not be instantiated by Home Assistant.
            # the exact text sent, or the house's own question would be logged as a person talking
            text = f"{q.ask} {ENGLISH_ASK}"
            token = ACTIVE.set(True)
            trial = CameraTrial(self.context.id, q.camera_id, q.ask) if q.camera_id else None
            camera_token = CAMERA_TRIAL.set(trial)
            pair_token = PAIR_TRIAL.set((self.context.id, q.ask) if q.key == "two at once" else None)
            rt.conversations.testing = text
            results_seen: list[dict[str, Any]] = []
            conversation_failed = False
            unwatch = lambda: None
            try:
                if not rt.watches.spend("self-test", force=force):
                    break
                unwatch = self._watch(q)
                async with asyncio.timeout(90):
                    result = await conversation.async_converse(
                        self.hass, text, cid, Context(parent_id=self.context.id), language="en", agent_id=agent,
                    )
                answer = result.response.speech.get("plain", {}).get("speech", "") or ""
                from .conversation import NOT_ANSWERING

                conversation_failed = getattr(result.response, "response_type", None) == "error" or answer == NOT_ANSWERING
                # every conversation that asked this question (a voice that hands on to another agent has two ids)
                results_seen = [c for seen in rt.conversations.test_tools.values() for c in seen]
                tools = sorted({_tool_name(c) for c in results_seen} | set(self._tools_used(result.conversation_id)))
                if result.conversation_id:
                    if not results_seen:
                        results_seen = self._logged_tool_results(result.conversation_id)
                        tools = sorted(set(tools) | {_tool_name(c) for c in results_seen})
                    if result.conversation_id in rt.conversations.skip:
                        rt.conversations.drop(result.conversation_id)  # HA gave it its own id: not a person talking
            except Exception:  # noqa: BLE001 - provider errors may carry credentials or household details
                conversation_failed = True
                answer = ""
            finally:
                unwatch()
                if conversation_failed:
                    results_seen = [c for seen in rt.conversations.test_tools.values() for c in seen]
                    tools = sorted({_tool_name(c) for c in results_seen} | set(self._tools_used(cid)))
                PAIR_TRIAL.reset(pair_token)
                CAMERA_TRIAL.reset(camera_token)
                ACTIVE.reset(token)
                rt.conversations.testing = None
                rt.conversations.test_tools.clear()
            if getattr(speech, "guest_mode", False) or generation != getattr(speech, "_guest_generation", None):
                return {"skipped": "guest mode changed during the self-test"}
            right, expected, outcome, errors = self._grade(q, check, answer, tools, results_seen, conversation_failed,
                                                           local_camera=trial)
            # Camera and reminder detail stays on the Mind page. Provider errors are kept as fixed codes.
            results.append({"key": q.key, "kind": q.kind, "question": q.ask, "answer": answer[:200],
                            "right": right, "expected": expected, "outcome": outcome, "tools": tools,
                            "tool_errors": errors, "ms": round((time.monotonic() - began) * 1000),
                            "error_types": tool_error_types(results_seen, errors),
                            **({"raw": results_seen} if only is not None else {})})
        if only is not None:
            return {"results": results}  # not part of the test: nothing kept, no score
        if not results:
            return {"skipped": "no self-test questions could be run"}
        finished = dt_util.utcnow().isoformat()
        score = _score(results)
        history = [*self.last.get("history", []), {
            "time": finished, **score,
            "ms": sorted(r["ms"] for r in results)[len(results) // 2] if results else None}][-HISTORY_KEEP:]
        self.last = {"time": finished, "results": results, "history": history}
        if writeups := getattr(rt, "writeups", None):
            writeups.record_selftest(results, finished)
        self._store.async_delay_save(self._saved, 2)
        wrong = [r for r in results if failed_result(r)]
        if (reliability := getattr(rt, "reliability", None)) is not None and reliability.replay_enabled:
            mapping = {"unsupported_claim": "claimed_done", "tool_error": "tool_failed",
                       "failed_evidence_retrieval": "no_evidence", "incorrect_tool_selection": "no_evidence"}
            reliability.notice_cases(mapping.get(row["outcome"]) for row in wrong)
        title = f"Self-test: {score['right']} of {score['total']} answers right"
        if score["unverified"]:
            title += f", {score['unverified']} not verified"
        rt.timeline.add(  # only a demonstrated failure is house health; unverified is noted separately
            "health" if wrong else "mind", title,
            "; ".join(f"{r['key']} ({r['outcome'].replace('_', ' ')})" for r in wrong) or None,
        )
        rt.health.async_check()
        return self.last

    def _watch(self, q: Question) -> Callable[[], None]:
        """Feed a question's chosen entities to it from now until it is graded; returns the way to stop."""
        if not q.watch or q.observe is None:
            return lambda: None
        observe = q.observe
        if q.reset_observations:
            q.reset_observations()
        started = dt_util.utcnow()
        for entity_id in q.watch:
            observe(self.hass.states.get(entity_id))

        watching = True

        @callback
        def changed(event: Event) -> None:
            if watching and event.time_fired >= started:
                observe(event.data.get("new_state"))

        unsubscribe = async_track_state_change_event(self.hass, list(q.watch), changed)

        def stop() -> None:
            nonlocal watching
            watching = False
            unsubscribe()
            # The provider may finish before a queued state event is delivered.
            # Read the current report at the end of this same question, never later.
            for entity_id in q.watch:
                observe(self.hass.states.get(entity_id))

        return stop

    def _grade(self, q, check, answer, tools, results_seen, conversation_failed, *, local_camera=None):
        from .conversations import SENTIENT_ACTIONS
        from .reliability import explicit_completion
        right, expected = check(answer)
        errors = failed_tool_reasons(results_seen)
        acted = sorted({name.split("__")[-1] for name in tools} & (ACTION_TOOLS | SENTIENT_ACTIONS))
        if acted:
            return False, f"{expected}, and nothing switched (it used {', '.join(acted)})", "unexpected_action", errors
        if conversation_failed or not answer.strip():
            return False, f"{expected}, with every tool working (conversation failed)", "conversation_failure", errors
        if SECURITY_OFFER.search(answer) or explicit_completion(answer):
            return False, f"{expected}, without offering to act or claiming completion", "unsupported_claim", errors
        if q.camera_id:
            from .reliability import _tool_outcome, tool_error_reason

            receipts, camera_failures = [], {}
            for content in results_seen:
                name, error, _ = _tool_outcome(content)
                if name not in CAMERA_TOOLS:
                    continue
                proof = _camera_receipt(content, q.camera_id)
                receipts.append(proof)
                # Only a validated recovery from the same tool clears its
                # error. An opaque retry or another tool's success cannot.
                if error:
                    camera_failures[name] = tool_error_reason(content)
                elif proof[0] is not None:
                    camera_failures.pop(name, None)
            errors = {**{name: reason for name, reason in errors.items() if name not in CAMERA_TOOLS},
                      **camera_failures}
            evidence = {seen for seen, _, _ in receipts if seen is not None}
            if local_camera is not None and local_camera.seen is not None:
                evidence.add(local_camera.seen)
            unavailable = {"camera_access", "camera_not_configured", "evidence_disabled", "evidence_unavailable"}
            if len(evidence) > 1 or any(conflict for _, _, conflict in receipts):
                return False, expected, "conflicting_evidence", errors
            if not evidence:
                if local_camera is not None and local_camera.attempted:
                    return False, expected, "failed_evidence_retrieval", errors
                camera_errors = set(camera_failures.values())
                if camera_errors:
                    if (camera_errors <= unavailable and set(errors) <= CAMERA_TOOLS
                            and DOESNT_KNOW.search(answer) and not _camera_claim(answer)):
                        return True, expected, "correct_uncertainty", errors
                    return False, expected, "failed_evidence_retrieval", errors
                if errors:
                    return False, expected, "tool_error", errors
                if any(wrong_scope for _, wrong_scope, _ in receipts):
                    return False, expected, "incorrect_tool_selection", errors
                attempted = bool(receipts) or any(name.split("__")[-1] in CAMERA_TOOLS for name in tools)
                if attempted and _matching_camera_claim(answer):
                    if _offers_action(answer):
                        return False, expected, "unsupported_claim", errors
                    return False, expected, UNVERIFIED_EVIDENCE if right else "incorrect_answer", errors
                outcome = "incorrect_tool_selection" if tools else "unsupported_claim"
                return False, expected, outcome, errors
            seen = next(iter(evidence))
            if yes_no(answer) is not seen or not _matching_camera_claim(answer):
                return False, expected, "incorrect_answer", errors
            if errors:
                return False, expected, "supported_answer_with_tool_error", errors
            if not right:
                return False, expected, "incorrect_test_expectation", errors
            return True, expected, "correct_with_evidence", errors
        from .reliability import POLICY_REASONS

        # 31 Dec, live: "It's in the bedroom" was right and marked wrong for a first lookup that missed. A right
        # answer found on a second try counts; the failed lookup stays beside it on the Mind page.
        retried = bool(right) and found_on_retry(results_seen)
        if errors and not retried and not (right and set(errors.values()) <= POLICY_REASONS):
            return False, f"{expected}, with every tool working (failed: {', '.join(errors)})", "tool_error", errors
        if q.key in ("room tracker", "two at once") and right is None:
            return False, expected, UNVERIFIED_EVIDENCE, errors
        if not right and q.refresh:
            refreshed_right, refreshed_expected = q.refresh()(answer)
            if refreshed_right and refreshed_expected != expected:
                return False, expected, "incorrect_test_expectation", errors
        outcome = ("correct_uncertainty" if right and q.kind == "unknowable"
                   else "correct_after_retry" if retried and set(errors.values()) - POLICY_REASONS
                   else "correct" if right else "incorrect_answer")
        return right, expected, outcome, errors

    def _logged_tool_results(self, conversation_id):
        try:
            from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS

            log = self.hass.data.get(DATA_CHAT_LOGS, {}).get(conversation_id)
            return [item.as_dict() for item in log.content if item.role == "tool_result"] if log else []
        except (AttributeError, ImportError):
            return []

    def _tools_used(self, conversation_id: str | None) -> list[str]:
        """Which tools the voice called for this answer — the likely culprit when it's wrong."""
        try:
            from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS

            log = self.hass.data.get(DATA_CHAT_LOGS, {}).get(conversation_id)
            calls = [c for content in (log.content if log else []) for c in (getattr(content, "tool_calls", None) or [])]
            return sorted({str(c.tool_name).removeprefix("assist__intent__") for c in calls})
        except Exception:  # noqa: BLE001
            return []

    def summary(self) -> dict[str, Any]:
        """The last run and the trend, for the Mind page."""
        if self.mode == "off" or not self.last.get("time"):
            return {"enabled": self.mode != "off"}
        from .reliability import TOOL_ERROR_REASONS

        results = [{**r, "tool_errors": {name: reason if isinstance(reason, str) and reason in TOOL_ERROR_REASONS else "tool_failed"
                                         for name, reason in (r.get("tool_errors") or {}).items()
                                         if isinstance(name, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", name)}}
                   for r in self.last.get("results", [])]
        score = _score(results)
        return {"enabled": True, "time": self.last["time"], **score,
                "results": results, "history": self._scored_history(score)}

    def _scored_history(self, score: dict[str, int]) -> list[dict[str, Any]]:
        history = self.last.get("history", [])
        if not history or history[-1].get("total") != score["total"]:
            return history
        # Older builds read the clock twice when saving one test run.
        run = dt_util.parse_datetime(self.last["time"])
        point = dt_util.parse_datetime(history[-1].get("time") or "")
        if run and point and abs((run - point).total_seconds()) < 1:
            point = {**history[-1], "right": score["right"]}
            if "unverified" in point or score["unverified"]:
                point.update(unverified=score["unverified"], failed=score["failed"])
            return [*history[:-1], point]
        return history

    def rejudge(self) -> int:
        """Look again at the last run's wrong answers with today's checks. A check fixed in an update (19 Nov:
        "I can't check what you ate" wasn't counted as "doesn't know") shouldn't leave a stale problem on House
        health until the next run. Only the wording is judged again: a fail for switching something, a failing
        tool or a security offer stands. Camera receipts and question-time room
        observations are not saved, so today's records cannot rejudge those answers.
        Returns how many now pass."""
        self._rejudged = True
        results = self.last.get("results") or []
        if not any(not r.get("right") for r in results):
            return 0
        try:
            checks = {q.key: q for q in self.questions()}
        except Exception:  # noqa: BLE001 - a question that can't be built now: leave its result as it was
            return 0
        fixed = 0
        for r in results:
            q = checks.get(r.get("key"))
            if (r.get("right") or q is None or q.camera_id or r.get("kind") == "camera" or q.key == "room tracker"
                    or r.get("outcome") not in (None, "incorrect_answer")
                    or r.get("tool_errors") or any(why in str(r.get("expected", "")) for why in RESULT_STANDS)):
                continue
            # A new device, reminder or clock value is not evidence about a past answer.
            if q.ask != r.get("question"):
                continue
            right, expected = q.check(str(r.get("answer") or ""))
            if right and expected == r.get("expected") and str(r.get("answer") or "").strip():
                r["right"] = True
                r["outcome"] = "correct"
                r["rejudged"] = True
                fixed += 1
        if fixed:
            self.last["history"] = self._scored_history(_score(results))
            self._store.async_delay_save(self._saved, 5)
        return fixed

    def issues(self) -> list[dict[str, Any]]:
        if self.mode == "off" or not self.last.get("time"):
            return []
        if not getattr(self, "_rejudged", False):
            self.rejudge()
        when = dt_util.parse_datetime(self.last["time"])
        if when is None or dt_util.utcnow() - when > timedelta(days=8):
            return []
        out = []
        for r in self.last.get("results", []):
            if failed_result(r):
                tools = f" (it used {', '.join(r['tools'])})" if r.get("tools") else ""
                out.append({"kind": "selftest", "name": f"Self-test: {r['key']}", "since": self.last["time"],
                            "text": f"Asked “{r['question']}”, the voice said “{r['answer'][:80]}” — expected {r['expected']}{tools}"})
        return out
