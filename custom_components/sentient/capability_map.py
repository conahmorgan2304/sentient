"""On-demand, private capability and dependency inspection for Setup doctor.

Configured references are not a prediction of execution. No device states,
templates, secrets, configuration bodies or recorded activity are exported;
no AI, polling, persistence, or device actions.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import islice
from typing import Any, Callable

import yaml
from homeassistant.config import AUTOMATION_CONFIG_PATH, SCRIPT_CONFIG_PATH
from homeassistant.helpers import area_registry, device_registry, entity_registry
from homeassistant.util import dt as dt_util

from . import capabilities, const, household_facts as facts, room_heating_history as heating
from .dependency_impact import MAX_DISPLAY, MAX_ROWS, RegistryIndex, _references
from .evidence import sensitive_reading
from .llm_api import _exposed
from .numeric import percentage
from .presence import area_of

MAX_FILE_BYTES = 1024 * 1024
MAX_REGISTRY_ENTRIES = 5000
CLASSES = ("temperature", "humidity")
# This intentionally is not a traversal of arbitrary option values, which can
# contain private text. Only well-known entity selectors are inspected.
OPTION_KEYS = (
    const.CONF_SPEAKERS, const.CONF_DEFAULT_SPEAKER, const.CONF_FALLBACK_SPEAKERS,
    const.CONF_HEATING_ENTITIES, const.CONF_INSIDE_SENSORS, const.CONF_DOOR_CAMERA,
    const.CONF_DRIVE_CAMERA, const.CONF_CLIP_CAMERAS, const.CONF_CAMSEC_SENSORS,
    const.CONF_TTS_ENTITY, const.CONF_READING_TTS, const.CONF_AI_TASK_ENTITY,
    const.CONF_DOORSTEP_SENSORS, const.CONF_ZONE_DOOR_SENSORS,
    const.CONF_MEDIA_SPEAKERS, const.CONF_NIGHT_WATCH_SPEAKERS, "air_sensors",
)


def enabled(rt) -> bool:
    """The inspector belongs to the existing capability-awareness setting."""
    return bool(rt.options.get(capabilities.CONF_CAPABILITIES))


class _ReferenceLoader(yaml.SafeLoader):
    """Parse editor YAML without resolving includes, secrets or custom tags."""


def _unknown_tag(_loader, _tag, _node):
    return "{{ unresolved YAML reference }}"  # generic gap, never return the input tag or its contents


_ReferenceLoader.add_multi_constructor("!", _unknown_tag)


def _read_file(path: str, scripts: bool) -> tuple[str, Any]:
    try:
        with open(path, "rb") as file:
            raw = file.read(MAX_FILE_BYTES + 1)
        if len(raw) > MAX_FILE_BYTES:
            return "limit", None
        data = yaml.load(raw, Loader=_ReferenceLoader)
    except FileNotFoundError:
        return "missing", None
    except (OSError, ValueError, RecursionError, yaml.YAMLError):
        return "unverified", None
    expected = dict if scripts else list
    if data is None:
        data = expected()
    return ("checked", data) if isinstance(data, expected) else ("unverified", None)


def _read_editor_files(automation_path, script_path):
    # Fixed HA editor paths, not arbitrary paths supplied by a caller.
    return (_read_file(automation_path, False), _read_file(script_path, True))


def _metadata_allowed(hass, rt, entity, readable) -> bool:
    state = hass.states.get(entity)
    entry = entity_registry.async_get(hass).async_get(entity)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    area = area_registry.async_get(hass).async_get_area(area_of(hass, entity) or "")
    labels = (entity, getattr(state, "name", None), getattr(entry, "name", None),
              getattr(entry, "original_name", None), getattr(device, "name", None),
              getattr(device, "name_by_user", None), getattr(area, "name", None))
    return (readable(entity)
            and not heating._private_area(rt, area_of(hass, entity))
            and not any(sensitive_reading(label.replace("_", " ")) for label in labels if isinstance(label, str)))


def _selected_areas(hass, entity):
    return [(area, kind) for area in area_registry.async_get(hass).async_list_areas() for kind in CLASSES
            if getattr(area, f"{kind}_entity_id", None) == entity]


def _entity_metadata(hass, entity):
    entry = entity_registry.async_get(hass).async_get(entity)
    state = hass.states.get(entity)
    area = area_registry.async_get(hass).async_get_area(area_of(hass, entity) or "")
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    integration = hass.config_entries.async_get_entry(entry.config_entry_id) if entry and entry.config_entry_id else None
    report = ("missing" if state is None else state.state if state.state in ("unknown", "unavailable")
              else "unverified" if state.attributes.get("restored") or state.attributes.get("assumed_state") else "reported")
    return {
        "entity_id": entity, "registered": entry is not None, "report": report,
        "exposed": _exposed(hass, entity) if entry is not None or state is not None else None,
        "disabled": bool(entry and entry.disabled_by), "hidden": bool(entry and entry.hidden_by),
        "area": area.name if area else None,
        "device": (device.name_by_user or device.name) if device else None,
        "integration": entry.platform if entry else None,
        "integration_state": integration.state.value if integration else None,
    }


def _room_measurement(hass, rt, entity_id, readable):
    """Explain the actual local sensor-selection rule, including unexposed choices."""
    selected_areas = _selected_areas(hass, entity_id)
    state = hass.states.get(entity_id)
    kind = state.attributes.get("device_class") if state is not None else None
    area = area_registry.async_get(hass).async_get_area(area_of(hass, entity_id) or "")
    if len(selected_areas) > 1:
        return {"kind": None, "area": None, "selected": entity_id, "status": "ambiguous",
                "alternatives": [], "alternative_count": 0}
    if selected_areas:
        area, kind = selected_areas[0]
    if area is None or kind not in CLASSES or heating._private_area(rt, area.id):
        return None

    selected = getattr(area, f"{kind}_entity_id", None)
    candidates = facts.room_sensor_candidates(hass, area, kind)
    alternatives = [eid for eid in candidates if eid != selected and _metadata_allowed(hass, rt, eid, readable)
                    and _exposed(hass, eid)]
    status = "unusable"
    if selected and not _metadata_allowed(hass, rt, selected, readable):
        selected = None
        status = "restricted"
    elif selected and hass.states.get(selected) is None and entity_registry.async_get(hass).async_get(selected) is None:
        status = "missing"
    elif selected and not _exposed(hass, selected):
        status = "not_exposed"
    elif (selected and (len(_selected_areas(hass, selected)) != 1
                       or area_of(hass, selected) not in (None, area.id))) or (not selected and len(candidates) > 1):
        status = "ambiguous"
    else:
        now = dt_util.utcnow()
        resolved = facts._current_room_sensor(hass, rt, area, readable, now, kind, max_age=heating.WARMING_STALE)
        if resolved is not None:
            valid = (percentage(resolved.state, resolved.attributes.get("unit_of_measurement")) is not None
                     if kind == "humidity" else facts._reading(resolved, "°C") is not None)
            if valid:
                status = "reported"
        elif selected is None and not candidates:
            status = "missing"
    return {"kind": kind, "area": area.name, "selected": selected, "status": status,
            "alternatives": sorted(alternatives)[:MAX_DISPLAY], "alternative_count": len(alternatives)}


def _consumers(hass, rt, entity, readable, files):
    index = RegistryIndex(hass, limit=MAX_REGISTRY_ENTRIES)
    (automation_status, automations), (script_status, scripts) = files
    automation_rows = automations if isinstance(automations, list) else []
    script_rows = scripts if isinstance(scripts, dict) else {}
    loaded_automations: dict[str, list[str]] = defaultdict(list)
    for state in hass.states.async_all("automation"):
        if isinstance(key := state.attributes.get("id"), str):
            loaded_automations[key].append(state.entity_id)
    registered_scripts: dict[str, list[str]] = defaultdict(list)
    entries = entity_registry.async_get(hass).entities.values()
    registry_limited = len(entries) > MAX_REGISTRY_ENTRIES
    for entry in islice(entries, MAX_REGISTRY_ENTRIES):
        if entry.domain == "script" and entry.platform == "script":
            registered_scripts[entry.unique_id].append(entry.entity_id)

    consumers = []
    allowed: dict[str, bool] = {}
    private_selected = {
        selected for area in area_registry.async_get(hass).async_list_areas()
        if heating._private_area(rt, area.id)
        for kind in CLASSES if (selected := getattr(area, f"{kind}_entity_id", None))
    }

    def permitted(eid):
        if eid not in allowed:
            if len(allowed) >= MAX_REGISTRY_ENTRIES:
                return False
            allowed[eid] = eid not in private_selected and _metadata_allowed(hass, rt, eid, readable)
        return allowed[eid]

    unresolved = gaps = 0
    restricted = False
    checked_auto = set()
    checked_script = set()

    def add(kind, config, matches):
        nonlocal unresolved, gaps, restricted
        if not isinstance(config, dict):
            gaps += 1
            return
        refs = _references(index, config)
        gaps += bool(refs.gaps)
        if entity not in refs.all:
            return
        if len(matches) != 1:
            unresolved += 1
            return
        consumer = matches[0]
        if not permitted(consumer):
            restricted = True
            return
        # The consumer itself may describe private areas under an explicit
        # reference; do not expose its identity in that case.
        if any(not permitted(ref) for ref in refs.all if ref != entity):
            restricted = True
            return
        consumers.append({"entity_id": consumer, "kind": kind,
                          "relation": "literal" if entity in refs.literal else "candidate",
                          "incomplete": bool(refs.gaps)})

    editor_ids = Counter(row.get("id") for row in automation_rows[:MAX_ROWS]
                         if isinstance(row, dict) and isinstance(row.get("id"), str))
    for row in automation_rows[:MAX_ROWS]:
        key = row.get("id") if isinstance(row, dict) else None
        if isinstance(key, str):
            checked_auto.add(key)
        add("automation", row, loaded_automations.get(key, []) if isinstance(key, str) and editor_ids[key] == 1 else [])
    for key, row in islice(script_rows.items(), MAX_ROWS):
        if isinstance(key, str):
            checked_script.add(key)
        add("script", row, registered_scripts.get(key, []) if isinstance(key, str) else [])
    settings = [key for key in OPTION_KEYS if
                (value := rt.options.get(key)) == entity or (isinstance(value, (list, tuple)) and entity in value)]
    other_loaded = sum(not isinstance(key := st.attributes.get("id"), str) or key not in checked_auto
                       for st in hass.states.async_all("automation"))
    other_scripts = sum(key not in checked_script for key in registered_scripts)
    consumers.sort(key=lambda row: (row["kind"], row["entity_id"]))
    return {
        "consumers": consumers[:MAX_DISPLAY], "consumer_count": len(consumers), "settings": settings,
        "coverage": {"automation_file": automation_status, "script_file": script_status,
                     "checked": min(len(automation_rows), MAX_ROWS) + min(len(script_rows), MAX_ROWS),
                     "not_checked": max(0, len(automation_rows) - MAX_ROWS) + max(0, len(script_rows) - MAX_ROWS),
                     "outside_editor": other_loaded + other_scripts, "with_gaps": gaps,
                     "unresolved_matches": unresolved, "limited": index.incomplete or registry_limited or restricted},
    }


async def async_inspect(hass, rt, entity_id: str, readable: Callable[[str], bool], current: Callable[[], bool]):
    # Permissions, private room settings and Guest mode are checked both before
    # and after the executor read. Nothing is retained between requests.
    if (not current() or not _metadata_allowed(hass, rt, entity_id, readable)
            or any(heating._private_area(rt, area.id) for area, _ in _selected_areas(hass, entity_id))):
        return None
    files = await hass.async_add_executor_job(_read_editor_files, hass.config.path(AUTOMATION_CONFIG_PATH),
                                              hass.config.path(SCRIPT_CONFIG_PATH))
    if (not current() or not _metadata_allowed(hass, rt, entity_id, readable)
            or any(heating._private_area(rt, area.id) for area, _ in _selected_areas(hass, entity_id))):
        return None
    return {"entity": _entity_metadata(hass, entity_id),
            "room_measurement": _room_measurement(hass, rt, entity_id, readable),
            **_consumers(hass, rt, entity_id, readable, files)}
