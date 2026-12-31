"""Never touch these: devices Sentient must never switch, dim or change by itself.

One list, checked everywhere Sentient acts on its own or on a voice request it carries out: rules,
routines and offers, auto-off, away lights, motion lights, light shows, learned routines, the
heating, scenes and guarded voice control. The voice is also told not to touch them. Reading them,
reporting on them and announcing about them is fine. An empty list changes nothing.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant, ServiceCall

from .const import CONF_NEVER_ENTITIES, DOMAIN


def never_list(hass: HomeAssistant) -> set[str]:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    rt = getattr(entries[0], "runtime_data", None) if entries else None
    return set((getattr(rt, "options", None) or {}).get(CONF_NEVER_ENTITIES) or [])


def blocked(hass: HomeAssistant, entity_id: str | None) -> bool:
    return bool(entity_id) and entity_id in never_list(hass)


def allowed(hass: HomeAssistant, entity_ids: list[str]) -> list[str]:
    """The ones that may be touched."""
    never = never_list(hass)
    return [e for e in entity_ids if e not in never]


def touches(hass: HomeAssistant, config: Any) -> list[str]:
    """Resolve explicit devices and static group/area/device/floor/label targets conservatively."""
    never = never_list(hass)
    if not never:
        return []
    found: list[str] = []

    visited: set[str] = set()

    def entity(eid: str) -> None:
        if eid in visited:
            return
        visited.add(eid)
        if eid in never and eid not in found:
            found.append(eid)
        state = hass.states.get(eid) if "." in eid else None
        if state is not None:
            # Light/switch groups often use entity_id instead of the group domain.
            members = state.attributes.get("entity_id") or state.attributes.get("group_members")
            if isinstance(members, str):
                members = members.replace(",", " ").split()
            if isinstance(members, (list, tuple, set)):
                for member in members:
                    if isinstance(member, str):
                        entity(member)

    def static_service(value: dict[str, Any]) -> None:
        service = value.get("action") or value.get("service")
        if not isinstance(service, str) or "." not in service or "{{" in service or "{%" in service:
            return
        domain, operation = service.split(".", 1)
        selection = {}
        for source in (value, value.get("data"), value.get("target")):
            if isinstance(source, dict):
                for key in ("entity_id", "area_id", "device_id", "floor_id", "label_id"):
                    if key in source:
                        raw = source[key]
                        entries = raw.replace(",", " ").split() if isinstance(raw, str) else raw
                        if isinstance(entries, (list, tuple, set)):
                            selection.setdefault(key, []).extend(x for x in entries if isinstance(x, str))
        if not selection:
            return
        candidates = set()
        if "all" in selection.get("entity_id", []):
            candidates.update(e for e in never if domain == "homeassistant" or e.startswith(domain + "."))
        try:
            try:
                from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
            except ImportError:
                from homeassistant.helpers.service import async_extract_referenced_entity_ids
                selected = async_extract_referenced_entity_ids(hass, ServiceCall(hass, domain, operation, selection))
            else:
                selected = async_extract_referenced_entity_ids(hass, TargetSelection(selection))
            candidates.update(e for e in (*selected.referenced, *selected.indirectly_referenced)
                              if domain == "homeassistant" or e.startswith(domain + "."))
        except Exception:  # malformed or unavailable target resolver; literal checks still run
            pass
        for candidate in sorted(candidates):
            entity(candidate)

    def walk(value: Any) -> None:
        if isinstance(value, str):
            for part in value.replace(",", " ").split():
                if "." in part:
                    entity(part)
        elif isinstance(value, dict):
            static_service(value)
            for v in value.values():
                walk(v)
        elif isinstance(value, (list, tuple, set)):
            for v in value:
                walk(v)

    walk(config)
    return found


def names(hass: HomeAssistant, entity_ids: list[str]) -> str:
    out = []
    for e in entity_ids:
        st = hass.states.get(e)
        out.append(st.name if st else e)
    return ", ".join(out)
