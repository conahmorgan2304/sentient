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
    assert with_estimate["batteries"][0]["drain_estimate_source_unverified"]
    assert "older readings lack a verified source" in with_estimate["batteries"][0]["lasts"]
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


async def test_current_battery_level_does_not_need_an_ai(hass):
    from unittest.mock import AsyncMock, patch

    from tests.test_voice_sessions_control import agent, request, response

    await _api(hass)
    obj, _ = agent(hass, {"instant_answers": True})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("from the AI"))) as ai:
        result = await obj.async_process(request("How much battery does the back door sensor have left?", cid=None))
        assert result.response.speech["plain"]["speech"] == "The backdoor sensor last reported 75% battery."
        ai.assert_not_awaited()


async def test_current_battery_match_is_bounded_and_permission_checked(hass):
    from unittest.mock import AsyncMock, patch

    from homeassistant.core import Context

    from custom_components.sentient.instant import async_answer

    await _api(hass)
    runtime = SimpleNamespace(options={"instant_answers": True}, speech=SimpleNamespace(guest_mode=False))
    ask = lambda q: async_answer(hass, runtime, q, None)  # noqa: E731
    assert await ask("What's the battery level on the front door?") == "The frontdoor sensor last reported 50% battery."
    assert await ask("What battery level does the back door report?") == "The backdoor sensor last reported 75% battery."
    assert await ask("How much battery has the back door sensor got?") == "The backdoor sensor last reported 75% battery."
    assert await ask("How much charge has the back door got left?") == "The backdoor sensor last reported 75% battery."
    assert await ask("What's the battery level of the phone?") == "I don't have a usable battery reading for the Phone right now."
    for question in ("What's the battery level on the door?", "What's the battery level on the back door yesterday?",
                     "How much battery does the back door and the front door have left?",
                     "What was the battery level on the back door yesterday?",
                     "How much battery has the back door sensor got tomorrow?",
                     "How much battery has the back door sensor got yesterday?",
                     "How much battery does the back door have left and turn on the light?"):
        assert await ask(question) is None
    assert await async_answer(hass, runtime, "What's the battery level on the front door?", None, public_only=True) is None
    runtime.speech.guest_mode = True
    assert await ask("What's the battery level on the front door?") is None
    runtime.speech.guest_mode = False
    runtime.profiles = SimpleNamespace(for_device=lambda _id: {"private": True})
    assert await async_answer(hass, runtime, "What's the battery level on the front door?", None, "private-room") is None
    runtime.options["instant_answers"] = False
    assert await ask("What's the battery level on the front door?") is None
    runtime.options["instant_answers"] = True
    user = SimpleNamespace(is_active=True, permissions=SimpleNamespace(check_entity=lambda *_: False))
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        assert await async_answer(hass, runtime, "What's the battery level on the back door?", Context(user_id="limited")) == (
            "I can't identify one authorised battery reading for that request.")
    hass.states.async_set("sensor.other_back_door_battery", "12",
                          {"friendly_name": "Back door Battery", "device_class": "battery"})
    user.permissions.check_entity = lambda entity, *_: entity != "sensor.other_back_door_battery"
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        # An inaccessible equally named device must not silently resolve to the other battery.
        assert await async_answer(hass, runtime, "What's the battery level on the back door?", Context(user_id="limited")) == (
            "I can't identify one authorised battery reading for that request.")


async def test_local_low_battery_list_uses_threshold_unknowns_and_permissions(hass):
    from unittest.mock import AsyncMock, patch

    from homeassistant.core import Context

    from custom_components.sentient.instant import async_answer

    await _api(hass)
    runtime = SimpleNamespace(options={"instant_answers": True, "battery_threshold": 60})
    hass.states.async_set("sensor.bad_battery", "nan", {"friendly_name": "Bad Battery", "device_class": "battery"})
    hass.states.async_set("sensor.restored_battery", "10",
                          {"friendly_name": "Restored Battery", "device_class": "battery", "restored": True})
    hass.states.async_set("sensor.edge_battery", "59.9", {"friendly_name": "Edge Battery", "device_class": "battery"})
    hass.states.async_set("sensor.access_token_battery", "1",
                          {"friendly_name": "Access token Battery", "device_class": "battery"})
    # An inaccessible companion with an identical label cannot make an authorised
    # high battery appear low, nor should its distinct private label be spoken.
    hass.states.async_set("sensor.hidden_back_door_battery", "1",
                          {"friendly_name": "backdoor sensor Battery", "device_class": "battery"})
    hass.states.async_set("sensor.hidden_room_battery", "5",
                          {"friendly_name": "Hidden room Battery", "device_class": "battery"})
    user = SimpleNamespace(is_active=True, permissions=SimpleNamespace(
        check_entity=lambda eid, *_: eid not in {"sensor.frontdoor_sensor_battery", "sensor.hidden_back_door_battery",
                                                  "sensor.hidden_room_battery"}))
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        result = await async_answer(hass, runtime, "Any batteries running low?", Context(user_id="limited"))
    assert result == "Reported batteries below 60%: Edge, 59.9%. 3 batteries have no usable reading."
    hass.states.async_remove("sensor.hidden_back_door_battery")
    hass.states.async_remove("sensor.hidden_room_battery")
    runtime.options["battery_threshold"] = 20
    result = await async_answer(hass, runtime, "Which devices have low batteries?", None)
    assert result == "No battery readings I can see are below 20%. 3 batteries have no usable reading."
    assert await async_answer(hass, runtime, "Any batteries running low?", None, public_only=True) is None


async def test_battery_tool_and_low_warning_do_not_inherit_replaced_source(hass, freezer, entity_registry):
    api = await _api(hass)
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    entity = entity_registry.async_get_or_create("sensor", "test", "workshop_battery").entity_id
    attrs = {"device_class": "battery", "unit_of_measurement": "%", "friendly_name": "Workshop battery"}
    for value in (50, 45, 40, 35, 30):
        freezer.tick(timedelta(days=1))
        hass.states.async_set(entity, str(value), attrs)
        rt.watchdog._daily(dt_util.utcnow())
    request = llm.ToolInput(tool_name="sentient_batteries", tool_args={"name": "workshop"})
    before = (await api.async_call_tool(request))["batteries"][0]
    assert before["level"] == "30%" and "lasts" in before
    entity_registry.async_update_entity(entity, new_unique_id="replacement_workshop")
    hass.states.async_set(entity, "8", attrs)
    after = (await api.async_call_tool(request))["batteries"][0]
    assert after == {"name": "Workshop", "level": "8%"}
    assert any(issue["kind"] == "battery" and issue.get("entity_id") == entity for issue in rt.health.async_check())
