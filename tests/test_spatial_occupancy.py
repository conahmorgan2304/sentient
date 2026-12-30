"""Anonymous room evidence through the 3D house's Home Assistant API."""
from datetime import timedelta

from homeassistant.helpers import area_registry, device_registry, entity_registry
from homeassistant.util import dt as dt_util

from tests.test_reliability import _setup


async def test_room_sources_collapse_shared_devices_and_do_not_claim_empty(hass, hass_ws_client, freezer):
    entry = await _setup(hass, spatial_occupancy=True)
    rt = entry.runtime_data
    room = area_registry.async_get(hass).async_get_or_create("Kitchen")
    registry = entity_registry.async_get(hass)
    devices = device_registry.async_get(hass)
    group = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "first")})
    separate = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "second")})
    motion = []
    for i, device in enumerate((group, group, separate)):
        sensor = registry.async_get_or_create("binary_sensor", "test", str(i), device_id=device.id)
        registry.async_update_entity(sensor.entity_id, area_id=room.id)
        hass.states.async_set(sensor.entity_id, "on", {"device_class": "motion"})
        motion.append(sensor.entity_id)
    rt.options["spatial_occupancy_sensors"] = motion
    rt.options["sentient_dashboard_house_plan"] = {
        "floors": [{"id": "ground", "name": "Ground"}],
        "rooms": [{"id": "room", "name": "Kitchen", "area": room.id, "f": 0, "r": [0, 0, 3, 5]},
                  {"id": "part", "name": "Kitchen", "of": "room", "kind": "none", "f": 0, "r": [3, 0, 5, 5]}],
    }
    ws = await hass_ws_client(hass)

    async def read(i):
        await ws.send_json({"id": i, "type": "sentient/house/occupancy", "area": room.id})
        reply = await ws.receive_json()
        assert reply["success"]
        return reply["result"]

    rooms = (await read(1))["rooms"]
    assert len(rooms) == 1
    result = rooms[0]
    assert result["confidence"] == "corroborated"
    assert result["fresh_sources"] == result["permitted_sources"] == 2
    assert result["floor"] == "Ground" and result["room"] == "Kitchen"
    assert all(sensor not in str(result) for sensor in motion)
    freezer.move_to(dt_util.utcnow() + timedelta(minutes=3))
    result = (await read(2))["rooms"][0]
    assert result["status"] == result["confidence"] == "unknown"
    assert {row["status"] for row in result["sources"]} == {"stale"}
    rt.speech.guest_mode = True
    assert await read(3) == {"enabled": False}
