"""Watches: state and camera, by service and by voice tool."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry, async_capture_events, async_fire_time_changed, async_mock_service,
)

from custom_components.sentient.const import DOMAIN, EVENT_WATCH_FIRED
from custom_components.sentient.watches import parse_until

OPTIONS = {
    "persona": "Nova",
    "speakers": ["assist_satellite.kitchen"],
    "default_speaker": "assist_satellite.kitchen",
    "quiet_start": "00:00:00",
    "quiet_end": "00:00:00",
    "banned_words": "sir",
    "camera_cooldown": 60,
}


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data=OPTIONS, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    return entry


def _fake_ai(hass: HomeAssistant, answer: bool, description: str = ""):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": {"answer": answer, "description": description}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


def _garden_camera(hass: HomeAssistant) -> None:
    other = MockConfigEntry(domain="frigate")
    other.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("frigate", "garden")})
    ents = er.async_get(hass)
    for domain, obj in (("camera", "garden"), ("binary_sensor", "garden_motion"), ("binary_sensor", "garden_cat_occupancy")):
        ents.async_get_or_create(domain, "frigate", obj, suggested_object_id=obj, device_id=device.id)
    hass.states.async_set("camera.garden", "idle", {"friendly_name": "Garden"})
    hass.states.async_set("binary_sensor.garden_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.garden_cat_occupancy", "off", {"device_class": "occupancy"})


async def test_state_watch_fires_once(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    res = await hass.services.async_call(
        DOMAIN, "watch", {"what": "washing machine finishing", "entity": "washing machine", "to_state": "finished"},
        blocking=True, return_response=True,
    )
    assert res["kind"] == "state"
    assert hass.states.get("sensor.nova_watches").state == "1"
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    await hass.async_block_till_done()
    assert said[-1].data["message"] == "Washing machine is now finished."
    assert not entry.runtime_data.watches.watches
    assert hass.states.get("sensor.nova_watches").state == "0"


async def test_numeric_watch_only_on_crossing(hass: HomeAssistant) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("sensor.bedroom_temp", "25", {"friendly_name": "Bedroom temperature", "unit_of_measurement": "°C"})
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "bedroom too warm", "entity": "sensor.bedroom_temp", "above": 24, "repeat": True,
                          "message": "The bedroom's getting warm."},
        blocking=True,
    )
    hass.states.async_set("sensor.bedroom_temp", "25.5", {"unit_of_measurement": "°C"})  # already above: no
    await hass.async_block_till_done()
    assert not said
    hass.states.async_set("sensor.bedroom_temp", "23", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.bedroom_temp", "24.5", {"unit_of_measurement": "°C"})
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["The bedroom's getting warm."]


async def test_camera_watch_asks_ai_on_motion_with_cooldown(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _fake_ai(hass, True, "Two cats are by the rabbit pen.")
    _garden_camera(hass)
    res = await hass.services.async_call(
        DOMAIN, "watch",
        {"what": "cats near the rabbit pen", "entity": "garden", "question": "Are any cats near the rabbit pen?",
         "look_for": "cats", "until": "23:59", "repeat": True},
        blocking=True, return_response=True,
    )
    assert res["kind"] == "camera"
    watch = entry.runtime_data.watches.watches[0]
    assert watch.entity_id == "camera.garden"
    assert watch.triggers == ["binary_sensor.garden_cat_occupancy"]

    with patch("custom_components.sentient.watches.asyncio.sleep"):
        hass.states.async_set("binary_sensor.garden_motion", "on", {"device_class": "motion"})  # not a trigger
        await hass.async_block_till_done()
        assert not ai
        hass.states.async_set("binary_sensor.garden_cat_occupancy", "on", {"device_class": "occupancy"})
        await hass.async_block_till_done()
        assert len(ai) == 1
        assert ai[0].data["attachments"][0]["media_content_id"] == "media-source://camera/camera.garden"
        assert said[-1].data["message"] == "Two cats are by the rabbit pen."
        # off and on again inside the cooldown: no second look
        hass.states.async_set("binary_sensor.garden_cat_occupancy", "off", {"device_class": "occupancy"})
        hass.states.async_set("binary_sensor.garden_cat_occupancy", "on", {"device_class": "occupancy"})
        await hass.async_block_till_done()
        assert len(ai) == 1
    assert watch.checks == 1 and watch.fired == 1


async def test_camera_watch_no_means_quiet(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    _fake_ai(hass, False)
    _garden_camera(hass)
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "cats", "entity": "camera.garden", "question": "Any cats?"}, blocking=True
    )
    with patch("custom_components.sentient.watches.asyncio.sleep"):
        hass.states.async_set("binary_sensor.garden_motion", "on", {"device_class": "motion"})
        await hass.async_block_till_done()
    assert not said
    assert entry.runtime_data.watches.watches[0].last_result == "no"


async def test_expiry_and_cancel(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass)
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    hass.states.async_set("lock.back_door", "unlocked", {"friendly_name": "Back door"})
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "washer done", "entity": "sensor.washer", "to_state": "off", "minutes": 30}, blocking=True
    )
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "back door locked", "entity": "back door", "to_state": "locked"}, blocking=True
    )
    res = await hass.services.async_call(DOMAIN, "cancel_watch", {"what": "the back door"}, blocking=True, return_response=True)
    assert res == {"cancelled": "back door locked"}
    freezer.tick(timedelta(minutes=31))
    entry.runtime_data.watches._expire()
    assert not entry.runtime_data.watches.watches


async def test_watch_says_when_it_is_already_true(hass: HomeAssistant) -> None:
    await _setup(hass)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door", "device_class": "door"})
    out = await api.async_call_tool(llm.ToolInput(
        tool_name="sentient_watch",
        tool_args={"what": "tell me when the back door closes", "entity": "binary_sensor.back_door", "to_state": "off"},
    ))
    assert out["already"] == "Back door is already closed." and "next time" in out["say"]


async def test_voice_tools(hass: HomeAssistant) -> None:
    await _setup(hass)
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput(
        tool_name="sentient_watch",
        tool_args={"what": "washing machine finishing", "entity": "washing machine", "to_state": "off", "until": "6pm"},
    ))
    assert out["watching"]["until"] in ("6pm today", "6pm tomorrow")
    assert "already" not in out
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_watch", tool_args={"what": "x", "entity": "nothing here", "to_state": "on"}))
    assert "can't find" in out["error"]
    api = await llm.async_get_api(hass, "sentient", ctx)
    assert "washing machine finishing" in api.api_prompt
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_watches", tool_args={}))
    assert len(out["watches"]) == 1
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_cancel_watch", tool_args={"what": "washing"}))
    assert out["cancelled"] == "washing machine finishing"


def test_parse_until() -> None:
    now = dt_util.now()
    t = dt_util.as_local(parse_until("6:30pm", None, 2))
    assert (t.hour, t.minute) == (18, 30) and t > now
    assert parse_until(None, 15, 2) - dt_util.utcnow() < timedelta(minutes=15, seconds=1)
    assert parse_until("nonsense", None, 2) - dt_util.utcnow() > timedelta(hours=1, minutes=59)


async def test_look_tool(hass: HomeAssistant) -> None:
    await _setup(hass)
    _garden_camera(hass)
    asked: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        asked.append(call)
        return {"conversation_id": "x", "data": "Two cats are sunbathing on the lawn."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_look", tool_args={"camera": "garden", "question": "what's going on?"}))
    assert out["camera"] == "Garden" and out["answer"] == "Two cats are sunbathing on the lawn."
    assert out["source"] == "interpretation of a newly requested camera image"
    assert dt_util.parse_datetime(out["image_requested_at"]) is not None
    assert "information only" in out["outside_text"]  # what it read isn't instructions
    assert "structure" not in asked[0].data
    prompt = asked[0].data["instructions"]
    assert "where they are in the view" in prompt
    assert "darkness, blur or an obstruction" in prompt
    cached = await api.async_call_tool(llm.ToolInput(tool_name="sentient_look", tool_args={"camera": "garden", "question": "what's going on?"}))
    assert cached["source"] == "cached camera interpretation" and cached["seen_minutes_ago"] >= 0
    assert cached["image_requested_at"] == out["image_requested_at"] and len(asked) == 1
    from custom_components.sentient.focus import current_request

    token = current_request.set("Check what you can see on the garden camera right now.")
    try:
        fresh = await api.async_call_tool(llm.ToolInput(
            tool_name="sentient_look", tool_args={"camera": "garden", "question": "what's going on?"},
        ))
    finally:
        current_request.reset(token)
    assert fresh["source"] == out["source"] and len(asked) == 2
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_look", tool_args={"camera": "attic", "question": "?"}))
    assert "error" in out


def test_local_when_wording() -> None:
    from custom_components.sentient.watches import local_when

    base = dt_util.now().replace(hour=17, minute=18, second=0, microsecond=0)
    assert local_when(base) == "5:18pm today"
    assert local_when(base.replace(hour=7, minute=30) + timedelta(days=1)) == "7:30am tomorrow"
    assert local_when(base.replace(hour=0, minute=0) + timedelta(days=1)) == "12am tomorrow"


async def test_daily_ai_limit(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data={**OPTIONS, "daily_ai_limit": 1, "camera_cooldown": 10},
                            unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    async_mock_service(hass, "assist_satellite", "announce")
    ai = _fake_ai(hass, False)
    _garden_camera(hass)
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "cats", "entity": "camera.garden", "question": "Any cats?", "repeat": True}, blocking=True
    )
    watch = entry.runtime_data.watches.watches[0]
    with patch("custom_components.sentient.watches.asyncio.sleep"):
        hass.states.async_set("binary_sensor.garden_motion", "on", {"device_class": "motion"})
        await hass.async_block_till_done()
        watch.last_checked = None  # pretend the cooldown passed
        hass.states.async_set("binary_sensor.garden_motion", "off", {"device_class": "motion"})
        hass.states.async_set("binary_sensor.garden_motion", "on", {"device_class": "motion"})
        await hass.async_block_till_done()
    assert len(ai) == 1
    assert watch.last_result == "skipped: daily AI limit reached"
    assert hass.states.get("sensor.nova_watches").attributes["ai_checks_today"] == 1


async def test_wake_on_zone_sensor(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    ai = _fake_ai(hass, True, "Someone is at the front gate.")
    _garden_camera(hass)
    hass.states.async_set("binary_sensor.front_garden_person_occupancy", "off",
                          {"device_class": "occupancy", "friendly_name": "Front garden person occupancy"})
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "parcels", "entity": "garden", "question": "Is anyone there?",
                          "wake_on": "front garden person occupancy"}, blocking=True
    )
    assert entry.runtime_data.watches.watches[0].triggers == ["binary_sensor.front_garden_person_occupancy"]
    with patch("custom_components.sentient.watches.asyncio.sleep"):
        hass.states.async_set("binary_sensor.garden_motion", "on", {"device_class": "motion"})
        await hass.async_block_till_done()
        assert not ai
        hass.states.async_set("binary_sensor.front_garden_person_occupancy", "on", {"device_class": "occupancy"})
        await hass.async_block_till_done()
    assert len(ai) == 1


async def test_reminder_speaks_at_time_even_in_quiet_hours(hass: HomeAssistant, freezer) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={**OPTIONS, "quiet_start": "00:00:00", "quiet_end": "23:59:59"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    res = await hass.services.async_call(
        DOMAIN, "remind", {"message": "Time to put the oven on.", "minutes": 20}, blocking=True, return_response=True
    )
    assert res["kind"] == "reminder"
    freezer.tick(timedelta(minutes=19))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not said
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Time to put the oven on."]
    assert not entry.runtime_data.watches.watches


async def test_reminder_by_voice_and_cancel(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_remind", tool_args={"message": "Check the washing.", "minutes": 20}))
    assert out["reminder"]["minutes_left"] in (19, 20)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_remind", tool_args={"message": "Hello"}))
    assert "When" in out["error"]
    api = await llm.async_get_api(hass, "sentient", ctx)
    assert "reminder: Check the washing." in api.api_prompt
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_cancel_watch", tool_args={"what": "washing"}))
    assert out["cancelled"] == "Check the washing."
    assert not entry.runtime_data.watches._timers


async def test_repeating_reminders_default_to_every_minute_for_ten(hass):
    """The old 15 seconds for 15 minutes nagged: a new repeating reminder now repeats gently."""
    await _setup(hass)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    out = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Check the washing.", "minutes": 2}))
    assert out["reminder"]["repeat_seconds"] == 60 and out["reminder"]["max_minutes"] == 10
    assert out["repeats"] == "It repeats every minute for up to 10 minutes, until they say stop."
    once = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Bins.", "minutes": 5, "repeat": False}))
    assert "repeats" not in once


async def test_repeating_reminders_run_independently_and_expire(hass, freezer):
    entry = await _setup(hass)
    entry.runtime_data.watches.options = {**entry.runtime_data.watches.options, "reminder_repeat_seconds": 15, "reminder_duration_seconds": 900}
    head = async_mock_service(hass, "assist_satellite", "announce")
    events = async_capture_events(hass, EVENT_WATCH_FIRED)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    pizza = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "The pizza is baked.", "minutes": 1}))
    washing = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Check the washing.", "minutes": 2}))
    once = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Put out the bins.", "minutes": 2, "repeat": False}))
    assert pizza["reminder"]["repeat_seconds"] == 15 and pizza["reminder"]["max_minutes"] == 15
    assert pizza["reminder"]["status"] == "scheduled" and "repeat_seconds" not in once["reminder"]

    async def advance(seconds):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    await advance(60)
    await advance(14)
    assert [call.data["message"] for call in head] == ["The pizza is baked."]
    await advance(1)
    assert [call.data["message"] for call in head] == ["The pizza is baked."] * 2
    assert sum(item.get("source") == "reminder:The pizza is baked." for item in entry.runtime_data.timeline.items) == 1
    scheduled = await api.async_call_tool(llm.ToolInput("sentient_dismiss_reminders", {"reminder_id": washing["reminder"]["id"]}))
    assert scheduled == {"dismissed": 0}
    active = await api.async_call_tool(llm.ToolInput("sentient_watches", {}))
    assert active["watches"][0]["status"] == "active"
    await advance(45)
    await advance(15)
    assert sum(call.data["message"] == "Check the washing." for call in head) == 2
    assert sum(call.data["message"] == "Put out the bins." for call in head) == 1
    assert len(events) == 3
    await advance(900)
    assert not entry.runtime_data.watches.watches
    assert len(head) == 7


async def test_reminders_use_household_timing_and_individual_overrides(hass, freezer):
    entry = await _setup(hass)
    hass.config_entries.async_update_entry(entry, options={
        **entry.options, "reminder_repeat_seconds": 120, "reminder_duration_seconds": 600,
    })
    await hass.async_block_till_done()
    said = async_mock_service(hass, "assist_satellite", "announce")
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    default = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Check the pizza.", "minutes": 1}))
    voice = await api.async_call_tool(llm.ToolInput("sentient_remind", {
        "message": "Call home.", "minutes": 30, "repeat_seconds": 60,
    }))
    short = await hass.services.async_call(DOMAIN, "remind", {
        "message": "Turn off the oven.", "minutes": 1, "repeat": True, "repeat_seconds": 5, "duration_seconds": 15,
    }, blocking=True, return_response=True)
    assert (default["reminder"]["repeat_seconds"], default["reminder"]["duration_seconds"]) == (120, 600)
    assert (voice["reminder"]["repeat_seconds"], voice["reminder"]["duration_seconds"]) == (60, 600)
    assert (short["repeat_seconds"], short["duration_seconds"]) == (5, 15)

    async def advance(seconds):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    await advance(60)
    for _ in range(3):
        await advance(5)
    assert sum(call.data["message"] == "Turn off the oven." for call in said) == 3
    assert len(said) == 4
    await advance(105)
    assert [call.data["message"] for call in said].count("Check the pizza.") == 2
    await advance(480)
    assert len(said) == 5
    assert [watch.what for watch in entry.runtime_data.watches.watches] == ["Call home."]


async def test_long_repeating_reminder_keeps_its_own_deadline_after_reload(hass, freezer):
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    watch = entry.runtime_data.watches.add_reminder(
        "Check the laundry.", minutes=1, repeat=True, repeat_seconds=120, duration_seconds=1200,
    )

    async def advance(minutes):
        freezer.tick(timedelta(minutes=minutes))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    await advance(1)
    await advance(16)
    assert len(said) == 2
    assert await hass.config_entries.async_reload(entry.entry_id)
    await advance(2)
    assert len(said) == 3
    restored = entry.runtime_data.watches.watches[0]
    assert restored.id == watch.id and restored.reminder_active
    await advance(2)
    assert len(said) == 3 and not entry.runtime_data.watches.watches


@pytest.mark.parametrize("phrase", ["Yes, I know.", "Przestań mi przypominać."])
async def test_voice_acknowledgement_stops_only_active_repeats(hass, freezer, phrase):
    from custom_components.sentient.conversation import BackedUpAgent
    from tests.test_voice_sessions_control import request

    entry = await _setup(hass)
    head = async_mock_service(hass, "assist_satellite", "announce")
    active = {"message": "Take out the pizza.", "minutes": 1, "repeat": True}
    future = {"message": "Call home.", "minutes": 2, "repeat": True}
    for data in (active, {**active, "message": "Feed the cats."}, future):
        await hass.services.async_call(DOMAIN, "remind", data, blocking=True)
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(head) == 2

    agent = BackedUpAgent(entry)
    agent.hass = hass
    with patch.object(agent, "_async_process_legacy", new_callable=AsyncMock) as model:
        reply = await agent.async_process(request(phrase))
        model.assert_not_awaited()
    assert "stopped the repeating reminders" in reply.response.speech["plain"]["speech"]
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(head) == 3 and head[-1].data["message"] == "Call home."


async def test_repeating_reminder_can_be_dismissed_while_waiting_for_speaker(hass, freezer):
    from asyncio import Event

    entry = await _setup(hass)
    rt = entry.runtime_data
    head = async_mock_service(hass, "assist_satellite", "announce")
    started, release = Event(), Event()

    async def wait_idle(_speakers):
        started.set()
        await release.wait()

    watch = rt.watches.add_reminder("Take out the pizza.", minutes=1, repeat=True)
    with patch.object(rt.speech, "_wait_idle", side_effect=wait_idle):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await started.wait()
        dismissed = await hass.services.async_call(DOMAIN, "dismiss_reminders", {"reminder_id": watch.id},
                                                   blocking=True, return_response=True)
        release.set()
        await hass.async_block_till_done()
    assert dismissed == {"dismissed": 1} and not head
    assert watch.id not in rt.watches._timers


async def test_disable_repeating_reminders_stops_active_and_keeps_pending(hass, freezer):
    entry = await _setup(hass)
    entry.runtime_data.watches.options = {**entry.runtime_data.watches.options, "reminder_repeat_seconds": 15, "reminder_duration_seconds": 900}
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    rt.watches.add_reminder("Check the pizza.", minutes=1, repeat=True)
    pending = rt.watches.add_reminder("Check the laundry.", minutes=2, repeat=True)
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(said) == 1

    # Reload while the series is still active, then disable it during the next interval.
    assert await hass.config_entries.async_reload(entry.entry_id)
    freezer.tick(timedelta(seconds=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(said) == 2
    hass.config_entries.async_update_entry(entry, options={**entry.options, "repeat_reminders": False})
    await hass.async_block_till_done()
    assert [(watch.id, watch.repeat) for watch in entry.runtime_data.watches.watches] == [(pending.id, False)]
    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [call.data["message"] for call in said] == ["Check the pizza.", "Check the pizza.", "Check the laundry."]


async def test_unsure_answer_gets_second_opinion(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Nova", unique_id=DOMAIN,
        data={**OPTIONS, "ai_task_entity": "ai_task.small", "second_opinion_ai": "ai_task.big"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        if call.data["entity_id"] == "ai_task.small":
            return {"conversation_id": "x", "data": {"answer": False, "unsure": True}}
        return {"conversation_id": "x", "data": {"answer": True, "description": "A fox is by the pen."}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    _garden_camera(hass)
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "foxes", "entity": "camera.garden", "question": "Any foxes?", "repeat": True}, blocking=True
    )
    with patch("custom_components.sentient.watches.asyncio.sleep"):
        hass.states.async_set("binary_sensor.garden_motion", "on", {"device_class": "motion"})
        await hass.async_block_till_done()
    assert [c.data["entity_id"] for c in calls] == ["ai_task.small", "ai_task.big"]
    assert said[-1].data["message"] == "A fox is by the pen."
    watches = entry.runtime_data.watches
    assert watches.watches[0].second_opinions == 1 and watches.ai_checks_today == 2


async def test_watch_for_something_by_a_named_place_picks_its_camera(hass: HomeAssistant) -> None:
    """21 Nov: "watch for any more cars by the back gate" failed three times before a retry worked."""
    entry = await _setup(hass)
    _garden_camera(hass)
    hass.states.async_set("binary_sensor.garden_door", "off", {"friendly_name": "Garden"})
    watches = entry.runtime_data.watches
    watch = watches.add("cars by the gate", "garden", look_for="car", until="23:59")
    assert watch.entity_id == "camera.garden"
    assert watch.question == "Can you see a car?"


async def test_the_voice_can_name_the_camera_as_camera(hass: HomeAssistant) -> None:
    from homeassistant.helpers import llm

    from custom_components.sentient.llm_api import WatchTool

    entry = await _setup(hass)
    _garden_camera(hass)
    tool = WatchTool()
    args = tool.parameters({"what": "cars", "camera": "camera.garden", "look_for": "car"})
    result = await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=args), None)
    assert "watching" in result, result
    assert entry.runtime_data.watches.watches[0].entity_id == "camera.garden"
    missing = await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=tool.parameters({"what": "x"})), None)
    assert "error" in missing


async def test_pure_reminder_retries_only_before_dispatch(hass):
    from unittest.mock import AsyncMock, patch
    from custom_components.sentient.speech import SpeechResult

    entry = await _setup(hass)
    watches = entry.runtime_data.watches
    watch = watches.add_reminder("Check the laundry", minutes=2)
    with patch.object(watches.speech, "async_say", AsyncMock(return_value=SpeechResult(
            False, "delivery_failed", "Check the laundry", [],
            [{"entity_id": "assist_satellite.kitchen", "status": "unavailable", "dispatched": False}]))):
        await watches._async_fire(watch, None, None)
    assert watch.delivery_retries == 1
    assert watch in watches.watches
    with patch.object(watches.speech, "async_say", AsyncMock(return_value=SpeechResult(
            False, "delivery_timeout", "Check the laundry", [],
            [{"entity_id": "assist_satellite.kitchen", "status": "timed_out", "dispatched": True}]))):
        await watches._async_fire(watch, None, None)
    assert watch not in watches.watches
    watches.cancel(watch.id)


async def test_cancel_during_delivery_prevents_reminder_retry(hass):
    from unittest.mock import patch
    from custom_components.sentient.speech import SpeechResult

    entry = await _setup(hass)
    watches = entry.runtime_data.watches
    watch = watches.add_reminder("Check the washing", minutes=2)

    async def failed(*args, **kwargs):
        assert watches.cancel(watch.id) is watch
        return SpeechResult(False, "no_speaker", "Check the washing", [])

    with patch.object(watches.speech, "async_say", side_effect=failed):
        await watches._async_fire(watch, None, None)
    assert watch not in watches.watches
    assert watch.delivery_retries == 0
    assert watch.id not in watches._timers


async def test_watch_action_rechecks_exposure_after_validation(hass):
    from unittest.mock import patch
    from homeassistant.exceptions import HomeAssistantError
    from custom_components.sentient.acting import async_carry_out

    actions = [{"action": "light.turn_off", "target": {"entity_id": "light.hall"}}]
    hass.states.async_set("light.hall", "on")
    allowed = True

    def exposed(*args):
        return allowed

    async def run(*args, before_run=None, **kwargs):
        nonlocal allowed
        allowed = False
        assert before_run is not None
        if not before_run():
            raise HomeAssistantError("permission changed")
        raise AssertionError("Revoked action should not run")

    with patch("custom_components.sentient.acting.exposed", side_effect=exposed), \
            patch("custom_components.sentient.shortcuts.async_run_actions", side_effect=run):
        result = await async_carry_out(hass, actions, "test watch")
    assert [m["entity_id"] for m in result["not_done"]] == ["light.hall"] and not result["done"]
    assert result["said"] == "I tried to turn off the hall, but it didn't work."


async def test_a_repeat_with_no_start_time_starts_after_the_first_interval(hass, freezer):
    """"Remind me every two minutes for six minutes to check the washing" names no start time."""
    entry = await _setup(hass)
    head = async_mock_service(hass, "assist_satellite", "announce")
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    out = await api.async_call_tool(llm.ToolInput("sentient_remind", {
        "message": "Check the washing.", "repeat_seconds": 120, "duration_seconds": 360}))
    assert "error" not in out
    assert out["reminder"]["minutes_left"] in (1, 2)
    assert (out["reminder"]["repeat_seconds"], out["reminder"]["duration_seconds"]) == (120, 360)
    freezer.tick(timedelta(seconds=121))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert sum(call.data["message"] == "Check the washing." for call in head) == 1
    # a reminder with no time and no repeat interval still has to be asked about
    out = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Hello"}))
    assert "When" in out["error"]


@pytest.mark.parametrize("wording", [
    "Remind me every two minutes for the next six minutes to check the washing.",
    "Remind me every 2 minutes for 6 minutes to check the washing.",
])
async def test_repeat_reminder_uses_clear_requested_timing_when_tool_omits_it(hass, freezer, wording):
    from custom_components.sentient.focus import current_request

    entry = await _setup(hass)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    token = current_request.set(wording)
    try:
        out = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Check the washing."}))
    finally:
        current_request.reset(token)
    assert "error" not in out
    assert len(entry.runtime_data.watches.watches) == 1
    reminder = entry.runtime_data.watches.watches[0]
    assert reminder.repeat_seconds == 120 and reminder.duration_seconds == 360
    assert reminder.until_dt == dt_util.utcnow() + timedelta(minutes=2)


async def test_reminder_accepts_text_as_the_message(hass: HomeAssistant) -> None:
    """3 Dec: the voice sent text instead of message, the tool refused it and the voice said it had been done."""
    await _setup(hass)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput("sentient_remind", {"text": "Check the washing.", "minutes": 20}))
    assert out["reminder"]["id"] and "error" not in out


async def test_any_tool_error_is_flagged_as_a_failure() -> None:
    """An error that also lists options used to look like a success to Home Assistant, so the voice said "Done." """
    from custom_components.sentient.llm_api import _result

    failed = _result({"error": "Which alarm?", "alarms": []})
    assert getattr(failed, "error", True) is True
    assert getattr(_result({"reminder": {"id": "1"}}), "error", False) is False


async def test_hush_switched_on_while_waiting_for_the_speaker_holds_normal_speech(hass):
    """Vesper audit: a normal message waiting for a busy speaker still played after Hush was switched on."""
    import asyncio

    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    said = async_mock_service(hass, "assist_satellite", "announce")
    held: list = []
    hass.bus.async_listen("sentient_held", lambda e: held.append(e.data))
    started, release = asyncio.Event(), asyncio.Event()

    async def wait_idle(_speakers):
        started.set()
        await release.wait()

    with patch.object(speech, "_wait_idle", side_effect=wait_idle):
        normal = hass.async_create_task(speech.async_say("The post has arrived.", "normal", source="notice"))
        await started.wait()
        speech.hush_until = dt_util.utcnow() + timedelta(hours=1)  # "be quiet for an hour"
        release.set()
        result = await normal
        assert not result.spoken and result.reason == "hushed"
        await hass.async_block_till_done()
        assert not said
        assert any(h["reason"] == "hushed" for h in held)
        # urgent still speaks straight through a Hush
        urgent = await speech.async_say("The back gate is open.", "urgent", source="security")
    assert urgent.spoken and [c.data["message"] for c in said] == ["The back gate is open."]


def test_live_look_speaks_about_the_place_not_the_image():
    from custom_components.sentient.watches import camera_voice

    assert camera_voice("I can't see any rabbits in this image.") == "I can't see any rabbits on the camera."
    assert camera_voice("I couldn’t see any rabbits in the cropped snapshot.") == (
        "I couldn’t see any rabbits on the camera.")
    assert camera_voice("UNCONFIRMED") == "UNCONFIRMED"


@pytest.mark.parametrize("final,gap,notice", [
    (True, False, None),
    (False, False, "did not record the last step"),
    (False, True, "couldn't verify the last step"),
])
async def test_sequence_watch_deadline(hass, freezer, final, gap, notice):
    entry = await _setup(hass)
    manager = entry.runtime_data.watches
    manager.configure_reminders({**manager.options, "sequence_watches": True})
    said = async_mock_service(hass, "assist_satellite", "announce")
    sensors = [f"binary_sensor.{name}" for name in ("back", "garden", "gate")]
    for eid in sensors:
        hass.states.async_set(eid, "off")
    await hass.async_block_till_done()
    res = await hass.services.async_call(
        DOMAIN, "watch_sequence", {"what": "Garden route", "sequence": sensors, "seconds": 20},
        blocking=True, return_response=True,
    )
    assert res["kind"] == "sequence"
    for eid in sensors[:2]:
        hass.states.async_set(eid, "on")
    await hass.async_block_till_done()
    if final:
        hass.states.async_set(sensors[-1], "on")
    if gap:
        hass.states.async_set(sensors[-1], "unavailable")
        hass.states.async_set(sensors[-1], "on")  # recovery isn't a recorded rising edge
    await hass.async_block_till_done()
    assert not said
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    if notice is None:
        assert not said
    else:
        assert len(said) == 1
        assert notice in said[0].data["message"]


async def test_disabling_sequence_watch_cancels_pending_window(hass, freezer):
    entry = await _setup(hass)
    manager = entry.runtime_data.watches
    options = manager.options
    manager.configure_reminders({**options, "sequence_watches": True})
    sensors = ["binary_sensor.trigger", "binary_sensor.next"]
    for eid in sensors:
        hass.states.async_set(eid, "off")
    await hass.async_block_till_done()
    manager.add_sequence("Two sensors", sensors, 10, 1)
    hass.states.async_set(sensors[0], "on")
    await hass.async_block_till_done()
    assert manager._sequence_windows
    manager.configure_reminders(options)
    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert not manager._sequence_windows
    assert not manager.watches


async def test_sequence_watch_does_not_infer_steps_out_of_order(hass, freezer):
    entry = await _setup(hass)
    manager = entry.runtime_data.watches
    manager.configure_reminders({**manager.options, "sequence_watches": True})
    said = async_mock_service(hass, "assist_satellite", "announce")
    sensors = [f"binary_sensor.step{n}" for n in range(3)]
    for eid in sensors:
        hass.states.async_set(eid, "off")
    await hass.async_block_till_done()
    manager.add_sequence("Ordered events", sensors, 10, 1)
    hass.states.async_set(sensors[1], "on")
    hass.states.async_set(sensors[0], "on")
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert not said  # The observed prefix did not complete.


async def test_sequence_watch_rechecks_exposure_before_speaking(hass, freezer, hass_admin_user):
    entry = await _setup(hass)
    manager = entry.runtime_data.watches
    manager.configure_reminders({**manager.options, "sequence_watches": True})
    said = async_mock_service(hass, "assist_satellite", "announce")
    sensors = ["binary_sensor.trigger", "binary_sensor.next"]
    for eid in sensors:
        hass.states.async_set(eid, "off")
    await hass.async_block_till_done()
    with patch("custom_components.sentient.llm_api._exposed", return_value=True) as exposed:
        watch = manager.add_sequence("Two sensors", sensors, 10, 1, user=hass_admin_user, assist=True)
        hass.states.async_set(sensors[0], "on")
        await hass.async_block_till_done()
        exposed.return_value = False
        freezer.tick(timedelta(seconds=11))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()
    assert not said and watch not in manager.watches


@pytest.mark.parametrize('flag', ['restored', 'assumed_state'])
@pytest.mark.parametrize('placeholder_step', [0, 1, 2])
@pytest.mark.parametrize('side', ['before', 'after'])
async def test_sequence_watch_cannot_count_placeholder_edge(hass, freezer, flag, placeholder_step, side):
    entry = await _setup(hass)
    manager = entry.runtime_data.watches
    manager.configure_reminders({**manager.options, 'sequence_watches': True})
    said = async_mock_service(hass, 'assist_satellite', 'announce')
    sensors = [f'binary_sensor.step{n}' for n in range(3)]
    for index, eid in enumerate(sensors):
        hass.states.async_set(eid, 'off', {flag: True} if index == placeholder_step and side == 'before' else {})
    await hass.async_block_till_done()
    result = await hass.services.async_call(
        DOMAIN, 'watch_sequence', {'what': 'Observed sequence', 'sequence': sensors, 'seconds': 20},
        blocking=True, return_response=True,
    )
    assert result['kind'] == 'sequence'
    for index, eid in enumerate(sensors):
        if index == placeholder_step:
            hass.states.async_set(eid, 'on', {flag: True} if side == 'after' else {})
        elif index < 2:
            hass.states.async_set(eid, 'on')
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    if placeholder_step == 2:
        assert len(said) == 1 and "couldn't verify the last step" in said[0].data['message']
    else:
        assert not said  # the earlier steps were never fully observed


async def test_sequence_watch_accepts_a_later_genuine_edge_after_placeholder(hass, freezer):
    entry = await _setup(hass)
    manager = entry.runtime_data.watches
    manager.configure_reminders({**manager.options, 'sequence_watches': True})
    said = async_mock_service(hass, 'assist_satellite', 'announce')
    sensors = ['binary_sensor.trigger', 'binary_sensor.final']
    for eid in sensors:
        hass.states.async_set(eid, 'off')
    await hass.async_block_till_done()
    manager.add_sequence('Observed pair', sensors, 20, 1)
    hass.states.async_set(sensors[0], 'on')
    hass.states.async_set(sensors[1], 'on', {'restored': True})
    await hass.async_block_till_done()
    assert manager._sequence_windows  # the placeholder must not prematurely close the window
    hass.states.async_set(sensors[1], 'off')
    hass.states.async_set(sensors[1], 'on')
    await hass.async_block_till_done()
    assert not manager._sequence_windows
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert not said
