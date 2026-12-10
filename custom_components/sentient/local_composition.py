"""One named light off and one current contact check in the same guarded Assist turn."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging
import re

from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry
from homeassistant.util import dt as dt_util

from .instant import STATE
from .llm_api import _entity_read_permission, _exposed
from .request_evidence import privacy_stamp, remember
from .voice_actions import power_request

_LOGGER = logging.getLogger(__name__)
_CONTACTS = {"door", "garage_door", "opening"}
_WRAPPERS = {"group", "template", "universal", "switch_as_x"}
_LIGHT_CONNECTION = {"hue": device_registry.CONNECTION_NETWORK_MAC,
                     "zha": device_registry.CONNECTION_ZIGBEE}
_MAX_REPORT_AGE = timedelta(minutes=5)
_JOIN = re.compile(r",? and (?:then )?", re.I)
_READ = re.compile(r"(?:tell me|check) (?:if|whether) (.+) is (.+)", re.I)
_NOT_READY = "I couldn't verify both devices and permissions, so I didn't send the light request."


def parse(text: str) -> tuple[str, str] | None:
    """Only an immediate English off command followed by one open/closed question."""
    parts = _JOIN.split(" ".join(text.split()), maxsplit=2)
    if len(parts) != 2 or not parts[0].casefold().startswith(("turn ", "switch ")):
        return None
    power = power_request(parts[0])
    second = parts[1]
    if match := _READ.fullmatch(second):
        second = f"is {match[1]} {match[2]}"
    reading = STATE.fullmatch(second)
    if (power is None or power["power"] != "off" or reading is None
            or reading["want"].casefold() not in ("open", "closed", "shut")):
        return None
    light = (power["article"] or "") + power["target"]
    return light, reading["name"]


def _names(value: str) -> set[str]:
    name = " ".join(value.casefold().split())
    return {name, name.removeprefix("the ")}


def _individual(state, entry) -> bool:
    # The local action is for a registered device, with no aggregate or wrapper routing.
    return bool(entry and entry.device_id and entry.platform not in _WRAPPERS
                and not any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group", "is_hue_group")))


@dataclass(frozen=True, slots=True)
class Composition:
    names: tuple[str, str]
    light: str
    contact: str
    light_device: str
    contact_device: str


def _resolve(hass, names: tuple[str, str]) -> Composition | None:
    """Require exact, unique names before considering exposure or account permissions."""
    light_names, contact_names = map(_names, names)
    wanted = light_names | contact_names
    areas = area_registry.async_get(hass).async_list_areas()
    floors = floor_registry.async_get(hass).async_list_floors()
    if any(wanted & _names(name) for item in (*areas, *floors) for name in (item.name, *item.aliases)):
        return None
    registry = entity_registry.async_get(hass)
    device_aliases = getattr(entity_registry, "async_get_entity_aliases", None)
    lights, contacts = [], []
    for state in hass.states.async_all():
        entry = registry.async_get(state.entity_id)
        aliases = (device_aliases(hass, entry) if device_aliases else entry.aliases) if entry else ()
        candidates = {value for name in (state.name, *aliases) for value in _names(name)}
        if light_names & candidates:
            lights.append((state, entry))
        if contact_names & candidates:
            contacts.append((state, entry))
        if len(lights) > 1 or len(contacts) > 1:
            return None
    if not lights or not contacts:
        return None
    (light, light_entry), (contact, contact_entry) = lights[0], contacts[0]
    if (light.domain != "light" or not _individual(light, light_entry)
            or not _physical_light(hass, light_entry)
            or contact.domain != "binary_sensor" or not _individual(contact, contact_entry)
            or contact.attributes.get("device_class") not in _CONTACTS):
        return None
    return Composition(names, light.entity_id, contact.entity_id, light_entry.device_id, contact_entry.device_id)


def _physical_light(hass, entry) -> bool:
    # Hue registers rooms and zones as services. ZHA groups share the coordinator's
    # device record, while individual lights point to the coordinator as their parent.
    connection = _LIGHT_CONNECTION.get(entry.platform)
    device = device_registry.async_get(hass).async_get(entry.device_id)
    return bool(connection and device and device.entry_type != device_registry.DeviceEntryType.SERVICE
                and (entry.platform != "zha" or device.via_device_id)
                and any(kind == connection for kind, _ in device.connections))


def _contact_reply(state) -> tuple[str, str]:
    if state.state == "unavailable":
        return (f"{state.name} is unavailable in Home Assistant.",
                "The contact sensor was unavailable when I checked it.")
    if state.state not in ("on", "off"):
        return (f"Home Assistant reported an unknown state for {state.name}.",
                "Home Assistant did not give a usable contact state when I checked.")
    reported = getattr(state, "last_reported", None) or state.last_updated
    age = dt_util.utcnow() - reported
    if (state.attributes.get("restored") or state.attributes.get("assumed_state")
            or not timedelta(0) <= age <= _MAX_REPORT_AGE):
        return (f"I don't have a recent report for {state.name}, so I can't tell whether it's open now.",
                "I had no confirmed contact report from the last five minutes.")
    reading = "open" if state.state == "on" else "closed"
    seconds = round(age.total_seconds())
    when = "just now" if seconds == 0 else f"{seconds} {'second' if seconds == 1 else 'seconds'} ago"
    return (f"Home Assistant reported {state.name} {reading} {when}.",
            f"I read the contact sensor in Home Assistant during that request. Its report was {seconds} "
            f"{'second' if seconds == 1 else 'seconds'} old at the time.")


async def run(hass, rt, session, incoming, allowed, *, pending=None) -> tuple[str, bool] | None:
    """A local action goes through the normal guarded proposal and confirmation."""
    if pending is None:
        names = parse(incoming.text)
        if names is None or (plan := _resolve(hass, names)) is None:
            return None
        options, stamp = rt.options, privacy_stamp(rt)
    else:
        plan, options, stamp = pending

    def current() -> bool:
        return allowed() and rt.options is options and privacy_stamp(rt) == stamp

    def available(readable) -> bool:
        return (current() and all(readable(entity) and _exposed(hass, entity)
                                  for entity in (plan.light, plan.contact))
                and _resolve(hass, plan.names) == plan)

    readable = await _entity_read_permission(hass, incoming.context)
    if not available(readable):
        if pending is not None:
            session.pending = None
        return _NOT_READY, False

    contact = hass.states.get(plan.contact)
    light = hass.states.get(plan.light)
    action = {"entity_id": plan.light, "action": "turn_off"}

    def before_dispatch() -> bool:
        # Runs under the guarded control lock after its own validation.
        return available(readable)

    try:
        if pending is None:
            outcome = await rt.control.propose(session, [action], incoming.context, before_dispatch=before_dispatch)
        else:
            outcome = await rt.control.confirm(session, incoming.context, before_dispatch=before_dispatch)
    except Exception:  # noqa: BLE001 - a service can fail after acting; stay on the local reply path
        _LOGGER.debug("Couldn't verify the local light request", exc_info=True)
        outcome = None
    if outcome is not None and outcome.get("status") == "awaiting_confirmation":
        session.pending["local_composition"] = (plan, options, stamp)
        session.pending["read_entities"] = (plan.contact,)
        question = f"Shall I turn off {light.name} and check {contact.name}?"
        session.pending["question"] = session.question = question
        return question, True
    if pending is not None and outcome is not None and "error" in outcome:
        return "I couldn't proceed with that confirmation. Please make a fresh request.", False

    # Permissions and the live sensor report can change while the light reports back.
    try:
        readable = await _entity_read_permission(hass, incoming.context)
        disclose = current()
        light_visible = disclose and readable(plan.light) and _exposed(hass, plan.light)
        new_contact = hass.states.get(plan.contact)
        entry = entity_registry.async_get(hass).async_get(plan.contact)
        contact_visible = (disclose and readable(plan.contact) and _exposed(hass, plan.contact)
                           and new_contact is not None and _individual(new_contact, entry)
                           and entry.device_id == plan.contact_device
                           and new_contact.attributes.get("device_class") in _CONTACTS)
    except Exception:  # noqa: BLE001 - preserve a local response even if permission lookup fails after dispatch
        _LOGGER.debug("Couldn't recheck the local command permissions", exc_info=True)
        light_visible = contact_visible = False

    name = light.name if light_visible else "the light"
    row = next((r for r in (outcome or {}).get("actions", []) if r["entity_id"] == plan.light), {})
    if not light_visible:
        action_text = "I couldn't recheck the light result."
    elif outcome is None:
        action_text = f"I couldn't verify the request to turn {name} off."
    elif outcome.get("already_pending"):
        action_text = f"The earlier request to turn {name} off is still being checked."
    elif row.get("status") == "verified":
        action_text = f"Home Assistant reported {name} off."
    elif row.get("service_error"):
        action_text = f"I tried to turn {name} off, but couldn't verify the result."
    elif ((row.get("status") == "attempted" and row.get("dispatched", True)) or row.get("dispatched")):
        action_text = f"I sent the request to turn {name} off, but couldn't verify the result."
    else:
        action_text = f"I couldn't send the request to turn {name} off."

    if not contact_visible:
        return f"{action_text} I couldn't recheck the door state.", False
    door_text, proof = _contact_reply(new_contact)
    if light_visible:
        remember(rt, incoming.device_id, "local_composition", proof, (plan.light, plan.contact), stamp)
    return f"{action_text} {door_text}", False
