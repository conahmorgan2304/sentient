"""Calendar responses must not announce dates outside the requested window."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.calendar_window import window_events
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.skills import async_calendar_events, async_calendar_clashes
from custom_components.sentient.upkeep import gather_briefing, plain_briefing


async def test_window_dates_offsets_and_exclusive_end(hass: HomeAssistant):
    await hass.config.async_set_time_zone("Europe/London")
    start = datetime(2026, 7, 1, 8, tzinfo=timezone.utc)
    end = start + timedelta(hours=24)
    events = [
        {"summary": "Next week", "start": "2026-07-08", "end": "2026-07-09"},
        {"summary": "Tomorrow early", "start": "2026-07-02T07:00:00+00:00", "end": "2026-07-02T07:30:00+00:00"},
        {"summary": "Yesterday", "start": "2026-06-30", "end": "2026-07-01"},
        {"summary": "Ongoing all day", "start": "2026-06-30", "end": "2026-07-02"},
        {"summary": "Today", "start": "2026-07-01T10:00:00+02:00", "end": "2026-07-01T11:00:00+02:00"},
        {"summary": "At boundary", "start": end.isoformat()},
        {"summary": "Malformed", "start": "invalid"},
    ]
    assert [e["summary"] for e in window_events(events, start, end)] == [
        "Ongoing all day", "Today", "Tomorrow early"
    ]


@pytest.mark.parametrize(("now", "start", "end"), [
    ("2026-03-29T12:00:00+00:00", "2026-03-29T00:00:00+00:00", "2026-03-30T00:00:00+01:00"),
    ("2026-10-25T12:00:00+00:00", "2026-10-25T00:00:00+01:00", "2026-10-26T00:00:00+00:00"),
])
async def test_voice_today_uses_both_local_midnights_across_dst(hass: HomeAssistant, freezer, now, start, end):
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(now)
    asked = []

    async def get_events(call):
        asked.append(dict(call.data))
        return {"calendar.family": {"events": []}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    await async_calendar_events(hass, ["calendar.family"], window="today")
    assert asked == [{"entity_id": ["calendar.family"], "start_date_time": start, "end_date_time": end}]


async def test_briefing_and_calendar_consumers_reject_next_week(hass: HomeAssistant, freezer):
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-11-26T08:00:00+00:00")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "briefing_sections": ["calendar"],
        "briefing_calendars": ["calendar.family"], "bins_calendar": "calendar.family",
        "calendar_clashes": True,
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    events = [
        {"summary": "Recycling next week", "start": "2026-12-03", "end": "2026-12-04"},
        {"summary": "Appointment", "start": "2026-11-26T12:00:00+00:00", "end": "2026-11-26T13:00:00+00:00"},
        {"summary": "All day", "start": "2026-11-26", "end": "2026-11-27"},
        {"summary": "Tomorrow", "start": "2026-11-27T07:00:00+00:00", "end": "2026-11-27T07:30:00+00:00"},
        {"summary": "Future clash", "start": "2026-12-03T09:00:00+00:00", "end": "2026-12-03T10:00:00+00:00"},
    ]

    async def get_events(call):
        return {"calendar.family": {"events": events}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    facts = await gather_briefing(hass, rt)
    assert facts["calendar_next_24h"] == [
        "All day (today, all day)", "Appointment (today at 12:00 until 13:00)",
        "Tomorrow (tomorrow at 07:00 until 07:30)",
    ]
    assert "Appointment" in plain_briefing(facts)
    voice = await async_calendar_events(hass, ["calendar.family"], days=1)
    assert [e["what"] for e in voice["events"]] == ["All day", "Appointment"]
    clashes = await async_calendar_clashes(hass, ["calendar.family"])
    assert clashes["events"] == 2
    forecast = await rt.foresight.gather()
    assert forecast["calendar"] == ["07:00 Tomorrow"]
    with patch.object(type(rt.bins), "calendars", return_value=["calendar.family"]):
        assert await rt.bins.async_collection_tomorrow() is None
    assert await rt.alarms._fill_calendar("{tomorrow:calendar.family}", dt_util.now()) == "Tomorrow"


@pytest.mark.parametrize("unread", [None, {"error": "private provider detail"}, {"events": None},
                                    {"events": [None, {"start": "bad-date"}]}])
async def test_partial_calendar_response_keeps_evidence_and_warns_without_private_details(hass, freezer, unread):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component
    from custom_components.sentient.calendar_window import INCOMPLETE_CALENDARS
    from custom_components.sentient.instant import async_answer

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-11-26T08:00:00+00:00")
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "briefing_sections": ["calendar"], "instant_answers": True,
        "briefing_calendars": ["calendar.family", "calendar.second", "calendar.private"], "calendar_clashes": True,
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    for entity_id in ("calendar.family", "calendar.second", "calendar.private"):
        hass.states.async_set(entity_id, "off")
        async_expose_entity(hass, "conversation", entity_id, entity_id != "calendar.private")
    events = [
        {"summary": "Appointment", "start": "2026-11-26T12:00:00+00:00", "end": "2026-11-26T13:00:00+00:00"},
        {"summary": "Visit", "start": "2026-11-26T12:30:00+00:00", "end": "2026-11-26T13:30:00+00:00"},
        {"summary": "Outside window", "start": "2026-12-03", "end": "2026-12-04"},
    ]
    calls = []

    async def get_events(call):
        calls.append(call.data["entity_id"])
        result = {"calendar.family": {"events": events}, "calendar.private": {"events": [
            {"summary": "Secret", "start": "2026-11-26", "end": "2026-11-27"}]}}
        if unread is not None:
            result["calendar.second"] = unread
        return result

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    readable = lambda cal: cal != "calendar.private"  # noqa: E731
    calendars = ["calendar.family", "calendar.second"]
    facts = await gather_briefing(hass, rt, readable=readable)
    assert facts["calendar_coverage"] == "partial" and facts["calendar_note"] == INCOMPLETE_CALENDARS
    assert len(facts["calendar_next_24h"]) == 2 and len(facts["calendar_clashes"]) == 1
    assert INCOMPLETE_CALENDARS in plain_briefing(facts)
    found = await async_calendar_events(hass, calendars, days=1)
    assert found["coverage"] == "partial" and found["note"] == INCOMPLETE_CALENDARS
    assert [e["what"] for e in found["events"]] == ["Appointment", "Visit"]
    clashes = await async_calendar_clashes(hass, calendars)
    assert clashes["coverage"] == "partial" and len(clashes["clashes"]) == 1
    reply = await async_answer(hass, rt, "What's on my calendar today?", None)
    assert "Appointment" in reply and INCOMPLETE_CALENDARS in reply
    assert len(calls) == 4 and all(set(ids) == set(calendars) for ids in calls)
    assert not any(secret in str((facts, found, clashes, reply)) for secret in
                   ("Secret", "calendar.private", "private provider detail", "calendar.second"))

    # Even with no known events or clashes, the incomplete result must not say all clear.
    events.clear()
    reply = await async_answer(hass, rt, "What's on my calendar today?", None)
    assert reply == INCOMPLETE_CALENDARS
    clashes = await async_calendar_clashes(hass, calendars)
    assert clashes["clashes"] == [] and clashes["coverage"] == "partial" and clashes["note"] == INCOMPLETE_CALENDARS


async def test_empty_calendar_response_is_distinct_from_no_usable_response(hass, freezer):
    from custom_components.sentient.calendar_window import INCOMPLETE_CALENDARS
    from custom_components.sentient.phrases import async_load, translate

    result = {}
    calls = []

    async def get_events(call):
        calls.append(call.data)
        return result

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    calendars = ["calendar.family"]
    missing = await async_calendar_events(hass, calendars, days=1)
    assert missing["events"] == [] and missing["coverage"] == "unavailable" and missing["note"] == INCOMPLETE_CALENDARS
    result["calendar.family"] = {"events": []}
    empty = await async_calendar_events(hass, calendars, days=1)
    assert empty["events"] == [] and empty["coverage"] == "complete" and empty["note"] == "Nothing on in that time."
    assert len(calls) == 2
    # A malformed row must not discard a good row from the same calendar.
    now = dt_util.now()
    result["calendar.family"] = {"events": [
        {"summary": "Known event", "start": (now + timedelta(minutes=10)).isoformat(),
         "end": (now + timedelta(minutes=20)).isoformat()},
        {"summary": "Broken date", "start": "bad"},
    ]}
    partial = await async_calendar_events(hass, calendars, days=1)
    assert partial["coverage"] == "partial" and [e["what"] for e in partial["events"]] == ["Known event"]

    async def failed(call):
        raise RuntimeError("private error detail")

    hass.services.async_register("calendar", "get_events", failed, supports_response=SupportsResponse.ONLY)
    unavailable = await async_calendar_clashes(hass, calendars)
    assert unavailable["coverage"] == "unavailable" and unavailable["note"] == INCOMPLETE_CALENDARS
    assert "private error detail" not in str(unavailable)
    await async_load(hass, "pl")
    assert translate(INCOMPLETE_CALENDARS, "pl") != INCOMPLETE_CALENDARS
