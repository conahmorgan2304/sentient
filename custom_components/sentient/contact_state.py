"""Exact open/shut and bolt queries: one authorised source, never infer the other."""
from __future__ import annotations

from datetime import timedelta

from homeassistant.helpers import device_registry, entity_registry
from homeassistant.util import dt as dt_util

from .door_history import WRAPPERS
from .entity_names import text_aliases
from .evidence import CURRENT_REPORT_MAX_AGE, EVENT_CONTACT_CLASSES, current_report, sensitive_reading
from .presence import area_of
from .room_heating_history import _private_area
from .voice_locale import clean

APERTURE = EVENT_CONTACT_CLASSES
BOLT = {"locked", "unlocked"}
# Compatibility for the generic freshness callers; event contacts use current_report.
MAX_CURRENT_AGE = CURRENT_REPORT_MAX_AGE
UNVERIFIED = "I can't verify that opening or lock state."


def _label(value):
    return clean(value).removeprefix("the ") if isinstance(value, str) else ""


def _kind(entity, entry, state):
    domain = entity.split(".", 1)[0]
    if domain == "lock":
        return "bolt"
    if domain == "cover":
        return "opening"
    if domain != "binary_sensor":
        return None
    classes = {getattr(entry, "device_class", None), getattr(entry, "original_device_class", None),
               state.attributes.get("device_class") if state else None}
    if "lock" in classes and classes & APERTURE:
        return "uncertain"  # a contact override is not proof of a real bolt
    if "lock" in classes:
        return "bolt"
    if classes & APERTURE:
        return "opening"
    return "uncertain" if state is None or not any(classes) else None


def _matches(hass, name):
    registry = entity_registry.async_get(hass)
    entities = {entry.entity_id for entry in registry.entities.values() if entry.domain in ("lock", "cover", "binary_sensor")}
    entities.update(state.entity_id for state in hass.states.async_all(("lock", "cover", "binary_sensor")))
    found = []
    for entity in entities:
        entry, state = registry.async_get(entity), hass.states.get(entity)
        kind = _kind(entity, entry, state)
        if kind is None:
            continue
        labels = (entity.split(".", 1)[1], getattr(entry, "name", None), getattr(entry, "original_name", None),
                  state.name if state else None, *text_aliases(hass, entry))
        if name in {_label(label) for label in labels}:
            found.append((entity, entry, state, kind))
    return found


def _report(hass, rt, item, readable, *, allow_private_contact=False):
    """Only authorised usable reported state. Not a physical verification."""
    from .llm_api import _exposed

    entity, entry, state, kind = item
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    labels = (entity, getattr(state, "name", None), getattr(entry, "name", None),
              getattr(entry, "original_name", None), getattr(device, "name", None),
              getattr(device, "name_by_user", None), *text_aliases(hass, entry))
    private = _private_area(rt, area_of(hass, entity)) or bool(device and _private_area(rt, device.area_id))
    # A room profile protects personal/history context, not a current,
    # voice-exposed opening contact asked for from an authorised origin.
    # Keep private bolts, covers, other sensors and untrusted origins blocked.
    can_share_private = (allow_private_contact and kind == "opening" and state is not None
                         and state.domain == "binary_sensor" and state.attributes.get("device_class") in APERTURE)
    if (state is None or kind == "uncertain" or not readable(entity) or not _exposed(hass, entity)
            or entry is not None and (entry.disabled_by or entry.hidden_by or entry.platform in WRAPPERS)
            or private and not can_share_private
            or any(sensitive_reading(_label(label)) for label in labels)
            or any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group", "restored", "assumed_state"))):
        return None
    age = dt_util.utcnow() - state.last_reported
    if age < timedelta(0):
        return None
    if state.domain == "lock":
        value = state.state if state.state in BOLT else None
    elif state.domain == "cover":
        value = state.state if state.state in {"open", "closed"} else None
    elif kind == "bolt" and state.attributes.get("device_class") == "lock":
        value = {"on": "unlocked", "off": "locked"}.get(state.state)
    elif kind == "opening" and state.attributes.get("device_class") in APERTURE:
        value = {"on": "open", "off": "closed"}.get(state.state)
    else:
        value = None
    return (state, value, age) if value is not None else None


def answer(hass, rt, name, want, readable, language=None, *, allow_private_contact=False, either=False):
    """A known but unverified source returns a local refusal, not AI fallback."""
    found = _matches(hass, _label(name))
    if not found:
        return None
    if any(item[3] == "uncertain" for item in found):
        return UNVERIFIED
    wanted = "bolt" if want in BOLT else "opening"
    direct = [item for item in found if item[3] == wanted]
    opposite = [item for item in found if item[3] != wanted]
    if len(direct) > 1 or not direct and len(opposite) > 1:
        return UNVERIFIED
    if direct and (report := _report(hass, rt, direct[0], readable, allow_private_contact=allow_private_contact)):
        state, value, age = report
        if not current_report(state, dt_util.utcnow()):
            return f"The {state.name} last reported {value}. I can't confirm its current state."
        from .phrases import label
        yes = ("closed" if want == "shut" else want) == value
        if language and language.lower().split("-")[0] != "en":
            return f"{label('Yes' if yes else 'No', language)}. {state.name}: {label(value, language)}."
        if either:
            return f"The {state.name} is {value}."
        return f"{'Yes' if yes else 'No'}, the {state.name} is {value}."
    # A contact cannot establish whether a bolt is locked; a bolt cannot
    # establish whether the aperture is shut. If a unique other source may
    # be read, explicitly separate its report from the unanswered question.
    if len(opposite) == 1 and (report := _report(hass, rt, opposite[0], readable, allow_private_contact=allow_private_contact)):
        state, value, _ = report
        question = f"whether it's {want}" if wanted == "bolt" else "whether it's open or shut"
        return f"I can't tell {question}. The {state.name} last reported {value}."
    return UNVERIFIED
