"""The optional dashboard has its own URL and a permission-filtered settings view."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from homeassistant.components import frontend
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.sentient.const import (
    CONF_DASHBOARD,
    CONF_DASHBOARD_ALARM,
    CONF_DASHBOARD_CAMERAS,
    CONF_DASHBOARD_ROOM_TEMPERATURES,
    CONF_DASHBOARD_GROUPS,
    CONF_DASHBOARD_HOUSE,
    CONF_DASHBOARD_HOUSE_CAMERAS,
    CONF_DASHBOARD_HOUSE_PLAN,
    CONF_DASHBOARD_TALK,
    CONF_DASHBOARD_TILES,
    DEFAULT_DASHBOARD_CAMERAS,
    DOMAIN,
    HOUSE_PARTS,
)
from custom_components.sentient.dashboard import (
    FURNITURE,
    URL_PATH,
    _shown_plan,
    async_register_dashboard,
    clean_plan,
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


HOUSE_PLAN = {
    "floors": [{"id": "f0", "name": "Ground floor"}],
    "rooms": [
        {"id": "r0", "name": "Kitchen", "f": 0, "r": [0, 0, 4, 3], "kind": "kitchen", "area": "kitchen"},
        {"id": "r1", "name": "Kitchen", "f": 0, "r": [4, 0, 6, 2], "kind": "kitchen", "of": "r0"},
        {"id": "r2", "name": "Garden", "f": 0, "r": [0, 3, 6, 9], "kind": "garden", "out": 1},
    ],
    "openings": [{"id": "o0", "name": "Back door", "room": "r0", "side": "S", "at": 0.5, "w": 0.9, "door": 1,
                  "sensor": "binary_sensor.back_door"}],
    "stairs": [], "items": [{"id": "x0", "name": "Shed", "kind": "shed", "f": 0, "r": [1, 5, 3, 7]}],
    "places": {"light.island": {"room": "r1", "p": [0.5, 0.25]}},
}


def test_house_layout_keeps_only_what_a_layout_holds():
    plan = clean_plan({**HOUSE_PLAN, "note": "extra", "rooms": [{**HOUSE_PLAN["rooms"][0], "script": "x"}, *HOUSE_PLAN["rooms"][1:]]})
    assert plan == HOUSE_PLAN
    # a lamp left in a room that has since been taken away goes back to where its area puts it
    assert clean_plan({**HOUSE_PLAN, "places": {"light.a": {"room": "gone", "p": [0, 0]}}})["places"] == {}


def test_a_light_can_be_in_more_than_one_room():
    room = {"id": "r3", "name": "Den", "f": 0, "r": [6, 0, 8, 3], "kind": "plain"}
    part = {**room, "id": "r3b", "r": [8, 0, 9, 3], "of": "r3"}
    plan = {**HOUSE_PLAN, "rooms": [*HOUSE_PLAN["rooms"], room, part]}
    place = {"room": "r3", "p": [0.5, 0.25]}
    also = [{"room": "r0", "p": [0.5, 0.5]}, {"room": "r2", "p": [0.1, 0.9]}]

    def kept(place, entity="light.island"):
        return clean_plan({**plan, "places": {entity: place}})["places"].get(entity)

    assert kept({**place, "also": also}) == {**place, "also": also}
    assert clean_plan(clean_plan({**plan, "places": {"light.island": {**place, "also": also}}}))["places"]["light.island"]["also"] == also
    # each room once, however it is written, and only its place is kept
    again = [{"room": "r3", "p": [0, 0]}, {"room": "r3b", "p": [0, 0]}, {**also[0], "script": "x"}, also[0]]
    assert kept({**place, "also": again}) == {**place, "also": also[:1]}
    # a room taken away takes only its own place with it, even when it was the first
    assert kept({**place, "also": [{"room": "gone", "p": [0, 0]}]}) == place
    assert kept({"room": "gone", "p": [0, 0], "also": also}) == {**also[0], "also": also[1:]}
    # a camera is in one place
    view = {"aim": 90, "h": 2.4, "wide": 90, "far": 5}
    assert "also" not in kept({**place, **view, "also": also}, "camera.yard")
    for bad in ("r0", ["r0"], [{"room": "r0"}], [{"room": "r0", "p": [2, 0]}], [also[0]] * 61):
        with pytest.raises(ValueError):
            kept({**place, "also": bad})


def test_house_layout_takes_every_piece_at_the_size_it_is_added_at():
    # 1 Jan 2027: a wall tablet is 45 mm deep, and saving one said "That isn’t a house layout."
    drawn = (Path(__file__).parents[1] / "custom_components/sentient/frontend")
    sizes = {}
    for name in ("furniture", "machines", "decor"):
        source = (drawn / f"sentient-dashboard-house-{name}.js").read_text(encoding="utf-8")
        sizes.update({kind: (float(w), float(d)) for kind, w, d in re.findall(r'^\s*(\w+):\s*\["[^"]+",\s*([\d.]+),\s*([\d.]+),', source, re.M)})
    assert sizes["walltablet"] == (.4, .045) and len(sizes) > 100
    room = HOUSE_PLAN["rooms"][0]
    x, z = room["r"][:2]
    for turned in (False, True):
        items = [{"id": f"p{i}", "kind": kind, "f": room["f"], "r": [x + 1, z + 1, x + 1 + (d if turned else w), z + 1 + (w if turned else d)]}
                 for i, (kind, (w, d)) in enumerate(sizes.items()) if kind in FURNITURE]
        assert len(clean_plan({**HOUSE_PLAN, "items": items})["items"]) == len(items)


def test_house_layout_keeps_furniture_and_the_room_it_belongs_to():
    sofa = {"id": "s", "kind": "sofa", "f": 0, "r": [0, 0, 2, 1], "turn": 3}
    lamp = {"light.island": {"room": "r1", "p": [0.5, 0.25], "area": "kitchen"}}
    rooms = [{**HOUSE_PLAN["rooms"][0], "own": 1}, *HOUSE_PLAN["rooms"][1:]]
    plan = {**HOUSE_PLAN, "rooms": rooms, "items": [*HOUSE_PLAN["items"], sofa], "places": lamp}
    assert clean_plan({**plan, "items": [*HOUSE_PLAN["items"], {**sofa, "script": "x"}]}) == plan
    for wrong in ({"turn": 8}, {"turn": "x"}, {"kind": "throne"}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "items": [{**sofa, **wrong}]})


def test_house_layout_preserves_new_furniture_room_part_and_a_concave_garden():
    furniture = ["woodfence", "picket", "gardenbench", "hutch", "footstool", "cot", "stonewall", "flowerplanter", "wheeliebin", "trampoline", "gardenswing", "shoerack", "coatstand", "laundrybasket", "kitchenbin",
                 "metalrail", "hedge", "greenhouse", "picnictable"]
    items = [{"id": f"new{i}", "kind": kind, "f": 0, "r": [0, 4, 1, 5], "turn": 1}
             for i, kind in enumerate(furniture)]
    garden = {**HOUSE_PLAN["rooms"][2], "shape": [[0, 0], [1, 0], [.8, .5], [1, 1], [0, 1]]}
    part = {**HOUSE_PLAN["rooms"][0], "id": "extension", "kind": "none", "of": HOUSE_PLAN["rooms"][0]["id"]}
    part.pop("area", None)
    plan = {**HOUSE_PLAN, "rooms": [*HOUSE_PLAN["rooms"][:2], garden, part], "items": items}
    assert clean_plan(plan) == plan
    with pytest.raises(ValueError):
        clean_plan({**plan, "rooms": [*plan["rooms"][:2], {**garden, "shape": [[0, 0]] * 17}, part]})


def test_house_outline_validates_new_shapes_without_discarding_an_older_saved_layout():
    from math import cos, sin, tau

    def plan(points):
        return {**HOUSE_PLAN, "rooms": [*HOUSE_PLAN["rooms"][:2], {**HOUSE_PLAN["rooms"][2], "shape": points}]}

    def regular(n):
        return [[round(.5 + .45 * cos(i * tau / n), 4), round(.5 + .45 * sin(i * tau / n), 4)] for i in range(n)]

    for shape in (regular(24), [[0, 0], [1, 0], [1, .4], [.6, .4], [.6, 1], [0, 1]],
                  [[0, 0], [.5, 0], [1, 0], [1, 1], [0, 1]]):
        assert clean_plan(plan(shape)) == plan(shape)
        assert clean_plan(clean_plan(plan(shape))) == plan(shape)
    for shape in (regular(25), [[0, 0], [1, 1], [0, 1], [1, 0]], [[0, 0], [1, 0], [.5, 0], [1, 1], [0, 1]],
                  [[0, 0], [1, 0], [1, 1], [.5, 0], [0, 1]], [[0, 0], [1, 0], [1, 0], [0, 1]],
                  [[0, 0], [.5, 0], [1, 0]]):
        with pytest.raises(ValueError):
            clean_plan(plan(shape))
    # The owner can repair a formerly accepted crossing polygon, instead of losing the whole layout.
    legacy = plan([[0, 0], [1, 1], [0, 1], [1, 0]])
    assert _shown_plan(legacy, lambda _id: True) == legacy


def test_house_layout_keeps_its_own_roofs():
    two = {**HOUSE_PLAN, "floors": [*HOUSE_PLAN["floors"], {"id": "f1", "name": "Upstairs"}],
           "rooms": [*HOUSE_PLAN["rooms"], {"id": "r3", "name": "Bedroom", "f": 1, "r": [0, 0, 6, 3], "kind": "bedroom"}]}
    roofs = [{"id": "main", "kind": "gable", "f": 1, "r": [-0.2, -0.2, 6.2, 3.2], "eave": 0.1, "rise": 4.2, "ridge": "x"},
             {"id": "wing", "kind": "gable", "f": 0, "r": [4, 0, 6, 2]},
             {"id": "box", "kind": "flat", "f": 1, "r": [1, 1, 3, 2], "eave": 2.6}]
    assert clean_plan({**two, "roofs": roofs})["roofs"] == roofs
    assert _shown_plan({**two, "roofs": roofs}, lambda _id: True)["roofs"] == roofs
    # none, or an empty list, and the one pitched roof over the top floor is drawn as before
    assert "roofs" not in clean_plan(two) and "roofs" not in clean_plan({**two, "roofs": []})
    # a flat roof has no ridge, and nothing else is kept
    assert clean_plan({**two, "roofs": [{**roofs[2], "rise": 2, "ridge": "z", "colour": "#000000"}]})["roofs"] == [roofs[2]]
    for wrong in ({"kind": "dome"}, {"f": 2}, {"f": None}, {"r": [0, 0, 0.1, 4]}, {"r": [0, 0, 4]}, {"eave": 40}, {"eave": "high"},
                  {"rise": 0}, {"rise": True}, {"ridge": "y"}, {"id": "no good"}):
        with pytest.raises(ValueError):
            clean_plan({**two, "roofs": [{**roofs[0], **wrong}]})
    with pytest.raises(ValueError):
        clean_plan({**two, "roofs": [roofs[0], roofs[0]]})
    with pytest.raises(ValueError):
        clean_plan({**two, "roofs": [{**roofs[2], "id": f"r{i}"} for i in range(25)]})
    with pytest.raises(ValueError):
        clean_plan({**two, "roofs": "pitched"})


def test_house_layout_keeps_a_gardens_shape_heights_steps_and_the_colours_outside():
    yard = {**HOUSE_PLAN["rooms"][2], "shape": [[0, 0], [1, 0], [0.7, 1], [0, 1]], "floor": {"is": "paving", "colour": "#8b8f94"}}
    low = {"id": "r2b", "name": "Garden", "f": 0, "r": [0, 6, 6, 9], "kind": "garden", "of": "r2", "out": 1, "up": -0.6}
    flights = [{"id": "s1", "f": 0, "r": [0, 0, 1, 2], "up": "S", "leg": 2}, {"id": "s2", "f": 0, "r": [1, 0, 2, 2], "up": "N"}]
    plan = {**HOUSE_PLAN, "rooms": [*HOUSE_PLAN["rooms"][:2], yard, low], "stairs": flights,
            "items": [*HOUSE_PLAN["items"], {"id": "st", "name": "Steps", "kind": "steps", "f": 0, "r": [4, 6, 5, 6.7]}],
            "outside": {"walls": {"colour": "#a8553c", "is": "bricks"}, "roof": {"colour": "#4a4f5c"}}}
    assert clean_plan(plan) == plan
    # only a garden has a shape and a height, and carpet is not for outdoors
    kitchen = clean_plan({**plan, "rooms": [{**plan["rooms"][0], "shape": yard["shape"], "up": 1}, *plan["rooms"][1:]]})["rooms"][0]
    assert kitchen == plan["rooms"][0]
    assert "outside" not in clean_plan({**plan, "outside": {"chimney": {"colour": "#000000"}}})
    for wrong in ({"shape": [[0, 0], [1, 1]]}, {"shape": [[0, 0], [1, 0], [2, 1]]}, {"shape": "round"}, {"up": 9}, {"up": "x"}, {"floor": {"is": "carpet"}}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "rooms": [*plan["rooms"][:2], {**yard, **wrong}, low]})
    for outside in ("red", {"walls": {"colour": "red"}}, {"walls": {"colour": "#a8553c", "is": "ice"}}, {"roof": "#4a4f5c"}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "outside": outside})
    with pytest.raises(ValueError):
        clean_plan({**plan, "stairs": [{**flights[0], "leg": 3}]})


def test_house_layout_keeps_blinds_kinds_of_door_steps_and_roof_panels():
    window = {"id": "bw", "name": "Window", "room": "r1", "side": "N", "at": 0.5, "w": 1.2, "blind": "roller", "shade": "#d9508a", "cover": "cover.den"}
    garage = {**window, "id": "gd", "name": "Garage", "side": "W", "w": 2.4, "door": 1, "style": "garage", "cover": "cover.garage"}
    for key in ("blind", "shade"):
        del garage[key]
    low = {"id": "low", "name": "Garden", "f": 0, "r": [0, 6, 6, 9], "kind": "garden", "of": "r2", "out": 1, "up": -0.6, "floor": {"is": "asphalt", "colour": "#6b747c"}}
    steps = {"id": "st", "name": "Steps", "kind": "steps", "f": 0, "r": [4, 6, 5, 7], "bend": "curved", "turned": 1, "rail": "both"}
    pieces = [{"id": f"p{i}", "kind": kind, "f": 0, "r": [0, 0, 1, 1]} for i, kind in enumerate(("dishwasher", "fireplace", "mower", "solar", "pergola", "car"))]
    plan = {**HOUSE_PLAN, "rooms": [*HOUSE_PLAN["rooms"], low], "openings": [window, garage], "items": [*HOUSE_PLAN["items"], steps, *pieces],
            "outside": {"solar": {"side": "both"}}}
    kept = clean_plan(plan)
    assert kept == plan
    assert clean_plan(kept) == kept
    # a garage door has no blind at it, a plain window nothing that moves it, and straight steps nothing to turn round
    assert "blind" not in clean_plan({**plan, "openings": [{**garage, "blind": "roller"}]})["openings"][0]
    assert not {"shade", "cover"} & set(clean_plan({**plan, "openings": [{**window, "blind": ""}]})["openings"][0])
    straight = clean_plan({**plan, "items": [{**steps, "bend": ""}]})["items"][0]
    assert "turned" not in straight and straight["rail"] == "both"
    for wrong in ({"blind": "tinfoil"}, {"shade": "red"}, {"cover": "light.den"}, {"door": 1, "style": "trap"}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "openings": [{**window, **wrong}]})
    for wrong in ({"bend": "spiral"}, {"rail": "gold"}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "items": [{**steps, **wrong}]})
    for solar in ("both", {"side": "left"}, {"side": None}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "outside": {"solar": solar}})
    # what moves it is not told to somebody who may not see it
    seen = _shown_plan(plan, lambda entity: entity != "cover.den")
    assert "cover" not in seen["openings"][0] and seen["openings"][0]["uncover"] == 1
    assert seen["openings"][1]["cover"] == "cover.garage"


def test_house_layout_keeps_cameras_gates_and_shed_doors():
    view = {"aim": 200, "h": 2.4, "wide": 90, "far": 6.5}
    yard = next(room["id"] for room in HOUSE_PLAN["rooms"] if room.get("out"))
    plan = {**HOUSE_PLAN, "items": [*HOUSE_PLAN["items"], {"id": "hut", "name": "Hut", "kind": "shed", "f": 0, "r": [0, 5, 2, 7]}],
            "openings": [*HOUSE_PLAN["openings"], {"id": "g", "name": "Gate", "room": yard, "side": "S", "at": 0.5, "w": 1.0, "door": 1, "sensor": "binary_sensor.gate"},
                         {"id": "s", "name": "Shed door", "room": "hut", "side": "E", "at": 0.5, "w": 0.8, "door": 1}],
            "places": {"camera.yard": {"room": yard, "p": [0.5, 0.0], "area": "yard", **view}}}
    assert clean_plan(plan) == plan
    for bad in ({**view, "wide": 900}, {**view, "far": "x"}, {"aim": 1}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "places": {"camera.yard": {"room": yard, "p": [0.5, 0.0], **bad}}})
    two = {**view, "lenses": "above", "aim2": 20, "wide2": 100, "tilt2": 45}  # two lenses in one picture
    assert clean_plan(plan := {**plan, "places": {"camera.yard": {"room": yard, "p": [0.5, 0.0], **two}}}) == plan
    for bad in ({**two, "lenses": "round"}, {**view, "lenses": "above"}, {**two, "tilt2": 120}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "places": {"camera.yard": {"room": yard, "p": [0.5, 0.0], **bad}}})
    with pytest.raises(ValueError):  # a door can't be in a trampoline
        clean_plan({**plan, "items": [{**plan["items"][-1], "kind": "round"}]})


def test_house_layout_keeps_gates_and_what_is_hidden():
    door = HOUSE_PLAN["openings"][0]
    openings = [{**door, "gate": 1}, {**door, "id": "o1", "gate": 0},
                {key: value for key, value in {**door, "id": "o2", "unwired": 1}.items() if key != "sensor"}]
    plan = {**HOUSE_PLAN, "openings": openings, "hidden": ["switch.child_lock", "camera.yard"]}
    assert clean_plan(plan) == plan
    # only a door can be a gate, a sensor picked by hand wins over "none", and nothing hidden leaves no trace
    window = {**door, "id": "o3", "door": 0, "gate": 1, "unwired": 1}
    kept = clean_plan({**HOUSE_PLAN, "openings": [window], "hidden": []})
    assert "gate" not in kept["openings"][0] and "unwired" not in kept["openings"][0] and "hidden" not in kept
    assert clean_plan({**plan, "hidden": ["switch.a", "switch.a"]})["hidden"] == ["switch.a"]
    for wrong in ("switch.a", ["<img>"], [1], [f"switch.s{n}" for n in range(401)]):
        with pytest.raises(ValueError):
            clean_plan({**plan, "hidden": wrong})


def test_house_layout_keeps_what_each_piece_works_with_and_the_way_it_faces():
    tv = {"id": "tv", "kind": "tv", "f": 0, "r": [0.0, 0.0, 1.0, 0.4]}
    camera = {"room": "r0", "p": [0.5, 0.0], "aim": 180, "h": 2.4, "wide": 90, "far": 5}
    plan = {**HOUSE_PLAN, "items": [{**tv, "device": "media_player.den", "start": "script.tv_on"}, {**tv, "id": "t2", "undevice": 1}],
            "places": {"camera.yard": {**camera, "tilt": 35}}, "north": 185.0,
            "hidden": ["sensor.tv_power", "media_player.den"]}
    assert clean_plan(plan) == plan
    kept = clean_plan({**plan, "north": 360, "items": [{**tv, "device": "media_player.den", "undevice": 1}], "places": {"camera.yard": camera}})
    assert kept["north"] == 0 and "undevice" not in kept["items"][0] and "tilt" not in kept["places"]["camera.yard"]
    assert "north" not in clean_plan({**plan, "north": None})
    for wrong in ({"north": 361}, {"north": "S"}, {"north": True}, {"items": [{**tv, "device": "lock.front"}]}, {"items": [{**tv, "device": ["switch.a"]}]},
                  {"items": [{**tv, "start": "media_player.den"}]}, {"items": [{**tv, "start": "<img>"}]}, {"places": {"camera.yard": {**camera, "tilt": 91}}}):
        with pytest.raises(ValueError):
            clean_plan({**plan, **wrong})
    # an entity somebody may not read isn't named, and nothing else is looked for in its place
    options = {CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True, CONF_DASHBOARD_HOUSE_PLAN: plan}
    shown = dashboard_settings(options, lambda entity: entity not in ("media_player.den", "script.tv_on"))["settings"]["house"]["plan"]
    assert shown["items"][0] == {**tv, "undevice": 1} and shown["hidden"] == ["sensor.tv_power"]


def test_house_layout_keeps_floors_walls_and_who_may_use_what():
    photo = {"is": "photo", "photo": "0123456789abcdef0123456789abcdef", "size": 2.5}
    room = {**HOUSE_PLAN["rooms"][0], "floor": {"is": "herringbone", "colour": "#aa8866"}, "walls": photo}
    kettle = {"id": "k", "kind": "kettle", "f": 0, "r": [0.0, 0.0, 0.3, 0.3], "device": "switch.kettle"}
    plan = {**HOUSE_PLAN, "rooms": [room, *HOUSE_PLAN["rooms"][1:]], "items": [kettle], "steady": ["light.porch", "switch.fridge"], "guests": ["light.porch"]}
    kept = clean_plan(plan)
    assert kept["rooms"][0]["floor"] == room["floor"] and kept["rooms"][0]["walls"] == photo
    assert kept["items"][0]["kind"] == "kettle" and kept["items"][0]["device"] == "switch.kettle"
    assert kept["steady"] == plan["steady"] and kept["guests"] == ["light.porch"]
    # nothing chosen leaves nothing behind, and a guest list that was emptied on purpose stays empty
    bare = clean_plan({**plan, "rooms": [{**room, "floor": None, "walls": {}}, *HOUSE_PLAN["rooms"][1:]], "guests": []})
    assert "floor" not in bare["rooms"][0] and "walls" not in bare["rooms"][0] and bare["guests"] == []
    for wrong in ({"floor": "tiles"}, {"floor": {"is": "lava"}}, {"floor": {"is": "tiles", "colour": "red"}}, {"walls": {"is": "photo", "photo": "../secrets"}},
                  {"walls": {"is": "photo", "photo": photo["photo"], "size": 0}}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "rooms": [{**room, **wrong}, *HOUSE_PLAN["rooms"][1:]]})
    for wrong in ({"steady": "light.porch"}, {"guests": ["<img>"]}, {"guests": [3]}):
        with pytest.raises(ValueError):
            clean_plan({**plan, **wrong})
    options = {CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True, CONF_DASHBOARD_HOUSE_PLAN: plan}
    shown = dashboard_settings(options, lambda entity: entity != "light.porch")["settings"]["house"]["plan"]
    assert shown["steady"] == ["switch.fridge"] and shown["guests"] == []


@pytest.mark.parametrize("name", ["working", "replay", "ground", "power", "sun", *HOUSE_PARTS])
async def test_each_part_of_the_house_view_has_its_own_switch(hass: HomeAssistant, hass_ws_client, name: str) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True, CONF_DASHBOARD_HOUSE_PLAN: HOUSE_PLAN, "energy_price": 24.5, "energy_currency": "GBP"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client, runtime = await hass_ws_client(hass), entry.runtime_data

    async def house(number: int) -> dict:
        await client.send_json({"id": number, "type": "sentient/dashboard"})
        return (await client.receive_json())["result"]["settings"]["house"]

    before = await house(1)
    assert before[name] is True and before["tariff"] == {"price": pytest.approx(0.245), "code": "GBP", "symbol": "£"}
    hass.config_entries.async_update_entry(entry, options={**entry.options, f"sentient_dashboard_house_{name}": False})
    await hass.async_block_till_done()
    after = await house(2)
    assert entry.runtime_data is runtime  # nothing else is restarted for it
    assert after[name] is False and after["plan"] == HOUSE_PLAN  # the layout, with every choice in it, is kept
    assert ("tariff" in after) is (name != "power")
    assert [key for key in ("working", "replay", "ground", "power", "sun", "cameras", *HOUSE_PARTS) if after[key] is not before[key]] == [name]


def test_the_new_house_look_is_off_until_it_is_switched_on():
    options = {CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True, CONF_DASHBOARD_HOUSE_PLAN: HOUSE_PLAN}
    for value, shown in ((None, False), (False, False), (True, True)):
        house = dashboard_settings({**options, **({} if value is None else {"sentient_dashboard_house_solid": value})}, lambda _id: True)["settings"]["house"]
        assert house["solid"] is shown and house["plan"] == HOUSE_PLAN


def test_house_hidden_list_names_only_what_someone_can_see():
    options = {CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True, CONF_DASHBOARD_HOUSE_PLAN: {**HOUSE_PLAN, "hidden": ["switch.mine", "switch.secret"]}}
    shown = dashboard_settings(options, lambda entity_id: entity_id != "switch.secret")["settings"]["house"]["plan"]
    assert shown["hidden"] == ["switch.mine"]


def test_house_furniture_is_the_same_list_on_both_sides():
    source = (Path(__file__).parent.parent / "custom_components/sentient/frontend/sentient-dashboard-house-furniture.js").read_text(encoding="utf-8")
    drawn = re.findall(r'^  (\w+):\["[A-Z]', source.split("export const FURNITURE")[1].split("export const isFurniture")[0], re.M)
    machines = (Path(__file__).parent.parent / "custom_components/sentient/frontend/sentient-dashboard-house-machines.js").read_text(encoding="utf-8")
    drawn += re.findall(r'^    (\w+):\["[A-Z]', machines, re.M)
    decor = (Path(__file__).parent.parent / "custom_components/sentient/frontend/sentient-dashboard-house-decor.js").read_text(encoding="utf-8")
    drawn += re.findall(r'^    (\w+):\["[A-Z]', decor, re.M)
    assert sorted(drawn) == sorted(FURNITURE)


@pytest.mark.parametrize("change", [
    {"floors": []},
    {"rooms": HOUSE_PLAN["rooms"][2:]},                                                   # a floor with only a garden
    {"rooms": [{**HOUSE_PLAN["rooms"][0], "r": [0, 0, 0, 3]}]},                           # no width
    {"rooms": [{**HOUSE_PLAN["rooms"][0], "r": [0, 0, float("nan"), 3]}]},
    {"rooms": [{**HOUSE_PLAN["rooms"][0], "f": 1}]},
    {"rooms": [{**HOUSE_PLAN["rooms"][0], "kind": "<b>"}]},
    {"rooms": [HOUSE_PLAN["rooms"][0], HOUSE_PLAN["rooms"][0]]},                          # one id twice
    {"rooms": [{**HOUSE_PLAN["rooms"][0], "of": "r0"}]},                                  # a part of itself
    {"openings": [{**HOUSE_PLAN["openings"][0], "room": "r9"}]},
    {"openings": [{**HOUSE_PLAN["openings"][0], "sensor": "<img>"}]},
    {"items": [{"id": f"x{n}", "name": "Box", "kind": "box", "f": 0, "r": [0, 0, 1, 1]} for n in range(401)]},
    {"places": {"light.a": {"room": "r0", "p": [2, 0]}}},
    {"places": []},
    {"rooms": "none"},
])
def test_house_layout_refuses_a_damaged_one(change):
    if change == {"places": []}:
        assert clean_plan({**HOUSE_PLAN, **change})["places"] == {}  # nothing placed by hand
        return
    with pytest.raises(ValueError):
        clean_plan({**HOUSE_PLAN, **change})


def test_house_view_is_sent_only_when_it_is_on():
    options = {CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE_PLAN: HOUSE_PLAN}
    assert "house" not in dashboard_settings(options, lambda _id: True)["settings"]
    assert "house_revision" not in dashboard_settings(options, lambda _id: True, can_edit=True)

    options[CONF_DASHBOARD_HOUSE] = True
    result = dashboard_settings(options, lambda _id: True, can_edit=True)
    assert result["settings"]["house"] == {
        "plan": HOUSE_PLAN, "cameras": True, "outdoor": [], "working": True, "replay": True, "ground": True, "power": True, "sun": True, "solid": False,
        **dict.fromkeys(HOUSE_PARTS, True)}
    assert result["house_revision"] == group_revision(HOUSE_PLAN)
    assert "house_revision" not in dashboard_settings(options, lambda _id: True)

    # the areas picked as outside go with it, so the model never makes a storey of them
    outside = dashboard_settings({**options, "outdoor_areas": ["yard", "porch", 3]}, lambda _id: True)["settings"]["house"]
    assert outside["outdoor"] == ["yard", "porch"]

    # the cameras on it have a switch of their own, which leaves the layout as it is
    hidden = dashboard_settings({**options, CONF_DASHBOARD_HOUSE_CAMERAS: False}, lambda _id: True)["settings"]["house"]
    assert hidden["cameras"] is False and hidden["plan"] == HOUSE_PLAN

    # and each of the parts drawn over it can be switched off without touching the rest
    for part, key in HOUSE_PARTS.items():
        house = dashboard_settings({**options, key: False}, lambda _id: True)["settings"]["house"]
        assert [name for name in HOUSE_PARTS if not house[name]] == [part] and house["plan"] == HOUSE_PLAN

    # someone who may not read an entity isn't told of it by the layout either
    shown = dashboard_settings(options, lambda entity: entity != "binary_sensor.back_door" and entity != "light.island")
    plan = shown["settings"]["house"]["plan"]
    assert "sensor" not in plan["openings"][0] and plan["places"] == {} and plan["rooms"] == HOUSE_PLAN["rooms"]

    # nothing drawn yet, or something unusable kept: the view makes its own from the rooms
    for kept in (None, {"rooms": []}, "x"):
        assert dashboard_settings({**options, CONF_DASHBOARD_HOUSE_PLAN: kept}, lambda _id: True)["settings"]["house"]["plan"] is None


async def test_house_layout_is_saved_by_administrators_only(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={CONF_DASHBOARD: True, "persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    admin = await hass_ws_client(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    count = 0

    async def save(client, plan, revision):
        nonlocal count
        count += 1
        await client.send_json({"id": count, "type": "sentient/dashboard/save_house", "plan": plan, "revision": revision})
        return await client.receive_json()

    nothing = group_revision(None)
    assert (await save(admin, HOUSE_PLAN, nothing))["error"]["code"] == "not_enabled"
    runtime = entry.runtime_data
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_DASHBOARD_HOUSE: True})
    await hass.async_block_till_done()
    assert entry.runtime_data is runtime  # a dashboard setting: Sentient isn't restarted for it

    changed = async_capture_events(hass, "sentient_dashboard_settings_changed")
    assert (await save(reader, HOUSE_PLAN, nothing))["error"]["code"] == "unauthorized"
    assert (await save(admin, {"rooms": []}, nothing))["error"]["code"] == "invalid_layout"
    revision = (await save(admin, HOUSE_PLAN, nothing))["result"]["revision"]
    await hass.async_block_till_done()
    assert entry.options[CONF_DASHBOARD_HOUSE_PLAN] == HOUSE_PLAN and entry.options["persona"] == "Nova"
    assert len(changed) == 1 and entry.runtime_data is runtime
    assert (await save(admin, None, nothing))["error"]["code"] == "layout_changed"  # someone else saved meanwhile

    # switched off, the layout stays for when it is switched on again
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_DASHBOARD_HOUSE: False})
    await hass.async_block_till_done()
    assert entry.options[CONF_DASHBOARD_HOUSE_PLAN] == HOUSE_PLAN
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_DASHBOARD_HOUSE: True})
    await hass.async_block_till_done()
    assert (await save(admin, None, revision))["success"]  # back to the layout made from the rooms
    await hass.async_block_till_done()
    assert CONF_DASHBOARD_HOUSE_PLAN not in entry.options

    # the layout that save replaced is kept as a restore point, for administrators only
    await admin.send_json({"id": 90, "type": "sentient/dashboard/house_history"})
    points = (await admin.receive_json())["result"]["points"]
    assert [point["plan"] for point in points] == [HOUSE_PLAN]
    assert points[0]["rooms"] == len(HOUSE_PLAN["rooms"]) and points[0]["saved_at"]
    await reader.send_json({"id": 91, "type": "sentient/dashboard/house_history"})
    assert (await reader.receive_json())["error"]["code"] == "unauthorized"


async def test_joined_garden_fence_setting_survives_saving_and_reopening(hass: HomeAssistant, hass_ws_client):
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        CONF_DASHBOARD: True, CONF_DASHBOARD_HOUSE: True,
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    plan = {
        "floors": [{"id": "f", "name": "Ground"}],
        "rooms": [
            {"id": "house", "name": "House", "kind": "none", "f": 0, "r": [0, 0, 4, 3]},
            {"id": "yard", "name": "Garden", "kind": "garden", "f": 0, "r": [0, 3, 4, 5], "out": 1, "unfenced": 1},
            {"id": "part", "name": "Garden", "kind": "garden", "f": 0, "r": [0, 5, 4, 8], "out": 1, "of": "yard"},
        ],
        "openings": [{"id": "gate", "name": "Gate", "room": "part", "side": "S", "at": .5, "w": 1, "door": 1, "gate": 1}],
        "items": [{"id": "fence", "kind": "woodfence", "f": 0, "r": [.1, 6, 1.9, 6.14], "height": 1.2}],
        "stairs": [], "places": {},
    }
    client = await hass_ws_client(hass)
    for parent in (["yard"], {"id": "yard"}, "part", "missing"):
        malformed = {**plan, "rooms": [*plan["rooms"][:2], {**plan["rooms"][2], "of": parent}]}
        await client.send_json_auto_id({"type": "sentient/dashboard/save_house", "revision": group_revision(None), "plan": malformed})
        rejected = await client.receive_json()
        assert rejected["error"]["code"] == "invalid_layout"
    await client.send_json_auto_id({"type": "sentient/dashboard/save_house", "revision": group_revision(None), "plan": plan})
    result = await client.receive_json()
    assert result["success"], result
    await client.close()

    reopened = await hass_ws_client(hass)
    await reopened.send_json_auto_id({"type": "sentient/dashboard"})
    shown = await reopened.receive_json()
    assert shown["result"]["settings"]["house"]["plan"] == plan


def test_precise_garden_levels_keep_the_original_outline_and_gate():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "Living room", "f": 0, "r": [-4, -2, 4, 2], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [-4, 2, 4, 12], "kind": "garden", "out": 1,
             "shape": [[0, 0], [1, 0], [1, 1], [.65, 1], [.65, .3], [.35, .3], [.35, 1], [0, 1]]},
            {"id": "raised", "name": "Garden", "f": 0, "r": [-4, 2, 4, 4], "kind": "garden", "out": 1, "of": "yard", "up": .4},
            {"id": "lowered", "name": "Garden", "f": 0, "r": [1.6, 2, 4, 12], "kind": "garden", "out": 1, "of": "yard", "up": -.8},
        ],
        "openings": [{"id": "gate", "name": "Gate", "room": "yard", "side": "E", "at": .75, "w": 1, "door": 1, "gate": 1}],
        "stairs": [], "items": [], "places": {"camera.gate": {"room": "yard", "p": [1, .75], "h": 2.4, "wide": 90, "far": 5, "aim": 270}},
    }
    assert clean_plan(plan) == plan


def test_staircase_selected_from_two_garden_transitions_keeps_its_handrails():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "Living room", "f": 0, "r": [0, -3, 8, 0], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 0, 8, 10], "kind": "garden", "out": 1},
            {"id": "lower", "name": "Garden", "of": "yard", "f": 0, "r": [0, 5, 8, 10], "kind": "garden", "out": 1, "up": -.8},
            {"id": "raised", "name": "Garden", "of": "yard", "f": 0, "r": [0, 0, 8, 2], "kind": "garden", "out": 1, "up": .4},
        ],
        "openings": [], "stairs": [], "places": {}, "items": [
            {"id": "lowerstep", "name": "Steps", "f": 0, "kind": "steps", "r": [3.5, 5, 4.5, 6.25], "rail": "both"},
            {"id": "upperstep", "name": "Steps", "f": 0, "kind": "steps", "r": [3.5, 2, 4.5, 2.75]},
        ],
    }
    assert clean_plan(plan) == plan


def test_precise_decoration_coordinates_round_trip_without_changing_linked_device():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "main", "name": "Living room", "f": 0, "r": [0, 0, 4, 4], "kind": "none"},
            {"id": "part", "name": "Living room", "f": 0, "r": [4, 0, 7, 4], "kind": "none", "of": "main"},
        ],
        "openings": [], "stairs": [], "places": {}, "items": [
            {"id": "rack", "kind": "shoerack", "f": 0, "r": [4.975, 2.04, 5.825, 2.36], "turn": 1},
            {"id": "tv", "kind": "tv", "f": 0, "r": [.5, .4, 1.9, .8], "device": "media_player.salotto"},
        ],
    }
    assert clean_plan(plan) == plan
    across_join = {**plan, "items": [{**plan["items"][0], "r": [3.575, 2.04, 4.425, 2.36]}, plan["items"][1]]}
    assert clean_plan(across_join) == across_join


def test_joined_rectangular_sections_round_trip_keeps_links_and_room_identity():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "main", "name": "Living room", "f": 0, "r": [0, 0, 8, 4], "kind": "living", "area": "living", "own": 1},
            {"id": "part", "name": "Living room", "f": 0, "r": [4, 4, 8, 7], "kind": "none", "of": "main"},
            {"id": "hall", "name": "Hall", "f": 0, "r": [-4, 0, 0, 4], "kind": "none"},
        ],
        "openings": [
            {"id": "door", "name": "Back door", "room": "main", "side": "E", "at": .5, "w": 1, "door": 1, "sensor": "binary_sensor.back"},
            {"id": "window", "name": "Window", "room": "main", "side": "N", "at": .75, "w": 1, "blind": "roller", "cover": "cover.blind"},
        ],
        "stairs": [],
        "items": [
            {"id": "rack", "kind": "shoerack", "f": 0, "r": [6, 1, 7, 2]},
            {"id": "tv", "kind": "tv", "f": 0, "r": [1, .4, 2.4, .8], "device": "media_player.living"},
        ],
        "places": {
            "camera.hidden": {"room": "main", "p": [.75, .25], "h": 2.4, "wide": 90, "far": 5, "aim": 180,
                              "lenses": "beside", "aim2": 90, "wide2": 75, "tilt2": 35},
            "light.living": {"room": "hall", "p": [.5, .5], "area": "living", "also": [{"room": "main", "p": [.75, .75]}]},
        },
        "hidden": ["camera.hidden", "light.living"],
    }
    assert clean_plan(plan) == plan


def test_inset_garden_levels_and_same_height_patio_preserve_existing_layout():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, -3, 10, 0], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 0, 10, 10], "kind": "garden", "out": 1,
             "shape": [[0, 0], [1, 0], [1, 1], [.65, 1], [.65, .3], [.35, .3], [.35, 1], [0, 1]]},
            {"id": "raised", "name": "Garden", "f": 0, "r": [.5, 4, 2.5, 6], "kind": "garden", "out": 1, "of": "yard", "up": .75,
             "floor": {"is": "decking"}},
            {"id": "patio", "name": "Garden", "f": 0, "r": [7, 4, 9, 6], "kind": "garden", "out": 1, "of": "yard", "up": 0,
             "floor": {"is": "paving"}},
        ],
        "openings": [{"id": "gate", "name": "Gate", "room": "yard", "side": "E", "at": .75,
                      "w": 1, "door": 1, "gate": 1, "sensor": "binary_sensor.back"}],
        "stairs": [], "items": [],
        "places": {"camera.gate": {"room": "yard", "p": [1, .75], "h": 2.4, "wide": 90, "far": 5, "aim": 270}},
    }
    assert clean_plan(plan) == plan


def test_decorative_edge_fence_round_trip_keeps_levels_staircase_and_gate():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, -3, 8, 0], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 0, 8, 8], "kind": "garden", "out": 1},
            {"id": "high", "name": "Garden", "f": 0, "r": [0, 4, 8, 8], "kind": "garden", "out": 1, "of": "yard", "up": .8},
        ],
        "openings": [{"id": "gate", "name": "Gate", "room": "high", "side": "N", "at": .2,
                      "w": 1, "door": 1, "gate": 1, "sensor": "binary_sensor.back"}],
        "stairs": [], "items": [
            {"id": "steps1", "name": "Steps", "kind": "steps", "f": 0, "r": [3.5, 3.5, 4.5, 4.75]},
            {"id": "fence", "kind": "stonewall", "f": 0, "r": [4.75, 4.06, 7.75, 4.31]},
        ], "places": {},
    }
    assert clean_plan(plan) == plan
    shorter = {**plan, "items": [plan["items"][0], {**plan["items"][1], "r": [4.95, 4.06, 6.75, 4.31]}]}
    assert clean_plan(shorter) == shorter


def test_six_practical_decorative_pieces_round_trip_without_device_links():
    kinds = ("cattree", "officechair", "barbecue", "rotaryline", "sunlounger", "waterbutt")
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, 0, 10, 6], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 6, 10, 16], "kind": "garden", "out": 1},
            {"id": "patio", "name": "Garden", "f": 0, "r": [0, 8, 10, 13], "kind": "garden", "out": 1, "of": "yard", "up": .6,
             "floor": {"is": "decking"}},
        ],
        "openings": [], "stairs": [], "places": {},
        "items": [
            {"id": kind, "kind": kind, "f": 0, "r": [i, 1 if i < 2 else 9, i + .65, 1.7 if i < 2 else 9.7], "turn": 1}
            for i, kind in enumerate(kinds)
        ],
    }
    assert clean_plan(plan) == plan


def test_diagonal_decorative_fence_uses_existing_eighth_turn_layout():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, -3, 8, 0], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 0, 8, 8], "kind": "garden", "out": 1},
            {"id": "high", "name": "Garden", "f": 0, "r": [0, 0, 8, 8], "kind": "garden", "out": 1, "of": "yard", "up": .8,
             "shape": [[0, 0], [1, 1], [0, 1]]},
        ],
        "openings": [{"id": "gate", "name": "Gate", "room": "yard", "side": "E", "at": .75,
                      "w": 1, "door": 1, "gate": 1, "sensor": "binary_sensor.back"}],
        "stairs": [], "items": [
            {"id": "metal", "kind": "metalrail", "f": 0, "r": [-.436, 1.476, 3.169, 1.596], "turn": 1},
            {"id": "wood", "kind": "woodfence", "f": 0, "r": [1.476, 4.831, 1.616, 8.436], "turn": 3},
        ],
        "places": {"camera.gate": {"room": "yard", "p": [1, .75], "h": 2.4, "wide": 90, "far": 5, "aim": 270}},
    }
    assert clean_plan(plan) == plan


def test_measured_room_part_round_trip_preserves_joined_identity_and_fittings():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "Living room", "f": 0, "r": [.1234, .2345, 4.1234, 4.2345],
             "kind": "none", "area": "living"},
            {"id": "part", "name": "Living room", "f": 0, "r": [.3734, -.7655, 1.4734, .2345],
             "kind": "none", "of": "home"},
        ],
        "openings": [{"id": "door", "name": "Back door", "room": "home", "side": "N",
                      "at": .5, "w": .8, "door": 1, "sensor": "binary_sensor.back"}],
        "stairs": [], "items": [{"id": "tv", "kind": "tv", "f": 0, "r": [1, 1, 2, 1.5],
                                "device": "media_player.living"}],
        "places": {"camera.hidden": {"room": "home", "p": [.75, .25], "h": 2.4, "wide": 90, "far": 5, "aim": 180}},
        "hidden": ["camera.hidden"],
    }
    assert clean_plan(plan) == plan


def test_eight_new_decorative_items_round_trip_at_separate_garden_levels():
    kinds = ("littertray", "dressingtable", "gardentree", "parasol", "gardenstorage",
             "compostbin", "wheelbarrow", "trellisarch")
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, 0, 14, 6], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 6, 14, 20], "kind": "garden", "out": 1},
            {"id": "patio", "name": "Garden", "f": 0, "r": [0, 9, 14, 16], "kind": "garden", "out": 1,
             "of": "yard", "up": .75, "floor": {"is": "decking"}},
        ],
        "openings": [], "stairs": [], "places": {},
        "items": [
            {"id": kind, "kind": kind, "f": 0, "r": [i, z, i + .7, z + .7], "turn": 1}
            for i, kind in enumerate(kinds) for z in [1 if i < 2 else 7 if i < 5 else 10]
        ],
    }
    assert clean_plan(plan) == plan


def test_measured_garden_corner_round_trip_preserves_height_and_hidden_fittings():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, -3, 10, 0], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 0, 10, 10], "kind": "garden", "out": 1},
            {"id": "high", "name": "Garden", "f": 0, "r": [1, 1, 9, 9], "kind": "garden", "out": 1,
             "of": "yard", "up": .65, "shape": [[0, 0], [1, 0], [1, 1], [.5, 1], [.5296, .4271], [0, .5]],
             "floor": {"is": "decking"}},
        ],
        "openings": [{"id": "gate", "name": "Gate", "room": "high", "side": "N", "at": .7,
                      "w": .8, "door": 1, "gate": 1, "sensor": "binary_sensor.back"}],
        "stairs": [], "items": [],
        "places": {"camera.hidden": {"room": "high", "p": [.1, .1], "h": 2.4, "wide": 90, "far": 5,
                                     "aim": 180, "lenses": "beside", "aim2": 90, "wide2": 75, "tilt2": 35},
                   "light.hidden": {"room": "home", "p": [.1, .1], "also": [{"room": "high", "p": [.8, .3]}]}},
        "hidden": ["camera.hidden", "light.hidden"],
    }
    assert clean_plan(plan) == plan


def test_decorative_fence_height_round_trip_and_old_defaults():
    kinds = ("woodfence", "picket", "metalrail", "stonewall")
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [{"id": "home", "name": "House", "f": 0, "r": [0, 0, 12, 4], "kind": "none"},
                  {"id": "yard", "name": "Garden", "f": 0, "r": [0, 4, 12, 14], "kind": "garden", "out": 1}],
        "openings": [], "stairs": [], "places": {},
        "items": [{"id": kind, "kind": kind, "f": 0, "r": [i, 5, i + .8, 5.15], "turn": 1}
                  for i, kind in enumerate(kinds)],
    }
    assert clean_plan(plan) == plan
    for i, height in enumerate((.2, .6, 1.987, 3)):
        plan["items"][i]["height"] = height
    assert clean_plan(plan) == plan
    plan["items"][0]["height"] = 1.5
    assert "height" not in clean_plan(plan)["items"][0]
    for invalid in (None, True, "1.2", float("nan"), float("inf"), .19, 3.01):
        plan["items"][0]["height"] = invalid
        with pytest.raises(ValueError):
            clean_plan(plan)
    plan["items"][0] = {"id": "chair", "kind": "chair", "f": 0, "r": [0, 0, .5, .5], "height": 2}
    assert "height" not in clean_plan(plan)["items"][0]


def test_measured_linked_garden_gate_round_trip_keeps_original_sensor_style_and_height():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "house", "name": "House", "f": 0, "r": [0, -3, 8, 0], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 0, 8, 8], "kind": "garden",
             "out": 1, "up": .5, "shape": [[0, 0], [1, 0], [1, 1], [.5, 1], [.5, .5], [0, .5]]},
        ],
        "openings": [{"id": "gate", "name": "Back gate", "room": "yard", "side": "S", "at": .25,
                      "w": 1.1, "door": 1, "gate": 1, "sensor": "binary_sensor.back", "style": "french"}],
        "stairs": [], "items": [], "places": {},
    }
    assert clean_plan(plan) == plan


def test_measured_garden_staircase_round_trip_keeps_exact_geometry_and_rail():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, -3, 8, 0], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 0, 8, 8], "kind": "garden", "out": 1},
            {"id": "high", "name": "Garden", "f": 0, "r": [0, 4, 8, 8], "kind": "garden", "out": 1,
             "of": "yard", "up": .6},
        ],
        "openings": [], "stairs": [], "places": {},
        "items": [{"id": "steps", "name": "Steps", "kind": "steps", "f": 0,
                   "r": [2.625, 2.8, 3.475, 4], "rail": "both"}],
    }
    assert clean_plan(plan) == plan

    moved = {**plan, "items": [{**plan["items"][0], "r": [4.575, 2.8, 5.425, 4]}]}
    assert clean_plan(moved) == moved


def test_six_stage27_decorative_items_round_trip_at_separate_garden_levels():
    kinds = ("clothesairer", "uprightpiano", "birdbath", "birdtable", "hosereel", "gardenslide")
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, 0, 14, 6], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 6, 14, 20], "kind": "garden", "out": 1},
            {"id": "patio", "name": "Garden", "f": 0, "r": [0, 9, 14, 16], "kind": "garden", "out": 1,
             "of": "yard", "up": .75, "floor": {"is": "decking"}},
        ],
        "openings": [], "stairs": [], "places": {},
        "items": [
            {"id": kind, "kind": kind, "f": 0, "r": [i, z, i + .7, z + .7], "turn": 1}
            for i, kind in enumerate(kinds) for z in [1 if i < 2 else 7 if i < 5 else 10]
        ],
    }
    assert clean_plan(plan) == plan


def test_ten_new_catalogue_items_round_trip():
    kinds = ("sidetable", "aquarium", "standingmirror", "workbench", "toolchest",
             "raisedplanter", "rabbitrun", "dogkennel", "sandpit", "gardenfountain")
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [
            {"id": "home", "name": "House", "f": 0, "r": [0, 0, 20, 6], "kind": "none"},
            {"id": "yard", "name": "Garden", "f": 0, "r": [0, 6, 20, 20], "kind": "garden", "out": 1},
            {"id": "patio", "name": "Terrace", "f": 0, "r": [0, 10, 20, 16], "kind": "garden",
             "out": 1, "of": "yard", "up": .75},
        ],
        "openings": [], "stairs": [], "places": {},
        "items": [
            {"id": kind, "kind": kind, "f": 0, "r": [i % 5 * 3, z, i % 5 * 3 + 1, z + 1], "turn": 1}
            for i, kind in enumerate(kinds) for z in [1 if i < 5 else 11]
        ],
    }
    assert clean_plan(plan) == plan
    for item in plan["items"]:
        if item["kind"] in ("raisedplanter", "rabbitrun", "dogkennel", "sandpit"):
            item["colour"] = "#994433"
    assert clean_plan(plan) == plan


def test_a_garden_can_be_kept_without_its_automatic_fence():
    from copy import deepcopy

    plan = deepcopy(HOUSE_PLAN)
    assert "unfenced" not in clean_plan(plan)["rooms"][2]  # old layouts keep their fence
    plan["rooms"][2]["unfenced"] = 1
    assert clean_plan(plan) == plan
    assert _shown_plan(plan, lambda _entity: True) == plan
    plan["rooms"][0]["unfenced"] = 1  # only a garden has a fence to leave out
    plan["rooms"].append({"id": "lower", "name": "Garden", "f": 0, "kind": "garden", "out": 1,
                          "of": plan["rooms"][2]["id"], "r": [0, 6, 4, 8], "unfenced": 1})  # the whole garden says
    cleaned = clean_plan(plan)
    assert [r.get("unfenced") for r in cleaned["rooms"]] == [None, None, 1, None]


def test_outdoor_surface_colours_are_optional_bounded_and_round_trip():
    from copy import deepcopy

    plan = deepcopy(HOUSE_PLAN)
    original = deepcopy(plan)
    plan["rooms"][0]["exterior"] = {"N": "#b4a18c", "W": "#3f505d"}
    plan["rooms"][2]["ground_colour"] = "#31582e"
    plan["rooms"].append({"id": "lower", "name": "Garden", "f": 0, "kind": "garden",
                          "out": 1, "of": plan["rooms"][2]["id"], "r": [0, 6, 4, 8],
                          "up": -0.4, "shape": [[0, 0], [1, 0], [.8, 1], [0, 1]],
                          "ground_colour": "#446633"})
    plan["items"].append({"id": "painted-fence", "kind": "woodfence", "f": 0,
                          "r": [0, 7, 2, 7.15], "colour": "#a52a2a"})
    plan["outside"] = {"walls": {"is": "bricks", "colour": "#a8553c"},
                       "roof": {"colour": "#334455"},
                       "roof_sides": {"N": "#995533", "S": "#123456"}}
    assert clean_plan(plan) == plan
    assert clean_plan(original) == original  # no fields are synthesised for old plans
    assert _shown_plan(plan, lambda _entity: True) == plan
    for mutate in [
        lambda p: p["rooms"][0].update(exterior={"Z": "#ffffff"}),
        lambda p: p["rooms"][0].update(exterior={"N": "url(javascript:bad)"}),
        lambda p: p["rooms"][0].update(exterior="red"),
        lambda p: p["rooms"][2].update(ground_colour="#12"),
        lambda p: p["rooms"][2].update(ground_colour="#123456\n"),
        lambda p: p["items"][-1].update(colour=["#123456"]),
        lambda p: p["outside"].update(roof_sides={"E": "#123456"}),
        lambda p: p["outside"].update(roof_sides={"N": "#ABCDEF"}),
    ]:
        bad = deepcopy(plan)
        mutate(bad)
        with pytest.raises(ValueError):
            clean_plan(bad)
    wrong_kind = deepcopy(plan)
    wrong_kind["items"][-1]["kind"] = "gardenfountain"
    wrong_kind["rooms"][0]["ground_colour"] = "#ff0000"
    wrong_kind["rooms"][2]["exterior"] = {"N": "#ff0000"}
    cleaned = clean_plan(wrong_kind)
    assert "colour" not in cleaned["items"][-1]
    assert "ground_colour" not in cleaned["rooms"][0]
    assert "exterior" not in cleaned["rooms"][2]
    cleared = deepcopy(plan)
    cleared["outside"]["roof_sides"] = {}
    cleared["rooms"][0]["exterior"] = {}
    assert "roof_sides" not in clean_plan(cleared)["outside"]
    assert "exterior" not in clean_plan(cleared)["rooms"][0]


def test_interior_wall_finishes_round_trip_without_changing_exterior_or_legacy():
    from copy import deepcopy

    plan = deepcopy(HOUSE_PLAN)
    original = deepcopy(plan)
    room = plan["rooms"][0]
    room["walls"] = {"is": "twotone", "colour": "#eeeeee", "accent": "#334455"}
    room["wall_sides"] = {"N": {"is": "gaming"}, "E": {"is": "checkerborder", "accent": "#123456"},
                          "S": {"is": "woodborder"}, "W": {"is": "metalstripes"}}
    room["exterior"] = {"N": "#987654"}
    assert clean_plan(plan) == plan
    assert _shown_plan(plan, lambda _entity: True) == plan
    assert clean_plan(original) == original
    for sides in ({"X": {"is": "plain"}}, {"N": {"is": "photo"}},
                  {"N": {"is": "gaming", "accent": "url(x)"}},
                  {"N": {"is": "gaming", "colour": "#123456\n"}},
                  {"N": {"is": "plain", "accent": "#ffffff"}}, ["N"]):
        bad = deepcopy(plan)
        bad["rooms"][0]["wall_sides"] = sides
        with pytest.raises(ValueError):
            clean_plan(bad)
    bad = deepcopy(plan)
    bad["rooms"][0]["walls"]["accent"] = "#aabbcc\n"
    with pytest.raises(ValueError):
        clean_plan(bad)
    cleared = deepcopy(plan)
    cleared["rooms"][0]["wall_sides"] = {}
    assert "wall_sides" not in clean_plan(cleared)["rooms"][0]
    cleared["rooms"][2]["wall_sides"] = {"N": {"is": "gaming"}}
    assert "wall_sides" not in clean_plan(cleared)["rooms"][2]


def test_stair_finishes_are_optional_and_bounded():
    from copy import deepcopy

    plan = {
        "floors": [{"id": "f0", "name": "Ground"}, {"id": "f1", "name": "Upper"}],
        "rooms": [{"id": "hall", "name": "Hall", "f": 0, "r": [0, 0, 5, 5], "kind": "none"},
                  {"id": "landing", "name": "Landing", "f": 1, "r": [0, 0, 5, 5], "kind": "none"}],
        "stairs": [{"id": "lower", "f": 0, "r": [1, 1, 2, 4], "up": "N", "leg": 1},
                   {"id": "upper", "f": 0, "r": [2.1, 1, 3.1, 4], "up": "S", "leg": 2}],
        "openings": [], "items": [], "places": {},
    }
    assert clean_plan(plan) == plan
    original = deepcopy(plan)
    plan["stairs"][0]["finish"] = {"is": "wood", "colour": "#503324"}
    plan["stairs"][1]["finish"] = {"is": "carpet", "colour": "#b0b2b6"}
    assert clean_plan(plan) == plan
    assert _shown_plan(plan, lambda _entity: True) == plan
    plan["stairs"][1]["finish"] = {"is": "carpet"}
    assert clean_plan(plan) == plan
    for invalid in (None, [], "carpet", {}, {"is": "photo"}, {"is": "wood", "colour": "#ABCDEF"},
                    {"is": "carpet", "colour": "#123456\n"}, {"is": "wood", "colour": []}):
        bad = deepcopy(plan)
        bad["stairs"][0]["finish"] = invalid
        with pytest.raises(ValueError):
            clean_plan(bad)
    plan["stairs"] = original["stairs"]
    assert clean_plan(plan) == original

def test_indoor_body_colours_round_trip_and_old_layouts_are_unchanged():
    from copy import deepcopy
    from custom_components.sentient.dashboard import _PAINTABLE_INDOOR, FURNITURE

    assert _PAINTABLE_INDOOR <= set(FURNITURE)
    assert {"corner", "cabinet", "worktop", "sink", "fridge", "cooker", "washer",
            "kettle", "coffee", "microwave", "toaster"} <= _PAINTABLE_INDOOR
    assert not _PAINTABLE_INDOOR & {"smoke", "leak", "floorlamp", "tablelamp", "tree", "gardenfountain"}
    plan = deepcopy(HOUSE_PLAN)
    old = deepcopy(plan)
    plan["items"] += [
        {"id": f"indoor-{kind}", "kind": kind, "f": 0, "r": [0.2, 0.2, 0.8, 0.9],
         "colour": "#b8bcc0" if kind == "corner" else "#161616"}
        for kind in sorted(_PAINTABLE_INDOOR)
    ]
    assert clean_plan(plan) == plan
    assert _shown_plan(plan, lambda _entity: True) == plan
    assert clean_plan(old) == old
    for invalid in ("#abc", "#AABBCC", "black", "#123456\n", {"hex": "#000000"}):
        bad = deepcopy(plan)
        bad["items"][-1]["colour"] = invalid
        with pytest.raises(ValueError):
            clean_plan(bad)
    for kind in ("smoke", "floorlamp", "tree", "gardenfountain"):
        bad = deepcopy(plan)
        bad["items"][-1]["kind"] = kind
        assert "colour" not in clean_plan(bad)["items"][-1]
    # A linked appliance's device/controls are preserved; colour is a model-only field.
    linked = deepcopy(old)
    linked["items"].append({"id": "linked", "kind": "washer", "f": 0, "r": [0.2, 0.2, 0.8, 0.9],
                            "device": "switch.washer", "colour": "#000000"})
    assert clean_plan(linked) == linked

def test_plant_height_and_solar_tilt_round_trip():
    plan = {
        "floors": [{"id": "f0", "name": "Ground"}],
        "rooms": [{"id": "home", "name": "House", "f": 0, "r": [0, 0, 12, 4], "kind": "none"},
                  {"id": "yard", "name": "Garden", "f": 0, "r": [0, 4, 12, 14], "kind": "garden", "out": 1}],
        "openings": [], "stairs": [], "places": {},
        "items": [{"id": "hedge", "kind": "hedge", "f": 0, "r": [1, 5, 2, 6], "height": 2.1},
                  {"id": "tree", "kind": "gardentree", "f": 0, "r": [3, 5, 4, 6], "height": 5},
                  {"id": "solar", "kind": "solar", "f": 0, "r": [5, 5, 7, 6], "tilt": 40}],
        "outside": {"solar": {"side": "both", "tilt": 20}},
    }
    assert clean_plan(plan) == plan
    plan["items"][2]["tilt"] = 61
    with pytest.raises(ValueError):
        clean_plan(plan)
    plan["items"][2]["tilt"] = 0
    assert clean_plan(plan) == plan
    plan["outside"]["solar"]["tilt"] = 31
    with pytest.raises(ValueError):
        clean_plan(plan)


def test_house_power_sensor_is_validated_and_permission_filtered():
    item = {**HOUSE_PLAN["items"][0], "power_sensor":"sensor.power", "active_watts":12.5}
    plan = clean_plan({**HOUSE_PLAN, "items":[item]})
    assert clean_plan(plan) == plan
    assert plan["items"][0]["power_sensor"] == "sensor.power"
    assert plan["items"][0]["active_watts"] == 12.5
    restricted = _shown_plan(plan, lambda entity: entity != "sensor.power")["items"][0]
    assert "power_sensor" not in restricted
    assert restricted["active_watts"] == 12.5
    with pytest.raises(ValueError):
        clean_plan({**HOUSE_PLAN, "items":[{**item,"power_sensor":"switch.power"}]})
    with pytest.raises(ValueError):
        clean_plan({**HOUSE_PLAN, "items":[{**item,"active_watts":float("nan")}]})


def test_house_layout_keeps_a_continuous_slope_without_changing_legacy_levels():
    yard = {**HOUSE_PLAN["rooms"][2], "up": -0.5, "slope": {"axis": "z", "end": 1.25}}
    plan = {**HOUSE_PLAN, "rooms": [*HOUSE_PLAN["rooms"][:2], yard]}
    assert clean_plan(plan) == plan
    assert clean_plan(plan, validate_outline=False) == plan
    assert clean_plan(HOUSE_PLAN) == HOUSE_PLAN
    for slope in (None, {"axis": "n", "end": 0}, {"axis": "x", "end": 4}, {"axis": "x", "end": True}, {"axis": "x"}, {"axis": "x", "end": 1, "other": 1}):
        with pytest.raises(ValueError):
            clean_plan({**plan, "rooms": [*plan["rooms"][:2], {**yard, "slope": slope}]})
    with pytest.raises(ValueError):
        clean_plan({**plan, "rooms": [{**plan["rooms"][0], "slope": yard["slope"]}, *plan["rooms"][1:]]})


def test_room_status_exclusions_are_light_only_and_permission_filtered():
    plan = {**HOUSE_PLAN, "room_status_excluded": ["light.island", "light.private", "light.island"]}
    clean = clean_plan(plan)
    assert clean["room_status_excluded"] == ["light.island", "light.private"]
    assert clean_plan(clean) == clean
    assert _shown_plan(clean, lambda eid: eid != "light.private")["room_status_excluded"] == ["light.island"]
    assert clean_plan({**HOUSE_PLAN, "room_status_excluded": []}) == HOUSE_PLAN
    for invalid in ("light.island", ["switch.kettle"], ["light.X"], [None], ["light.a"] * 401):
        with pytest.raises(ValueError):
            clean_plan({**HOUSE_PLAN, "room_status_excluded": invalid})



def test_constrained_diagonal_room_pair_persists_and_rejects_unsupported_geometry():
    a = {"id": "a", "name": "A", "f": 0, "r": [0, 0, 4, 4], "kind": "none", "own": 1,
         "angle_pair": "a", "shape": [[0, 0], [1, 0], [0, 1]]}
    b = {**a, "id": "b", "name": "B", "shape": [[1, 0], [1, 1], [0, 1]]}
    other = {"id": "hall", "name": "Hall", "f": 0, "r": [4, 0, 6, 4], "kind": "none"}
    plan = {"floors": [{"id": "g", "name": "Ground"}], "rooms": [a, b, other], "openings": [],
            "stairs": [], "items": [], "places": {}}
    assert clean_plan(plan) == plan
    assert clean_plan(plan, validate_outline=False) == plan
    assert clean_plan(HOUSE_PLAN) == HOUSE_PLAN
    for invalid in (
        {**plan, "rooms": [a, other]},
        {**plan, "rooms": [a, {**b, "area": "bedroom"}, other]},
        {**plan, "rooms": [a, {**b, "shape": a["shape"]}, other]},
        {**plan, "rooms": [a, b, {**other, "r": [3, 0, 6, 4]}]},
        {**plan, "openings": [{"id": "door", "name": "Door", "room": "a", "side": "N", "at": .5, "w": 1, "door": 1}]},
        {**plan, "items": [{"id": "chair", "kind": "chair", "f": 0, "r": [1, 1, 2, 2]}]},
        {**plan, "stairs": [{"id": "stairs", "f": 0, "r": [4, 1, 5, 3], "up": "N"}]},
        {**plan, "places": {"light.kitchen": {"room": "a", "p": [.5, .5]}}},
    ):
        with pytest.raises(ValueError):
            clean_plan(invalid)
    ordinary = {**plan, "openings": [{"id": "door", "name": "Door", "room": "hall", "side": "E", "at": .5, "w": 1, "door": 1}],
                "items": [{"id": "chair", "kind": "chair", "f": 0, "r": [4.5, 1, 5, 2]}]}
    assert clean_plan(ordinary) == ordinary
    with pytest.raises(ValueError):
        clean_plan({**ordinary, "openings": ordinary["openings"] + [{**ordinary["openings"][0], "id": "duplicate"}]})


def test_angled_ordinary_rooms_accept_only_contained_unlinked_furniture():
    a={"id":"a","name":"Study","f":0,"r":[0,0,4,4],"kind":"study","own":1,
       "angle_pair":"a","shape":[[0,0],[1,0],[0,1]]}
    b={**a,"id":"b","name":"Study 2","shape":[[1,0],[1,1],[0,1]]}
    chair={"id":"chair","kind":"chair","f":0,"r":[.6,.6,1.2,1.2],"turn":1,"undevice":1}
    plan={"floors":[{"id":"f","name":"Ground"}],"rooms":[a,b],"items":[chair],
          "openings":[],"stairs":[],"places":{}}
    assert clean_plan(plan)==plan
    for row in (
        {**chair,"r":[1.6,1.6,2.4,2.4]}, # crosses diagonal
        {**chair,"r":[.01,.5,.6,1.1],"turn":0}, # touches physical wall
        {**chair,"device":"switch.chair"},
        {**chair,"power_sensor":"sensor.energy"},
        {**chair,"kind":"bed","undevice":0},
        {**chair,"kind":"tv"},
    ):
        with pytest.raises(ValueError):
            clean_plan({**plan,"items":[row]})
    assert clean_plan({**plan,"items":[{**chair,"r":[2.7,2.7,3.3,3.3]}]})["items"][0]["id"]=="chair"


def test_angled_wall_runs_at_any_angle_between_two_sides():
    a = {"id": "a", "name": "A", "f": 0, "r": [0, 0, 4, 4], "kind": "none", "own": 1,
         "angle_pair": "a", "shape": [[0.3, 0], [1, 0], [1, 1], [0.6, 1]]}
    b = {**a, "id": "b", "name": "B", "shape": [[0.6, 1], [0, 1], [0, 0], [0.3, 0]]}
    plan = {"floors": [{"id": "g", "name": "Ground"}], "rooms": [a, b], "openings": [],
            "stairs": [], "items": [], "places": {}}
    assert clean_plan(plan) == plan
    # a wall from a corner to the far side: a triangle and a four-cornered room
    wedge = {**plan, "rooms": [{**a, "shape": [[0, 0], [1, 0], [1, 0.4]]},
                               {**b, "shape": [[1, 0.4], [1, 1], [0, 1], [0, 0]]}]}
    assert clean_plan(wedge) == wedge
    chair = {"id": "chair", "kind": "chair", "f": 0, "r": [3, 2, 3.6, 2.6], "undevice": 1}
    assert clean_plan({**plan, "items": [chair]})["items"][0]["id"] == "chair"
    for invalid in (
        {**plan, "items": [{**chair, "r": [1.5, 1.5, 2.1, 2.1]}]},  # stands across the wall
        {**plan, "rooms": [a, {**b, "shape": [[0.5, 1], [0, 1], [0, 0], [0.3, 0]]}]},  # walls don't meet
        {**plan, "rooms": [a, {**b, "shape": list(reversed(b["shape"]))}]},  # wound the wrong way
        {**plan, "rooms": [{**a, "shape": [[0.3, 0], [0.8, 0], [0.5, 0.5]]}, b]},  # a corner off the outline
        {**plan, "rooms": [{**a, "shape": [[0.2, 0], [0.8, 0], [1, 0]]},  # both ends on one side
                           {**b, "shape": [[1, 0], [1, 1], [0, 1], [0, 0], [0.2, 0]]}]},
    ):
        with pytest.raises(ValueError):
            clean_plan(invalid)

def test_swimming_pool_is_resizable_scenery_and_keeps_both_styles():
    pool = {"id": "pool", "name": "Swimming pool", "kind": "pool", "f": 0, "r": [0, 7, 5, 9],
            "pool_shape": "oval", "pool_style": "above_ground"}
    plan = {**HOUSE_PLAN, "items": [*HOUSE_PLAN["items"], pool]}
    assert clean_plan(plan) == plan
    linked = {**pool, "device": "switch.pump", "start": "script.pool", "power_sensor": "sensor.pool", "active_watts": 6}
    assert clean_plan({**plan, "items": [*HOUSE_PLAN["items"], linked]}) == plan
    naked = {k: v for k, v in pool.items() if not k.startswith("pool_")}
    assert clean_plan({**plan, "items": [naked]})["items"][0] == {**naked, "pool_shape": "rectangle", "pool_style": "in_ground"}
    for key in ("pool_shape", "pool_style"):
        with pytest.raises(ValueError):
            clean_plan({**plan, "items": [{**pool, key: "noisy"}]})
