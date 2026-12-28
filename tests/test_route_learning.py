"""Route examples are reviewed via the actual admin websocket and local Recorder."""
from copy import deepcopy
from datetime import timedelta
from functools import partial
import threading
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.recorder import get_instance
from homeassistant.core import EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import route_learning as routes
from tests.test_websocket import _setup

A, B, CAMERA = "binary_sensor.back_door", "binary_sensor.back_gate", "camera.garden"
COUNT, DETECT = "sensor.garden_person_count", "switch.garden_detect"


async def home(hass, freezer, *, detect_baseline="on"):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.options.update(security_incidents=True, unified_evidence=True, security_event_evidence=True,
                      security_event_feedback=True, clip_cameras=[CAMERA],
                      entry_investigation_contact=A, entry_investigation_camera=CAMERA,
                      cognitive_route_learning=True, cognitive_route_second_contact=B)
    rt.incidents.options = rt.security_events.options = rt.options
    config = MockConfigEntry(domain="frigate")
    config.add_to_hass(hass)
    registry = er.async_get(hass)
    for entity, kind in ((CAMERA, "camera:garden"), (COUNT, "sensor_object_count:garden_person"), (DETECT, "switch:garden_detect")):
        domain, name = entity.split(".")
        registry.async_get_or_create(domain, "frigate", f"{config.entry_id}:{kind}", config_entry=config, suggested_object_id=name)
    for entity in (A, B):
        registry.async_get_or_create("binary_sensor", "zha", entity, suggested_object_id=entity.split(".")[1])
    start = dt_util.utcnow() + timedelta(minutes=2)
    freezer.move_to(start - timedelta(seconds=30))
    for entity, state in ((A, "off"), (B, "off"), (CAMERA, "idle"), (COUNT, "0"), (DETECT, detect_baseline)):
        if state is not None:
            set_state(hass, entity, state)
        async_expose_entity(hass, "conversation", entity, True)
    await async_wait_recording_done(hass)
    return rt, config, start


def set_state(hass, entity, state):
    hass.states.async_set(entity, state, {"device_class": "door"} if entity in (A, B) else {})


async def episode(hass, freezer, rt, config, start, *, reverse=False, scenario="ok", event_id="event-1"):
    door, gate = (B, A) if reverse else (A, B)
    changes = [(30, door, "on"), (35, door, "off"), (50, COUNT, "1"),
               (70, gate, "on"), (75, gate, "off"), (85, COUNT, "0")]
    if scenario == "outage":
        changes += [(40, door, "unavailable"), (45, door, "off")]
    if scenario == "count_two":
        changes += [(55, COUNT, "2"), (65, COUNT, "1")]
    if scenario == "camera_outage":
        changes += [(40, CAMERA, "unavailable"), (45, CAMERA, "idle")]
    if scenario == "detect_off":
        changes += [(5, DETECT, "off"), (20, DETECT, "on")]
    if scenario == "duplicate_contact":
        changes += [(42, door, "on"), (44, door, "off")]
    if scenario == "missing_count":
        changes = [row for row in changes if row[1] != COUNT]
    for sec, entity, state in sorted(changes):
        freezer.move_to(start + timedelta(seconds=sec))
        set_state(hass, entity, state)
    freezer.move_to(start + timedelta(minutes=10))
    await async_wait_recording_done(hass)
    if scenario != "missing_event":
        rt.security_events.ingest({"id":event_id, "camera":"garden", "label":"person",
                                   "start_time":(start + timedelta(seconds=50 if scenario != "skew" else 62)).timestamp(),
                                   "end_time":(start + timedelta(seconds=85)).timestamp()}, config)
    if scenario == "inferred":
        rt.security_events.items[event_id]["status"] = "inferred"
    if scenario == "cross_window":
        rt.security_events.ingest({"id":"earlier", "camera":"garden", "label":"person",
                                   "start_time":(start - timedelta(seconds=2)).timestamp(),
                                   "end_time":(start + timedelta(seconds=20)).timestamp()}, config)
    if scenario == "two_events":
        rt.security_events.ingest({"id":"other", "camera":"garden", "label":"person",
                                   "start_time":(start + timedelta(seconds=60)).timestamp(),
                                   "end_time":(start + timedelta(seconds=90)).timestamp()}, config)


async def request(ws, action, key=None):
    msg = {"id": request.counter, "type":"sentient/security/route_review", "action":action}
    request.counter += 1
    if key:
        msg["id_or_token"] = key
    await ws.send_json(msg)
    return await ws.receive_json()


request.counter = 1


@pytest.mark.parametrize("reverse", [False, True])
async def test_explicit_route_review_is_separate_from_incident_outcomes(recorder_mock, hass, hass_ws_client, freezer, reverse):
    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start, reverse=reverse)
    ws = await hass_ws_client(hass)
    before = deepcopy(rt.incidents.items)
    reviews = deepcopy(rt.incidents.reviews)
    authority = rt.incidents.authority()
    services = []
    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, services.append)
    with (patch.object(rt.security_events, "async_snapshot", new_callable=AsyncMock) as image,
          patch.object(rt.speech, "async_say", new_callable=AsyncMock) as speech):
        result = (await request(ws, "scan"))["result"]
        candidate = result["candidate"]
        direction, other = ("reverse", "forward") if reverse else ("forward", "reverse")
        assert candidate["direction"] == direction and candidate["seconds"] == [20, 20]
        assert all(row["count"] == 0 for row in result["directions"].values())
        assert (await request(ws, "confirm", candidate["token"]))["success"]
        assert not (await request(ws, "confirm", candidate["token"]))["success"]
        scanned = (await request(ws, "scan"))["result"]
        assert scanned["candidate"] is None
        assert scanned["directions"][direction]["count"] == 1 and scanned["directions"][other]["count"] == 0
        assert rt.incidents.items == before and rt.incidents.reviews == reviews and rt.incidents.authority() == authority
        assert not services
        image.assert_not_called()
        speech.assert_not_called()
        assert (await request(ws, "correct", candidate["id"]))["success"]
        assert (await request(ws, "scan"))["result"]["directions"][direction]["count"] == 0
        assert (await request(ws, "undo", candidate["id"]))["success"]
        assert (await request(ws, "scan"))["result"]["candidate"] is not None
        assert (await request(ws, "clear"))["success"]
    unsub()


@pytest.mark.parametrize("scenario", ["outage", "count_two", "detect_off", "camera_outage", "duplicate_contact", "missing_count", "missing_event", "skew", "two_events", "cross_window", "inferred"])
async def test_uncertain_sequences_teach_nothing(recorder_mock, hass, hass_ws_client, freezer, scenario):
    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start, scenario=scenario)
    ws = await hass_ws_client(hass)
    result = (await request(ws, "scan"))["result"]
    assert result["candidate"] is None
    assert not (await request(ws, "confirm", "invented"))["success"]
    assert rt.incidents.routes.examples == []


async def test_permission_change_feedback_forget_and_reconfiguration(recorder_mock, hass, hass_ws_client, hass_read_only_access_token, freezer):
    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    other = await hass_ws_client(hass, hass_read_only_access_token)
    assert not (await request(other, "scan"))["success"]
    candidate = (await request(ws, "scan"))["result"]["candidate"]
    rt.speech.guest_mode = True
    assert not (await request(ws, "confirm", candidate["token"]))["success"]
    rt.speech.guest_mode = False
    candidate = (await request(ws, "scan"))["result"]["candidate"]
    async_expose_entity(hass, "conversation", B, False)
    assert not (await request(ws, "confirm", candidate["token"]))["success"]
    async_expose_entity(hass, "conversation", B, True)
    candidate = (await request(ws, "scan"))["result"]["candidate"]
    assert (await request(ws, "confirm", candidate["token"]))["success"]
    stored = await rt.incidents._store.async_load()
    assert stored["route_reviews"][0]["id"] == candidate["id"]
    assert rt.security_events.feedback("event-1", "false_positive").get("error") is None
    assert not rt.incidents.routes.examples
    rt.security_events.feedback("event-1", "clear")
    candidate = (await request(ws, "scan"))["result"]["candidate"]
    assert (await request(ws, "confirm", candidate["token"]))["success"]
    assert rt.incidents.routes.forget(start + timedelta(seconds=40), (start + timedelta(seconds=45)).timestamp()) == 1
    assert not rt.incidents.routes.examples
    candidate = (await request(ws, "scan"))["result"]["candidate"]
    assert (await request(ws, "confirm", candidate["token"]))["success"]
    rt.incidents.configure({**rt.options, routes.SECOND:A})
    assert not rt.incidents.routes.examples


async def test_both_directions_survive_reload_and_only_exact_reviews_count(recorder_mock, hass, hass_ws_client, freezer):
    from custom_components.sentient.incidents import Incidents

    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    # Existing incident review never creates route training data.
    incident = rt.incidents.items[0]
    assert not rt.incidents.review(incident["id"], "household").get("error")
    assert rt.incidents.routes.examples == []
    first = (await request(ws, "scan"))["result"]["candidate"]
    assert (await request(ws, "confirm", first["token"]))["success"]
    second_start = start + timedelta(minutes=20)
    await episode(hass, freezer, rt, config, second_start, reverse=True, event_id="event-2")
    second = (await request(ws, "scan"))["result"]["candidate"]
    assert second["direction"] == "reverse"
    assert (await request(ws, "confirm", second["token"]))["success"]
    old = rt.incidents
    old.async_stop()
    entry_id = old._store.key.removeprefix("sentient.").removesuffix(".incidents")
    rt.incidents = Incidents(hass, entry_id, rt.options)
    await rt.incidents.async_start()
    try:
        result = (await request(ws, "scan"))["result"]
        assert result["directions"]["forward"]["median_seconds"] == [20, 20]
        assert result["directions"]["reverse"]["median_seconds"] == [20, 20]
        assert result["candidate"] is None
        assert (await request(ws, "correct", first["id"]))["success"]
        result = (await request(ws, "scan"))["result"]
        assert result["directions"]["forward"]["median_seconds"] is None
        assert result["directions"]["reverse"]["count"] == 1
        # An overlapping late detector invalidates only the corresponding reviewed set.
        rt.security_events.ingest({"id":"late", "camera":"garden", "label":"person",
                                   "start_time":(second_start + timedelta(seconds=54)).timestamp(),
                                   "end_time":(second_start + timedelta(seconds=55)).timestamp()}, config)
        result = (await request(ws, "scan"))["result"]
        assert result["directions"]["reverse"]["count"] == 0
        assert result["directions"]["forward"]["examples"][0]["accepted"] is False
        freezer.move_to(start + timedelta(days=8))
        rt.security_events._expire(dt_util.utcnow())
        assert rt.incidents.routes.examples == []
    finally:
        rt.incidents.async_stop()
        rt.incidents = old


@pytest.mark.parametrize("change", ["expired", "late", "guest_roundtrip", "recorder_restart"])
async def test_exact_displayed_candidate_is_rechecked_before_confirmation(recorder_mock, hass, hass_ws_client, freezer, monkeypatch, change):
    from homeassistant.components.recorder import get_instance

    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    candidate = (await request(ws, "scan"))["result"]["candidate"]
    if change == "expired":
        freezer.move_to(dt_util.utcnow() + routes.REVIEW_TIME + timedelta(seconds=1))
    elif change == "late":
        rt.security_events.ingest({"id":"late", "camera":"garden", "label":"person",
                                   "start_time":(start + timedelta(seconds=60)).timestamp(),
                                   "end_time":(start + timedelta(seconds=65)).timestamp()}, config)
    elif change == "guest_roundtrip":
        rt.speech._guest_generation = getattr(rt.speech, "_guest_generation", 0) + 1
    else:
        monkeypatch.setattr(get_instance(hass).recorder_runs_manager, "_recording_start", start + timedelta(seconds=1))
    assert not (await request(ws, "confirm", candidate["token"]))["success"]
    assert rt.incidents.routes.examples == []


async def test_route_settings_are_opt_in_and_part_of_existing_safety_group(hass, hass_ws_client):
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id":1, "type":"sentient/settings"})
    settings = (await ws.receive_json())["result"]
    safety = next(group for group in settings["groups"] if group["id"] == "safety")
    assert not next(field for field in safety["schema"] if field["name"] == routes.ENABLED).get("default", False)
    assert settings["depends"][routes.SECOND] == routes.ENABLED
    await ws.send_json({"id":2, "type":"sentient/settings/save", "group":"safety", "data":{
        "security_incidents":True, routes.ENABLED:True, routes.SECOND:B,
    }})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert entry.options[routes.ENABLED] and entry.options[routes.SECOND] == B


async def test_privacy_forget_removes_review_and_prevents_relearning_from_deleted_event(recorder_mock, hass, hass_ws_client, freezer):
    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    candidate = (await request(ws, "scan"))["result"]["candidate"]
    assert (await request(ws, "confirm", candidate["token"]))["success"]
    await ws.send_json({"id":request.counter, "type":"sentient/privacy/forget", "hours":1})
    request.counter += 1
    reply = await ws.receive_json()
    assert reply["success"] and reply["result"]["forgot"]["route_reviews"] == 1, reply
    assert "database_error" not in reply["result"]["forgot"]
    assert not rt.incidents.routes.examples
    result = await request(ws, "scan")
    assert result.get("result", {}).get("candidate") is None, result
    assert result["success"], result


async def test_source_access_is_rechecked_after_recorder_read(recorder_mock, hass, hass_ws_client, freezer, monkeypatch):
    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    original = routes._recorder_rows
    async def revoke(hass, entity, start, end):
        result = await original(hass, entity, start, end)
        if entity == B:
            async_expose_entity(hass, "conversation", B, False)
        return result
    monkeypatch.setattr(routes, "_recorder_rows", revoke)
    result = await request(ws, "scan")
    assert not result["success"] and "result" not in result
    assert rt.incidents.routes.examples == []


async def test_review_cap_is_independent_per_direction(recorder_mock, hass, hass_ws_client, freezer, monkeypatch):
    monkeypatch.setattr(routes, "MAX_EXAMPLES", 1)
    rt, config, start = await home(hass, freezer)
    ws = await hass_ws_client(hass)
    ids = []
    for i, reverse in enumerate((False, True, False)):
        await episode(hass, freezer, rt, config, start + timedelta(minutes=20*i), reverse=reverse, event_id=f"event-{i}")
        sample = (await request(ws, "scan"))["result"]["candidate"]
        assert (await request(ws, "confirm", sample["token"]))["success"]
        ids.append(sample["id"])
    result = (await request(ws, "scan"))["result"]["directions"]
    assert [row["id"] for row in result["forward"]["examples"]] == [ids[2]]
    assert [row["id"] for row in result["reverse"]["examples"]] == [ids[1]]


async def test_long_lived_detector_baseline_is_recorded_not_synthesised(recorder_mock, hass, hass_ws_client, freezer):
    rt, config, start = await home(hass, freezer)
    # Both the camera and continuously enabled detection switch last changed
    # beyond the previous seven-day query, in the same running Recorder.
    old_detect = hass.states.get(DETECT).last_changed
    ws = await hass_ws_client(hass)
    start += timedelta(days=8)
    await episode(hass, freezer, rt, config, start)
    assert hass.states.get(DETECT).last_changed == old_detect
    result = (await request(ws, "scan"))["result"]
    assert result["candidate"] is not None, result
    assert (await request(ws, "confirm", result["candidate"]["token"]))["success"]


async def test_busy_retained_history_before_window_does_not_exhaust_route_cap(recorder_mock, hass, hass_ws_client, freezer):
    from homeassistant.components.recorder import get_instance, history
    from custom_components.sentient import door_history

    rt, config, start = await home(hass, freezer)
    # Real Recorder rows exceed the production cap before the selected window.
    cap = door_history.MAX_ROWS
    for i in range(cap + 2):
        freezer.move_to(start - timedelta(seconds=25) + timedelta(milliseconds=i))
        set_state(hass, COUNT, "1" if i % 2 == 0 else "0")
    await async_wait_recording_done(hass)
    recorder = get_instance(hass)
    query = partial(history.state_changes_during_period, hass, recorder.recorder_runs_manager.recording_start,
                    start, COUNT, limit=cap + 1, include_start_time_state=False)
    retained = await recorder.async_add_executor_job(query)
    assert len(retained[COUNT]) > cap
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    result = (await request(ws, "scan"))["result"]
    assert result["candidate"] is not None, result
    assert result["candidate"]["seconds"] == [20, 20]
    assert (await request(ws, "confirm", result["candidate"]["token"]))["success"]


@pytest.mark.parametrize("updates", [7, 8])
async def test_route_window_cap_includes_its_baseline(recorder_mock, hass, hass_ws_client, freezer, monkeypatch, updates):
    from custom_components.sentient import door_history

    monkeypatch.setattr(door_history, "MAX_ROWS", 8)
    monkeypatch.setattr(routes, "MAX_ROWS", 8)
    rt, config, start = await home(hass, freezer)
    # These normal camera state changes are all available after conversion.
    # Only the retained-row limit distinguishes the two otherwise valid sets.
    for i in range(updates):
        freezer.move_to(start + timedelta(seconds=i+1))
        set_state(hass, CAMERA, "streaming" if i % 2 == 0 else "idle")
    await async_wait_recording_done(hass)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    result = (await request(ws, "scan"))["result"]
    if updates == 7:
        assert result["candidate"] is not None, result
    else:
        assert result["candidate"] is None and result["reason"] == routes.GAPS
    assert rt.incidents.routes.examples == []


@pytest.mark.parametrize("baseline", [None, "unavailable", "unknown", "assumed", "previous_run", "ambiguous"])
async def test_missing_or_unsupported_detector_baseline_cannot_be_replaced_by_live_state(
    recorder_mock, hass, hass_ws_client, freezer, monkeypatch, baseline,
):
    from homeassistant.components.recorder import get_instance

    initial = "on" if baseline in ("assumed", "previous_run", "ambiguous") else baseline
    rt, config, start = await home(hass, freezer, detect_baseline=initial)
    if baseline == "assumed":
        freezer.move_to(start - timedelta(seconds=10))
        hass.states.async_set(DETECT, "on", {"assumed_state": True})
    elif baseline == "ambiguous":
        freezer.move_to(start - timedelta(seconds=10))
        set_state(hass, DETECT, "off")
        set_state(hass, DETECT, "on")
    elif baseline == "previous_run":
        run = get_instance(hass).recorder_runs_manager
        monkeypatch.setattr(run, "_recording_start", start - timedelta(seconds=1))
    freezer.move_to(start + timedelta(seconds=1))
    set_state(hass, DETECT, "on")
    await async_wait_recording_done(hass)
    await episode(hass, freezer, rt, config, start)
    assert hass.states.get(DETECT).state == "on"
    ws = await hass_ws_client(hass)
    result = (await request(ws, "scan"))["result"]
    assert result["candidate"] is None and result["reason"] == routes.GAPS, result
    assert rt.incidents.routes.examples == []


async def test_route_history_rechecks_unchanged_live_value_with_new_timestamp(recorder_mock, hass, hass_ws_client, freezer, monkeypatch):
    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    original = routes._recorder_rows

    async def change(hass, entity, start, end):
        result = await original(hass, entity, start, end)
        if entity == DETECT:
            set_state(hass, DETECT, "off")
            set_state(hass, DETECT, "on")
        return result

    monkeypatch.setattr(routes, "_recorder_rows", change)
    result = (await request(ws, "scan"))["result"]
    assert result["candidate"] is None and result["reason"] == routes.GAPS, result
    assert rt.incidents.routes.examples == []


@pytest.mark.parametrize("failure", ["unreadable", "timeout"])
async def test_route_recorder_read_failure_never_uses_live_state(recorder_mock, hass, hass_ws_client, freezer, monkeypatch, failure):
    rt, config, start = await home(hass, freezer)
    await episode(hass, freezer, rt, config, start)
    ws = await hass_ws_client(hass)
    if failure == "unreadable":
        original = routes._read_route_history

        def unreadable(hass, entity, run, start, end):
            if entity == DETECT:
                raise RuntimeError("Unsupported Recorder schema")
            return original(hass, entity, run, start, end)

        monkeypatch.setattr(routes, "_read_route_history", unreadable)
    else:
        monkeypatch.setattr(routes, "TIMEOUT", 0)
    result = (await request(ws, "scan"))["result"]
    assert result["candidate"] is None and result["reason"] == routes.GAPS, result
    assert rt.incidents.routes.examples == []


async def test_the_database_isnt_closed_under_a_read(recorder_mock, hass) -> None:
    """On 28 Dec a read by the night watch was still running when the recorder shut down, and Python crashed on GitHub."""
    recorder, reading, stopping, order = get_instance(hass), threading.Event(), threading.Event(), []

    def read() -> None:
        reading.set()
        stopping.wait(10)
        threading.Event().wait(.3)  # still busy when the recorder gets round to closing
        order.append("read")

    executor, dispose = recorder._db_executor, recorder.engine.dispose
    shutdown = executor.shutdown

    def told(*args, **kwargs):
        stopping.set()
        return shutdown(*args, **kwargs)

    executor.shutdown = told
    recorder.engine.dispose = lambda *args, **kwargs: (order.append("closed"), dispose(*args, **kwargs))
    recorder.async_add_executor_job(read)
    await hass.async_add_executor_job(reading.wait, 10)
    await hass.async_stop(force=True)
    assert order == ["read", "closed"]
