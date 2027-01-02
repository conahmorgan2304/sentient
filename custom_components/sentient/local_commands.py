"""Simple device commands done on the spot, with no AI call.

On 18 Dec the voice took a median of 1.7 seconds to answer, and only 3% of answers were instant. A plain
"turn off the kitchen light" went to the AI like everything else, cost a model call and waited for it.

Now a command that names one device by its exact name (or one of its Home Assistant aliases) and asks for on or off
is done by Sentient itself. It finds the one exposed device with that name, then runs the same checks guarded voice
control uses: exposed to Assist, not on the never-touch list, allowed for this person, not labelled "ask first" and
not something that always needs confirming (a switch being turned on, for example). It sends the command once, waits
for the device to report back (``verify.async_settle``) and says what really happened. Follow-through still looks
again later if the device is slow.

1.76 (19 Dec) adds the next most common plain commands, each with the same checks, sent once and confirmed by the
device's own report:
- a brightness for one named light ("set the kitchen light to 40%", "dim the lamp to 20 percent");
- a temperature for one named thermostat ("set the heating to 20", "turn the heating up to 21 degrees"). A big rise or
  anything over 22 °C still goes the normal way, where guarded control asks first;
- on or off for several named devices at once ("turn off the kitchen light and the landing light").
1.81 adds the volume of the speaker being spoken to ("volume 3", "a bit louder"): see voice_volume.py.
Settings → "Instant commands can also" chooses which of these (all by default).

2.3.1 (26 Dec) hears a command said the way people say it: "Can we turn the kettle on, please? I'd love a brew." It also
does two more, both from what the household has already set up:
- switching something on that one of its offers would switch on ("Shall I put the kettle on?" set up as an offer means
  "put the kettle on" is known and allowed), named as the offer names it or by its own name;
- the heating up or down, for the one thermostat chosen in Settings: up goes to the temperature an offer would set, or
  one degree; "a bit" is one degree; down is one degree.
Neither is done here with guarded control on, which asks before switching anything on.

Anything less plain goes to the AI exactly as before: a room or area, a colour, a time ("in five minutes"), a device
that isn't on or off now, a thermostat that is off, or a name more than one device shares.

There's a switch in Settings (on by default). Nothing is stored apart from the usual timeline line.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field, replace
from typing import Any

from homeassistant.core import Context, HomeAssistant

from . import verify
from .const import CONF_HEATING_ENTITIES
from .followthrough import expected
from .voice_actions import (_NON_STANDALONE, _TARGET, _asked, _power_target, light_requests,
                            power_request)

_LOGGER = logging.getLogger(__name__)

CONF_LOCAL_COMMANDS = "local_commands"  # also the Settings key (config_flow, websocket GROUPS)
DEFAULT = True
CALL_TIMEOUT = 10  # seconds Home Assistant gets to accept the command

# Which changes can be done without asking. A switch being turned on can start anything (a heater, a kettle), so
# guarded control always asks first, and so this always leaves it to the normal route.
LANE = {"light": ("on", "off"), "fan": ("on", "off"), "switch": ("off",)}
_POWER = {"włącz": "on", "wyłącz": "off"}

ON = "{a} is on."
OFF = "{a} is off."
ALREADY_ON = "{a} was already on."
ALREADY_OFF = "{a} was already off."
AT = "{a} is at {b}%."
SET_TO = "{a} is set to {b} degrees."
ASKED_PCT = "I asked the {a} for {b}%, but it hasn't changed yet."
ALL_ON = "{a} and {b} are on."
ALL_OFF = "{a} and {b} are off."
TEMPLATES = (ON, OFF, ALREADY_ON, ALREADY_OFF, AT, SET_TO, ASKED_PCT, ALL_ON, ALL_OFF)

# 1.76: what else the lane may do (Settings → "Instant commands can also"); plain on/off for one device always can
CONF_KINDS = "instant_command_kinds"
KINDS = ("brightness", "heating", "several", "volume")  # volume: voice_volume.py
MAX_SEVERAL = 5
PCT_SLACK = 3  # a light reporting 39% for 40% did it
_HEAT = re.compile(rf"(?:set|turn|put|change) (?P<article>the )?{_TARGET} (?:up |down )?to (?P<deg>\d{{1,2}}(?:\.5)?)"
                   r"(?: ?(?:degrees?|°)(?: ?(?:c|celsius|centigrade))?)?")
_LIST = r"(?P<target>[\w][\w ,.'’-]{0,159}?)"  # like voice_actions' target, with commas: "the hall, the landing and…"
_SEVERAL_COMMANDS = (
    re.compile(rf"(?:turn|switch) (?P<power>on|off) (?P<article>the )?{_LIST}"),
    re.compile(rf"(?:turn|switch) (?P<article>the )?{_LIST} (?P<power>on|off)"),
)
_SPLIT = re.compile(r"\s*(?:,\s*(?:and\s+)?|\s+and\s+)\s*")
_POWER_CLAUSE = r"(?:(?:don['’]t|do not|never) )?(?:turn|switch) "
_POWER_JOIN = re.compile(r"(,? and (?:then )?|,? then |,? (?:or|but) |, )(?=" + _POWER_CLAUSE + ")")
_ARTICLE = re.compile(r"(?P<article>the )?(?P<target>.+)")
# A believable heating temperature: anything else is a mishearing, and the AI can ask
SANE = {"°C": (5.0, 30.0), "°F": (41.0, 86.0)}


@dataclass
class Job:
    entity_id: str
    kind: str  # "power", "brightness" or "heating"
    action: dict[str, Any] = field(default_factory=dict)  # what guarded control's checks are given
    value: Any = None  # "on"/"off", a percentage or a temperature
    agreed: bool = False  # an offer the household set up does exactly this, so being asked outright is enough
    called: str = ""  # what they called it, when that isn't the device's own name ("kettle")
    binding: tuple | None = None  # detect replaced registered devices during a sequence


# ----- said the way people say it ------------------------------------------------------------------------------------
_LEAD = re.compile(r"^(?:(?:hey|hi|oh|okay|ok|right|so|um|uh|er|well|i said|no,? i said)[, ]+)*"
                   r"(?:(?:can|could|would|will) (?:you|we) (?:please |just |quickly |possibly )*|please |just |let's )*", re.I)
_TRAIL = re.compile(r"(?:,? (?:please|for me|for us|thanks|thank you|cheers|now|mate|will you|would you))+$", re.I)
# A sentence beside the command that asks for nothing: "It's cold." "I'd love a brew." "I said."
_ASIDE = re.compile(
    r"(?:(?:no,? )?i said|please|thanks|thank you|cheers|hey|hi|oh|okay|ok|right|"
    r"(?:it's|it is|i'm|i am|we're|we are)(?: (?:a bit|a little|really|so|too|very|getting|quite|absolutely))*"
    r" (?:cold|chilly|freezing|warm|hot|boiling|dark|bright|gloomy|loud|thirsty|parched|tired|stuffy)"
    r"(?: (?:in here|in there|out here|now|today|tonight))?|"
    r"i(?:'d| would| could) (?:love|really love|kill for|murder|do with) (?:a|some) "
    r"(?!timer|alarm|reminder|light|song)[a-z]+(?: of [a-z]+)?)", re.I)


def plainly(text: str) -> str:
    """The command inside a polite or chatty request, or the text as it was: "Can we turn the kettle on, please? I'd
    love a brew." is "turn the kettle on". Anything beside it that might ask for something else keeps the whole text."""
    said = " ".join((text or "").replace("\u2019", "'").split())
    parts = [p.strip(" ,") for p in re.split(r"[.!?]+(?:\s+|$)", said) if p.strip(" ,")]
    asked = [p for p in parts if not _ASIDE.fullmatch(p)]
    if len(asked) != 1:
        return text
    return _TRAIL.sub("", _LEAD.sub("", asked[0])).strip(" ,") or text


_PUT_ON = (re.compile(r"(?:turn|switch|put|stick|pop|get|whack|bang) (?P<what>(?:the |my |our )?[\w][\w '-]{1,40}?) on(?: for (?:you|us))?"),
           re.compile(r"(?:turn|switch|put|stick|pop) on (?P<what>(?:the |my |our )?[\w][\w '-]{1,40}?)"))


def _put_on(text: str) -> str | None:
    """What a phrase would put on: "stick the kettle on" is "kettle"."""
    said = " ".join((text or "").casefold().replace("\u2019", "'").strip(" .!?").split())
    match = next((m for pattern in _PUT_ON if (m := pattern.fullmatch(said))), None)
    if match is None:
        return None
    what = re.sub(r"^(?:the|my|our) ", "", match["what"])
    return None if _NON_STANDALONE.search(what) else what


def _single(offer: dict[str, Any]) -> tuple[str, str, dict[str, Any]] | None:
    """(service, device, settings) for an offer in use whose yes does one plain thing to one device."""
    from .offers import targets_of

    actions = offer.get("actions")
    if not offer.get("enabled", True) or not isinstance(actions, list) or len(actions) != 1:
        return None
    if len(ids := targets_of(actions)) != 1 or actions[0].get("enabled") is False:
        return None
    data = {k: v for k, v in (actions[0].get("data") or {}).items() if k != "entity_id"}
    return str(actions[0].get("action") or actions[0].get("service") or ""), ids[0], data


def _offered_on(hass: HomeAssistant, text: str, offers: list[dict[str, Any]]) -> Job | None:
    """A switch turned on because an offer does just that, named as the offer or the device is."""
    from .focus import future_device_request
    from .offers import can_be_automatic, doing

    if (what := _put_on(text)) is None or future_device_request(text):
        return None
    match = power_request(text)
    named = _power_target(hass, match, allow_alias=True) if match is not None else None
    found: dict[str, bool] = {}  # device -> it was asked for by the offer's name for it, not its own
    for offer in offers:
        if (one := _single(offer)) is None or one[2] or not can_be_automatic(hass, offer["actions"]):
            continue
        service, entity_id, _data = one
        if not entity_id.startswith("switch.") or service not in ("switch.turn_on", "homeassistant.turn_on"):
            continue
        by_offer = _put_on(doing(offer)) == what
        if by_offer or entity_id == named:
            found[entity_id] = entity_id != named
    if len(found) != 1 or (named is not None and named not in found):
        return None  # two could be meant, or the name belongs to something else
    [(entity_id, nickname)] = found.items()
    state = hass.states.get(entity_id)
    if state is None or state.state not in ("on", "off"):
        return None
    return Job(entity_id, "power", {"entity_id": entity_id, "action": "turn_on"}, "on", agreed=True,
               called=f"the {what}" if nickname else "")


_HEATING = r"(?:the |my |our )?(?P<house>house |home |whole house |central |main )?heating"
_AMOUNT = r"(?: (?P<small>a bit|a little|a little bit|a touch|slightly)| by (?P<by>\d(?:\.5)?|a|one|two|three)(?: degrees?)?)?(?: more)?"
_HEATING_MOVES = (
    re.compile(rf"(?:turn|put|stick|whack|crank|nudge) {_HEATING} (?P<way>up|down|on){_AMOUNT}"),
    re.compile(rf"(?:turn|crank) (?P<way>up|down|on) {_HEATING}{_AMOUNT}"),
)
_NUMBERS = {"a": 1.0, "one": 1.0, "two": 2.0, "three": 3.0}
MOST_STEPS = 3


def _heating_move(hass: HomeAssistant, text: str, options: dict[str, Any], offers: list[dict[str, Any]]) -> Job | None:
    """"Turn the heating up" for the one thermostat chosen in Settings, as a temperature."""
    from .focus import future_device_request
    from .numeric import finite_float

    asked = _asked(text)
    match = next((m for pattern in _HEATING_MOVES if (m := pattern.fullmatch(asked))), None)
    configured = options.get(CONF_HEATING_ENTITIES)
    if (match is None or future_device_request(asked) or not isinstance(configured, (list, tuple)) or len(configured) != 1
            or not str(configured[0]).startswith("climate.")):
        return None
    state = hass.states.get(configured[0])
    now = finite_float(state.attributes.get("temperature")) if state is not None else None
    if now is None or state.state not in ("heat", "heat_cool", "auto"):
        return None
    degree = 2.0 if hass.config.units.temperature_unit == "°F" else 1.0
    exact = bool(match["small"] or match["by"])
    step = degree if not match["by"] else _NUMBERS.get(match["by"]) or float(match["by"])
    if not 0 < step <= MOST_STEPS * degree:
        return None
    way, agreed = match["way"], False
    if way == "down":
        temp = now - step
    else:
        if way == "on" and (exact or match["house"] or state.attributes.get("hvac_action") == "heating"):
            return None  # it's on already: what they want is for the AI to work out
        warmer = [t for offer in offers if (one := _single(offer)) is not None and one[:2] == ("climate.set_temperature", configured[0])
                  and set(one[2]) == {"temperature"} and (t := finite_float(one[2]["temperature"])) is not None and t > now]
        if warmer and not exact:
            temp, agreed = min(warmer), True
        elif way == "on":
            return None
        else:
            temp = now + step
    low, high = SANE.get(hass.config.units.temperature_unit, SANE["°C"])
    if not low <= temp <= high:
        return None
    return Job(configured[0], "heating", {"entity_id": configured[0], "action": "set_temperature", "temperature": temp}, temp,
               agreed=agreed)


def _must_ask(control: Any, actions: list[dict[str, Any]], agreed: bool) -> bool:
    """Whether this has to be confirmed first. What the household's own offer does needs no second question when it's
    asked for outright, unless the device is labelled "ask first" or guarded control is on."""
    from .ask_label import labelled
    from .sessions import CONF_GUARDED

    if not agreed:
        return control.needs_confirmation(actions)
    options = getattr(control, "options", None) or {}
    return bool(options.get(CONF_GUARDED)) or any(a["entity_id"] in labelled(control.hass, options) for a in actions)


def _kinds(options: dict[str, Any] | None) -> set[str]:
    chosen = (options or {}).get(CONF_KINDS, list(KINDS))
    return {k for k in chosen if k in KINDS} if isinstance(chosen, list) else set(KINDS)


def request(hass: HomeAssistant, text: str) -> tuple[str, str] | None:
    """(entity_id, "on" or "off") for one plain power command about one known device, else None."""
    match = power_request(text)
    if match is None:
        return None
    power = _POWER.get(match["power"], match["power"])
    entity_id = _power_target(hass, match, allow_alias=True)
    if entity_id is None:
        return None
    state = hass.states.get(entity_id)
    if state is None or power not in LANE.get(state.domain, ()) or state.state not in ("on", "off"):
        return None
    return entity_id, power


# Exact, standalone light commands that can use the existing guarded session
# and its receipt-backed undo. Never broaden an alias, room or plural request.
_GUARDED_POWER_UNSAFE = re.compile(r"\b(?:no|not|never|don['’]?t|except|instead|unless|if|all|both|later|tomorrow|tonight)\b", re.I)
_GENERIC_LIGHT = {"light", "lights", "lamp", "lamps", "it", "this", "that"}


def guarded_light_request(hass: HomeAssistant, rt, text: str):
    """A single explicitly named registered light, or None. No new control authority."""
    from homeassistant.helpers import entity_registry

    from .door_history import WRAPPERS
    from .instant import _one_entity
    from .voice_locale import clean

    if not isinstance(text, str) or not 0 < len(text) <= 120 or _GUARDED_POWER_UNSAFE.search(text):
        return None
    raw = text.strip(" .!?")
    # A trailing courtesy is fine. Multiple clauses or an aside are not a
    # standalone guarded action, even if the generic local parser is lenient.
    raw = re.sub(r", (?=(?:please|thanks|thank you|cheers)$)", " ", raw, flags=re.I)
    if any(mark in raw for mark in (";", ",", "\n", ".", "!", "?")):
        return None
    said = plainly(text)
    match = power_request(said)
    if match is None or match["power"] not in ("on", "off") or clean(match["target"]) in _GENERIC_LIGHT:
        return None
    named = request(hass, said)
    if named is None or not named[0].startswith("light."):
        return None
    # The ordinary parser already proves an exposed exact name/alias. Also
    # reject hidden, unavailable or missing registered collisions, private
    # rooms/devices, sensitive names and groups using the current-state resolver.
    state = _one_entity(hass, rt, match["target"])
    if state is None or state.entity_id != named[0] or state.state not in ("on", "off"):
        return None
    entry = entity_registry.async_get(hass).async_get(state.entity_id)
    if entry is None or entry.platform in WRAPPERS or entry.entity_category:
        return None
    binding = (entry.id, entry.platform, entry.unique_id, entry.config_entry_id, entry.device_id)
    return state.entity_id, named[1], binding


def _power_job(hass: HomeAssistant, entity_id: str | None, power: str) -> Job | None:
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or power not in LANE.get(state.domain, ()) or state.state not in ("on", "off"):
        return None
    return Job(entity_id, "power", {"entity_id": entity_id, "action": f"turn_{power}"}, power)


def _is_place(hass: HomeAssistant, target: str) -> bool:
    from homeassistant.helpers import area_registry, floor_registry

    from .voice_actions import _fold_name

    names = {_fold_name(target), _fold_name(f"the {target}")}
    places = (*area_registry.async_get(hass).async_list_areas(), *floor_registry.async_get(hass).async_list_floors())
    return any(names.intersection(_fold_name(n) for n in (p.name, *p.aliases)) for p in places)


def _several(text: str):
    """A power command whose target lists devices ("the kitchen light and the landing light"), as a match."""
    from .focus import future_device_request

    asked = _asked(text)
    if future_device_request(asked):
        return None
    match = next((m for pattern in _SEVERAL_COMMANDS if (m := pattern.fullmatch(asked))), None)
    return match if match is not None and _SPLIT.search(match["target"]) else None


def power_sequence(text: str, options: dict[str, Any]) -> list[str] | None:
    """Recognise separately spoken power clauses before resolving any target."""
    if "several" not in _kinds(options):
        return None
    plain = plainly(text).casefold()
    if not re.match(_POWER_CLAUSE, plain):
        return None
    parts = _POWER_JOIN.split(plain)
    if len(parts) == 1:
        return None
    clauses = parts[::2]
    if (any(join.strip(" ,") in ("or", "but") for join in parts[1::2])
            or any(re.match(r"(?:don['’]t|do not|never) ", clause) for clause in clauses)):
        return []
    # A mixed ordered request (e.g. power, colour, power) or a reference
    # such as "turn it off" belongs to the existing guarded conversation.
    # Only take ownership when every clause independently names a power action.
    if any(power_request(clause) is None for clause in clauses):
        return None
    return clauses


def sequence_jobs(hass: HomeAssistant, rt, parts: list[str]) -> list[Job] | None:
    """Resolve every clause independently and refuse the whole batch on any collision."""
    from homeassistant.helpers import entity_registry

    from .door_history import WRAPPERS
    from .instant import _one_entity

    if not 2 <= len(parts) <= MAX_SEVERAL:
        return None
    registry = entity_registry.async_get(hass)
    found = []
    for part in parts:
        match = power_request(part)
        if (match is None or _GUARDED_POWER_UNSAFE.search(match["target"])
                or match["target"] in _GENERIC_LIGHT):
            return None
        target = _power_target(hass, match, allow_alias=True)
        state = _one_entity(hass, rt, match["target"])
        if state is None or state.entity_id != target:
            return None
        entry = registry.async_get(state.entity_id)
        if entry is not None and (entry.platform in WRAPPERS or entry.entity_category):
            return None
        if (job := _power_job(hass, state.entity_id, match["power"])) is None:
            return None
        binding = (entry.id, entry.unique_id, entry.config_entry_id, entry.device_id) if entry else None
        found.append(replace(job, binding=binding))
    return found if len({job.entity_id for job in found}) == len(found) else None


def jobs(hass: HomeAssistant, text: str, options: dict[str, Any] | None = None,
         offers: list[dict[str, Any]] | None = None) -> list[Job] | None:
    """What one plain command asks of which named devices, or None when it isn't one this lane does."""
    if (found := _jobs(hass, text, options)) is not None:
        return found
    plain = plainly(text)
    if plain != text and (found := _jobs(hass, plain, options)) is not None:
        return found
    offers = list(offers or [])
    if (job := _offered_on(hass, plain, offers)) is not None:
        return [job]
    if "heating" in _kinds(options) and (job := _heating_move(hass, plain, options or {}, offers)) is not None:
        return [job]
    return None


def _jobs(hass: HomeAssistant, text: str, options: dict[str, Any] | None = None) -> list[Job] | None:
    kinds = _kinds(options)
    if (single := request(hass, text)) is not None:
        return [job] if (job := _power_job(hass, *single)) is not None else None
    if "several" in kinds and (match := _several(text)) is not None and not _is_place(hass, match["target"]):
        power = _POWER.get(match["power"], match["power"])
        parts = [p for p in _SPLIT.split(match["target"]) if p]
        if 2 <= len(parts) <= MAX_SEVERAL and not any(_NON_STANDALONE.search(p) for p in parts):
            found = [_power_job(hass, _power_target(hass, _ARTICLE.fullmatch(p), allow_alias=True), power) for p in parts]
            if all(found) and len({j.entity_id for j in found}) == len(found):
                return found
        return None
    if "brightness" in kinds:
        for match, settings in light_requests(text):
            pct = settings.get("brightness_pct")
            entity_id = _power_target(hass, match, allow_alias=True) if pct else None
            state = hass.states.get(entity_id) if entity_id else None
            if (state is None or state.domain != "light" or state.state not in ("on", "off")
                    or set(state.attributes.get("supported_color_modes") or ["onoff"]) <= {"onoff"}):
                continue
            return [Job(entity_id, "brightness", {"entity_id": entity_id, "action": "turn_on", "brightness_pct": pct}, pct)]
    if "heating" in kinds and (match := _HEAT.fullmatch(_asked(text))) is not None:
        from .focus import future_device_request

        entity_id = None if future_device_request(_asked(text)) else _power_target(hass, match, allow_alias=True)
        state = hass.states.get(entity_id) if entity_id else None
        low, high = SANE.get(hass.config.units.temperature_unit, SANE["°C"])
        temp = float(match["deg"])
        if (state is not None and state.domain == "climate" and state.state not in ("off", "unavailable", "unknown")
                and low <= temp <= high):
            return [Job(entity_id, "heating", {"entity_id": entity_id, "action": "set_temperature", "temperature": temp}, temp)]
    return None


# A configured whole-house thermostat is not the same as any heater in the current room.
_HOUSE_HEAT_ON = re.compile(
    r"(?:yes,? please[.!] +)?(?:can you |could you |please )?"
    r"(?:(?:turn|switch) (?:the )?house heating on|(?:turn|switch) on (?:the )?house heating)"
    r"(?: as well)?[.!?]?", re.IGNORECASE,
)
HOUSE_HEAT_ENABLED = "The house heating is already enabled."


def enabled_house_heating(hass: HomeAssistant, text: str, options: dict[str, Any]) -> str | None:
    """Find an already-enabled, exposed thermostat for a narrow house-heating request. Never dispatch."""
    from .llm_api import _exposed

    if (not options.get(CONF_LOCAL_COMMANDS, DEFAULT) or "heating" not in _kinds(options)
            or not _HOUSE_HEAT_ON.fullmatch(text.strip())):
        return None
    configured = options.get(CONF_HEATING_ENTITIES)
    if not isinstance(configured, (list, tuple)) or len(configured) != 1:
        return None
    target = configured[0]
    if not isinstance(target, str) or not target.startswith("climate."):
        return None
    state = hass.states.get(target)
    # Heat/cool allows heating; neither mode proves the equipment is actually producing heat.
    return target if state is not None and state.state in ("heat", "heat_cool") and _exposed(hass, target) else None


def _names(names: list[str]) -> tuple[str, str]:
    return ", ".join(names[:-1]), names[-1]


async def async_run_jobs(hass: HomeAssistant, control: Any, todo: list[Job], context: Context,
                         language: str | None, *, followthrough: Any = None, before_dispatch=None) -> dict[str, Any] | None:
    """Check, send and confirm what *todo* asks. None means "not for here", and nothing was sent.

    Returns {"text", "status", "entities", "name", "watched"}: status True only when every device reported the change;
    watched are thermostats *followthrough* will speak up about if they don't change."""
    from . import phrases

    if len(todo) == 1 and todo[0].kind == "power":
        out = await async_run(hass, control, todo[0].entity_id, todo[0].value, context, language,
                              agreed=todo[0].agreed, called=todo[0].called)
        return out if out is None else {**out, "entities": [todo[0].entity_id]}
    actions = [job.action for job in todo]
    try:
        await control.validate(actions, context)
    except (ValueError, TypeError):
        return None
    if _must_ask(control, actions, all(job.agreed for job in todo)):
        return None
    if before_dispatch is not None and not before_dispatch():
        return None
    calls, raised = [], set()
    interrupted = False
    for job in todo:
        if before_dispatch is not None:
            # The first full preflight prevents a partial invalid plan; re-check
            # permissions and current facts just before each individual dispatch.
            try:
                await control.validate([job.action], context)
            except (ValueError, TypeError):
                interrupted = True
                break
            if not before_dispatch() or _must_ask(control, [job.action], job.agreed):
                interrupted = True
                break
        domain = job.entity_id.split(".", 1)[0]
        service = job.action["action"]
        data = {"entity_id": job.entity_id, **{k: v for k, v in job.action.items() if k not in ("entity_id", "action")}}
        try:
            async with asyncio.timeout(CALL_TIMEOUT):
                await hass.services.async_call(domain, service, data, blocking=True, context=context)
        except Exception:  # noqa: BLE001 - a handler can raise after acting: never retry or hand over to the AI
            _LOGGER.debug("Sentient: local command for %s did not return cleanly", job.entity_id, exc_info=True)
            raised.add(job.entity_id)
        calls.append(verify.Call(job.entity_id, expected(domain, service, data), time.monotonic(), context.id))
    if not calls:
        return None
    settled = await verify.async_settle(hass, calls, slow=followthrough.slow() if followthrough is not None else ())
    outcomes = {o["entity_id"]: o for o in settled}
    for outcome in verify.failures(settled):
        outcome["watched"] = (outcome["want"][0] == "temperature" and not outcome["offline"]
                              and followthrough is not None and followthrough.watching(outcome["entity_id"], context.id, outcome["want"]))
    await phrases.async_load(hass, language)
    lines, done, names = [], [], []
    for job, call in zip(todo, calls):
        now = hass.states.get(job.entity_id)
        name = now.name if now is not None and isinstance(now.name, str) else job.entity_id
        names.append(name)
        outcome = outcomes.get(job.entity_id)
        status = outcome["status"] if outcome is not None and outcome["status"] is not None else (
            None if job.entity_id in raised else True)
        unknown_level = False
        if job.kind == "brightness" and status is True and now is not None:
            level = now.attributes.get("brightness")
            if isinstance(level, (int, float)) and abs(round(level / 2.55) - job.value) > PCT_SLACK:
                status = False
            unknown_level = not isinstance(level, (int, float))  # on, but it doesn't say how bright: claim no more
        done.append(status is True)
        if status is True:
            template = {"power": ON if job.value == "on" else OFF, "brightness": ON if unknown_level else AT,
                        "heating": SET_TO}[job.kind]
            value = f"{job.value:g}" if isinstance(job.value, float) else job.value
            lines.append(phrases.label(template, language).format(a=name, b=value))
        elif job.kind == "brightness" and not (now is None or now.state in ("unavailable", "unknown")):
            lines.append(phrases.label(ASKED_PCT, language).format(a=name, b=job.value))
        else:
            judged = outcome or {"entity_id": job.entity_id, "want": call.want, "status": False,
                                 "offline": now is None or now.state in ("unavailable", "unknown"), "name": name}
            lines.append(verify.honest_line(judged, language))
    if not interrupted and len(todo) > 1 and all(done) and all(j.kind == "power" and j.value == todo[0].value for j in todo):
        a, b = _names(names)
        text = phrases.label(ALL_ON if todo[0].value == "on" else ALL_OFF, language).format(a=a, b=b)
    else:
        text = " ".join(lines)
    if interrupted:
        text += " " + phrases.label("I stopped before sending the rest of the requests.", language)
    return {"text": text, "status": not interrupted and all(done), "entities": [j.entity_id for j in todo[:len(calls)]],
            "name": names[0] if len(names) == 1 else None,
            "watched": [o["entity_id"] for o in settled if o.get("watched")]}


async def async_run(hass: HomeAssistant, control: Any, entity_id: str, power: str, context: Context,
                    language: str | None, *, agreed: bool = False, called: str = "") -> dict[str, Any] | None:
    """Check, send and confirm one command. None means "not for here", and nothing was sent.

    Returns {"text", "status", "already", "name"}: status True when the device reported the change, False when it
    didn't (yet), None when Home Assistant raised while handling it."""
    from . import phrases

    actions = [{"entity_id": entity_id, "action": f"turn_{power}"}]
    try:
        await control.validate(actions, context)
    except (ValueError, TypeError):
        return None  # not exposed, never-touch, no permission, unavailable: the normal route explains why
    if _must_ask(control, actions, agreed):
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state not in ("on", "off"):
        return None
    already = state.state == power
    domain = state.domain
    service = f"turn_{power}"
    data = {"entity_id": entity_id}
    want = expected(domain, service, data)
    status: bool | None = True
    try:
        async with asyncio.timeout(CALL_TIMEOUT):
            # The person's own context, the same one the AI's call would carry, so follow-through and the
            # "who changed it" checks treat it exactly like any other voice command.
            await hass.services.async_call(domain, service, data, blocking=True, context=context)
    except Exception:  # noqa: BLE001 - a handler can raise after acting: never retry or hand over to the AI
        _LOGGER.debug("Sentient: local command for %s did not return cleanly", entity_id, exc_info=True)
        status = None
    outcomes = await verify.async_settle(hass, [verify.Call(entity_id, want, time.monotonic(), context.id)])
    outcome = outcomes[0] if outcomes else None
    if outcome is not None and outcome["status"] is not None:
        status = outcome["status"]  # what the device reports wins, even when the call raised
    await phrases.async_load(hass, language)
    now = hass.states.get(entity_id)
    name = now.name if now is not None and isinstance(now.name, str) else entity_id
    if called and (language or "en").lower().startswith("en"):
        name = called[:1].upper() + called[1:]  # "The kettle is on.", not the "Kettle Start" its switch is called
    if status is True:
        template = (ALREADY_ON if power == "on" else ALREADY_OFF) if already else (ON if power == "on" else OFF)
        text = phrases.label(template, language).format(a=name)
    else:
        judged = outcome or {"entity_id": entity_id, "want": want, "status": False,
                             "offline": now is None or now.state in ("unavailable", "unknown"), "name": name}
        text = verify.honest_line(judged, language)
    return {"text": text, "status": status, "already": already, "name": name}
