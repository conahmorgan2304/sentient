"""Ask first, by label: a Home Assistant label on a device's entity makes Sentient ask "shall I?" before acting on it.

Optional (Settings → Voice: "Ask first for labelled devices", off by default). The label's name is a setting too
(default "Sentient: ask first"); add it to any entity in Home Assistant (Settings → Areas, labels & zones → Labels).
With it on:
* the voice is told to ask first before changing those devices, as with the "ask first" kinds;
* guarded control always asks for them;
* what the house does by itself (routines it took over, warming the heating) asks first for them, as at the "ask"
  trust level, and does nothing if nobody answers;
* a labelled device the AI switches on or turns up that nobody asked for is put straight back, and the reply says so.
Off: the label means nothing to Sentient. Nothing is stored.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

CONF_ASK_FIRST_LABEL_ON = "ask_first_by_label"
CONF_ASK_FIRST_LABEL = "ask_first_label"
DEFAULT_ASK_FIRST_LABEL = "Sentient: ask first"


def labelled(hass: HomeAssistant, options: dict[str, Any]) -> set[str]:
    """Entities carrying the ask-first label (empty when the setting is off or the label doesn't exist)."""
    if not options.get(CONF_ASK_FIRST_LABEL_ON):
        return set()
    from homeassistant.helpers import entity_registry as er, label_registry as lr

    name = str(options.get(CONF_ASK_FIRST_LABEL) or DEFAULT_ASK_FIRST_LABEL).strip()
    label = lr.async_get(hass).async_get_label_by_name(name) if name else None
    if label is None:
        return set()
    return {e.entity_id for e in er.async_entries_for_label(er.async_get(hass), label.label_id)}


def asks_first(hass: HomeAssistant, options: dict[str, Any], entity_id: str) -> bool:
    return entity_id in labelled(hass, options)


# ----- holding the voice to it ------------------------------------------------------------------------------
# 21 Dec, live: "turn the heating up" ended with the AI changing the labelled heater in the same room as well. The
# prompt had told it to ask first and it didn't. Home Assistant's own device tools can't be stopped from here, so what
# the AI switches on or turns up without being asked is put straight back, and the reply says so. Only on or up:
# putting back something that was switched off would switch a heater on again, which nobody asked for either.
LEFT_ALONE = "I've left the {a} as it was, because it's set to ask first. Ask for it by name if you want it changed."
COULDNT_PUT_BACK = "I changed the {a} without asking first and couldn't put it back. Please check it."
TEMPLATES = (LEFT_ALONE, COULDNT_PUT_BACK)
_SWITCHED = {"light", "switch", "fan", "input_boolean", "humidifier", "siren"}
_ALL = re.compile(r"\b(?:all(?! (?:the way|day|night|right|week)\b)|every|everything|everywhere|both)\b", re.I)
_NOT = r"(?:\bnot\b|n['’]t\b|\bwithout\b|\bexcept\b|\bapart from\b|\bleave\b|\bnever\b)[^.,;!?]{0,40}"


def _number(value: Any) -> float | None:
    from .numeric import finite_float

    return finite_float(value)


def note_change(hass: HomeAssistant, options: dict[str, Any], event: Any, held: dict[str, dict[str, Any]],
                also: Any = ()) -> None:
    """Before a device call from this turn runs: keep how each labelled device it switches on or turns up is now, and
    each in *also* (devices a correction rules out, lessons.py)."""
    domain, service = event.data.get("domain"), event.data.get("service")
    if domain not in _SWITCHED | {"climate", "homeassistant"}:
        return
    marked = labelled(hass, options) | set(also)
    if not marked:
        return
    from .verify import targets

    data = dict(event.data.get("service_data") or {})
    if domain == "homeassistant":
        raw = data.get("entity_id")
        found = [raw] if isinstance(raw, str) else list(raw or ())
    else:
        found = targets(hass, domain, service, data)
    for entity_id in found:
        state = hass.states.get(entity_id)
        if entity_id not in marked or state is None or state.state in ("unavailable", "unknown"):
            continue
        change = held.get(entity_id, {"state": state, "power": False, "temperature": None})
        before = change["state"]
        change.setdefault("contexts", set()).add(event.context.id)
        if service in ("turn_on", "toggle") and before.state == "off":
            change["power"] = True
        if entity_id.startswith("climate."):
            mode, asked = data.get("hvac_mode"), _number(data.get("temperature"))
            if before.state == "off" and mode not in (None, "off"):
                change["power"] = True
            was = _number(before.attributes.get("temperature"))
            if service == "set_temperature" and asked is not None and was is not None and asked > was:
                change["temperature"] = was
        if change["power"] or change["temperature"] is not None:
            held[entity_id] = change


def named(hass: HomeAssistant, entity_id: str, text: str) -> bool:
    """Whether these words name the device (by its name or an alias), and not to leave it out."""
    from homeassistant.helpers import entity_registry as er

    from .guard import _named, _words
    from .entity_names import text_aliases

    if _ALL.search(text or ""):
        return True  # "all the heaters": it was asked for, with the rest
    state = hass.states.get(entity_id)
    names = [state.name if state is not None else "", *text_aliases(hass, er.async_get(hass).async_get(entity_id))]
    said = _words(text)
    for name in names:
        if isinstance(name, str) and _named(name, said):
            return re.search(_NOT + r"\W+".join(map(re.escape, _words(name))), (text or "").lower()) is None
    return False


async def async_put_back(hass: HomeAssistant, held: dict[str, dict[str, Any]], *,
                         why: str = "put back: it's set to ask first") -> list[tuple[str, str, bool]]:
    """Put each device back once: (entity id, name, whether it reports being back)."""
    from . import verify
    from .own import own_context
    from .never import blocked

    calls, names, expected = [], {}, {}
    for entity_id, change in held.items():
        before = change["state"]
        names[entity_id] = before.name if isinstance(before.name, str) else entity_id
        todo = []
        if change["temperature"] is not None:
            todo.append(("climate", "set_temperature", {"temperature": change["temperature"]},
                         ("temperature", change["temperature"])))
        if change["power"]:
            if entity_id.startswith("climate."):
                todo.append(("climate", "set_hvac_mode", {"hvac_mode": "off"}, ("state", "off")))
            else:
                todo.append((entity_id.split(".", 1)[0], "turn_off", {}, ("off", None)))
        expected[entity_id] = len(todo)
        contexts = set(change.get("contexts", ()))
        for domain, service, data, want in todo:
            current = hass.states.get(entity_id)
            # A person or another automation may have taken over, including
            # between restoring the setpoint and switching a thermostat off.
            if (blocked(hass, entity_id) or current is None or current.state in ("unknown", "unavailable")
                    or (current.context.id not in contexts and current.context.parent_id not in contexts)):
                break
            context = own_context(hass, why)
            contexts.add(context.id)
            try:
                async with asyncio.timeout(10):
                    await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True,
                                                   context=context)
            except Exception:  # noqa: BLE001 - what the device reports decides what's said
                _LOGGER.debug("Couldn't put %s back", entity_id, exc_info=True)
            calls.append(verify.Call(entity_id, want, time.monotonic()))
    for outcome in await verify.async_settle(hass, calls):
        if outcome["status"] is True:
            expected[outcome["entity_id"]] -= 1
    return [(entity_id, name, expected[entity_id] == 0) for entity_id, name in names.items()]
