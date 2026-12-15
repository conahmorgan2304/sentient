"""The optional dashboard has its own URL and a permission-filtered settings view."""

from types import SimpleNamespace

from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import (
    CONF_DASHBOARD,
    CONF_DASHBOARD_ALARM,
    CONF_DASHBOARD_CAMERAS,
    CONF_DASHBOARD_ROOM_TEMPERATURES,
    CONF_DASHBOARD_GROUPS,
    CONF_DASHBOARD_TALK,
    CONF_DASHBOARD_TILES,
    DEFAULT_DASHBOARD_CAMERAS,
    DOMAIN,
)
from custom_components.sentient.dashboard import (
    URL_PATH,
    async_register_dashboard,
    dashboard_settings,
    group_revision,
    unregister_dashboard,
    validate_tiles,
)


def test_settings_use_only_permitted_dashboard_fields() -> None:
    result = dashboard_settings({
        CONF_DASHBOARD: True,
        "persona": "Orbit",
        "speakers": ["assist_satellite.landing", "light.bad"],
        "clip_cameras": ["camera.accessible", "camera.private", "camera.accessible"],
        "door_camera": "camera.private",
        CONF_DASHBOARD_ALARM: "alarm_control_panel.home",
        "ai_task_entity": "ai_task.private",
    }, lambda entity: entity != "camera.private")

    assert result["enabled"]
    settings = result["settings"]
    assert settings["persona"] == "Orbit"
    assert settings["speakers"] == ["assist_satellite.landing"]
    assert settings["clip_cameras"] == ["camera.accessible"]
    assert settings["door_camera"] == []
    assert settings[CONF_DASHBOARD_ALARM] == ["alarm_control_panel.home"]
    assert "ai_task_entity" not in settings
    assert dashboard_settings({}, lambda _: True) == {"enabled": False}


def test_thermal_only_exposes_explicit_permission_filtered_room_sensors() -> None:
    options = {CONF_DASHBOARD: True, "inside_sensors": ["sensor.voice_device"]}
    settings = dashboard_settings(options, lambda _: True)["settings"]
    assert settings[CONF_DASHBOARD_ROOM_TEMPERATURES] == []
    assert "inside_sensors" not in settings

    options[CONF_DASHBOARD_ROOM_TEMPERATURES] = [
        "sensor.lounge", "sensor.private", "sensor.lounge", "climate.not_a_sensor"
    ]
    settings = dashboard_settings(options, lambda entity: entity != "sensor.private")["settings"]
    assert settings[CONF_DASHBOARD_ROOM_TEMPERATURES] == ["sensor.lounge"]


def test_tap_to_talk_target_is_a_readable_script_button_automation_or_scene() -> None:
    """The orb and Talk run what the household chose; anything else is left out, so Assist is the fallback."""
    def talk(value):
        return dashboard_settings({CONF_DASHBOARD: True, CONF_DASHBOARD_TALK: value}, lambda e: e != "script.private")[
            "settings"][CONF_DASHBOARD_TALK]

    assert talk("script.wake_kitchen") == ["script.wake_kitchen"]
    assert talk("button.wake") == ["button.wake"]
    assert talk("automation.wake") == ["automation.wake"]
    assert talk("scene.wake") == ["scene.wake"]
    assert talk("light.kitchen") == []
    assert talk("script.private") == []
    assert talk(None) == []


def test_dashboard_reports_how_many_live_pictures_to_open() -> None:
    """The number of live pictures is a count, not an entity, and has a sane default."""
    assert dashboard_settings({CONF_DASHBOARD: True}, lambda _: True)["settings"][CONF_DASHBOARD_CAMERAS] \
        == DEFAULT_DASHBOARD_CAMERAS
    assert dashboard_settings({CONF_DASHBOARD: True, CONF_DASHBOARD_CAMERAS: 9}, lambda _: True)["settings"][
        CONF_DASHBOARD_CAMERAS] == 9
    assert dashboard_settings({CONF_DASHBOARD: True, CONF_DASHBOARD_CAMERAS: 0}, lambda _: True)["settings"][
        CONF_DASHBOARD_CAMERAS] == DEFAULT_DASHBOARD_CAMERAS
    assert dashboard_settings({CONF_DASHBOARD: True, CONF_DASHBOARD_CAMERAS: 99}, lambda _: True)["settings"][
        CONF_DASHBOARD_CAMERAS] == 20


def test_dashboard_groups_preserve_order_and_hide_private_headings() -> None:
    result = dashboard_settings({
        CONF_DASHBOARD: True,
        CONF_DASHBOARD_GROUPS: {
            "lights": [
                {"title": "Private room", "entities": ["light.private"]},
                {"title": "Downstairs", "entities": ["light.hall", "light.private_two", "light.kitchen"]},
            ],
            "devices": [],
        },
    }, lambda entity: "private" not in entity)

    assert result["settings"]["dashboard_groups"] == {
        "lights": [{"title": "Downstairs", "entities": ["light.hall", "light.kitchen"]}],
        "devices": [],
    }
    assert "group_revisions" not in result


async def test_dashboard_registration_owns_only_its_new_panel(hass: HomeAssistant, monkeypatch) -> None:
    from homeassistant.components import panel_custom

    entry = MockConfigEntry(domain=DOMAIN, options={CONF_DASHBOARD: True}, title="Sentient")
    entry.add_to_hass(hass)
    hass.config.components.add("frontend")
    hass.data[DOMAIN] = {}
    original = object()
    conflict = object()
    panels = {"sentient-command": original, URL_PATH: conflict}
    hass.data[frontend.DATA_PANELS] = panels

    async def register(_, **kwargs):
        panels[kwargs["frontend_url_path"]] = kwargs

    async def integration(*_):
        return SimpleNamespace(version="1.27.0")

    monkeypatch.setattr(panel_custom, "async_register_panel", register)
    monkeypatch.setattr(frontend, "async_remove_panel", lambda _, path: panels.pop(path))
    monkeypatch.setattr("homeassistant.loader.async_get_integration", integration)

    await async_register_dashboard(hass, entry)
    assert panels[URL_PATH] is conflict
    assert panels["sentient-command"] is original

    panels.pop(URL_PATH)
    await async_register_dashboard(hass, entry)
    assert panels[URL_PATH]["sidebar_title"] == "Sentient Dashboard"
    assert panels[URL_PATH]["webcomponent_name"] == "sentient-dashboard-card"
    assert not panels[URL_PATH]["require_admin"]

    hass.config_entries.async_update_entry(entry, options={CONF_DASHBOARD: False})
    await async_register_dashboard(hass, entry)
    unregister_dashboard(hass, entry)
    assert panels == {"sentient-command": original}


async def test_dashboard_settings_command_tracks_current_options(hass: HomeAssistant, hass_ws_client) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []},
        options={CONF_DASHBOARD: True, "briefing_weather": "weather.roof"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "sentient/dashboard"})
    result = await client.receive_json()
    assert result["success"]
    assert result["result"]["settings"]["briefing_weather"] == ["weather.roof"]

    hass.config_entries.async_update_entry(entry, options={CONF_DASHBOARD: False})
    await hass.async_block_till_done()
    await client.send_json({"id": 2, "type": "sentient/dashboard"})
    assert (await client.receive_json())["result"] == {"enabled": False}


async def test_dashboard_editor_saves_independent_sections_and_checks_admin_and_revision(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={CONF_DASHBOARD: True, "persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    admin = await hass_ws_client(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)

    async def save(client, index, section, groups, revision=None):
        await client.send_json({
            "id": index, "type": "sentient/dashboard/save_groups", "section": section,
            "groups": groups, "revision": group_revision(None) if revision is None else revision,
        })
        return await client.receive_json()

    lights = [{"title": "Hall", "entities": ["light.hall"]}]
    devices = [{"title": "Plugs", "entities": ["switch.landing"]}]
    assert (await save(reader, 1, "lights", lights))["error"]["code"] == "unauthorized"
    assert (await save(admin, 1, "lights", devices))["error"]["code"] == "invalid_group"
    assert (await save(admin, 2, "lights", [*lights, *lights]))["error"]["code"] == "invalid_group"
    light_revision = (await save(admin, 3, "lights", lights))["result"]["revision"]
    device_revision = (await save(admin, 4, "devices", devices))["result"]["revision"]
    assert (await save(admin, 5, "lights", []))["error"]["code"] == "layout_changed"
    assert (await save(admin, 6, "lights", [], light_revision))["success"]
    assert (await save(admin, 7, "devices", None, device_revision))["success"]
    await hass.async_block_till_done()

    await admin.send_json({"id": 8, "type": "sentient/dashboard"})
    result = (await admin.receive_json())["result"]
    assert result["settings"]["dashboard_groups"] == {"lights": []}
    assert result["group_revisions"] == {"lights": group_revision([]), "devices": group_revision(None)}
    assert entry.options["persona"] == "Nova"
    assert (await save(admin, 9, "lights", None, result["group_revisions"]["lights"]))["success"]
    assert entry.options[CONF_DASHBOARD_GROUPS] == {}


def test_tile_list_is_checked_before_it_is_saved() -> None:
    """Built-in tiles can be hidden or renamed; new ones need a name and what they follow; nine at most."""
    builtin = {"id": "lights", "type": "builtin"}
    room = {"id": "lounge", "type": "area", "title": "Living room", "area": "Living Room", "icon": "mdi:sofa"}
    chosen = {"id": "garage_kit", "type": "entities", "title": "Garage", "entities": ["switch.compressor"]}
    validate_tiles([builtin, room, chosen, {"id": "kitchen", "area": "Cucina", "title": "Cucina"}])
    for bad in (
        [],
        [{**builtin, "id": f"x{n}", "type": "area", "title": "R", "area": "A"} for n in range(10)],
        [builtin, builtin],
        [{"id": "garage", "type": "builtin"}],
        [{"id": "lights", "type": "area", "title": "Lights", "area": "Hall"}],  # a built-in name is taken
        [{**room, "title": ""}],
        [{**room, "area": ""}],
        [{**chosen, "entities": []}],
        [{**chosen, "area": "Hall"}],
        [{**room, "entities": ["light.a"]}],
        [{**builtin, "area": "Hall"}],  # only the Kitchen tile takes a room
        [{**room, "icon": "sofa"}],
        [{**room, "id": "Not Valid"}],
    ):
        try:
            validate_tiles(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_saved_tiles_reach_the_card_without_entities_the_viewer_may_not_read() -> None:
    tiles = [
        {"id": "security", "type": "builtin", "title": "Safe", "secret": "x"},
        {"id": "garage", "type": "entities", "title": "Garage", "entities": ["switch.pump", "camera.private"]},
        {"id": "lounge", "type": "area", "area": "Living Room", "title": "Living room"},
        "junk",
    ]
    result = dashboard_settings({CONF_DASHBOARD: True, CONF_DASHBOARD_TILES: tiles}, lambda e: e != "camera.private",
                                can_edit=True)
    assert result["settings"]["dashboard_tiles"] == [
        {"id": "security", "type": "builtin", "title": "Safe"},
        {"id": "garage", "type": "entities", "title": "Garage", "entities": ["switch.pump"]},
        {"id": "lounge", "type": "area", "title": "Living room", "area": "Living Room"},
    ]
    assert result["tiles_revision"] == group_revision(tiles)
    assert "dashboard_tiles" not in dashboard_settings({CONF_DASHBOARD: True}, lambda _: True)["settings"]
    assert "tiles_revision" not in dashboard_settings({CONF_DASHBOARD: True, CONF_DASHBOARD_TILES: tiles}, lambda _: True)


async def test_tile_editor_saves_for_admins_only_and_checks_the_revision(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={CONF_DASHBOARD: True, "persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    admin = await hass_ws_client(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)

    async def save(client, index, tiles, revision=None):
        await client.send_json({"id": index, "type": "sentient/dashboard/save_tiles", "tiles": tiles,
                                "revision": group_revision(None) if revision is None else revision})
        return await client.receive_json()

    tiles = [{"id": "lights"}, {"id": "lounge", "type": "area", "title": "Living room", "area": "Living Room"}]
    assert (await save(reader, 1, tiles))["error"]["code"] == "unauthorized"
    assert (await save(admin, 2, [{"id": "lounge", "type": "area", "title": "R"}]))["error"]["code"] == "invalid_tile"
    revision = (await save(admin, 3, tiles))["result"]["revision"]
    assert (await save(admin, 4, []))["error"]["code"] == "layout_changed"  # someone else saved meanwhile
    await hass.async_block_till_done()
    assert entry.options[CONF_DASHBOARD_TILES][1]["area"] == "Living Room" and entry.options["persona"] == "Nova"

    await admin.send_json({"id": 5, "type": "sentient/dashboard"})
    result = (await admin.receive_json())["result"]
    assert result["settings"]["dashboard_tiles"][0] == {"id": "lights", "type": "builtin"}
    assert result["tiles_revision"] == revision
    assert (await save(admin, 6, None, revision))["success"]  # back to the default tiles
    await hass.async_block_till_done()
    assert CONF_DASHBOARD_TILES not in entry.options
