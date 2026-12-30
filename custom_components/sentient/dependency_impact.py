"""Read-only, bounded reference map for the existing automation care preview.

It identifies shared references, not execution order or actual future effects.
No template evaluation, raw configuration, state values or arbitrary aliases
are returned. Registry expansion gives candidates, not guaranteed targets.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import islice
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry, entity_registry

MAX_ROWS = 200
MAX_NODES = 2000
MAX_DISPLAY = 12
_ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
_SECTIONS = (("triggers", "trigger"), ("conditions", "condition"), ("actions", "action"))


@dataclass
class References:
    literal: set[str] = field(default_factory=set)
    candidates: set[str] = field(default_factory=set)
    gaps: set[str] = field(default_factory=set)

    @property
    def all(self) -> set[str]:
        return self.literal | self.candidates


class RegistryIndex:
    def __init__(self, hass: HomeAssistant, *, limit: int | None = None) -> None:
        self.hass = hass
        self.incomplete = False
        self.devices: dict[str, set[str]] = defaultdict(set)
        self.areas: dict[str, set[str]] = defaultdict(set)
        self.script_services: dict[str, str] = {}
        devices = device_registry.async_get(hass)
        entries = entity_registry.async_get(hass).entities.values()
        if limit is not None:
            self.incomplete = len(entries) > limit
            entries = islice(entries, limit)
        for entry in entries:
            if entry.domain == "script" and entry.platform == "script":
                self.script_services[f"script.{entry.unique_id}"] = entry.entity_id
            if entry.device_id:
                self.devices[entry.device_id].add(entry.entity_id)
            device = devices.async_get(entry.device_id) if entry.device_id else None
            area = entry.area_id or (device.area_id if device else None)
            if area:
                self.areas[area].add(entry.entity_id)


def _values(value: Any) -> Iterable[Any]:
    return value if isinstance(value, list) else (value,)


def _references(index: RegistryIndex, config: dict[str, Any]) -> References:
    result = References()
    if "use_blueprint" in config:
        result.gaps.add("blueprint")
        return result
    stack = [config.get(section, config.get(legacy)) for section, legacy in _SECTIONS]
    if "sequence" in config:  # editor-managed scripts use a sequence instead of actions
        stack.append(config["sequence"])
    visited = 0
    while stack:
        value = stack.pop()
        visited += 1
        if visited > MAX_NODES:
            result.gaps.add("reference limit")
            break
        if isinstance(value, str):
            if any(mark in value for mark in ("{{", "{%", "{#")):
                result.gaps.add("template or dynamic reference")
        elif isinstance(value, list):
            room = max(0, MAX_NODES - len(stack))
            stack.extend(value[:room])
            if len(value) > room:
                result.gaps.add("reference limit")
        elif isinstance(value, dict):
            if len(value) > MAX_NODES:
                result.gaps.add("reference limit")
                break
            for key, child in value.items():
                if key in ("entity_id", "device_id", "area_id"):
                    targets = list(_values(child))
                    if len(targets) > MAX_NODES:
                        result.gaps.add("reference limit")
                    for target in targets[:MAX_NODES]:
                        if not isinstance(target, str):
                            result.gaps.add("dynamic or unresolved selector")
                            continue
                        if key == "entity_id":
                            if _ENTITY.fullmatch(target):
                                result.literal.add(target)
                            else:
                                result.gaps.add("dynamic or unresolved selector")
                        else:
                            options = (index.devices if key == "device_id" else index.areas).get(target)
                            if options:
                                result.candidates.update(options)
                                result.gaps.add("registry candidates are not guaranteed service targets")
                            else:
                                result.gaps.add("dynamic or unresolved selector")
                elif key in ("label_id", "floor_id"):
                    result.gaps.add("unsupported selector")
                elif key in ("action", "service") and isinstance(child, str) and child.startswith(("script.", "automation.", "scene.")):
                    # A direct script service is a configured reference to that
                    # script, but its sequence/effects are not expanded here.
                    if (child.startswith("script.") and _ENTITY.fullmatch(child)
                            and child not in {"script.turn_on", "script.turn_off", "script.toggle", "script.reload"}):
                        result.literal.add(index.script_services.get(child, child))
                    result.gaps.add("indirect action")
                elif key == "target" and not isinstance(child, dict):
                    result.gaps.add("dynamic or unresolved selector")
                if len(stack) < MAX_NODES:
                    stack.append(child)
                else:
                    result.gaps.add("reference limit")
    # A group state is aggregate; only registered or observed current members are candidates.
    for entity_id in tuple(result.all):
        state = index.hass.states.get(entity_id)
        members = state.attributes.get("entity_id") if state else None
        if isinstance(members, (list, tuple)):
            result.candidates.update(member for member in members[:MAX_NODES]
                                     if isinstance(member, str) and _ENTITY.fullmatch(member)
                                     and index.hass.states.get(member) is not None)
            result.gaps.add("group membership may change")
    return result


def _limited(values: set[str]) -> list[str]:
    return sorted(values)[:MAX_DISPLAY]


def compare(hass: HomeAssistant, proposed: dict[str, Any], rows: list, item_id: str | None = None) -> dict[str, Any]:
    """Compare only editor-listed automations against the exact proposed config."""
    index = RegistryIndex(hass)
    wanted = _references(index, proposed)
    matching = [row for row in rows[:MAX_ROWS] if isinstance(row, dict) and item_id is not None and row.get("id") == item_id]
    before = _references(index, matching[0]) if len(matching) == 1 else None
    relevant = wanted.all | (before.all if before else set())
    shared: list[dict[str, Any]] = []
    incomplete = 0
    states = hass.states.async_all("automation")
    loaded: dict[str, list[str]] = defaultdict(list)
    for state in states:
        if isinstance(key := state.attributes.get("id"), str):
            loaded[key].append(state.entity_id)
    checked_ids = set()
    for row in rows[:MAX_ROWS]:
        if not isinstance(row, dict):
            incomplete += 1
            continue
        key = row.get("id")
        if isinstance(key, str):
            checked_ids.add(key)
        if item_id is not None and key == item_id:
            continue
        refs = _references(index, row)
        incomplete += bool(refs.gaps)
        if common := relevant & refs.all:
            # Only identify the actual loaded automation; do not export untrusted aliases.
            matches = loaded.get(key, []) if isinstance(key, str) else []
            entity = matches[0] if len(matches) == 1 else None
            shared.append({"automation": entity, "shared_references": _limited(common),
                           "shared_count": len(common), "gaps": bool(refs.gaps),
                           "shared_before": _limited((before.all & refs.all) if before else set()),
                           "shared_after": _limited(wanted.all & refs.all),
                           "registry_candidates": bool(common & (wanted.candidates | refs.candidates))})
    changes = None
    if item_id is not None and before is not None:
        added, removed = wanted.all - before.all, before.all - wanted.all
        changes = {"added_references": _limited(added), "added_count": len(added),
                   "removed_references": _limited(removed), "removed_count": len(removed),
                   "incomplete": bool(wanted.gaps or before.gaps)}
    return {
        "scope": "Configured references, including disabled branches, and current registry candidates in Home Assistant's editor automations only. Shared references do not prove a clash or predict what will run.",
        "literal_references": _limited(wanted.literal), "literal_count": len(wanted.literal),
        "registry_candidates": _limited(wanted.candidates - wanted.literal),
        "registry_candidate_count": len(wanted.candidates - wanted.literal),
        "proposed_gaps": sorted(wanted.gaps),
        "changes": changes,
        "previous_config_unverified": item_id is not None and before is None,
        "related_automations": shared[:MAX_DISPLAY], "related_count": len(shared),
        "editor_rows_checked": min(len(rows), MAX_ROWS), "editor_rows_with_gaps": incomplete,
        "editor_rows_not_checked": max(0, len(rows) - MAX_ROWS),
        "loaded_automations_outside_checked_editor_rows": sum(
            not isinstance(key := state.attributes.get("id"), str) or key not in checked_ids
            for state in states),
        "limits": "Scripts, configuration outside the editor, template results, indirect and dynamic targets have not been followed.",
    }
