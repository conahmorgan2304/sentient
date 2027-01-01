"""Room-aware volume, messages that follow people, follow-ups, conversations, curiosity,
overnight reflection and the drive."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient import delivery
from custom_components.sentient.const import DOMAIN

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    return entry


def _kitchen(hass: HomeAssistant):
    other = MockConfigEntry(domain="esphome")
    other.add_to_hass(hass)
    kitchen = ar.async_get(hass).async_create("Kitchen")
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("esphome", "k")})
    dr.async_get(hass).async_update_device(dev.id, area_id=kitchen.id)
    ents = er.async_get(hass)
    ents.async_get_or_create("assist_satellite", "esphome", "sat", suggested_object_id="kitchen", device_id=dev.id)
    return kitchen, dev


def _ai(hass: HomeAssistant, reply):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": reply(call) if callable(reply) else reply}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


async def test_speaks_up_in_a_noisy_room(hass: HomeAssistant, monkeypatch) -> None:
    monkeypatch.setattr(delivery, "LISTEN_SECONDS", 0.01)
    _, dev = _kitchen(hass)
    ents = er.async_get(hass)
    ents.async_get_or_create("number", "esphome", "vol", suggested_object_id="kitchen_volume", device_id=dev.id)
    ents.async_get_or_create("sensor", "esphome", "loud", suggested_object_id="kitchen_room_loudness", device_id=dev.id)
    ents.async_get_or_create("switch", "esphome", "rep", suggested_object_id="kitchen_report_room_loudness", device_id=dev.id)
    await _setup(hass, speak_volume=50)
    hass.states.async_set("number.kitchen_volume", "40", {"max": 100})
    hass.states.async_set("switch.kitchen_report_room_loudness", "off")
    room = {"db": -45.0}

    async def report(call: ServiceCall):
        hass.states.async_set("sensor.kitchen_room_loudness", str(room["db"]))  # the mic reports while on

    hass.services.async_register("switch", "turn_on", report)
    off = async_mock_service(hass, "switch", "turn_off")
    numbers = async_mock_service(hass, "number", "set_value")
    said = async_mock_service(hass, "assist_satellite", "announce")
    # first listen: just learns how the room usually sounds
    await hass.services.async_call(DOMAIN, "say", {"message": "Tea's ready", "speaker": "assist_satellite.kitchen"}, blocking=True)
    assert said and numbers[0].data["value"] == 50
    assert off  # stops reporting again straight after
    numbers.clear()
    room["db"] = -25.0  # TV on: 20 dB louder than usual
    await hass.services.async_call(DOMAIN, "say", {"message": "Dinner's ready", "speaker": "assist_satellite.kitchen"}, blocking=True)
    assert numbers[0].data["value"] == 80  # 50% + 20 dB × 1.5%
    assert numbers[-1].data["value"] == 40  # put back afterwards


async def test_message_follows_someone_into_a_room(hass: HomeAssistant, freezer) -> None:
    kitchen, _ = _kitchen(hass)
    ents = er.async_get(hass)
    ents.async_get_or_create("binary_sensor", "test", "pir", suggested_object_id="kitchen_motion")
    ents.async_update_entity("binary_sensor.kitchen_motion", area_id=kitchen.id)
    entry = await _setup(hass)
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    await hass.services.async_call(DOMAIN, "say", {"message": "The parcel has arrived."}, blocking=True)
    assert said and entry.runtime_data.followyou.queue  # nobody about: kept for later
    said.clear()
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=9))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert said[-1].data["message"] == "Earlier: The parcel has arrived."
    assert not entry.runtime_data.followyou.queue


async def test_follow_up_checks_back(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass)
    hass.states.async_set("sensor.lounge_temp", "18.5", {"friendly_name": "Lounge", "unit_of_measurement": "°C"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_follow_up", tool_args={
        "minutes": 60, "about": "the lounge warming up", "entity": "sensor.lounge_temp", "above": 20,
        "if_done": "The lounge is nice and warm now.",
    }))
    assert out["follow_up"]["about"] == "the lounge warming up"
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    assert "Follow-ups you've set" in api.api_prompt
    freezer.tick(timedelta(minutes=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert said[-1].data["message"] == "The lounge warming up: not yet — Lounge is 19 °C."
    assert any(i["kind"] == "loop" for i in entry.runtime_data.timeline.items)


async def test_watch_that_runs_out_is_closed_off(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    hass.states.async_set("binary_sensor.letterbox", "off", {"friendly_name": "Letterbox"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    await hass.services.async_call(DOMAIN, "watch", {"what": "the post", "entity": "binary_sensor.letterbox",
                                                     "to_state": "on", "minutes": 30}, blocking=True)
    freezer.tick(timedelta(minutes=32))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert said[-1].data["message"] == "No sign of the post — I've stopped keeping an eye out."
    # 14 Nov: a watch named by the request itself isn't said back as "watching for Watch the rabbit pen…"
    await hass.services.async_call(DOMAIN, "watch", {"what": "Watch the rabbit pen for an hour", "entity": "binary_sensor.letterbox",
                                                     "to_state": "on", "minutes": 30}, blocking=True)
    freezer.tick(timedelta(minutes=32))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert said[-1].data["message"] == "Nothing came of watching the rabbit pen for an hour."


async def test_conversations_are_remembered_across_speakers(hass: HomeAssistant, freezer) -> None:
    from homeassistant.components.conversation.chat_log import _async_notify_subscribers
    from homeassistant.components.conversation.const import ChatLogEventType

    kitchen, dev = _kitchen(hass)
    entry = await _setup(hass)
    convs = entry.runtime_data.conversations
    _async_notify_subscribers(hass, "abc", ChatLogEventType.CONTENT_ADDED,
                              {"content": {"role": "user", "content": "What time is the bin collection on Thursday?"}})
    convs.attach("abc", dev.id, "conversation")
    _async_notify_subscribers(hass, "abc", ChatLogEventType.CONTENT_ADDED,
                              {"content": {"role": "assistant", "content": "It's around 7am."}})
    # a background AI job never asked for Sentient: not kept
    _async_notify_subscribers(hass, "job", ChatLogEventType.CONTENT_ADDED, {"content": {"role": "user", "content": "Describe this image"}})
    freezer.tick(timedelta(minutes=4))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(convs.episodes) == 1 and convs.episodes[0]["room"] == "Kitchen"
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    assert 'Kitchen: asked "What time is the bin collection on Thursday?"' in api.api_prompt
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_conversations", tool_args={"query": "bins collection"}))
    assert out["conversations"][0]["conversation"][1] == "You: It's around 7am."
    entry.runtime_data.speech.guest_mode = True
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    assert "bin collection" not in api.api_prompt


async def test_overnight_reflection(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=4, minute=29, second=0)))
    entry = await _setup(hass, quiet_start="22:00:00", quiet_end="08:00:00")
    rt = entry.runtime_data
    rt.timeline.add("said", "The boiler engineer is booked for Thursday.")
    ai = _ai(hass, {"memories": ["The boiler engineer is coming on Thursday.", "The bank card PIN is 1234."],
                    "thoughts": ["The gate was left open twice yesterday evening."],
                    "question": "Who drives the small red car that parks outside on Fridays?"})
    freezer.tick(timedelta(minutes=1, seconds=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(ai) == 1 and "Thursday" in ai[0].data["instructions"]
    texts = [m.text for m in rt.memory.items]
    assert "The boiler engineer is coming on Thursday." in texts
    assert not any("PIN" in t for t in texts)  # private things are never kept
    assert rt.curiosity.queue[0]["question"].startswith("Who drives")
    assert rt.followyou.queue[0]["source"] == "thought"
    assert rt.followyou.pending_thoughts() == []  # not till quiet hours end
    freezer.tick(timedelta(hours=4))
    assert rt.followyou.pending_thoughts() == ["The gate was left open twice yesterday evening."]
    # the Mind sensor writes once a minute; the reflection ran in the background after that minute's write
    hass.bus.async_fire("sentient_voice_session")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nova_mind").attributes["thoughts"]


async def test_curiosity_asks_once_and_says_to_remember(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    convo = async_mock_service(hass, "assist_satellite", "start_conversation")
    cur = entry.runtime_data.curiosity
    assert cur.wonder("What is the garage light for at 7pm?")
    assert not cur.wonder("What is the garage light for at 7pm?")
    out = await cur.async_ask(force=True)
    assert out["asked"]
    assert "sentient_remember" in convo[-1].data["extra_system_prompt"]
    assert not cur.wonder("What is the garage light for at 7pm?")  # asked: never again
    # 13–14 Dec: reworded, the same question came round again the next day
    assert not cur.wonder("What was the garage light on for at 7pm yesterday?")
    assert cur.wonder("Why does the hall heater switch off at 9pm?")


async def test_cars_on_the_drive(hass: HomeAssistant, freezer, spot_camera) -> None:
    ents = er.async_get(hass)
    other = MockConfigEntry(domain="frigate")
    other.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("frigate", "gate")})
    ents.async_get_or_create("camera", "frigate", "gate", suggested_object_id="gate", device_id=dev.id)
    ents.async_get_or_create("binary_sensor", "frigate", "gm", suggested_object_id="gate_motion", device_id=dev.id)
    ents.async_get_or_create("binary_sensor", "frigate", "gp", suggested_object_id="gate_person_occupancy", device_id=dev.id)
    hass.states.async_set("camera.gate", "idle")
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.spots.set("camera.gate", "Drive", [0.1, 0.4, 0.6, 0.9])
    rt.drive.async_setup_triggers()
    assert rt.drive.triggers() == ["binary_sensor.gate_motion"]
    answers = iter([{"cars": 1, "description": "silver estate"}, {"cars": 2, "description": "silver estate, white van"}])
    ai = _ai(hass, lambda _c: next(answers))
    for _ in range(2):
        hass.states.async_set("binary_sensor.gate_motion", "on")
        await hass.async_block_till_done()
        hass.states.async_set("binary_sensor.gate_motion", "off")
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=26))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=4))
    assert len(ai) == 2
    assert hass.states.get("sensor.nova_drive").state == "2"
    assert rt.timeline.items[0]["text"] == "A car arrived on the drive — now silver estate, white van"
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    assert "On the drive" in api.api_prompt and "white van" in api.api_prompt


async def test_parked_frigate_occupancy_does_not_block_drive_checks(hass: HomeAssistant, freezer, spot_camera) -> None:
    frigate = MockConfigEntry(domain="frigate")
    frigate.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=frigate.entry_id, identifiers={("frigate", "drive")})
    registry = er.async_get(hass)
    cam = registry.async_get_or_create("camera", "frigate", "drive", suggested_object_id="drive", device_id=dev.id)
    motion = registry.async_get_or_create("binary_sensor", "frigate", "motion", suggested_object_id="drive_motion", device_id=dev.id)
    occupancy = registry.async_get_or_create("binary_sensor", "frigate", f"{frigate.entry_id}:occupancy_sensor:drive_car",
                                             suggested_object_id="drive_car_occupancy", device_id=dev.id)
    hass.states.async_set(cam.entity_id, "idle")
    hass.states.async_set(motion.entity_id, "off")
    hass.states.async_set(occupancy.entity_id, "off")
    rt = (await _setup(hass)).runtime_data
    rt.spots.set(cam.entity_id, "Drive", [0.1, 0.4, 0.6, 0.9])
    rt.drive.async_setup_triggers()
    answers = iter([{"cars": 1, "description": "silver estate"}, {"cars": 0, "description": ""}])
    calls = _ai(hass, lambda _call: next(answers))

    async def tick(seconds):
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    hass.states.async_set(occupancy.entity_id, "on")
    hass.states.async_set(motion.entity_id, "on")
    await tick(26)
    assert not calls
    hass.states.async_set(motion.entity_id, "off")
    await tick(26)
    assert len(calls) == 1
    assert rt.drive.describe()["cars"] == 1

    # Attributes changing while the same car remains parked don't start a look.
    hass.states.async_set(occupancy.entity_id, "on", {"friendly_name": "Still parked"})
    await tick(30)
    assert len(calls) == 1

    # A quick departure gets checked after cooldown, not discarded permanently.
    hass.states.async_set(occupancy.entity_id, "off")
    await tick(26)
    assert len(calls) == 1
    await tick(126)
    assert len(calls) == 2
    assert rt.drive.describe()["cars"] == 0
    assert "left the drive" in rt.timeline.items[0]["text"]


async def test_full_volume_speakers(hass: HomeAssistant) -> None:
    _, dev = _kitchen(hass)
    ents = er.async_get(hass)
    ents.async_get_or_create("number", "esphome", "vol", suggested_object_id="kitchen_volume", device_id=dev.id)
    ents.async_get_or_create("number", "esphome", "avol", suggested_object_id="kitchen_assistant_volume", device_id=dev.id)
    await _setup(hass, full_volume_speakers=["assist_satellite.kitchen"])
    hass.states.async_set("number.kitchen_volume", "53", {"max": 100})
    hass.states.async_set("number.kitchen_assistant_volume", "100", {"max": 100})
    numbers = async_mock_service(hass, "number", "set_value")
    async_mock_service(hass, "assist_satellite", "announce")
    await hass.services.async_call(DOMAIN, "say", {"message": "Someone's opened the gate."}, blocking=True)
    assert [(c.data["entity_id"], c.data["value"]) for c in numbers] == [
        ("number.kitchen_volume", 100), ("number.kitchen_volume", 53)]


async def test_auto_off_by_time_and_empty_room(hass: HomeAssistant, freezer) -> None:
    kitchen, _ = _kitchen(hass)
    ents = er.async_get(hass)
    ents.async_get_or_create("light", "test", "kl", suggested_object_id="kitchen_light")
    ents.async_update_entity("light.kitchen_light", area_id=kitchen.id)
    ents.async_get_or_create("light", "test", "ks", suggested_object_id="kitchen_screen")
    ents.async_update_entity("light.kitchen_screen", area_id=kitchen.id)
    entry = await _setup(hass)
    hass.states.async_set("switch.coffee", "on", {"friendly_name": "Coffee machine"})
    hass.states.async_set("light.kitchen_light", "on")
    hass.states.async_set("light.kitchen_screen", "on")
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    lists = entry.runtime_data.lists["autooff"]
    lists.upsert({"name": "Coffee machine", "entities": ["switch.coffee"], "on_minutes": 10})
    lists.upsert({"name": "Kitchen", "areas": [kitchen.id], "motion": ["binary_sensor.kitchen_motion"], "empty_minutes": 20})
    sw = async_mock_service(hass, "switch", "turn_off")
    lights = async_mock_service(hass, "light", "turn_off")
    freezer.tick(timedelta(minutes=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in sw] == ["switch.coffee"]
    assert not lights  # someone's still moving about
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    freezer.tick(timedelta(minutes=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in lights] == ["light.kitchen_light"]  # not the tablet screen
    assert all(c.context.parent_id for c in lights)


async def test_silent_alarm_just_does_it(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=20, minute=59, second=30)))
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    on = async_mock_service(hass, "switch", "turn_on")
    entry.runtime_data.lists["alarms"].upsert({
        "name": "Heated blanket on", "time": "21:00:00", "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
        "silent": True, "made_by": "page", "actions": [{"action": "switch.turn_on", "target": {"entity_id": "switch.blanket"}}],
    })
    freezer.tick(timedelta(seconds=40))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert on and not said


async def test_cards_become_dashboard_resources(hass: HomeAssistant) -> None:
    from homeassistant.setup import async_setup_component

    from custom_components.sentient import async_register_card_resources
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data[LOVELACE_DATA].resources
    if not resources.loaded:
        await resources.async_load()
        resources.loaded = True
    manual = await resources.async_create_item({"res_type": "module", "url": "/sentient_frontend/sentient-dashboard-card.js"})
    added = await async_register_card_resources(hass, "1.0.0")
    assert added == ["/sentient_frontend/sentient-shows-card.js?v=1.0.0", "/sentient_frontend/sentient-hub-card.js?v=1.0.0",
                     "/sentient_frontend/sentient-screen-card.js?v=1.0.0", "/sentient_frontend/sentient-dashboard-card.js?v=1.0.0"]
    assert next(r for r in resources.async_items() if "sentient-dashboard-card.js" in r["url"])["id"] == manual["id"]
    assert await async_register_card_resources(hass, "1.0.0") == []  # already there
    await async_register_card_resources(hass, "1.0.1")
    urls = [r["url"] for r in hass.data[LOVELACE_DATA].resources.async_items()]
    assert sorted(urls) == ["/sentient_frontend/sentient-dashboard-card.js?v=1.0.1", "/sentient_frontend/sentient-hub-card.js?v=1.0.1", "/sentient_frontend/sentient-screen-card.js?v=1.0.1",
                            "/sentient_frontend/sentient-shows-card.js?v=1.0.1"]


async def test_speaks_through_an_echo_too(hass: HomeAssistant, monkeypatch) -> None:
    import custom_components.sentient.speech as speech_mod

    async def no_wait(_s):
        return None

    other = MockConfigEntry(domain="alexa_media")
    other.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("media_player", "alexa_media", "echo1", suggested_object_id="bathroom_echo",
                                           config_entry=other)
    await _setup(hass, speakers=["assist_satellite.kitchen", "media_player.bathroom_echo"])
    hass.states.async_set("media_player.bathroom_echo", "idle", {"supported_features": 318399})
    sat = async_mock_service(hass, "assist_satellite", "announce")
    alexa = async_mock_service(hass, "notify", "alexa_media")
    start = async_mock_service(hass, "assist_satellite", "start_conversation")
    monkeypatch.setattr(speech_mod.asyncio, "sleep", no_wait)
    await hass.services.async_call(DOMAIN, "say", {"message": "Tea's up.", "speaker": "media_player.bathroom_echo"}, blocking=True)
    assert not sat and alexa[-1].data["target"] == "media_player.bathroom_echo"
    assert alexa[-1].data["data"]["type"] in ("announce", "tts")
    # an Echo can't listen for an answer: a question is just said
    await hass.services.async_call(DOMAIN, "ask", {"question": "Fancy a brew?", "speaker": "media_player.bathroom_echo"}, blocking=True)
    assert not start and alexa[-1].data["message"] == "Fancy a brew?"


async def test_routine_with_details(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    calls = async_mock_service(hass, "vacuum", "vacuum_clean_segment")
    rt = entry.runtime_data
    rt.shortcuts.upsert({
        "name": "Hoover rooms", "inputs": "rooms: which rooms — living room, kitchen, hallway, dining room",
        "say": "Hoovering the {rooms}.",
        "actions": [{"action": "vacuum.vacuum_clean_segment", "target": {"entity_id": "vacuum.robot"},
                     "data": {"segments": "{% set m = {'living room': 10, 'kitchen': 11, 'hallway': 12, 'dining room': 13} %}"
                                          "{% set ns = namespace(s=[]) %}{% for x in ([rooms] if rooms is string else rooms) %}"
                                          "{% if x | lower in m %}{% set ns.s = ns.s + [m[x | lower]] %}{% endif %}{% endfor %}{{ ns.s }}"}}],
    })
    out = await rt.shortcuts.async_run("hoover rooms")
    assert "needs" in out and not calls
    out = await rt.shortcuts.async_run("hoover rooms", details={"rooms": ["kitchen", "hallway"]})
    assert calls[-1].data["segments"] == [11, 12]
    assert out["said"].startswith("Hoovering the kitchen and hallway")
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    assert "Hoover rooms (details: rooms = which rooms" in api.api_prompt


async def test_echos_can_be_switched_off(hass: HomeAssistant, monkeypatch) -> None:
    import custom_components.sentient.speech as speech_mod

    async def no_wait(_s):
        return None

    other = MockConfigEntry(domain="alexa_media")
    other.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("media_player", "alexa_media", "echo1", suggested_object_id="bathroom_echo",
                                           config_entry=other)
    await _setup(hass, speakers=["assist_satellite.kitchen", "media_player.bathroom_echo"])
    hass.states.async_set("media_player.bathroom_echo", "idle")
    sat = async_mock_service(hass, "assist_satellite", "announce")
    alexa = async_mock_service(hass, "notify", "alexa_media")
    monkeypatch.setattr(speech_mod.asyncio, "sleep", no_wait)
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.nova_echo_speakers"}, blocking=True)
    await hass.services.async_call(DOMAIN, "say", {"message": "Alarm.", "speaker": "media_player.bathroom_echo"}, blocking=True)
    assert not alexa and sat  # said on a voice speaker instead


async def test_echos_for_alarms_and_reminders_only(hass: HomeAssistant, monkeypatch) -> None:
    import custom_components.sentient.speech as speech_mod

    async def no_wait(_s):
        return None

    other = MockConfigEntry(domain="alexa_media")
    other.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("media_player", "alexa_media", "echo1", suggested_object_id="bathroom_echo",
                                           config_entry=other)
    entry = await _setup(hass, speakers=["assist_satellite.kitchen", "media_player.bathroom_echo"])
    hass.states.async_set("media_player.bathroom_echo", "idle")
    sat = async_mock_service(hass, "assist_satellite", "announce")
    alexa = async_mock_service(hass, "notify", "alexa_media")
    monkeypatch.setattr(speech_mod.asyncio, "sleep", no_wait)
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.nova_echos_alarms_and_reminders_only"},
                                   blocking=True)
    speech = entry.runtime_data.speech
    await speech.async_say("Someone's at the gate.", "normal", ["media_player.bathroom_echo"], source="announce:Gate")
    assert not alexa and sat  # an announcement: voice speakers only
    await speech.async_say("Take the bins out.", "urgent", ["media_player.bathroom_echo"], source="reminder:bins")
    await speech.async_say("Time to get up.", "urgent", ["media_player.bathroom_echo"], source="alarm:Wake")
    assert [c.data["message"] for c in alexa] == ["Take the bins out.", "Time to get up."]


async def test_why_did_that_happen(hass: HomeAssistant, freezer) -> None:
    from homeassistant.core import Context

    entry = await _setup(hass)
    hass.states.async_set("light.landing", "on", {"friendly_name": "Landing light"})
    entry.runtime_data.timeline.add("light", "Landing light off", "auto-off (Landing): no movement for 20 min")
    hass.states.async_set("light.landing", "off", {"friendly_name": "Landing light"}, context=Context(parent_id="x"))
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_why", tool_args={"what": "landing light"}))
    assert out["by"].startswith("an automation") and "auto-off" in out["house_log"][0]
    hass.states.async_set("light.landing", "on", {"friendly_name": "Landing light"}, context=Context())
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_why", tool_args={"what": "light.landing"}))
    assert out["by"].startswith("unknown:")


async def test_look_ahead_only_speaks_when_worth_it(hass: HomeAssistant) -> None:
    entry = await _setup(hass, briefing_calendars=[])
    hass.states.async_set("weather.home", "sunny")

    async def forecasts(call: ServiceCall):
        from datetime import timedelta as td

        tomorrow = (dt_util.now() + td(days=1)).replace(hour=12)
        return {"weather.home": {"forecast": [{"datetime": tomorrow.isoformat(), "condition": "snowy", "temperature": 1, "templow": -4}]}}

    hass.services.async_register("weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY)
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": "Snow and frost tomorrow — the car will need defrosting."})
    out = await entry.runtime_data.foresight.async_look_ahead()
    assert out["facts"]["weather"]["condition"] == "snowy" and "snowy" in ai[0].data["instructions"]
    assert said and out["said"].startswith("Snow and frost")
    said.clear()
    second = _ai(hass, {"speak": False})
    out = await entry.runtime_data.foresight.async_look_ahead()
    assert not said and out["said"] is None
    # 19 Nov: the bin said at 19:00 and again at 19:30 — what's been said today is shown, so it isn't said twice
    assert "Already said out loud today" in second[0].data["instructions"]
    assert "Snow and frost tomorrow" in second[0].data["instructions"]


async def test_auto_off_learns_to_wait_longer(hass: HomeAssistant, freezer) -> None:
    from homeassistant.core import Context

    entry = await _setup(hass)
    hass.states.async_set("light.lounge", "on", {"friendly_name": "Lounge light"})
    hass.states.async_set("binary_sensor.lounge_motion", "off", {"device_class": "motion"})
    lists = entry.runtime_data.lists["autooff"]
    item = lists.upsert({"name": "Lounge", "entities": ["light.lounge"], "motion": ["binary_sensor.lounge_motion"], "empty_minutes": 20})
    async_mock_service(hass, "light", "turn_off")
    freezer.tick(timedelta(minutes=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    hass.states.async_set("light.lounge", "off", {"friendly_name": "Lounge light"}, context=Context(parent_id="x"))
    freezer.tick(timedelta(seconds=40))
    hass.states.async_set("light.lounge", "on", {"friendly_name": "Lounge light"}, context=Context())  # someone's still there
    await hass.async_block_till_done()
    assert lists.items[item["id"]]["empty_minutes"] == 25
    assert entry.runtime_data.timeline.items[0]["kind"] == "learned"


async def test_house_goes_to_sleep_and_wakes(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=23, minute=0, second=0)))
    kitchen, _ = _kitchen(hass)
    ents = er.async_get(hass)
    hall = ar.async_get(hass).async_create("Hallway")
    for oid, area in (("kitchen_motion", kitchen.id), ("hall_motion", hall.id)):
        ents.async_get_or_create("binary_sensor", "test", oid, suggested_object_id=oid)
        ents.async_update_entity(f"binary_sensor.{oid}", area_id=area)
    entry = await _setup(hass, quiet_start="22:00:00", quiet_end="07:00:00",
                         inside_sensors=["binary_sensor.kitchen_motion", "binary_sensor.hall_motion"],
                         sleep_actions=[{"action": "switch.turn_off", "target": {"entity_id": "switch.screens"}}])
    off = async_mock_service(hass, "switch", "turn_off")
    for e in ("binary_sensor.kitchen_motion", "binary_sensor.hall_motion"):
        hass.states.async_set(e, "off", {"device_class": "motion"})
    freezer.tick(timedelta(minutes=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nova_house").state == "asleep" and off
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=6, minute=50) + timedelta(days=1)))
    hass.states.async_set("binary_sensor.hall_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nova_house").state == "asleep"  # one room: a trip to the loo
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.nova_house").state == "awake"


async def test_goodnight_routine_means_asleep(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    entry.runtime_data.shortcuts.upsert({"name": "Goodnight", "actions": []})
    await entry.runtime_data.shortcuts.async_run("goodnight")
    await hass.async_block_till_done()
    assert entry.runtime_data.sleep.asleep


def test_usual_bedtime_and_getting_up() -> None:
    from custom_components.sentient.sleep import Sleep

    s = Sleep.__new__(Sleep)
    tz = dt_util.get_default_time_zone()
    from datetime import datetime as D

    s.history = [
        {"slept": D(2026, 10, d, 23, 10, tzinfo=tz).isoformat(), "woke": D(2026, 10, d + 1, 6, 40, tzinfo=tz).isoformat()}
        for d in (1, 2, 3)
    ] + [{"slept": D(2026, 10, 5, 0, 30, tzinfo=tz).isoformat(), "woke": D(2026, 10, 5, 7, 0, tzinfo=tz).isoformat()}]
    usual = s.usual()
    assert usual["up"] in ("06:40", "06:50") and usual["bedtime"] in ("23:10", "23:50")


def test_going_back_to_bed_is_the_same_night_not_a_5am_bedtime() -> None:
    """14 Nov: getting up at 5:30 and going back to bed was a new "bedtime" each time; the usual bedtime became 06:15."""
    from datetime import datetime as D

    from custom_components.sentient.sleep import one_per_night

    tz = dt_util.get_default_time_zone()

    def at(d, h, m):
        return D(2026, 11, d, h, m, tzinfo=tz).isoformat()

    stored = []
    for d in (11, 12, 13):  # in bed around 00:30, up and back to bed twice before getting up properly
        stored += [{"slept": at(d, 0, 30), "woke": at(d, 5, 31)}, {"slept": at(d, 5, 53), "woke": at(d, 6, 36)},
                   {"slept": at(d, 7, 1), "woke": at(d, 7, 39)}]
    nights = one_per_night(stored)
    assert nights == [{"slept": at(d, 0, 30), "woke": at(d, 7, 39)} for d in (11, 12, 13)]
    from custom_components.sentient.sleep import Sleep

    s = Sleep.__new__(Sleep)
    s.history = nights
    assert s.usual() == {"bedtime": "00:30", "up": "07:39"}
    s.history = stored  # what it worked out before
    assert s.usual()["bedtime"] == "05:53"


async def test_back_in_bed_soon_after_getting_up_carries_the_night_on(hass: HomeAssistant, freezer) -> None:
    from custom_components.sentient.sleep import Sleep

    rt = SimpleNamespace(timeline=Mock())
    s = Sleep(hass, "t", {}, lambda: rt)
    s._store = Mock()
    freezer.move_to("2026-11-14 00:30:00+00:00")
    await s.async_set(True)
    freezer.move_to("2026-11-14 05:31:00+00:00")
    await s.async_set(False)
    freezer.move_to("2026-11-14 05:53:00+00:00")
    await s.async_set(True)  # back to bed 22 minutes later
    assert len(s.history) == 1 and "woke" not in s.history[0]
    freezer.move_to("2026-11-14 07:39:00+00:00")
    await s.async_set(False)
    assert s.history == [{"slept": "2026-11-14T00:30:00+00:00", "woke": "2026-11-14T07:39:00+00:00"}]
    freezer.move_to("2026-11-14 23:45:00+00:00")
    await s.async_set(True)  # the next night is a new one
    assert len(s.history) == 2


async def test_well_before_the_usual_time_two_rooms_is_the_cats_not_someone_up(hass: HomeAssistant, freezer) -> None:
    """14 Nov 05:31, 06:36, 07:06: hall and kitchen only (no landing) marked the house up and the Echos on, three times."""
    from types import SimpleNamespace as NS

    from custom_components.sentient.sleep import Sleep

    for oid in ("landing", "hall", "kitchen"):
        hass.states.async_set(f"binary_sensor.{oid}", "off", {"device_class": "motion"})
    s = Sleep(hass, "t", {"inside_sensors": ["binary_sensor.landing", "binary_sensor.hall", "binary_sensor.kitchen"]},
              lambda: NS(timeline=Mock()))
    s._store = Mock()
    tz = dt_util.get_default_time_zone()
    from datetime import datetime as D

    s.history = [{"slept": D(2026, 11, d, 0, 30, tzinfo=tz).isoformat(), "woke": D(2026, 11, d, 7, 40, tzinfo=tz).isoformat()}
                 for d in (10, 11, 12)]
    s.asleep = True
    from homeassistant.const import EVENT_STATE_CHANGED

    unsub = hass.bus.async_listen(EVENT_STATE_CHANGED, s._changed)
    with patch("custom_components.sentient.sleep.area_of", lambda _h, e: e.split(".")[1]):
        freezer.move_to(D(2026, 11, 14, 5, 31, tzinfo=tz))
        for oid in ("hall", "kitchen"):
            hass.states.async_set(f"binary_sensor.{oid}", "on", {"device_class": "motion"})
            await hass.async_block_till_done()
        assert s.asleep  # usually up about 07:40: two rooms at 05:31 isn't enough
        hass.states.async_set("binary_sensor.landing", "on", {"device_class": "motion"})  # someone came down
        await hass.async_block_till_done()
        await hass.async_block_till_done()
        assert not s.asleep
        # nearer the usual time, two rooms is enough again
        s.asleep = True
        s._moves = []
        for oid in ("hall", "kitchen"):
            hass.states.async_set(f"binary_sensor.{oid}", "off", {"device_class": "motion"})
        await hass.async_block_till_done()
        freezer.move_to(D(2026, 11, 14, 6, 50, tzinfo=tz))
        for oid in ("hall", "kitchen"):
            hass.states.async_set(f"binary_sensor.{oid}", "on", {"device_class": "motion"})
            await hass.async_block_till_done()
        await hass.async_block_till_done()
        assert not s.asleep
    unsub()


async def test_a_sensor_that_never_rests_at_night_doesnt_keep_the_house_up_but_the_tv_does(hass: HomeAssistant, freezer) -> None:
    """14 Nov: the living room sensor was "on" 98% of 01:00-06:06 (a cat), so the house was only marked asleep at
    05:25 and the usual bedtime became 05:25. Fine by day, so the whole-day check never set it aside."""
    from datetime import datetime as D
    from types import SimpleNamespace as NS

    from custom_components.sentient.sleep import MIN_NIGHT_SAMPLES, Sleep

    tz = dt_util.get_default_time_zone()
    freezer.move_to(D(2026, 11, 14, 0, 40, tzinfo=tz))
    hass.states.async_set("binary_sensor.lounge", "on", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.hall", "off", {"device_class": "motion"})
    hass.states.async_set("media_player.tv", "idle", {})  # this TV says "idle" on and in standby alike
    hass.states.async_set("light.lamp", "on", {})
    rt = NS(timeline=Mock(), speech=NS(quiet_hours_now=lambda: True))
    s = Sleep(hass, "t", {"inside_sensors": ["binary_sensor.lounge", "binary_sensor.hall"]}, lambda: rt)
    s._store = Mock()
    areas = {"binary_sensor.lounge": "lounge", "binary_sensor.hall": "hall", "media_player.tv": "lounge", "light.lamp": "lounge"}
    with patch("custom_components.sentient.sleep.area_of", lambda _h, e: areas.get(e)):
        freezer.move_to(D(2026, 11, 14, 1, 0, tzinfo=tz))
        for _ in range(MIN_NIGHT_SAMPLES):  # two hours of the lounge sensor on all night
            s._tick(dt_util.now())
        assert [r["entity_id"] for r in s.restless_at_night()] == ["binary_sensor.lounge"]
        assert not s.never_rests()  # too few samples for the whole-day check: that's what missed it
        freezer.tick(timedelta(minutes=30))
        s._tick(dt_util.now())
        await hass.async_block_till_done()
        assert not s.asleep  # the lamp's on in there: people, whatever the sensor
        hass.states.async_set("light.lamp", "off", {})
        s._tick(dt_util.now())
        await hass.async_block_till_done()
        assert s.asleep  # lamp off, TV only "idle", hall quiet: the lounge sensor is set aside at night
        # what's learned about the night is kept for after a restart
        saved = s._store.async_delay_save.call_args[0][0]()
        assert saved["night"]["binary_sensor.lounge"].count("1") >= MIN_NIGHT_SAMPLES


def test_card_addresses_follow_the_files() -> None:
    from custom_components.sentient import CARDS, _card_tags

    tags = _card_tags()
    assert set(tags) == set(CARDS) and all(len(t) == 10 for t in tags.values())
    assert len(_card_tags(("sentient-panel",))["sentient-panel"]) == 10


async def test_drive_only_asks_the_ai_when_the_picture_changes(hass: HomeAssistant, freezer, spot_camera) -> None:
    import io

    from PIL import Image, ImageDraw

    from custom_components.sentient.spots import Spots, changed_share

    def picture(car: bool, light: int) -> bytes:
        img = Image.new("RGB", (320, 240), (light, light, light))
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 160, 320, 240), fill=(light // 2,) * 3)  # the drive
        if car:
            draw.rectangle((60, 120, 220, 210), fill=(200, 30, 30))
        out = io.BytesIO()
        img.save(out, "JPEG")
        return out.getvalue()

    box = [0, 0, 1, 1]
    empty_day = Spots.fingerprint_of(picture(False, 180), box)
    empty_dusk = Spots.fingerprint_of(picture(False, 110), box)
    with_car = Spots.fingerprint_of(picture(True, 180), box)
    assert changed_share(empty_day, empty_dusk) < 0.06  # just darker: same drive
    assert changed_share(empty_day, with_car) > 0.06

    hass.states.async_set("camera.gate", "idle")
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.spots.set("camera.gate", "Drive", box)
    from homeassistant.components.camera import Image as CameraImage

    frames = [CameraImage("image/jpeg", frame) for frame in
              (picture(False, 180), picture(False, 110), picture(True, 180))]
    answers = iter([{"cars": 0}, {"cars": 1, "description": "red hatchback"}])
    ai = _ai(hass, lambda _c: next(answers))
    with patch("homeassistant.components.camera.async_get_image", side_effect=frames) as fetch:
        for _ in range(3):
            await rt.drive.async_check()
            freezer.tick(timedelta(minutes=10))
        assert fetch.await_count == 3
    assert len(ai) == 2 and rt.drive.skipped == 1
    assert rt.drive.describe()["cars"] == 1


def test_old_card_copies_are_taken_back_but_nothing_else(tmp_path) -> None:
    """Older versions copied the cards into the user's www folder: only those copies are removed."""
    from custom_components.sentient import _remove_old_card_copies

    folder = tmp_path / "www" / "sentient"
    folder.mkdir(parents=True)
    (folder / "sentient-hub-card.js").write_text('customElements.define("sentient-hub-card", X);')
    (folder / "sentient-shows-card.js").write_text("someone else's file with the same name")
    assert _remove_old_card_copies(tmp_path / "www") == ["sentient-hub-card.js"]
    assert (folder / "sentient-shows-card.js").exists() and folder.exists()
    (folder / "sentient-shows-card.js").unlink()
    (folder / "sentient-screen-card.js").write_text('customElements.define("sentient-screen-card", X);')
    _remove_old_card_copies(tmp_path / "www")
    assert not folder.exists()  # emptied: the folder goes too


async def test_card_resources_move_back_from_local(hass: HomeAssistant) -> None:
    from homeassistant.setup import async_setup_component

    from custom_components.sentient import LOCAL_CARDS_URL, async_register_card_resources
    from homeassistant.components.lovelace.const import LOVELACE_DATA

    assert await async_setup_component(hass, "lovelace", {})
    await async_register_card_resources(hass, "1.0.0", None, LOCAL_CARDS_URL)  # as 0.80.1–0.83.0 left them
    await async_register_card_resources(hass, "1.0.1")
    urls = sorted(r["url"] for r in hass.data[LOVELACE_DATA].resources.async_items())
    assert urls == ["/sentient_frontend/sentient-dashboard-card.js?v=1.0.1", "/sentient_frontend/sentient-hub-card.js?v=1.0.1", "/sentient_frontend/sentient-screen-card.js?v=1.0.1",
                    "/sentient_frontend/sentient-shows-card.js?v=1.0.1"]  # moved back, not added twice


async def test_house_card_resource_preserves_owner_local_copy(hass: HomeAssistant, tmp_path) -> None:
    from homeassistant.setup import async_setup_component
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from custom_components.sentient import LOCAL_CARDS_URL, _remove_old_card_copies, async_register_card_resources

    folder = tmp_path / "www" / "sentient"
    folder.mkdir(parents=True)
    kept = folder / "sentient-dashboard-card.js"
    kept.write_text('customElements.define("sentient-dashboard-card", X);')
    assert _remove_old_card_copies(tmp_path / "www") == []
    assert kept.exists()

    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data[LOVELACE_DATA].resources
    if not resources.loaded:
        await resources.async_load()
        resources.loaded = True
    owner_url = f"{LOCAL_CARDS_URL}/sentient-dashboard-card.js?v=owner"
    resource = await resources.async_create_item({"res_type": "module", "url": owner_url})
    await async_register_card_resources(hass, "2.46.0")
    await async_register_card_resources(hass, "2.46.1")
    rows = [r for r in resources.async_items() if "sentient-dashboard-card.js" in r["url"]]
    assert len(rows) == 1
    assert rows[0]["url"] == owner_url and rows[0]["id"] == resource["id"]


def test_a_habit_the_houses_own_alarm_does_is_not_offered() -> None:
    from custom_components.sentient import scheduled_by_alarm

    alarms = [{"enabled": True, "time": "23:00:00", "days": ["mon", "tue"], "actions": [
        {"action": "switch.turn_off", "target": {"entity_id": "switch.bedroom_heated_blanket_outlet"}}]}]
    assert scheduled_by_alarm(alarms, "switch.bedroom_heated_blanket_outlet", "off", 22 * 60 + 55)
    assert not scheduled_by_alarm(alarms, "switch.bedroom_heated_blanket_outlet", "on", 22 * 60 + 55)
    assert not scheduled_by_alarm(alarms, "switch.bedroom_heated_blanket_outlet", "off", 7 * 60)
    assert not scheduled_by_alarm([{**alarms[0], "enabled": False}], "switch.bedroom_heated_blanket_outlet", "off", 1380)


def test_held_overnight_is_said_as_overnight_never_while_you_were_away() -> None:
    """Live 13 Nov: things held for quiet hours came out as "While you were away: …" to someone who never went out,
    with the hutch reading twice (0 then -1 degrees)."""
    from custom_components.sentient.followyou import compose, same_news

    held = [{"text": "Overnight, it's down to -1 degrees in the rabbit hutch and freezing.", "source": "animals", "quiet": True},
            {"text": "Someone walked past the gate at 05:42.", "source": "security", "quiet": True}]
    said = compose(held)
    assert said.startswith("Overnight: It's down to -1 degrees") and "were away" not in said
    assert "Overnight: Overnight" not in said
    unheard = [{"text": "The parcel has arrived.", "source": "parcel"}, {"text": "The washer is done.", "source": "watch"}]
    assert compose(unheard).startswith("Earlier: ") and "were away" not in compose(unheard)
    assert same_news("down to 0 degrees in the hutch", "down to -1 degrees in the hutch")
    assert not same_news("the hutch is cold", "the gate is open")


async def test_a_newer_reading_replaces_the_old_one_in_the_queue(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    fy = entry.runtime_data.followyou
    morning = dt_util.now() + timedelta(hours=2)
    fy.keep("Overnight, it's down to 0 degrees in the rabbit hutch.", source="animals", not_before=morning, hours=4)
    fy.keep("Overnight, it's down to -1 degrees in the rabbit hutch.", source="animals", not_before=morning, hours=4)
    assert [q["text"] for q in fy.queue] == ["Overnight, it's down to -1 degrees in the rabbit hutch."]
    assert fy.queue[0]["quiet"] is True


async def test_held_news_waits_for_the_morning_briefing(hass: HomeAssistant, freezer) -> None:
    """Just after quiet hours, with the morning briefing not given yet, the briefing goes first; what it covers
    (the overnight thought, the animals) isn't said again."""
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=8, minute=5)))
    entry = await _setup(hass, quiet_start="20:30:00", quiet_end="08:00:00", morning_briefing=True)
    rt = entry.runtime_data
    rt.followyou.keep("Overnight, it's down to -1 degrees in the rabbit hutch.", source="animals", hours=4)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    assert rt.upkeep.morning_coming(rt)
    assert await rt.followyou.async_pass_on("assist_satellite.kitchen") is False and not said
    rt.upkeep._morning_day = dt_util.now().date().isoformat()  # the briefing's been given
    assert not rt.upkeep.morning_coming(rt)
    assert await rt.followyou.async_pass_on("assist_satellite.kitchen") is True


def test_a_thought_on_its_own_is_passed_on() -> None:
    """Only an overnight thought held: compose must not trip over the empty list of other things."""
    from custom_components.sentient.followyou import compose

    assert compose([{"text": "The gate was left open twice yesterday.", "source": "thought"}]) == \
        "A thought from overnight: The gate was left open twice yesterday."


async def test_learned_bedtimes_can_be_forgotten(hass: HomeAssistant, hass_ws_client) -> None:
    """14 Nov: a sensor that flickered all night left nights recorded at 05:25, so the "usual bedtime" said 05:25."""
    entry = await _setup(hass)
    sleep = entry.runtime_data.sleep
    sleep.history = [{"slept": f"2026-11-{d:02d}T05:25:00+00:00", "woke": f"2026-11-{d:02d}T07:00:00+00:00"} for d in (10, 11, 12)]
    assert sleep.usual()["bedtime"] is not None
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/sleep/forget"})
    reply = await ws.receive_json()
    assert reply["success"] and reply["result"]["forgotten"] == 3
    assert sleep.history == [] and sleep.usual() == {"bedtime": None, "up": None}
    assert any(i["text"] == "Forgot the learned bedtimes" for i in entry.runtime_data.timeline.items)


def test_covered_spots_the_same_news_in_other_words() -> None:
    """19 Nov 08:08: the briefing said the grey bin, then an overnight thought said it again eight seconds later."""
    from custom_components.sentient.speech import covered

    briefing = ("The grey bin needs putting out for today's refuse collection, and the living room and kitchen "
                "require a clean.")
    thought = "It is refuse collection today, so the grey bin will need to be put out."
    assert covered(thought, [briefing]) == briefing
    assert covered("The gate was left open twice yesterday.", [briefing]) is None
    assert covered("Bin day.", [briefing]) is None  # too short to judge: said as it is


async def test_a_thought_already_said_is_not_passed_on_again(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=13, minute=0)))
    entry = await _setup(hass, quiet_start="22:00:00", quiet_end="07:00:00", morning_briefing=False)
    rt = entry.runtime_data
    rt.followyou.keep("It is refuse collection today, so the grey bin will need to be put out.", source="thought", hours=4)
    rt.speech._remember_said("The grey bin needs putting out for today's refuse collection.")
    said = async_mock_service(hass, "assist_satellite", "announce")
    assert await rt.followyou.async_pass_on("assist_satellite.kitchen") is False and not said
    assert rt.followyou.queue == []  # dropped, not kept for later


async def test_what_the_briefing_is_saying_is_held_meanwhile(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(dt_util.now().replace(hour=13, minute=0)))
    entry = await _setup(hass, quiet_start="22:00:00", quiet_end="07:00:00", morning_briefing=False)
    rt = entry.runtime_data
    rt.followyou.keep("The gate was left open twice yesterday.", source="thought", hours=4)
    rt.followyou.holding |= {rt.followyou.queue[0]["id"]}
    said = async_mock_service(hass, "assist_satellite", "announce")
    assert await rt.followyou.async_pass_on("assist_satellite.kitchen") is False and not said
    rt.followyou.holding.clear()
    assert await rt.followyou.async_pass_on("assist_satellite.kitchen") is True


async def test_last_briefing_is_yesterdays(hass: HomeAssistant) -> None:
    from custom_components.sentient.upkeep import last_briefing

    entry = await _setup(hass)
    rt = entry.runtime_data
    assert last_briefing(rt) is None
    old = (dt_util.utcnow() - timedelta(hours=24)).isoformat()
    rt.timeline.items.insert(0, {"time": old, "kind": "said", "text": "The vacuum failed to dock three times.",
                                 "source": "briefing:up"})
    rt.timeline.items.insert(0, {"time": dt_util.utcnow().isoformat(), "kind": "said", "text": "Bin day.",
                                 "source": "briefing:up"})  # today's own: not 'the last one'
    assert last_briefing(rt) == "The vacuum failed to dock three times."


def test_repeated_replies_are_counted_without_keeping_words() -> None:
    from custom_components.sentient.conversation_quality import ConversationQuality

    q = ConversationQuality()
    reply = "The front door is locked and the gate is closed. Nothing else is open right now."
    first = q.record(text="is it locked", reply=reply, carried=False, asked_back=False, error=False)
    assert not first["repeated_opening"] and not first["repeated_sentence"]
    again = q.record(text="is the house locked", reply=reply, carried=False, asked_back=False, error=False)
    assert again["repeated_opening"] and again["repeated_sentence"]
    other = q.record(text="what's the weather", reply="It's eleven degrees and dry, with rain later on tonight.",
                     carried=False, asked_back=False, error=False)
    assert not other["repeated_opening"] and not other["repeated_sentence"]
    assert all("front" not in "".join(t.get("sigs", [])) for t in q.turns)
    assert q.summary()["repeats"]["same_sentence"] == 1


async def test_vary_replies_shows_the_voice_its_own_recent_replies(hass: HomeAssistant) -> None:
    from custom_components.sentient.llm_api import own_recent_replies

    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.conversations.episodes = []
    rt.conversations._ours = {}
    now = dt_util.utcnow().isoformat()
    for cid, said in (("c1", "The kettle has boiled and the kitchen is warm enough."),
                      ("c2", "Your phone is in the bedroom, on the bedside table.")):
        rt.conversations.episodes.insert(0, {"id": cid, "start": now, "room": "Kitchen", "turns": [
            {"who": "them", "text": "hello"}, {"who": "me", "text": said}]})
        rt.conversations._ours[cid] = {"room": "Kitchen"}
    assert own_recent_replies(rt) == ["Your phone is in the bedroom, on the bedside table.",
                                      "The kettle has boiled and the kitchen is warm enough."]


async def test_the_voice_is_steered_to_the_evidence_lookup_when_it_is_on(hass: HomeAssistant) -> None:
    """22 Nov: on since the 19th, never chosen once."""
    ctx = llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None)
    entry = await _setup(hass)
    assert "call sentient_evidence first" not in (await llm.async_get_api(hass, DOMAIN, ctx)).api_prompt
    hass.config_entries.async_update_entry(entry, options={**entry.data, "unified_evidence": True})
    await hass.async_block_till_done()
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    assert "call sentient_evidence first" in api.api_prompt
    assert any(t.name == "sentient_evidence" for t in api.tools)


async def test_a_cleared_offline_device_is_still_offline_to_the_voice(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    health = entry.runtime_data.health
    health._raw = [{"kind": "offline", "name": "Hall plug"}]
    health.issues = []
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    assert "Hall plug" in api.api_prompt


async def test_quiet_look_ahead_saves_ai_work_and_keeps_plain_frost_advice(hass):
    from unittest.mock import AsyncMock, patch

    entry = await _setup(hass)
    rt = entry.runtime_data
    forecast = {"tomorrow": "Tuesday", "weather": {"templow": -2}}
    ai = _ai(hass, {"speak": True, "message": "Frost is expected."})
    spoken = async_mock_service(hass, "assist_satellite", "announce")
    with patch.object(rt.foresight, "gather", AsyncMock(return_value=forecast)), \
            patch.object(rt.speech, "quiet_now", return_value=True):
        result = await rt.foresight.async_look_ahead()
    assert len(ai) == 0
    assert not spoken
    assert "Frost" in result["said"]


async def test_guest_look_ahead_keeps_private_facts_out_of_the_model(hass):
    from unittest.mock import AsyncMock, patch

    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.speech.guest_mode = True
    forecast = {"tomorrow": "Tuesday", "calendar": ["08:00 Appointment"]}
    ai = _ai(hass, {"speak": True, "message": "An early appointment tomorrow."})
    with patch.object(rt.foresight, "gather", AsyncMock(return_value=forecast)):
        result = await rt.foresight.async_look_ahead()
    assert len(ai) == 0
    assert result.get("said") is None
    assert not any(row["text"] == "An early appointment tomorrow." for row in rt.timeline.items)


async def test_curiosity_asks_about_one_device_once_a_fortnight(hass: HomeAssistant, freezer) -> None:
    """18 Dec: "Was the living room heater turned on manually at around five to three this morning?" came after
    questions about the same heater at 04:15, worded too differently for the reworded-question check."""
    hass.states.async_set("switch.living_room_heater", "off", {"friendly_name": "Living room heater"})
    hass.states.async_set("media_player.living_room", "idle", {"friendly_name": "Living Room"})
    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "start_conversation")
    cur = entry.runtime_data.curiosity
    assert cur.wonder("Why did the living room heater switch itself on at 4:15 this morning?")
    assert await cur.async_ask(force=True)
    assert not cur.wonder("Was the Living Room Heater turned on manually at around five to three this morning?")
    # another device in the same room is a different question; "Living Room" here is the speaker, not the heater
    assert cur.wonder("What is the Living Room speaker playing at 6am for?")
    freezer.tick(timedelta(days=15))
    assert cur.wonder("Was the living room heater turned on manually at around five to three this morning?")


async def test_foresight_schedule_does_not_repeat_paid_lookup_after_restart_and_clock_rollback(hass, freezer, hass_storage):
    local = dt_util.now().replace(hour=19, minute=29, second=59, microsecond=0)
    freezer.move_to(local)
    entry = await _setup(hass, foresight=True, foresight_time="19:30", briefing_weather="weather.home")
    hass.states.async_set("weather.home", "sunny")

    async def forecasts(call):
        tomorrow = (dt_util.now() + timedelta(days=1)).replace(hour=12)
        return {"weather.home": {"forecast": [{"datetime": tomorrow.isoformat(), "templow": -2}]}}

    hass.services.async_register("weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY)

    async def generate(call):
        calls.append(call)
        # The HA test storage fixture records the checked write and separately
        # memoises the last load on each Store instance.
        markers.append(hass_storage[entry.runtime_data.foresight._schedule_store.key]["data"])
        return {"data": {"speak": False}}

    calls = []
    markers = []
    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    freezer.move_to(local + timedelta(seconds=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len([c for c in calls if c.data["task_name"] == "Sentient: tomorrow"]) == 1
    await hass.config_entries.async_unload(entry.entry_id)
    freezer.move_to(local)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    freezer.move_to(local + timedelta(seconds=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len([c for c in calls if c.data["task_name"] == "Sentient: tomorrow"]) == 1

    # Manual requests remain fresh and are not counted as another scheduled run.
    await entry.runtime_data.foresight.async_look_ahead(speak=False)
    assert len([c for c in calls if c.data["task_name"] == "Sentient: tomorrow"]) == 2

    freezer.move_to(local + timedelta(days=1, seconds=11))
    # A whole-day jump bypasses HA's intermediate minute timers in the test
    # harness. Exercise the next day's actual scheduled callback directly.
    obj = entry.runtime_data.foresight
    assert obj._due(dt_util.now()) == dt_util.now().date(), (obj._scheduled_day, obj._schedule_ready)
    obj._tick(dt_util.now())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len([c for c in calls if c.data["task_name"] == "Sentient: tomorrow"]) == 3, (obj._scheduled_day, obj.last, entry.runtime_data.ai.counts)
    assert markers == [{"day": local.date().isoformat()}, {"day": local.date().isoformat()},
                       {"day": dt_util.now().date().isoformat()}]


async def test_foresight_schedule_fails_closed_on_uncertain_write_without_disabling_manual(hass, freezer):
    from unittest.mock import AsyncMock

    local = dt_util.now().replace(hour=19, minute=29, second=59, microsecond=0)
    freezer.move_to(local)
    entry = await _setup(hass, foresight=True, foresight_time="19:30")
    obj = entry.runtime_data.foresight
    ai = _ai(hass, {"speak": True, "message": "Frost tomorrow."})
    said = async_mock_service(hass, "assist_satellite", "announce")
    with patch.object(obj, "gather", AsyncMock(return_value={"tomorrow": "Tuesday", "weather": {"templow": -2}})), \
            patch.object(obj._schedule_store, "async_save", side_effect=OSError("disk full")):
        freezer.move_to(local + timedelta(seconds=11))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not ai and not said
        assert not obj._schedule_ready
        await obj.async_look_ahead(speak=False)
        assert len(ai) == 1 and not said


async def test_foresight_schedule_does_not_dispatch_after_privacy_change_during_marker(hass, freezer):
    from unittest.mock import AsyncMock

    local = dt_util.now().replace(hour=19, minute=29, second=59, microsecond=0)
    freezer.move_to(local)
    entry = await _setup(hass, foresight=True, foresight_time="19:30")
    rt = entry.runtime_data
    obj = rt.foresight
    ai = _ai(hass, {"speak": True, "message": "Frost tomorrow."})
    said = async_mock_service(hass, "assist_satellite", "announce")
    actual_save = obj._schedule_store.async_save

    async def save(data):
        await actual_save(data)
        rt.speech._privacy_generation += 1

    with patch.object(obj, "gather", AsyncMock(return_value={"tomorrow": "Tuesday", "weather": {"templow": -2}})), \
            patch.object(obj._schedule_store, "async_save", side_effect=save):
        freezer.move_to(local + timedelta(seconds=11))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not ai and not said
        assert await obj._schedule_store.async_load() == {"day": dt_util.now().date().isoformat()}
        obj._tick(dt_util.now())
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not ai and not said


@pytest.mark.parametrize('reading', ['missing', 'unknown', 'unavailable', 'restored', 'assumed_state', 'nan', 'inf', 'bad'])
async def test_scheduled_device_followup_never_claims_unverified_outcome(hass, freezer, reading):
    entry = await _setup(hass)
    sensor = 'sensor.test_temperature'
    attrs = {'friendly_name': 'Test temperature', 'unit_of_measurement': '°C'}
    hass.states.async_set(sensor, '18', attrs)
    said = async_mock_service(hass, 'assist_satellite', 'announce')
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform='t', context=None, language='en', assistant=None, device_id=None))
    out = await api.async_call_tool(llm.ToolInput(tool_name='sentient_follow_up', tool_args={
        'minutes': 1, 'about': 'the room warming', 'entity': sensor, 'above': 20,
        'if_done': 'The room is warm.', 'if_not': 'The room is still cold.',
    }))
    assert out['follow_up']['about'] == 'the room warming'
    if reading == 'missing':
        hass.states.async_remove(sensor)
    elif reading in ('restored', 'assumed_state'):
        hass.states.async_set(sensor, '22', {**attrs, reading: True})
    else:
        hass.states.async_set(sensor, reading, attrs)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(said) == 1
    assert "couldn't verify" in said[0].data['message']
    assert 'The room is warm.' not in said[0].data['message'] and 'The room is still cold.' not in said[0].data['message']
    item = next(i for i in entry.runtime_data.timeline.items if i['kind'] == 'loop')
    assert item['detail'] == 'follow-up · not verified'
    assert not entry.runtime_data.loops.items


@pytest.mark.parametrize('case,expected,detail', [
    ('done', 'The room is warm.', 'follow-up · done'),
    ('not_done', 'The room is still cold.', 'follow-up · not done'),
    ('reminder', 'Remember the appointment.', 'follow-up'),
    ('reported', 'The room warming: current reading — Test temperature is 21 °C.', 'follow-up'),
    ('invalid_bound', "I couldn't verify the room warming from the device's reported state.", 'follow-up · not verified'),
    ('invalid_report', "I couldn't verify the room warming from the device's reported state.", 'follow-up · not verified'),
])
async def test_followup_keeps_genuine_comparison_and_plain_reminder_semantics(hass, freezer, case, expected, detail):
    entry = await _setup(hass)
    sensor = 'sensor.test_temperature'
    hass.states.async_set(sensor, '18' if case == 'not_done' else 'nan' if case == 'invalid_report' else '21',
                          {'friendly_name': 'Test temperature', 'unit_of_measurement': '°C'})
    said = async_mock_service(hass, 'assist_satellite', 'announce')
    args = {'minutes': 1, 'about': 'the room warming', 'entity': sensor, 'above': 20,
            'if_done': 'The room is warm.', 'if_not': 'The room is still cold.'}
    if case == 'reminder':
        args = {'minutes': 1, 'about': 'the appointment', 'if_done': 'Remember the appointment.'}
    elif case in ('reported', 'invalid_report'):
        args.pop('above')
    elif case == 'invalid_bound':
        args['above'] = float('nan')
    await hass.services.async_call(DOMAIN, 'follow_up', args, blocking=True, return_response=True)
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(said) == 1 and said[0].data['message'] == expected
    item = next(i for i in entry.runtime_data.timeline.items if i['kind'] == 'loop')
    assert item['detail'] == detail


@pytest.mark.parametrize("animal_source", ["none", "unavailable", "reading"])
async def test_look_ahead_only_primes_animal_weather_from_configured_readable_source(hass, animal_source):
    extra = {"hutch_check": False, "animal_sensors": ["sensor.hutch_temp"] if animal_source != "none" else []}
    hass.states.async_set("sensor.hutch_temp", "4" if animal_source == "reading" else "unavailable",
                          {"friendly_name": "Rabbit hutch Temperature", "device_class": "temperature", "unit_of_measurement": "°C"})
    entry = await _setup(hass, **extra)
    rt = entry.runtime_data
    hass.states.async_set("weather.home", "snowy")

    async def forecasts(_call):
        tomorrow = (dt_util.now() + timedelta(days=1)).replace(hour=12)
        return {"weather.home": {"forecast": [{"datetime": tomorrow.isoformat(), "condition": "snowy", "templow": -4}]}}

    hass.services.async_register("weather", "get_forecasts", forecasts, supports_response=SupportsResponse.ONLY)
    # Earlier wording is not new evidence of animals living here: even if an
    # earlier model hallucinated it, it cannot trigger a second animal warning.
    rt.speech._remember_said("Check the rabbit water tonight.")
    ai = _ai(hass, {"speak": False})
    result = await rt.foresight.async_look_ahead(speak=False)
    assert len(ai) == 1
    instructions = ai[0].data["instructions"]
    if animal_source == "reading":
        assert result["facts"]["animals_living_outside_now"] == ["the rabbit hutch 4°"]
        assert "animal locations explicitly listed in animals_living_outside_now only" in instructions
        assert "water and bedding or shade" in instructions
        assert "Do not invent an animal, species" in instructions
    else:
        assert "animals_living_outside_now" not in result["facts"]
        assert "do not offer animal-related weather preparation, even hypothetically" in instructions
        assert "infer household pets from earlier remarks" in instructions
        assert "water and bedding or shade" not in instructions
    assert not result["said"]
