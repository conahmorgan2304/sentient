"""Phase 3: rules made by voice (read back, made only after a yes), names from face recognition, and the
optional stronger AI — each working when on and doing nothing when off."""

from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, llm
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _api(hass: HomeAssistant):
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                assistant=None, device_id=None))


RULE = {"name": "Back door at night", "when": "back door", "becomes": "opens", "after_dark": True,
        "do": [{"action": "light.turn_on", "target": "kitchen light", "brightness_pct": 30}]}


async def test_rule_by_voice_read_back_then_made_then_runs(hass: HomeAssistant) -> None:
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door", "device_class": "door"})
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen light"})
    hass.states.async_set("sun.sun", "below_horizon")
    entry = await _setup(hass, rules=True)
    rt = entry.runtime_data
    api = await _api(hass)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_make_rule", tool_args=RULE))
    assert out["read_back"] == "When Back door turns on or opens, after dark: turn on Kitchen light at 30%."
    assert rt.lists["rules"].listing() == []  # nothing made until a yes
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_make_rule", tool_args={**RULE, "confirmed": True}))
    assert "made" in out and rt.lists["rules"].listing()[0]["made_by"] == "voice"
    on = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door", "device_class": "door"})
    await hass.async_block_till_done()
    await hass.async_block_till_done()
    assert on and on[-1].data["brightness_pct"] == 30
    # in daylight it doesn't run
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    hass.states.async_set("sun.sun", "above_horizon")
    rt.lists["rules"].update(rt.lists["rules"].listing()[0]["id"], last=None)
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await hass.async_block_till_done()
    assert len(on) == 1


async def test_rules_never_touch_the_alarm(hass: HomeAssistant) -> None:
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    hass.states.async_set("alarm_control_panel.house", "armed_away", {"friendly_name": "House alarm"})
    await _setup(hass, rules=True)
    api = await _api(hass)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_make_rule", tool_args={
        "name": "x", "when": "back door", "do": [{"action": "alarm_control_panel.alarm_disarm", "target": "house alarm"}]}))
    assert "can't" in out["error"]


async def test_rules_off(hass: HomeAssistant) -> None:
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen light"})
    hass.states.async_set("sun.sun", "below_horizon")
    entry = await _setup(hass)
    api = await _api(hass)
    assert "sentient_make_rule" not in [t.name for t in api.tools]  # the voice can't make them
    entry.runtime_data.lists["rules"].upsert({"name": "r", "when_entity": "binary_sensor.back_door", "when_to": "on",
                                              "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.kitchen"}}]})
    on = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await hass.async_block_till_done()
    assert not on  # and none run


async def test_faces_named_privately(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.frigate_sam_last_camera", "None", {"friendly_name": "Frigate Sam Last Camera"})
    hass.states.async_set("sensor.frigate_nan_last_camera", "None", {"friendly_name": "Frigate Nan Last Camera"})
    entry = await _setup(hass, faces=True, face_people=["Sam"])
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("sensor.frigate_sam_last_camera", "gate", {"friendly_name": "Frigate Sam Last Camera"})
    hass.states.async_set("sensor.frigate_nan_last_camera", "gate", {"friendly_name": "Frigate Nan Last Camera"})
    await hass.async_block_till_done()
    rt = entry.runtime_data
    assert [s["name"] for s in rt.faces.recent()] == ["Sam"]  # only the people chosen
    assert any(i["text"] == "Sam seen at the gate" for i in rt.timeline.items)
    assert not said  # never announced
    api = await _api(hass)
    assert "Sam at the gate" in api.api_prompt and "never announce it" in api.api_prompt


async def test_faces_off(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.frigate_sam_last_camera", "None", {"friendly_name": "Frigate Sam Last Camera"})
    entry = await _setup(hass)
    hass.states.async_set("sensor.frigate_sam_last_camera", "gate", {"friendly_name": "Frigate Sam Last Camera"})
    await hass.async_block_till_done()
    assert entry.runtime_data.faces.recent() == []
    assert "Recognised by the cameras" not in (await _api(hass)).api_prompt


async def test_frigate_camera_face_sensor_is_recognised_after_entity_rename(hass):
    frigate = MockConfigEntry(domain="frigate")
    frigate.add_to_hass(hass)
    other = MockConfigEntry(domain="frigate")
    other.add_to_hass(hass)
    registry = er.async_get(hass)
    camera = registry.async_get_or_create("camera", "frigate", f"{frigate.entry_id}:camera:drive_cam",
                                          config_entry=frigate, suggested_object_id="parking")
    source = registry.async_get_or_create("sensor", "frigate", f"{frigate.entry_id}:sensor_recognized_face:drive_cam",
                                          config_entry=frigate, suggested_object_id="arrival_identity")
    global_sensor = registry.async_get_or_create("sensor", "frigate", f"{frigate.entry_id}:sensor_global_face:sam",
                                                 config_entry=frigate, suggested_object_id="sam_last_seen")
    foreign = registry.async_get_or_create("sensor", "frigate", f"{other.entry_id}:sensor_recognized_face:drive_cam",
                                           config_entry=other, suggested_object_id="other_identity")
    entry = await _setup(hass, faces=True, face_people=["Sam"], face_cameras=[camera.entity_id])
    rt = entry.runtime_data
    hass.states.async_set(foreign.entity_id, "Sam")
    hass.states.async_set(source.entity_id, "Nan")
    await hass.async_block_till_done()
    assert rt.faces.recent() == []
    hass.states.async_set(source.entity_id, "Sam")
    hass.states.async_set(global_sensor.entity_id, "Drive Cam")
    await hass.async_block_till_done()
    assert [(row["name"], row["camera"].lower()) for row in rt.faces.recent()] == [("Sam", "drive cam")]
    assert len([row for row in rt.timeline.items if row["text"] == "Sam seen at the drive cam"]) == 1
    assert "don't establish anyone's current location" in rt.faces.prompt_line()
    # The Frigate sensor reset must not erase a historical sighting.
    hass.states.async_set(source.entity_id, "None")
    await hass.async_block_till_done()
    assert [(row["name"], row["camera"].lower()) for row in rt.faces.recent()] == [("Sam", "drive cam")]
    assert len([row for row in rt.timeline.items if row["text"] == "Sam seen at the drive cam"]) == 1


async def test_frigate_last_camera_objects_and_plates_are_not_faces(hass: HomeAssistant) -> None:
    frigate = MockConfigEntry(domain="frigate")
    frigate.add_to_hass(hass)
    registry = er.async_get(hass)
    plate = registry.async_get_or_create("sensor", "frigate", f"{frigate.entry_id}:sensor_global_plate:car1",
                                         config_entry=frigate, suggested_object_id="frigate_car1_last_camera")
    category = registry.async_get_or_create("sensor", "frigate", f"{frigate.entry_id}:sensor_global_object_classification:work_van",
                                            config_entry=frigate, suggested_object_id="frigate_work_van_last_camera")
    rt = (await _setup(hass, faces=True)).runtime_data
    for entity_id in (plate.entity_id, category.entity_id, "sensor.frigate_car_last_camera"):
        hass.states.async_set(entity_id, "drive")
    await hass.async_block_till_done()
    assert rt.faces.recent() == []

    # Legacy name-only face sensors still work when they identify someone.
    hass.states.async_set("sensor.frigate_sam_last_camera", "drive", {"friendly_name": "Frigate Sam Last Camera"})
    await hass.async_block_till_done()
    assert [(sighting["name"], sighting["camera"]) for sighting in rt.faces.recent()] == [("Sam", "drive")]


async def test_stronger_ai_for_security_only_when_chosen(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ai_task_entity="ai_task.usual")
    sent = []

    async def fake(_hass, data):
        sent.append(data.get("entity_id"))
        return {"data": {"person": True, "description": "Someone at the shed."}}

    sec = entry.runtime_data.camsec
    with patch("custom_components.sentient.camsecurity.async_generate", fake):
        await sec._describe("camera.shed")
        sec.options = {**sec.options, "smart_ai_task": "ai_task.smart"}
        await sec._describe("camera.shed")
    assert sent == ["ai_task.usual", "ai_task.smart"]


async def test_rules_page_lists_and_saves(hass: HomeAssistant, hass_ws_client) -> None:
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    await _setup(hass, rules=True)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/items", "kind": "rules"})
    reply = await ws.receive_json()
    assert reply["success"] and reply["result"]["meta"]["title"] == "Rules"
    await ws.send_json({"id": 2, "type": "sentient/items/save", "kind": "rules",
                        "item": {"name": "Door", "when_entity": "binary_sensor.back_door", "when_to": "on"}})
    assert (await ws.receive_json())["success"]


async def test_relevant_memories_when_there_are_many(hass: HomeAssistant) -> None:
    from homeassistant.components.conversation.chat_log import current_chat_log
    from types import SimpleNamespace

    entry = await _setup(hass, prompt_memories=4)
    rt = entry.runtime_data
    rt.memory.add("The rabbits are called Bun and Hop", "household")
    for i in range(8):
        rt.memory.add(f"Note number {i} about the kitchen", "household")
    log = SimpleNamespace(content=[SimpleNamespace(role="user", content="what are the rabbits called?")], conversation_id="c")
    token = current_chat_log.set(log)
    try:
        prompt = (await _api(hass)).api_prompt
    finally:
        current_chat_log.reset(token)
    assert "Bun and Hop" in prompt  # matched what was asked, though it's the oldest
    api = await _api(hass)
    old = [m for m in rt.memory.recent(24) if m.category != "correction"][:4]
    assert api.api._memories(rt, 4, False) == old  # off: exactly as before


async def test_known_cars_named_from_the_same_look(hass: HomeAssistant, spot_camera) -> None:
    from homeassistant.core import ServiceCall, SupportsResponse

    hass.states.async_set("camera.gate", "idle")
    entry = await _setup(hass, known_cars="Sam: dark grey hatchback\nNan: red Fiat")
    rt = entry.runtime_data
    rt.spots.set("camera.gate", "drive", [0.1, 0.4, 0.6, 0.9])
    replies = iter([{"cars": 0}, {"cars": 1, "description": "dark grey hatchback", "whose": "Sam"}])
    calls = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": next(replies)}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    await rt.drive.async_check(force=True)
    await rt.drive.async_check(force=True)
    assert "Sam" not in calls[-1].data["instructions"]
    assert "whose" not in calls[-1].data["structure"]
    assert rt.timeline.items[0]["text"] == "Sam's car arrived on the drive — now dark grey hatchback"
    assert "(Sam's)" in rt.drive.prompt_line()


async def test_no_known_cars_no_names(hass: HomeAssistant, spot_camera) -> None:
    from homeassistant.core import ServiceCall, SupportsResponse

    hass.states.async_set("camera.gate", "idle")
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.spots.set("camera.gate", "drive", [0.1, 0.4, 0.6, 0.9])
    calls = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": {"cars": 1, "description": "dark grey hatchback"}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    await rt.drive.async_check(force=True)
    assert "whose" not in calls[-1].data["structure"] and "Known household" not in calls[-1].data["instructions"]


async def test_event_clip_watched(hass: HomeAssistant, aioclient_mock, tmp_path, hass_admin_user) -> None:
    from homeassistant.core import ServiceCall, SupportsResponse

    hass.config.media_dirs = {"local": str(tmp_path)}
    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    hass.states.async_set("camera.front_door", "idle", {"friendly_name": "Front door"})
    entry = await _setup(hass, event_clips=True)
    # The latest retained Frigate clip can be older than Sentient's local seven-day index.
    from homeassistant.util import dt as dt_util
    from datetime import timedelta

    aioclient_mock.get("http://frigate:5000/api/events", json=[{
        "id": "abc.123", "camera": "front_door", "start_time": (dt_util.utcnow() - timedelta(days=10)).timestamp(),
        "label": "person", "has_clip": True,
    }])
    aioclient_mock.get("http://frigate:5000/api/events/abc.123/clip.mp4", content=b"\x00\x00\x00 ftypmp4 fake clip")
    sent = []

    async def generate(call: ServiceCall):
        sent.append(call)
        return {"conversation_id": "x", "data": "A courier left a parcel by the door and went."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    from homeassistant.core import Context

    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id),
                                                              language="en", assistant=None, device_id=None))
    with patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
        out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_what_happened", tool_args={"camera": "front door"}))
    assert out["what_happened"] == "A courier left a parcel by the door and went."
    assert sent[0].data["attachments"][0]["media_content_type"] == "video/mp4"
    await hass.async_block_till_done()
    assert not (tmp_path / "sentient" / "clip_front_door.mp4").exists()  # deleted once watched


async def test_event_clips_off(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    api = await _api(hass)
    assert "sentient_what_happened" not in [t.name for t in api.tools]
    assert "skipped" in await entry.runtime_data.clips.async_what_happened("camera.front_door")


TRAIN = "1793190000.5-abc123-1793190001.2-Sam-0.62.webp"


async def test_face_teaching_asks_the_phone_and_teaches_frigate(hass: HomeAssistant, aioclient_mock) -> None:
    import asyncio

    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    hass.states.async_set("notify.my_phone", "unknown")
    hass.states.async_set("binary_sensor.front_door_doorbell_person_occupancy", "on")
    entry = await _setup(hass, face_teach=True, door_camera="camera.front_door_doorbell",
                         notify_targets=["notify.my_phone"])
    phone = async_mock_service(hass, "notify", "mobile_app_my_phone")
    tablet = async_mock_service(hass, "notify", "mobile_app_hallway_tablet")
    aioclient_mock.get("http://frigate:5000/api/faces", json={"train": [TRAIN, "999.1-zzz-1.0-unknown-0.3.webp"],
                                                               "Alex": ["a.webp"], "Sam": ["b.webp"]})
    aioclient_mock.get("http://frigate:5000/api/events", json=[{"id": "1793190000.5-abc123"}])
    aioclient_mock.post("http://frigate:5000/api/faces/train/Sam/classify", json={"success": True})
    with patch("custom_components.sentient.faces.SETTLE", 0):
        hass.states.async_set("binary_sensor.front_door_doorbell_person_occupancy", "off")
        await hass.async_block_till_done()
        await asyncio.sleep(0)
        await hass.async_block_till_done()
    assert phone and not tablet  # only the phone, never the tablets
    data = phone[-1].data["data"]
    assert [a["title"] for a in data["actions"]] == ["Sam", "Alex", "Someone else…"]  # Frigate's guess first
    assert data["image"] == "/api/frigate/notifications/1793190000.5-abc123/thumbnail.jpg"
    hass.bus.async_fire("mobile_app_notification_action", {"action": data["actions"][0]["action"]})
    await hass.async_block_till_done()
    posted = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert str(posted[-1][1]).endswith("/api/faces/train/Sam/classify") and posted[-1][2] == {"training_file": TRAIN}
    rt = entry.runtime_data
    assert rt.faces.taught == 1 and any("Sam's face" in i["text"] for i in rt.timeline.items)
    # asked once per face, and not again straight away
    assert "skipped" in await rt.faces.async_ask("front_door_doorbell")


async def test_face_teaching_typed_name_makes_a_new_person(hass: HomeAssistant, aioclient_mock) -> None:
    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    hass.states.async_set("notify.my_phone", "unknown")
    entry = await _setup(hass, face_teach=True, face_teach_cameras=["camera.front_door_doorbell"],
                         notify_targets=["notify.my_phone"])
    phone = async_mock_service(hass, "notify", "mobile_app_my_phone")
    aioclient_mock.get("http://frigate:5000/api/faces", json={"train": [TRAIN], "Alex": []})
    aioclient_mock.get("http://frigate:5000/api/events", json=[{"id": "1793190000.5-abc123"}])
    aioclient_mock.post("http://frigate:5000/api/faces/Nan/create", json={"success": False})
    aioclient_mock.post("http://frigate:5000/api/faces/train/Nan/classify", json={"success": True})
    out = await entry.runtime_data.faces.async_ask("front_door_doorbell")
    assert out["names"] == ["Alex"]
    other = phone[-1].data["data"]["actions"][1]
    assert other["title"] == "Someone else…" and phone[-1].data["data"]["actions"][2]["title"] == "Not someone we know"
    hass.bus.async_fire("mobile_app_notification_action", {"action": "nope"})
    hass.bus.async_fire("mobile_app_notification_action", {"action": other["action"], "reply_text": "nan"})
    await hass.async_block_till_done()
    paths = [str(c[1]) for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert paths[-2].endswith("/faces/Nan/create") and paths[-1].endswith("/faces/train/Nan/classify")


async def test_face_teaching_off(hass: HomeAssistant, aioclient_mock) -> None:
    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    hass.states.async_set("notify.my_phone", "unknown")
    hass.states.async_set("binary_sensor.front_door_doorbell_person_occupancy", "on")
    entry = await _setup(hass, door_camera="camera.front_door_doorbell", notify_targets=["notify.my_phone"])
    phone = async_mock_service(hass, "notify", "mobile_app_my_phone")
    hass.states.async_set("binary_sensor.front_door_doorbell_person_occupancy", "off")
    await hass.async_block_till_done()
    assert not phone and not aioclient_mock.mock_calls
    assert "skipped" in await entry.runtime_data.faces.async_ask("front_door_doorbell")
