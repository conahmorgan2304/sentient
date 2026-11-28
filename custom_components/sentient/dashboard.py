"""Settings and sidebar registration for the standalone Sentient Dashboard."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import CONF_DASHBOARD, CONF_DASHBOARD_ALARM, CONF_PAGE_ADMIN_ONLY, DOMAIN, FRONTEND_URL

URL_PATH = "sentient-dashboard"
PANEL_OWNER = "dashboard_panel_owner"
CHANGE_EVENT = "sentient_dashboard_settings_changed"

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
    "inside_sensors": {"sensor"},
    "briefing_weather": {"weather"},
    "appliances": {"switch", "fan", "vacuum", "sensor", "water_heater"},
    CONF_DASHBOARD_ALARM: {"alarm_control_panel"},
}


def dashboard_settings(options: dict[str, Any], can_read: Callable[[str], bool]) -> dict[str, Any]:
    """Send the display name and permitted entity selections, without other options."""
    if not options.get(CONF_DASHBOARD):
        return {"enabled": False}

    settings = {}
    if isinstance(name := options.get("persona"), str):
        settings["persona"] = name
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
    return {"enabled": True, "settings": settings}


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
