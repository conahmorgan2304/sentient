"""Exact, read-only lists of standalone lights and opening sensors in a registered room or floor.

A place is never the whole house by default. A private, inaccessible or unverified
reading prevents an unqualified count or universal assertion, without naming it.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re

from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry

from .const import CONF_OUTDOOR_AREAS
from .door_history import WRAPPERS
from .entity_names import text_aliases
from .evidence import current_report, sensitive_reading, visible_for_monitoring
from .presence import area_of
from .room_heating_history import _private_area
from .voice_locale import clean

_QUESTION = re.compile(
    r"(?P<mode>are any|are all|which|what|how many) (?:of )?(?:the )?"
    r"(?P<kind>lights|doors|windows)(?: are)?(?: still| currently)? "
    r"(?P<value>on|off|open|closed|shut)(?: right now| now| at the moment)? "
    r"(?:(?P<where>in|on) (?:the )?(?P<name>[\w' ]{1,48}?)|(?P<direction>upstairs|up stairs|downstairs|down stairs))"
    r"(?: right now| now| at the moment)?"
)
# Not a place: do not capture a second command, negation, pronoun or time request.
_UNSAFE = re.compile(
    r"\b(?:and|or|then|not|never|who|why|while|when|if|because|any|anyone|someone|everything|all|every|both|last|"
    r"there|here|this|that|it|tomorrow|today|yesterday|next|later|earlier|before|after|usually|average|forecast|"
    r"turn|switch|set|lock|unlock|close|open|shut|stop|start|play|show|tell|check)\b"
)
_MODES = {"are any": "any", "are all": "all", "which": "which", "what": "which", "how many": "many"}
_DIRECTIONS = {"upstairs", "up stairs", "downstairs", "down stairs"}
_DOORS = {"door", "garage_door"}
_WINDOWS = {"window"}
_CONTACTS = _DOORS | _WINDOWS | {"opening"}
_NUMBERS = "zero one two three four five six seven eight nine ten".split()


def requested(text: str) -> tuple[str, str, str, str, str] | None:
    """Return kind, requested state, mode, scope, preposition for one exact question."""
    match = _QUESTION.fullmatch(text)
    if match is None:
        return None
    kind = match["kind"][:-1]
    want = "closed" if match["value"] == "shut" else match["value"]
    if (kind == "light") != (want in ("on", "off")):
        return None
    scope = match["name"] or match["direction"]
    if _UNSAFE.search(scope) or len(scope.split()) > 6 or scope in {"house", "home", "room", "floor", "outside"}:
        return None
    return kind, want, _MODES[match["mode"]], scope, match["where"] or ""


_FOLLOW_PLACE = re.compile(
    r"(?:and what about|and how about|what about|how about|and) "
    r"(?P<place>(?:(?:in|on) )?(?:the )?[\w' ]{1,48}?)(?: right now| now| at the moment)?"
)


def follow_scope(text: str, prior) -> tuple[str, str] | None:
    """Retain only the read-only question category, then resolve the new place again."""
    match = _FOLLOW_PLACE.fullmatch(text)
    if match is None:
        return None
    place = match["place"]
    if place.removeprefix("the ") in ("other one", "other room", "same room"):
        return None
    if place not in _DIRECTIONS and not place.startswith(("in ", "on ")):
        place = "in " + place
    # Reuse the exact scope grammar and safety exclusions; the prior query
    # supplies only its kind and desired report state, not device identities.
    found = requested(f"which {prior.subject}s are {prior.change} {place}")
    return (found[3], found[4]) if found is not None else None


def _key(label) -> str:
    key = clean(label).removeprefix("the ") if isinstance(label, str) else ""
    # Only these exact positional synonyms are equivalent; registry collisions
    # must still be detected before choosing a floor.
    return key.replace(" ", "") if key in _DIRECTIONS else key


@dataclass(frozen=True, slots=True)
class Scope:
    areas: frozenset[str]
    label: str
    room: bool = False


def resolve(hass, rt, name: str, where: str = "") -> Scope | None:
    """Resolve all collisions first; no fuzzy floor-name matching or guessed level."""
    key = _key(name)
    areas = list(area_registry.async_get(hass).async_list_areas())
    floors = list(floor_registry.async_get(hass).async_list_floors())

    def matches(item):
        return key in {_key(label) for label in (item.name, *(item.aliases or ()))}

    rooms, levels = [a for a in areas if matches(a)], [f for f in floors if matches(f)]
    if len(rooms) + len(levels) > 1:
        return None
    if rooms:
        if where != "in":
            return None  # 'on' names a floor; bare positional words never name a room
        return Scope(frozenset({rooms[0].id}), f"in the {rooms[0].name.removeprefix('the ')}", room=True)
    if not levels:
        # Upstairs/downstairs are registered levels, never the lowest floor
        # that happens to have a sensor or an unverified guess about a layout.
        if key not in _DIRECTIONS or not floors or any(f.level is None for f in floors):
            return None
        levels = [f for f in floors if (f.level > 0 if key.startswith("up") else f.level == 0)]
        if not levels or len({f.level for f in levels}) != len(levels):
            return None
    ids = {f.floor_id for f in levels}
    outdoor = set(rt.options.get(CONF_OUTDOOR_AREAS) or [])
    chosen = frozenset(area.id for area in areas if area.floor_id in ids and area.id not in outdoor)
    label = key.replace(" ", "") if key in _DIRECTIONS else f"on the {levels[0].name.removeprefix('the ')}"
    return Scope(chosen, label)


def _number(n: int) -> str:
    return _NUMBERS[n] if n < len(_NUMBERS) else str(n)


def _subject(n: int, kind: str) -> str:
    return f"{_number(n)} {kind}{'' if n == 1 else 's'}"


def _names(names: list[str]) -> str:
    names = sorted(names, key=str.casefold)
    # Long floor-wide device lists are hard to hear. The count remains exact.
    if len(names) > 6:
        return ", ".join(names[:6]) + f" and {_number(len(names) - 6)} more"
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _contact_kind(classes, labels):
    """Generic opening contacts need explicit, unambiguous device wording."""
    if not classes & _CONTACTS:
        return None
    doors, windows = bool(classes & _DOORS), bool(classes & _WINDOWS)
    if classes - _CONTACTS or doors and windows:
        return "uncertain"
    if "opening" in classes:
        words = {word for label in labels if isinstance(label, str) for word in clean(label).split()}
        named_door, named_window = bool(words & {"door", "doors"}), bool(words & {"window", "windows"})
        if named_door and named_window or doors and named_window or windows and named_door:
            return "uncertain"
        doors |= named_door
        windows |= named_window
    return "door" if doors else "window" if windows else "uncertain"


def _converted_light_source(hass, rt, registry, devices, entry):
    """A Switch as X light is the shared light, not another raw-switch reading.

    HA records the specific source in integration-owned entity options. Do
    not infer the link from names or read the source's state. Missing linkage
    is unverified scope, not a second independent light.
    """
    options = entry.options.get("switch_as_x")
    source = options.get("entity_id") if isinstance(options, Mapping) else None
    if not isinstance(source, str):
        return None
    source = entity_registry.async_resolve_entity_id(registry, source)
    original = registry.async_get(source) if source else None
    if (original is None or original.domain != "switch" or original.disabled_by
            or original.entity_category or original.platform in WRAPPERS):
        return None
    device = devices.async_get(original.device_id) if original.device_id else None
    if (_private_area(rt, area_of(hass, source)) or device and _private_area(rt, device.area_id)
            or any(sensitive_reading(clean(label)) for label in
                   (source, original.name, original.original_name, getattr(device, "name", None),
                    getattr(device, "name_by_user", None), *text_aliases(hass, original))
                   if isinstance(label, str))):
        return None
    return source


def answer(hass, rt, q, readable, now) -> str:
    place = resolve(hass, rt, q.scope, q.preposition)
    if place is None:
        return "I can't identify that room or floor unambiguously. Please name one room or floor explicitly."
    # The caller already checked origin privacy, authentication/registered
    # speaker, and current entity read permission. Current exposed opening
    # contacts may be read in a target private room (not its history).
    contact_query = q.subject in ("door", "window")
    if not contact_query and place.room and any(_private_area(rt, a) for a in place.areas):
        return "I can't share readings for that room."
    incomplete = False  # only an actual in-scope source can leave a coverage gap
    unshared_lights = False
    registry, devices = entity_registry.async_get(hass), device_registry.async_get(hass)
    from .llm_api import _exposed

    wanted_classes = _WINDOWS if q.subject == "window" else _DOORS if q.subject == "door" else None
    domain = "light" if wanted_classes is None else "binary_sensor"
    on, off = [], []
    converted = {}  # one recorded state per physical switch, never two light counts
    for entry in registry.entities.values():
        if entry.domain != domain or area_of(hass, entry.entity_id) not in place.areas:
            continue
        state = hass.states.get(entry.entity_id)
        attrs = state.attributes if state is not None else {}
        is_conversion = not contact_query and entry.platform == "switch_as_x"
        if (entry.platform in WRAPPERS and not is_conversion or entry.entity_category
                or any(attrs.get(key) for key in ("entity_id", "group_members", "is_group"))):
            continue  # wrappers/diagnostics may duplicate real devices
        classes = {entry.device_class, entry.original_device_class, attrs.get("device_class")} - {None}
        entity = entry.entity_id
        # A light that is not shared with Assist isn't part of a voice light
        # inventory (e.g. speaker rings and tablet display backlights).
        # Keep inaccessible opening contacts as incomplete perimeter coverage.
        exposed = _exposed(hass, entity)
        if not contact_query and not exposed:
            unshared_lights = True
            continue
        device = devices.async_get(entry.device_id) if entry.device_id else None
        labels = (entity, entry.name, entry.original_name, state.name if state is not None else None,
                  getattr(device, "name", None), getattr(device, "name_by_user", None), *text_aliases(hass, entry))
        if wanted_classes is not None:
            contact = _contact_kind(classes, labels)
            if contact == "uncertain":
                incomplete = True  # An unnamed/conflicting opening cannot prove all shut.
                continue
            if contact != q.subject:
                continue
        if (entry.disabled_by or entry.hidden_by or not readable(entity) or not exposed
                or not contact_query and (_private_area(rt, area_of(hass, entity))
                                          or device and _private_area(rt, device.area_id))
                or any(sensitive_reading(clean(label)) for label in labels if isinstance(label, str))):
            incomplete = True
            continue  # no names or individual readings from inaccessible devices
        if (state is None or not visible_for_monitoring(state, True)
                or any(attrs.get(key) for key in ("restored", "assumed_state"))
                or wanted_classes is not None and (attrs.get("device_class") not in wanted_classes | {"opening"}
                                                    or bool(classes - (wanted_classes | {"opening"})))
                or not current_report(state, now)
                or state.state not in ("on", "off")):
            incomplete = True
            continue
        name = re.sub(r"\s+(sensor|contact)$", "", state.name, flags=re.I)
        if is_conversion:
            source = _converted_light_source(hass, rt, registry, devices, entry)
            if source is None:
                incomplete = True
                continue
            converted.setdefault(source, []).append((state.state, name))
            continue
        (on if state.state == "on" else off).append(name)

    for reports in converted.values():
        if len({value for value, _ in reports}) != 1:
            incomplete = True  # disagreeing aliases cannot prove the light's state
            continue
        value, name = min(reports, key=lambda row: (row[1].casefold(), row[1]))
        (on if value == "on" else off).append(name)

    # A registered room/floor with no usable standalone report cannot prove that
    # anything is off, shut, or absent. Never broaden the search.
    kind, want = q.subject, q.change
    if not on and not off:
        return f"I don't have usable {kind} readings {place.label} right now."
    matched, opposite = (on, off) if want in ("on", "open") else (off, on)
    other = {"on": "off", "off": "on", "open": "closed", "closed": "open"}[want]
    caveat = " I can't verify all devices in that scope." if incomplete else ""
    if q.other == "all":
        if opposite:
            return (f"No. {_subject(len(opposite), kind).capitalize()} {place.label} "
                    f"{'reports' if len(opposite) == 1 else 'report'} {other}: {_names(opposite)}." + caveat)
        if incomplete:
            return (f"The {_subject(len(matched), kind)} I can verify {place.label} "
                    f"{'reports' if len(matched) == 1 else 'report'} {want}." + caveat)
        qualifier = "shared" if unshared_lights else "registered"
        if len(matched) == 1:
            return f"Yes. The {qualifier} {kind} {place.label} reports {want}."
        quantity = (f"Both {qualifier} {kind}s" if len(matched) == 2
                    else f"All {_number(len(matched))} {qualifier} {kind}s")
        return f"Yes. {quantity} {place.label} report {want}."
    if not matched:
        return (f"{'No. ' if q.other == 'any' and not incomplete else ''}"
                f"None of the {kind}s I can verify {place.label} report {want}." + caveat)
    lead = "Yes. " if q.other == "any" else ""
    if incomplete:
        count = f"At least {_subject(len(matched), kind)}"
    else:
        count = _subject(len(matched), kind).capitalize()
    reply = f"{lead}{count} {place.label} {'reports' if len(matched) == 1 else 'report'} {want}"
    if q.other != "many":
        reply += ": " + _names(matched)
    return reply + "." + caveat
