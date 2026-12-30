"""Offers, announcements, alarms and camera checks."""

from datetime import datetime, timedelta

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import area_registry as ar, entity_registry as er, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.sentient.const import DOMAIN


def _t(day: int, h: int, m: int) -> datetime:
    return datetime(2026, 10, day, h, m, tzinfo=dt_util.get_default_time_zone())


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    kitchen = ar.async_get(hass).async_create("Kitchen")
    ents = er.async_get(hass)
    ents.async_get_or_create("binary_sensor", "test", "km", suggested_object_id="kitchen_motion")
    ents.async_update_entity("binary_sensor.kitchen_motion", area_id=kitchen.id)
    ents.async_get_or_create("assist_satellite", "test", "ks", suggested_object_id="kitchen")
    ents.async_update_entity("assist_satellite.kitchen", area_id=kitchen.id)
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
        "quiet_start": "21:00:00", "quiet_end": "07:00:00", **extra,
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.kitchen = kitchen.id
    return entry


async def test_brew_offer_asks_in_the_kitchen_and_yes_puts_the_kettle_on(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 9, 0)))
    hass.states.async_set("switch.kettle", "off")
    entry = await _setup(hass)
    freezer.tick(timedelta(hours=1))  # kettle idle for an hour
    rt = entry.runtime_data
    offer = rt.lists["offers"].upsert({
        "name": "Brew", "areas": [entry.kitchen], "times": "08:00-11:00", "questions": "Fancy a brew?",
        "idle_entity": "switch.kettle", "idle_minutes": 45,
        "actions": [{"action": "switch.turn_on", "target": {"entity_id": "switch.kettle"}}],
    })
    asked = async_mock_service(hass, "assist_satellite", "start_conversation")
    on = async_mock_service(hass, "switch", "turn_on")
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert len(asked) == 1 and asked[0].data["start_message"] == "Fancy a brew?"
    assert "Sentient handles their yes or no" in asked[0].data["extra_system_prompt"]
    why = rt.timeline.since(1, ["said"], 1)[0]["why"]  # 'why did you offer that?' has an answer
    assert why.startswith("the 'Brew' offer: someone moved in the Kitchen") and "idle 45 minutes" in why
    # cooldown: walking in again doesn't ask again
    hass.states.async_set("binary_sensor.kitchen_motion", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert len(asked) == 1
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_accept_offer", tool_args={"offer": "Brew"}))
    await hass.async_block_till_done()
    assert "error" in out and not on
    assert await rt.speech.async_take_answer("assist_satellite.kitchen", "yes")
    assert on
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_accept_offer", tool_args={"offer": "Brew", "accept": False}))
    assert "error" in out


async def test_gate_announcement_through_quiet_hours_but_not_after_the_back_door(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 23, 0)))
    hass.states.async_set("binary_sensor.gate", "off")
    hass.states.async_set("binary_sensor.back_door", "off")
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Gate", "entity": "binary_sensor.gate", "messages": "The back gate has opened.",
        "through_quiet": True, "skip_entity": "binary_sensor.back_door", "skip_seconds": 30,
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["The back gate has opened."]
    hass.states.async_set("binary_sensor.gate", "off")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.back_door", "on")  # someone going out
    freezer.tick(timedelta(seconds=10))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert len(said) == 1


async def test_only_configured_skip_openings_are_retained_and_removed_binding_is_forgotten(hass, freezer):
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    entry = await _setup(hass)
    rt = entry.runtime_data
    announce = rt.announcements
    lists = rt.lists["announce"]
    for name in ("back_door", "side_door", "motion", "other"):
        hass.states.async_set(f"binary_sensor.{name}", "off")
    await hass.async_block_till_done()
    item = lists.upsert({"name": "Gate", "entity": "binary_sensor.gate", "skip_entity": "binary_sensor.back_door",
                        "skip_seconds": 90, "messages": "Gate opened."})
    for name in ("side_door", "motion", "other", "back_door"):
        hass.states.async_set(f"binary_sensor.{name}", "on")
    await hass.async_block_till_done()
    assert set(announce._opened) == {"binary_sensor.back_door"}
    lists.update(item["id"], skip_entity="binary_sensor.side_door")
    assert announce._opened == {}
    hass.states.async_set("binary_sensor.side_door", "off")
    hass.states.async_set("binary_sensor.side_door", "on")
    await hass.async_block_till_done()
    assert set(announce._opened) == {"binary_sensor.side_door"}
    lists.update(item["id"], enabled=False)
    assert announce._opened == {} and announce._skip_sources == {}


@pytest.mark.parametrize("bad_state, attributes", [
    ("unavailable", {}), ("unknown", {}), ("on", {"restored": True}), ("on", {"assumed_state": True}),
])
async def test_uncertain_skip_source_cannot_suppress_gate(hass, freezer, bad_state, attributes):
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    hass.states.async_set("binary_sensor.gate", "off")
    hass.states.async_set("binary_sensor.back_door", "off")
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.lists["announce"].upsert({"name": "Gate", "entity": "binary_sensor.gate",
        "messages": "Gate opened.", "skip_entity": "binary_sensor.back_door", "skip_seconds": 90})
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("binary_sensor.back_door", "on")
    await hass.async_block_till_done()
    assert "binary_sensor.back_door" in rt.announcements._opened
    freezer.tick(timedelta(seconds=1))
    hass.states.async_set("binary_sensor.back_door", bad_state, attributes)
    await hass.async_block_till_done()
    assert "binary_sensor.back_door" not in rt.announcements._opened
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Gate opened."]


async def test_gate_is_judged_by_when_the_back_door_opened_not_whether_it_is_open(hass: HomeAssistant, freezer) -> None:
    """Live 5 Dec: back door opened 06:55:18 (shut 06:55:25), gate 06:56:17 — 59 s later — was announced."""
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    hass.states.async_set("binary_sensor.gate", "off")
    hass.states.async_set("binary_sensor.back_door", "on")  # left open all day
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Gate", "entity": "binary_sensor.gate", "messages": "The back gate has opened.",
        "skip_entity": "binary_sensor.back_door", "skip_seconds": 90,
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    freezer.tick(timedelta(minutes=20))
    hass.states.async_set("binary_sensor.gate", "on")  # door open since long ago: it's news
    await hass.async_block_till_done()
    assert len(said) == 1
    hass.states.async_set("binary_sensor.gate", "off")
    hass.states.async_set("binary_sensor.back_door", "off")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.back_door", "on")  # opened: someone going out
    freezer.tick(timedelta(seconds=7))
    hass.states.async_set("binary_sensor.back_door", "off")
    freezer.tick(timedelta(seconds=52))
    hass.states.async_set("binary_sensor.gate", "on")  # a minute after it opened, even though it has shut again
    await hass.async_block_till_done()
    assert len(said) == 1
    assert any("had just opened" in (i.get("detail") or "") for i in entry.runtime_data.timeline.since(1))
    hass.states.async_set("binary_sensor.gate", "off")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.gate", "on")  # long after it opened
    await hass.async_block_till_done()
    assert len(said) == 2


@pytest.mark.parametrize("before", [None, "unavailable"])
async def test_a_door_that_comes_back_open_has_not_just_opened(hass: HomeAssistant, freezer, before: str | None) -> None:
    """Live 23 Dec: Home Assistant restarted at 12:08:07 with the back door open since 11:51. The gate opened 63 s
    later and wasn't announced: a restart, or a sensor dropping out, starts a state's last_changed again."""
    freezer.move_to(dt_util.as_utc(_t(21, 12, 0)))
    hass.states.async_set("binary_sensor.gate", "off")
    if before:
        hass.states.async_set("binary_sensor.back_door", before)
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Gate", "entity": "binary_sensor.gate", "messages": "The back gate has opened.",
        "skip_entity": "binary_sensor.back_door", "skip_seconds": 90,
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.back_door", "on")  # back again, and open: nobody saw it open
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=63))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["The back gate has opened."]


async def test_shushed_announcement_stays_quiet_but_still_runs_its_actions(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    hass.states.async_set("binary_sensor.gate", "off")
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Gate", "entity": "binary_sensor.gate", "messages": "The back gate has opened.", "cooldown_seconds": 0,
    })
    doorbell = entry.runtime_data.lists["announce"].upsert({
        "name": "Doorbell", "event_type": "doorbell_pressed", "messages": "Someone is at the front door.", "cooldown_seconds": 0,
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    entry.runtime_data.mutes.add("gate")  # "don't announce the gate": works on urgent announcements too
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert said == []
    assert any(i["text"] == "Gate: not announced" and "shushed" in (i.get("detail") or "") for i in entry.runtime_data.timeline.since(1))
    hass.bus.async_fire("doorbell_pressed")  # only the gate was shushed
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Someone is at the front door."]
    entry.runtime_data.mutes.remove("gate")
    entry.runtime_data.mutes.add("gate", once=True)  # just the next one
    hass.states.async_set("binary_sensor.gate", "off")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert len(said) == 1  # silenced, and the shush is used up
    assert entry.runtime_data.mutes.listing() == []
    hass.states.async_set("binary_sensor.gate", "off")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert len(said) == 2 and said[-1].data["message"] == "The back gate has opened."
    entry.runtime_data.mutes.add("gate", hours=1)  # a time limit: silent until it ends, then back
    hass.states.async_set("binary_sensor.gate", "off")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert len(said) == 2
    hass.states.async_set("binary_sensor.gate", "off")
    freezer.tick(timedelta(hours=2))
    hass.states.async_set("binary_sensor.gate", "on")
    await hass.async_block_till_done()
    assert len(said) == 3
    assert doorbell["name"] == "Doorbell"


async def test_old_thirty_second_skip_window_is_widened_once(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    entry = await _setup(hass)
    lists = entry.runtime_data.lists["announce"]
    item = lists.upsert({"name": "Gate", "entity": "binary_sensor.gate", "skip_entity": "binary_sensor.back_door", "skip_seconds": 30})
    entry.runtime_data.announcements.async_stop()
    entry.runtime_data.announcements.async_start()
    assert lists.items[item["id"]]["skip_seconds"] == 90
    lists.update(item["id"], skip_seconds=45)  # a chosen value is left alone
    entry.runtime_data.announcements.async_stop()
    entry.runtime_data.announcements.async_start()
    assert lists.items[item["id"]]["skip_seconds"] == 45


async def test_doorbell_or_doorstep_whichever_comes_first(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    hass.states.async_set("binary_sensor.doorstep_person", "off")
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Doorbell", "event_type": "doorbell_pressed", "messages": "Someone is at the front door.",
        "also_entities": ["binary_sensor.doorstep_person"], "cooldown_seconds": 300,
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    # walks up without ringing: said once, then ringing a minute later is the same visit
    hass.states.async_set("binary_sensor.doorstep_person", "on")
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Someone is at the front door."]
    freezer.tick(timedelta(minutes=1))
    hass.bus.async_fire("doorbell_pressed")
    hass.states.async_set("binary_sensor.doorstep_person", "off")
    hass.states.async_set("binary_sensor.doorstep_person", "on")
    await hass.async_block_till_done()
    assert len(said) == 1
    # the next visit rings first: said once, the doorstep sensor straight after is ignored
    freezer.tick(timedelta(minutes=10))
    hass.states.async_set("binary_sensor.doorstep_person", "off")
    hass.bus.async_fire("doorbell_pressed")
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.doorstep_person", "on")
    await hass.async_block_till_done()
    assert len(said) == 2


async def test_someone_going_out_isnt_someone_at_the_door(hass: HomeAssistant, freezer) -> None:
    """Live 17 Nov: front door opened, then a doorstep sighting (them going out) said "Someone is at the front door"."""
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    hass.states.async_set("binary_sensor.doorstep_person", "off")
    hass.states.async_set("binary_sensor.front_door", "off")
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Doorbell", "event_type": "doorbell_pressed", "messages": "Someone is at the front door.",
        "also_entities": ["binary_sensor.doorstep_person"], "cooldown_seconds": 60,
        "skip_entity": "binary_sensor.front_door", "skip_seconds": 30,
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("binary_sensor.front_door", "on")  # opened from inside
    freezer.tick(timedelta(seconds=5))
    hass.states.async_set("binary_sensor.doorstep_person", "on")  # them on the step, going out
    await hass.async_block_till_done()
    await _wait(hass, freezer, 12)
    assert said == []
    # a visitor rings straight after: a press is always said, even with the door open
    hass.bus.async_fire("doorbell_pressed")
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Someone is at the front door."]
    # door shut long ago: someone walking up is said again
    hass.states.async_set("binary_sensor.front_door", "off")
    hass.states.async_set("binary_sensor.doorstep_person", "off")
    freezer.tick(timedelta(minutes=10))
    hass.states.async_set("binary_sensor.doorstep_person", "on")
    await hass.async_block_till_done()
    await _wait(hass, freezer, 12)  # a sighting waits a few seconds to see whether the door opens
    assert len(said) == 2


async def _wait(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


async def _doorbell_setup(hass: HomeAssistant, freezer):
    freezer.move_to(dt_util.as_utc(_t(21, 15, 0)))
    hass.states.async_set("binary_sensor.doorstep_person", "off")
    hass.states.async_set("binary_sensor.front_door", "off")
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Doorbell", "event_type": "doorbell_pressed", "messages": "Someone is at the front door.",
        "also_entities": ["binary_sensor.doorstep_person"], "cooldown_seconds": 60,
        "skip_entity": "binary_sensor.front_door", "skip_seconds": 30,
    })
    freezer.tick(timedelta(minutes=5))
    return entry, async_mock_service(hass, "assist_satellite", "announce")


async def test_seen_just_before_the_door_opens_is_someone_going_out(hass: HomeAssistant, freezer) -> None:
    """Live 30 Nov 15:25 and 15:44: the camera saw them up to five seconds BEFORE the front door sensor opened."""
    entry, said = await _doorbell_setup(hass, freezer)
    hass.states.async_set("binary_sensor.doorstep_person", "on")  # seen on the step
    await hass.async_block_till_done()
    await _wait(hass, freezer, 5)
    hass.states.async_set("binary_sensor.front_door", "on")  # then the door opens: they were leaving
    await _wait(hass, freezer, 12)
    assert said == []
    assert any(i["text"] == "Doorbell: not announced" for i in entry.runtime_data.timeline.since(1))


async def test_a_door_opened_seven_seconds_after_the_sighting_is_announced(hass: HomeAssistant, freezer) -> None:
    """24 Dec: they walked up to the door and went in; that isn't someone leaving."""
    entry, said = await _doorbell_setup(hass, freezer)
    hass.states.async_set("binary_sensor.doorstep_person", "on")
    await hass.async_block_till_done()
    await _wait(hass, freezer, 7)
    hass.states.async_set("binary_sensor.front_door", "on")
    await _wait(hass, freezer, 12)
    assert [c.data["message"] for c in said] == ["Someone is at the front door."]


async def test_a_visitor_seen_and_not_leaving_is_announced_after_the_short_wait(hass: HomeAssistant, freezer) -> None:
    entry, said = await _doorbell_setup(hass, freezer)
    hass.states.async_set("binary_sensor.doorstep_person", "on")
    await hass.async_block_till_done()
    assert said == []  # waiting to see whether the door opens
    await _wait(hass, freezer, 12)
    assert [c.data["message"] for c in said] == ["Someone is at the front door."]


async def test_a_doorbell_press_during_the_wait_is_said_at_once_and_only_once(hass: HomeAssistant, freezer) -> None:
    entry, said = await _doorbell_setup(hass, freezer)
    hass.states.async_set("binary_sensor.doorstep_person", "on")
    await hass.async_block_till_done()
    await _wait(hass, freezer, 3)
    hass.bus.async_fire("doorbell_pressed")
    await hass.async_block_till_done()
    assert len(said) == 1
    await _wait(hass, freezer, 12)
    assert len(said) == 1


async def test_alarm_rings_runs_actions_then_room_actions(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 5, 40)))  # a Wednesday, in quiet hours
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.lists["alarms"].upsert({
        "name": "Work", "time": "05:45:00", "days": ["mon", "tue", "wed", "thu", "fri"], "made_by": "page",
        "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.downstairs"}}],
        "room_area": entry.kitchen, "room_actions": [{"action": "switch.turn_on", "target": {"entity_id": "switch.kettle"}}],
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    lights = async_mock_service(hass, "light", "turn_on")
    kettle = async_mock_service(hass, "switch", "turn_on")
    when = dt_util.as_utc(_t(21, 5, 45))
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()
    assert said and said[0].data["message"].startswith("It's 5:45. Work.")
    assert lights and not kettle
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert kettle
    assert rt.lists["alarms"].find("Work")["enabled"] is True  # repeating: stays on


async def test_alarm_by_voice(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 12, 0)))
    entry = await _setup(hass)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_alarm", tool_args={
        "action": "set", "name": "Doctor's", "time": "09:30", "date": "2026-10-23", "description": "at the surgery"}))
    assert out["set"] == "Doctor's" and out["next"].startswith("2026-10-23T09:30")
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_alarm", tool_args={
        "action": "set", "name": "Weekday", "time": "05:45", "days": "weekdays"}))
    assert out["days"] == ["mon", "tue", "wed", "thu", "fri"]
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_alarm", tool_args={"action": "cancel", "name": "doctor"}))
    assert out["cancelled"] == "Doctor's"


async def test_camera_check_delivery_van(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    hass.states.async_set("camera.back", "idle", {"friendly_name": "Back"})
    hass.states.async_set("binary_sensor.back_car", "off")
    entry.runtime_data.lists["checks"].upsert({
        "name": "Van on the drive", "camera": "camera.back", "triggers": ["binary_sensor.back_car"],
        "question": "Is there a delivery van?",
    })

    async def generate(call: ServiceCall):
        return {"conversation_id": "x", "data": {"match": True, "description": "A white van parked on the drive."}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("binary_sensor.back_car", "on")
    await hass.async_block_till_done()
    items = list(entry.runtime_data.timeline.items)
    assert items[0]["text"] == "Van on the drive: A white van parked on the drive"


async def test_bin_alarm_says_tomorrows_bin_or_stays_quiet(hass: HomeAssistant, freezer) -> None:
    from homeassistant.core import SupportsResponse

    freezer.move_to(dt_util.as_utc(_t(22, 18, 0)))  # Thursday
    entry = await _setup(hass)
    entry.runtime_data.lists["alarms"].upsert({
        "name": "Bins", "time": "19:00:00", "days": ["thu"], "message": "Bins tonight: {tomorrow:calendar.bins}.",
    })
    events = {"calendar.bins": {"events": [{"summary": "Recycling", "start": (_t(22, 19, 0).date() + timedelta(days=1)).isoformat()}]}}

    async def get_events(call):
        return events

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    said = async_mock_service(hass, "assist_satellite", "announce")
    when = dt_util.as_utc(_t(22, 19, 0))
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Bins tonight: Recycling."]
    events["calendar.bins"]["events"] = []
    when = dt_util.as_utc(_t(29, 19, 0))
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()
    assert len(said) == 1


async def test_announcement_on_an_event(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(dt_util.as_utc(_t(21, 23, 30)))
    entry = await _setup(hass)
    entry.runtime_data.lists["announce"].upsert({
        "name": "Doorbell", "event_type": "doorbell_pressed", "messages": "Someone is at the front door.",
        "through_quiet": True,
    })
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.bus.async_fire("doorbell_pressed", {"doorbell": "front_door"})
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Someone is at the front door."]
