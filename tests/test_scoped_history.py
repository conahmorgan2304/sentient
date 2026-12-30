"""Exercise the same scoped evidence path through Assist and the tool API."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from freezegun import api as frozen_time
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.recorder import get_instance
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import door_history, scoped_history
from custom_components.sentient.focus import current_request
from custom_components.sentient.llm_api import UnifiedEvidenceTool
from tests.test_camera_reply_rewind import CAMERA, camera_home  # noqa: F401
from tests.test_door_history import METER, contact
from tests.test_guarded_command_reply import assist  # noqa: F401

QUESTION = "What happened with the back door in the last hour?"
CAMERA_QUESTION = "What happened on the Garden camera today?"


@pytest.mark.parametrize("text", [
    "What happened today?", "What happened in the garden today?", "And yesterday?",
    "What happened with the back door and the gate today?",
    "What happened with the back door today and explain why?",
    "What happened on the Garden camera five days ago?",
    "What happened with the boiler today?", "What happened on the thermostat today?",
])
def test_broader_or_ambiguous_phrases_stay_on_normal_route(text):
    assert scoped_history.requested(text) is None


async def _wired_house(hass, freezer, rt):
    rt.options.update(unified_evidence=True, house_ledger=True, instant_answers=True)
    await rt.brain.ledger.async_start()
    start = dt_util.utcnow()
    # Timed fixture, including an unexposed other contact and an attribute
    # change. Only the exact target should contribute evidence.
    for offset, state in [(1, "off"), (2, "on"), (3, "off")]:
        freezer.move_to(start + timedelta(seconds=offset))
        contact(hass, state)
        contact(hass, state, entity="binary_sensor.other_door", exposed=False, friendly_name="Other door")
    rt.timeline.add("noticed", "Private report about the named contact", "Person X", entity_id=METER,
                    decision={"kind": "unexplained_change", "evidence": ["Do not repeat this private evidence"]})
    rt.timeline.add("noticed", "Unrelated private text", entity_id="binary_sensor.other_door",
                    decision={"kind": "unexplained_change"})
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(seconds=7))
    return start


async def test_real_assist_read_uses_exact_recorder_and_ledger_sources_without_model_or_writes(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    await _wired_house(hass, freezer, rt)
    context = Context(user_id=hass_admin_user.id)
    calls = []
    stop = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    # Compare the same question with the opt-in off and on. The fixture uses a
    # scripted provider so it is a call count, not a provider latency claim.
    rt.options["unified_evidence"] = False
    await turn(QUESTION, "I need to consult the house history.", context=context)
    provider.assert_awaited_once()
    rt.options["unified_evidence"] = True
    with (patch.object(rt.brain.ledger, "async_flush", new_callable=AsyncMock) as flush,
          patch.object(door_history, "_read_actual_contacts", wraps=door_history._read_actual_contacts) as read):
        spoken, listen, _ = await turn(QUESTION, context=context)
        flush.assert_not_called()
        read.assert_called_once()
    assert not listen
    provider.assert_not_awaited()
    assert not calls
    stop()
    assert spoken.count("Recorder and the house ledger agree") == 2
    assert "contact opened" in spoken and "contact closed" in spoken
    assert "Timeline noted a change" in spoken and "complete coverage" in spoken
    assert all(word not in spoken for word in ("Other door", "Person X", "private"))
    # #386 stays on the exact last-opening route.
    answer, _, _ = await turn("When did the back door open?", context=context)
    assert "latest opening I could verify" in answer
    provider.assert_not_awaited()


async def test_conflicting_ledger_record_is_withheld_at_the_same_timestamp(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    start = await _wired_house(hass, freezer, rt)
    ts = (start + timedelta(seconds=2)).timestamp()
    rt.brain.ledger.record({"ts": ts, "entity": METER, "old": "on", "new": "off", "who": "Private person"})
    spoken, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "disagree about a change" in spoken and "contact opened" not in spoken
    assert "contact closed" in spoken and "Private person" not in spoken
    provider.assert_not_awaited()


@pytest.mark.parametrize("mode", ["unavailable", "empty", "only_ledger"])
async def test_missing_sources_and_empty_results_do_not_claim_nothing_happened(
    hass, assist, hass_admin_user, mode,
):
    turn, provider, _, _, _, rt = assist
    rt.options["unified_evidence"] = True
    contact(hass, "off")
    report = (None, None, None)
    if mode == "empty":
        recorder = get_instance(hass) if "recorder" in hass.config.components else None
        report = (recorder, dt_util.utcnow(), [])
    now = dt_util.utcnow().timestamp()
    ledger = [{"entity": METER, "ts": now - 2, "old": "off", "new": "on"}] if mode == "only_ledger" else None
    with (patch.object(scoped_history, "_recorder_rows", new_callable=AsyncMock, return_value=report),
          patch.object(scoped_history, "ledger_rows", new_callable=AsyncMock, return_value=ledger)):
        spoken, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert "no openings" not in spoken and "nothing happened" not in spoken
    assert "couldn't verify" in spoken and "contact opened" not in spoken
    provider.assert_not_awaited()


@pytest.mark.parametrize("change", ["guest", "exposure", "unified_setting"])
async def test_scope_is_checked_again_after_read(hass, assist, hass_admin_user, change):
    turn, provider, _, _, _, rt = assist
    rt.options["unified_evidence"] = True
    contact(hass, "off")

    async def changed(*args):
        if change == "guest":
            rt.speech.guest_mode = True
        elif change == "unified_setting":
            rt.options["unified_evidence"] = False
        else:
            async_expose_entity(hass, "conversation", METER, False)
        return None, None, None

    with patch.object(scoped_history, "_recorder_rows", side_effect=changed):
        spoken, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert spoken == (scoped_history.ACCESS if change == "exposure" else scoped_history.PRIVATE)
    provider.assert_not_awaited()


async def test_signed_in_required_and_foreign_place_does_not_fall_through(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    rt.options["unified_evidence"] = True
    contact(hass, "off")
    spoken, _, _ = await turn(QUESTION, device=None)
    assert spoken == scoped_history.SIGNED_OUT
    provider.assert_not_awaited()
    # A speaker-shaped request does not grant permission to read historical records.
    with patch.object(scoped_history, "_recorder_rows", new_callable=AsyncMock) as read:
        spoken, _, _ = await turn(QUESTION)
        assert spoken == scoped_history.SIGNED_OUT
        read.assert_not_awaited()
    provider.assert_not_awaited()
    contact(hass, "off", entity="binary_sensor.unexposed_twin", exposed=False)
    spoken, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert spoken == scoped_history.ACCESS
    provider.assert_not_awaited()


async def test_tool_mode_binds_its_scope_to_the_current_question(hass, assist, hass_admin_user):
    _, _, _, _, _, rt = assist
    rt.options["unified_evidence"] = True
    contact(hass, "off")
    tool = UnifiedEvidenceTool()
    context = SimpleNamespace(context=Context(user_id=hass_admin_user.id), device_id=None)
    with patch.object(UnifiedEvidenceTool, "async_scoped", new_callable=AsyncMock, return_value={"scope": "door"}) as read:
        token = current_request.set("What happened in the garden?")
        try:
            # a question it doesn't fit gets the ordinary look-up, never the scoped one for a device the AI chose
            ordinary = await tool.async_call(hass, SimpleNamespace(
                tool_args={"scoped": True, "what": "Back Door", "hours": 12.0}), context)
            ordinary = getattr(ordinary, "data", ordinary)
            assert "scope" not in ordinary and ordinary["sources"]["timeline"]["available"]
            read.assert_not_called()
        finally:
            current_request.reset(token)
        token = current_request.set(QUESTION)
        try:
            out = await tool.async_call(hass, SimpleNamespace(tool_args={"scoped": True, "what": "Unrelated door"}), context)
            assert getattr(out, "data", out)["scope"] == "door"
            assert read.await_args.args[-1] == ("door", "back door", "last_hour")
        finally:
            current_request.reset(token)


async def test_camera_evidence_reads_only_timed_visible_metadata(hass, camera_home, hass_admin_user, monkeypatch):
    turn, provider, rt = camera_home
    rt.options.update(unified_evidence=True, security_event_evidence=True, security_event_hidden_zones=["garden/hide"])
    events = rt.security_events
    events.options = rt.options
    monkeypatch.setattr(events, "cameras", lambda: {"garden", "other"})
    start = scoped_history.window_bounds("today", dt_util.utcnow())[0].timestamp()
    now = dt_util.utcnow().timestamp()
    visible = max(start + .001, now - 2)
    events.items = {
        "public": {"camera": "garden", "start": visible, "label": "person", "zones": [],
                   "analysis": {"summary": "An identifiable person called Alice."}, "has_snapshot": True},
        "hidden": {"camera": "garden", "start": visible, "label": "person", "zones": ["hide"]},
        "before": {"camera": "garden", "start": start - 1, "label": "person", "zones": []},
        "later": {"camera": "garden", "start": now + 10, "label": "person", "zones": []},
        "false": {"camera": "garden", "start": visible, "label": "person", "zones": [],
                  "feedback": {"value": "false_positive"}},
        "other": {"camera": "other", "start": visible, "label": "person", "zones": []},
    }
    with (patch.object(events, "async_snapshot", new_callable=AsyncMock) as snapshot,
          patch.object(events, "async_activity", new_callable=AsyncMock) as refresh):
        spoken, _, _ = await turn(CAMERA_QUESTION, context=Context(user_id=hass_admin_user.id))
        snapshot.assert_not_called()
        refresh.assert_not_called()
    assert spoken.count("person detection") == 1
    assert "Alice" not in spoken and "complete coverage" in spoken
    provider.assert_not_awaited()
    async_expose_entity(hass, "conversation", CAMERA, False)
    spoken, _, _ = await turn(CAMERA_QUESTION, context=Context(user_id=hass_admin_user.id))
    assert spoken == scoped_history.ACCESS


@pytest.mark.parametrize(("day", "hours"), [(datetime(2026, 3, 29), 23), (datetime(2026, 10, 25), 25)])
def test_yesterday_keeps_local_civil_day_boundaries(day, hours):
    zone = ZoneInfo("Europe/London")
    morning_after = (day + timedelta(days=1, hours=13)).replace(tzinfo=zone)
    with patch.object(dt_util, "as_local", side_effect=lambda stamp: stamp.astimezone(zone)):
        start, end = scoped_history.window_bounds("yesterday", morning_after.astimezone(timezone.utc))
    assert end - start == timedelta(hours=hours)
    assert start.astimezone(zone).date() == day.date()


async def test_warm_scoped_assist_lookup_latency(recorder_mock, hass, assist, hass_admin_user, freezer):
    turn, provider, _, _, _, rt = assist
    rt.options.update(unified_evidence=True, house_ledger=True)
    await rt.brain.ledger.async_start()
    start = dt_util.utcnow()
    for i in range(360):
        freezer.move_to(start + timedelta(minutes=15 * i))
        contact(hass, "off" if i % 2 == 0 else "on")
    await async_wait_recording_done(hass)
    await rt.brain.ledger.async_flush()
    freezer.move_to(start + timedelta(minutes=15 * 360))
    context = Context(user_id=hass_admin_user.id)
    await turn(QUESTION, context=context)
    elapsed = []
    for _ in range(11):
        before = frozen_time.real_perf_counter()
        spoken, _, _ = await turn(QUESTION, context=context)
        elapsed.append((frozen_time.real_perf_counter() - before) * 1000)
        assert "house ledger agree" in spoken
        provider.assert_not_awaited()
    elapsed.sort()
    print(f"scoped Assist Recorder and ledger, 360 events, n=11 median={elapsed[5]:.1f} ms, max={elapsed[-1]:.1f} ms")


async def test_real_recorder_keeps_yesterday_and_today_events_separate(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    rt.options["unified_evidence"] = True
    now = dt_util.as_local(dt_util.utcnow())
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    for offset, value in [(-120, "off"), (-60, "on"), (0, "off")]:
        freezer.move_to(dt_util.as_utc(midnight + timedelta(seconds=offset)))
        contact(hass, value)
    await async_wait_recording_done(hass)
    freezer.move_to(dt_util.as_utc(midnight + timedelta(minutes=1)))
    ctx = Context(user_id=hass_admin_user.id)
    yesterday, _, _ = await turn("What happened with the back door yesterday?", context=ctx)
    today, _, _ = await turn("What happened with the back door today?", context=ctx)
    assert "contact opened" in yesterday and "contact closed" not in yesterday
    assert "contact closed" in today and "contact opened" not in today
    provider.assert_not_awaited()


async def test_no_account_permission_means_no_dispatch_even_for_exposed_door(
    hass, assist, hass_read_only_user, monkeypatch,
):
    turn, provider, _, _, _, rt = assist
    rt.options["unified_evidence"] = True
    contact(hass, "off")
    permissions = type(hass_read_only_user.permissions)
    check = permissions.check_entity
    monkeypatch.setattr(permissions, "check_entity",
                        lambda self, eid, pol: eid != METER and check(self, eid, pol))
    with patch.object(scoped_history, "_recorder_rows", new_callable=AsyncMock) as queried:
        spoken, _, _ = await turn(QUESTION, context=Context(user_id=hass_read_only_user.id))
        queried.assert_not_called()
    assert spoken == scoped_history.ACCESS
    provider.assert_not_awaited()


@pytest.mark.parametrize("baseline", [True, False])
async def test_real_assist_distinguishes_quiet_recorder_from_no_start(
    recorder_mock, hass, assist, hass_admin_user, freezer, baseline,
):
    turn, provider, _, _, _, rt = assist
    rt.options["unified_evidence"] = True
    start = dt_util.utcnow()
    freezer.move_to(start + timedelta(minutes=1 if baseline else 3))
    contact(hass, "off")
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=62))
    spoken, listen, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    assert not listen
    provider.assert_not_awaited()
    assert ("shows no contact changes" in spoken) is baseline
    assert ("couldn't establish the contact state at the start" in spoken) is not baseline


def test_coverage_distinguishes_late_run_unavailable_and_stale_tail():
    start = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)
    end = start + timedelta(hours=1)

    def row(state, seconds):
        return SimpleNamespace(state=state, last_changed=start + timedelta(seconds=seconds), attributes={})

    sources, conflict = scoped_history._merge_door(
        [row("off", 10), row("unavailable", 20), row("on", 30), row("off", 40), row("on", 50)],
        row("off", 60), start + timedelta(seconds=5), start, end, None, None, METER, True,
    )
    recorder = sources["recorder"]
    assert not conflict
    assert [r["state"] for r in recorder["changes"]] == ["closed", "opened"]
    assert set(recorder["coverage"]["limitations"]) == {
        "recorder_run_started_late", "no_start_state", "unusable_contact_state",
        "unverified_transition", "current_state_mismatch",
    }
    assert recorder["coverage"]["quiet_in_records"] is False


@pytest.fixture(autouse=True)
def older_routes_alone(monkeypatch):
    """These cover the older exact lookups with "Counts and times from the records" switched off."""
    monkeypatch.setattr("custom_components.sentient.household_facts.DEFAULT", False)
