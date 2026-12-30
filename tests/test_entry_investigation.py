"""Exercise the configured entry investigation through signed-in Assist."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from freezegun import api as frozen_time
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.recorder import get_instance
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import entry_investigation as entry
from tests.test_camera_reply_rewind import CAMERA, camera_home  # noqa: F401
from tests.test_guarded_command_reply import assist  # noqa: F401

CONTACT = "binary_sensor.back_gate"
ASK = "Did someone come in through the back gate in the last hour?"
PREFIX = "did anyone enter through back gate "


def _contact(hass, state, *, platform="zha"):
    entity_registry.async_get(hass).async_get_or_create(
        "binary_sensor", platform, "entry-test-contact", suggested_object_id="back_gate",
    )
    hass.states.async_set(CONTACT, state, {"device_class": "door", "friendly_name": "Back Gate"})
    async_expose_entity(hass, "conversation", CONTACT, True)


def _configure(rt):
    rt.options.update(unified_evidence=True, entry_investigation_contact=CONTACT,
                      entry_investigation_camera=CAMERA, security_event_evidence=True,
                      clip_cameras=[CAMERA], instant_answers=True)
    rt.security_events.options = rt.options


def _detection(start, seconds, *, label="person", camera="garden", end=10, **metadata):
    t = start + timedelta(seconds=seconds)
    return {"camera": camera, "start": t.timestamp(), "end": (t + timedelta(seconds=end)).timestamp(),
            "label": label, "zones": [], **metadata}


async def _opening(hass, freezer, *, gap=None):
    now = dt_util.utcnow() + timedelta(hours=1)
    baseline = 1 if gap in {"missing_baseline", "partial_run"} else -1
    freezer.move_to(now + timedelta(seconds=baseline))
    _contact(hass, "off")
    freezer.move_to(now + timedelta(seconds=10))
    _contact(hass, "on")
    if gap == "outage":
        freezer.move_to(now + timedelta(seconds=11))
        _contact(hass, "unavailable")
        freezer.move_to(now + timedelta(seconds=12))
        _contact(hass, "on")
    await async_wait_recording_done(hass)
    freezer.move_to(now + timedelta(hours=1))
    return now


@pytest.mark.parametrize(("text", "window"), [
    (ASK, "last_hour"), (PREFIX + "today", "today"), (PREFIX + "yesterday", "yesterday"),
])
def test_exact_scopes(text, window):
    assert entry.requested(text) == ("back gate", window)


@pytest.mark.parametrize("text", [
    "Did someone enter through the back gate?", "Who came in through the back gate today?",
    "Did anyone come in through back gate or front door today?",
    "Did anyone come in through the back gate today and let them in?",
    "What happened with the back gate today?", "When did the back gate open?",
])
def test_other_requests_do_not_match(text):
    assert entry.requested(text) is None


@pytest.mark.parametrize(("scenario", "expected", "compatible"), [
    ("ordered", "That order could fit an entry", True),
    ("two", "Several nearby observations", False),
    ("same_time_two", "Several nearby observations", False),
    ("overlap", "Several nearby observations", False),
    ("reverse", "doesn't support an entry sequence", False),
    ("equal", "preceded or coincided", False),
    ("wrong_source", "couldn't verify a person detection", False),
    ("animal", "couldn't verify a person detection", False),
    ("false_positive", "couldn't verify a person detection", False),
    ("hidden_zone", "couldn't verify a person detection", False),
    ("distant", entry.UNVERIFIED, False),
    ("stale", "couldn't verify a person detection", False),
    ("future", "couldn't verify a person detection", False),
])
async def test_labelled_episodes_in_real_assist(
    recorder_mock, hass, camera_home, hass_admin_user, freezer, scenario, expected, compatible,
):
    turn, provider, rt = camera_home
    _configure(rt)
    start = await _opening(hass, freezer)
    near = _detection(start, 20, has_snapshot=True, analysis={"summary": "Private name and event description"})
    rows = {
        "ordered": [near],
        "two": [near, _detection(start, 30)],
        "same_time_two": [near, dict(near)],
        "overlap": [near, _detection(start, 2, end=20)],
        "reverse": [_detection(start, 2)],
        "equal": [_detection(start, 10)],
        "wrong_source": [_detection(start, 20, camera="other")],
        "animal": [_detection(start, 20, label="cat")],
        "false_positive": [_detection(start, 20, feedback={"value": "false_positive"})],
        "hidden_zone": [{**near, "zones": ["private"]}],
        "distant": [_detection(start, 180)],
        "stale": [_detection(start, -3700)],
        "future": [_detection(start, 3610)],
    }[scenario]
    rt.options["security_event_hidden_zones"] = ["garden/private"]
    rt.security_events.items = {f"retained-{i}": row for i, row in enumerate(rows)}
    before = deepcopy(rt.security_events.items)
    before_incidents = deepcopy(rt.incidents.items)
    calls = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    with (patch.object(rt.security_events, "async_snapshot", new_callable=AsyncMock) as snapshot,
          patch.object(rt.security_events, "async_activity", new_callable=AsyncMock) as activity):
        said, listen, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    unsubscribe()
    assert expected in said
    assert ("That order could fit an entry" in said) is compatible
    assert entry.UNVERIFIED in said and "contact opened" in said
    assert all(value not in said for value in ("confirmed entry", "Private name", "Garden camera", "retained-"))
    assert not listen and not calls
    provider.assert_not_awaited()
    snapshot.assert_not_called()
    activity.assert_not_called()
    assert rt.security_events.items == before and rt.incidents.items == before_incidents


async def test_alternate_ledger_is_bounded_and_never_makes_a_sequence(
    hass, camera_home, hass_admin_user, monkeypatch,
):
    turn, provider, rt = camera_home
    _configure(rt)
    _contact(hass, "off")
    rt.brain.ledger.enabled = True
    now = dt_util.utcnow()
    rt.security_events.items = {"person": _detection(now, -8)}
    rows = [
        {"entity": CONTACT, "ts": (now - timedelta(seconds=9)).timestamp(), "old": "off", "new": "on",
         "who": "Private visitor name"},
        {"entity": "binary_sensor.unrelated", "ts": (now - timedelta(seconds=1)).timestamp(),
         "old": "off", "new": "on"},
    ]
    read = AsyncMock(return_value=rows)
    monkeypatch.setattr(entry, "ledger_rows", read)
    said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    assert "house ledger noted a possible opening" in said
    assert "without Recorder verification" in said and entry.UNVERIFIED in said
    assert "That order" not in said and "Private visitor" not in said
    assert read.await_args.args[1] == CONTACT
    read.assert_awaited_once()
    provider.assert_not_awaited()


@pytest.mark.parametrize("policy", ["anonymous", "read_only", "guest", "private_room", "camera_hidden", "wrong_entry", "duplicate", "camera_derived"])
async def test_both_sources_are_gated_before_any_query(
    hass, camera_home, hass_admin_user, hass_read_only_user, policy,
):
    turn, provider, rt = camera_home
    _configure(rt)
    _contact(hass, "off", platform="frigate" if policy == "camera_derived" else "zha")
    ctx = Context(user_id=hass_admin_user.id)
    question = ASK
    expected = entry.DENIED
    if policy == "anonymous":
        ctx = Context()
    elif policy == "read_only":
        ctx = Context(user_id=hass_read_only_user.id)
    elif policy == "guest":
        rt.speech.guest_mode = True
        expected = entry.PRIVATE
    elif policy == "private_room":
        rt.profiles.for_device = lambda _: {"private": True}
        expected = entry.PRIVATE
    elif policy == "camera_hidden":
        async_expose_entity(hass, "conversation", CAMERA, False)
    elif policy == "wrong_entry":
        question = ASK.replace("back", "front")
    elif policy == "duplicate":
        hass.states.async_set("binary_sensor.other_gate", "off", {"friendly_name": "Back Gate", "device_class": "door"})
    with (patch.object(entry, "read_contact_history", new_callable=AsyncMock) as read,
          patch.object(entry, "_person_records") as records):
        said, _, _ = await turn(question, context=ctx)
    assert said == expected
    read.assert_not_called()
    records.assert_not_called()
    provider.assert_not_awaited()


@pytest.mark.parametrize("change", ["exposure", "account", "guest", "camera_feedback"])
async def test_delivery_rechecks_permission_and_current_retained_metadata(
    recorder_mock, hass, camera_home, hass_admin_user, freezer, change, monkeypatch,
):
    turn, provider, rt = camera_home
    _configure(rt)
    start = await _opening(hass, freezer)
    rt.security_events.items = {"person": _detection(start, 20)}
    original = entry.read_contact_history

    async def read(*args):
        rows = await original(*args)
        if change == "exposure":
            async_expose_entity(hass, "conversation", CAMERA, False)
        elif change == "account":
            monkeypatch.setattr(entry, "_admin", lambda _: False)
        elif change == "guest":
            rt.speech.guest_mode = True
        else:
            rt.security_events.items["person"]["feedback"] = {"value": "false_positive"}
        return rows

    monkeypatch.setattr(entry, "read_contact_history", read)
    said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    if change == "camera_feedback":
        assert "couldn't verify a person detection" in said and "That order" not in said
    else:
        assert said == (entry.PRIVATE if change == "guest" else entry.DENIED)
    provider.assert_not_awaited()


async def test_scope_disabled_and_general_questions_preserve_prior_routes(
    recorder_mock, hass, camera_home, hass_admin_user, freezer,
):
    turn, provider, rt = camera_home
    _configure(rt)
    await _opening(hass, freezer)
    ctx = Context(user_id=hass_admin_user.id)
    for text, expected in [
        ("When did the back gate open?", "latest opening I could verify"),
        ("What happened with the back gate in the last hour?", "the contact opened"),
    ]:
        said, _, _ = await turn(text, context=ctx)
        assert expected in said
        provider.assert_not_awaited()
    rt.options.pop("entry_investigation_camera")
    await turn(ASK, "I couldn't verify the route.", context=ctx)
    provider.assert_awaited_once()


async def test_contact_and_detector_cannot_join_across_local_midnight(
    recorder_mock, hass, camera_home, hass_admin_user, freezer,
):
    turn, provider, rt = camera_home
    _configure(rt)
    midnight = dt_util.as_local(dt_util.utcnow() + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    for offset, state in [(-60, "off"), (-10, "on")]:
        freezer.move_to(dt_util.as_utc(midnight + timedelta(seconds=offset)))
        _contact(hass, state)
    await async_wait_recording_done(hass)
    rt.security_events.items = {"today": _detection(midnight, 5)}
    freezer.move_to(dt_util.as_utc(midnight + timedelta(minutes=1)))
    ctx = Context(user_id=hass_admin_user.id)
    yesterday, _, _ = await turn(PREFIX + "yesterday", context=ctx)
    today, _, _ = await turn(PREFIX + "today", context=ctx)
    assert "contact opened" in yesterday and "couldn't verify a person detection" in yesterday
    assert "couldn't verify a contact opening" in today and "record shows a person detection" in today
    assert "That order" not in yesterday + today


@pytest.mark.parametrize(("d", "hours"), [(datetime(2026, 3, 29), 23), (datetime(2026, 10, 25), 25)])
def test_entry_windows_use_existing_dst_aware_day_calculation(d, hours):
    zone = ZoneInfo("Europe/London")
    now = (d + timedelta(days=1, hours=8)).replace(tzinfo=zone).astimezone(timezone.utc)
    with patch.object(dt_util, "as_local", side_effect=lambda dt: dt.astimezone(zone)):
        start, end = entry.window_bounds("yesterday", now)
    assert (end - start).total_seconds() == hours * 3600
    assert start.astimezone(zone).date() == d.date()


async def test_warm_entry_latency(recorder_mock, hass, camera_home, hass_admin_user, freezer):
    turn, provider, rt = camera_home
    _configure(rt)
    start = dt_util.utcnow()
    for i in range(200):
        freezer.move_to(start + timedelta(minutes=20 * i))
        _contact(hass, "off" if i % 2 == 0 else "on")
    await async_wait_recording_done(hass)
    rt.security_events.items = {f"old-{i}": _detection(start, 30 * i, label="cat") for i in range(300)}
    rt.security_events.items["near"] = _detection(start, 20 * 199 * 60 + 15)
    freezer.move_to(start + timedelta(minutes=4000))
    ctx = Context(user_id=hass_admin_user.id)
    await turn(ASK, context=ctx)
    durations = []
    for _ in range(11):
        begin = frozen_time.real_perf_counter()
        said, _, _ = await turn(ASK, context=ctx)
        durations.append((frozen_time.real_perf_counter() - begin) * 1000)
        assert "That order could fit" in said
        provider.assert_not_awaited()
    durations.sort()
    print(f"entry Assist local, 200 contact states, 301 camera records, n=11, median={durations[5]:.1f} ms, max={durations[-1]:.1f} ms")


async def test_no_sources_never_claims_no_entry(hass, camera_home, hass_admin_user):
    turn, provider, rt = camera_home
    _configure(rt)
    _contact(hass, "off")
    rt.security_events.items = {}
    said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    assert "couldn't verify a contact opening" in said and "couldn't verify a person detection" in said
    assert entry.UNVERIFIED in said
    assert "nobody" not in said and "nothing happened" not in said
    provider.assert_not_awaited()


@pytest.mark.parametrize("gap", ["missing_baseline", "partial_run", "outage", "tail"])
async def test_signed_in_assist_keeps_observations_but_withholds_timing_if_contact_coverage_is_incomplete(
    recorder_mock, hass, camera_home, hass_admin_user, freezer, monkeypatch, gap,
):
    turn, provider, rt = camera_home
    _configure(rt)
    start = await _opening(hass, freezer, gap=gap)
    rt.security_events.items = {"in-window": _detection(start, 20)}
    if gap == "partial_run":
        run = get_instance(hass).recorder_runs_manager
        monkeypatch.setattr(run, "_recording_start", start + timedelta(seconds=0.5))
    elif gap == "tail":
        original = entry.read_contact_history

        async def changed_after_read(*args):
            rows = await original(*args)
            _contact(hass, "off")
            return rows

        monkeypatch.setattr(entry, "read_contact_history", changed_after_read)
    spoken, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    assert "Recorder shows the contact opened" in spoken
    assert "retained camera record shows a person detection" in spoken
    assert "contact history is incomplete for this window" in spoken
    assert "That order could fit" not in spoken and entry.UNVERIFIED in spoken
    provider.assert_not_awaited()


@pytest.mark.parametrize(("prior_duration", "hidden", "blocks"), [
    (16, False, True), (None, False, True), (5, False, False), (10, False, False), (16, True, False),
])
async def test_signed_in_assist_uses_a_cross_boundary_detection_only_as_a_competing_signal(
    recorder_mock, hass, camera_home, hass_admin_user, freezer, prior_duration, hidden, blocks,
):
    turn, provider, rt = camera_home
    _configure(rt)
    start = await _opening(hass, freezer)
    earlier = _detection(start, -10, end=prior_duration or 0)
    if prior_duration is None:
        earlier.pop("end")
    if hidden:
        rt.options["security_event_hidden_zones"] = ["garden/private"]
        earlier["zones"] = ["private"]
    rt.security_events.items = {"earlier": earlier, "in-window": _detection(start, 20)}
    spoken, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))

    def clock(seconds):
        return dt_util.as_local(start + timedelta(seconds=seconds)).strftime("%H:%M:%S %Z")

    assert f"contact opened at {clock(10)}" in spoken
    assert f"person detection at {clock(20)}" in spoken
    assert clock(-10) not in spoken and spoken.count("person detection at") == 1
    assert ("earlier camera detection may overlap" in spoken) is blocks
    assert ("That order could fit" in spoken) is not blocks
    provider.assert_not_awaited()


@pytest.fixture(autouse=True)
def older_routes_alone(monkeypatch):
    """These cover the older exact lookups with "Counts and times from the records" switched off."""
    monkeypatch.setattr("custom_components.sentient.household_facts.DEFAULT", False)


@pytest.mark.parametrize("status", ["off", "unavailable"])
async def test_actual_long_quiet_gate_can_supply_first_crossing(
    recorder_mock, hass, camera_home, hass_admin_user, freezer, status,
):
    turn, provider, rt = camera_home
    _configure(rt)
    start = dt_util.utcnow()
    freezer.move_to(start + timedelta(seconds=1))
    _contact(hass, status)
    await async_wait_recording_done(hass)
    opened = start + timedelta(days=8)
    freezer.move_to(opened)
    _contact(hass, "on")
    await async_wait_recording_done(hass)
    rt.security_events.items = {"near": _detection(opened, 20)}
    freezer.move_to(opened + timedelta(minutes=30))
    said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    if status == "off":
        assert "Recorder shows the contact opened" in said
        assert "That order could fit an entry" in said
        assert "contact history is incomplete" not in said
    else:
        assert "couldn't verify a contact opening" in said
        assert "That order could fit" not in said
    provider.assert_not_awaited()
