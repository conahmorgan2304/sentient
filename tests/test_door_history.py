"""Retrieve contact history through Assist and the local Recorder database."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from freezegun import api as frozen_time
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.recorder import get_instance
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import door_history
from tests.test_guarded_command_reply import assist  # noqa: F401

METER = "binary_sensor.back_door"
ATTRS = {"friendly_name": "Back Door", "device_class": "door"}
LAST = "When did the back door open?"
COUNT = "How many times has the back door opened today?"


def contact(hass, value, *, entity=METER, exposed=True, **attrs):
    hass.states.async_set(entity, value, {**ATTRS, **attrs})
    async_expose_entity(hass, "conversation", entity, exposed)


@pytest.mark.parametrize("question", [LAST, "When did the Back Door last open?", "When did the back door open last?"])
def test_accept_clear_last_opening_phrasing(question):
    assert door_history.requested(question) == (False, "back door")


@pytest.mark.parametrize("question", [COUNT, "How many times did the back door open today?"])
def test_accept_clear_count_phrasing(question):
    assert door_history.requested(question) == (True, "back door")


@pytest.mark.parametrize("question", [
    "When did the back door open and who was there?", "How many times did the back door open yesterday?",
    "When did the back door or front door open?", "Open the back door", "Is the back door open?",
    "When did the back door open today with nobody home?", "How many times did the back door and front door open today?",
])
def test_leave_broader_requests_for_the_default_route(question):
    assert door_history.requested(question) is None


async def test_assist_reads_rapid_openings_from_local_recorder(recorder_mock, hass, assist, hass_admin_user, freezer):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    sequence = [
        (1, "off", {}), (2, "on", {}), (2.01, "on", {"battery": 77}),
        (2.02, "off", {}), (2.03, "on", {}), (3, "unknown", {}),
        (4, "on", {}), (5, "unavailable", {}), (6, "on", {}), (7, "off", {}),
    ]
    for offset, value, extra in sequence:
        freezer.move_to(now + timedelta(seconds=offset))
        contact(hass, value, **extra)
    await async_wait_recording_done(hass)
    freezer.move_to(now + timedelta(seconds=30))
    context = Context(user_id=hass_admin_user.id)
    calls = []
    stop = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    said, listen, _ = await turn(COUNT, context=context)
    assert said == "Home Assistant recorded 2 verified openings today. Part of the history is missing or unverified."
    assert not listen
    provider.assert_not_awaited()

    latest = dt_util.as_local(now + timedelta(seconds=2.03))
    said, _, _ = await turn(LAST, context=context)
    assert f"today at {latest:%H:%M:%S} {latest:%Z}" in said
    assert "latest opening I could verify" in said
    provider.assert_not_awaited()
    stop()
    assert not calls


async def test_first_open_and_restored_state_never_establish_a_transition(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    for offset, value, restored in [(1, "on", True), (2, "unknown", False), (3, "on", False)]:
        freezer.move_to(now + timedelta(seconds=offset))
        contact(hass, value, restored=restored)
    await async_wait_recording_done(hass)
    freezer.move_to(now + timedelta(seconds=30))
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert said.startswith("I couldn't verify any openings") and door_history.GAPS in said
    provider.assert_not_awaited()


@pytest.mark.parametrize("problem", ["guest", "anonymous", "denied", "duplicate", "ambiguous_room", "no_source"])
async def test_assist_does_not_read_or_guess_when_scope_is_invalid(
    hass, assist, hass_admin_user, problem, monkeypatch,
):
    from homeassistant.helpers import area_registry

    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    contact(hass, "off", exposed=problem != "denied")
    context = Context(user_id=hass_admin_user.id)
    expected = door_history.NO_ACCESS
    if problem == "guest":
        rt.speech.guest_mode = True
        expected = door_history.PRIVATE
    device = "test_speaker"
    if problem == "anonymous":
        # No Home Assistant user and no speaker (a script, Alexa, a chat bot) is still refused, and says why.
        context, device = Context(), None
        expected = door_history.SIGNED_OUT
    if problem == "duplicate":
        contact(hass, "off", entity="binary_sensor.duplicate_door", exposed=False)
    if problem == "ambiguous_room":
        area_registry.async_get(hass).async_create("Back Door")
    if problem == "no_source":
        expected = door_history.NO_SOURCE
    with patch.object(door_history, "_read_actual_contacts") as read:
        said, _, _ = await turn(COUNT, context=context, device=device)
        assert said == expected
        read.assert_not_called()
    provider.assert_not_awaited()


async def test_history_requires_a_user_even_from_speaker_shaped_assist(recorder_mock, hass, assist, hass_admin_user, freezer):
    """A speaker-shaped turn is not an authenticated user; the signed-in turn still reads Recorder."""
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    for offset, value in [(1, "off"), (2, "on"), (3, "off")]:
        freezer.move_to(now + timedelta(seconds=offset))
        contact(hass, value)
    await async_wait_recording_done(hass)
    freezer.move_to(now + timedelta(seconds=30))
    with patch.object(door_history, "read_contact_history") as read:
        said, listen, _ = await turn(COUNT, context=Context())
        assert said == door_history.SIGNED_OUT and not listen
        read.assert_not_called()
    said, listen, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert said.startswith("Home Assistant recorded 1 verified opening today")
    assert not listen
    provider.assert_not_awaited()
    # Guest mode still wins over the speaker, and says it is private, not that sign-in is needed.
    rt.speech.guest_mode = True
    said, _, _ = await turn(COUNT, context=Context())
    assert said == door_history.PRIVATE


@pytest.mark.parametrize("change", ["exposure", "privacy"])
async def test_access_is_checked_again_before_disclosing_a_slow_read(
    recorder_mock, hass, assist, hass_admin_user, change, monkeypatch,
):
    from unittest.mock import AsyncMock

    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    contact(hass, "off")
    recorder = get_instance(hass)
    original = recorder.async_add_executor_job
    went = asyncio.Event()
    release = asyncio.Event()

    async def delayed(job, *params):
        if getattr(job, "func", None) != door_history._read_actual_contacts:
            return await original(job, *params)
        went.set()
        await release.wait()
        return {}

    monkeypatch.setattr(recorder, "async_add_executor_job", AsyncMock(side_effect=delayed))
    task = asyncio.create_task(turn(COUNT, context=Context(user_id=hass_admin_user.id)))
    await asyncio.wait_for(went.wait(), 1)
    if change == "privacy":
        rt.speech.guest_mode = True
    else:
        async_expose_entity(hass, "conversation", METER, False)
    release.set()
    said, _, _ = await task
    assert said == (door_history.PRIVATE if change == "privacy" else door_history.NO_ACCESS)
    provider.assert_not_awaited()


@pytest.mark.parametrize("date,hours", [(datetime(2026, 3, 29), 23), (datetime(2026, 10, 25), 25)])
def test_civil_day_counts_with_dst_and_future_rows(date, hours):
    zone = ZoneInfo("Europe/London")
    wall = date.replace(tzinfo=zone)
    midnight = wall.astimezone(timezone.utc)
    end = (wall + timedelta(days=1)).astimezone(timezone.utc)
    assert (end - midnight).total_seconds() == hours * 3600

    def row(status, t):
        return SimpleNamespace(state=status, last_changed=t, attributes={})

    states = [row("off", midnight - timedelta(seconds=1)), row("on", midnight),
              row("off", end - timedelta(seconds=1)), row("on", end + timedelta(seconds=1))]
    result = door_history.observed(states, midnight, end, states[2], outside_run=False)
    assert (result.count, result.latest, result.gaps) == (1, midnight, True)


@pytest.mark.parametrize("disabled", [False, True])
async def test_disabled_or_filtered_recorder_never_supplies_a_count(
    recorder_mock, hass, assist, hass_admin_user, monkeypatch, disabled,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    contact(hass, "off")
    recorder = get_instance(hass)
    if disabled:
        monkeypatch.setattr(recorder, "enabled", False)
        assert recorder.recording  # a listener remains present while recording is disabled
    else:
        monkeypatch.setattr(recorder, "entity_filter", lambda entity: entity != METER)
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert said == door_history.NO_SOURCE
    provider.assert_not_awaited()


async def test_bounded_recorder_lookup_latency(recorder_mock, hass, assist, hass_admin_user, freezer):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    start = dt_util.utcnow()
    # A week of dense contact traffic represented by 600 state changes.
    for index in range(600):
        freezer.move_to(start + timedelta(minutes=15 * index))
        contact(hass, "off" if index % 2 == 0 else "on")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=15 * 600))
    context = Context(user_id=hass_admin_user.id)
    await turn(LAST, context=context)
    durations = []
    for _ in range(11):
        begin = frozen_time.real_perf_counter()
        said, _, _ = await turn(LAST, context=context)
        durations.append((frozen_time.real_perf_counter() - begin) * 1000)
        assert "latest opening I could verify" in said
        provider.assert_not_awaited()
    durations.sort()
    print(f"door history local Assist/SQLite, 600 changes, n=11, median={durations[5]:.1f} ms, max={durations[-1]:.1f} ms")


async def test_account_read_permission_is_needed_even_for_an_exposed_contact(
    hass, assist, hass_read_only_user, monkeypatch,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    contact(hass, "off")
    permissions = type(hass_read_only_user.permissions)
    original = permissions.check_entity

    def check(self, entity, policy):
        return False if entity == METER and policy == "read" else original(self, entity, policy)

    monkeypatch.setattr(permissions, "check_entity", check)
    with patch.object(door_history, "_read_actual_contacts") as read:
        said, _, _ = await turn(LAST, context=Context(user_id=hass_read_only_user.id))
    assert said == door_history.NO_ACCESS
    read.assert_not_called()
    provider.assert_not_awaited()


async def test_lookup_does_not_join_states_across_a_recorder_restart(
    recorder_mock, hass, assist, hass_admin_user, freezer, monkeypatch,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    freezer.move_to(now + timedelta(seconds=1))
    contact(hass, "off")
    await async_wait_recording_done(hass)
    run = get_instance(hass).recorder_runs_manager
    freezer.move_to(now + timedelta(seconds=2))
    monkeypatch.setattr(run, "_recording_start", dt_util.utcnow())
    freezer.move_to(now + timedelta(seconds=3))
    contact(hass, "on")
    await async_wait_recording_done(hass)
    freezer.move_to(now + timedelta(seconds=5))
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert "couldn't verify any" in said and door_history.GAPS in said
    provider.assert_not_awaited()


async def test_unretained_baseline_still_answers_from_actual_retained_changes(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    start = dt_util.utcnow()
    # The first retained row is open so its preceding state is unknowable.
    for seconds, state in [(1, "on"), (2, "off"), (3, "on")]:
        freezer.move_to(start + timedelta(seconds=seconds))
        contact(hass, state)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(seconds=5))
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert said == "Home Assistant recorded 1 verified opening today. Part of the history is missing or unverified."
    provider.assert_not_awaited()


async def test_timeout_does_not_fall_back_to_the_provider(recorder_mock, hass, assist, hass_admin_user, monkeypatch):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    contact(hass, "off")
    calls = 0

    async def delayed(job):
        nonlocal calls
        calls += 1
        await asyncio.Event().wait()

    monkeypatch.setattr(get_instance(hass), "async_add_executor_job", delayed)
    monkeypatch.setattr(door_history, "TIMEOUT", .01)
    said, _, _ = await turn(LAST, context=Context(user_id=hass_admin_user.id))
    assert said == door_history.NO_SOURCE and calls == 1
    provider.assert_not_awaited()


async def test_unhandled_history_uses_the_existing_path_and_allowing_instant_answers_is_required(
    hass, assist, hass_admin_user,
):
    turn, provider, _, _, _, rt = assist
    contact(hass, "off")
    ctx = Context(user_id=hass_admin_user.id)
    for enabled, text in [(False, LAST), (False, COUNT), (True, "How many times did the back door open yesterday?")]:
        rt.options["instant_answers"] = enabled
        with patch.object(door_history, "_read_actual_contacts") as read:
            await turn(text, "Please specify the time range.", context=ctx)
            read.assert_not_called()
        provider.assert_awaited_once()


async def test_first_open_after_entity_reappears_is_not_an_opening(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    start = dt_util.utcnow()
    freezer.move_to(start + timedelta(seconds=1))
    contact(hass, "off")
    freezer.move_to(start + timedelta(seconds=2))
    hass.states.async_remove(METER)
    freezer.move_to(start + timedelta(seconds=3))
    contact(hass, "on")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(seconds=5))
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert "couldn't verify any" in said and door_history.GAPS in said
    provider.assert_not_awaited()


@pytest.fixture(autouse=True)
def older_routes_alone(monkeypatch):
    """These cover the older exact lookups with "Counts and times from the records" switched off."""
    monkeypatch.setattr("custom_components.sentient.household_facts.DEFAULT", False)


@pytest.mark.parametrize("status", ["off", "unknown", "unavailable"])
async def test_actual_long_quiet_contact_first_opening(
    recorder_mock, hass, assist, hass_admin_user, freezer, status,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    freezer.move_to(now + timedelta(seconds=1))
    contact(hass, status)
    await async_wait_recording_done(hass)
    opened = now + door_history.LOOKBACK + timedelta(hours=1)
    freezer.move_to(opened)
    contact(hass, "on")
    await async_wait_recording_done(hass)
    freezer.move_to(opened + timedelta(seconds=30))
    ctx = Context(user_id=hass_admin_user.id)
    said, _, _ = await turn(COUNT, context=ctx)
    if status == "off":
        assert "Home Assistant recorded 1 verified opening today" in said
        assert door_history.GAPS not in said
    else:
        assert "couldn't verify any" in said and door_history.GAPS in said
    said, _, _ = await turn(LAST, context=ctx)
    if status == "off":
        local = dt_util.as_local(opened)
        assert f"today at {local:%H:%M:%S} {local:%Z}" in said
    else:
        assert "couldn't verify a last opening" in said
    provider.assert_not_awaited()


async def test_ambiguous_retained_prior_timestamp_cannot_establish_first_opening(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    freezer.move_to(now + timedelta(seconds=1))
    # Multiple observations at exactly the same timestamp are not ordered proof.
    for state in ("off", "on", "off"):
        contact(hass, state)
    await async_wait_recording_done(hass)
    first = now + door_history.LOOKBACK + timedelta(hours=1)
    for offset, state in [(0, "on"), (1, "off"), (2, "on")]:
        freezer.move_to(first + timedelta(seconds=offset))
        contact(hass, state)
    await async_wait_recording_done(hass)
    freezer.move_to(first + timedelta(seconds=30))
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert "1 verified opening today" in said and door_history.GAPS in said
    provider.assert_not_awaited()


async def test_actual_boundary_opening_not_replaced_by_a_rewritten_timestamp(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    freezer.move_to(now + timedelta(seconds=1))
    contact(hass, "off")
    opened = now + timedelta(hours=1)
    freezer.move_to(opened)
    contact(hass, "on")
    await async_wait_recording_done(hass)
    freezer.move_to(opened + door_history.LOOKBACK)
    said, _, _ = await turn(LAST, context=Context(user_id=hass_admin_user.id))
    local = dt_util.as_local(opened)
    assert f"on {local:%d %B} at {local:%H:%M:%S} {local:%Z}" in said
    provider.assert_not_awaited()


async def test_attribute_only_observation_cannot_create_opening_after_restart(
    recorder_mock, hass, assist, hass_admin_user, freezer, monkeypatch,
):
    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    freezer.move_to(now + timedelta(seconds=1))
    contact(hass, "off")
    await async_wait_recording_done(hass)
    run = get_instance(hass).recorder_runs_manager
    freezer.move_to(now + timedelta(seconds=2))
    monkeypatch.setattr(run, "_recording_start", dt_util.utcnow())
    freezer.move_to(now + timedelta(seconds=3))
    contact(hass, "off", battery=80)
    await async_wait_recording_done(hass)
    opened = now + door_history.LOOKBACK + timedelta(hours=1)
    freezer.move_to(opened)
    contact(hass, "on")
    await async_wait_recording_done(hass)
    freezer.move_to(opened + timedelta(seconds=30))
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert "couldn't verify any" in said and door_history.GAPS in said
    provider.assert_not_awaited()


async def test_new_contact_registration_cannot_borrow_old_entity_baseline(
    recorder_mock, hass, assist, hass_admin_user, freezer, monkeypatch,
):
    from attr import evolve
    from homeassistant.helpers import entity_registry

    turn, provider, _, _, _, rt = assist
    rt.options["instant_answers"] = True
    now = dt_util.utcnow()
    registry = entity_registry.async_get(hass)
    old_entry = registry.async_get_or_create(
        "binary_sensor", "zha", "old-source-contact", suggested_object_id="back_door",
    )
    assert old_entry.entity_id == METER
    freezer.move_to(now + timedelta(seconds=1))
    contact(hass, "off")
    await async_wait_recording_done(hass)
    freezer.move_to(now + timedelta(seconds=2))
    # Represent a re-registration using the same entity identifier, without
    # introducing a synthetic removal event into the retained Recorder fixture.
    new_entry = evolve(old_entry, unique_id="new-source-contact", created_at=dt_util.utcnow())
    original_get = registry.async_get
    monkeypatch.setattr(registry, "async_get", lambda entity: new_entry if entity == METER else original_get(entity))
    opened = now + door_history.LOOKBACK + timedelta(hours=1)
    freezer.move_to(opened)
    contact(hass, "on")
    await async_wait_recording_done(hass)
    freezer.move_to(opened + timedelta(seconds=30))
    said, _, _ = await turn(COUNT, context=Context(user_id=hass_admin_user.id))
    assert "couldn't verify any" in said and door_history.GAPS in said
    provider.assert_not_awaited()
