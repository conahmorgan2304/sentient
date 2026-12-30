"""A narrow negative check on generic historical tool receipts.

An exact named household question can rule out evidence explicitly about a
different device or full calendar day. Unknown, approximate and mixed scopes
stay with the normal historical, camera and numerical reply checks. This
does not prove that provider prose is supported, and grants no permissions.
"""
from dataclasses import dataclass
from datetime import date, datetime
import re

from homeassistant.helpers import area_registry, entity_registry, floor_registry
from homeassistant.util import dt as dt_util

from .entity_names import text_aliases
from .voice_locale import clean

# Only plain requests about one named device over an explicitly stated day.
# The typed household question parser covers precise count/state/duration queries.
_NAMED_DAY = re.compile(
    r"(?:what was (?P<doing>[\w' ]{1,64}?) doing|"
    r"(?:tell me about|give me a rundown on|what happened (?:with|to)) (?P<name>[\w' ]{1,64}?))"
    r" (?P<day>today|yesterday)"
)
_MULTIPLE = re.compile(r"\b(?:and|or|then|it|them|everything|all)\b")
_ENTITY_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")


@dataclass(frozen=True, slots=True)
class NamedDay:
    entity_id: str
    day: str
    local_date: date


def _label(value):
    return clean(value).removeprefix("the ").strip() if isinstance(value, str) else ""


def _exact_entity(hass, label):
    """Resolve names or aliases exactly; never choose between collisions."""
    if not (name := _label(label)):
        return None
    # A room or floor can contain several devices. Don't pick an eponymous
    # entity, even if it happens to be the only currently reporting one.
    if any(name == _label(alias)
           for item in (*area_registry.async_get(hass).async_list_areas(),
                        *floor_registry.async_get(hass).async_list_floors())
           for alias in (item.name, *item.aliases)):
        return None
    registry = entity_registry.async_get(hass)
    states = {state.entity_id: state for state in hass.states.async_all()}
    matches = set()
    for entity_id in states.keys() | registry.entities.keys():
        entry, state = registry.async_get(entity_id), states.get(entity_id)
        labels = (entity_id, entity_id.partition(".")[2], getattr(state, "name", None),
                  getattr(entry, "name", None), getattr(entry, "original_name", None),
                  *text_aliases(hass, entry))
        if any(name == _label(value) for value in labels):
            matches.add(entity_id)
    return next(iter(matches)) if len(matches) == 1 else None


def requested(hass, text: str, now: datetime) -> NamedDay | None:
    """Only one exact existing switchable/contact device and a named calendar day."""
    from .household_facts import CONTACTS, SWITCHED, requested as typed_request

    q = typed_request(text)
    if q is not None and q.kind in ("count", "last", "did", "long") and q.window in ("today", "yesterday"):
        name, day = q.subject, q.window
    elif (m := _NAMED_DAY.fullmatch(clean(text))) is not None:
        name, day = m["doing"] or m["name"], m["day"]
    else:
        return None
    if _MULTIPLE.search(name):
        return None
    # Explicitly named devices only; no fuzzy area or default-room fall-back.
    entity_id = _exact_entity(hass, name)
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or not (state.domain in SWITCHED or (
            state.domain == "binary_sensor" and state.attributes.get("device_class") in CONTACTS)):
        return None
    if any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group")):
        return None
    return NamedDay(entity_id, day, dt_util.as_local(now).date())


def mismatched(hass, scope: NamedDay | None, payload: dict, now: datetime) -> bool:
    """Reject only explicit contradictions of the exact request, not missing details."""
    if scope is None:
        return False
    # A named result may carry the actual ID or just its display name. A
    # different name is not proof when aliases, unavailable entities or
    # stale labels might explain it: reject only a unique different match.
    entity = payload.get("entity_id")
    if not isinstance(entity, str) or _ENTITY_ID.fullmatch(entity) is None:
        entity = _exact_entity(hass, payload.get("device"))
    registry = entity_registry.async_get(hass)

    def known_other(entity_id):
        # An old ID no longer in the entity registry/state machine might
        # predate a rename. That doesn't prove a different current device.
        return (entity_id != scope.entity_id and
                (hass.states.get(entity_id) is not None or registry.async_get(entity_id) is not None))

    if entity and known_other(entity):
        return True
    # Generic ledger output returns a bounded list of actual entity IDs.
    # A result containing only other devices' changes cannot establish what
    # happened to this one. Mixed or unnamed rows are not conclusive here.
    rows = payload.get("changes")
    if isinstance(rows, list) and rows and all(
            isinstance(row, dict) and isinstance(row.get("entity_id"), str)
            and _ENTITY_ID.fullmatch(row["entity_id"]) and known_other(row["entity_id"])
            for row in rows):
        return True
    # Reuse the fact checker's exact local-calendar interpretation, including
    # its DST and midnight handling. A rolling or partially overlapping span
    # is not a definite mismatch. Don't compare relative words across a new day.
    if (dt_util.as_local(now).date() == scope.local_date
            and isinstance(payload.get("from"), str) and isinstance(payload.get("to"), str)):
        from .fact_check import _day_window

        received = _day_window((payload["from"], payload["to"]), now)
        if received and received != scope.day:
            return True
    return False
