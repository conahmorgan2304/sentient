"""The voice can read the house's battery levels (19 Nov: "how much battery does the back door sensor have left?")."""
from datetime import timedelta
from types import SimpleNamespace

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import Focus


async def _api(hass: HomeAssistant):
    assert await async_setup_component(hass, "homeassistant", {})
    for eid, name, level in (("sensor.backdoor_sensor_battery", "backdoor sensor Battery", "75.0"),
                             ("sensor.frontdoor_sensor_battery", "frontdoor sensor Battery", "50.0"),
                             ("sensor.landing_motion_sensor_battery", "landing motion sensor Battery", "100.0")):
        hass.states.async_set(eid, level, {"device_class": "battery", "unit_of_measurement": "%", "friendly_name": name})
    hass.states.async_set("sensor.phone_charge", "unknown", {"device_class": "battery", "friendly_name": "Phone"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={"persona": "Nova", "quiet_start": "00:00:00", "quiet_end": "00:00:00"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                assistant=None, device_id=None))


async def test_one_battery_by_name_and_the_lowest(hass: HomeAssistant) -> None:
    api = await _api(hass)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "back door"}))
    assert out["batteries"] == [{"name": "backdoor sensor", "level": "75%"}]
    every = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={}))
    assert [b["name"] for b in every["batteries"]] == ["frontdoor sensor", "backdoor sensor", "landing motion sensor"]
    none = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "shed"}))
    assert "error" in none


def test_battery_questions_get_the_battery_tool() -> None:
    focus = Focus()
    for asked in ("how much battery does the back door sensor have left", "any batteries running low"):
        assert "sentient_batteries" in (focus.tools_for(asked, asked) or []), asked


async def test_battery_tool_respects_forecast_switch(hass: HomeAssistant) -> None:
    api = await _api(hass)
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    today = dt_util.now().date()
    rt.watchdog.batteries["sensor.backdoor_sensor_battery"] = [
        [(today - timedelta(days=age)).isoformat(), 75 + 2 * age] for age in range(10, -1, -1)
    ]
    request = llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "back door"})
    with_estimate = await api.async_call_tool(request)
    assert with_estimate["batteries"][0]["level"] == "75%"
    assert "lasts" in with_estimate["batteries"][0]
    rt.options = {**rt.options, "battery_forecast": False}
    without_estimate = await api.async_call_tool(request)
    assert without_estimate["batteries"] == [{"name": "backdoor sensor", "level": "75%"}]


async def test_replacement_battery_and_deduplicated_level(hass: HomeAssistant) -> None:
    from custom_components.sentient.instant import async_answer

    api = await _api(hass)
    entry = MockConfigEntry(domain="battery_notes")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("battery_notes", "bathroom")}, name="Bathroom thermostat",
    )
    registry = er.async_get(hass)
    for platform, name, level, metadata in (
        ("zha", "Bathroom thermostat Battery", "98", {}),
        ("battery_notes", "Bathroom thermostat Battery+", "96",
         {"battery_type": "CR2477", "battery_quantity": 1, "battery_last_replaced": "2026-01-25T19:56:28+00:00"}),
    ):
        entity = registry.async_get_or_create("sensor", platform, platform, device_id=device.id)
        hass.states.async_set(entity.entity_id, level, {"friendly_name": name, "device_class": "battery", **metadata})
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "bathroom thermostat"}))
    assert out["total_matches"] == 1
    assert out["batteries"] == [{"name": "Bathroom thermostat", "level": "98%", "battery_type": "CR2477",
                                "battery_quantity": 1, "last_replaced": "2026-01-25T19:56:28+00:00"}]
    runtime = SimpleNamespace(options={"instant_answers": True})
    answer = await async_answer(hass, runtime, "What type of battery does the bathroom thermostat take?", None)
    assert answer and "CR2477" in answer
    answer = await async_answer(hass, runtime, "What type of battery does the landing motion sensor take?", None)
    assert answer and "don't have" in answer


async def test_battery_unknowns_and_read_permissions(hass: HomeAssistant) -> None:
    from custom_components.sentient.batteries import readings

    await _api(hass)
    for suffix, value in (("not_finite", "nan"), ("bad_scale", "200"), ("unknown", "unavailable")):
        hass.states.async_set(f"sensor.{suffix}_battery", value,
                             {"friendly_name": f"{suffix} Battery", "device_class": "battery"})
    visible = readings(hass, lambda eid: eid != "sensor.backdoor_sensor_battery")
    assert all(row["name"] != "backdoor sensor" for row in visible)
    assert {row["name"] for row in visible if row["level"] == "unavailable"} == {
        "Phone", "not_finite", "bad_scale", "unknown",
    }


async def test_battery_type_available_without_a_level(hass: HomeAssistant) -> None:
    api = await _api(hass)
    entity = er.async_get(hass).async_get_or_create("sensor", "battery_notes", "spare_sensor_battery_type")
    hass.states.async_set(entity.entity_id, "AAA", {"friendly_name": "Spare sensor Battery type",
                                                   "battery_type": "AAA", "battery_quantity": 2})
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "spare sensor"}))
    assert out["batteries"] == [{"name": "Spare sensor", "level": "unavailable",
                                "battery_type": "AAA", "battery_quantity": 2}]


async def test_diagnostic_lookup_does_not_expose_a_device_to_control(hass: HomeAssistant) -> None:
    api = await _api(hass)
    hass.states.async_set("sensor.hallway_signal_strength", "-64",
                         {"friendly_name": "Hallway signal strength", "unit_of_measurement": "dBm"})
    hass.states.async_set("sensor.hallway_access_token", "fixture", {"friendly_name": "Hallway access token"})
    async_expose_entity(hass, "conversation", "sensor.hallway_signal_strength", False)
    async_expose_entity(hass, "conversation", "sensor.hallway_access_token", False)
    settings = {"query": "hallway", "mode": "status"}
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_devices", tool_args=settings))
    assert len(out["devices"]) == 1
    report = out["devices"][0]
    assert report["state"] == "-64" and report["attributes"]["unit_of_measurement"] == "dBm"
    assert report["actions"] == [] and not report["assist_exposed"]
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_devices", tool_args={**settings, "mode": "control"}))
    assert out["devices"] == []


class _ComputedName:
    """Stands in for Home Assistant's non-text computed-name placeholder in an entity's aliases."""


async def test_battery_list_survives_a_non_text_alias(hass: HomeAssistant, monkeypatch) -> None:
    """14 Dec live test: 'which devices have low batteries?' crashed on a computed-name alias."""
    import attr

    api = await _api(hass)
    registry = er.async_get(hass)
    entry = registry.async_get_or_create("sensor", "test", "shed_battery", suggested_object_id="shed_sensor_battery")
    hass.states.async_set(entry.entity_id, "40.0", {"device_class": "battery", "unit_of_measurement": "%",
                                                    "friendly_name": "shed sensor Battery"})
    registry.async_update_entity(entry.entity_id, aliases={"rear door"})
    registry.entities[entry.entity_id] = attr.evolve(
        registry.async_get(entry.entity_id), aliases={"rear door", _ComputedName()})
    monkeypatch.delattr(er, "async_get_entity_aliases", raising=False)
    every = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={}))
    assert "error" not in every
    assert "shed sensor" in [b["name"] for b in every["batteries"]]
    by_alias = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "rear door"}))
    assert by_alias["batteries"] == [{"name": "shed sensor", "level": "40%"}]
    # the stand-in placeholder can't be saved to disk: put the real entry back before the registry writes
    registry.entities[entry.entity_id] = attr.evolve(registry.async_get(entry.entity_id), aliases={"rear door"})


def test_text_aliases_resolves_and_drops_placeholders(hass: HomeAssistant, monkeypatch) -> None:
    from custom_components.sentient.entity_names import text_aliases

    entry = SimpleNamespace(aliases={"lamp", _ComputedName(), " "})
    monkeypatch.delattr(er, "async_get_entity_aliases", raising=False)
    assert text_aliases(hass, entry) == ["lamp"]
    monkeypatch.setattr(er, "async_get_entity_aliases", lambda _hass, _entry: ["Lamp", None, _ComputedName()],
                        raising=False)
    assert text_aliases(hass, entry) == ["Lamp"]
    assert text_aliases(hass, None) == []


async def test_non_text_device_name_keeps_valid_battery_alias_and_lowest(hass: HomeAssistant) -> None:
    from unittest.mock import patch

    api = await _api(hass)
    config = MockConfigEntry(domain="battery_notes")
    config.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("zha", "battery")})
    sensor = er.async_get(hass).async_get_or_create(
        "sensor", "zha", "test_battery", device_id=device.id, suggested_object_id="test_battery",
    )
    er.async_get(hass).async_update_entity(sensor.entity_id, aliases={"Entrance detector"})
    hass.states.async_set(sensor.entity_id, "30", {"friendly_name": "Porch Battery", "device_class": "battery"})
    original = type(devices).async_get

    def device_with_computed_name(registry, device_id):
        if device_id == device.id:
            return SimpleNamespace(id=device.id, name=object(), name_by_user=None)
        return original(registry, device_id)

    with patch.object(type(devices), "async_get", device_with_computed_name):
        named = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "entrance detector"}))
        lowest = await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries", tool_args={}))
    assert named["batteries"] == [{"name": "Porch", "level": "30%"}]
    assert [row["level"] for row in lowest["batteries"]][:2] == ["30%", "50%"]


async def test_non_text_state_names_keep_separate_batteries_on_one_device(hass: HomeAssistant) -> None:
    from custom_components.sentient.batteries import readings

    await _api(hass)
    config = MockConfigEntry(domain="zha")
    config.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=config.entry_id, identifiers={("zha", "dual")})
    registry = er.async_get(hass)
    for suffix, level in (("primary", "31"), ("secondary", "47")):
        entity = registry.async_get_or_create(
            "sensor", "zha", suffix, device_id=device.id, suggested_object_id=f"dual_{suffix}_battery",
        )
        hass.states.async_set(entity.entity_id, level, {"friendly_name": object(), "device_class": "battery"})
    reports = readings(hass, lambda eid: eid.startswith("sensor.dual_"))
    assert reports == [{"name": "dual primary", "level": "31%"}, {"name": "dual secondary", "level": "47%"}]
