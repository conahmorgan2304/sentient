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

Anything less plain goes to the AI exactly as before: a room or area, a colour, a time ("in five minutes"), a device
that isn't on or off now, a thermostat that is off, or a name more than one device shares.

There's a switch in Settings (on by default). Nothing is stored apart from the usual timeline line.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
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
_ARTICLE = re.compile(r"(?P<article>the )?(?P<target>.+)")
# A believable heating temperature: anything else is a mishearing, and the AI can ask
SANE = {"°C": (5.0, 30.0), "°F": (41.0, 86.0)}


@dataclass
class Job:
    entity_id: str
    kind: str  # "power", "brightness" or "heating"
    action: dict[str, Any] = field(default_factory=dict)  # what guarded control's checks are given
    value: Any = None  # "on"/"off", a percentage or a temperature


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


def jobs(hass: HomeAssistant, text: str, options: dict[str, Any] | None = None) -> list[Job] | None:
    """What one plain command asks of which named devices, or None when it isn't one this lane does."""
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
                         language: str | None) -> dict[str, Any] | None:
    """Check, send and confirm what *todo* asks. None means "not for here", and nothing was sent.

    Returns {"text", "status", "entities", "name"}: status True only when every device reported the change."""
    from . import phrases

    if len(todo) == 1 and todo[0].kind == "power":
        out = await async_run(hass, control, todo[0].entity_id, todo[0].value, context, language)
        return out if out is None else {**out, "entities": [todo[0].entity_id]}
    actions = [job.action for job in todo]
    try:
        await control.validate(actions, context)
    except (ValueError, TypeError):
        return None
    if control.needs_confirmation(actions):
        return None
    calls, raised = [], set()
    for job in todo:
        domain = job.entity_id.split(".", 1)[0]
        service = job.action["action"]
        data = {"entity_id": job.entity_id, **{k: v for k, v in job.action.items() if k not in ("entity_id", "action")}}
        try:
            async with asyncio.timeout(CALL_TIMEOUT):
                await hass.services.async_call(domain, service, data, blocking=True, context=context)
        except Exception:  # noqa: BLE001 - a handler can raise after acting: never retry or hand over to the AI
            _LOGGER.debug("Sentient: local command for %s did not return cleanly", job.entity_id, exc_info=True)
            raised.add(job.entity_id)
        calls.append(verify.Call(job.entity_id, expected(domain, service, data), time.monotonic()))
    outcomes = {o["entity_id"]: o for o in await verify.async_settle(hass, calls)}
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
    if len(todo) > 1 and all(done):
        a, b = _names(names)
        text = phrases.label(ALL_ON if todo[0].value == "on" else ALL_OFF, language).format(a=a, b=b)
    else:
        text = " ".join(lines)
    return {"text": text, "status": True if all(done) else False, "entities": [j.entity_id for j in todo],
            "name": names[0] if len(names) == 1 else None}


async def async_run(hass: HomeAssistant, control: Any, entity_id: str, power: str, context: Context,
                    language: str | None) -> dict[str, Any] | None:
    """Check, send and confirm one command. None means "not for here", and nothing was sent.

    Returns {"text", "status", "already", "name"}: status True when the device reported the change, False when it
    didn't (yet), None when Home Assistant raised while handling it."""
    from . import phrases

    actions = [{"entity_id": entity_id, "action": f"turn_{power}"}]
    try:
        await control.validate(actions, context)
    except (ValueError, TypeError):
        return None  # not exposed, never-touch, no permission, unavailable: the normal route explains why
    if control.needs_confirmation(actions):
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
    outcomes = await verify.async_settle(hass, [verify.Call(entity_id, want, time.monotonic())])
    outcome = outcomes[0] if outcomes else None
    if outcome is not None and outcome["status"] is not None:
        status = outcome["status"]  # what the device reports wins, even when the call raised
    await phrases.async_load(hass, language)
    now = hass.states.get(entity_id)
    name = now.name if now is not None and isinstance(now.name, str) else entity_id
    if status is True:
        template = (ALREADY_ON if power == "on" else ALREADY_OFF) if already else (ON if power == "on" else OFF)
        text = phrases.label(template, language).format(a=name)
    else:
        judged = outcome or {"entity_id": entity_id, "want": want, "status": False,
                             "offline": now is None or now.state in ("unavailable", "unknown"), "name": name}
        text = verify.honest_line(judged, language)
    return {"text": text, "status": status, "already": already, "name": name}
