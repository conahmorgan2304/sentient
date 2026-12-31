"""The sidebar page's Settings tab: read, save and memories over websocket."""

from homeassistant.components.conversation.chat_log import UserContent, async_get_chat_log
from homeassistant.helpers import chat_session
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import CONF_LOCAL_COMPOSITION, DOMAIN


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Nova", unique_id=DOMAIN,
        data={"persona": "Nova", "speakers": []}, options={"chattiness": "chatty", "default_speaker": "assist_satellite.k"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_settings_roundtrip(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    res = (await ws.receive_json())["result"]
    ids = [g["id"] for g in res["groups"]]
    assert ids[0] == "voice" and "briefing" in ids
    voice = res["groups"][0]["schema"]
    assert voice[0]["name"] == "persona" and any("selector" in f for f in voice)
    quiet = next(f for f in voice if f["name"] == "quiet_verified_power")
    assert not quiet.get("default", False)
    assert "quiet_verified_power" in res["labels"]
    compose = next(f for f in voice if f["name"] == CONF_LOCAL_COMPOSITION)
    assert not compose.get("default", False)
    assert res["labels"][CONF_LOCAL_COMPOSITION] == "Local light and door requests"
    assert res["depends"][CONF_LOCAL_COMPOSITION] == "guarded_control"
    assert res["data"]["chattiness"] == "chatty" and res["data"]["persona"] == "Nova"
    assert res["labels"]["chattiness"] == "How chatty"
    assert res["selector"]["chattiness.options.quiet"] == "Quiet"
    assert res["selector"]["chattiness.options.very_chatty"] == "Very chatty"
    assert "Proactive noticing remarks per hour" in res["helpers"]["chattiness"]
    assert "Very chatty 12" in res["helpers"]["chattiness"]

    # saving one group keeps the others, and an emptied field is cleared
    await ws.send_json({"id": 2, "type": "sentient/settings/save", "group": "voice",
                        "data": {"persona": "  Orbit ", "chattiness": "quiet", "default_speaker": "",
                                 "quiet_verified_power": True, "guarded_control": True,
                                 CONF_LOCAL_COMPOSITION: True}})
    out = await ws.receive_json()
    assert out["success"], out
    await hass.async_block_till_done()
    assert entry.options["persona"] == "Orbit"
    assert entry.options["chattiness"] == "quiet"
    assert "default_speaker" not in entry.options
    assert entry.runtime_data.options["persona"] == "Orbit"
    assert entry.runtime_data.options["quiet_verified_power"] is True
    assert entry.runtime_data.options[CONF_LOCAL_COMPOSITION] is True

    await ws.send_json({"id": 3, "type": "sentient/settings/save", "group": "voice", "data": {"chattiness": "loud"}})
    assert not (await ws.receive_json())["success"]
    await ws.send_json({"id": 4, "type": "sentient/settings/save", "group": "voice", "data": {"chattiness": "very_chatty"}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert entry.options["chattiness"] == "very_chatty" and entry.runtime_data.noticer.per_hour == 12
    await ws.send_json({"id": 5, "type": "sentient/settings"})
    assert (await ws.receive_json())["result"]["data"]["chattiness"] == "very_chatty"


async def test_memories_list_and_edit(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await _setup(hass)
    m = entry.runtime_data.memory.add("Bins go out on Thursday", "routine")
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/memories"})
    res = (await ws.receive_json())["result"]
    assert res["items"][0]["text"] == "Bins go out on Thursday" and res["admin"]
    await ws.send_json({"id": 2, "type": "sentient/memory/update", "memory_id": m.id, "text": "Bins go out Wednesday", "category": "fact"})
    assert (await ws.receive_json())["result"]["text"] == "Bins go out Wednesday"
    assert entry.runtime_data.memory.get(m.id).category == "fact"
    await ws.send_json({"id": 3, "type": "sentient/memory/update", "memory_id": "nope", "text": "x"})
    assert (await ws.receive_json())["error"]["code"] == "not_found"


async def test_ground_control_settings_roundtrip(hass, hass_ws_client) -> None:
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    settings = (await ws.receive_json())["result"]
    assert settings["data"]["ground_control_min_score"] == 0.70
    assert settings["data"]["ground_control_memory_min_score"] == 0.70
    assert settings["data"]["ground_control_allow_wake_word"] is False
    assert settings["depends"]["ground_control_min_score"] == "ground_control"
    assert settings["depends"]["ground_control_allow_wake_word"] == "ground_control"
    assert settings["depends"]["ground_control_memory_min_score"] == "ground_control_personal_memories"

    await ws.send_json({"id": 2, "type": "sentient/settings/save", "group": "personal", "data": {
        "ground_control": True, "ground_control_min_score": 0.55, "ground_control_allow_wake_word": True,
        "ground_control_personal_memories": True, "ground_control_memory_min_score": 0.60,
    }})
    result = await ws.receive_json()
    assert result["success"], result
    await hass.async_block_till_done()
    assert entry.runtime_data.ground_control.min_score == 0.55
    assert entry.runtime_data.ground_control.allow_wake_word is True
    assert entry.runtime_data.ground_control.memory_min_score == 0.60

    await ws.send_json({"id": 3, "type": "sentient/settings/save", "group": "personal",
                        "data": {"ground_control_min_score": 1.01}})
    assert not (await ws.receive_json())["success"]
    assert entry.options["ground_control_min_score"] == 0.55

    await ws.send_json({"id": 4, "type": "sentient/settings/save", "group": "personal",
                        "data": {"ground_control_memory_min_score": -0.01}})
    assert not (await ws.receive_json())["success"]
    assert entry.options["ground_control_memory_min_score"] == 0.60


async def test_spots_over_websocket(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/spots/set", "camera": "camera.garden", "name": "The rabbit pen", "box": [0.6, 0.5, 0.2, 0.9]})
    res = await ws.receive_json()
    assert res["success"], res
    assert res["result"]["spots"][0]["box"] == [0.2, 0.5, 0.6, 0.9]
    assert entry.runtime_data.spots.find_in("camera.garden", "is the rabbit pen shut") == "rabbit pen"
    await ws.send_json({"id": 2, "type": "sentient/spots/set", "camera": "camera.garden", "name": "dot", "box": [0.1, 0.1, 0.105, 0.105]})
    assert (await ws.receive_json())["error"]["code"] == "failed"
    await ws.send_json({"id": 3, "type": "sentient/spots/forget", "name": "rabbit pen"})
    res = await ws.receive_json()
    assert res["result"]["result"] is True and res["result"]["spots"] == []


async def test_non_admins_cannot_change_settings_through_say_it_differently(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    entry = await _setup(hass)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "sentient/feedback/style", "text": "Hello", "note": "Shorter"})
    out = await ws.receive_json()
    assert not out["success"] and out["error"]["code"] == "unauthorized"
    assert "style_notes" not in entry.options
    await ws.send_json({"id": 2, "type": "sentient/mutes", "clear": True})
    assert (await ws.receive_json())["error"]["code"] == "unauthorized"
    await ws.send_json({"id": 3, "type": "sentient/mutes"})
    assert (await ws.receive_json())["success"]  # reading is fine


def test_wizard_leaves_voice_pipelines_alone_unless_ticked() -> None:
    from pathlib import Path

    js = (Path(__file__).parent.parent / "custom_components/sentient/frontend/sentient-panel.js").read_text()
    assert "backupPipeline: false" in js


async def test_alarms_speak_and_automated_routines_just_happen(hass: HomeAssistant, hass_ws_client) -> None:
    """One store, two pages: silent ones are Automated routines, the rest are Alarms; voice can make either."""
    from homeassistant.helpers import llm

    entry = await _setup(hass)
    hass.states.async_set("switch.heated_blanket", "off", {"friendly_name": "Heated blanket"})
    rt = entry.runtime_data
    rt.alarms.set("Bins", "19:00", ["thu"], description="bin night")
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/items/save", "kind": "schedules", "item": {
        "name": "Blanket off", "time": "23:00:00", "days": ["mon"],
        "actions": [{"action": "switch.turn_off", "target": {"entity_id": "switch.heated_blanket"}}]}})
    sched = (await ws.receive_json())["result"]
    assert [i["name"] for i in sched["items"]] == ["Blanket off"] and sched["meta"]["title"] == "Automated routines"
    await ws.send_json({"id": 2, "type": "sentient/items", "kind": "alarms"})
    assert [i["name"] for i in (await ws.receive_json())["result"]["items"]] == ["Bins"]
    api = await llm.async_get_api(hass, "sentient", llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    async_expose_entity(hass, "conversation", "switch.heated_blanket", True)
    args = {"action": "set", "name": "Blanket on", "time": "21:00", "days": "every day", "turn_on": "heated blanket"}
    with chat_session.async_get_chat_session(hass) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent("Schedule the blanket"))
        out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_alarm", tool_args=args))
        out = getattr(out, "data", out)
        assert out["read_back"] == "At 9 pm every day, I'll switch on the heated blanket."
        assert rt.lists["alarms"].find("Blanket on") is None  # nothing saved until they say yes
        chat.async_add_user_content(UserContent("Yes please"))
        out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_alarm", tool_args={**args, "confirmed": True}))
        out = getattr(out, "data", out)
        assert out["kind"] == "automated routine"
        made = rt.lists["alarms"].find("Blanket on")
        assert made["silent"] and made["actions"][0]["action"] == "switch.turn_on"


async def test_saving_part_of_a_group_keeps_the_rest_and_an_empty_value_clears(hass, hass_ws_client) -> None:
    """A save that sends one setting must not reset the others in its group (it did: security incidents and the
    left-open settings went back to defaults when only one switch was sent)."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.const import DOMAIN

    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova"},
                            options={"security_incidents": True, "left_open_minutes": 15,
                                     "left_open_ignore": ["binary_sensor.window"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings/save", "group": "safety", "data": {"cognitive_shadow": True}})
    assert (await ws.receive_json())["success"]
    opts = entry.options
    assert opts["cognitive_shadow"] is True and opts["security_incidents"] is True
    assert opts["left_open_minutes"] == 15 and opts["left_open_ignore"] == ["binary_sensor.window"]
    await ws.send_json({"id": 2, "type": "sentient/settings/save", "group": "safety", "data": {"left_open_ignore": ""}})
    assert (await ws.receive_json())["success"]
    assert not entry.options.get("left_open_ignore") and entry.options["left_open_minutes"] == 15


async def test_sidebar_clears_the_speaker_set_at_installation(hass, hass_ws_client):
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={"persona": "Nova", "default_speaker": "assist_satellite.kitchen"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings/save", "group": "voice",
                        "data": {"default_speaker": ""}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert entry.runtime_data.options["default_speaker"] is None
    await ws.send_json({"id": 2, "type": "sentient/settings"})
    assert "default_speaker" not in (await ws.receive_json())["result"]["data"]


async def test_manual_say_uses_the_media_player_voice_saved_in_settings(hass, hass_ws_client):
    from unittest.mock import AsyncMock, patch

    from pytest_homeassistant_custom_component.common import async_mock_service

    entry = await _setup(hass)
    player, voice = "media_player.heos_test", "tts.google_translate_nl_com"
    hass.states.async_set(player, "idle")
    hass.states.async_set(voice, "unknown")
    tts = async_mock_service(hass, "tts", "speak")
    data = {"message": "Dit is een test.", "speaker": player, "priority": "urgent"}
    failure = await hass.services.async_call(DOMAIN, "say", data, blocking=True, return_response=True)
    [row] = failure["deliveries"]
    assert row["status"] == "unroutable" and not row["dispatched"]
    assert "Voice for other speakers" in row["error"]
    assert not tts

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings/save", "group": "voice",
                        "data": {"tts_entity": voice}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert entry.runtime_data.options["tts_entity"] == voice
    with patch("custom_components.sentient.speech.asyncio.sleep", AsyncMock()):
        result = await hass.services.async_call(DOMAIN, "say", data, blocking=True, return_response=True)
    assert result["spoken"]
    assert len(tts) == 1
    assert tts[0].data["entity_id"] == voice
    assert tts[0].data["media_player_entity_id"] == [player]


async def test_grouped_noticing_default_and_opt_in(hass, hass_ws_client):
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    res = (await ws.receive_json())["result"]
    fields = next(g["schema"] for g in res["groups"] if g["id"] == "noticing")
    field = next(f for f in fields if f["name"] == "grouped_noticing")
    assert not field.get("default", False)
    assert res["labels"]["grouped_noticing"] == "Group related noticing remarks"
    assert "same device or entity" in res["helpers"]["grouped_noticing"]
    assert not entry.runtime_data.noticer.options.get("grouped_noticing", False)
    for value, ident in ((True, 2), (False, 3)):
        await ws.send_json({"id": ident, "type": "sentient/settings/save", "group": "noticing",
                            "data": {"grouped_noticing": value}})
        assert (await ws.receive_json())["success"]
        await hass.async_block_till_done()
        assert entry.runtime_data.noticer.options["grouped_noticing"] is value


async def test_room_heating_history_setting_roundtrip(hass, hass_ws_client):
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    res = (await ws.receive_json())["result"]
    heating = next(g["schema"] for g in res["groups"] if g["id"] == "heating")
    field = next(f for f in heating if f["name"] == "room_heating_history")
    assert not field.get("default", False)
    assert res["labels"]["room_heating_history"] == "Room heating history in Assist"
    assert "Home Assistant's area settings" in res["helpers"]["room_heating_history"]
    assert not entry.runtime_data.options.get("room_heating_history", False)
    for value, ident in ((True, 2), (False, 3)):
        await ws.send_json({"id": ident, "type": "sentient/settings/save", "group": "heating",
                            "data": {"room_heating_history": value}})
        assert (await ws.receive_json())["success"]
        await hass.async_block_till_done()
        assert entry.runtime_data.options["room_heating_history"] is value


async def test_shared_ai_routing_dependencies_do_not_depend_on_saved_switches(hass, hass_ws_client):
    shared = {"ai_routing_alternative": "ai_task.local", "ai_routing_primary_cost": 1.5,
              "ai_routing_alternative_cost": 0.05, "ai_routing_max_p95_ms": 7000}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        **shared, "ai_routing_enabled": False, "hybrid_ai_routing": False,
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    for index, update in enumerate(({}, {"hybrid_ai_routing": True}, {"ai_routing_enabled": True},
                                    {"hybrid_ai_routing": False}, {"ai_routing_enabled": False}), 1):
        if update:
            await ws.send_json({"id": index * 2, "type": "sentient/settings/save", "group": "door", "data": update})
            assert (await ws.receive_json())["success"]
            await hass.async_block_till_done()
        await ws.send_json({"id": index * 2 + 1, "type": "sentient/settings"})
        result = (await ws.receive_json())["result"]
        assert {key: result["depends_any"][key] for key in shared} == {
            key: ["ai_routing_enabled", "hybrid_ai_routing"] for key in shared}
        assert not set(shared) & result["depends"].keys()
        assert {k: result["data"][k] for k in shared} == shared
        assert {k: entry.options[k] for k in shared} == shared
        assert not result["data"]["hybrid_ai_use_candidate"]  # presentation never grants serving authority

async def test_morning_briefing_recipient_settings_roundtrip(hass, hass_ws_client):
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    key = "morning_briefing_tracker"
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    response = (await ws.receive_json())["result"]
    group = next(g for g in response["groups"] if g["id"] == "briefing")
    field = next(f for f in group["schema"] if f["name"] == key)
    assert field["selector"]["entity"]["domain"] == ["sensor"]
    assert response["depends"][key] == "morning_briefing"
    assert response["labels"][key] == "Morning briefing recipient tracker"
    await ws.send_json({"id": 2, "type": "sentient/settings/save", "group": "briefing",
                        "data": {key: "sensor.my_phone_area", "morning_briefing": True}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert entry.runtime_data.options[key] == "sensor.my_phone_area"
    assert entry.runtime_data.options["morning_briefing"] is True
    await ws.send_json({"id": 3, "type": "sentient/settings/save", "group": "briefing",
                        "data": {"morning_briefing": False}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert entry.runtime_data.options["morning_briefing"] is False
    await ws.send_json({"id": 4, "type": "sentient/settings/save", "group": "briefing",
                        "data": {key: ""}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert not entry.runtime_data.options.get(key)
