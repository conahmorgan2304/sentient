""""Where is the vacuum?" said to a speaker: the room it's in, without the AI, and the 3D house on the nearest screen goes there.

Only what's exposed to voice and matches by name (or the one vacuum or mower there is) is answered here. The room is the
one it's drawn in on the saved house layout, else its Home Assistant area. Two with the same name in different rooms,
people, phones and anything private are left to the usual answers. Nothing is stored or switched.
"""
from __future__ import annotations

import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

from .const import CONF_DASHBOARD_HOUSE_PLAN
from .entity_names import text_aliases
from .evidence import public_house_reading
from .presence import area_of
from .request_evidence import privacy_stamp
from .voice_id import private_history
from .voice_locale import clean

CONF_WHERE_IS = "where_is"
DEFAULT = True

_ASKED = re.compile(r"where(?:'s| is| are) (?:the |my |our )?(?P<a>.+)|where (?:the |my |our )?(?P<b>.+?) (?:is|are)")
# The order is which of a device's entities speaks for it.
_DOMAINS = ("vacuum", "lawn_mower", "media_player", "climate", "humidifier", "fan", "light", "cover", "lock", "camera",
            "water_heater", "switch")
_ONLY_ONE = {"vacuum": "vacuum", "vacuum cleaner": "vacuum", "robot vacuum": "vacuum", "hoover": "vacuum",
             "mower": "lawn_mower", "lawnmower": "lawn_mower", "lawn mower": "lawn_mower", "robot mower": "lawn_mower"}
_VACUUM = {"cleaning": " It's cleaning at the moment, so it may have moved on.", "docked": " It's docked.",
           "returning": " It's on its way back to its dock.", "error": " It's reporting a fault."}


def _plain(words: str) -> str:
    return re.sub(r"[\W_]+", " ", words.casefold().replace("’", "").replace("'", "")).strip().removeprefix("the ")


def requested(text: str) -> str | None:
    """What they want found, or None."""
    match = _ASKED.fullmatch(clean(text))
    name = (match["a"] or match["b"]).strip() if match else ""
    return name if 0 < len(name) <= 60 and name not in ("it", "that", "this", "he", "she", "they", "everyone") else None


def _matches(hass, rt, name: str, readable) -> list[str]:
    """Entity ids that go by this name: one per device."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    wanted, found = _plain(name), {}
    states = [state for state in hass.states.async_all(_DOMAINS)
              if async_should_expose(hass, "conversation", state.entity_id) and readable(state.entity_id)
              and public_house_reading(hass, rt, state)]
    for state in sorted(states, key=lambda s: (_DOMAINS.index(s.domain), s.entity_id)):
        entry = entities.async_get(state.entity_id)
        device = devices.async_get(entry.device_id) if entry and entry.device_id else None
        names = [state.name, getattr(entry, "name", None), *text_aliases(hass, entry),
                 getattr(device, "name", None), getattr(device, "name_by_user", None)]
        if wanted in {_plain(n) for n in names if isinstance(n, str)}:
            found.setdefault(device.id if device else state.entity_id, state.entity_id)
    if not found and (domain := _ONLY_ONE.get(wanted)):
        found = {s.entity_id: s.entity_id for s in states if s.domain == domain}
    return list(found.values())


def _room(hass, options: dict[str, Any], entity_id: str) -> str | None:
    plan = options.get(CONF_DASHBOARD_HOUSE_PLAN)
    if isinstance(plan, dict):
        rooms = {r.get("id"): r for r in plan.get("rooms") or [] if isinstance(r, dict)}
        if room := rooms.get(((plan.get("places") or {}).get(entity_id) or {}).get("room")):
            if name := (rooms.get(room.get("of")) or room).get("name"):
                return name
    area_id = area_of(hass, entity_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return area.name if area else None


async def async_answer(hass, rt, name: str, origin) -> str | None:
    """The room, said, with the nearest screen's house going there, or None for the usual answers."""
    from .llm_api import _entity_read_permission

    options, stamp = rt.options, privacy_stamp(rt)
    if (not options.get(CONF_WHERE_IS, DEFAULT) or getattr(rt.speech, "guest_mode", False)
            or private_history(rt, origin.device_id, satellite_id=origin.satellite_id)):
        return None
    readable = await _entity_read_permission(hass, origin.context)
    if rt.options is not options or privacy_stamp(rt) != stamp:
        return None
    found = _matches(hass, rt, name, readable)
    placed = [(entity_id, room) for entity_id in found if (room := _room(hass, options, entity_id))]
    if not placed or len(placed) != len(found) or len({room for _, room in placed}) != 1:
        return None
    entity_id, room = placed[0]
    state = hass.states.get(entity_id)
    called = state.name
    the = "" if re.match(r"(?:the )|\S+['’]s\b", room, re.IGNORECASE) else "the "
    said = f"{called[:1].upper()}{called[1:]} is in {the}{room}."
    if state.domain == "vacuum":
        said += _VACUUM.get(state.state, "")
    shows = rt.show_answers
    if shows is not None and (screen := shows.screen(origin)) is not None and screen.connection.user.permissions.check_entity(entity_id, "read"):
        screen.send({"find": {"entity": entity_id, "room": room}})
    return said
