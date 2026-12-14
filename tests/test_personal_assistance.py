"""Run the personal assistance features through Home Assistant events and tool entry points."""

from collections import deque
from datetime import timedelta
import json
from pathlib import Path
from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, entity_registry as er, llm
from homeassistant.helpers.trace import TraceElement
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import dump, load_yaml
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import current_request
from custom_components.sentient.ground_control import SPEAKER_EVENT, VOICE_EVENT
from custom_components.sentient.llm_api import RecallTool, RememberTool, SentientAPI, WatchTool
from custom_components.sentient.personal_tools import (
    EditAutomationTool, FindPhoneTool, ReviewAutomationTool, SharedMemoryTool, ZoneReminderTool,
)
from custom_components.sentient.voice_id import current_speaker, lookup, speaker_scope


async def setup_entry(hass, **options):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, data={"persona": "Nova", "speakers": []}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def mobile_phone(hass):
    entries = []

    def register(user_id, name="My Pixel", system="Android", alarm_volume=None):
        webhook_id = name.lower().replace(" ", "_")
        entry = MockConfigEntry(domain="mobile_app", state=ConfigEntryState.LOADED,
                                data={"user_id": user_id, "device_name": name, "os_name": system, "webhook_id": webhook_id})
        entry.add_to_hass(hass)
        entries.append(entry)
        registry = er.async_get(hass)
        notify = registry.async_get_or_create(
            "notify", "mobile_app", entry.entry_id, config_entry=entry, suggested_object_id=name.lower().replace(" ", "_"),
        )
        hass.states.async_set(notify.entity_id, "unknown", {"friendly_name": name})
        if alarm_volume is not None:
            volume = registry.async_get_or_create(
                "sensor", "mobile_app", f"{webhook_id}_volume_level_alarm", config_entry=entry,
            )
            hass.states.async_set(volume.entity_id, str(alarm_volume), {"min": 0, "max": 15})
        return notify.entity_id

    yield register
    for entry in entries:
        entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def call(hass, tool, context, **args):
    ctx = llm.LLMContext(platform="test", context=context, language="en", assistant="conversation", device_id=None)
    result = await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=args), ctx)
    return result.data if hasattr(result, "data") else result


def set_person(hass, user_id, longitude, *, state="home"):
    hass.states.async_set("person.alex", state, {
        "latitude": 51.5, "longitude": longitude, "gps_accuracy": 10, "user_id": user_id, "friendly_name": "Alex",
    })


async def test_zone_reminders_are_owned_and_consumed_once_after_reload(hass, hass_admin_user, hass_read_only_user, mobile_phone):
    phone = mobile_phone(hass_admin_user.id)
    entry = await setup_entry(hass, personal_zones=True, personal_phones=[phone])
    owner = Context(user_id=hass_admin_user.id)
    other = Context(user_id=hass_read_only_user.id)
    hass.states.async_set("zone.work", "0", {"friendly_name": "Work", "latitude": 51.5, "longitude": -0.1, "radius": 120})
    set_person(hass, hass_admin_user.id, -0.2)
    tool = ZoneReminderTool()
    result = await call(hass, tool, owner, action="add", zone="Work", message="Submit expenses")
    assert result["saved"]
    assert (await call(hass, tool, owner, action="add", zone="Work", message="Submit expenses"))["id"] == result["id"]
    assert await call(hass, tool, other, action="list") == {"reminders": []}
    with pytest.raises(HomeAssistantError, match="No matching zone reminder"):
        await call(hass, tool, other, action="cancel", id=result["id"])
    with pytest.raises(HomeAssistantError, match="signed in"):
        await call(hass, tool, Context(), action="list")

    # Stored arrivals from earlier versions have no trigger or shared-person fields.
    await entry.runtime_data.personal.store.async_save({"reminders": [{
        "id": result["id"], "user_id": owner.user_id, "person": "person.alex", "zone": "zone.work",
        "phone": phone, "message": "Submit expenses",
    }]})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    notifications = async_mock_service(hass, "notify", "send_message")
    set_person(hass, hass_admin_user.id, -0.2)
    await hass.async_block_till_done()
    assert not notifications
    set_person(hass, hass_admin_user.id, -0.1, state="Work")
    await hass.async_block_till_done()
    assert len(notifications) == 1
    assert notifications[0].data["message"] == "Submit expenses"
    assert notifications[0].data["entity_id"] == phone
    assert notifications[0].context.user_id == hass_admin_user.id
    assert await call(hass, tool, owner, action="list") == {"reminders": []}
    set_person(hass, hass_admin_user.id, -0.2)
    set_person(hass, hass_admin_user.id, -0.1, state="Work")
    await hass.async_block_till_done()
    assert len(notifications) == 1


async def test_zone_departures_are_private_and_do_not_expire(hass, hass_admin_user, mobile_phone, freezer):
    phone = mobile_phone(hass_admin_user.id)
    await setup_entry(hass, personal_zones=True, personal_phones=[phone], focused_tools=True)
    context = Context(user_id=hass_admin_user.id)
    request = "Remind me to check Ground Control when I leave my dad's house"
    hass.states.async_set("zone.dads", "1", {"friendly_name": "Dad's house", "latitude": 51.5,
                                            "longitude": -0.1, "radius": 120})
    set_person(hass, context.user_id, -0.1, state="Dad's house")
    token = current_request.set(request)
    try:
        llm_context = llm.LLMContext(platform="test", context=context, language="en", assistant="conversation", device_id=None)
        api = await llm.async_get_api(hass, DOMAIN, llm_context)
        assert "sentient_zone_reminder" in {item.name for item in api.tools}
        assert "It sends a private notification" in api.api_prompt
        refused = await call(hass, WatchTool(), context, what=request, entity="person.alex", to_state="not_home")
        assert "Use sentient_zone_reminder" in refused["error"]
        tool = ZoneReminderTool()
        saved = await call(hass, tool, context, action="add", zone="Dad's house", trigger="leave",
                           message="Check Ground Control")
        assert saved["trigger"] == "leave" and saved["expires"] is None
    finally:
        current_request.reset(token)

    freezer.tick(timedelta(hours=13))
    assert (await call(hass, tool, context, action="list"))["reminders"][0]["id"] == saved["id"]
    notifications = async_mock_service(hass, "notify", "send_message")
    set_person(hass, context.user_id, -0.1, state="unknown")
    set_person(hass, context.user_id, -0.2, state="not_home")
    await hass.async_block_till_done()
    assert not notifications
    set_person(hass, context.user_id, -0.1, state="Dad's house")
    await hass.async_block_till_done()
    assert not notifications
    set_person(hass, context.user_id, -0.2, state="not_home")
    await hass.async_block_till_done()
    assert [call.data["message"] for call in notifications] == ["Check Ground Control"]
    assert notifications[0].data["entity_id"] == phone
    assert await call(hass, tool, context, action="list") == {"reminders": []}


async def test_shared_zone_reminders_require_permission_and_notify_the_requester(
    hass, hass_admin_user, hass_read_only_user, mobile_phone,
):
    phone = mobile_phone(hass_admin_user.id)
    other_phone = mobile_phone(hass_read_only_user.id, "Alex's Phone")
    opts = {"personal_zones": True, "personal_phones": [phone, other_phone]}
    entry = await setup_entry(hass, **opts)
    asker = Context(user_id=hass_admin_user.id)
    hass.states.async_set("zone.work", "0", {"friendly_name": "Work", "latitude": 51.5, "longitude": -0.1, "radius": 120})
    set_person(hass, hass_read_only_user.id, -0.2, state="not_home")
    tool = ZoneReminderTool()
    args = {"action": "add", "zone": "Work", "person": "Alex"}
    with pytest.raises(HomeAssistantError, match="enabled for shared"):
        await call(hass, tool, asker, **args)
    hass.config_entries.async_update_entry(entry, options={**opts, "personal_zone_people": ["person.alex"]})
    await hass.async_block_till_done()
    arrival = await call(hass, tool, asker, **args)
    departure = await call(hass, tool, asker, **args, trigger="leave")
    assert arrival["id"] != departure["id"]
    notifications = async_mock_service(hass, "notify", "send_message")
    set_person(hass, hass_read_only_user.id, -0.1, state="Work")
    await hass.async_block_till_done()
    set_person(hass, hass_read_only_user.id, -0.2, state="not_home")
    await hass.async_block_till_done()
    assert [event.data["message"] for event in notifications] == ["Alex arrived at Work.", "Alex left Work."]
    assert all(event.data["entity_id"] == phone and event.context.user_id == asker.user_id for event in notifications)
    await call(hass, tool, asker, **args)
    hass.config_entries.async_update_entry(entry, options=opts)
    await hass.async_block_till_done()
    set_person(hass, hass_read_only_user.id, -0.1, state="Work")
    await hass.async_block_till_done()
    assert len(notifications) == 2


async def test_find_phone_yes_to_its_ring_offer_rings(hass, hass_admin_user, mobile_phone):
    """14 Dec live test: "Find my phone" ... "Shall I ring it?" ... "Yes please" was refused, yet reported as rung."""
    phone = mobile_phone(hass_admin_user.id)
    await setup_entry(hass, personal_find_phone=True, personal_phones=[phone])
    context = Context(user_id=hass_admin_user.id)
    rings = async_mock_service(hass, "notify", "mobile_app_my_pixel")
    tool = FindPhoneTool()
    token = current_request.set("Yes please")
    try:
        refused = await call(hass, tool, context, action="ring")  # no offer yet: a bare yes rings nothing
        assert refused["ring_requested"] is False and "not been rung" in refused["say"] and not rings
        token2 = current_request.set("Find my phone")
        try:
            await call(hass, tool, context)
        finally:
            current_request.reset(token2)
        result = await call(hass, tool, context, action="ring")
        assert result["ring_requested"] and len(rings) == 1
    finally:
        current_request.reset(token)
    token = current_request.set("Yes please")
    try:  # the offer is used up by that ring
        assert (await call(hass, tool, context, action="ring"))["ring_requested"] is False
    finally:
        current_request.reset(token)


async def test_find_phone_requires_owner_and_explicit_ring(hass, hass_admin_user, hass_read_only_user, mobile_phone):
    phone = mobile_phone(hass_admin_user.id)
    area = ar.async_get(hass).async_create("Kitchen")
    hass.states.async_set("sensor.pixel_area", "Kitchen", {"area_id": area.id})
    await setup_entry(hass, personal_find_phone=True, personal_phones=[phone], room_tracking=True,
                      room_trackers=["sensor.pixel_area"], personal_phone_rooms=f"{phone}=sensor.pixel_area")
    context = Context(user_id=hass_admin_user.id)
    rings = async_mock_service(hass, "notify", "mobile_app_my_pixel")
    tool = FindPhoneTool()
    assert await call(hass, tool, context) == {"phone": "My Pixel", "room": "Kitchen"}
    with pytest.raises(HomeAssistantError, match="No matching Companion phone"):
        await call(hass, tool, Context(user_id=hass_read_only_user.id))
    assert "explicitly" in (await call(hass, tool, context, action="ring"))["error"]
    token = current_request.set("Ring my phone")
    try:
        result = await call(hass, tool, context, action="ring")
        assert result["ring_requested"] and len(rings) == 1
        assert rings[0].data["data"]["channel"] == "alarm_stream"
        with pytest.raises(HomeAssistantError, match="already requested"):
            await call(hass, tool, context, action="ring")
    finally:
        current_request.reset(token)


@pytest.mark.parametrize("initial_volume", [None, 2])
async def test_find_phone_android_timer_and_volume_restore(hass, hass_admin_user, mobile_phone, freezer, initial_volume):
    phone = mobile_phone(hass_admin_user.id, alarm_volume=initial_volume)
    await setup_entry(hass, personal_find_phone=True, personal_phones=[phone], personal_android_timer_phones=[phone],
                      personal_android_alarm_volume=80)
    rings = async_mock_service(hass, "notify", "mobile_app_my_pixel")
    context = Context(user_id=hass_admin_user.id)
    token = current_request.set("Ring my phone")
    try:
        result = await call(hass, FindPhoneTool(), context, action="ring")
    finally:
        current_request.reset(token)
    assert result["ring_requested"] and result["method"] == "android_timer"
    assert rings[-1].data["message"] == "command_activity"
    assert rings[-1].data["data"]["intent_action"] == "android.intent.action.SET_TIMER"
    assert "LENGTH:1" in rings[-1].data["data"]["intent_extras"]
    freezer.tick(timedelta(seconds=7))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    if initial_volume is None:
        assert len(rings) == 1
    else:
        assert [event.data["message"] for event in rings] == [
            "command_volume_level", "command_activity", "command_volume_level",
        ]
        assert rings[0].data["data"]["command"] == 12
        assert rings[2].data["data"]["command"] == initial_volume
        assert all(event.context.user_id == context.user_id for event in rings)


async def test_departure_uses_route_buffer_weather_and_routine_once(hass, hass_admin_user, mobile_phone):
    phone = mobile_phone(hass_admin_user.id)
    entry = await setup_entry(
        hass, personal_departure=True, personal_phones=[phone], departure_person="person.alex",
        departure_calendar="calendar.alex", departure_travel="sensor.route", departure_destination="Clinic",
        departure_buffer=10, departure_weather="weather.home", departure_routine="binary_sensor.workday",
    )
    set_person(hass, hass_admin_user.id, -0.2)
    hass.states.async_set("sensor.route", "20", {"unit_of_measurement": "min"})
    hass.states.async_set("weather.home", "rainy")
    hass.states.async_set("binary_sensor.workday", "off")
    now = dt_util.utcnow()
    start = now + timedelta(minutes=29)
    query = async_mock_service(hass, "calendar", "get_events", response={"calendar.alex": {"events": [{
        "summary": "Appointment", "location": "Clinic", "start": start.isoformat(),
        "end": (start + timedelta(hours=1)).isoformat(),
    }]}})
    sent = async_mock_service(hass, "notify", "send_message")
    await entry.runtime_data.personal._check_departure(now)
    assert not query and not sent
    hass.states.async_set("binary_sensor.workday", "on")
    await entry.runtime_data.personal._check_departure(now)
    await entry.runtime_data.personal._check_departure(now + timedelta(minutes=1))
    assert len(query) == len(sent) == 1
    assert "20 minutes" in sent[0].data["message"] and "rainy" in sent[0].data["message"]


async def test_ground_control_matches_only_the_same_live_kiosk_and_consumes_it(hass):
    entry = await setup_entry(hass, ground_control=True, ground_control_devices=["kiosk"],
                              ground_control_share_name=True, ground_control_personal_memories=True)
    set_person(hass, None, -0.2)
    opts = entry.runtime_data.options
    rt = entry.runtime_data
    match = {"device_id": "kiosk", "event_type": "recognized", "by": "voice", "person": "person.alex", "score": "0.85"}
    voice_turn = {"device_id": "kiosk", "event_type": "started", "reason": "voice"}
    request = SimpleNamespace(device_id="kiosk", satellite_id="assist_satellite.kiosk")
    hass.bus.async_fire(SPEAKER_EVENT, match)
    assert lookup(hass, opts, request) is None
    hass.bus.async_fire(VOICE_EVENT, voice_turn)
    hass.bus.async_fire(SPEAKER_EVENT, {**match, "by": "only_person"})
    assert lookup(hass, opts, request) is None
    hass.bus.async_fire(VOICE_EVENT, voice_turn)
    hass.bus.async_fire(SPEAKER_EVENT, match)
    await hass.async_block_till_done()
    assert lookup(hass, opts, SimpleNamespace(device_id="other", satellite_id=request.satellite_id)) is None
    speaker = lookup(hass, opts, request)
    assert speaker and speaker.share_name and speaker.display_name == "Alex"
    assert lookup(hass, opts, request) is None
    alex = rt.memory.add("Takes tea plain", owner="alex")
    sam = rt.memory.add("Takes tea sweet", owner="sam")
    assert speaker_scope(hass, opts, [alex, sam], speaker) == [alex]
    assert speaker_scope(hass, opts, [alex, sam]) == []

    hass.bus.async_fire(VOICE_EVENT, voice_turn)
    hass.bus.async_fire(SPEAKER_EVENT, match)
    hass.bus.async_fire(SPEAKER_EVENT, match)
    assert lookup(hass, opts, request) is None
    hass.bus.async_fire(VOICE_EVENT, voice_turn)
    hass.bus.async_fire(SPEAKER_EVENT, match)
    hass.bus.async_fire(VOICE_EVENT, {**voice_turn, "event_type": "ended"})
    assert lookup(hass, opts, request) is None


@pytest.mark.parametrize(
    ("method", "score", "settings", "memory_match", "identity_match"),
    [
        ("voice", 0.634, {}, False, False),
        ("voice", 0.634, {"ground_control_memory_min_score": 0.60}, True, False),
        ("wake_word", 0.95, {"ground_control_memory_min_score": 0.60}, False, True),
        ("voice", 0.75, {"ground_control_memory_min_score": 0.80}, False, True),
        ("voice", 0.75, {"ground_control_min_score": 0.80}, False, False),
        ("voice", 0.634, {"ground_control_memory_min_score": "nan"}, False, False),
    ],
)
async def test_ground_control_memory_score_applies_only_to_command_speech(
    hass, method, score, settings, memory_match, identity_match,
):
    entry = await setup_entry(hass, ground_control=True, ground_control_devices=["kiosk"],
                              ground_control_share_name=True, ground_control_personal_memories=True,
                              ground_control_allow_wake_word=True, **settings)
    set_person(hass, None, -0.2)
    rt = entry.runtime_data
    request = SimpleNamespace(device_id="kiosk", satellite_id="assist_satellite.kiosk")
    rt.memory.add("Likes plain tea", owner="alex")
    rt.memory.add("Likes sweet tea", owner="sam")

    async def report():
        hass.bus.async_fire(VOICE_EVENT, {"device_id": "kiosk", "event_type": "started", "reason": "voice"})
        hass.bus.async_fire(SPEAKER_EVENT, {"device_id": "kiosk", "event_type": "recognized", "by": method,
                                          "score": score, "person": "person.alex"})
        await hass.async_block_till_done()

    await report()
    identity = lookup(hass, rt.options, request, identity_check=True)
    assert bool(identity) == identity_match
    if identity is not None:
        assert identity.identity_only and not identity.share_name

    await report()
    speaker = lookup(hass, rt.options, request)
    assert bool(speaker) == memory_match
    speaker_token = current_speaker.set(speaker)
    request_token = current_request.set("Remember that I like black tea")
    try:
        result = await call(hass, RecallTool(), Context(), query="tea")
        assert [m["text"] for m in result["memories"]] == (["Likes plain tea"] if memory_match else [])
        saved = await call(hass, RememberTool(), Context(), text="Likes black tea")
        assert rt.memory.get(saved["id"]).owner == ("alex" if memory_match else None)
    finally:
        current_request.reset(request_token)
        current_speaker.reset(speaker_token)


async def test_memory_api_is_private_and_available_when_installed_after_ws_starts(
    hass, hass_ws_client, hass_read_only_access_token,
):
    client = await hass_ws_client(hass)
    other = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    entry = await setup_entry(hass, personal_memory_api=True)
    number = 0

    async def request(socket, action, **data):
        nonlocal number
        number += 1
        await socket.send_json({"id": number, "type": "sentient/personal_memory", "action": action, **data})
        return await socket.receive_json()

    item = {"text": "Drink decaf tea", "category": "preference", "created": "2026-11-25T10:30:00+00:00"}
    data = {"version": 1, "memories": [item]}
    response = await request(client, "import", **data)
    assert response["success"], response
    stored = response["result"]["memories"][0]
    assert stored["created"] == item["created"]
    assert (await request(client, "search", query="decaf"))["result"]["memories"] == [stored]
    assert (await request(other, "export"))["result"]["memories"] == []
    assert (await request(other, "delete", memory_id=stored["id"]))["error"]["code"] == "not_found"
    assert (await request(client, "import", **data))["result"]["added"] == 0
    assert not (await request(client, "import", version=1, memories=[item, 0]))["success"]
    assert (await request(client, "delete", memory_id=stored["id"]))["result"]["deleted"]

    hass.config_entries.async_update_entry(entry, options={"personal_memory_api": False})
    await hass.async_block_till_done()
    assert (await request(client, "export"))["error"]["code"] == "disabled"


async def test_memory_limit_can_be_adjusted_without_deleting_existing_notes(hass, hass_admin_user):
    entry = await setup_entry(hass, personal_memory_api=True, personal_memory_limit=2)
    store = entry.runtime_data.account_memory
    items = [{"text": "Drink decaf tea"}, {"text": "Pack the swimming kit"}]
    assert (await store.async_import(hass_admin_user.id, {"version": 1, "memories": items}))["added"] == 2
    hass.config_entries.async_update_entry(entry, options={"personal_memory_api": True, "personal_memory_limit": 1})
    await hass.async_block_till_done()
    assert len((await store.async_read(hass_admin_user.id))["memories"]) == 2
    assert (await store.async_import(hass_admin_user.id, {"version": 1, "memories": items}))["added"] == 0
    with pytest.raises(ValueError, match="limit: 1 per account"):
        await store.async_import(hass_admin_user.id, {"version": 1, "memories": [{"text": "Buy fresh milk"}]})


async def test_shared_memory_api_and_llm_tool_only_expose_shared_memories(
    hass, hass_ws_client, hass_admin_user, hass_read_only_user, hass_read_only_access_token,
):
    client = await hass_ws_client(hass)
    other = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    entry = await setup_entry(hass, personal_memory_api=True)

    async def request(socket, action, **data):
        await socket.send_json_auto_id({"type": "sentient/shared_memory", "action": action, **data})
        return await socket.receive_json()

    assert (await request(client, "export"))["error"]["code"] == "disabled"
    hass.config_entries.async_update_entry(entry, options={"shared_memory_api": True, "personal_memory_api": True})
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    shared = runtime.memory.add("Put the tea on the top shelf")
    runtime.memory.add("Alex prefers Assam tea", owner="alex")
    await runtime.account_memory.async_import(hass_admin_user.id, {"version": 1, "memories": [{"text": "Buy more tea"}]})
    result = (await request(client, "export"))["result"]
    assert result == {"version": 1, "memories": [{"text": shared.text, "id": shared.id,
                                                  "category": shared.category, "created": shared.created}]}
    assert (await request(client, "search", query="tea"))["result"] == result
    assert not (await request(other, "export"))["success"]

    owner = Context(user_id=hass_admin_user.id)
    assert (await call(hass, SharedMemoryTool(), owner, query="tea"))["memories"] == result["memories"]
    assert "administrator" in (await call(hass, SharedMemoryTool(), Context(user_id=hass_read_only_user.id),
                                          query="tea"))["error"]
    mcp = llm.LLMContext(platform="mcp_server", context=owner, language="*", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, mcp)
    assert {"sentient_shared_memory", "sentient_personal_memory"} <= {tool.name for tool in api.tools}


async def test_automation_review_reports_false_conditions_without_trace_variables(hass, hass_admin_user):
    from homeassistant.components.automation.trace import AutomationTrace
    from homeassistant.components.trace.util import async_store_trace

    assert await async_setup_component(hass, "trace", {})
    await setup_entry(hass, automation_review=True)
    hass.states.async_set("automation.porch", "on", {"id": "porch", "friendly_name": "Porch"})
    context = Context(user_id=hass_admin_user.id)
    tool = ReviewAutomationTool()
    result = await call(hass, tool, context, automation="Porch")
    assert "no retained trace" in result["note"]

    trace = AutomationTrace("porch", None, None, context)
    step = TraceElement({"secret": "raw private value"}, "condition/0")
    step.set_result(result=False)
    trace.set_trace({"condition/0": deque([step])})
    trace.finished()
    async_store_trace(hass, trace, 5)
    result = await call(hass, tool, context, automation="Porch")
    assert result["last_run"]["conditions_that_returned_false"] == ["condition/0"]
    assert "raw private value" not in str(result)


async def test_automation_edit_requires_new_yes_and_preserves_siblings(hass, hass_admin_user, hass_read_only_user):
    await setup_entry(hass, automation_review=True)
    hass.states.async_set("automation.porch", "on", {"id": "porch", "friendly_name": "Porch"})
    hass.states.async_set("light.porch", "off")
    async_mock_service(hass, "light", "turn_on")
    reloads = async_mock_service(hass, "automation", "reload")
    old = {"id": "porch", "alias": "Porch", "triggers": [{"trigger": "time", "at": "18:00"}],
           "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}]}
    sibling = {"id": "other", "alias": "Another automation", "actions": []}
    path = hass.config.path("automations.yaml")
    await hass.async_add_executor_job(Path(path).write_text, dump([old, sibling]))
    tool = EditAutomationTool()
    args = {"automation": "Porch", "changes": {"triggers": [{"trigger": "time", "at": "19:00"}]}}
    owner = Context(user_id=hass_admin_user.id)
    with pytest.raises(HomeAssistantError, match="signed-in administrator"):
        await call(hass, tool, Context(user_id=hass_read_only_user.id), **args)
    assert "19:00" in (await call(hass, tool, owner, **args))["read_back"]
    token = current_request.set("yes")
    try:
        assert "next turn" in (await call(hass, tool, owner, **args, confirm=True))["error"]
        assert (await call(hass, tool, Context(user_id=hass_admin_user.id), **args, confirm=True))["saved"]
    finally:
        current_request.reset(token)
    updated = await hass.async_add_executor_job(load_yaml, path)
    assert updated == [{**old, **args["changes"]}, sibling]
    assert len(reloads) == 1


async def test_assist_exposes_personal_tools_only_to_signed_in_accounts(hass, hass_admin_user):
    await setup_entry(hass, personal_zones=True, personal_find_phone=True, personal_memory_api=True,
                      shared_memory_api=True, automation_review=True)
    expected = {"sentient_zone_reminder", "sentient_find_phone", "sentient_personal_memory",
                "sentient_shared_memory", "sentient_edit_automation", "sentient_review_automation"}
    for context, wanted in ((Context(), set()), (Context(user_id=hass_admin_user.id), expected)):
        api = await SentientAPI(hass).async_get_api_instance(
            llm.LLMContext(platform="test", context=context, language="en", assistant="conversation", device_id=None),
        )
        assert {tool.name for tool in api.tools} & expected == wanted
        serializer = getattr(llm, "to_openapi", None) or getattr(llm, "convert", None)
        if serializer is None:
            from probatio import to_openapi as serializer
        for tool in api.tools:
            if tool.name in wanted:
                json.dumps(serializer(tool.parameters), allow_nan=False)
