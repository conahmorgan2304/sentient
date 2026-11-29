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
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import current_request
from custom_components.sentient.ground_control import SPEAKER_EVENT, VOICE_EVENT
from custom_components.sentient.llm_api import SentientAPI
from custom_components.sentient.personal_tools import (
    EditAutomationTool, FindPhoneTool, ReviewAutomationTool, ZoneReminderTool,
)
from custom_components.sentient.voice_id import lookup, speaker_scope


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

    def register(user_id, name="My Pixel", system="Android"):
        entry = MockConfigEntry(domain="mobile_app", state=ConfigEntryState.LOADED,
                                data={"user_id": user_id, "device_name": name, "os_name": system})
        entry.add_to_hass(hass)
        entries.append(entry)
        notify = er.async_get(hass).async_get_or_create(
            "notify", "mobile_app", entry.entry_id, config_entry=entry, suggested_object_id=name.lower().replace(" ", "_"),
        )
        hass.states.async_set(notify.entity_id, "unknown", {"friendly_name": name})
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
    await setup_entry(hass, personal_zones=True, personal_find_phone=True, personal_memory_api=True, automation_review=True)
    expected = {"sentient_zone_reminder", "sentient_find_phone", "sentient_personal_memory",
                "sentient_edit_automation", "sentient_review_automation"}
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
