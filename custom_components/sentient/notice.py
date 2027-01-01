"""Noticing: the house speaks up on its own, cheaply.

The user picks the things worth noticing. When they change:

1. free rules run first — quiet hours, hush periods, an hourly limit on
   remarks, the daily AI limit, and jitter filtering for numbers;
2. changes arriving close together are batched into one decision;
3. only then is the (cheapest) AI task asked whether anything is worth saying,
   with the house rules, memories and what was said recently as context;
4. it can reply with a remark, or a question that opens the microphone so the
   person's answer goes straight to their voice agent.
"""

from __future__ import annotations

import re

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.const import EVENT_STATE_CHANGED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .reasons import because
from .language import spoken_language, write_in
from .ai import async_generate
from .const import (
    personality_line,
    CONF_AI_TASK_ENTITY,
    CONF_CHATTINESS,
    CONF_GROUPED_NOTICING,
    CONF_HOUSE_RULES,
    CONF_NOTICE_ENTITIES,
    CONF_PERSONA,
    CONF_REMARK_REPEAT_HOURS,
    DEFAULT_REMARK_REPEAT_HOURS,
    CHATTINESS_LIMITS,
    DEFAULT_CHATTINESS,
    DEFAULT_PERSONA,
    EVENT_NOTICED,
)
from .air import worked_out
from .presence import area_of

if TYPE_CHECKING:
    from .memory import MemoryStore
    from .speech import SpeechRouter
    from .watches import WatchManager

_LOGGER = logging.getLogger(__name__)

BATCH_SECONDS = 20
MAX_TOPIC_CHANGES = 64  # decline oversized grouped batches rather than silently omit evidence
NUMERIC_GAP = timedelta(minutes=15)
OTHER_GAP = timedelta(seconds=30)
_WET_WEATHER = {"rainy", "pouring", "snowy", "snowy-rainy", "hail", "lightning", "lightning-rainy", "fog", "exceptional"}
_IGNORED = {STATE_UNAVAILABLE, STATE_UNKNOWN, None}
_RESTING = {"off", "standby", "idle", "docked", "paused", "stopped", "done", "ready", "complete", "finished"}
_GOING = {"on", "heating", "boiling", "running", "cleaning", "brewing", "playing", "washing", "drying", "cooking"}
STARTED_BY_SOMEONE = timedelta(minutes=2)
_CONTROLS = {"switch", "button", "input_button", "select", "input_boolean", "light", "fan", "media_player", "water_heater"}


@dataclass
class Change:
    entity_id: str
    name: str
    area: str | None
    old: str | None
    new: str
    unit: str
    when: datetime
    note: str = ""  # something the reading alone doesn't say, for whoever words it
    contact: bool = False  # collected from a known opening-class binary sensor

    def describe(self) -> str:
        where = f" ({self.area})" if self.area else ""
        unit = f" {self.unit}" if self.unit else ""
        was = f" from {self.old}{unit}" if self.old not in _IGNORED else ""
        return f"{dt_util.as_local(self.when):%H:%M} {self.name}{where} changed{was} to {self.new}{unit}{self.note}"


_FINISHED_WORDS = re.compile(r"\b(finished|done|ready|complete|completed|boiled|has stopped)\b", re.I)
_COMPLETED_STATES = {"done", "complete", "completed", "finished", "ready", "end", "boiled"}
_STOPPED_STATES = {"off", "idle", "standby", "stopped"}
# A pause, return to dock or standby alone doesn't establish a finished cycle.
_TERMINAL_STATES = _COMPLETED_STATES | _STOPPED_STATES | {"docked", "returning", "paused", "clean", "dry", "keep_warm", "keep warm"}
_STARTED_STATES = {"on", "heating", "running", "boiling", "cleaning", "washing", "drying", "spinning", "active",
                   "brewing", "playing", "starting", "rinsing", "mopping"}


@dataclass
class Told(Change):
    """Something an automation or integration passed in with sentient.notice, in its own words."""

    def describe(self) -> str:
        where = f" ({self.area})" if self.area else ""
        return f"{dt_util.as_local(self.when):%H:%M} {self.name}{where}"


def _subject_name(name: str) -> str:
    words = re.findall(r"[^\W_]+", name.casefold())
    while len(words) > 1 and words[-1] in {"status", "state", "cycle", "mode"}:
        words.pop()
    return " ".join(words)


def _completion_names(change: Change) -> set[str]:
    """Explicit source name, plus a small established appliance synonym set."""
    name = _subject_name(change.name)
    aliases = {
        "washing machine": {"washer", "washing"}, "washer": {"washing machine", "washing"},
        "tumble dryer": {"dryer"}, "dryer": {"tumble dryer"},
    }
    return ({name, *aliases.get(name, ())}
            if len(name) >= 4 and name not in {"status", "state", "cycle", "mode", "device", "room", "sensor"}
            else set())


def completion_gap(message: str, changes: list[Change], all_changes: list[Change] | None = None) -> str | None:
    """Completion claims must identify a selected subject with compatible evidence.

    Keep explicit automation text and unrelated non-appliance wording on the
    existing path. This is a bounded English guard, not general language
    understanding or proof that a physical action has completed.
    """
    if not _FINISHED_WORDS.search(message or ""):
        return None
    # One source can report start and finish in the same batch. Its most
    # recent recorded transition is the current evidence, not the older
    # start; keep separate reporters separate.
    latest = {}
    for c in (all_changes if all_changes is not None else changes):
        if not isinstance(c, Told) and (c.entity_id not in latest or c.when >= latest[c.entity_id].when):
            latest[c.entity_id] = c
    records = [(c, _completion_names(c)) for c in latest.values()
               if str(c.new).casefold() in _STARTED_STATES | _TERMINAL_STATES]
    if not records:
        return None
    selected = {c.entity_id for c in changes if not isinstance(c, Told)}
    for clause in re.split(r"[.!?;,]+|\b(?:and|but|while)\b", message, flags=re.I):
        if not (claim := _FINISHED_WORDS.search(clause)):
            continue
        # Do not let a known appliance mentioned *after* an unsupported
        # completion claim act as evidence for the earlier subject.
        text = " " + " ".join(re.findall(r"[^\W_]+", clause[:claim.start()].casefold())) + " "
        matches = [c for c, names in records if any(f" {name} " in text for name in names)]
        if not matches:
            return "unknown_subject"
        grounded = [c for c in matches if c.entity_id in selected]
        if not grounded:
            return "started" if all(str(c.new).casefold() in _STARTED_STATES for c in matches) else "unselected_subject"
        if any(str(c.new).casefold() in _STARTED_STATES for c in matches):
            return "started"
        # A second reporter may share an established alias. It cannot
        # supply missing evidence for the selected topic, but compatible
        # evidence does not invalidate the selected reporter's own finish.
        # A plain stopped report is different from a successful completion.
        stopped = bool(re.search(r"\bhas stopped\b", clause, re.I)) and not re.search(
            r"\b(?:finished|done|ready|complete|completed|boiled)\b", clause, re.I)
        for c in grounded:
            name, old, new = _subject_name(c.name), str(c.old).casefold(), str(c.new).casefold()
            if stopped and new in _STOPPED_STATES:
                continue
            if not stopped and new in _COMPLETED_STATES:
                continue
            # Preserve the established kettle integration transition, not a
            # general assumption that any appliance going idle has completed.
            if not stopped and name == "kettle" and old in {"heating", "boiling"} and new == "standby":
                continue
            return "not_completed"
    return None


def contradicts(message: str, changes: list[Change], all_changes: list[Change] | None = None) -> bool:
    return completion_gap(message, changes, all_changes) is not None


_LITERAL_APPLIANCES = frozenset({
    "washing machine", "washer", "dishwasher", "dryer", "tumble dryer", "kettle",
    "coffee machine", "bread maker", "robot vacuum", "vacuum cleaner",
})
_LITERAL_COMPLETIONS = frozenset({"finished", "completed", "complete", "done", "ready"})


def completion_repeat_key(change):
    """An exact ordinary appliance transition, not an inferred subject or alarm."""
    if isinstance(change, Told) or not change.entity_id.startswith("sensor."):
        return None
    name = _subject_name(change.name)
    old, new = str(change.old).casefold(), str(change.new).casefold()
    if name not in _LITERAL_APPLIANCES or old not in _STARTED_STATES or new not in _LITERAL_COMPLETIONS:
        return None
    return change.entity_id, change.area, name, old, new


def literal_completion(change, message):
    key = completion_repeat_key(change)
    if key is None or not isinstance(message, str):
        return False
    _, _, name, _, state = key
    # Only a whole, affirmative, literal completion sentence. A question,
    # negated phrase, vague message or mixed claim is not proof of this fact.
    phrase = " ".join(message.casefold().split())
    return re.fullmatch(rf"(?:the )?{re.escape(name)} (?:has|is) (?:now )?{state}[.!]?", phrase) is not None


_DID = re.compile(r"\bi(?:['’]ve| have)\s+(?:just\s+|now\s+|already\s+|also\s+)*(?:switched|turned|put|set|started|opened|"
                  r"closed|shut|popped|got|adjusted|boosted|dimmed|locked|lowered|raised|paused|activated|"
                  r"(?:kept|left)(?!\s+(?:an\s+eye|track|watch|a\s+(?:note|message|reminder))\b))\b|"
                  r"\bi\s+(?:just\s+)?(?:switched|turned|started|opened|closed|kept)\b|"
                  # "I'm keeping the purifier running": 26 Dec, live, it was running by itself
                  r"\bi(?:['’]m| am|['’]ll| will)\s+(?:just\s+|now\s+|also\s+)*(?:(?:keep|leav)(?:ing|e)?|turn(?:ing)?|"
                  r"switch(?:ing)?|run(?:ning)?)\s+(?!an\s+eye|track|watch|you\b|it\s+(?:to|with)\s+you|that\s+(?:to|with)\s+you|a\s+note)", re.I)


def claims_it_acted(message: str) -> bool:
    """A remark can only speak: live 12 Nov, the purifier came on by itself and the remark said "so I have
    switched on the air purifier". Saying the house did something it didn't is worse than saying nothing."""
    return bool(_DID.search(message or ""))


def wrong_room(message: str, changes: list[Change], areas: list[str]) -> str | None:
    """A remark about a room none of the changes were in: live 13 Nov, the bathroom window opening was turned
    into "the air quality in the living room is poor". Only rooms named by the house count, so a remark that
    names no room (the usual case) is never held."""
    rooms = {str(c.area).casefold() for c in changes if getattr(c, "area", None)}
    if not rooms or any(isinstance(c, Told) for c in changes):
        return None
    text = f" {re.sub(r'[^a-z0-9 ]+', ' ', (message or '').casefold())} "
    for area in sorted(areas, key=len, reverse=True):
        name = area.casefold().strip()
        if name and name not in rooms and f" {re.sub(r'[^a-z0-9 ]+', ' ', name)} " in text:
            if not any(name in r or r in name for r in rooms):
                return area
    return None


def explicit_quiet(value) -> bool:
    """A silent structured decision must not smuggle a message or topic."""
    if not isinstance(value, dict) or value.get("speak") is not False:
        return False
    message, question = value.get("message"), value.get("question")
    return ((message is None or isinstance(message, str) and not message.strip())
            and (question is None or question is False)
            and value.get("topic_id") in (None, ""))


def notice_evidence_check(changes, choices, areas, *, language=None):
    """The frozen shared guard; not a semantic proof or an authorisation to speak."""
    frozen = [replace(change) for change in changes]
    choices = {key: [replace(change) for change in group] for key, group in choices.items()} if choices else {}
    areas = list(areas)

    def check(value):
        if not isinstance(value, dict):
            return False
        if value.get("speak") is False:
            return explicit_quiet(value)
        message = value.get("message")
        if value.get("speak") is not True or not isinstance(message, str) or not message.strip():
            return False
        if choices:
            choice = value.get("topic_id")
            if not isinstance(choice, str) or choice not in choices:
                return False
            selected = choices[choice]
        else:
            selected = frozen
        if contradicts(message, selected, frozen) or claims_it_acted(message) or wrong_room(message, selected, areas):
            return False
        # The lexical guards are English; do not claim a passed semantic
        # evidence check for prose in another language. Quiet is schema-only.
        return None if language and language.lower().split("-")[0] != "en" else True

    return check


# An offer or a suggestion to switch something on: "shall I turn on the fan?", "it might be worth switching the fan on",
# "running the purifier would help", "the purifier might clear it".
_OFFER_ON = re.compile(
    r"\b(?:(?:turn|switch|put|pop)(?:p?ing|t?ing)?\s+on\s+(?P<before>[^.!?,;]+)|"
    r"(?:turn|switch|put|pop)(?:p?ing|t?ing)?\s+(?P<after>[^.!?,;]{1,60}?)\s+on|"
    r"(?:start|run|use|fire up|starting|running|using|firing up)\s+(?P<start>(?:the|your|a|an)\s+[^.!?,;]+)|"
    r"(?P<help>the\s+[^.!?,;]{2,40}?)\s+(?:might|could|would|may|should)\s+(?:help|clear|freshen|sort|warm|cool))\b", re.I)
# where the device's name ends: "the purifier TO clear it", "the fan FOR a bit"
_NAME_ENDS = re.compile(r"\b(?:to|for|while|until|till|if|and|or|so|before|when|again|now|might|could|would|may|should|"
                        r"will|as well|too|this|tonight|at|by)\b", re.I)
_SWITCHABLE = ("fan", "humidifier", "switch", "light", "climate")
_ON_STATES = {"on", "heat", "cool", "heat_cool", "auto", "dry", "fan_only"}
_FILLER = {"the", "a", "an", "and", "of", "my", "your", "in", "up", "switch", "plug", "socket", "smart"}


def _words(text: str) -> list[str]:
    return [w for w in re.sub(r"[^a-z0-9 ]+", " ", (text or "").casefold()).split() if w]


def _area_name(hass: HomeAssistant, entity_id: str) -> str | None:
    area_id = area_of(hass, entity_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return area.name if area else None


def switchables_in(hass: HomeAssistant, changes: list[Change]) -> list[tuple[str, str, str | None]]:
    """(name, state, area) of fans, purifiers, heaters and the like in the rooms the changes were in."""
    rooms = {str(c.area).casefold() for c in changes if getattr(c, "area", None)}
    found: list[tuple[str, str, str | None]] = []
    for domain in _SWITCHABLE:
        for state in hass.states.async_all(domain):
            if state.state in _IGNORED:
                continue
            area = _area_name(hass, state.entity_id)
            if rooms and (area or "").casefold() not in rooms:
                continue
            found.append((state.name, state.state, area))
    return found[:12]


def offers_what_is_already_on(hass: HomeAssistant, message: str, changes: list[Change]) -> str | None:
    """An offer to switch on something that is already on. Live 11 Dec the noticer twice offered to turn on the
    kitchen air purifier while it had been running for hours: it was given the air quality, never the purifier."""
    rooms = {str(c.area).casefold() for c in changes if getattr(c, "area", None)}
    registry = er.async_get(hass)
    for match in _OFFER_ON.finditer(message or ""):
        devices: set[str | None] = set()
        phrase = next(part for part in match.groups() if part is not None)
        text = set(_words(_NAME_ENDS.split(phrase, maxsplit=1)[0]))
        found = []
        for domain in _SWITCHABLE:
            for state in hass.states.async_all(domain):
                if state.state in _IGNORED:
                    continue
                entry = registry.async_get(state.entity_id)
                if entry is not None and entry.entity_category is not None:
                    continue  # a purifier's child lock or display light isn't the purifier
                area = _area_name(hass, state.entity_id) or ""
                area_words = set(_words(area))
                if area and area.casefold() not in rooms and not area_words <= text:
                    continue
                needed = [w for w in _words(state.name) if w not in _FILLER and w not in area_words]
                target = text - _FILLER - area_words
                # An abbreviated name identifies a device only if no other
                # device matches, including ones that are currently off.
                if needed and target and (target <= set(needed) or (set(needed) <= target and target - set(needed) <= {"for", "you"})):
                    device = entry.device_id if entry is not None else None
                    if device is None or device not in devices:
                        found.append(state)  # one device is one thing, however many switches it has
                        devices.add(device)
        if len(found) == 1 and found[0].state.casefold() in _ON_STATES:
            return found[0].name
    return None


SAID_ELSEWHERE = timedelta(hours=2)
_AIR_CLASSES = {"carbon_dioxide", "pm25", "pm10", "pm1", "aqi", "volatile_organic_compounds",
                "volatile_organic_compounds_parts"}


def subject_of(hass: HomeAssistant, change: Change) -> str | None:
    """What a change is news of, in the words the rain warning and the air coach use for it (speech.note_subjects)."""
    if isinstance(change, Told):
        return None
    domain = change.entity_id.split(".", 1)[0]
    if domain == "weather":
        return "rain" if change.new in _WET_WEATHER - {"fog", "exceptional"} else None
    if domain == "binary_sensor" and change.new == "on":
        return f"open:{change.entity_id}"
    if domain == "sensor":
        state = hass.states.get(change.entity_id)
        device_class = state.attributes.get("device_class") if state is not None else None
        if device_class in _AIR_CLASSES or "air quality" in change.name.casefold():
            return f"air:{area_of(hass, change.entity_id)}"
    return None


def _number(value: str | None) -> float | None:
    from .numeric import finite_float

    return finite_float(value)


HELD_KEEP = 20  # changes kept while the AI is down, for the note afterwards



def local_completion_shape(changes, topics, context, language):
    """A closed choice for exact ordinary appliance completions in shadow only.

    Other changes still use the ordinary free-text task, including mixed or
    uncertain events, non-English speech, automation text and safety reports.
    The local model chooses a known completion or quiet; it cannot word a
    completion for a started, paused, unrelated or unselected device.
    """
    from .local_shapes import LocalShape

    if (language or "en").lower().split("-")[0] != "en":
        return None
    multi = topics is not None and len(topics) > 1
    groups = topics if multi else {"finished": changes}
    if not groups or any(len(group) != 1 for group in groups.values()):
        return None
    choices, rows = {}, []
    for key, group in groups.items():
        change = group[0]
        if isinstance(change, Told) or not change.entity_id.startswith("sensor.") or change.unit:
            return None
        evidence = completion_repeat_key(change)
        if evidence is not None:
            choices[key] = f"The {evidence[2]} has finished."
            rows.append(f"{key}: {change.describe()} (confirmed completion)")
        elif (_subject_name(change.name) in _LITERAL_APPLIANCES | {"iron"}
              and str(change.new).casefold() in _STARTED_STATES):
            rows.append(f"{key}: {change.describe()} (started, not a completion)")
        else:
            return None
    if not choices or "quiet" in choices:
        return None  # no useful closed choice, or a collision with our sentinel
    instructions = (
        context + "\n\nOrdinary appliance evidence:\n" + "\n".join(rows)
        + "\nChoose one confirmed completion worth mentioning, or quiet if the house rules, recent remarks, "
        "or context mean it should not be said. A started device is not a completion. "
        "Choose only an allowed value; do not generate speech, questions, or actions."
    )
    structure = {"choice": {"description": "Select a confirmed completion or quiet", "required": True,
                            "selector": {"select": {"options": ["quiet", *choices]}}}}

    def decode(value):
        if not isinstance(value, dict) or set(value) != {"choice"}:
            return None
        choice = value["choice"]
        if not isinstance(choice, str) or choice not in {"quiet", *choices}:
            return None
        answer = {"speak": choice != "quiet", "message": choices.get(choice, ""), "question": False}
        if multi:
            answer["topic_id"] = choice if choice != "quiet" else ""
        return answer

    return LocalShape(instructions, structure, decode)


def local_contact_shape(changes, context, language, reference):
    """A small read-only comparison for a single, current contact decision.

    Only the same two decisions as a verified literal primary result are
    comparable. Custom questions, mixed topics, other languages and
    unsupported free-form replies keep the existing comparison path.
    """
    from .local_shapes import LocalShape
    from .voice_locale import clean

    if (language or "en").lower().split("-")[0] != "en" or len(changes) != 1:
        return None
    change = changes[0]
    if (isinstance(change, Told) or not change.contact or change.old not in {"on", "off"}
            or change.new not in {"on", "off"} or change.old == change.new):
        return None
    status = "open" if change.new == "on" else "closed"
    name = change.name.strip()
    if not name or len(name) > 100 or not isinstance(reference, dict):
        return None
    wording = clean(name)
    names = {wording, wording.removeprefix("the "), f"the {wording.removeprefix('the ')}"}
    literal = {f"{n}{verb} {qualifier}{status}" for n in names for verb in (" is", "'s")
               for qualifier in ("", "now ")}
    if not explicit_quiet(reference):
        if (reference.get("speak") is not True or reference.get("question") not in (None, False)
                or reference.get("topic_id") not in (None, "")
                or not isinstance(reference.get("message"), str) or reference["message"].rstrip().endswith("?")
                or clean(reference["message"]) not in literal):
            return None

    text = f"{name} is {status}."
    instructions = (context + f"\n\nCurrent reported contact transition: {change.describe()}."
                    + f"\nThe current report is {status}. Choose report if this exact change is worth mentioning "
                    "under the house rules and recent remarks, or quiet otherwise. "
                    "Do not infer other changes, ask questions or take action.")
    structure = {"choice": {"description": "Report this exact contact state or stay quiet", "required": True,
                            "selector": {"select": {"options": ["quiet", "report"]}}}}

    def decode(value):
        if not isinstance(value, dict) or set(value) != {"choice"} or value["choice"] not in ("quiet", "report"):
            return None
        speak = value["choice"] == "report"
        return {"speak": speak, "message": text if speak else "", "question": False}

    return LocalShape(instructions, structure, decode)


def notice_task(changes, topics, context, switchables, language):
    """Shared task contract for the live background decision and local lab."""
    multi = topics is not None and len(topics) > 1
    observations = (
        "\n".join(f"Topic {topic_id}:\n" + "\n".join(f"- {c.describe()}" for c in group)
                   for topic_id, group in topics.items())
        if multi else "\n".join(f"- {c.describe()}" for c in changes)
    )
    instructions = (
        context
        + switchables
        + "\n\nThis just happened:\n"
        + observations
        + "\n\nDecide whether the changes are useful, timely or interesting to speak about. Most are not. "
        "A finished task, open window or change needing action may be worth saying. 'heating', 'running', 'on', "
        "'cleaning' and 'boiling' mean STARTED, not finished; a completion needs the same device's completed state. "
        "Name the exact changed device for completion claims. Paused, stopped, idle or returning are not a completed cycle. "
        "Example (not facts): a dryer finished while a dishwasher started; report the dryer, not a finished dishwasher. "
        "Someone usually knows about something they just started. Do not repeat remarks or introduce unrelated chores, "
        "bins, shopping or appointments. Use whole degrees. Only offer a listed switchable light, plug, fan, purifier, heating "
        "or media device; never offer to switch on something that is already on or unavailable. Never offer tasks needing hands "
        "(doors, windows, drinks, food). You cannot act here; never claim you switched anything. "
        f"If speaking, write one short natural sentence in {language}, no IDs or forms of address. "
        "Set question true only for a real yes/no offer. Otherwise question false; if staying quiet, message empty."
    )
    if multi:
        instructions += (
            "\nChoose at most ONE topic above. Related changes within that topic may be combined; "
            "never combine different topics, even in the same room. If speaking, return its exact topic_id "
            "and make the sentence only about that topic. If no clear choice, stay quiet and return an empty topic_id."
        )
    data: dict[str, Any] = {
        "task_name": "Sentient: worth saying?",
        "instructions": instructions,
        "structure": {
            "speak": {"description": "True only if worth saying out loud", "required": True,
                      "selector": {"boolean": {}}},
            "message": {"description": "One short spoken sentence, or empty", "required": False,
                        "selector": {"text": {}}},
            "question": {"description": "True if the message asks for a yes/no reply", "required": False,
                         "selector": {"boolean": {}}},
        },
    }
    if multi:
        data["structure"]["topic_id"] = {
            "description": "Exact topic ID from this batch if speaking; empty when quiet",
            "required": False, "selector": {"text": {}},
        }
    return data


class Noticer:
    """Turns chosen state changes into the occasional well-judged remark."""

    def __init__(
        self,
        hass: HomeAssistant,
        options: dict[str, Any],
        speech: SpeechRouter,
        memory: MemoryStore,
        watches: WatchManager,
    ) -> None:
        self.hass = hass
        self.options = options
        self.speech = speech
        self.memory = memory
        self.watches = watches
        self.skip: Callable[[Event[EventStateChangedData]], bool] | None = None  # handled elsewhere (appliances)
        self._pending: list[Change] = []
        self._last_seen: dict[str, datetime] = {}
        # (entity, state it reached) -> when a remark about it was last said. The AI words the same news differently
        # each time ("the kettle's done", "the kettle has finished boiling"), so the said-recently rule keys on what
        # happened, not on the words, and the AI isn't asked again at all.
        self._said_about: dict[tuple[str, str], datetime] = {}
        # A stricter, short-lived receipt for rechecking a repeat that was
        # collected *before* the previous successful announcement finished.
        self._literal_completed: dict[tuple, tuple[datetime, tuple]] = {}
        self._remarks: deque[datetime] = deque(maxlen=50)
        self.decisions: deque[dict[str, Any]] = deque(maxlen=20)
        self._flush_unsub = None
        self._unsub = None
        self.feedback = None  # set by the runtime
        self.brain = None  # expectations: skip remarks about what's usual for this time (set by the runtime)
        self.timeline = None  # set by the runtime: where the "while the AI was down" note goes
        self._generation = 0
        # changes the AI couldn't be asked about during an outage (the last 20), and how many in all
        self._held_down: deque[tuple[float, str]] = deque(maxlen=HELD_KEEP)
        self._held_total = 0

    # ----- settings -------------------------------------------------------------
    @property
    def entities(self) -> set[str]:
        return set(self.options.get(CONF_NOTICE_ENTITIES) or [])

    @property
    def per_hour(self) -> int:
        return CHATTINESS_LIMITS.get(self.options.get(CONF_CHATTINESS, DEFAULT_CHATTINESS), 0)

    # ----- lifecycle ------------------------------------------------------------
    @callback
    def async_start(self) -> None:
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_state_changed)

    @callback
    def async_stop(self) -> None:
        self._generation += 1
        self._literal_completed.clear()
        self._held_down.clear()
        self._held_total = 0
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._flush_unsub:
            self._flush_unsub()
            self._flush_unsub = None

    @callback
    def cancel_pending(self) -> None:
        """Do not replay changes collected before or during a privacy transition."""
        self._pending.clear()
        if self._flush_unsub:
            self._flush_unsub()
            self._flush_unsub = None
        self._held_down.clear()
        self._held_total = 0

    # ----- collecting -----------------------------------------------------------
    @callback
    def _on_state_changed(self, event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if self.speech.guest_mode or new is None or new.entity_id not in self.entities or self.per_hour <= 0:
            return
        if self.skip is not None and self.skip(event):
            return  # an appliance: it says when it's finished itself, in plain words
        if self.speech.mutes is not None and self.speech.mutes.entity_muted(new.entity_id):
            return
        if self.feedback is not None and self.feedback.remark_level(new.entity_id) == "quiet":
            return  # learned from feedback: nobody wants to hear about this
        old = event.data["old_state"]
        invalid_numbers = {'nan', 'inf', '+inf', '-inf', 'infinity', '+infinity', '-infinity'}
        if old is not None and ({old.state.casefold(), new.state.casefold()} & invalid_numbers):
            return
        if old is None or old.state in _IGNORED or new.state in _IGNORED or old.state == new.state:
            return  # appearing at start-up, coming back from unavailable, or attribute-only
        if new.domain == "weather" and not ({old.state, new.state} & _WET_WEATHER):
            return  # sunny ↔ cloudy isn't news; rain, snow, storms and fog starting or stopping are
        now = dt_util.utcnow()
        numeric = _number(new.state) is not None
        last = self._last_seen.get(new.entity_id)
        if last and now - last < (NUMERIC_GAP if numeric else OTHER_GAP):
            return
        if numeric and old is not None and (a := _number(old.state)) is not None:
            b = _number(new.state) or 0.0
            if abs(b - a) < max(0.5, abs(a) * 0.05):
                return  # jitter
        if old.state.lower() in _RESTING and new.state.lower() in _GOING and self._just_started(new.entity_id, now):
            return  # someone just switched it on (by hand, an offer, a routine): they know already
        hours = float(self.options.get(CONF_REMARK_REPEAT_HOURS, DEFAULT_REMARK_REPEAT_HOURS) or 0)
        said = self._said_about.get((new.entity_id, new.state.lower()))
        if hours and said is not None and now - said < timedelta(hours=hours):
            return  # already said that it got here; once in the window is enough, however it would be worded
        self._last_seen[new.entity_id] = now
        area_id = area_of(self.hass, new.entity_id)
        area = ar.async_get(self.hass).async_get_area(area_id) if area_id else None
        from .security import OPEN_CLASSES

        self._pending.append(
            Change(
                entity_id=new.entity_id,
                name=new.name,
                area=area.name if area else None,
                old=old.state if old else None,
                new=new.state,
                unit=new.attributes.get("unit_of_measurement") or "",
                when=now,
                note=(" (not a measurement: the device works this out from its fumes sensor, so speak of fumes in the "
                      "air, never of carbon dioxide)" if worked_out(self.hass, new.entity_id) else ""),
                contact=new.domain == "binary_sensor" and new.attributes.get("device_class") in OPEN_CLASSES,
            )
        )
        if self._flush_unsub is None:
            self._flush_unsub = async_call_later(self.hass, BATCH_SECONDS, self._flush)

    def _just_started(self, entity_id: str, now: datetime) -> bool:
        """Was a control on the same device (a kettle's switch, say) pressed a moment ago?"""
        ents = er.async_get(self.hass)
        entry = ents.async_get(entity_id)
        if entry is None or not entry.device_id:
            return False
        for other in er.async_entries_for_device(ents, entry.device_id):
            if other.entity_id == entity_id or other.domain not in _CONTROLS:
                continue
            st = self.hass.states.get(other.entity_id)
            if st is not None and st.state not in _IGNORED and now - st.last_changed <= STARTED_BY_SOMEONE:
                return True
        return False

    @callback
    def _flush(self, _now: datetime) -> None:
        self._flush_unsub = None
        changes, self._pending = self._pending, []
        if changes and not self.speech.guest_mode:
            stamp = self._completion_stamp()

            async def consider_if_current():
                # The callback can be queued just before Guest mode changes,
                # then run only after the switch is back off.
                if stamp == self._completion_stamp() and not self.speech.guest_mode:
                    await self.async_consider(changes)

            self.hass.async_create_task(consider_if_current())

    # ----- deciding -------------------------------------------------------------
    def _completion_stamp(self):
        return (self._generation, getattr(self.speech, "_privacy_generation", 0),
                getattr(self.speech, "_guest_generation", 0),
                getattr(getattr(self.watches, "gate", None), "_generation", None))

    def _already_completed_while_queued(self, changes):
        if len(changes) != 1:
            return False  # never hide another topic or explicit automation notice
        change = changes[0]
        key = completion_repeat_key(change)
        receipt = self._literal_completed.get(key) if key is not None else None
        hours = float(self.options.get(CONF_REMARK_REPEAT_HOURS, DEFAULT_REMARK_REPEAT_HOURS) or 0)
        if not receipt or not hours:
            return False
        when, stamp = receipt
        age = dt_util.utcnow() - when
        return (stamp == self._completion_stamp() and change.when <= when
                and timedelta(0) <= age < timedelta(hours=hours))

    def _free_rules(self) -> str | None:
        """Reasons not to even ask the AI."""
        if self.speech.guest_mode:
            return "guest_mode"
        if self.speech.quiet_now():
            return "quiet_hours"
        if blocker := self.speech.recently_triggered():
            return f"hushed_by:{blocker}"
        hour_ago = dt_util.utcnow() - timedelta(hours=1)
        if sum(1 for t in self._remarks if t > hour_ago) >= self.per_hour:
            return "hourly_limit"
        return None

    async def async_notice(self, what: str, entity_id: str | None = None, decide: bool = True,
                           priority: str = "normal") -> dict[str, Any]:
        """sentient.notice: something from an automation or integration, through the same rules and decision.

        decide=True: the AI decides whether it's worth saying and how (counts as noticing); False: say it as given,
        still under quiet hours, hush, guests and holiday."""
        if not decide:
            if self.speech.guest_mode:
                return {'result': 'guest_mode', 'message': ''}
            with because("an automation passed it on"):
                result = await self.speech.async_say(what, priority, None, source="notice:automation")
            return {"result": result.reason, "message": result.message}
        st = self.hass.states.get(entity_id) if entity_id else None
        area = area_of(self.hass, entity_id) if entity_id else None
        if area and (entry := ar.async_get(self.hass).async_get_area(area)):
            area = entry.name
        told = Told(entity_id or "sentient.notice", what, area, None, st.state if st else "", "", dt_util.utcnow())
        return await self.async_consider([told])

    async def async_consider(self, changes: list[Change]) -> dict[str, Any]:
        record = await self._async_decide(changes)
        self.hass.bus.async_fire(EVENT_NOTICED, record)
        return record

    def _topic_key(self, change: Change) -> tuple[str, str]:
        """Only a registered device (or the exact entity) establishes a shared subject."""
        entry = er.async_get(self.hass).async_get(change.entity_id)
        if entry and entry.device_id and dr.async_get(self.hass).async_get(entry.device_id):
            return ("device", entry.device_id)
        return ("entity", change.entity_id)

    def _topics(self, changes: list[Change]) -> dict[str, list[Change]]:
        groups: dict[tuple[str, str], list[Change]] = {}
        for change in changes:
            groups.setdefault(self._topic_key(change), []).append(change)
        # No device IDs, entity names or reusable identifiers are sent as choices.
        batch_id = uuid4().hex
        return {f"{batch_id}-{i}": group for i, group in enumerate(groups.values(), 1)}

    def _contact_current(self, change: Change) -> bool:
        """A proactive current-state remark needs the latest usable contact report.

        It is not a history query. The actual transitions remain in the ledger;
        explicit automation text and other kinds of events keep their old path.
        """
        if not change.contact or isinstance(change, Told):
            return True
        from .evidence import current_report
        from .security import OPEN_CLASSES

        state = self.hass.states.get(change.entity_id)
        return (state is not None and state.state == change.new
                and state.attributes.get("device_class") in OPEN_CLASSES
                and current_report(state, dt_util.utcnow()))

    async def _async_decide(self, changes: list[Change]) -> dict[str, Any]:
        if self.speech.guest_mode:
            record = {"time": dt_util.now().isoformat(), "changes": [], "result": "skipped: guest_mode"}
            self.decisions.appendleft(record)
            return record
        generation = (getattr(self.speech, "_privacy_generation", 0), self._generation)
        record: dict[str, Any] = {
            "time": dt_util.now().isoformat(),
            "changes": [c.describe() for c in changes],
            "entities": sorted({c.entity_id for c in changes}),
        }
        grouped = bool(self.options.get(CONF_GROUPED_NOTICING)) and not any(isinstance(c, Told) for c in changes)
        guest_generation = getattr(self.speech, "_guest_generation", 0)

        def invalidated() -> bool:
            return (generation != (getattr(self.speech, "_privacy_generation", 0), self._generation)
                    or guest_generation != getattr(self.speech, "_guest_generation", 0))

        if grouped:
            # The legacy entities/changes fields describe all candidates, not a speech receipt.
            record["selected_entities"] = []
            record["attributed_entities"] = []
        self.decisions.appendleft(record)
        if changes and all((subject := subject_of(self.hass, c)) and self.speech.subject_said(subject, SAID_ELSEWHERE)
                           for c in changes):
            record["result"] = "skipped: another remark has already said this"
            return record
        if reason := self._free_rules():
            record["result"] = f"skipped: {reason}"
            return record
        # An opening may have closed during the batching window, even when
        # debouncing correctly skipped its second change. Don't buy an AI
        # decision for news that is no longer current; keep unrelated changes.
        current_changes = [c for c in changes if self._contact_current(c)]
        if changes and not current_changes:
            record["result"] = "skipped: contact no longer reports that state"
            return record
        if len(current_changes) != len(changes):
            changes = current_changes
            record["changes"] = [c.describe() for c in changes]
            record["entities"] = sorted({c.entity_id for c in changes})
        if self._already_completed_while_queued(changes):
            record["result"] = "skipped: another remark has already said this"
            return record
        if grouped and not 0 < len(changes) <= MAX_TOPIC_CHANGES:
            record["result"] = "skipped: grouped batch outside change limit"
            return record
        if self.brain is not None and not any(isinstance(c, Told) for c in changes) \
                and self.brain.gate_remark(record, [(c.entity_id, c.new) for c in changes]):
            return record  # usual for this time: not worth an AI call (surprise gating on)
        if not self.watches.spend("noticing"):
            record["result"] = "skipped: daily AI limit reached"
            return record
        topics = self._topics(changes) if grouped else None
        topic_keys = [self._topic_key(c) for c in changes] if grouped else []
        try:
            decision = await self._async_ask_ai(changes, topics=topics) if grouped else await self._async_ask_ai(changes)
        except HomeAssistantError as err:
            if invalidated():
                record.clear()
                record.update(time=dt_util.now().isoformat(), changes=[], result='cancelled')
                return record
            record["result"] = f"error: {err}"
            if self.brain is not None:
                self.brain.gate_outcome(record, None)
            _LOGGER.warning("Sentient could not decide about %s: %s", record["changes"], err)
            self._hold_while_down(changes)
            return record
        if invalidated():
            record.clear()
            record.update(time=dt_util.now().isoformat(), changes=[], result='cancelled')
            return record
        if reason := self._free_rules():
            record['result'] = f'skipped: {reason}'
            if reason == 'guest_mode':
                record['changes'] = []
            return record
        if grouped and (not self.options.get(CONF_GROUPED_NOTICING)
                        or topic_keys != [self._topic_key(c) for c in changes]
                        or not set(record["entities"]).issubset(self.entities)):
            record["result"] = "cancelled: noticing subjects or settings changed"
            return record
        raw_message = decision.get("message")
        message = raw_message.strip() if isinstance(raw_message, str) else ''
        speak = decision.get("speak") is True and bool(message)
        selected = changes
        if speak and topics is not None:
            choice = decision.get("topic_id")
            if len(topics) == 1 and "topic_id" not in decision:
                selected = next(iter(topics.values()))  # no ambiguity
            elif isinstance(choice, str) and choice in topics:
                selected = topics[choice]
            else:
                record["result"] = "held: no valid topic choice"
                if self.brain is not None:
                    self.brain.gate_outcome(record, None)
                return record  # not evidence of a quiet decision; never retry
            selected_ids = {c.entity_id for c in selected}
            record["selected_entities"] = sorted(selected_ids)
            record["selected_change_indices"] = [i for i, c in enumerate(changes) if c.entity_id in selected_ids]
        if not all(self._contact_current(c) for c in selected):
            record["result"] = "cancelled: contact changed while deciding"
            if grouped:
                record["selected_entities"] = []
                record.pop("selected_change_indices", None)
            if self.brain is not None:
                self.brain.gate_outcome(record, None)
            return record
        if self.brain is not None:
            # A malformed answer, missing message, or contradictory quiet
            # choice is not evidence that the AI chose to stay quiet.
            # Only an explicit empty quiet result qualifies as quiet.
            # A contradictory hidden message cannot teach a gating rule.
            if not speak:
                self.brain.gate_outcome(record, False if explicit_quiet(decision) else None)
        if speak and (gap := completion_gap(message, selected, changes)):
            record["result"] = ("held: said something had finished, but it had only just started" if gap == "started"
                                else "held: said something had finished, but the selected device changes did not establish it")
            record["message"] = decision.get("message")
            if self.brain is not None:
                self.brain.gate_outcome(record, None)
            return record
        if speak and claims_it_acted(message):
            if self.brain is not None:
                self.brain.gate_outcome(record, None)
            record["result"] = "held: said it had done something itself, but a remark can't switch anything"
            record["message"] = message
            return record
        if speak and (other := wrong_room(message, selected, [a.name for a in ar.async_get(self.hass).async_list_areas()])):
            if self.brain is not None:
                self.brain.gate_outcome(record, None)
            record["result"] = f"held: talked about the {other}, but nothing changed there"
            record["message"] = message
            return record
        if speak and (name := offers_what_is_already_on(self.hass, message, selected)):
            if self.brain is not None:
                self.brain.gate_outcome(record, None)
            record["result"] = f"held: offered to switch on the {name}, which is already on"
            record["message"] = message
            return record
        if speak and self.brain is not None:
            self.brain.gate_outcome(record, True)
        record["result"] = ("pending delivery" if grouped else "spoke") if speak else "stayed quiet"
        record["message"] = message
        if speak:
            self._remarks.append(dt_util.utcnow())
            try:
                with because("I noticed " + "; ".join(c.describe() for c in selected[:3]) + " and thought it worth mentioning"):
                    if decision.get("question") is True:
                        result = await self.speech.async_ask(message, source="notice")
                    else:
                        result = await self.speech.async_say(message, "normal", None, source="notice")
            except HomeAssistantError:
                if invalidated() or self.speech.guest_mode:
                    record.clear()
                    record.update(time=dt_util.now().isoformat(), changes=[], result="cancelled")
                    return record
                if not grouped:
                    raise  # explicit notices and opt-out retain their established service behaviour
                record["result"] = "delivery_failed"
                return record  # no qualifying receipt (including a failed start_conversation)
            if invalidated() or self.speech.guest_mode:
                record.clear()
                record.update(time=dt_util.now().isoformat(), changes=[], result="cancelled")
                return record
            record["result"] = result.reason
            if getattr(result, "spoken", False):
                if grouped:
                    # A qualifying delivery receipt is not proof anyone heard the remark.
                    record["attributed_entities"] = record["selected_entities"]
                    if self.feedback is not None:
                        self.feedback.remarked(list(record["attributed_entities"]), result.message or message)
                elif self.feedback is not None:
                    self.feedback.remarked([c.entity_id for c in changes], result.message or message)
                now = dt_util.utcnow()
                self._said_about = {k: t for k, t in self._said_about.items() if now - t < timedelta(hours=24)}
                for c in selected:
                    self._said_about[(c.entity_id, str(c.new).lower())] = now
                self._literal_completed = {k: v for k, v in self._literal_completed.items()
                                           if timedelta(0) <= now - v[0] < timedelta(hours=24)}
                if (len(selected) == 1 and decision.get("question") is not True and result.reason == "spoken"
                        and getattr(result, "deliveries", None) and all(r.get("status") == "accepted" for r in result.deliveries)
                        and literal_completion(selected[0], result.message)):
                    self._literal_completed[completion_repeat_key(selected[0])] = (now, self._completion_stamp())
                subjects = {s for c in selected if (s := subject_of(self.hass, c)) and s.startswith("air:")}
                self.speech.note_subjects(*subjects)
        return record

    def _hold_while_down(self, changes: list[Change]) -> None:
        """Remember what the AI couldn't consider, so the household hears afterwards. Never replayed."""
        gate = getattr(self.watches, "gate", None)
        if self.speech.guest_mode or gate is None or not getattr(gate, "fails_in_row", 0):
            return  # not an outage (a malformed answer, say): nothing to report later
        for change in changes:
            score = None
            if self.brain is not None:
                try:
                    score = self.brain.surprise_now(change.entity_id, change.new)
                except Exception:  # noqa: BLE001 - ranking is a nicety
                    score = None
            self._held_down.append((float(score) if score is not None else 0.0, change.describe()))
            self._held_total += 1

    def ai_recovered(self, started: datetime | None) -> None:
        """The AI answered again: one Timeline line on what noticing couldn't consider meanwhile."""
        held, total = list(self._held_down), self._held_total
        self._held_down.clear()
        self._held_total = 0
        if not total or self.timeline is None or self.speech.guest_mode:
            return
        minutes = round((dt_util.utcnow() - started).total_seconds() / 60) if started else None
        top = [text for _score, text in sorted(held, key=lambda h: -h[0])[:2]]
        detail = f"the most unusual: {'; '.join(top)}" if top else "noticing was paused"
        if minutes is not None and minutes >= 1:
            self.timeline.add("health", f"While the AI was unreachable for about {minutes} minute{'s' if minutes != 1 else ''}, "
                                        f"I couldn't consider {total} change{'s' if total != 1 else ''}", detail)
        else:
            self.timeline.add("health", f"While the AI was unreachable for a short while, "
                                        f"I couldn't consider {total} change{'s' if total != 1 else ''}", detail)

    def _context(self) -> str:
        persona = self.options.get(CONF_PERSONA) or DEFAULT_PERSONA
        lines = [
            f"You are {persona}, the brain of a family home, deciding whether to speak up.",
            personality_line(self.options),
            f"Local time: {dt_util.now():%A %d %B, %H:%M}.",
        ]
        if rules := (self.options.get(CONF_HOUSE_RULES) or "").strip():
            lines.append(f"House rules you must follow:\n{rules}")
        if self.speech.tracker is not None:
            rooms = self.speech.tracker.occupied_areas()
            names = [
                (a.name if (a := ar.async_get(self.hass).async_get_area(r)) else r) for r in rooms
            ]
            if names:
                lines.append(f"People seem to be in: {', '.join(names)}.")
        others = []
        for entity_id in sorted(self.entities)[:30]:
            if (st := self.hass.states.get(entity_id)) is not None:
                unit = st.attributes.get("unit_of_measurement") or ""
                others.append(f"- {st.name}: {st.state}{(' ' + unit) if unit else ''}")
        if others:
            lines.append("Current state of the things you watch:\n" + "\n".join(others))
        memories = self.memory.recent(15, candidates=self.memory.household())
        if memories:
            lines.append("What you know about the household:\n" + "\n".join(f"- {m.text}" for m in memories))
        if self.feedback is not None:
            reluctant = [
                (st.name if (st := self.hass.states.get(e)) else e)
                for e in sorted(self.entities) if self.feedback.remark_level(e) == "important_only"
            ]
            if reluctant:
                lines.append(
                    "People have made it clear they don't want to hear about these unless it really matters "
                    "(needs action, safety, money): " + ", ".join(reluctant) + "."
                )
        if self.feedback is not None and self.feedback.liked:
            lines.append("Remarks people gave a thumbs up to (the kind of thing worth saying):\n"
                         + "\n".join(f"- {t}" for t in self.feedback.liked[:5]))
        said = self.speech.recent_said(6)
        if said:
            lines.append("What you've said recently (don't repeat yourself, and don't make the same point or offer "
                         "again in other words — if the heating, say, has just been offered, leave it):\n"
                         + "\n".join(f"- {s}" for s in said))
        return "\n".join(lines)

    def _switchable_lines(self, changes: list[Change]) -> str:
        found = switchables_in(self.hass, changes)
        if not found:
            return ""
        return ("\n\nThings in those rooms you could offer to switch, and how they are right now:\n"
                + "\n".join(f"- {name}: {state}" for name, state, _area in found))

    async def _async_ask_ai(self, changes: list[Change], *, topics: dict[str, list[Change]] | None = None) -> dict[str, Any]:
        multi = topics is not None and len(topics) > 1
        context = self._context()
        data = notice_task(changes, topics, context, self._switchable_lines(changes),
                           write_in(self.hass, self.options, spoken=True))
        if ai_entity := self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai_entity
        from .background_trial import NO_RESULT_WATCHDOG_SECONDS, evidence_check, profile

        if profile(self.options):
            # A comparison is about the same original changes, not what the
            # sensors happen to report after a slow local answer. Capture only
            # the already available batch and the room names. The normal
            # result still goes through all its existing live speech guards.
            check = notice_evidence_check(changes, topics if multi else None,
                                          [a.name for a in ar.async_get(self.hass).async_list_areas()],
                                          language=spoken_language(self.hass, self.options))
            # The evidence is the exact frozen batch and the already-built
            # request, never a refreshed guess about a different sensor state.
            # Permit the existing single pending *shadow* slot to finish that
            # comparison during overlapping local work. No delayed speech.
            options = self.options
            stamp = self._completion_stamp()
            started = dt_util.utcnow()

            def current():
                return (self.options is options and stamp == self._completion_stamp() and not self.speech.guest_mode
                        and all(self._contact_current(c) for c in changes)
                        and timedelta(0) <= dt_util.utcnow() - started <=
                        timedelta(seconds=NO_RESULT_WATCHDOG_SECONDS))

            compact = local_completion_shape(changes, topics if multi else None, context,
                                             spoken_language(self.hass, self.options))
            def local_shape(_prompt, result):
                # Single-contact comparisons use a closed current-state
                # choice only when the actual primary reference is comparable.
                return compact or local_contact_shape(changes, context,
                    spoken_language(self.hass, self.options), result)

            with evidence_check("worth saying?", check, current=current, local_shape=local_shape):
                response = await async_generate(self.hass, data)
        else:
            response = await async_generate(self.hass, data)
        result = (response or {}).get("data") or {}
        return result if isinstance(result, dict) else {}
