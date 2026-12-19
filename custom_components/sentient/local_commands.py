"""Simple device commands done on the spot, with no AI call.

On 18 Dec the voice took a median of 1.7 seconds to answer, and only 3% of answers were instant. A plain
"turn off the kitchen light" went to the AI like everything else, cost a model call and waited for it.

Now a command that names one device by its exact name (or one of its Home Assistant aliases) and asks for on or off
is done by Sentient itself. It finds the one exposed device with that name, then runs the same checks guarded voice
control uses: exposed to Assist, not on the never-touch list, allowed for this person, not labelled "ask first" and
not something that always needs confirming (a switch being turned on, for example). It sends the command once, waits
for the device to report back (``verify.async_settle``) and says what really happened. Follow-through still looks
again later if the device is slow.

Anything less plain goes to the AI exactly as before: a room or area, several devices, a brightness or colour, a time
("in five minutes"), a device that isn't on or off now, or a name more than one device shares.

There's a switch in Settings (on by default). Nothing is stored apart from the usual timeline line.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from homeassistant.core import Context, HomeAssistant

from . import verify
from .followthrough import expected
from .voice_actions import _power_target, power_request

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
TEMPLATES = (ON, OFF, ALREADY_ON, ALREADY_OFF)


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
