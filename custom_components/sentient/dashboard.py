"""Settings and sidebar registration for the standalone Sentient Dashboard."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_DASHBOARD,
    CONF_DASHBOARD_ALARM,
    CONF_DASHBOARD_ROOM_TEMPERATURES,
    CONF_DASHBOARD_CAMERAS,
    CONF_DASHBOARD_TALK,
    CONF_DASHBOARD_GROUPS,
    CONF_DASHBOARD_TILES,
    CONF_PAGE_ADMIN_ONLY,
    DEFAULT_DASHBOARD_CAMERAS,
    DOMAIN,
    FRONTEND_URL,
)

URL_PATH = "sentient-dashboard"
PANEL_OWNER = "dashboard_panel_owner"
CHANGE_EVENT = "sentient_dashboard_settings_changed"
GROUP_DOMAINS = {
    "lights": {"light"},
    "devices": {"switch", "fan", "vacuum", "water_heater", "cover"},
}

# The tiles around the orb. The built-in ones can be hidden, renamed, re-ordered and given another icon; the
# Kitchen one can also be pointed at a differently named room. A room tile follows a Home Assistant area; a device
# tile follows a list of chosen entities.
BUILTIN_TILES = ("security", "cameras", "climate", "kitchen", "weather", "devices", "lights", "ai")
TILE_TYPES = ("builtin", "area", "entities")
MAX_TILES = 9  # the hologram has nine rings, one for each tile; a tenth would also overlap its neighbours
MAX_TILE_ENTITIES = 60
TILE_NAME_LENGTH = 24
_TILE_ID = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
_ICON = re.compile(r"^mdi:[a-z0-9]+(?:-[a-z0-9]+)*$")

_ENTITY_SETTINGS = {
    "speakers": {"assist_satellite", "media_player"},
    "default_speaker": {"assist_satellite", "media_player"},
    "media_speakers": {"media_player"},
    "door_camera": {"camera"},
    "drive_camera": {"camera"},
    "clip_cameras": {"camera"},
    "ignore_cameras": {"camera"},
    "camera_security_entries": {"binary_sensor"},
    "camera_security_sensors": {"binary_sensor"},
    "camera_security_inside": {"binary_sensor"},
    "heating_entities": {"climate"},
    "air_sensors": {"sensor"},
    CONF_DASHBOARD_ROOM_TEMPERATURES: {"sensor"},
    "briefing_weather": {"weather"},
    "appliances": {"switch", "fan", "vacuum", "sensor", "water_heater"},
    CONF_DASHBOARD_ALARM: {"alarm_control_panel"},
    CONF_DASHBOARD_TALK: {"script", "button", "automation", "scene"},
}


def group_revision(groups: list | None) -> str:
    """Distinguish auto-discovery from an intentionally empty set of groups."""
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def validate_groups(section: str, groups: list[dict[str, Any]]) -> None:
    """Check that each entity belongs in the section and occurs only once."""
    domains = GROUP_DOMAINS[section]
    seen: set[str] = set()
    for group in groups:
        for entity_id in group["entities"]:
            if entity_id.partition(".")[0] not in domains:
                raise ValueError("Choose entities that belong in this section.")
            if entity_id in seen:
                raise ValueError("A device can only appear once in this section.")
            seen.add(entity_id)


def validate_tiles(tiles: list[dict[str, Any]]) -> None:
    """Check a saved tile list: how many, who is who, and that each tile has what its type needs."""
    if not 1 <= len(tiles) <= MAX_TILES:
        raise ValueError(f"Choose between 1 and {MAX_TILES} tiles.")
    seen: set[str] = set()
    for tile in tiles:
        tile_id, kind = tile["id"], tile.get("type", "builtin")
        if tile_id in seen:
            raise ValueError("Each tile needs its own id.")
        seen.add(tile_id)
        if kind == "builtin":
            if tile_id not in BUILTIN_TILES:
                raise ValueError("That is not one of the built-in tiles.")
            if tile.get("area") and tile_id != "kitchen":
                raise ValueError("Only the Kitchen tile can be pointed at another room.")
        else:
            if tile_id in BUILTIN_TILES or not _TILE_ID.match(tile_id):
                raise ValueError("Give each new tile its own id.")
            if not tile.get("title"):
                raise ValueError("Give each tile a name.")
            if kind == "area" and not tile.get("area"):
                raise ValueError("Choose a room for each room tile.")
            if kind == "entities" and not tile.get("entities"):
                raise ValueError("Choose at least one device for each device tile.")
        if kind != "entities" and tile.get("entities"):
            raise ValueError("Only a device tile takes a list of devices.")
        if kind == "entities" and tile.get("area"):
            raise ValueError("A device tile does not take a room.")
        if tile.get("icon") and not _ICON.match(tile["icon"]):
            raise ValueError("That icon name is not valid.")


def _shown_tile(tile: Any, can_read: Callable[[str], bool]) -> dict[str, Any] | None:
    """One saved tile as the card may see it: only its own fields, and only the entities this person may read."""
    if not isinstance(tile, dict) or not isinstance(tile.get("id"), str):
        return None
    shown: dict[str, Any] = {"id": tile["id"], "type": tile.get("type") if tile.get("type") in TILE_TYPES else "builtin"}
    for key in ("title", "icon", "area"):
        if isinstance(tile.get(key), str) and tile[key]:
            shown[key] = tile[key]
    if isinstance(tile.get("entities"), list):
        shown["entities"] = [e for e in tile["entities"] if isinstance(e, str) and "." in e and can_read(e)]
    return shown


def dashboard_settings(
    options: dict[str, Any], can_read: Callable[[str], bool], *, can_edit: bool = False
) -> dict[str, Any]:
    """Send the display name and permitted entity selections, without other options."""
    if not options.get(CONF_DASHBOARD):
        return {"enabled": False}

    settings = {}
    if isinstance(name := options.get("persona"), str):
        settings["persona"] = name
    # How many live pictures the dashboard shows at once; the camera list itself stays complete.
    cameras = options.get(CONF_DASHBOARD_CAMERAS)
    if isinstance(cameras, int) and cameras > 0:
        settings[CONF_DASHBOARD_CAMERAS] = min(cameras, 20)
    else:
        settings[CONF_DASHBOARD_CAMERAS] = DEFAULT_DASHBOARD_CAMERAS
    for key, domains in _ENTITY_SETTINGS.items():
        raw = options.get(key)
        values = [raw] if isinstance(raw, str) else raw if isinstance(raw, (list, tuple)) else []
        settings[key] = list(dict.fromkeys(
            entity for entity in values
            if isinstance(entity, str)
            and entity.partition(".")[0] in domains
            and "." in entity
            and can_read(entity)
        ))
    if options.get("air_coach"):
        # The Thermal page's room tiles show carbon dioxide (or fine dust) only while the air coach is on.
        from .air import AirCoach

        limits = AirCoach.limits(options)
        settings["air"] = {"co2": limits["co2"], "pm25": limits["pm25"]}
    else:
        settings.pop("air_sensors", None)
    saved = options.get(CONF_DASHBOARD_GROUPS) or {}
    result: dict[str, Any] = {"enabled": True, "settings": settings}
    filtered: dict[str, list] = {}
    for section in GROUP_DOMAINS:
        groups = saved.get(section)
        if groups is None:
            continue
        filtered[section] = []
        for group in groups:
            visible = [entity for entity in group["entities"] if can_read(entity)]
            if visible or can_edit:
                filtered[section].append({"title": group["title"], "entities": visible})
    if filtered:
        settings["dashboard_groups"] = filtered
    tiles = options.get(CONF_DASHBOARD_TILES)
    if isinstance(tiles, list):
        shown = [t for t in (_shown_tile(tile, can_read) for tile in tiles) if t]
        if shown:
            settings["dashboard_tiles"] = shown[:MAX_TILES]
    if can_edit:
        result["group_revisions"] = {
            section: group_revision(saved.get(section)) for section in GROUP_DOMAINS
        }
        result["tiles_revision"] = group_revision(tiles if isinstance(tiles, list) else None)
    return result


@callback
def unregister_dashboard(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove only the panel this entry registered."""
    domain_data = hass.data[DOMAIN]
    registration = domain_data.get(PANEL_OWNER)
    if registration is None or registration[0] != entry.entry_id:
        return

    from homeassistant.components import frontend

    panels = hass.data.get(frontend.DATA_PANELS, {})
    if panels.get(URL_PATH) is registration[1]:
        frontend.async_remove_panel(hass, URL_PATH)
    domain_data.pop(PANEL_OWNER)


async def async_register_dashboard(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Expose the optional tablet panel, leaving any existing dashboard at its URL alone."""
    if "frontend" not in hass.config.components:
        return
    from homeassistant.components import frontend, panel_custom
    from homeassistant.loader import async_get_integration

    unregister_dashboard(hass, entry)
    options = {**entry.data, **entry.options}
    if not options.get(CONF_DASHBOARD):
        return
    if URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return
    version = (await async_get_integration(hass, DOMAIN)).version
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=URL_PATH,
        webcomponent_name="sentient-dashboard-card",
        module_url=f"{FRONTEND_URL}/sentient-dashboard-card.js?v={version}",
        sidebar_title="Sentient Dashboard",
        sidebar_icon="mdi:hexagon-multiple-outline",
        require_admin=bool(options.get(CONF_PAGE_ADMIN_ONLY)),
        config={},
    )
    panels = hass.data.get(frontend.DATA_PANELS, {})
    if URL_PATH in panels:
        hass.data[DOMAIN][PANEL_OWNER] = (entry.entry_id, panels[URL_PATH])
