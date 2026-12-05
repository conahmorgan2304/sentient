"""Delivery (volume, ducking), shush, and safety alerts."""

from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient.const import DOMAIN

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen", "assist_satellite.landing"],
           "default_speaker": "assist_satellite.kitchen", "quiet_start": "00:00:00", "quiet_end": "00:00:00",
           "notify_targets": ["notify.phone"]}


async def _setup(hass, options=None):
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **(options or {})})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for s in OPTIONS["speakers"]:
        hass.states.async_set(s, "idle")
    hass.states.async_set("notify.phone", "unknown")
    return entry


async def test_volume_and_ducking(hass: HomeAssistant) -> None:
    other = MockConfigEntry(domain="esphome"); other.add_to_hass(hass)
    devs, ents, areas = dr.async_get(hass), er.async_get(hass), None
    from homeassistant.helpers import area_registry as ar
    kitchen = ar.async_get(hass).async_create("Kitchen")
    dev = devs.async_get_or_create(config_entry_id=other.entry_id, identifiers={("esphome", "k")})
    devs.async_update_device(dev.id, area_id=kitchen.id)
    ents.async_get_or_create("assist_satellite", "esphome", "sat", suggested_object_id="kitchen", device_id=dev.id)
    ents.async_get_or_create("number", "esphome", "vol", suggested_object_id="kitchen_volume", device_id=dev.id)
    radio = ents.async_get_or_create("media_player", "cast", "radio", suggested_object_id="kitchen_radio")
    ents.async_update_entity(radio.entity_id, area_id=kitchen.id)
    entry = await _setup(hass, {"speak_volume": 70})
    hass.states.async_set("number.kitchen_volume", "40", {"max": 100})
    hass.states.async_set("media_player.kitchen_radio", "playing", {"volume_level": 0.6})
    numbers = async_mock_service(hass, "number", "set_value")
    vols = async_mock_service(hass, "media_player", "volume_set")
    said = async_mock_service(hass, "assist_satellite", "announce")
    await hass.services.async_call(DOMAIN, "say", {"message": "Tea's ready", "speaker": "assist_satellite.kitchen"}, blocking=True)
    assert said
    assert [c.data["value"] for c in numbers] == [70, 40]
    assert [c.data["volume_level"] for c in vols] == [0.15, 0.6]


async def test_shush_words_and_entities(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    hass.states.async_set("sensor.washer", "idle", {"friendly_name": "Washing machine"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    api = await llm.async_get_api(hass, "sentient", llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    res = await api.async_call_tool(llm.ToolInput(tool_name="sentient_shush", tool_args={"what": "washing machine", "hours": 2}))
    data = getattr(res, "data", res)
    assert data["shushed"] == "Washing machine"
    assert entry.runtime_data.mutes.entity_muted("sensor.washer")
    r = await hass.services.async_call(DOMAIN, "say", {"message": "The washing machine has finished."}, blocking=True, return_response=True)
    assert r["reason"].startswith("muted") and not said
    r = await hass.services.async_call(DOMAIN, "say", {"message": "The washing machine is on fire!", "priority": "urgent"}, blocking=True, return_response=True)
    assert r["spoken"]
    await api.async_call_tool(llm.ToolInput(tool_name="sentient_shush", tool_args={"undo": True}))
    assert entry.runtime_data.mutes.listing() == []


async def test_shush_tool_silences_a_named_announcement(hass: HomeAssistant) -> None:
    """"Stop announcing the gate": the voice tool must really stop it (live 5 Dec it said yes and it still spoke)."""
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({"name": "Gate", "entity": "binary_sensor.gate", "messages": "Gate."})
    api = await llm.async_get_api(hass, "sentient", llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    res = await api.async_call_tool(llm.ToolInput(tool_name="sentient_shush", tool_args={"what": "the gate announcements"}))
    assert getattr(res, "data", res)["shushed"] == "Gate announcement"
    assert getattr(res, "data", res)["next_one_only"] is True  # no time given: just the next announcement
    assert entry.runtime_data.mutes.items[0]["once"]
    assert entry.runtime_data.mutes.announcement_muted(entry.runtime_data.lists["announce"].find("Gate"))
    await api.async_call_tool(llm.ToolInput(tool_name="sentient_shush", tool_args={"what": "gate", "undo": True}))
    assert entry.runtime_data.mutes.listing() == []


async def test_smoke_alert_everywhere_and_repeats(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, {"quiet_start": "00:00:00", "quiet_end": "23:59:00"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    sent = async_mock_service(hass, "notify", "send_message")
    hass.states.async_set("binary_sensor.kitchen_smoke", "off", {"device_class": "smoke", "friendly_name": "Kitchen smoke"})
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.kitchen_smoke", "on", {"device_class": "smoke", "friendly_name": "Kitchen smoke"})
    await hass.async_block_till_done()
    assert said and {e for c in said for e in c.data["entity_id"]} == set(OPTIONS["speakers"])
    assert said[0].data["message"] == "Smoke detected: Kitchen smoke!"
    assert sent and sent[0].data["title"] == "Nova · ALERT"
    freezer.tick(timedelta(seconds=125))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(said) == 2 * len(OPTIONS["speakers"])
    hass.states.async_set("binary_sensor.kitchen_smoke", "off", {"device_class": "smoke", "friendly_name": "Kitchen smoke"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=125))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(said) == 2 * len(OPTIONS["speakers"])
    assert entry.runtime_data.timeline.items[0]["text"] == "Kitchen smoke has cleared"


async def test_alarm_triggered_and_extra(hass: HomeAssistant) -> None:
    entry = await _setup(hass, {"critical_extra": ["input_boolean.panic"]})
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("alarm_control_panel.house", "armed_away", {"friendly_name": "House alarm"})
    hass.states.async_set("input_boolean.panic", "off", {"friendly_name": "Panic button"})
    await hass.async_block_till_done()
    hass.states.async_set("alarm_control_panel.house", "triggered", {"friendly_name": "House alarm"})
    hass.states.async_set("input_boolean.panic", "on", {"friendly_name": "Panic button"})
    await hass.async_block_till_done()
    msgs = [c.data["message"] for c in said]
    assert "The house alarm has gone off!" in msgs and "Alert: Panic button!" in msgs


@pytest.mark.parametrize(("written", "spoken", "phone", "speaker"), [
    (True, False, "Allerta: Sensore Porta!", "Alert: Sensore Porta!"),
    (False, True, "Alert: Sensore Porta!", "Allerta: Sensore Porta!"),
])
async def test_extra_door_alert_uses_independent_written_language(hass, written, spoken, phone, speaker):
    hass.config.language = "it"
    door = "binary_sensor.door"
    await _setup(hass, {"critical_extra": [door], "house_language_text": written,
                        "speak_house_language": spoken, "voice_language": "it"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    sent = async_mock_service(hass, "notify", "send_message")
    hass.states.async_set(door, "off", {"device_class": "door", "friendly_name": "Sensore Porta"})
    await hass.async_block_till_done()
    hass.states.async_set(door, "on", {"device_class": "door", "friendly_name": "Sensore Porta"})
    await hass.async_block_till_done()
    assert {e for call in said for e in call.data["entity_id"]} == set(OPTIONS["speakers"])
    assert all(call.data["message"] == speaker for call in said)
    assert [call.data["message"] for call in sent] == [phone]


async def test_active_safety_sensors_at_start_and_first_recovery(hass):
    smoke = "binary_sensor.kitchen_smoke"
    gas = "binary_sensor.boiler_gas"
    hass.states.async_set(smoke, "on", {"device_class": "smoke"})
    hass.states.async_set(gas, "unavailable", {"device_class": "gas"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    # Configure the speakers before loading Sentient so it can use them on startup.
    for speaker in OPTIONS["speakers"]:
        hass.states.async_set(speaker, "idle")
    entry = await _setup(hass)
    assert len(said) == len(OPTIONS["speakers"])
    assert "Smoke detected" in said[0].data["message"]

    hass.states.async_set(gas, "on", {"device_class": "gas"})
    await hass.async_block_till_done()
    assert len(said) == 2 * len(OPTIONS["speakers"])

    hass.states.async_set(smoke, "unavailable", {"device_class": "smoke"})
    await hass.async_block_till_done()
    hass.states.async_set(smoke, "on", {"device_class": "smoke"})
    await hass.async_block_till_done()
    assert len(said) == 2 * len(OPTIONS["speakers"])
    assert not any("has cleared" in row["text"] for row in entry.runtime_data.timeline.items)

    hass.states.async_set(smoke, "off", {"device_class": "smoke"})
    await hass.async_block_till_done()
    hass.states.async_set(smoke, "on", {"device_class": "smoke"})
    await hass.async_block_till_done()
    assert len(said) == 3 * len(OPTIONS["speakers"])
