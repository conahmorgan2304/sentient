"""3D-house speech: the real WebSocket, actual speech router, mocked HA delivery."""
from unittest.mock import patch

import pytest
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN, CONF_DASHBOARD, CONF_DASHBOARD_HOUSE, HOUSE_PARTS


@pytest.fixture
async def room_speech(hass, hass_ws_client):
    areas = ar.async_get(hass)
    lounge = areas.async_create("Living room")
    kitchen = areas.async_create("Kitchen")
    registry = er.async_get(hass)
    for kind, name, area in (("assist_satellite", "lounge", lounge), ("assist_satellite", "kitchen", kitchen)):
        row = registry.async_get_or_create(kind, "test", name, suggested_object_id=name)
        registry.async_update_entity(row.entity_id, area_id=area.id)
        hass.states.async_set(row.entity_id, "idle")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            options={CONF_DASHBOARD:True, CONF_DASHBOARD_HOUSE:True,
                                     "speakers":["assist_satellite.lounge","assist_satellite.kitchen"],
                                     "default_speaker":"assist_satellite.kitchen",
                                     "quiet_start":"00:00:00","quiet_end":"00:00:00",
                                     "chime":False, "speech_failure_notification":False})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    calls = async_mock_service(hass,"assist_satellite","announce")
    client = await hass_ws_client(hass)
    return entry, lounge, kitchen, calls, client


async def ask(client, area, text="Tea is ready"):
    await client.send_json({"id":2,"type":"sentient/house/say","area":area,"text":text})
    return await client.receive_json()


async def test_room_button_receives_actual_receipt_and_uses_one_exact_speaker(hass, room_speech):
    entry, lounge, kitchen, calls, client = room_speech
    await client.send_json({"id":1,"type":"sentient/dashboard"})
    dashboard = await client.receive_json()
    assert set(dashboard["result"]["settings"]["house"]["speech_targets"]) == {
        "assist_satellite.lounge","assist_satellite.kitchen"}
    result = await ask(client,lounge.id)
    assert result["success"] and result["result"] == {
        "spoken":True, "reason":"spoken","speakers":["assist_satellite.lounge"]}
    assert len(calls) == 1 and calls[0].data["entity_id"] == ["assist_satellite.lounge"]
    assert calls[0].data["message"] == "Tea is ready"
    assert "message" not in result["result"]  # do not echo private content to the page receipt


async def test_offline_room_does_not_fall_back_to_default_speaker(hass, room_speech):
    _entry, lounge, kitchen, calls, client = room_speech
    hass.states.async_set("assist_satellite.lounge","unavailable")
    result = await ask(client,lounge.id)
    assert result["success"] and result["result"] == {"spoken":False,"reason":"no_speaker","speakers":[]}
    assert not calls


async def test_guest_or_disabled_room_speech_is_refused(hass,room_speech):
    entry,lounge,_kitchen,calls,client = room_speech
    entry.runtime_data.speech.guest_mode=True
    assert not (await ask(client,lounge.id))["success"]
    entry.runtime_data.speech.guest_mode=False
    hass.config_entries.async_update_entry(entry, options={**entry.options, HOUSE_PARTS["talk"]:False})
    await hass.async_block_till_done()
    await client.send_json({"id":3,"type":"sentient/house/say","area":lounge.id,"text":"Private words"})
    result = await client.receive_json()
    assert not result["success"] and not calls


async def test_read_only_user_cannot_speak_and_receives_no_speaker_targets(hass,room_speech,hass_ws_client,hass_read_only_access_token):
    _entry,lounge,_kitchen,calls,_client = room_speech
    client=await hass_ws_client(hass,hass_read_only_access_token)
    await client.send_json({"id":1,"type":"sentient/dashboard"})
    dashboard=await client.receive_json()
    assert dashboard["result"]["settings"]["house"]["speech_targets"] == []
    report=await ask(client,lounge.id)
    assert report["success"] and not report["result"]["spoken"] and not calls


async def test_delivery_failure_is_not_reported_as_success(hass,room_speech):
    _entry,lounge,_kitchen,calls,client=room_speech
    async def fail(_call):
        raise HomeAssistantError("Synthetic failure")
    hass.services.async_register("assist_satellite","announce",fail)
    report=await ask(client,lounge.id)
    assert report["success"] and not report["result"]["spoken"]
    assert report["result"]["reason"] == "delivery_failed" and not report["result"]["speakers"]
    assert not calls


async def test_room_move_during_prepare_never_dispatches_elsewhere(hass,room_speech):
    entry,lounge,kitchen,calls,client=room_speech
    speech=entry.runtime_data.speech
    async def room_changed(_ids):
        er.async_get(hass).async_update_entity("assist_satellite.lounge",area_id=kitchen.id)
    with patch.object(speech,"_wait_idle",side_effect=room_changed):
        report=await ask(client,lounge.id)
    assert report["success"] and not report["result"]["spoken"] and not calls
    assert report["result"]["reason"] == "room_excluded"


async def test_only_configured_ungrouped_media_with_voice_path_can_be_used(hass,room_speech):
    entry,lounge,kitchen,calls,client=room_speech
    from custom_components.sentient.house_extras import room_speech_candidates
    registry=er.async_get(hass)
    for name in ("group","local","unconfigured"):
        row=registry.async_get_or_create("media_player","test",name,suggested_object_id=name)
        registry.async_update_entity(row.entity_id,area_id=lounge.id)
        attrs={"group_members":["media_player.local","assist_satellite.kitchen"]} if name=="group" else {}
        hass.states.async_set(row.entity_id,"idle",attrs)
    rt=entry.runtime_data
    rt.options.update({"speakers":["assist_satellite.lounge","media_player.group","media_player.local"],
                       "tts_entity":"tts.local","media_speakers":True,"media_important_only":False})
    async_mock_service(hass,"tts","speak")
    hass.states.async_set("assist_satellite.lounge","unavailable")
    assert room_speech_candidates(hass,rt,lambda _:True,area=lounge.id,live=True) == ["media_player.local"]
    rt.options["media_important_only"]=True
    assert room_speech_candidates(hass,rt,lambda _:True,area=lounge.id,live=True) == []
    report=await ask(client,lounge.id)
    assert report["success"] and not report["result"]["spoken"] and not calls


async def test_strict_explicit_request_is_not_retried_when_settings_change(hass,room_speech):
    entry,lounge,kitchen,calls,client=room_speech
    from custom_components.sentient.speech import SpeechResult
    speech=entry.runtime_data.speech
    async def interrupted(*_args,**_kwargs):
        speech._privacy_generation+=1
        speech._settings_bumps.add(speech._privacy_generation)
        return SpeechResult(False,"cancelled","",[])
    with patch.object(speech,"_async_say",side_effect=interrupted) as mocked:
        report=await ask(client,lounge.id)
        assert mocked.call_count == 1
    assert report["success"] and not report["result"]["spoken"] and not calls
