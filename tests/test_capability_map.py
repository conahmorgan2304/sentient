"""Real admin websocket reports configuration evidence without exporting readings."""
from unittest.mock import patch, AsyncMock

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.setup import async_setup_component

from custom_components.sentient import capability_map
from tests.test_reliability import _setup


async def test_selected_humidity_sensor_not_exposed_and_dependencies(hass, hass_ws_client, hass_read_only_user, tmp_path, monkeypatch):
    assert await async_setup_component(hass, "homeassistant", {})
    rt = (await _setup(hass, capability_awareness=True)).runtime_data
    area = area_registry.async_get(hass).async_get_or_create("Kitchen")
    registry = entity_registry.async_get(hass)

    def sensor(name, expose, value):
        entity = registry.async_get_or_create("sensor", "test", name, suggested_object_id=name).entity_id
        registry.async_update_entity(entity, area_id=area.id)
        hass.states.async_set(entity, value, {"device_class": "humidity", "unit_of_measurement": "%"})
        async_expose_entity(hass, "conversation", entity, expose)
        return entity

    chosen = sensor("kitchen_humidity", False, "68.214")
    other = sensor("kitchen_weather_humidity", True, "45.301")
    area_registry.async_get(hass).async_update(area.id, humidity_entity_id=chosen)
    hass.states.async_set("automation.ventilate", "on", {"id": "one"})
    hass.states.async_set("automation.area_ventilate", "on", {"id": "two"})
    hass.states.async_set("automation.dynamic", "on", {"id": "three"})
    hass.states.async_set("automation.outside", "on", {"id": "out"})
    script = registry.async_get_or_create("script", "script", "air", suggested_object_id="renamed_air").entity_id
    hass.states.async_set(script, "off")
    (tmp_path / "automations.yaml").write_text(f"""
- id: one
  alias: Private alias test
  triggers:
  - trigger: state
    entity_id: {chosen}
  actions:
  - action: script.air
- id: two
  actions:
  - action: homeassistant.update_entity
    target:
      area_id: {area.id}
- id: three
  actions:
  - action: homeassistant.update_entity
    target:
      entity_id: "{{{{ secret_sensor }}}}"
""")
    (tmp_path / "scripts.yaml").write_text(f"""
air:
  sequence:
  - action: homeassistant.update_entity
    target:
      entity_id: {chosen}
  - action: notify.test
    data:
      message: !secret never_export_this
""")
    monkeypatch.setattr(capability_map, "_read_editor_files", lambda *_: (
        capability_map._read_file(str(tmp_path / "automations.yaml"), False),
        capability_map._read_file(str(tmp_path / "scripts.yaml"), True)))
    ws = await hass_ws_client(hass)

    async def ask(entity, i):
        await ws.send_json({"id": i, "type": "sentient/doctor/capability", "entity_id": entity})
        return await ws.receive_json()

    msg = await ask(chosen, 1)
    assert msg["success"], msg
    result = msg["result"]
    assert result["entity"]["exposed"] is False and result["entity"]["report"] == "reported"
    assert result["room_measurement"] == {
        "kind": "humidity", "area": "Kitchen", "selected": chosen, "status": "not_exposed",
        "alternatives": [other], "alternative_count": 1}
    refs = {r["entity_id"]: r["relation"] for r in result["consumers"]}
    assert refs == {"automation.ventilate": "literal", "automation.area_ventilate": "candidate", script: "literal"}
    assert result["coverage"]["outside_editor"] >= 1 and result["coverage"]["with_gaps"] >= 2
    for secret in ("68.214", "45.301", "Private alias test", "secret_sensor", "never_export_this"):
        assert secret not in str(result)
    msg = await ask(other, 2)
    assert msg["success"] and msg["result"]["room_measurement"]["selected"] == chosen
    rt.profiles.for_area = lambda aid: {"private": True} if aid == area.id else None
    assert not (await ask(chosen, 3))["success"]
    rt.profiles.for_area = lambda _: None
    rt.speech.guest_mode = True
    assert not (await ask(chosen, 4))["success"]
    rt.speech.guest_mode = False
    rt.options["capability_awareness"] = False
    assert not (await ask(chosen, 5))["success"]
    rt.options["capability_awareness"] = True
    refresh = await hass.auth.async_create_refresh_token(hass_read_only_user, "http://example.com")
    readonly = await hass_ws_client(hass, access_token=hass.auth.async_create_access_token(refresh))
    await readonly.send_json({"id": 1, "type": "sentient/doctor/capability", "entity_id": chosen})
    assert not (await readonly.receive_json())["success"]
    hass.states.async_set(chosen, "unavailable", {"device_class": "humidity", "unit_of_measurement": "%"})
    async_expose_entity(hass, "conversation", chosen, True)
    result = (await ask(chosen, 6))["result"]
    assert result["entity"]["report"] == "unavailable" and result["room_measurement"]["status"] == "unusable"
    hass.states.async_remove(chosen)
    result = (await ask(chosen, 7))["result"]
    assert result["entity"]["report"] == "missing" and result["consumers"]



async def test_permission_and_context_rechecked_before_revealing_metadata(hass):
    assert await async_setup_component(hass, "homeassistant", {})
    rt = (await _setup(hass, capability_awareness=True)).runtime_data
    hass.states.async_set("sensor.one", "72")
    assert await capability_map.async_inspect(hass, rt, "sensor.one", lambda _: False, lambda: True) is None
    with patch.object(hass, "async_add_executor_job", new_callable=AsyncMock, return_value=(("missing", None), ("missing", None))):
        checks = iter([True, False])
        assert await capability_map.async_inspect(hass, rt, "sensor.one", lambda _: True, lambda: next(checks)) is None


def test_editor_config_limits_and_unknown_yaml_tags(tmp_path, monkeypatch):
    path = tmp_path / "scripts.yaml"
    path.write_text("!include forbidden.yaml")
    assert capability_map._read_file(str(path), True) == ("unverified", None)
    path.write_text("script_one:\n  sequence: !include forbidden.yaml")
    status, data = capability_map._read_file(str(path), True)
    assert status == "checked" and "forbidden.yaml" not in str(data)
    monkeypatch.setattr(capability_map, "MAX_FILE_BYTES", 10)
    assert capability_map._read_file(str(path), True) == ("limit", None)
