"""The actual Assist intent pipeline and retained, attribute-bearing Recorder rows."""
import asyncio
from datetime import datetime, time, timedelta, timezone
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.recorder import get_instance
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import room_heating_history as heating
from tests.test_guarded_command_reply import assist  # noqa: F401

QUESTION = "Why was the living room cold this morning?"
LIVING = "climate.living_room"
TEMP = "sensor.living_temperature"
BEDROOM = "climate.bedroom"
BED_TEMP = "sensor.bedroom_temperature"


def register(hass, area, entity_id, domain, *, exposed=True, unique_id=None):
    reg = entity_registry.async_get(hass)
    oid = entity_id.split(".", 1)[1]
    entry = reg.async_get_or_create(domain, "test", unique_id or oid, suggested_object_id=oid)
    assert entry.entity_id == entity_id
    reg.async_update_entity(entity_id, area_id=area.id)
    async_expose_entity(hass, "conversation", entity_id, exposed)


def configure(hass, rt):
    areas = area_registry.async_get(hass)
    living = areas.async_get_or_create("Living room")
    bedroom = areas.async_get_or_create("Bedroom")
    for area, entity in ((living, LIVING), (living, TEMP), (bedroom, BEDROOM), (bedroom, BED_TEMP)):
        register(hass, area, entity, entity.split(".")[0])
    for area, sensor in ((living, TEMP), (bedroom, BED_TEMP)):
        temperature(hass, sensor, "unknown")
        areas.async_update(area.id, temperature_entity_id=sensor)
    rt.options.update(room_heating_history=True, heating_entities=[LIVING, BEDROOM], temperature_unit="celsius")
    return living, bedroom


def thermostat(hass, entity, current, target, action=None, mode="heat", **extra):
    attrs = {"current_temperature": current, "temperature": target, **extra}
    if action is not None:
        attrs["hvac_action"] = action
    hass.states.async_set(entity, mode, attrs)


def temperature(hass, entity, value, unit="°C", **extra):
    attrs = {"device_class": "temperature", **extra}
    if unit is not None:
        attrs["unit_of_measurement"] = unit
    hass.states.async_set(entity, str(value), attrs)


def morning(freezer):
    # Always after this test Recorder's start, independent of the wall clock.
    local = dt_util.now()
    day = local.date() + timedelta(days=1)
    at = dt_util.as_utc(datetime.combine(day, time(6), local.tzinfo))
    freezer.move_to(at)
    return at


@pytest.mark.parametrize("text", [
    QUESTION, "Why was the bedroom chilly yesterday morning?",
    "Why was Living Room too cold this morning?",
    "Why was it cold in the living room this morning?", "Why was it so chilly in the bedroom yesterday morning?",
])
def test_exact_named_morning_grammar(text):
    assert heating.requested(text)


@pytest.mark.parametrize("text", [
    "Why is it cold?", "Why was it cold this morning?", "Why was it cold here this morning?",
    "Why was the living room and kitchen cold this morning?", "Why was the living room cold?",
    "Why was the living room cold last week?", "Why was the living room cold this morning and start heating it",
])
def test_no_broader_or_action_requests(text):
    assert heating.requested(text) is None


async def test_real_assist_samples_two_distinct_rooms_and_attribute_only_actions(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, actions, _, _, rt = assist
    configure(hass, rt)
    start = morning(freezer)
    # Two changes of HVAC action, with mode always 'heat'. A mode-only
    # history query would miss the heating and target reports.
    thermostat(hass, LIVING, 16, 20, "idle")
    temperature(hass, TEMP, 16)
    thermostat(hass, BEDROOM, 30, 32, "heating")
    temperature(hass, BED_TEMP, 30)
    freezer.move_to(start + timedelta(minutes=10))
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16.5)
    freezer.move_to(start + timedelta(minutes=20))
    thermostat(hass, LIVING, 64.4, 68, "heating")  # no historic thermostat unit; do not combine numbers
    temperature(hass, TEMP, 64.4, "°F")  # explicit unit is safe to convert
    freezer.move_to(start + timedelta(minutes=23))
    thermostat(hass, LIVING, None, None, mode="unavailable")
    temperature(hass, TEMP, "unavailable")
    freezer.move_to(start + timedelta(minutes=25))
    temperature(hass, TEMP, 99, None)  # recorded value without a unit is unusable
    freezer.move_to(start + timedelta(minutes=40))
    temperature(hass, TEMP, 28)  # future record outside the requested elapsed window
    thermostat(hass, LIVING, 99, 100, "heating")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=30))
    context = Context(user_id=hass_admin_user.id)
    service_calls = []
    stop = hass.bus.async_listen(EVENT_CALL_SERVICE, service_calls.append)
    meter_before = rt.ai.service_attempts
    said, listen, _ = await turn(QUESTION, context=context)
    assert "16.0°C" in said and "18.0°C" in said
    assert f"heating action at {heating._clock(start + timedelta(minutes=20))}" in said
    assert "idle or off action" in said and "below its setpoint" in said
    assert "historical thermostat temperature unit is not verified" in said
    assert "missing, invalid, unavailable or conflicting" in said
    assert "not complete coverage or proof" in said and "Contacts and past schedules were not checked" in said
    assert all(w not in said for w in ("30.0°C", "28.0°C", "99.0", "64.4", "68.0", BEDROOM))
    assert not listen
    provider.assert_not_awaited()
    said, listen, _ = await turn("Why was the bedroom cold this morning?", context=context)
    assert "30.0°C" in said and "16.0°C" not in said
    assert not listen
    provider.assert_not_awaited()
    assert not actions and not service_calls and rt.ai.service_attempts == meter_before
    stop()


async def test_target_and_mode_are_not_runtime_and_current_schedule_is_not_history(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    at = morning(freezer)
    thermostat(hass, LIVING, None, 21)
    # No room sensor in history: don't use current thermostat setpoint as its reading.
    temperature(hass, TEMP, "unknown")
    await async_wait_recording_done(hass)
    freezer.move_to(at + timedelta(minutes=10))
    said, listen, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "Heat mode was recorded" in said and "A setpoint was recorded" in said
    assert "No explicit heating-action report" in said
    assert "no comparable temperature reading" in said
    assert "No usable observations" in said
    assert "21°C" not in said and "21.0" not in said
    assert not listen
    provider.assert_not_awaited()


@pytest.mark.parametrize("problem", ["no_configured_thermostat", "duplicate_thermostat", "hidden", "unexposed",
                                     "private_target", "alias_collision", "no_user", "permission", "guest", "private_input"])
async def test_denied_or_ambiguous_room_is_not_queried(hass, assist, hass_admin_user, problem):
    turn, provider, _, _, _, rt = assist
    living, bedroom = configure(hass, rt)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    context = Context(user_id=hass_admin_user.id)
    device = "test_speaker"
    expected = heating.ACCESS
    if problem == "no_configured_thermostat":
        rt.options["heating_entities"] = []
    elif problem == "duplicate_thermostat":
        dup = "climate.unexposed_second"
        register(hass, living, dup, "climate", exposed=False)
        thermostat(hass, dup, 12, 20, "heating")
        rt.options["heating_entities"].append(dup)
    elif problem == "hidden":
        entity_registry.async_get(hass).async_update_entity(LIVING, hidden_by=entity_registry.RegistryEntryHider.USER)
    elif problem == "unexposed":
        async_expose_entity(hass, "conversation", LIVING, False)
    elif problem == "private_target":
        rt.profiles.for_area = lambda area: {"private": True} if area == living.id else None
    elif problem == "alias_collision":
        area_registry.async_get(hass).async_update(bedroom.id, aliases={"living room"})
    elif problem == "no_user":
        # No user and no speaker (a script, Alexa, a chat bot): refused, and told why. A speaker is covered below.
        context, device = Context(), None
        expected = heating.SIGNED_OUT
    elif problem == "guest":
        rt.speech.guest_mode = True
        expected = heating.PRIVATE
    elif problem == "private_input":
        rt.profiles.for_device = lambda _: {"private": True}
        expected = heating.PRIVATE
    with patch.object(heating, "_read", new_callable=AsyncMock) as read:
        if problem == "permission":
            with patch.object(heating, "_entity_read_permission", new=AsyncMock(return_value=lambda eid: eid != LIVING)):
                said, listen, _ = await turn(QUESTION, context=context)
        else:
            said, listen, _ = await turn(QUESTION, context=context, device=device)
        read.assert_not_awaited()
    assert said == expected and not listen
    provider.assert_not_awaited()


@pytest.mark.parametrize("change", ["sensor_exposure", "thermostat_exposure", "guest", "privacy_epoch",
                                     "option", "area", "permission", "removed"])
async def test_recheck_all_sources_and_privacy_after_a_read(hass, assist, hass_admin_user, freezer, change):
    turn, provider, _, _, _, rt = assist
    living, bedroom = configure(hass, rt)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    at = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    freezer.move_to(at + timedelta(minutes=10))
    permitted = True
    started, finish = asyncio.Event(), asyncio.Event()

    async def read(_hass, entity, start, end):
        started.set()
        await finish.wait()
        return heating.Read(None, None, (heating.Report(at, "heat", {"hvac_action": "heating"}),), None)

    with patch.object(heating, "_read", side_effect=read),             patch.object(heating, "_entity_read_permission", new=AsyncMock(side_effect=lambda *_: lambda eid: permitted)):
        task = asyncio.create_task(turn(QUESTION, context=Context(user_id=hass_admin_user.id)))
        await asyncio.wait_for(started.wait(), 1)
        if change == "sensor_exposure":
            async_expose_entity(hass, "conversation", TEMP, False)
        elif change == "thermostat_exposure":
            async_expose_entity(hass, "conversation", LIVING, False)
        elif change == "guest":
            rt.speech.guest_mode = True
        elif change == "privacy_epoch":
            rt.speech._privacy_generation += 1
        elif change == "option":
            rt.options["room_heating_history"] = False
        elif change == "area":
            entity_registry.async_get(hass).async_update_entity(TEMP, area_id=bedroom.id)
        elif change == "removed":
            hass.states.async_remove(LIVING)
        else:
            permitted = False
        finish.set()
        said, listen, _ = await task
    assert said == (heating.PRIVATE if change in ("guest", "privacy_epoch", "option") else heating.ACCESS)
    assert not listen
    provider.assert_not_awaited()


async def test_existing_session_owner_not_reused_opt_out_and_other_question(hass, assist, hass_admin_user, freezer):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    alice = Context(user_id=hass_admin_user.id)
    bob = await hass.auth.async_create_user("Another test admin", group_ids=[GROUP_ID_ADMIN])
    _, _, cid = await turn("Tell me something about birds.", "Birds have feathers.", context=alice)
    with patch.object(heating, "_read", new_callable=AsyncMock) as read:
        said, listen, _ = await turn(QUESTION, context=Context(user_id=bob.id), cid=cid)
        assert "Start a fresh conversation" in said and not listen
        provider.assert_not_awaited()
        read.assert_not_awaited()
        rt.options["room_heating_history"] = False
        said, _, _ = await turn(QUESTION, "Original provider route.", context=alice)
        assert "Original provider route" in said
        provider.assert_awaited_once()
        read.assert_not_awaited()
        rt.options["room_heating_history"] = True
        # No named room: said locally and honestly, rather than left to the voice model to guess (11 Dec).
        said, _, _ = await turn("Why was it cold this morning?", "Which room do you mean?", context=alice)
        assert said == heating.INCOMPLETE
        provider.assert_not_awaited()
        read.assert_not_awaited()


@pytest.mark.parametrize("day,hours", [(datetime(2026, 3, 29), 11), (datetime(2026, 10, 25), 13)])
def test_local_morning_dst_and_elapsed_window(day, hours):
    zone = ZoneInfo("Europe/London")
    with patch.object(dt_util, "DEFAULT_TIME_ZONE", zone):
        noon = day.replace(hour=12, tzinfo=zone).astimezone(timezone.utc)
        start, end = heating.window_bounds("this morning", noon + timedelta(hours=2))
        assert (end - start).total_seconds() == hours * 3600
        assert dt_util.as_local(start).hour == 0 and dt_util.as_local(end).hour == 12
        elapsed = start + timedelta(hours=3)
        assert heating.window_bounds("this morning", elapsed) == (start, elapsed)
        assert heating.window_bounds("yesterday morning", noon + timedelta(days=1)) == (start, end)


async def test_completed_window_excludes_afternoon_and_yesterday_routes_correctly(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    at = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "idle")
    temperature(hass, TEMP, 15)
    freezer.move_to(at + timedelta(hours=7))
    thermostat(hass, LIVING, 25, 27, "heating")
    temperature(hass, TEMP, 25)
    await async_wait_recording_done(hass)
    freezer.move_to(at + timedelta(days=1, hours=2))
    said, listen, _ = await turn("Why was the living room cold yesterday morning?", context=Context(user_id=hass_admin_user.id))
    assert "15.0°C" in said and "25.0°C" not in said and "reported heating action" not in said
    assert "12:00:00" in said
    assert not listen
    provider.assert_not_awaited()


@pytest.mark.parametrize("missing", ["without_recorder", "sensor_not_configured", "sensor_ambiguous"])
async def test_no_guessed_or_unavailable_sensor_reports(hass, assist, hass_admin_user, freezer, missing):
    turn, provider, _, _, _, rt = assist
    living, _ = configure(hass, rt)
    at = morning(freezer)
    temperature(hass, TEMP, 16)
    thermostat(hass, LIVING, 16, 20, "heating")
    freezer.move_to(at + timedelta(minutes=10))
    if missing == "sensor_not_configured":
        area_registry.async_get(hass).async_update(living.id, temperature_entity_id=None)
    elif missing == "sensor_ambiguous":
        # The same sensor selected in two areas is not evidence of one room.
        bedroom = area_registry.async_get(hass).async_get_area_by_name("Bedroom")
        area_registry.async_get(hass).async_update(bedroom.id, temperature_entity_id=TEMP)
    with patch.object(heating, "_read", wraps=heating._read) as read:
        said, listen, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "Recorder is unavailable or this source is not recorded" in said
    if missing != "without_recorder":
        assert "No single configured, authorised room temperature sensor" in said
        assert read.await_count == 1
    else:
        assert read.await_count == 2
    assert "16.0°C" not in said and "99" not in said and not listen
    provider.assert_not_awaited()


async def test_attribute_rows_are_bounded_and_conflicts_are_not_heating(
    recorder_mock, hass, assist, hass_admin_user, freezer, monkeypatch,
):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    at = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "heating", mode="off")  # conflicting report
    temperature(hass, TEMP, 16)
    freezer.move_to(at + timedelta(minutes=5))
    thermostat(hass, LIVING, 16, 21, "idle", mode="heat")
    temperature(hass, TEMP, 17)
    await async_wait_recording_done(hass)
    freezer.move_to(at + timedelta(minutes=10))
    ctx = Context(user_id=hass_admin_user.id)
    said, _, _ = await turn(QUESTION, context=ctx)
    assert "contradictory heat-action and mode report" in said
    assert "reported heating action at" not in said
    provider.assert_not_awaited()
    monkeypatch.setattr(heating, "MAX_ROWS", 1)
    said, _, _ = await turn(QUESTION, context=ctx)
    assert "Too many records in the window" in said
    assert not any(text in said for text in ("16.0°C", "17.0°C", "reported heating action", "setpoint was recorded"))
    provider.assert_not_awaited()


async def test_recreated_entity_is_not_given_the_previous_devices_history(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    living, _ = configure(hass, rt)
    at = morning(freezer)
    thermostat(hass, LIVING, 12, 21, "heating")
    temperature(hass, TEMP, 12)
    await async_wait_recording_done(hass)
    freezer.move_to(at + timedelta(hours=7))
    reg = entity_registry.async_get(hass)
    previous = reg.async_get(LIVING)
    reg.async_remove(LIVING)
    hass.states.async_remove(LIVING)
    await hass.async_block_till_done()
    register(hass, living, LIVING, "climate", unique_id="replacement_thermostat")
    current = reg.async_get(LIVING)
    assert current.id != previous.id and current.created_at >= at + timedelta(hours=7)
    thermostat(hass, LIVING, 25, 26, "idle")
    await async_wait_recording_done(hass)
    freezer.move_to(at + timedelta(hours=8))
    said, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "current source wasn't registered in the requested window" in said
    assert "reported heating action" not in said and "below its setpoint" not in said
    provider.assert_not_awaited()


@pytest.mark.parametrize("status", ["filtered", "disabled", "run_gap"])
async def test_recorder_boundaries_do_not_invent_missing_observations(
    recorder_mock, hass, assist, hass_admin_user, freezer, monkeypatch, status,
):
    turn, provider, actions, _, _, rt = assist
    configure(hass, rt)
    at = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    freezer.move_to(at + timedelta(minutes=5))
    thermostat(hass, LIVING, 18, 20, "idle")
    temperature(hass, TEMP, 18)
    await async_wait_recording_done(hass)
    freezer.move_to(at + timedelta(minutes=10))
    recorder = get_instance(hass)
    if status == "filtered":
        monkeypatch.setattr(recorder, "entity_filter", lambda entity: entity != TEMP)
    elif status == "disabled":
        monkeypatch.setattr(recorder, "enabled", False)
    else:
        monkeypatch.setattr(recorder.recorder_runs_manager, "_recording_start", at + timedelta(minutes=3))
    said, listen, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    if status in ("filtered", "disabled"):
        assert "Recorder is unavailable or this source is not recorded" in said
        assert "18.0°C" not in said
        assert ("reported heating action" in said) == (status == "filtered")
    elif status == "run_gap":
        assert "active Recorder run starts partway through the window" in said
        assert "18.0°C" in said and "16.0°C" not in said
        assert "reported heating action" not in said
    assert not listen and not actions
    provider.assert_not_awaited()


async def test_slow_recorder_has_a_bounded_local_reply_without_provider(
    recorder_mock, hass, assist, hass_admin_user, monkeypatch,
):
    # Do not freeze the event-loop clock for a real asyncio timeout test.
    turn, provider, actions, _, _, rt = assist
    configure(hass, rt)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    await async_wait_recording_done(hass)
    recorder = get_instance(hass)
    original = recorder.async_add_executor_job
    calls = []

    async def delayed(job, *params):
        if job is heating._recorded_updates:
            calls.append(params[1])
            await asyncio.Event().wait()
        return await original(job, *params)

    monkeypatch.setattr(recorder, "async_add_executor_job", delayed)
    monkeypatch.setattr(heating, "TIMEOUT", .01)
    # The civil-date boundaries are exercised independently. Here guarantee
    # a nonempty window in the current Recorder run at any wall-clock hour.
    monkeypatch.setattr(heating, "window_bounds", lambda _window, now: (now - timedelta(hours=1), now))
    said, listen, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "couldn't read this source's Recorder history" in said
    assert set(calls) == {LIVING, TEMP} and len(calls) == 2
    assert "16.0°C" not in said and "reported heating action" not in said
    assert not listen and not actions
    provider.assert_not_awaited()


async def test_heating_history_requires_a_user_even_from_speaker_shaped_assist(recorder_mock, hass, assist, hass_admin_user, freezer):
    """Signed-out speech remains private; signing in preserves the real Recorder answer."""
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    start = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "idle")
    temperature(hass, TEMP, 16)
    freezer.move_to(start + timedelta(minutes=10))
    thermostat(hass, LIVING, 16, 20, "heating")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=30))
    with patch.object(heating, "_read", new_callable=AsyncMock) as read:
        said, listen, _ = await turn(QUESTION, context=Context())
        assert said == heating.SIGNED_OUT and not listen
        read.assert_not_awaited()
    said, listen, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "Thermostat:" in said and "16.0°C" in said
    assert said not in (heating.PRIVATE, heating.SIGNED_OUT) and not listen
    provider.assert_not_awaited()
    # Private rooms and guests still win over the speaker.
    rt.speech.guest_mode = True
    said, _, _ = await turn(QUESTION, context=Context())
    assert said == heating.PRIVATE


async def test_an_open_question_does_not_block_the_next_history_question(recorder_mock, hass, assist, hass_admin_user, freezer):
    """11 Dec: after "What would you like to ask?" the same question got "Start a fresh conversation"."""
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    start = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=30))
    said, listen, cid = await turn("I wanna ask you something", "What would you like to ask?", context=Context(user_id=hass_admin_user.id))
    assert said == "What would you like to ask?" and listen
    said, listen, _ = await turn(QUESTION, cid=cid, context=Context(user_id=hass_admin_user.id))
    assert "Thermostat:" in said and "fresh conversation" not in said and not listen
    # A turn that really is mid-way (an action waiting for yes or no) still comes first, with an accurate reason.
    session, = [item for key, item in rt.sessions.items.items() if key[0] == cid]
    session.pending = {"summary": "Turn the lamp on"}
    said, _, _ = await turn(QUESTION, cid=cid, context=Context(user_id=hass_admin_user.id))
    assert said == "Finish the current request first, then ask again." and "fresh conversation" not in said


@pytest.mark.parametrize("text", [
    "Why was it cold this morning?", "Why is it so cold?", "Why was the living room cold last night?",
    "Why was the house freezing yesterday?", "Why is it cold here?",
])
async def test_heating_why_questions_the_lookup_cannot_take_are_not_guessed(hass, assist, text):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    said, listen, _ = await turn(text, context=Context())
    assert said == heating.INCOMPLETE and not listen
    provider.assert_not_awaited()


@pytest.mark.parametrize("text", ["Why is the pool so cold?", "Why was the oven hot this morning?"])
async def test_other_cold_questions_still_reach_the_voice(hass, assist, text):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    said, _, _ = await turn(text, "Probably not heated.", context=Context())
    assert said != heating.INCOMPLETE
    provider.assert_awaited()


async def test_the_guess_guard_is_part_of_the_opt_in_feature(hass, assist):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    rt.options["room_heating_history"] = False
    said, _, _ = await turn("Why was it cold this morning?", "I can't tell.", context=Context())
    assert said != heating.INCOMPLETE
    provider.assert_awaited()


async def test_compare_two_mornings_through_assist_without_inferring_cause(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, actions, _, _, rt = assist
    configure(hass, rt)
    yesterday = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "idle")
    freezer.move_to(yesterday + timedelta(minutes=10))
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    freezer.move_to(yesterday + timedelta(minutes=50))
    temperature(hass, TEMP, 99)  # outside the matched elapsed window
    today = yesterday + timedelta(days=1)
    freezer.move_to(today)
    thermostat(hass, LIVING, 18, 19, "idle")
    freezer.move_to(today + timedelta(minutes=5))
    thermostat(hass, LIVING, 18, 19, "heating")
    temperature(hass, TEMP, 18)
    await async_wait_recording_done(hass)
    freezer.move_to(today + timedelta(minutes=30))
    said, _, _ = await turn("Why did the living room heating come on earlier than yesterday?",
                            context=Context(user_id=hass_admin_user.id))
    assert "This morning" in said and "Yesterday morning" in said
    assert "16.0°C" in said and "18.0°C" in said and "99.0°C" not in said
    assert "first retained heating reports" in said and "aren't verified start times" in said
    assert "don't establish why" in said
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("text", [
    "Why did the heating come on earlier than yesterday?",
    "Compare kitchen and bedroom heating today with yesterday",
    "Compare bedroom heating today with yesterday and turn it on",
])
def test_comparison_does_not_infer_room_or_take_commands(text):
    assert heating.requested(text) is None


def test_unnamed_comparison_uses_safe_clarification(hass):
    assert heating.incomplete(hass, "Why did the heating come on earlier than yesterday?")


@pytest.mark.parametrize("text", [
    "Why has the living room been so cold today?",
    "Why was it so cold in the bedroom last night?",
    "Why's the bedroom so cold?",
])
async def test_unscoped_heating_questions_do_not_invent_schedule(hass, assist, text):
    turn, provider, actions, _, _, rt = assist
    configure(hass, rt)
    said, _, _ = await turn(text, "Your schedule was off overnight.")
    assert said == heating.INCOMPLETE
    provider.assert_not_awaited()
    assert not actions


@pytest.fixture(autouse=True)
def older_routes_alone(monkeypatch):
    """These cover the older exact lookups with "Counts and times from the records" switched off."""
    monkeypatch.setattr("custom_components.sentient.household_facts.DEFAULT", False)


HEATER = "climate.living_heater"
CENTRAL = "climate.central"


def central(hass, rt):
    """One thermostat in the hallway heats the house; the living room also has its own heater."""
    living, bedroom = configure(hass, rt)
    hall = area_registry.async_get(hass).async_get_or_create("Hallway")
    entity_registry.async_get(hass).async_remove(LIVING)
    hass.states.async_remove(LIVING)
    register(hass, hall, CENTRAL, "climate")
    register(hass, living, HEATER, "climate")
    rt.options["heating_entities"] = [CENTRAL]
    return living, hall


async def test_central_heating_and_the_rooms_own_heater_are_both_reported(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    central(hass, rt)
    start = morning(freezer)
    thermostat(hass, CENTRAL, 16, 20, "heating")
    thermostat(hass, HEATER, 15, 19, "off", mode="off")
    temperature(hass, TEMP, 15)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=10))
    said, listen, _ = await turn("Why was it cold in the living room this morning?",
                                 context=Context(user_id=hass_admin_user.id))
    assert "Central heating (thermostat in the Hallway): The thermostat reported heating action" in said
    assert "The room's own heater: The thermostat reported idle or off action" in said
    assert "15.0°C" in said and said.count("historical thermostat temperature unit") == 1
    assert not listen
    provider.assert_not_awaited()


@pytest.mark.parametrize("problem", ["unexposed", "private_thermostat_room", "private_room", "two_zones",
                                     "outdoor_room"])
async def test_central_heating_is_not_a_way_round_the_rules(hass, assist, hass_admin_user, problem):
    turn, provider, _, _, _, rt = assist
    living, hall = central(hass, rt)
    thermostat(hass, CENTRAL, 16, 20, "heating")
    if problem == "unexposed":
        async_expose_entity(hass, "conversation", CENTRAL, False)
    elif problem == "private_thermostat_room":
        rt.profiles.for_area = lambda area: {"private": True} if area == hall.id else None
    elif problem == "private_room":
        rt.profiles.for_area = lambda area: {"private": True} if area == living.id else None
    elif problem == "two_zones":
        rt.options["heating_entities"] = [CENTRAL, BEDROOM]
    else:
        rt.options["outdoor_areas"] = [living.id]
    with patch.object(heating, "_read", new_callable=AsyncMock) as read:
        said, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
        read.assert_not_awaited()
    assert said == heating.ACCESS
    provider.assert_not_awaited()


async def test_an_unexposed_room_heater_is_left_out_of_the_answer(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, _, _, _, _, rt = assist
    central(hass, rt)
    async_expose_entity(hass, "conversation", HEATER, False)
    start = morning(freezer)
    thermostat(hass, CENTRAL, 16, 20, "heating")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=10))
    said, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "Central heating" in said and "own heater" not in said
