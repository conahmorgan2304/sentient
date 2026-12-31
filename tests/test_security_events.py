"""Exact event evidence, bounded reuse and private conversational references."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.core import Context
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.clip_analysis import ClipAnalysis
from custom_components.sentient.security_events import SecurityEvents, normal_event
from custom_components.sentient.sessions import VoiceSession, current_session


def setup(hass, **options):
    opts = {"security_event_evidence": True, "security_conversation_context": True,
            "security_event_feedback": True, "share_clip_analysis": True, "clip_cameras": ["camera.garden"], **options}
    speech = SimpleNamespace(_privacy_generation=0, _guest_generation=0, guest_mode=False)
    rt = SimpleNamespace(options=opts, speech=speech, ai=SimpleNamespace(_generation=0), incidents=None,
                         watches=SimpleNamespace(spend=Mock(return_value=True)))
    events = rt.security_events = SecurityEvents(hass, "test", opts, lambda: rt)
    cache = rt.clip_analysis = ClipAnalysis(lambda: rt)
    hass.states.async_set("camera.garden", "idle", {"friendly_name": "Garden"})
    return events, cache, rt


def event(**extra):
    now = dt_util.utcnow().timestamp()
    return {"id": "123.event", "camera": "garden", "start_time": now - 10, "end_time": now - 1,
            "label": "person", "has_snapshot": True, "has_clip": True, **extra}


def context(user=None, device="speaker"):
    return llm.LLMContext(platform="test", context=Context(user_id=user), device_id=device, assistant=None, language="en")


@pytest.mark.parametrize("change", [None, "no_request", "no_snapshot", "disabled", "permission_lost"])
async def test_description_uses_only_the_requested_retained_snapshot(hass, tmp_path, change, hass_admin_user):
    from custom_components.sentient.focus import current_request
    from custom_components.sentient.security_voice import SecurityEventTool

    events, _, rt = setup(hass, camera_security_describe=change != "disabled")
    events.ingest(event(has_snapshot=change != "no_snapshot"))
    events.analysis("123.event", "garden", {"summary": "Generic clip summary without clothing evidence"})
    photo = tmp_path / "recorded.jpg"
    photo.write_bytes(b"synthetic fixture")
    tool = SecurityEventTool()
    request = llm.ToolInput(tool_name=tool.name, tool_args={"action": "describe", "event_id": "123.event",
                                                           "camera": "camera.garden"})
    fetch = AsyncMock(return_value=("media-source://media_source/local/sentient/recorded.jpg", photo))
    ai = AsyncMock(return_value={"data": "A person in a red jacket stood by the path holding a bag."})
    permission = AsyncMock(return_value=True)
    if change == "permission_lost":
        async def revoke_during_fetch(_row):
            permission.return_value = False
            return "media-source://media_source/local/sentient/recorded.jpg", photo

        fetch.side_effect = revoke_during_fetch
    token = current_request.set("Is the camera on?" if change == "no_request"
                                else "Who did the garden camera see?")
    try:
        with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
                patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
                patch("custom_components.sentient.security_voice.allowed", permission), \
                patch("custom_components.sentient.security_voice.async_generate", ai), \
                patch.object(events, "async_snapshot", fetch):
            result = await tool.async_call(hass, request, context(hass_admin_user.id, device=None))
            if change is None:
                assert result["source"] == "recorded event snapshot" and "red jacket" in result["description"]
                assert await tool.async_call(hass, request, context(hass_admin_user.id, device=None)) == {
                    **result, "source": "saved event analysis",
                }
                args = ai.await_args.args[1]
                assert args["attachments"][0]["media_content_id"].endswith("recorded.jpg")
                assert "past tense" in args["instructions"] and "Do not identify" in args["instructions"]
                ai.assert_awaited_once()
                assert fetch.await_args.args[0]["id"] == "123.event"
                assert not photo.exists()
                assert events.items["123.event"]["analysis"]["summary"] == "Generic clip summary without clothing evidence"
                assert "red jacket" in events.items["123.event"]["snapshot_analysis"]["summary"]
                # A later generic clip update cannot overwrite compatible image analysis.
                events.analysis("123.event", "garden", {"summary": "New generic clip summary"})
                assert (await tool.async_call(hass, request, context(hass_admin_user.id, device=None)))["source"] == "saved event analysis"
                ai.assert_awaited_once()
            else:
                assert "error" in result
                ai.assert_not_awaited()
                if change == "permission_lost":
                    assert not photo.exists()
                else:
                    fetch.assert_not_awaited()
    finally:
        current_request.reset(token)


def test_recorded_camera_description_is_distinct_from_live():
    from custom_components.sentient.security_voice import camera_description_request, camera_history_request

    for asked in ("Who have you seen on the camera?", "What did the person look like?",
                  "Who did it see on camera?", "Who did the garden camera see?",
                  "What has the doorbell camera seen?", "Who was on the camera earlier?",
                  "What was the person wearing?", "What were they carrying?", "What did the driver have on?"):
        assert camera_description_request(asked), asked
        assert camera_history_request(asked), asked
    for asked in ("Describe the person on camera right now", "Who is on the camera right now?",
                  "Who did it see in the film?", "What is the person wearing right now?"):
        assert not camera_description_request(asked), asked
        assert not camera_history_request(asked), asked


@pytest.mark.parametrize("revoke_waiting_user", [False, True])
async def test_simultaneous_snapshot_requests_reuse_analysis_only_if_authorised(hass, tmp_path, revoke_waiting_user):
    from custom_components.sentient.security_voice import describe_recorded

    events, _, rt = setup(hass, camera_security_describe=True)
    row = events.ingest(event())
    photo = tmp_path / "recorded.jpg"
    photo.write_bytes(b"synthetic fixture")
    analysing, wait_started, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()
    denied = set()

    async def analyse(*args, **kwargs):
        analysing.set()
        await finish.wait()
        return {"data": "A person holding a bag stood by the path."}

    async def allowed(_hass, caller, entity_id):
        if caller.context.user_id == "waiting":
            wait_started.set()
        return caller.context.user_id not in denied

    ai = AsyncMock(side_effect=analyse)
    fetch = AsyncMock(return_value=("media-source://media_source/local/sentient/recorded.jpg", photo))
    stamp = events.stamp()
    with patch("custom_components.sentient.security_voice.allowed", allowed), \
            patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_generate", ai), \
            patch.object(events, "async_snapshot", fetch):
        first = asyncio.create_task(describe_recorded(hass, rt, context("first", None), row, stamp))
        await asyncio.wait_for(analysing.wait(), 5)
        second = asyncio.create_task(describe_recorded(hass, rt, context("waiting", None), row, stamp))
        await asyncio.wait_for(wait_started.wait(), 5)
        assert not second.done()
        if revoke_waiting_user:
            denied.add("waiting")
        finish.set()
        generated, waiting = await asyncio.gather(first, second)
    assert generated["source"] == "recorded event snapshot"
    if revoke_waiting_user:
        assert "error" in waiting and "description" not in waiting
    else:
        assert waiting == {**generated, "source": "saved event analysis"}
    fetch.assert_awaited_once()
    ai.assert_awaited_once()
    assert not photo.exists()


@pytest.mark.parametrize("bad", [None, [], {}, {"id": "../bad"}, {"camera": "../../camera"},
                                 {"start_time": float("nan")}, {"end_time": float("inf")},
                                 {"start_time": -1}, {"end_time": 1}, {"start_time": 1e300}])
async def test_invalid_event_payloads_do_not_create_evidence(hass, bad):
    obj, _, _ = setup(hass)
    data = {**event(), **bad} if isinstance(bad, dict) and bad else bad
    assert normal_event(data) is None
    assert obj.ingest(data) is None
    assert not obj.items


async def test_event_id_cannot_be_rebound_or_reopened(hass):
    obj, _, _ = setup(hass)
    original = event()
    row = obj.ingest(original)
    obj.feedback(row["id"], "cat")
    assert obj.ingest({**original, "end_time": None})["end"] == row["end"]
    assert obj.ingest({**original, "camera": "other"}) is None
    assert obj.items[row["id"]]["camera"] == "garden"
    assert obj.items[row["id"]]["feedback"]["value"] == "cat"


async def test_unique_candidate_is_not_identity_proof_and_multiple_candidates_are_ambiguous(hass):
    obj, _, _ = setup(hass)
    obj.ingest(event())
    row = await obj.async_match("camera.garden", dt_util.utcnow())
    assert row["id"] == "123.event"
    obj.alert(row["id"], "binary_sensor.garden_person", "night", "Person reported", "incident")
    assert "candidate" in obj.items[row["id"]]["alerts"][0]["link"]
    obj.ingest(event(id="124.event"))
    assert await obj.async_match("camera.garden", dt_util.utcnow()) is None


async def test_rest_matching_checks_camera_time_and_label(hass, aioclient_mock):
    obj, _, _ = setup(hass)
    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    aioclient_mock.get("http://frigate:5000/api/events", json=[event(id="cat", label="cat"), event(id="other", camera="other"), event()])
    assert (await obj.async_match("camera.garden", dt_util.utcnow()))["id"] == "123.event"


@pytest.mark.parametrize("change", ["disable", "privacy", "guest", "stop"])
async def test_late_exact_event_fetch_cannot_repopulate_evidence(hass, change):
    obj, _, rt = setup(hass)
    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    entered, release = asyncio.Event(), asyncio.Event()

    async def get(*_, **__):
        entered.set()
        await release.wait()
        return SimpleNamespace(status=200, json=AsyncMock(return_value=event()))

    with patch("custom_components.sentient.security_events.async_get_clientsession", return_value=SimpleNamespace(get=get)):
        task = asyncio.create_task(obj.async_event("camera.garden", "123.event"))
        await entered.wait()
        if change == "disable": obj.configure({**obj.options, "security_event_evidence": False, "security_conversation_context": False, "security_event_feedback": False})
        elif change == "privacy": rt.speech._privacy_generation += 1
        elif change == "guest": rt.speech._guest_generation += 1
        else: obj.async_stop()
        release.set()
        assert await task is None
    assert not obj.items


async def test_event_snapshot_is_exact_bounded_and_temporary(hass, aioclient_mock, tmp_path):
    obj, _, rt = setup(hass)
    hass.config.media_dirs = {"local": str(tmp_path)}
    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    row = obj.ingest(event())
    aioclient_mock.get("http://frigate:5000/api/events/123.event/snapshot.jpg", content=b"\xff\xd8jpeg")
    from custom_components.sentient.camsecurity import CameraSecurity
    camera = CameraSecurity(hass, {}, lambda: rt)
    generate = AsyncMock(return_value={"data": {"person": True, "description": "A person stood at the gate"}})
    with patch("custom_components.sentient.camsecurity.async_generate", generate), \
            patch("custom_components.sentient.camwake.async_wake", AsyncMock()) as wake:
        assert (await camera._describe("camera.garden", lambda: True, row))[0] is True
        wake.assert_not_awaited()
    attachment = generate.call_args.args[1]["attachments"][0]["media_content_id"]
    assert "security_event_" in attachment and "media-source://camera/" not in attachment
    assert row["_snapshot_used"] is True
    assert not list((tmp_path / "sentient").glob("security_event_*"))


async def test_html_snapshot_response_is_not_sent_as_image(hass, aioclient_mock, tmp_path):
    obj, _, _ = setup(hass)
    hass.config.media_dirs = {"local": str(tmp_path)}
    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    aioclient_mock.get("http://frigate:5000/api/events/123.event/snapshot.jpg", content=b"<html>proxy error</html>")
    assert await obj.async_snapshot(obj.ingest(event())) is None


async def test_forensic_event_does_not_reuse_record_after_source_replacement(hass):
    from homeassistant.helpers import entity_registry as er

    obj, _, _ = setup(hass)
    hass.states.async_remove("camera.garden")
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("camera", "frigate",
        f"{config.entry_id}:camera:garden", config_entry=config, suggested_object_id="garden")
    hass.states.async_set("camera.garden", "idle")
    raw = event()
    obj.ingest(raw, config)
    record = obj.forensic_event(raw["id"], "camera.garden")
    assert record["label"] == "person" and record["detector_status"] == "unknown"
    assert obj.forensic_event(raw["id"], "camera.shed") is None
    hass.config_entries.async_update_entry(config, data={"url": "http://replacement:5000"})
    assert obj.forensic_event(raw["id"]) is None


async def test_feedback_is_reversible_and_counts_only_reviewed_events(hass):
    obj, _, _ = setup(hass)
    for i in range(4):
        obj.ingest(event(id=f"event-{i}"))
    for i in range(3):
        assert obj.feedback(f"event-{i}", "cat")["changed_detector_settings"] is False
    summary = obj.feedback_summary()[0]
    assert summary["reviewed"] == 3 and summary["cat"] == 3 and summary["suggestion"]
    assert "not a measured false-positive rate" in summary["limits"]
    assert obj.feedback("event-0", "clear")["feedback"] is None
    assert obj.feedback_summary()[0]["reviewed"] == 2
    assert obj.feedback_summary()[0]["suggestion"] is None


async def test_switches_hide_feedback_links_and_context_without_erasing_retained_events(hass):
    obj, _, _ = setup(hass)
    row = obj.ingest(event())
    obj.feedback(row["id"], "cat")
    obj.focus(("conv", "device", None, None), row["id"])
    obj.configure({**obj.options, "security_event_evidence": False, "security_conversation_context": False, "security_event_feedback": False})
    assert not obj.recent() and not obj.feedback_summary() and not obj._focus
    assert obj.feedback(row["id"], "useful").get("error")
    assert row["id"] in obj.items


async def test_forgetting_removes_recent_feedback_on_an_older_event(hass, freezer):
    obj, cache, _ = setup(hass)
    obj.ingest(event())
    freezer.tick(timedelta(days=3))
    obj.feedback("123.event", "cat")
    obj.focus(("conv", "device", None, None), "123.event")
    assert obj.forget(dt_util.utcnow() - timedelta(hours=48)) == 1
    assert not obj.items and not obj._focus


async def test_shared_analysis_coalesces_and_returns_independent_values(hass):
    _, cache, _ = setup(hass)
    entered, release = asyncio.Event(), asyncio.Event()

    async def produce():
        entered.set()
        await release.wait()
        return {"summary": "A person left a parcel", "kind": "delivery", "worth": True}

    producer = AsyncMock(side_effect=produce)
    task = asyncio.create_task(cache.analyse("garden", "123.event", 1, 20, "ai.main", "neutral", producer))
    await entered.wait()
    other = asyncio.create_task(cache.analyse("camera.garden", "123.event", 1, 20, "ai.main", "neutral", producer))
    await asyncio.sleep(0)
    release.set()
    first, second = await asyncio.gather(task, other)
    first["summary"] = "modified by caller"
    assert second["summary"] == "A person left a parcel"
    assert (await cache.analyse("garden", "123.event", 1, 20, "ai.main", "neutral", producer))["summary"] == second["summary"]
    assert producer.await_count == 1 and cache.joined == 1 and cache.hits == 1


@pytest.mark.parametrize("difference", ["event", "camera", "provider", "coverage", "identity"])
async def test_incompatible_clip_analyses_are_not_shared(hass, difference):
    _, cache, _ = setup(hass)
    producer = AsyncMock(return_value={"summary": "A person arrived", "kind": "visitor", "worth": False})
    args = ["garden", "123.event", 1, 20, "ai.main", "neutral"]
    await cache.analyse(*args, producer)
    if difference == "event": args[1] = "other"
    elif difference == "camera": args[0] = "gate"
    elif difference == "provider": args[4] = "ai.other"
    elif difference == "coverage": args[3] = 30
    else: args[5] = "household"
    await cache.analyse(*args, producer)
    assert producer.await_count == 2


async def test_cache_clear_discards_an_inflight_result(hass):
    _, cache, _ = setup(hass)
    entered = asyncio.Event()

    async def produce():
        entered.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(cache.analyse("garden", "event", 1, 20, None, "neutral", produce))
    await entered.wait()
    cache.clear()
    assert await task is None
    assert not cache._cache and not cache._pending


async def test_cancelled_waiter_does_not_cancel_another_waiters_analysis(hass):
    _, cache, _ = setup(hass)
    entered, release = asyncio.Event(), asyncio.Event()

    async def produce():
        entered.set()
        await release.wait()
        return {"summary": "A visitor arrived", "kind": "visitor", "worth": False}

    first = asyncio.create_task(cache.analyse("garden", "event", 1, 20, None, "neutral", produce))
    await entered.wait()
    second = asyncio.create_task(cache.analyse("garden", "event", 1, 20, None, "neutral", produce))
    await asyncio.sleep(0)
    first.cancel()
    with pytest.raises(asyncio.CancelledError): await first
    release.set()
    assert (await second)["summary"] == "A visitor arrived"


async def test_cache_expiry_and_off_switch(hass, freezer):
    _, cache, rt = setup(hass)
    producer = AsyncMock(return_value={"summary": "A person arrived", "kind": "visitor", "worth": False})
    await cache.analyse("garden", "event", 1, 20, None, "neutral", producer)
    freezer.tick(timedelta(hours=7))
    await cache.analyse("garden", "event", 1, 20, None, "neutral", producer)
    assert producer.await_count == 2
    rt.options["share_clip_analysis"] = False
    await cache.analyse("garden", "event", 1, 20, None, "neutral", producer)
    assert producer.await_count == 3


@pytest.mark.parametrize("change", ["device", "conversation", "user", "expired", "closed", "privacy", "guest", "disabled", "unexposed"])
async def test_security_focus_cannot_leak_to_another_owner_or_context(hass, freezer, change, hass_admin_user):
    from custom_components.sentient.security_voice import SecurityEventTool
    obj, _, rt = setup(hass)
    obj.ingest(event())
    session = VoiceSession("conversation", ("speaker", None, hass_admin_user.id), dt_util.utcnow())
    token = current_session.set(session)
    exposure = True
    try:
        with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
                patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
            result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args={"event_id": "123.event"}), context(hass_admin_user.id))
            assert result["event"]["id"] == "123.event"
        ctx = context(hass_admin_user.id)
        if change == "device": ctx = context(hass_admin_user.id, device="other_speaker")
        elif change == "conversation": session.id = "other_conversation"
        elif change == "user": session.owner = ("speaker", None, "other")
        elif change == "expired": freezer.tick(timedelta(minutes=6))
        elif change == "closed": session.closed = True
        elif change == "privacy": rt.speech._privacy_generation += 1
        elif change == "guest": rt.speech.guest_mode = True
        elif change == "disabled": obj.options["security_conversation_context"] = False
        else: exposure = False
        with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
                patch("custom_components.sentient.security_voice.async_should_expose", return_value=exposure):
            result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args={"action": "current"}), ctx)
        assert "event_id" not in result
    finally:
        current_session.reset(token)


async def test_current_question_reads_current_reports_and_does_not_infer_identity(hass, hass_admin_user):
    from custom_components.sentient.security_voice import SecurityEventTool
    obj, _, rt = setup(hass, camera_security_sensors=["binary_sensor.garden_person"])
    obj.ingest(event())
    hass.states.async_set("binary_sensor.garden_person", "off", {"friendly_name": "Garden Person"})
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args={"event_id": "123.event", "action": "current"}), context(hass_admin_user.id))
    assert result["current_reports"][0]["state"] == "off"
    assert "cannot prove" in result["limits"] and "same person" in result["limits"]


@pytest.mark.parametrize("first", ["automatic", "question"])
async def test_both_clip_paths_share_one_compatible_analysis(hass, first):
    from tests.test_phase3 import _setup
    hass.states.async_set("camera.garden", "idle")
    entry = await _setup(hass, share_clip_analysis=True, clip_watch=True, clip_cameras=["camera.garden"], event_clips=True,
                         security_event_evidence=True)
    rt = entry.runtime_data
    raw = event()
    rt.security_events.ingest(raw)
    review = {**raw, "id": "review", "severity": "alert", "data": {"detections": [raw["id"]]}}
    with patch.object(rt.clipwatch, "_ask_ai", AsyncMock(return_value={"summary": "A person left a parcel", "kind": "delivery", "worth": True})) as model, \
            patch.object(rt.watches, "spend", return_value=True) as spend:
        if first == "automatic":
            assert "recorded" in await rt.clipwatch.async_watch(review)
            assert (await rt.clips.async_what_happened("camera.garden", event_id=raw["id"]))["what_happened"] == "A person left a parcel"
        else:
            assert "what_happened" in await rt.clips.async_what_happened("camera.garden", event_id=raw["id"])
            assert "recorded" in await rt.clipwatch.async_watch(review)
    assert model.await_count == 1 and spend.call_count == 1
    assert rt.clip_analysis.hits == 1


async def test_custom_clip_question_bypasses_generic_cache(hass):
    from tests.test_phase3 import _setup
    hass.states.async_set("camera.garden", "idle")
    entry = await _setup(hass, share_clip_analysis=True, clip_watch=True, clip_cameras=["camera.garden"], event_clips=True,
                         security_event_evidence=True)
    rt = entry.runtime_data
    raw = event()
    rt.security_events.ingest(raw)
    rt.security_events.analysis(raw["id"], "garden", {"summary": "A visitor arrived"})
    with patch.object(rt.clips, "async_save_clip", AsyncMock(return_value="media-source://clip.mp4")), \
            patch("custom_components.sentient.clips.async_generate", AsyncMock(return_value={"data": "A red coat"})) as model:
        assert (await rt.clips.async_what_happened("camera.garden", question="What colour was the coat?", event_id=raw["id"]))["what_happened"] == "A red coat"
    assert model.await_count == 1 and rt.clip_analysis.hits == 0
    assert rt.security_events.items[raw["id"]]["analysis"]["summary"] == "A visitor arrived"


async def test_feedback_websocket_requires_admin_and_enabled_setting(hass, hass_ws_client, hass_read_only_user):
    from tests.test_phase3 import _setup
    entry = await _setup(hass, security_event_feedback=True, clip_cameras=["camera.garden"])
    entry.runtime_data.security_events.ingest(event())
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/security/event/feedback", "event_id": "123.event", "value": "cat"})
    result = await ws.receive_json()
    assert result["success"] and result["result"]["feedback"]["value"] == "cat"
    entry.runtime_data.security_events.options["security_event_feedback"] = False
    await ws.send_json({"id": 2, "type": "sentient/security/event/feedback", "event_id": "123.event", "value": "useful"})
    assert not (await ws.receive_json())["success"]
    refresh = await hass.auth.async_create_refresh_token(hass_read_only_user, client_id="https://test.example")
    other = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await other.send_json({"id": 1, "type": "sentient/security/event/feedback", "event_id": "123.event", "value": "cat"})
    assert not (await other.receive_json())["success"]


async def test_bound_post_alert_clip_never_substitutes_the_latest_event(hass):
    from tests.test_phase3 import _setup
    entry = await _setup(hass, event_clips=True, security_event_evidence=True, clip_cameras=["camera.garden"])
    rt = entry.runtime_data
    raw = event()
    rt.security_events.ingest(raw)
    with patch.object(rt.clips, "async_latest_event", AsyncMock()) as latest, \
            patch.object(rt.clips, "async_save_clip", AsyncMock(return_value="media-source://clip.mp4")) as save, \
            patch("custom_components.sentient.clips.async_generate", AsyncMock(return_value={"data": "A person walked past"})):
        result = await rt.clips.async_what_happened("camera.garden", event_id=raw["id"])
    assert result["event_id"] == raw["id"]
    assert save.call_args.args[0] == raw["id"]
    latest.assert_not_awaited()
    assert rt.security_events.items[raw["id"]]["has_clip"] and rt.security_events.items[raw["id"]]["has_snapshot"]


async def test_security_alert_binds_the_chosen_event_and_reviews_that_id(hass):
    from tests.test_camera_security_reliability import security
    obj, rt = security(hass, security_event_evidence=True, clip_cameras=["camera.garden"], camera_security_describe=False)
    rt.options = obj.options
    rt.security_events = SecurityEvents(hass, "test", obj.options, lambda: rt)
    rt.security_events.ingest(event())
    rt.clips = SimpleNamespace(enabled=True, _stamp=lambda: (), async_after_alert=AsyncMock())
    with patch("custom_components.sentient.camsecurity.camera_for", return_value="camera.garden"):
        await obj._async_alert("binary_sensor.garden_person", "Person reported", reason="night")
        await asyncio.sleep(0)
    assert rt.timeline.mark.call_args.kwargs["event_id"] == "123.event"
    assert rt.clips.async_after_alert.call_args.args[-1] == "123.event"
    assert rt.security_events.items["123.event"]["alerts"][0]["reason"] == "night"


async def test_ambiguous_event_keeps_plain_alert_without_wrong_clip_review(hass):
    from tests.test_camera_security_reliability import security
    obj, rt = security(hass, security_event_evidence=True, clip_cameras=["camera.garden"], camera_security_describe=False)
    rt.options = obj.options
    rt.security_events = SecurityEvents(hass, "test", obj.options, lambda: rt)
    rt.security_events.ingest(event())
    rt.security_events.ingest(event(id="other.event"))
    rt.clips = SimpleNamespace(enabled=True, _stamp=lambda: (), async_after_alert=AsyncMock())
    with patch("custom_components.sentient.camsecurity.camera_for", return_value="camera.garden"):
        await obj._async_alert("binary_sensor.garden_person", "Person reported", reason="night")
    rt.timeline.mark.assert_not_called()
    rt.clips.async_after_alert.assert_not_awaited()


async def test_feedback_voice_requires_admin_and_records_only_the_selected_event(hass, hass_admin_user, hass_read_only_user):
    from custom_components.sentient.security_voice import SecurityFeedbackTool
    obj, _, rt = setup(hass)
    obj.ingest(event())
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
        denied = await SecurityFeedbackTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_feedback", tool_args={"event_id": "123.event", "value": "cat"}), context(hass_read_only_user.id))
        assert "error" in denied and not obj.items["123.event"].get("feedback")
        result = await SecurityFeedbackTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_feedback", tool_args={"event_id": "123.event", "value": "cat"}), context(hass_admin_user.id))
    assert result["feedback"]["value"] == "cat" and result["changed_detector_settings"] is False


async def test_user_permissions_and_failed_exposure_lookup_deny_event_read(hass, hass_read_only_user, hass_admin_user):
    from custom_components.sentient.security_voice import SecurityEventTool
    obj, _, rt = setup(hass)
    obj.ingest(event())
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.check_entity.return_value = False
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_should_expose", return_value=True), \
            patch.object(type(hass.auth), "async_get_user", AsyncMock(return_value=user)):
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args={"event_id": "123.event"}), context(hass_read_only_user.id))
    assert "123.event" not in str(result)
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_should_expose", side_effect=KeyError("not loaded")):
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args={"event_id": "123.event"}), context(hass_admin_user.id))
    assert "123.event" not in str(result)


async def test_forgetting_removes_new_analysis_of_an_old_event(hass, freezer):
    obj, _, _ = setup(hass)
    obj.ingest(event())
    freezer.tick(timedelta(days=3))
    obj.analysis("123.event", "garden", {"summary": "A new private analysis"})
    assert obj.forget(dt_util.utcnow() - timedelta(hours=48)) == 1
    assert not obj.items


async def test_retention_still_expires_records_when_features_are_off(hass, freezer):
    obj, _, _ = setup(hass)
    obj.ingest(event())
    obj.configure({**obj.options, "security_event_evidence": False, "security_conversation_context": False, "security_event_feedback": False})
    freezer.tick(timedelta(days=8))
    obj._expire(dt_util.utcnow())
    assert not obj.items
    obj.async_stop()


async def test_settings_offer_clip_sharing_and_keep_the_evidence_features_on(hass, hass_ws_client, hass_admin_user):
    from tests.test_phase3 import _setup
    await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    result = (await ws.receive_json())["result"]
    offered = {field["name"] for group in result["groups"] for field in group["schema"]}
    always = {"security_event_evidence", "security_conversation_context", "security_event_feedback"}
    assert result["data"]["share_clip_analysis"] is False and "share_clip_analysis" in offered
    assert all(result["data"][key] is True for key in always) and not always & offered  # 1.63.0: always on
    api = await llm.async_get_api(hass, "sentient", context(hass_admin_user.id))
    assert {"sentient_security_event", "sentient_security_feedback"} <= {tool.name for tool in api.tools}


async def test_ambiguous_camera_names_are_not_silently_resolved(hass):
    from custom_components.sentient.security_voice import camera_named
    setup(hass)
    hass.states.async_set("camera.front_door", "idle", {"friendly_name": "Front Door"})
    hass.states.async_set("camera.front_garden", "idle", {"friendly_name": "Front Garden"})
    assert camera_named(hass, "front") is None
    assert camera_named(hass, "front door") == "camera.front_door"


async def test_event_read_rechecks_privacy_after_permission_lookup(hass, hass_admin_user):
    from custom_components.sentient.security_voice import SecurityEventTool
    obj, _, rt = setup(hass)
    obj.ingest(event())

    async def permitted(*_):
        obj.invalidate()
        obj.items.clear()
        return True

    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.allowed", permitted):
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args={"event_id": "123.event"}), context(hass_admin_user.id))
    assert "event" not in result and "123.event" not in str(result)


async def test_settings_changes_during_mqtt_subscription_do_not_leak_or_duplicate(hass):
    obj, _, _ = setup(hass)
    MockConfigEntry(domain="mqtt").add_to_hass(hass)
    first, second, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = []
    unsub = Mock()

    async def subscribe(*args):
        calls.append(args)
        (first if len(calls) == 1 else second).set()
        await finish.wait()
        return unsub

    with patch("homeassistant.components.mqtt.async_wait_for_mqtt_client", AsyncMock(return_value=True)), \
            patch("homeassistant.components.mqtt.async_subscribe", subscribe):
        obj.configure(obj.options)
        await first.wait()
        obj.configure(dict(obj.options))
        await second.wait()
        finish.set()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert len(calls) == 2 and obj._unsub is unsub and obj._subscribing is None
        obj.configure({**obj.options, "security_event_evidence": False, "security_conversation_context": False, "security_event_feedback": False})
        unsub.assert_called_once()
    obj.async_stop()


async def test_late_snapshot_preparation_does_not_wake_camera_after_forgetting(hass):
    from tests.test_camera_security_reliability import security
    obj, rt = security(hass)

    async def snapshot(_):
        rt.speech._privacy_generation += 1
        return None

    rt.security_events = SimpleNamespace(async_snapshot=snapshot)
    stamp = rt.speech._privacy_generation
    with patch("custom_components.sentient.camwake.async_wake", AsyncMock()) as wake:
        assert await obj._describe("camera.garden", lambda: stamp == rt.speech._privacy_generation, event()) == (None, None)
        wake.assert_not_awaited()


async def test_a_settings_change_clears_shared_answers_and_focus(hass):
    from tests.test_phase3 import _setup
    entry = await _setup(hass, share_clip_analysis=True, security_event_evidence=True,
                         security_conversation_context=True, security_event_feedback=True, clip_cameras=["camera.garden"])
    rt = entry.runtime_data
    rt.security_events.ingest(event())
    rt.security_events.focus(("conversation", "speaker", None, None), "123.event")
    await rt.clip_analysis.analyse("garden", "123.event", 1, 20, None, "neutral",
                                   AsyncMock(return_value={"summary": "A visitor arrived", "worth": False, "kind": "visitor"}))
    assert rt.clip_analysis._cache and rt.security_events._focus
    hass.config_entries.async_update_entry(entry, options={**entry.data, "share_clip_analysis": False})
    await hass.async_block_till_done()
    assert not rt.clip_analysis._cache and not rt.security_events._focus  # a settings change drops shared answers
    assert "123.event" in rt.security_events.items  # retained until expiry/forget, as the setting describes


async def test_event_and_cache_storage_are_bounded(hass):
    obj, cache, _ = setup(hass)
    now = dt_util.utcnow().timestamp()
    from custom_components.sentient.security_events import MAX_EVENTS

    assert MAX_EVENTS >= 2800  # a week of a busy house's cameras
    for i in range(MAX_EVENTS + 5):
        obj.ingest(event(id=f"event-{i}", start_time=now - 4000 + i))
    assert len(obj.items) == MAX_EVENTS and "event-0" not in obj.items and f"event-{MAX_EVENTS + 4}" in obj.items
    producer = AsyncMock(return_value={"summary": "A visitor arrived", "worth": False, "kind": "visitor"})
    for i in range(105):
        await cache.analyse("garden", f"event-{i}", 1, 20, None, "neutral", producer)
    assert len(cache._cache) == 100


async def test_review_of_multiple_events_is_not_shared_or_bound_to_the_first(hass):
    from tests.test_phase3 import _setup
    entry = await _setup(hass, share_clip_analysis=True, clip_watch=True, clip_cameras=["camera.garden"],
                         security_event_evidence=True)
    rt = entry.runtime_data
    raw = event()
    rt.security_events.ingest(raw)
    review = {**raw, "id": "review", "severity": "alert", "data": {"detections": [raw["id"], "other.event"]}}
    with patch.object(rt.clipwatch, "_ask_ai", AsyncMock(return_value={"summary": "Two people passed", "worth": False, "kind": "visitor"})):
        result = await rt.clipwatch.async_watch(review)
    assert result["recorded"]["event_bound"] is False and result["recorded"]["event"] is None
    assert "thumbnail" not in rt.clipwatch.summaries()["recent"][0]
    assert not rt.clip_analysis._cache
    assert not rt.security_events.items[raw["id"]].get("analysis")


async def test_permissions_are_rechecked_when_camera_exposure_changes_during_auth(hass, hass_read_only_user):
    from custom_components.sentient.security_voice import allowed
    visible = True
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.check_entity.return_value = True

    async def get_user(*_):
        nonlocal visible
        visible = False
        return user

    with patch("custom_components.sentient.security_voice.async_should_expose", side_effect=lambda *_: visible), \
            patch.object(type(hass.auth), "async_get_user", get_user):
        assert await allowed(hass, context(hass_read_only_user.id), "camera.garden") is False


@pytest.mark.parametrize("ambiguous", [False, True])
async def test_latest_alert_question_selects_unique_recent_alert_or_asks_which(hass, ambiguous, hass_admin_user):
    from custom_components.sentient.security_voice import SecurityEventTool
    obj, _, rt = setup(hass)
    obj.ingest(event())
    obj.alert("123.event", "binary_sensor.person", "night", "Person reported", None)
    obj.ingest(event(id="other.event"))
    if ambiguous:
        obj.alert("other.event", "binary_sensor.person", "night", "Another detection", None)
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args={"action": "latest_alert"}), context(hass_admin_user.id))
    if ambiguous:
        assert len(result["choose_event"]) == 2 and "event" not in result
    else:
        assert result["event"]["id"] == "123.event"


async def test_empty_event_list_does_not_request_impossible_clarification(hass, hass_admin_user):
    from custom_components.sentient.security_voice import select
    _, _, rt = setup(hass)
    row, result = await select(hass, rt, context(hass_admin_user.id))
    assert row is None and result["events"] == [] and "choose_event" not in result


async def test_stationary_vehicle_tracks_do_not_hide_a_different_moving_vehicle(hass):
    events, _cache, rt = setup(hass)
    added = []
    rt.incidents = SimpleNamespace(add=lambda *a, **k: added.append(k.get("event_id")))
    parked = event(id="parked.car", label="car", end_time=None)
    events.ingest(parked)
    assert not added
    still = events.ingest({**parked, "stationary": True, "position_changes": 0})
    ended = events.ingest({**parked, "end_time": dt_util.utcnow().timestamp()})
    assert still["parked"] and ended["parked"] and not added

    moving = event(id="moving.car", label="car", end_time=None, stationary=False, position_changes=3)
    assert not events.ingest(moving).get("parked")
    assert added == ["moving.car"]
    assert not events.ingest({**moving, "stationary": True}).get("parked")
    other = events.ingest(event(id="second.car", label="car", stationary=False, position_changes=4))
    person = events.ingest(event(id="person.event"))
    assert not other.get("parked") and not person.get("parked")
    assert added[-2:] == ["second.car", "person.event"]


async def test_camera_alert_can_attach_a_frigate_event_that_arrives_after_the_alert(hass):
    from tests.test_camera_security_reliability import security

    obj, rt = security(hass, security_event_evidence=True, clip_cameras=["camera.garden"], camera_security_describe=False)
    rt.options = obj.options
    rt.security_events = SecurityEvents(hass, "test", obj.options, lambda: rt)
    rt.security_events._unsub = Mock()
    waiting = asyncio.Event()
    release = asyncio.Event()

    async def wait_for_mqtt(_delay):
        waiting.set()
        await release.wait()

    with patch("custom_components.sentient.camsecurity.camera_for", return_value="camera.garden"), \
            patch("custom_components.sentient.security_events.frigate_url", return_value=None), \
            patch("custom_components.sentient.security_events.asyncio", SimpleNamespace(sleep=wait_for_mqtt)):
        task = asyncio.create_task(obj._async_alert("binary_sensor.garden_person", "Person reported", reason="night"))
        await waiting.wait()
        rt.timeline.add.assert_called_once()
        rt.timeline.mark.assert_not_called()
        rt.security_events.ingest(event())
        release.set()
        await task

    rt.timeline.add.assert_called_once()
    assert rt.timeline.mark.call_args.kwargs["event_id"] == "123.event"


async def test_calendar_day_history_excludes_other_dates_in_retained_and_frigate_records(hass, aioclient_mock):
    obj, _, _ = setup(hass)
    since = int(dt_util.utcnow().timestamp()) - 172800
    before = since + 86400
    previous = event(id="previous", start_time=since - 1, end_time=since + 3)
    during = event(id="right-at-start", start_time=since, end_time=since + 2)
    following = event(id="next-midnight", start_time=before, end_time=before + 20)
    for row in (previous, during, following):
        obj.ingest(row)
    visits, source = await obj.async_activity("camera.garden", since, "person", before=before)
    assert source == "Sentient's retained Frigate events"
    assert [v["id"] for v in visits] == ["right-at-start"]

    obj.items.clear()
    from homeassistant.helpers import entity_registry as er

    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    hass.states.async_remove("camera.garden")
    er.async_get(hass).async_get_or_create(
        "camera", "frigate", f"{config.entry_id}:camera:garden", config_entry=config,
        suggested_object_id="garden",
    )
    aioclient_mock.get("http://frigate:5000/api/events", json=[previous, during, following])
    visits, source = await obj.async_activity("camera.garden", since, "person", before=before)
    assert source == "Frigate event history"
    assert [v["id"] for v in visits] == ["right-at-start"]
    only_request, = aioclient_mock.mock_calls
    assert only_request[1].query["before"] == str(before)


async def test_a_visits_clips_play_in_order_without_showing_anything_twice(hass):
    """29 Dec, Conah: somebody hanging around is the clip that matters, and Frigate splits it into several events."""
    events, _, _ = setup(hass)
    now = dt_util.utcnow().timestamp()
    for name, start, end, extra in (("a", 100, 70, {}), ("inside", 95, 80, {}), ("overlaps", 80, 50, {}), ("later", 40, 20, {}),
                                    ("cat", 60, 30, {"label": "cat"}), ("lost", 18, 10, {"has_clip": False})):
        events.ingest(event(id=name, start_time=now - start, end_time=now - end, **extra))
    [visit] = events.visits()
    assert [(c["clip"].split("/")[-2], c.get("last")) for c in visit["clips"]] == [("a", None), ("overlaps", 20.0), ("later", None)]


async def test_exact_source_binding_prevents_cross_server_event_or_clip_reuse(hass, aioclient_mock, tmp_path):
    from homeassistant.helpers import entity_registry as er
    from custom_components.sentient.clips import Clips
    from custom_components.sentient.clipwatch import ClipWatch

    first = MockConfigEntry(domain="frigate", data={"url": "http://one:5000"})
    second = MockConfigEntry(domain="frigate", data={"url": "http://two:5000"})
    first.add_to_hass(hass)
    second.add_to_hass(hass)
    reg = er.async_get(hass)
    camera = reg.async_get_or_create("camera", "frigate", f"{second.entry_id}:camera:drive",
                                    suggested_object_id="garden", config_entry=second).entity_id
    events, cache, rt = setup(hass, event_clips=True, clip_watch=True)
    raw = event(camera="drive")
    assert events.ingest(raw) is None  # shared MQTT prefix has no server identity
    row = events.ingest(raw, second)
    assert row and row["camera"] == camera.removeprefix("camera.") and row.get("origin")
    assert events.describe(row)["clip"] is None  # notification link has no server selector
    clips = Clips(hass, rt.options, lambda: rt)
    hass.config.media_dirs = {"local": str(tmp_path)}
    aioclient_mock.get("http://two:5000/api/events", json=[raw])
    latest = await clips.async_latest_event(camera)
    assert latest["id"] == raw["id"] and latest["camera"] == camera.removeprefix("camera.")
    aioclient_mock.get(f"http://two:5000/api/events/{raw['id']}/clip.mp4", content=b"clip")
    assert (await clips.async_save_clip(raw["id"], camera, name="test.mp4")).endswith("test.mp4")
    assert await clips.async_latest_event("camera.unmapped") is None
    assert await clips.async_save_clip(raw["id"], "camera.unmapped") is None
    watcher = ClipWatch(hass, "test", rt.options, lambda: rt)
    assert "ambiguous" in (await watcher.async_watch({"camera": "drive", "id": "review"}))["skipped"]
    producer = AsyncMock(return_value={"summary": "One exact clip", "kind": "visitor"})
    await cache.analyse("garden", raw["id"], row["start"], row["end"], None, "neutral", producer, source="first")
    await cache.analyse("garden", raw["id"], row["start"], row["end"], None, "neutral", producer, source="second")
    assert producer.await_count == 2
    # A server URL replacement invalidates the stored origin instead of treating
    # the old event as a new recording from that server.
    hass.config_entries.async_update_entry(second, data={"url": "http://replacement:5000"})
    assert await events.async_snapshot(row) is None


async def test_distinct_mqtt_prefix_keeps_qualified_security_and_clip_ingestion(hass):
    import json
    from homeassistant.helpers import entity_registry as er
    from custom_components.sentient.clipwatch import ClipWatch

    first = MockConfigEntry(domain="frigate", data={"url": "http://one:5000", "topic_prefix": "first"})
    second = MockConfigEntry(domain="frigate", data={"url": "http://two:5000", "topic_prefix": "second"})
    first.add_to_hass(hass)
    second.add_to_hass(hass)
    reg = er.async_get(hass)
    camera = reg.async_get_or_create("camera", "frigate", f"{first.entry_id}:camera:drive",
                                    suggested_object_id="garden", config_entry=first).entity_id
    events, _, rt = setup(hass, clip_watch=True, clip_source="frigate", clip_cameras=[camera])
    raw = event(camera="drive")
    message = SimpleNamespace(topic="first/events", payload=json.dumps({"type":"end", "after":raw}))
    watcher = ClipWatch(hass, "test", rt.options, lambda: rt)
    watcher.via = "mqtt"
    assert watcher._review_source(camera)
    with patch.object(events, "_place") as place:
        events._message(message)
        assert events.items[raw["id"]]["camera"] == camera.removeprefix("camera.")
        assert events.items[raw["id"]].get("origin")
        place.assert_called_once()
    review = {**raw, "id":"review", "severity":"alert", "data":{"detections":[raw["id"]]}}
    with patch.object(watcher, "async_watch", AsyncMock()) as watch:
        watcher._message(SimpleNamespace(topic="first/reviews", payload=json.dumps({"type":"genai", "after":review})))
        await hass.async_block_till_done()
        watch.assert_awaited_once()
        assert watch.await_args.args[0]["camera"] == camera.removeprefix("camera.")
    # A second source taking the same prefix makes a new message ambiguous.
    hass.config_entries.async_update_entry(second, data={"url":"http://two:5000", "topic_prefix":"first"})
    assert not watcher._review_source(camera)
    assert not watcher.describes(camera)
    message.payload = json.dumps({"type":"end", "after":{**raw, "id":"ambiguous"}})
    events._message(message)
    assert "ambiguous" not in events.items and raw["id"] in events.items


@pytest.mark.parametrize("change, valid", [
    ({}, True), ({"camera": "another_camera"}, False),
    ({"has_clip": False}, False), ({"camera": None}, False),
])
async def test_latest_event_respects_frigate_retention_and_exact_metadata(hass, aioclient_mock, change, valid):
    from custom_components.sentient.clips import Clips

    MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"}).add_to_hass(hass)
    _, _, rt = setup(hass)
    clips = Clips(hass, rt.options, lambda: rt)
    start = (dt_util.utcnow() - timedelta(days=10)).timestamp()
    raw = event(start_time=start, end_time=start + 20, **change)
    assert normal_event(raw) is None  # still outside the seven-day local event index
    aioclient_mock.get("http://frigate:5000/api/events", json=[raw])
    found = await clips.async_latest_event("camera.garden")
    assert bool(found) is valid
    if valid:
        assert found["id"] == raw["id"]
        assert await clips.async_latest_event("camera.garden", since=start + 1) is None


@pytest.mark.parametrize("change", ["none", "url", "upstream", "removed"])
@pytest.mark.parametrize("empty", [False, True])
async def test_remote_history_response_is_bound_to_the_source_at_dispatch(hass, change, empty):
    from homeassistant.helpers import entity_registry as er
    from custom_components.sentient.frigate_source import camera_source, origin

    events, _, _ = setup(hass)
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate.invalid"})
    config.add_to_hass(hass)
    registry = er.async_get(hass)
    camera = registry.async_get_or_create(
        "camera", "frigate", f"{config.entry_id}:camera:garden", config_entry=config,
        suggested_object_id="garden",
    ).entity_id
    old_binding = camera_source(hass, camera)
    raw = event()
    since = raw["start_time"] - 60

    async def received():
        # The request has already left for the original source. A positive
        # result and an empty result are equally stale when the binding moves.
        if change == "url":
            hass.config_entries.async_update_entry(config, data={"url": "http://replacement.invalid"})
        elif change == "upstream":
            registry.async_update_entity(camera, new_unique_id=f"{config.entry_id}:camera:replacement")
        elif change == "removed":
            await hass.config_entries.async_remove(config.entry_id)
        return [] if empty else [raw]

    response = SimpleNamespace(status=200, json=AsyncMock(side_effect=received))
    transport = AsyncMock()
    transport.__aenter__.return_value = response
    client = SimpleNamespace(get=Mock(return_value=transport))
    with (patch("custom_components.sentient.security_events.async_get_clientsession", return_value=client),
          patch.object(events, "_activity_visits", wraps=events._activity_visits) as visits):
        result, source = await events.async_activity(camera, since, "person")
    client.get.assert_called_once()
    assert client.get.call_args.args[0] == "http://frigate.invalid/api/events"
    assert client.get.call_args.kwargs["params"]["cameras"] == "garden"
    assert not events.items  # remote lookup never stores or extends local retention
    if change != "none":
        assert (result, source) == (None, None)
        # Only the initial retained lookup's empty grouping is allowed; no
        # response data (including absence) is interpreted after source change.
        assert visits.call_count == 1
    else:
        assert source == "Frigate event history"
        assert visits.call_count == 2
        if empty:
            assert result == []
        else:
            assert [row["id"] for row in result] == [raw["id"]]
            remote_rows = visits.call_args.args[0]
            assert remote_rows[0]["origin"] == origin(old_binding)
            assert "origin" not in result[0] and "frigate.invalid" not in str(result)


async def test_detector_rejection_and_household_correction_are_not_positive_history(hass, aioclient_mock):
    from homeassistant.helpers import entity_registry as er

    obj, _, rt = setup(hass)
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    hass.states.async_remove("camera.garden")
    er.async_get(hass).async_get_or_create(
        "camera", "frigate", f"{config.entry_id}:camera:garden", config_entry=config,
        suggested_object_id="garden",
    )
    hass.states.async_set("camera.garden", "idle", {"friendly_name": "Garden camera"})
    rt.incidents = SimpleNamespace(add=Mock(), enabled=False)
    rejected = event(id="rejected", false_positive=True)
    corrected = event(id="corrected", false_positive=False)
    obj.ingest(rejected, config)
    rt.incidents.add.assert_not_called()
    obj.ingest(corrected, config)
    rt.incidents.add.assert_called_once()
    obj.feedback("corrected", "cat")
    assert obj.items["rejected"]["false_positive"] is True
    assert obj.items["corrected"]["label"] == "person"
    assert obj.items["corrected"]["feedback"]["value"] == "cat"
    since = corrected["start_time"] - 30
    assert obj.activity("garden", since, label="person") == []
    aioclient_mock.get("http://frigate:5000/api/events", json=[rejected, corrected])
    assert await obj.async_activity("camera.garden", since, "person") == (None, None)
    obj.feedback("corrected", "clear")
    visits, source = await obj.async_activity("camera.garden", since, "person")
    assert source == "Sentient's retained Frigate events"
    assert [v["ids"] for v in visits] == [["corrected"]]


@pytest.mark.parametrize("why", ["hidden", "replacement"])
@pytest.mark.parametrize("action", ["list", "detail", "current", "latest_alert"])
async def test_voice_event_scope_never_exposes_hidden_or_replaced_source(hass, why, action, hass_admin_user):
    from homeassistant.helpers import entity_registry as er
    from custom_components.sentient.security_voice import SecurityEventTool

    opts = {"security_event_hidden_zones": ["garden/private"]} if why == "hidden" else {}
    events, _, rt = setup(hass, **opts)
    config = MockConfigEntry(domain="frigate", data={"url": "http://old-camera.invalid:5000"})
    config.add_to_hass(hass)
    hass.states.async_remove("camera.garden")
    registered = er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                         config_entry=config, suggested_object_id="garden")
    assert registered.entity_id == "camera.garden"
    hass.states.async_set("camera.garden", "idle")
    raw = event(entered_zones=["private" if why == "hidden" else "yard"])
    row = events.ingest(raw, config)
    assert row["origin"] and raw["id"] in events.items
    events.analysis(raw["id"], "garden", {"summary": "Synthetic restricted camera description"})
    events.alert(raw["id"], "binary_sensor.person", "night", "Person reported", None)
    if why == "replacement":
        hass.config_entries.async_update_entry(config, data={"url": "http://new-camera.invalid:5000"})
    args = {"action": action, "camera": "camera.garden"}
    if action in ("detail", "current"):
        args["event_id"] = raw["id"]
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_should_expose", return_value=True), \
            patch("custom_components.sentient.security_voice.async_generate", AsyncMock()) as generate, \
            patch.object(events, "async_snapshot", AsyncMock()) as fetch:
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event", tool_args=args), context(hass_admin_user.id))
    assert raw["id"] not in str(result) and "Synthetic restricted" not in str(result)
    assert "event" not in result and "choose_event" not in result
    fetch.assert_not_awaited()
    generate.assert_not_awaited()


@pytest.mark.parametrize("private", ["guest", "satellite"])
async def test_explicit_event_detail_obeys_history_privacy(hass, private, hass_admin_user):
    from custom_components.sentient.security_voice import SecurityEventTool

    events, _, rt = setup(hass)
    events.ingest(event())
    session = VoiceSession("private-conversation", ("speaker", "assist_satellite.private", hass_admin_user.id), dt_util.utcnow())
    token = current_session.set(session)
    if private == "guest":
        rt.speech.guest_mode = True
    else:
        rt.profiles = SimpleNamespace(for_device=lambda _: {}, for_speaker=lambda _: {"private": True})
    try:
        with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
                patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
            result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event",
                tool_args={"action": "detail", "event_id": "123.event"}), context(hass_admin_user.id))
        assert "123.event" not in str(result) and "event" not in result
    finally:
        current_session.reset(token)


async def test_voice_event_detail_rechecks_source_after_alert_permission(hass, hass_admin_user):
    from homeassistant.helpers import entity_registry as er
    from custom_components.sentient.security_voice import SecurityEventTool

    events, _, rt = setup(hass)
    config = MockConfigEntry(domain="frigate", data={"url": "http://old-camera.invalid:5000"})
    config.add_to_hass(hass)
    hass.states.async_remove("camera.garden")
    registered = er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                         config_entry=config, suggested_object_id="garden")
    assert registered.entity_id == "camera.garden"
    hass.states.async_set("camera.garden", "idle")
    row = events.ingest(event(), config)
    assert row["id"] in events.items
    events.alert(row["id"], "binary_sensor.person", "night", "Person reported", None)

    async def permitted(_hass, _context, entity):
        if entity == "binary_sensor.person":
            hass.config_entries.async_update_entry(config, data={"url": "http://new-camera.invalid:5000"})
        return True

    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.allowed", side_effect=permitted):
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event",
            tool_args={"action": "detail", "event_id": row["id"]}), context(hass_admin_user.id))
    assert row["id"] not in str(result) and "event" not in result


async def test_snapshot_description_cannot_survive_zone_change_during_analysis(hass, tmp_path, hass_admin_user):
    from custom_components.sentient.focus import current_request
    from custom_components.sentient.security_voice import SecurityEventTool

    events, _, rt = setup(hass, camera_security_describe=True)
    raw = event(entered_zones=["yard"])
    events.ingest(raw)
    photo = tmp_path / "recorded.jpg"
    photo.write_bytes(b"synthetic camera fixture")

    async def analyse(*_args, **_kwargs):
        events.ingest({**raw, "entered_zones": ["path"]})
        return {"data": "A synthetic person stood in the old yard view."}

    token = current_request.set("What did the person look like?")
    try:
        with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
                patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
                patch("custom_components.sentient.security_voice.allowed", AsyncMock(return_value=True)), \
                patch("custom_components.sentient.security_voice.async_generate", side_effect=analyse), \
                patch.object(events, "async_snapshot", AsyncMock(return_value=("media-source://synthetic.jpg", photo))):
            result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event",
                tool_args={"action": "describe", "event_id": raw["id"], "camera": "camera.garden"}), context(hass_admin_user.id, device=None))
        assert "error" in result and "description" not in result
        assert "snapshot_analysis" not in events.items[raw["id"]]
        assert not photo.exists()
    finally:
        current_request.reset(token)


async def test_voice_event_detail_keeps_visible_mixed_zone_event_without_hidden_zone_name(hass, hass_admin_user):
    from custom_components.sentient.security_voice import SecurityEventTool

    events, _, rt = setup(hass, security_event_hidden_zones=["garden/private"])
    events.ingest(event(entered_zones=["yard", "private"]))
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
        result = await SecurityEventTool().async_call(hass, llm.ToolInput(tool_name="sentient_security_event",
            tool_args={"action": "detail", "event_id": "123.event"}), context(hass_admin_user.id))
    assert result["event"]["id"] == "123.event" and result["event"]["zones"] == ["yard"]


async def test_exact_legacy_description_binds_metadata_once_and_reuses_saved_description(hass, tmp_path, aioclient_mock, hass_admin_user):
    from homeassistant.helpers import entity_registry as er
    from custom_components.sentient.focus import current_request
    from custom_components.sentient.security_voice import SecurityEventTool

    events, _, rt = setup(hass, camera_security_describe=True)
    raw = event()
    legacy = events.ingest(raw)
    assert not legacy.get("origin")
    config = MockConfigEntry(domain="frigate", data={"url": "http://camera.invalid:5000"})
    config.add_to_hass(hass)
    hass.states.async_remove("camera.garden")
    registered = er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                                        config_entry=config, suggested_object_id="garden")
    assert registered.entity_id == "camera.garden"
    hass.states.async_set("camera.garden", "idle")
    aioclient_mock.get(f"http://camera.invalid:5000/api/events/{raw['id']}", json=raw)
    photo = tmp_path / "recorded.jpg"
    photo.write_bytes(b"synthetic fixture")
    fetch = AsyncMock(return_value=("media-source://synthetic.jpg", photo))
    ai = AsyncMock(return_value={"data": "A synthetic person stood in the yard."})
    token = current_request.set("What did the person look like?")
    try:
        with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
                patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
                patch("custom_components.sentient.security_voice.async_should_expose", return_value=True), \
                patch("custom_components.sentient.security_voice.async_generate", ai), \
                patch.object(events, "async_snapshot", fetch):
            tool = SecurityEventTool()
            details = await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args={"action": "detail", "event_id": raw["id"]}), context(hass_admin_user.id))
            assert raw["id"] not in str(details)  # unbound metadata is not verified yet
            request = llm.ToolInput(tool_name=tool.name, tool_args={"action": "describe", "event_id": raw["id"], "camera": "camera.garden"})
            first = await tool.async_call(hass, request, context(hass_admin_user.id, device=None))
            assert first["source"] == "recorded event snapshot" and events.items[raw["id"]]["origin"]
            second = await tool.async_call(hass, request, context(hass_admin_user.id, device=None))
            assert second == {**first, "source": "saved event analysis"}
            fetch.assert_awaited_once()
            ai.assert_awaited_once()
            assert len(aioclient_mock.mock_calls) == 1
            assert not photo.exists()
    finally:
        current_request.reset(token)
