"""House check, the voice action log, 'why didn't you say', wear, fights and frozen cameras."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN, EVENT_HEALTH_CHANGED
from custom_components.sentient.watchdog import drain_rate

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _api(hass):
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="test", context=None, language="en",
                                                                 assistant="conversation", device_id=None))


async def test_house_check_gathers_everything(hass: HomeAssistant) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    async_expose_entity(hass, "conversation", "binary_sensor.back_door", True)
    async_expose_entity(hass, "conversation", "binary_sensor.private_door", False)
    hass.states.async_set("binary_sensor.back_door", "on", {"device_class": "door", "friendly_name": "Back door"})
    hass.states.async_set("binary_sensor.private_door", "on", {"device_class": "door", "friendly_name": "Private door"})
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen light"})
    hass.states.async_set("climate.hall", "heat", {"temperature": 20, "current_temperature": 18, "friendly_name": "Heating"})
    await _setup(hass)
    out = await (await _api(hass)).async_call_tool(llm.ToolInput(tool_name="sentient_house_check", tool_args={}))
    assert out["security"]["open"] == ["Back door"]
    assert "Private door" not in out["security"]["summary"]
    assert out["lights_and_fans_on"] == ["Kitchen light"]
    assert out["thermostats"] == ["Heating: heat, set to 20°, now 18°"]
    assert out["house"] == "awake"


async def test_voice_actions_go_on_the_timeline(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    conv = entry.runtime_data.conversations
    conv._chat("c1", "content_added", {"content": {"role": "tool_result", "tool_name": "HassTurnOff", "tool_result": {
        "response_type": "action_done", "data": {"success": [{"name": "Kitchen light", "type": "entity", "id": "light.k"}],
                                                 "failed": [{"name": "Landing light", "type": "entity", "id": "light.l"}]}}}})
    conv._chat("c1", "content_added", {"content": {"role": "tool_result", "tool_name": "GetLiveContext", "tool_result": {"x": 1}}})
    conv._chat("c1", "content_added", {"content": {"role": "tool_result", "tool_name": "sentient_remind",
                                                   "tool_args": {"what": "bins out"}, "tool_result": {"ok": True}}})
    voice = [i for i in entry.runtime_data.timeline.items if i["kind"] == "voice"]
    assert [i["text"] for i in voice] == ["Remind: bins out", "Turned off Kitchen light"]
    assert voice[1]["detail"] == "by voice; didn't work: Landing light"


async def test_why_didnt_you_say(hass: HomeAssistant, freezer) -> None:
    freezer.move_to("2026-10-27T15:00:00+00:00")
    entry = await _setup(hass)
    entry.runtime_data.noticer.decisions.appendleft({"time": "2026-10-27T14:02:00", "changes": ["Washing machine: running → off"],
                                                     "result": "skipped: quiet_hours"})
    out = await (await _api(hass)).async_call_tool(llm.ToolInput(
        tool_name="sentient_why", tool_args={"what": "why didn't you tell me the washing machine finished"}))
    assert out["noticed_but_not_said"] == ["14:02 noticed Washing machine: running → off — skipped: quiet_hours"]
    freezer.move_to("2026-10-28T15:00:00+00:00")
    recent = await (await _api(hass)).async_call_tool(llm.ToolInput(
        tool_name="sentient_why", tool_args={"what": "why didn't you tell me the washing machine finished"}))
    assert "noticed_but_not_said" not in recent


async def test_appliance_wearing_out(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    hass.states.async_set("vacuum.robot", "docked", {"friendly_name": "Robot"})
    rt = entry.runtime_data
    rt.appliances.runs["vacuum.robot"] = [40, 41, 39, 42, 40, 58, 60, 61]
    now = dt_util.utcnow()
    rt.appliances.errors["vacuum.robot"] = [(now - timedelta(days=d)).isoformat() for d in (1, 2, 3)]
    texts = [i["text"] for i in rt.watchdog.issues()]
    assert "Robot is taking longer to finish than it used to (about 60 min, was 40)" in texts
    assert "Robot has got stuck or not made it back 3 times this week" in texts
    rt.health.async_check()
    assert any(i["kind"] == "wear" for i in rt.health.issues)


async def test_battery_draining_faster(hass: HomeAssistant) -> None:
    today = dt_util.now()
    day = lambda n: (today - timedelta(days=n)).date().isoformat()  # noqa: E731
    rows = [[day(n), 100 - (45 - n) * 0.5] for n in range(45, 14, -1)]  # 0.5%/day back then
    level = rows[-1][1]
    rows += [[day(n), level - (15 - n) * 2] for n in range(14, -1, -1)]  # 2%/day lately
    assert round(drain_rate(rows, 0, 14, today), 1) == 2.0 and round(drain_rate(rows, 15, 45, today), 1) == 0.5
    hass.states.async_set("sensor.door_battery", "60", {"device_class": "battery", "friendly_name": "Door battery"})
    entry = await _setup(hass)
    entry.runtime_data.watchdog.batteries["sensor.door_battery"] = rows
    # 22 Nov: no longer a House health problem (the battery forecast says when to change it)
    assert not any("running down" in i.get("text", "") for i in entry.runtime_data.watchdog.issues())


def test_rebounds_and_sensor_noise_do_not_accumulate_as_battery_drain() -> None:
    today = dt_util.now()
    days = [(today - timedelta(days=age)).date().isoformat() for age in range(7, -1, -1)]
    oscillating = list(zip(days, (45, 70, 46, 71, 47, 72, 78, 73)))
    assert drain_rate(oscillating, 0, 30, today) is None
    jitter = list(zip(days, (50, 49, 50, 48, 51, 50, 49, 50)))
    assert drain_rate(jitter, 0, 30, today) == 0
    replaced = list(zip(days, (55, 51, 90, 88, 86, 84, 82, 80)))
    malformed = [[], None, [None, 80], ["not a date", 100], [days[-2], "inf"], [days[-1], 200]]
    assert drain_rate([*replaced, *malformed], 0, 30, today) == 2
    assert drain_rate([replaced[-1]] * 8, 0, 30, today) is None


async def test_fresh_battery_rebound_invalidates_the_previous_cycle(hass: HomeAssistant) -> None:
    dog = (await _setup(hass)).runtime_data.watchdog
    sensor = "sensor.back_door_battery"
    attrs = {"device_class": "battery", "unit_of_measurement": "%"}
    today = dt_util.now().date()
    dog.batteries[sensor] = [[(today - timedelta(days=age)).isoformat(), 20 + 2 * age]
                             for age in range(10, -1, -1)]
    hass.states.async_set(sensor, "20", attrs)
    assert dog.battery_forecasts()[0]["days"] == 10
    hass.states.async_set(sensor, "3", {**attrs, "unit_of_measurement": "V"})
    assert not dog.battery_forecasts()
    dog.sample()
    assert dog.batteries[sensor][-1][1] == 20
    hass.states.async_set(sensor, "80", attrs)
    assert not dog.battery_forecasts()
    assert dog.batteries[sensor][-1][1] == 20


def _register_device(hass: HomeAssistant, name: str):
    from homeassistant.helpers import device_registry as dr

    cfg = MockConfigEntry(domain="tuya_local")
    cfg.add_to_hass(hass)
    return dr.async_get(hass).async_get_or_create(config_entry_id=cfg.entry_id, identifiers={("tuya_local", name)}, name=name)


async def test_device_keeps_dropping_offline(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    _register_device(hass, "Hall plug")
    dog = entry.runtime_data.watchdog
    dog._offline = set()
    for _ in range(4):
        hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {"offline:Hall plug": "Hall plug is offline"}})
        await hass.async_block_till_done()
        hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {}})
        await hass.async_block_till_done()
    assert any(i["text"] == "Hall plug has dropped offline 4 times this week" for i in dog.issues())


async def test_automations_fighting(hass: HomeAssistant) -> None:
    hass.states.async_set("light.hall", "off", {"friendly_name": "Hall light"})
    entry = await _setup(hass)
    for n in range(3):
        a, b = Context(), Context()
        hass.bus.async_fire("automation_triggered", {"name": "Hall on at dusk", "entity_id": "automation.a"}, context=a)
        hass.states.async_set("light.hall", "on", {"friendly_name": "Hall light"}, context=a)
        hass.bus.async_fire("automation_triggered", {"name": "Lights off when empty", "entity_id": "automation.b"}, context=b)
        hass.states.async_set("light.hall", "off", {"friendly_name": "Hall light"}, context=b)
        await hass.async_block_till_done()
    texts = [i["text"] for i in entry.runtime_data.watchdog.issues()]
    assert any("Hall on at dusk and Lights off when empty keep switching Hall light back and forth" in t for t in texts)


async def test_a_person_switching_is_not_a_fight(hass: HomeAssistant) -> None:
    hass.states.async_set("light.hall", "off")
    entry = await _setup(hass)
    for _ in range(4):
        a = Context()
        hass.bus.async_fire("automation_triggered", {"name": "Hall on"}, context=a)
        hass.states.async_set("light.hall", "on", context=a)
        hass.states.async_set("light.hall", "off", context=Context(user_id="someone"))
        await hass.async_block_till_done()
    assert not entry.runtime_data.watchdog.issues()


async def test_frozen_camera(hass: HomeAssistant) -> None:
    from homeassistant.components.camera import Image

    hass.states.async_set("camera.gate", "streaming", {"supported_features": 2, "friendly_name": "Gate"})
    hass.states.async_set("camera.gate_person", "idle", {"supported_features": 0})
    entry = await _setup(hass)
    dog = entry.runtime_data.watchdog
    with patch("homeassistant.components.camera.async_get_image", return_value=Image("image/jpeg", b"same")) as get:
        await dog.async_check_cameras()
        dog.cams["camera.gate"]["since"] = (dt_util.utcnow() - timedelta(hours=4)).isoformat()
        await dog.async_check_cameras()
    assert [c.args[1] for c in get.call_args_list] == ["camera.gate", "camera.gate"]  # snapshot cameras skipped
    assert any(i["text"].startswith("Gate's picture hasn't changed for 4 hours") for i in dog.issues())
    with patch("homeassistant.components.camera.async_get_image", return_value=Image("image/jpeg", b"new")):
        await dog.async_check_cameras()
    assert not any(i["kind"] == "frozen" for i in dog.issues())


async def test_webrtc_only_camera_is_not_called_frozen(hass: HomeAssistant) -> None:
    from types import SimpleNamespace
    from homeassistant.components.camera import DATA_COMPONENT, Image

    hass.states.async_set("camera.nest", "streaming", {"supported_features": 2, "friendly_name": "Nest"})
    hass.states.async_set("camera.gate", "streaming", {"supported_features": 2, "friendly_name": "Gate"})
    entry = await _setup(hass)
    dog = entry.runtime_data.watchdog
    caps = {"camera.nest": {"web_rtc"}, "camera.gate": {"hls"}}
    fake = SimpleNamespace(get_entity=lambda eid: SimpleNamespace(camera_capabilities=SimpleNamespace(frontend_stream_types=caps[eid])))
    hass.data[DATA_COMPONENT] = fake
    assert dog._webrtc_only("camera.nest") and not dog._webrtc_only("camera.gate")
    with patch("homeassistant.components.camera.async_get_image", return_value=Image("image/jpeg", b"same")) as get:
        await dog.async_check_cameras()
        for seen in dog.cams.values():
            seen["since"] = (dt_util.utcnow() - timedelta(hours=12)).isoformat()
        await dog.async_check_cameras()
    assert "camera.nest" not in [c.args[1] for c in get.call_args_list]
    texts = [i["text"] for i in dog.issues() if i["kind"] == "frozen"]
    assert texts and all("Nest" not in t for t in texts)


async def test_camera_that_cannot_be_inspected_is_still_checked(hass: HomeAssistant) -> None:
    hass.states.async_set("camera.gate", "streaming", {"supported_features": 2})
    entry = await _setup(hass)
    assert entry.runtime_data.watchdog._webrtc_only("camera.gate") is False


async def test_guard_puts_back_what_the_voice_switched_by_mistake(hass: HomeAssistant) -> None:
    from homeassistant.helpers import area_registry as ar, entity_registry as er
    from pytest_homeassistant_custom_component.common import async_mock_service

    areas, ents = ar.async_get(hass), er.async_get(hass)
    garden, girls = areas.async_create("Garden"), areas.async_create("Girls room")
    for obj, area in (("shed_light", garden.id), ("projector", girls.id), ("landing", None)):
        ents.async_get_or_create("light", "test", obj, suggested_object_id=obj)
        if area:
            ents.async_update_entity(f"light.{obj}", area_id=area)
    hass.states.async_set("light.shed_light", "on", {"friendly_name": "Shed light"})
    hass.states.async_set("light.projector", "on", {"friendly_name": "girls projector Background"})
    hass.states.async_set("light.landing", "off", {"friendly_name": "Landing light"})
    entry = await _setup(hass)
    calls = async_mock_service(hass, "homeassistant", "turn_on")
    # the voice turned off everything
    for e in ("light.shed_light", "light.projector"):
        hass.states.async_set(e, "off", hass.states.get(e).attributes)
    await hass.async_block_till_done()
    conv = entry.runtime_data.conversations
    conv._chat("c9", "content_added", {"content": {"role": "user", "content": "turn off the shed light"}})
    targets = [{"name": n, "type": "entity", "id": e} for e, n in
               (("light.shed_light", "Shed light"), ("light.projector", "girls projector Background"), ("light.landing", "Landing light"))]
    conv._chat("c9", "content_added", {"content": {"role": "tool_result", "tool_name": "assist__intent__HassTurnOff",
                                                   "tool_result": {"data": {"success": targets, "failed": []}}}})
    await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in calls] == ["light.projector"]  # the landing was already off; the shed was asked for
    texts = [i["text"] for i in entry.runtime_data.timeline.items if i["kind"] == "voice"]
    assert texts[0] == "Put back girls projector Background"
    assert texts[1].startswith("Turned off Shed light")


async def test_guard_leaves_whole_house_requests_alone(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    targets = [{"name": f"L{n}", "type": "entity", "id": f"light.l{n}"} for n in range(5)]
    assert entry.runtime_data.conversations.guard.mistakes("turn off all the lights", targets) == []
    assert entry.runtime_data.conversations.guard.mistakes("lights off please", targets) == []  # nothing named: leave it


async def test_drive_backs_off_when_nothing_changes(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    drive = entry.runtime_data.drive
    assert drive.cooldown() == timedelta(minutes=3)
    drive._same = 3
    assert drive.cooldown() == timedelta(minutes=24)
    drive._same = 10
    assert drive.cooldown() == timedelta(hours=1)


async def test_phone_batteries_are_not_house_problems(hass: HomeAssistant) -> None:
    from homeassistant.helpers import entity_registry as er

    er.async_get(hass).async_get_or_create("sensor", "mobile_app", "p1", suggested_object_id="phone_battery")
    hass.states.async_set("sensor.phone_battery", "9", {"device_class": "battery"})
    hass.states.async_set("sensor.door_battery", "5", {"device_class": "battery", "friendly_name": "Door battery"})
    entry = await _setup(hass)
    entry.runtime_data.health.async_check()
    assert [i["name"] for i in entry.runtime_data.health.issues if i["kind"] == "battery"] == ["Door battery"]


async def test_curiosity_never_asks_about_people(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    cur = entry.runtime_data.curiosity
    assert not cur.wonder("Could you tell me who the regular visitors were yesterday?")
    assert cur.wonder("What's the garage light for at 7pm?")


async def test_no_heating_offer_when_it_is_already_warming(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.hall_temp", "17")
    hass.states.async_set("climate.hall", "auto", {"temperature": 20, "current_temperature": 18.9})
    entry = await _setup(hass)
    offers = entry.runtime_data.offers
    offer = {"id": "o1", "name": "Heating on", "below_entity": "sensor.hall_temp", "below": 19,
             "actions": [{"action": "climate.set_temperature", "target": {"entity_id": "climate.hall"}, "data": {"temperature": 21}}]}
    assert not offers.ready(offer)
    hass.states.async_set("climate.hall", "auto", {"temperature": 18, "current_temperature": 18.9})
    assert offers.ready(offer)


async def test_no_heating_offer_when_already_set_that_high(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.hall_temp", "17")
    hass.states.async_set("climate.hall", "auto", {"temperature": 20, "current_temperature": 19.9})
    entry = await _setup(hass)
    offers = entry.runtime_data.offers
    offer = {"id": "o1", "name": "Heating on", "below_entity": "sensor.hall_temp", "below": 19,
             "actions": [{"action": "climate.set_temperature", "target": {"entity_id": "climate.hall"}, "data": {"temperature": 20}}]}
    assert not offers.ready(offer)
    hass.states.async_set("climate.hall", "auto", {"temperature": 18, "current_temperature": 19.9})
    assert offers.ready(offer)


async def test_a_tool_with_missing_arguments_does_not_crash_the_voice(hass: HomeAssistant) -> None:
    from homeassistant.helpers import llm

    from custom_components.sentient.const import DOMAIN

    await _setup(hass)
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_look", tool_args={}))
    assert "wrong arguments" in out["error"]
    # 17–18 Nov: no question is fine now — it just looks ("What can you see?")
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_look", tool_args={"camera": "garden"}))
    assert "wrong arguments" not in out.get("error", "")


async def test_announce_to_several_rooms_or_everywhere(hass: HomeAssistant) -> None:
    from homeassistant.helpers import area_registry as ar, entity_registry as er
    from pytest_homeassistant_custom_component.common import async_mock_service

    areas = ar.async_get(hass)
    ents = er.async_get(hass)
    for oid, room in (("kitchen", "Kitchen"), ("landing", "Upstairs"), ("lounge", "Living room")):
        ents.async_get_or_create("assist_satellite", "test", oid, suggested_object_id=oid)
        ents.async_update_entity(f"assist_satellite.{oid}", area_id=areas.async_create(room).id)
        hass.states.async_set(f"assist_satellite.{oid}", "idle", {"supported_features": 3})
    await _setup(hass, speakers=["assist_satellite.kitchen", "assist_satellite.landing", "assist_satellite.lounge"],
                 quiet_start="23:59:00", quiet_end="00:00:00")
    said = async_mock_service(hass, "assist_satellite", "announce")
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_announce", tool_args={
        "message": "Dinner's ready.", "speaker": "kitchen and upstairs"}))
    assert out["spoken"] and sorted(e for c in said[-2:] for e in c.data["entity_id"]) == ["assist_satellite.kitchen", "assist_satellite.landing"]
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_announce", tool_args={
        "message": "Film's starting.", "speaker": "everywhere"}))
    assert out["spoken"] and len({e for c in said[-3:] for e in c.data["entity_id"]}) == 3


async def test_camera_timeouts_and_exclusion_do_not_leave_a_stale_freeze(hass):
    from unittest.mock import AsyncMock
    from homeassistant.components.camera import CameraEntityFeature, Image

    entry = await _setup(hass)
    dog = entry.runtime_data.watchdog
    camera = "camera.gate"
    hass.states.async_set(camera, "streaming", {"supported_features": CameraEntityFeature.STREAM})
    with patch("homeassistant.components.camera.async_get_image", new=AsyncMock(return_value=Image("image/jpeg", b"frame"))):
        await dog.async_check_cameras()
    dog.cams[camera]["since"] = (dt_util.utcnow() - timedelta(hours=4)).isoformat()
    assert any(issue["kind"] == "frozen" for issue in dog.issues())
    with patch("homeassistant.components.camera.async_get_image", new=AsyncMock(side_effect=TimeoutError)):
        await dog.async_check_cameras()
        assert not dog.issues()
        await dog.async_check_cameras()
    assert [issue["kind"] for issue in dog.issues()] == ["snapshot_failed"]
    with patch("custom_components.sentient.cameras.cameras", return_value=[]):
        assert not dog.issues()
        await dog.async_check_cameras()
        assert not dog.cams


async def _flapping(hass, dog, name="Bedroom wax melt", times=4):
    dog._offline = set()
    for _ in range(times):
        hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {f"offline:{name}": f"{name} is offline"}})
        await hass.async_block_till_done()
        hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {}})
        await hass.async_block_till_done()


async def test_stop_flagging_a_device_clears_its_drop_count(hass: HomeAssistant, hass_ws_client) -> None:
    """12 Nov: the bedroom wax melt was unplugged, but "dropped offline 22 times this week" stayed for days."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    entry = await _setup(hass)
    plug_entry = MockConfigEntry(domain="tuya_local")
    plug_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=plug_entry.entry_id, identifiers={("tuya_local", "wax")},
                                                     name="Bedroom wax melt")
    reg = er.async_get(hass)
    from homeassistant.helpers.entity import EntityCategory

    reg.async_get_or_create("sensor", "tuya_local", "wax_power", device_id=device.id, config_entry=plug_entry,
                            suggested_object_id="bedroom_waxmelt_power")
    reg.async_get_or_create("sensor", "tuya_local", "wax_rssi", device_id=device.id, config_entry=plug_entry,
                            suggested_object_id="bedroom_waxmelt_signal", entity_category=EntityCategory.DIAGNOSTIC)
    reg.async_get_or_create("switch", "tuya_local", "wax", device_id=device.id, config_entry=plug_entry,
                            suggested_object_id="bedroom_waxmelt")
    dog = entry.runtime_data.watchdog
    await _flapping(hass, dog)
    issue = next(i for i in dog.issues() if i.get("device") == "Bedroom wax melt")
    assert issue["device_id"] == device.id

    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "sentient/health/ignore", "device_id": device.id})
    result = await client.receive_json()
    assert result["success"] and result["result"]["ignored"] == ["switch.bedroom_waxmelt"]
    await hass.async_block_till_done()
    assert entry.options["health_ignore"] == ["switch.bedroom_waxmelt"]  # one entry for the device, its switch
    await client.send_json({"id": 2, "type": "sentient/health/ignore", "device_id": device.id})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert entry.options["health_ignore"] == ["switch.bedroom_waxmelt"]  # pressed twice: still one entry
    assert not [i for i in entry.runtime_data.watchdog.issues() if "wax melt" in i.get("text", "")]
    assert "Bedroom wax melt" not in entry.runtime_data.watchdog.drops


async def test_a_removed_device_is_forgotten_not_flagged_for_a_week(hass: HomeAssistant) -> None:
    """2 Dec: a camera was fitted, flapped on its IP address, then sent back. It no longer exists, so nothing in
    Settings could ignore it, yet "192.168.1.202 has dropped offline 6 times this week" stayed on House health."""
    from homeassistant.helpers import device_registry as dr

    entry = await _setup(hass)
    dog = entry.runtime_data.watchdog
    device = _register_device(hass, "192.168.1.202")
    await _flapping(hass, dog, "192.168.1.202", times=6)
    assert any("192.168.1.202" in i.get("text", "") for i in dog.issues())  # still there: still flagged

    dr.async_get(hass).async_remove_device(device.id)
    assert not [i for i in dog.issues() if "192.168.1.202" in i.get("text", "")]
    assert "192.168.1.202" not in dog.drops  # its history goes too, so it cannot come back


async def test_a_name_with_no_device_but_a_live_entity_is_kept(hass: HomeAssistant) -> None:
    """House health falls back to an entity id when a device has no name; that is still something real."""
    hass.states.async_set("switch.hall_plug", "on", {"friendly_name": "Hall plug"})
    entry = await _setup(hass)
    dog = entry.runtime_data.watchdog
    await _flapping(hass, dog, "switch.hall_plug", times=4)
    assert any("switch.hall_plug" in i.get("text", "") for i in dog.issues())


async def test_a_device_offline_right_now_is_not_also_called_dropping(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    dog = entry.runtime_data.watchdog
    await _flapping(hass, dog, "Hall plug")
    hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {"offline:Hall plug": "Hall plug is offline"}})
    await hass.async_block_till_done()
    assert not [i for i in dog.issues() if "Hall plug" in i.get("text", "")]  # House health already says "offline"


async def test_stop_flagging_picks_the_real_device_when_two_share_a_name(hass):
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.const import DOMAIN

    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova"}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    cloud, local = MockConfigEntry(domain="tuya"), MockConfigEntry(domain="tuya_local")
    cloud.add_to_hass(hass)
    local.add_to_hass(hass)
    devs = dr.async_get(hass)
    devs.async_get_or_create(config_entry_id=cloud.entry_id, identifiers={("tuya", "x")}, name="bedroom waxmelt")
    real = devs.async_get_or_create(config_entry_id=local.entry_id, identifiers={("tuya_local", "y")}, name="bedroom waxmelt")
    er.async_get(hass).async_get_or_create("switch", "tuya_local", "y", device_id=real.id, suggested_object_id="bedroom_waxmelt")
    assert entry.runtime_data.watchdog._device_id("bedroom waxmelt") == real.id


async def test_a_vacuum_driven_by_remote_isnt_stuck(hass: HomeAssistant, freezer) -> None:
    """17 Nov live: remote control went cleaning → idle → cleaning three times, then docked; each idle was "stuck"."""
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    hass.states.async_set("vacuum.robot", "docked", {"friendly_name": "Robot"})
    entry = await _setup(hass)
    app = entry.runtime_data.appliances

    async def to(state: str, minutes: float = 0) -> None:
        freezer.tick(timedelta(minutes=minutes))
        hass.states.async_set("vacuum.robot", state, {"friendly_name": "Robot"})
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    for _ in range(3):
        await to("cleaning", 2)
        await to("idle", 4)
    await to("docked", 3)
    for _ in range(70):  # an hour on
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert app.errors.get("vacuum.robot", []) == []
    assert "vacuum.robot" not in app.running
    # left off its dock for over an hour: that one counts
    await to("cleaning", 1)
    await to("idle", 5)
    for _ in range(65):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert len(app.errors["vacuum.robot"]) == 1 and "vacuum.robot" not in app.running


async def test_heating_already_on_is_offered_a_turn_up_not_put_on(hass: HomeAssistant) -> None:
    """23 Nov: "It has dropped to 18 degrees in here. Shall I put the heating on?" with the heating on at 18."""
    hass.states.async_set("climate.hall", "heat_cool", {"temperature": 18, "current_temperature": 18.1})
    entry = await _setup(hass)
    offers = entry.runtime_data.offers
    offer = entry.runtime_data.offers.items.upsert({
        "name": "Heating on", "below_entity": "climate.hall", "below": 19, "areas": [], "times": "",
        "questions": "It has dropped to {value} degrees in here. Shall I put the heating on?",
        "actions": [{"action": "climate.set_temperature", "target": {"entity_id": "climate.hall"}, "data": {"temperature": 20}}]})
    asked = []

    async def ask(question, **kw):
        asked.append(question)
        return type("R", (), {"as_dict": lambda self: {}})()
    entry.runtime_data.speech.async_ask = ask
    await offers.async_ask(offer)
    assert asked == ["It's 18.1 degrees in here, and the heating's on at 18. Shall I turn it up to 20?"]
    from custom_components.sentient.offers import agreed

    assert agreed(asked[0]) == "Okay, I'll turn it up to 20."
    # really off: asked as written
    hass.states.async_set("climate.hall", "off", {"temperature": 18, "current_temperature": 17})
    offer = offers.items.items[offer["id"]]
    asked.clear()
    await offers.async_ask(offer)
    assert asked == ["It has dropped to 17 degrees in here. Shall I put the heating on?"]


async def test_heating_offer_reads_the_room_it_is_asked_in(hass: HomeAssistant) -> None:
    """14 Dec: walking into the living room (18.4) heard "it's 19 degrees in here" from the hallway thermostat."""
    from homeassistant.helpers import area_registry as ar, entity_registry as er

    hall = ar.async_get(hass).async_get_or_create("Hallway")
    lounge = ar.async_get(hass).async_get_or_create("Living Room")
    reg = er.async_get(hass)
    reg.async_get_or_create("climate", "test", "hall_stat", suggested_object_id="hall")
    reg.async_update_entity("climate.hall", area_id=hall.id)
    reg.async_get_or_create("sensor", "test", "lounge_t", suggested_object_id="lounge_temperature")
    reg.async_update_entity("sensor.lounge_temperature", area_id=lounge.id)
    hass.states.async_set("climate.hall", "off", {"temperature": 18, "current_temperature": 18.7})
    hass.states.async_set("sensor.lounge_temperature", "18.44", {"device_class": "temperature"})
    entry = await _setup(hass)
    offers = entry.runtime_data.offers
    offer = offers.items.upsert({
        "name": "Heating on", "below_entity": "climate.hall", "below": 19, "areas": [lounge.id], "times": "",
        "questions": "It has dropped to {value} degrees in here. Shall I put the heating on?",
        "actions": [{"action": "climate.set_temperature", "target": {"entity_id": "climate.hall"}, "data": {"temperature": 20}}]})
    asked = []

    async def ask(question, **kw):
        asked.append(question)
        return type("R", (), {"as_dict": lambda self: {}})()
    entry.runtime_data.speech.async_ask = ask
    await offers.async_ask(offer, lounge.id, force=False)
    assert asked == ["It has dropped to 18.4 degrees in here. Shall I put the heating on?"]
    # the living room is warm enough even though the hall isn't: no offer there
    hass.states.async_set("sensor.lounge_temperature", "19.6", {"device_class": "temperature"})
    offers._last_any = None
    offer = offers.items.update(offer["id"], last=None) or offers.items.items[offer["id"]]
    assert (await offers.async_ask(offer, lounge.id, force=False)) == {'error': 'That offer is no longer ready'}
    assert len(asked) == 1


async def test_recent_drop_counts_and_trust_cannot_include_old_or_future_events(hass, freezer):
    freezer.move_to("2027-01-01T12:00:00+00:00")
    entry = await _setup(hass)
    _register_device(hass, "Hall plug")
    rt = entry.runtime_data
    dog = rt.watchdog
    now = dt_util.utcnow()
    times = [(now - timedelta(days=d)).isoformat() for d in (12, 10, 7, 1, 2)]
    dog.drops["Hall plug"] = times
    assert not [row for row in rt.brain.trust() if row["name"] == "Hall plug"]
    assert not [row for row in dog.issues() if row.get("device") == "Hall plug"]
    times.extend([(now + timedelta(days=1)).isoformat(), "invalid", "2026-12-31T12:00:00", (now - timedelta(days=3)).isoformat()])
    trust = [row for row in rt.brain.trust() if row["name"] == "Hall plug"]
    assert trust == [{"name": "Hall plug", "trust": 0.91, "why": "dropped offline 3 times this week"}]
    assert not [row for row in dog.issues() if row.get("device") == "Hall plug"]
    times.append((now - timedelta(hours=2)).isoformat())
    assert any(row["text"] == "Hall plug has dropped offline 4 times this week" for row in dog.issues())
