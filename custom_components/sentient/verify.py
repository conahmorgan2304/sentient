"""Done means done: a device change the voice makes is checked before the reply says it happened.

The voice used to say "Done, I've set the heating to twenty-one degrees" as soon as Home Assistant accepted the call.
Live on 18 Dec the thermostat ignored it and stayed at 19. Follow-through noticed two minutes later, but by then the
household had already been told it was done.

Now every device call made during a voice turn is watched for a few seconds after it was sent, and judged the same way
follow-through judges it (``followthrough.expected`` and ``worked``). Most devices report back well inside that time, so
the reply is not held up. If a device still hasn't got there when the reply is ready, any sentence claiming it was done
is taken out and the reply says plainly what was asked and that the device hasn't confirmed it yet. Follow-through
still looks again later. It then says only what's new: that the device caught up, or nothing at all.

A thermostat often reports a new temperature later than that (6 seconds, live 29 Dec), which isn't a fault. When
follow-through is watching it, the reply says it was asked and that you'll be told if it doesn't change: one line, and
no second announcement when it works. One known to report late isn't waited for at all.

No AI and no switch: it's a reliability fix.
"""

from __future__ import annotations

import asyncio
from collections.abc import Container
from dataclasses import dataclass
import re
import time
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback

from .followthrough import DOMAINS, expected, set_but_off, worked

WINDOW = 3.0  # seconds after a call that a device has to report the change
MAX_TARGETS = 6  # a whole-house command is too broad to judge sensibly
# A speaker or vacuum that's "idle" after being turned on is on; follow-through's rules can't tell, so they're left out.
VERIFY_DOMAINS = DOMAINS - {"media_player", "vacuum"}
# Still on its way (a garage door takes a while to open): not a failure, and follow-through looks again later.
_MOVING = {"open": "opening", "closed": "closing", "locked": "locking", "unlocked": "unlocking"}

# What the reply says instead of a claim the device hasn't backed up. English templates; the house's language comes
# from frontend/i18n/house/<language>.json (phrases.py).
ASKED_ON = "I asked the {a} to turn on, but it hasn't confirmed it yet."
ASKED_OFF = "I asked the {a} to turn off, but it hasn't confirmed it yet."
ASKED_TEMPERATURE = "I asked the {a} for {b} degrees, but it hasn't changed yet."
# Said only when follow-through is watching the thermostat, because it makes a promise (hand_over).
SENT_TEMPERATURE = "I've asked the {a} for {b} degrees. I'll tell you if it doesn't change."
# 21 Dec: the setpoint took, but the thermostat is switched off. Said now, not 30 seconds after "I've turned it up".
SET_BUT_OFF = "The {a} is set to {b} degrees, but it's switched off, so it won't heat until it's turned on."
ASKED_OPEN = "I asked the {a} to open, but it hasn't confirmed it yet."
ASKED_CLOSE = "I asked the {a} to close, but it hasn't confirmed it yet."
ASKED_LOCK = "I asked the {a} to lock, but it hasn't confirmed it yet."
ASKED_UNLOCK = "I asked the {a} to unlock, but it hasn't confirmed it yet."
ASKED_MODE = "I asked the {a} to switch to {b}, but it hasn't confirmed it yet."
ASKED_OTHER = "I asked the {a}, but it hasn't confirmed it yet."
OFFLINE = "The {a} looks offline, so that didn't happen."
CAUGHT_UP = "The {a} has caught up and done it now."
TEMPLATES = (ASKED_ON, ASKED_OFF, ASKED_TEMPERATURE, ASKED_OPEN, ASKED_CLOSE, ASKED_LOCK, ASKED_UNLOCK, ASKED_MODE,
             ASKED_OTHER, OFFLINE, CAUGHT_UP, SENT_TEMPERATURE)

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


@dataclass
class Call:
    entity_id: str
    want: tuple[str, Any]
    at: float  # loop time the call was seen
    context_id: str | None = None


def targets(hass: HomeAssistant, domain: str, service: str, data: dict[str, Any]) -> list[str]:
    """The devices a service call is aimed at, as Home Assistant itself resolves them (areas and devices included)."""
    try:
        try:
            from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
        except ImportError:  # Home Assistant before the target helpers moved
            from homeassistant.helpers.service import async_extract_referenced_entity_ids

            selected = async_extract_referenced_entity_ids(hass, ServiceCall(hass, domain, service, data))
        else:
            selected = async_extract_referenced_entity_ids(hass, TargetSelection(data))
        found = {*selected.referenced, *selected.indirectly_referenced}
    except Exception:  # noqa: BLE001 - an unusual target shape: judge only plainly named devices
        raw = data.get("entity_id")
        found = {raw} if isinstance(raw, str) else {e for e in raw or () if isinstance(e, str)}
    return sorted(e for e in found if e.startswith(f"{domain}."))


@callback
def record(hass: HomeAssistant, event: Event, calls: list[Call], loop_time: float | None = None) -> None:
    """Note one device call from this turn, if it's one whose result can be judged. The newest call to a device
    is the one that counts ("20 degrees… actually make it 21")."""
    domain, service = event.data.get("domain"), event.data.get("service")
    if domain not in VERIFY_DOMAINS:
        return
    data = dict(event.data.get("service_data") or {})
    want = expected(domain, service, data)
    if want is None:
        return
    found = targets(hass, domain, service, data)
    if not found or len(found) > MAX_TARGETS:
        return
    now = time.monotonic() if loop_time is None else loop_time
    for entity_id in found:
        calls[:] = [c for c in calls if c.entity_id != entity_id]
        calls.append(Call(entity_id, want, now, event.context.id))


def _judge(hass: HomeAssistant, call: Call) -> dict[str, Any]:
    state = hass.states.get(call.entity_id)
    kind, value = call.want
    moving = state is not None and kind == "state" and _MOVING.get(value) == state.state
    idle = set_but_off(state, call.want)
    status = True if moving or idle else worked(state, call.want)
    return {"entity_id": call.entity_id, "want": call.want, "context_id": call.context_id, "status": status, "idle": idle,
            "offline": state is None or state.state in ("unavailable", "unknown"),
            "name": state.name if state is not None and isinstance(state.name, str) else call.entity_id}


async def async_settle(hass: HomeAssistant, calls: list[Call], *, window: float = WINDOW,
                       slow: Container[str] = ()) -> list[dict[str, Any]]:
    """Wait (event-driven, never longer than ``window`` after the last call) until every device has got where it
    was asked to go, then say how each one ended up: status True (it did), False (it didn't yet) or None (can't tell).
    Devices in *slow* are known to report a temperature later than that, so there's no point holding up the reply."""
    if not calls:
        return []
    deadline = max(c.at for c in calls) + window
    wanted = {c.entity_id for c in calls}
    changed = asyncio.Event()

    @callback
    def _changed(event: Event) -> None:
        if event.data.get("entity_id") in wanted:
            changed.set()

    unsub = hass.bus.async_listen(EVENT_STATE_CHANGED, _changed)
    try:
        while True:
            outcomes = [_judge(hass, c) for c in calls]
            if not any(o["status"] is False and not o["offline"] and not (
                    o["want"][0] == "temperature" and o["entity_id"] in slow) for o in outcomes):
                return outcomes
            left = deadline - time.monotonic()
            if left <= 0:
                return outcomes
            changed.clear()
            try:
                async with asyncio.timeout(left):
                    await changed.wait()
            except TimeoutError:
                return [_judge(hass, c) for c in calls]
    finally:
        unsub()


def failures(outcomes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [o for o in outcomes if o["status"] is False]


def idle(outcomes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Devices whose setpoint took but that are switched off: nothing is heating, whatever "turned it up" says."""
    return [o for o in outcomes if o.get("idle")]


def hand_over(followthrough: Any, outcomes: list[dict[str, Any]]) -> None:
    """Agree with follow-through who says what about each device that hasn't done it yet. A thermostat it's watching is
    left to it: silent if it works, said if it doesn't. For anything else the reply says so now, and it's told that."""
    if followthrough is None:
        return
    for outcome in failures(outcomes) + idle(outcomes):
        if (job := outcome.get("context_id")) is None:
            continue  # no proof this outcome belongs to the pending voice request
        if (outcome["want"][0] == "temperature" and not outcome["offline"] and not outcome.get("idle")
                and followthrough.watching(outcome["entity_id"], job, outcome["want"])):
            outcome["watched"] = True
        else:
            followthrough.told(outcome["entity_id"], job, outcome["want"])


def _name(name: str) -> str:
    """'Heating' -> 'heating'; a name that's someone's ("Sam's lamp") keeps its capitals; a leading 'the' goes."""
    name = " ".join(name.split())
    if name.lower().startswith("the "):
        name = name[4:]
    return name if re.search(r"'s\b|’s\b", name) else name.lower()


def honest_line(outcome: dict[str, Any], language: str | None = None) -> str:
    """One plain sentence about a device that hasn't done what it was asked yet, in the house's language."""
    from . import phrases

    name = _name(outcome["name"])
    kind, value = outcome["want"]
    if outcome["offline"]:
        template, args = OFFLINE, {"a": name}
    elif outcome.get("idle") and outcome["want"][1] is not None:
        template, args = SET_BUT_OFF, {"a": name, "b": f"{outcome['want'][1]:g}"}
    elif kind == "temperature" and value is not None:
        template, args = SENT_TEMPERATURE if outcome.get("watched") else ASKED_TEMPERATURE, {"a": name, "b": f"{value:g}"}
    elif kind == "on":
        template, args = ASKED_ON, {"a": name}
    elif kind == "off":
        template, args = ASKED_OFF, {"a": name}
    elif kind == "state" and value == "open":
        template, args = ASKED_OPEN, {"a": name}
    elif kind == "state" and value == "closed":
        template, args = ASKED_CLOSE, {"a": name}
    elif kind == "state" and value == "locked":
        template, args = ASKED_LOCK, {"a": name}
    elif kind == "state" and value == "unlocked":
        template, args = ASKED_UNLOCK, {"a": name}
    elif kind == "state" and value:
        template, args = ASKED_MODE, {"a": name, "b": str(value).replace("_", " ")}
    else:
        template, args = ASKED_OTHER, {"a": name}
    return phrases.label(template, language).format(**args)


def _mentions(sentence: str, name: str) -> bool:
    words = {w.casefold() for w in _WORD.findall(sentence)}
    named = [w.casefold() for w in _WORD.findall(_name(name))]
    return bool(named) and all(w in words for w in named)


def honest_reply(text: str, outcomes: list[dict[str, Any]], language: str | None = None) -> str | None:
    """The reply with each claim a device hasn't backed up taken out and replaced by what's true; None when the
    reply can stay as it is."""
    from .reliability import explicit_completion
    from .security_offers import sentences

    failed = failures(outcomes) + idle(outcomes)
    if not failed:
        return None
    parts = sentences(text)
    single = len(outcomes) == 1
    kept = []
    for part in parts:
        if explicit_completion(part) and (single or any(_mentions(part, o["name"]) for o in failed)
                                          or not any(_mentions(part, o["name"]) for o in outcomes)):
            continue  # "Done, I've set the heating to 21." when it's still at 19
        if _NOW.search(part) and any(_mentions(part, o["name"]) for o in failed):
            continue  # "The heating's now at 21 degrees."
        kept.append(part)
    lines = [honest_line(o, language) for o in failed]
    return " ".join([*lines, *kept]).strip()


_NOW = re.compile(r"\b(?:is|are|['’]s|['’]re) (?:now\b|(?:now )?set to\b)|\bnow (?:on|off|open|closed|at|set)\b", re.I)
