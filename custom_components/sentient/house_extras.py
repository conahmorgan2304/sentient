"""What the 3D house asks Sentient for beyond the states it can already see: jobs that are due, what a routine, a scene or
a script would change (so it can be looked at on the house before it is run), and notes pinned to a room. No AI.

A pinned note is an ordinary memory with a link to its room, so the voice knows it too and it can be forgotten anywhere
memories are shown. Nothing here carries anything out.
"""

from __future__ import annotations

from typing import Any, Callable

from homeassistant.core import HomeAssistant, State

from .const import HOUSE_PARTS

SOURCE = "house"  # memories pinned from the house view
MOST = 60  # routines, scenes and scripts offered at once
LOOKS = ("brightness", "brightness_pct", "color_temp_kelvin", "rgb_color", "hs_color")  # how a light would look


def wanted(options: dict[str, Any], part: str) -> bool:
    return options.get(HOUSE_PARTS[part], True) is not False


def room_speech_candidates(hass: HomeAssistant, rt: Any, permitted: Callable[[str], bool],
                           *, area: str | None = None, live: bool = False) -> list[str]:
    """Permitted room-local voice destinations, not arbitrary music players or names.

    A satellite may be spoken to directly. Media speakers must be explicitly
    selected for Sentient speech and have a real TTS path; multi-room groups
    are not safe room-specific destinations.
    """
    from homeassistant.helpers import entity_registry as er
    from .const import CONF_DASHBOARD_HOUSE_PLAN, CONF_DEFAULT_SPEAKER, CONF_FALLBACK_SPEAKERS, CONF_TTS_ENTITY
    from .presence import area_of
    from .speech import _platform

    configured = list(dict.fromkeys([*rt.speech.speakers, *(rt.options.get(CONF_FALLBACK_SPEAKERS) or [])]))
    if isinstance(default := rt.options.get(CONF_DEFAULT_SPEAKER), str) and default:
        configured.insert(0, default)
    registry = er.async_get(hass)
    hidden = set((rt.options.get(CONF_DASHBOARD_HOUSE_PLAN) or {}).get("hidden") or [])
    ids = list(dict.fromkeys(configured + [st.entity_id for st in hass.states.async_all("assist_satellite")]))
    result = []
    for eid in ids:
        state, row = hass.states.get(eid), registry.async_get(eid)
        where = area_of(hass, eid)
        if (not row or row.hidden_by or row.disabled_by or eid in hidden or not where or (area and where != area)
                or not permitted(eid)):
            continue
        if live and (state is None or state.state in ("unavailable", "unknown") or state.attributes.get("restored")):
            continue
        if eid.startswith("assist_satellite."):
            if not hass.services.has_service("assist_satellite", "announce"):
                continue
        elif eid.startswith("media_player.") and rt.speech.media_on and not rt.speech.media_important_only:
            attrs = state.attributes if state else {}
            if any(isinstance(attrs.get(key), (list, tuple)) and any(member != eid for member in attrs[key])
                   for key in ("group_members", "entity_id")):
                continue
            if attrs.get("device_class") == "tv":
                continue
            if _platform(hass, eid) == "alexa_media":
                if not hass.services.has_service("notify", "alexa_media"):
                    continue
            elif not (rt.options.get(CONF_TTS_ENTITY) and hass.services.has_service("tts", "speak")):
                continue
        else:
            continue
        result.append(eid)
    # A dedicated Assist satellite is the most reliable room speech route.
    return sorted(result, key=lambda eid: not eid.startswith("assist_satellite."))


def _look(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    look = {}
    for key in LOOKS:
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            look[key] = value
        elif isinstance(value, (list, tuple)) and all(isinstance(v, (int, float)) for v in value):
            look[key] = list(value)
    if "brightness" in look:
        look["brightness_pct"] = round(look.pop("brightness") / 2.55)
    return look


def _steps(hass: HomeAssistant, actions: Any, can_read: Callable[[str], bool]) -> tuple[list[dict[str, Any]], int]:
    """What each step leaves its devices as, and how many steps can't be drawn: a delay, a condition, a message."""
    from .plans import plan

    last: dict[str, dict[str, Any]] = {}
    unsure = 0
    for step in actions if isinstance(actions, list) else []:
        try:
            planned = plan(hass, [step])
        except Exception:  # noqa: BLE001 - a script can hold anything, and one odd step mustn't hide the rest
            unsure += 1
            continue
        unsure += planned["unchecked"]
        data = step.get("data") if isinstance(step, dict) else None
        for row in planned["steps"]:
            if can_read(row["entity_id"]):
                last[row["entity_id"]] = {"entity_id": row["entity_id"], "state": row["expect"], **_look(data)}
            else:
                unsure += 1
    return list(last.values()), unsure


def _scenes(hass: HomeAssistant, can_read: Callable[[str], bool]) -> list[dict[str, Any]]:
    from homeassistant.components.scene import DATA_COMPONENT

    component = hass.data.get(DATA_COMPONENT)
    rows = []
    for scene in component.entities if component is not None else ():
        states = getattr(getattr(scene, "scene_config", None), "states", None)  # only Home Assistant's own say what they set
        if not isinstance(states, dict) or not can_read(scene.entity_id):
            continue
        changes = [{"entity_id": entity, "state": state.state, **_look(dict(state.attributes))}
                   for entity, state in states.items() if isinstance(state, State) and can_read(entity)]
        rows.append({"id": scene.entity_id, "kind": "scene", "name": scene.name or scene.entity_id, "changes": changes,
                     "unsure": len(states) - len(changes)})
    return rows


def _scripts(hass: HomeAssistant, can_read: Callable[[str], bool]) -> list[dict[str, Any]]:
    component = hass.data.get("script")
    rows = []
    for script in getattr(component, "entities", ()):
        config = getattr(script, "raw_config", None)
        if not isinstance(config, dict) or config.get("fields") or not can_read(script.entity_id):
            continue  # one that has to be told something can't be tried from here
        changes, unsure = _steps(hass, config.get("sequence"), can_read)
        if changes:  # one that only speaks or waits has nothing to show
            rows.append({"id": script.entity_id, "kind": "script", "name": script.name or script.entity_id, "changes": changes, "unsure": unsure})
    return rows


def routines(hass: HomeAssistant, rt: Any, can_read: Callable[[str], bool]) -> list[dict[str, Any]]:
    """Everything that could be tried first, by name, with what each would change."""
    rows = []
    for item in rt.shortcuts.items.values():
        if item.input_names():
            continue
        changes, unsure = _steps(hass, item.actions, can_read)
        if changes:
            rows.append({"id": item.name, "kind": "routine", "name": item.name, "changes": changes, "unsure": unsure})
    rows += _scenes(hass, can_read) + _scripts(hass, can_read)
    return sorted((row for row in rows if row["changes"]), key=lambda row: ({"routine": 0, "scene": 1, "script": 2}[row["kind"]], row["name"].casefold()))[:MOST]


def jobs(rt: Any, can_read: Callable[[str], bool]) -> list[dict[str, Any]]:
    """The maintenance that is due, with the device it is about."""
    if rt.maintenance is None:
        return []
    rows = []
    for item in rt.maintenance.items.enabled():
        status = rt.maintenance.status(item)
        entity = item.get("entity")
        if status["due"]:
            rows.append({"name": item["name"], "why": status["why"], **({"entity_id": entity} if entity and can_read(entity) else {})})
    return rows


def extras(hass: HomeAssistant, rt: Any, can_read: Callable[[str], bool]) -> dict[str, Any]:
    """Only what is switched on, and nothing while guests are here."""
    if rt.speech.guest_mode:
        return {}
    out: dict[str, Any] = {}
    if wanted(rt.options, "troubles"):
        out["jobs"] = jobs(rt, can_read)
    if wanted(rt.options, "routines"):
        out["routines"] = routines(hass, rt, can_read)
    return out


def pin(rt: Any, text: str, room: str, area: str | None) -> dict[str, Any]:
    """Pin a note to a room. It is kept as a note among the household's memories."""
    memory = rt.memory.add(text, "note", source=SOURCE, origin="explicit")
    links = [f"house:{room}", *([f"area:{area}"] if area else [])]
    memory.links = list(dict.fromkeys([*links, *memory.links]))
    rt.memory._save()
    return memory.as_dict()


def unpin(rt: Any, memory_id: str) -> bool:
    """Take down a note that was pinned here. Nothing else can be forgotten this way."""
    memory = rt.memory.get(memory_id)
    if memory is None or memory.source != SOURCE:
        return False
    return rt.memory.forget(memory_id, [memory]) is not None
