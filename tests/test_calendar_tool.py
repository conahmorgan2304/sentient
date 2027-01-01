"""The voice's calendar: days worked out in code, so an all-day event is never said a day early."""

import json
from datetime import date, timedelta

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import HomeAssistant, ServiceResponse, SupportsResponse
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import Focus
from custom_components.sentient.llm_api import CalendarClashesTool, CalendarTool
from custom_components.sentient.skills import describe_when

OPTIONS = {"persona": "Nova", "quiet_start": "00:00:00", "quiet_end": "00:00:00"}
MONDAY = date(2026, 11, 16)


def test_calendar_clashes_tool_schema_is_strict_json() -> None:
    to_openapi = getattr(llm, "to_openapi", None) or getattr(llm, "convert", None)
    if to_openapi is None:
        from probatio import to_openapi

    schema = to_openapi(CalendarClashesTool.parameters)
    json.dumps(schema, allow_nan=False)
    assert schema["properties"]["hours"]["default"] == 24


@pytest.mark.parametrize(
    ("arguments", "hours"),
    [({}, 24), ({"hours": 0}, 1), ({"hours": "2.5"}, 2.5), ({"hours": 200}, 168)],
)
def test_calendar_clashes_tool_validates_hours(arguments: dict[str, float | str], hours: float) -> None:
    assert CalendarClashesTool.parameters(arguments)["hours"] == hours


def test_when_is_worked_out_in_words() -> None:
    # 16 Nov live: start 21st, end 22nd (exclusive) was said "Friday the twentieth to Saturday the twenty-first"
    assert describe_when({"start": "2026-11-21", "end": "2026-11-22"}, MONDAY) == "Saturday 21 November, all day"
    assert describe_when({"start": "2026-11-21", "end": "2026-11-23"}, MONDAY) == \
        "Saturday 21 November to Sunday 22 November, all day"
    assert describe_when({"start": "2026-11-17", "end": "2026-11-18"}, MONDAY) == "tomorrow, all day"
    begins = dt_util.as_local(dt_util.parse_datetime("2026-11-16T20:30:00+00:00"))
    timed = {"start": begins.isoformat(), "end": (begins + timedelta(minutes=45)).isoformat()}
    assert describe_when(timed, begins.date()) == f"today at {begins:%H:%M} until {begins + timedelta(minutes=45):%H:%M}"


async def _setup(hass: HomeAssistant, freezer, *, timeline=False, options=None):
    freezer.move_to("2026-11-16T08:00:00+00:00")
    await hass.config.async_set_time_zone("Europe/London")
    assert await async_setup_component(hass, "homeassistant", {})
    events = {"calendar.mine": [{"start": "2026-11-21", "end": "2026-11-22", "summary": "Work"},
                                {"start": "2026-11-17T18:00:00+00:00", "end": "2026-11-17T19:00:00+00:00",
                                 "summary": "Dentist", "location": "Ormskirk"}],
              "calendar.private": [{"start": "2026-11-18", "end": "2026-11-19", "summary": "Secret"}]}
    if timeline:
        events["calendar.llm_vision_timeline"] = [
            {"start": "2026-11-15T23:59:00+00:00", "summary": "Yesterday"},
            {"start": "2026-11-16T00:00:00+00:00", "summary": "At midnight"},
            {"start": "2026-11-16T07:15:00+00:00", "summary": "Visitor"},
            {"start": "2026-11-16T08:00:00+00:00", "summary": "Now"},
            {"start": "2026-11-16T20:00:00+00:00", "summary": "Later"},
            {"start": "2026-11-17T00:00:00+00:00", "summary": "Tomorrow"},
        ]
    asked: list[dict] = []

    async def get_events(call) -> ServiceResponse:
        asked.append(dict(call.data))
        ids = call.data["entity_id"]
        return {e: {"events": events[e]} for e in (ids if isinstance(ids, list) else [ids])}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("calendar.mine", "off", {"friendly_name": "My calendar"})
    hass.states.async_set("calendar.private", "off", {"friendly_name": "Private"})
    async_expose_entity(hass, "conversation", "calendar.mine", True)
    async_expose_entity(hass, "conversation", "calendar.private", False)
    if timeline:
        hass.states.async_set("calendar.llm_vision_timeline", "off", {"friendly_name": "LLM Vision Timeline"})
        async_expose_entity(hass, "conversation", "calendar.llm_vision_timeline", True)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **(options or {})})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                               assistant=None, device_id=None))
    return api, asked


async def test_the_voice_reads_only_shared_calendars_with_days_worked_out(hass: HomeAssistant, freezer) -> None:
    api, asked = await _setup(hass, freezer)
    assert "sentient_calendar" in {t.name for t in api.tools}
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar", tool_args={"days": 7}))
    assert asked[-1]["entity_id"] == ["calendar.mine"]  # the private one isn't shared with the voice
    assert out["today"] == "Monday 16 November"
    assert out["events"] == [
        {"calendar": "My calendar", "what": "Dentist", "when": "tomorrow at 18:00 until 19:00", "where": "Ormskirk"},
        {"calendar": "My calendar", "what": "Work", "when": "Saturday 21 November, all day"}]
    assert "say each event's 'when' exactly" in api.api_prompt


async def test_voice_reads_a_named_calendar_for_all_or_only_earlier_today(hass: HomeAssistant, freezer) -> None:
    api, asked = await _setup(hass, freezer, timeline=True)

    async def events(window: str, calendar: str):
        return await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar", tool_args={
            "calendar": calendar, "window": window, "days": 7,
        }))

    earlier = await events("earlier_today", "llm vision timeline calendar")
    assert asked[-1] == {
        "entity_id": ["calendar.llm_vision_timeline"],
        "start_date_time": "2026-11-16T00:00:00+00:00", "end_date_time": "2026-11-16T08:00:00+00:00",
    }
    assert [e["what"] for e in earlier["events"]] == ["At midnight", "Visitor"]
    assert earlier["events"][1]["when"] == "today at 07:15"

    today = await events("today", "calendar.llm_vision_timeline")
    assert asked[-1]["end_date_time"] == "2026-11-17T00:00:00+00:00"
    assert [e["what"] for e in today["events"]] == ["At midnight", "Visitor", "Now", "Later"]
    assert len(asked) == 2
    for name in ("Private", "calendar.private", "Unknown calendar"):
        result = await events("earlier_today", name)
        assert not result["events"] and "error" in result
    hass.states.async_set("calendar.mine", "off", {"friendly_name": "LLM Vision Timeline"})
    result = await events("today", "LLM Vision Timeline")
    assert not result["events"] and "error" in result
    assert len(asked) == 2


async def test_voice_can_look_back_at_earlier_days(hass: HomeAssistant, freezer) -> None:
    api, asked = await _setup(hass, freezer, timeline=True)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar", tool_args={
        "calendar": "calendar.llm_vision_timeline", "window": "past", "days": 2,
    }))
    assert asked[-1] == {
        "entity_id": ["calendar.llm_vision_timeline"],
        "start_date_time": "2026-11-14T00:00:00+00:00", "end_date_time": "2026-11-16T08:00:00+00:00",
    }
    assert out["window"] == "past" and out["limited_to_days"] == 2
    # nothing still to come is in a look back
    assert [e["what"] for e in out["events"]] == ["Yesterday", "At midnight", "Visitor"]
    assert out["events"][0]["when"] == "yesterday at 23:59"


def test_a_day_just_gone_is_called_yesterday() -> None:
    from datetime import date

    assert describe_when({"start": "2026-11-15", "end": "2026-11-16"}, date(2026, 11, 16)) == "yesterday, all day"


def test_calendar_tool_window_schema_is_optional_and_bounded() -> None:
    assert CalendarTool.parameters({}) == {"days": 7, "window": "upcoming"}
    assert CalendarTool.parameters({"window": "today"})["window"] == "today"
    assert CalendarTool.parameters({"window": "past", "days": 90})["days"] == 31
    with pytest.raises(Exception, match="value must be one of"):
        CalendarTool.parameters({"window": "yesterday"})


async def test_no_shared_calendar_no_tool(hass: HomeAssistant, freezer) -> None:
    api, _ = await _setup(hass, freezer)
    async_expose_entity(hass, "conversation", "calendar.mine", False)
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                               assistant=None, device_id=None))
    assert "sentient_calendar" not in {t.name for t in api.tools}


def test_calendar_questions_get_the_calendar_tool() -> None:
    focus = Focus()
    for asked in ("what's on my calendar this week", "what's on tomorrow", "any plans this weekend",
                  "what is on my LLM Vision Timeline calendar today?",
                  "check my LLM Vision Timeline calendar from midnight this morning until tonight for past events"):
        assert "sentient_calendar" in (focus.tools_for(asked, asked) or []), asked


async def test_calendar_tool_does_not_fetch_exposed_but_unreadable_calendars(hass: HomeAssistant, freezer) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from homeassistant.core import Context

    _, asked = await _setup(hass, freezer)
    user = SimpleNamespace(is_active=True, permissions=SimpleNamespace(check_entity=lambda *_: False))
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(
            platform="t", context=Context(user_id="limited"), language="en", assistant=None, device_id=None,
        ))
        result = await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar", tool_args={}))
    assert result["events"] == []
    assert not asked


async def test_partial_calendar_tools_keep_known_events_and_clashes_within_read_permissions(hass, freezer):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from homeassistant.core import Context

    from custom_components.sentient.calendar_window import INCOMPLETE_CALENDARS

    shared = ["calendar.mine", "calendar.second"]
    configured = [*shared, "calendar.private", "calendar.unreadable"]
    await _setup(hass, freezer, options={"calendar_clashes": True, "briefing_calendars": configured})
    for entity_id in ("calendar.second", "calendar.unreadable"):
        hass.states.async_set(entity_id, "off", {"friendly_name": entity_id.split(".")[1]})
        async_expose_entity(hass, "conversation", entity_id, True)
    calls = []
    events = [
        {"summary": "Dentist", "start": "2026-11-16T10:00:00+00:00", "end": "2026-11-16T11:00:00+00:00"},
        {"summary": "School run", "start": "2026-11-16T10:30:00+00:00", "end": "2026-11-16T11:30:00+00:00"},
    ]

    async def get_events(call):
        calls.append(call.data["entity_id"])
        # Even if the provider supplies unrequested results, none may escape.
        return {"calendar.mine": {"events": events}, "calendar.second": {"error": "secret provider failure"},
                "calendar.private": {"events": [{**events[0], "summary": "Secret private event"}]},
                "calendar.unreadable": {"events": [{**events[1], "summary": "Secret unreadable event"}]}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    user = SimpleNamespace(is_active=True, permissions=SimpleNamespace(
        check_entity=lambda entity_id, _: entity_id != "calendar.unreadable"))
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(
            platform="t", context=Context(user_id="limited"), language="en", assistant=None, device_id=None,
        ))
        assert {"sentient_calendar", "sentient_calendar_clashes"} <= {tool.name for tool in api.tools}
        found = await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar", tool_args={"days": 1}))
        assert found["coverage"] == "partial" and found["note"] == INCOMPLETE_CALENDARS
        assert [e["what"] for e in found["events"]] == ["Dentist", "School run"]
        clashes = await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar_clashes", tool_args={}))
        assert clashes["coverage"] == "partial" and clashes["note"] == INCOMPLETE_CALENDARS
        assert [(c["first"], c["second"], c["minutes"]) for c in clashes["clashes"]] == [("Dentist", "School run", 30)]
        named = await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar", tool_args={
            "calendar": "My calendar", "days": 1,
        }))
        assert named["coverage"] == "complete" and "note" not in named
        assert named["events"] == found["events"]
        for calendar in ("calendar.private", "calendar.unreadable"):
            denied = await api.async_call_tool(llm.ToolInput(tool_name="sentient_calendar", tool_args={"calendar": calendar}))
            assert "error" in denied and not denied["events"]
    assert len(calls) == 3 and all(set(ids) == set(shared) for ids in calls[:2]) and calls[2] == ["calendar.mine"]
    assert not any(hidden in str((found, clashes, named)) for hidden in
                   ("Secret", "secret provider failure", "calendar.private", "calendar.unreadable", "calendar.second"))
