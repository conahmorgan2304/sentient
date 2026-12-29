"""Local pose admission, matching and recording replay through Sentient's websocket."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import entity_registry
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import pose_protocol as protocol, pose_replay
from custom_components.sentient.camsecurity import FRIGATE_ZONES
from custom_components.sentient.security_events import SecurityEvents
from custom_components.sentient.switch import set_guest_mode
from pose_worker import provider
from tests.test_reliability import _setup

FIXTURE = Path(__file__).parent / "fixtures" / "pose"
BOX = [0.15, 0.15, 0.65, 0.8]
POINTS = [[0.25 + (i % 4) * 0.08, 0.2 + (i // 4) * 0.12, 0.9] for i in range(17)]
PERSON = {"box": BOX, "score": 0.9, "points": POINTS}
GUARD = {"min_process": 4, "max_skip": 0.2, "max_load": 65}
TOKEN = "test_" + "x" * 32


def stats(now=None):
    return {"service": {"last_updated": int(now if now is not None else time.time())},
            "cameras": {"sample": {"process_fps": 5, "skipped_fps": 0}, "another": {"process_fps": 5, "skipped_fps": 0}},
            "cpu_usages": {"frigate.full_system": {"cpu": "22.5"}}, "gpu_usages": {"example": {"gpu": "7.2%"}}}


def publish(rt, payload=None):
    rt.frigate_health._received(SimpleNamespace(payload="online"), "available")
    rt.frigate_health._received(SimpleNamespace(payload=json.dumps(payload or stats()), retain=False), "stats")


def job():
    now = time.time()
    return {"protocol": 1, "id": "test-request", "event": "test-event", "camera": "sample",
            "start": now - 60, "end": now - 57, "issued": now, "deadline": now + 22, "fps": 1, "guard": GUARD}


@pytest.mark.parametrize("origin", ("http://outside.example", "http://203.0.113.5", "http://192.168.0.5/path",
                                   "http://192.168.0.5@outside.example", "http://127.0.0.1?foo",
                                   "http://169.254.169.254", "http://127.0.0.1:0", "http://127.0.0.1\n"))
def test_no_user_supplied_remote_provider_origin(origin):
    assert protocol.local_origin(origin) is None


@pytest.mark.parametrize("payload", [
    {"service": {"last_updated": 1}},
    {"cameras": {"sample": {"process_fps": 5, "skipped_fps": 0}, "outside-scope": {"process_fps": 3.9, "skipped_fps": 0}}},
    {"cameras": {"sample": {"process_fps": 5, "skipped_fps": 0.21}}},
    {"cameras": {"sample": {"process_fps": 5}}},
    {"cameras": {"other": {"process_fps": 5, "skipped_fps": 0}}},
    {"cpu_usages": {"frigate.full_system": {"cpu": "66"}}},
    {"gpu_usages": {"gpu": {"gpu": "66%"}}},
    {"gpu_usages": {"gpu": {"gpu": "NaN%"}}},
    {"gpu_usages": {}},
])
def test_stats_fail_closed(payload):
    now = time.time()
    assert protocol.healthy(stats(now), now, GUARD, "sample", max_age=75)
    assert not protocol.healthy({**stats(now), **payload}, now, GUARD, "sample", max_age=75)


def test_one_camera_with_a_poor_connection_does_not_hold_up_the_others():
    """29 Dec, live: the shed skipped 0.3 frames a second at 13% CPU, and every doorbell check came back "busy"."""
    now, guard = time.time(), protocol.FAST_GUARD
    row = lambda process, skipped, **more: {"process_fps": process, "skipped_fps": skipped, **more}  # noqa: E731
    check = lambda cameras, **more: protocol.healthy({**stats(now), "cameras": cameras, **more}, now, guard, "sample", max_age=75)  # noqa: E731
    steady, shed = row(5, 0, stalls_last_hour=1), row(3.8, 1.7, stalls_last_hour=49)
    assert check({"sample": steady, "shed": shed})
    assert check({"sample": shed, "doorbell": steady})  # its own finished recording can still be read
    assert not check({"sample": steady, "shed": {**shed, "stalls_last_hour": 1}})  # lost frames with a good connection
    assert not check({"sample": steady, "shed": row(3.8, 1.7)})  # an older Frigate doesn't say
    assert not check({"sample": steady, "shed": {**shed, "stalls_last_hour": "many"}})
    assert not check({"sample": shed, "garden": shed})  # no steady camera to judge the machine by
    assert not check({"sample": steady, "shed": {"stalls_last_hour": 49}})  # figures missing
    assert not check({"sample": steady, "shed": shed}, cpu_usages={"frigate.full_system": {"cpu": "56"}})
    assert not check({"sample": steady, "shed": shed}, gpu_usages={"example": {"gpu": "56%"}})


def test_one_pose_cannot_support_two_detections_or_be_counted_twice():
    nearby = [0.18, 0.15, 0.68, 0.8]
    duplicate = {"box": nearby, "score": 0.8, "points": [[x + 0.01, y, score] for x, y, score in POINTS]}
    poses, boxes = protocol.match_frame([BOX, nearby], [PERSON, duplicate])
    assert len(poses) == 1 and boxes == 2
    assert set(poses[0]) == {"score", "points"}
    assert protocol.match_frame([BOX], [{**PERSON, "points": POINTS[:7] + [None] * 10}]) == ([], 1)
    assert protocol.match_frame([BOX], [{**PERSON, "box": [0.7, 0.2, 0.9, 0.7]}]) == ([], 1)
    distinct = {"box": nearby, "score": 0.8, "points": [[x + 0.1, y, score] for x, y, score in POINTS]}
    assert len(protocol.match_frame([BOX, nearby], [PERSON, distinct])[0]) == 2


def test_reject_bad_results_and_keep_actual_coverage():
    request = job()
    shape = {"job": request, "sha256": "a" * 64, "width": 160, "height": 120, "duration_us": 2000000}
    frame = {"pts_us": 100000, "detections": [BOX], "candidates": [PERSON]}
    assert protocol.checked_result({**shape, "frames": []}, request)["status"] == "insufficient"
    result = protocol.checked_result({**shape, "frames": [frame]}, request)
    assert result["status"] == "partial" and result["frames"][0]["pts_us"] == 100000
    assert protocol.checked_result({**shape, "frames": [frame, {**frame, "pts_us": 1100000}]}, request)["status"] == "ready"
    for bad in (
        {**shape, "job": {**request, "camera": "other"}},
        {**shape, "job": {**request, "start": request["start"] + 1}},
        {**shape, "width": 4000},
        {**shape, "sha256": ""},
        {**shape, "frames": [frame, frame]},
        {**shape, "frames": [frame, {**frame, "pts_us": 1300000}]},
        {**shape, "frames": [{**frame, "pts_us": float("nan")}]},
        {**shape, "frames": [{**frame, "candidates": [{**PERSON, "score": float("inf")}]}]},
        {**shape, "frames": [{**frame, "candidates": [PERSON] * 25}]},
        {**shape, "frames": [{**frame, "candidates": [{**PERSON, "points": [[-1, 0, 0.5]] + POINTS[1:]}]}]},
    ):
        bad.setdefault("frames", [frame])
        with pytest.raises(ValueError):
            protocol.checked_result(bad, request)
    with pytest.raises(ValueError):
        protocol.checked_job({**request, "fps": 2}, time.time())
    with pytest.raises(ValueError):
        protocol.checked_job(request, request["deadline"] + 1)


@pytest.mark.parametrize("fps", [2, 3, 4, 7, 10])
def test_faster_sampling_needs_a_stricter_guard_and_gets_longer(fps):
    now = time.time()
    fast = {**job(), "fps": fps, "issued": now, "deadline": now + protocol.deadline(fps), "guard": dict(protocol.FAST_GUARD)}
    assert protocol.checked_job(fast, now)
    for guard in ({"min_process": 4.4}, {"max_skip": 0.01}, {"max_load": 56}):
        with pytest.raises(ValueError):
            protocol.checked_job({**fast, "guard": {**fast["guard"], **guard}}, now)
    for bad in (0, 11, 2.5, True, "4"):
        with pytest.raises(ValueError):
            protocol.checked_job({**fast, "fps": bad}, now)
    with pytest.raises(ValueError):
        protocol.checked_job({**job(), "issued": now, "deadline": now + 23}, now)  # once a second keeps the short limit
    clip = (FIXTURE / "marker.mp4").read_bytes()
    output = provider.decode(clip, fast, lambda: lambda rgb: ([], []))
    seconds = output["duration_us"] / 1000000
    late = output["frames"][0]["pts_us"] / 1000000  # the recording's first frame can come a moment after its start
    assert abs(len(output["frames"]) - (seconds - late) * fps) <= 1
    checked = protocol.checked_result(output, fast)
    assert checked["coverage"]["sampled"] == len(output["frames"]) >= checked["coverage"]["expected"] - late * fps - 1
    options = {protocol.ORIGIN: "http://127.0.0.1:8765", protocol.TOKEN: TOKEN, protocol.FPS: fps}
    assert pose_replay._settings(options)[2:] == (fps, {"min_process": 4.5, "max_skip": 0, "max_load": 55})
    assert pose_replay._settings({**options, protocol.FPS: 11}) is None
    assert pose_replay._settings({**options, protocol.FPS: 2.5}) is None


async def setup_camera(hass, origin, **settings):
    assert await async_setup_component(hass, "homeassistant", {})
    frigate = MockConfigEntry(domain="frigate", data={"url": origin})
    frigate.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    camera = registry.async_get_or_create(
        "camera", "frigate", f"{frigate.entry_id}:camera:sample", suggested_object_id="fixture_view", config_entry=frigate,
    ).entity_id
    hass.states.async_set(camera, "idle")
    async_expose_entity(hass, "conversation", camera, True)
    with patch.object(SecurityEvents, "_async_zoned", new=AsyncMock()):
        entry = await _setup(hass, **{"security_event_evidence": True, "visual_evidence_search": True,
                                   "frigate_pipeline_health": True, "clip_cameras": [camera], **settings})
    return entry, frigate, camera


def subscription(camera, observed_at, msg_id=10):
    return {"id": msg_id, "type": "sentient/pose_replay", "camera": camera, "event": "test-event",
            "observed_at": observed_at, "confirmed": True}


async def test_exact_clip_through_frigate_provider_and_sentient_security(hass, hass_ws_client, monkeypatch):
    clip = (FIXTURE / "marker.mp4").read_bytes()
    monkeypatch.setenv("PYTHONPATH", str(FIXTURE))
    start = dt_util.utcnow().timestamp() - 60 + 0.00000024
    row = {"id": "test-event", "camera": "sample", "start_time": start, "end_time": start + 3,
           "label": "person", "has_clip": True, "zones": []}
    calls = []

    async def frigate(request):
        calls.append(request.path)
        if request.path.endswith("/stats"):
            return web.json_response(stats())
        if request.path.endswith("/clip.mp4"):
            return web.Response(body=clip, content_type="video/mp4")
        if request.path.endswith("/events"):
            return web.json_response([row])
        if "/review/" in request.path:
            return web.json_response({"camera": "sample", "data": {"detections": [row["id"]]}})
        return web.json_response(row)

    source = web.Application()
    source.router.add_get("/api/{rest:.*}", frigate)
    async with TestServer(source) as frigate_server:
        origin = str(frigate_server.make_url("/")).rstrip("/")
        async with TestServer(provider.app(origin, TOKEN, "marker_engine:create"), handler_cancellation=True) as pose_server:
            entry, _, camera = await setup_camera(hass, origin, **{
                protocol.ENABLED: True, protocol.ORIGIN: str(pose_server.make_url("/")), protocol.TOKEN: TOKEN,
            })
            rt = entry.runtime_data
            publish(rt)
            ws = await hass_ws_client(hass)
            await ws.send_json({"id": 1, "type": "sentient/cameras"})
            assert (await ws.receive_json())["result"]["pose_cameras"] == [camera]
            search = {"type": "sentient/visual_evidence/search", "camera": camera, "object": "person"}
            await ws.send_json({"id": 2, **search})
            found = (await ws.receive_json())["result"]["events"][0]
            assert found["event"] == row["id"] and found["clip_reported"]
            await ws.send_json({"id": 3, **search, "event": found["event"], "observed_at": found["at"], "confirmed": True})
            verified = (await ws.receive_json())["result"]
            assert verified["review_verified"] and verified["path"].endswith("/test-event/clip.mp4")

            await ws.send_json(subscription(camera, found["at"]))
            assert (await ws.receive_json())["success"]
            assert (await ws.receive_json())["event"]["status"] == "working"
            evidence = (await ws.receive_json(timeout=15))["event"]
            assert evidence["status"] == "ready", evidence
            assert evidence["sha256"] == hashlib.sha256(clip).hexdigest()
            assert [frame["pts_us"] for frame in evidence["frames"]] == [200000, 1000000]
            assert evidence["coverage"] == {"sampled": 3, "expected": 3, "matched": 2, "detected": 2}
            assert evidence["frames"][0]["poses"][0]["points"][0][0] < evidence["frames"][1]["poses"][0]["points"][0][0]
            assert calls.count("/api/events/test-event/clip.mp4") == 1
            assert not any(path.endswith("/search") for path in calls)
            assert not rt.security_events.items  # replay never ingests events or changes the alert ledger
            set_guest_mode(hass, entry, True)
            assert (await ws.receive_json())["event"] == {"status": "unavailable", "revoked": True}
            assert not rt.pose_replay._sessions


async def test_disabled_private_and_non_admin_never_dispatch(hass, hass_ws_client, hass_read_only_access_token):
    entry, frigate, camera = await setup_camera(hass, "http://127.0.0.1", **{
        protocol.ORIGIN: "http://127.0.0.1:8765", protocol.TOKEN: TOKEN,
    })
    rt = entry.runtime_data
    ts = dt_util.utc_from_timestamp(time.time() - 60).isoformat()
    ws = await hass_ws_client(hass)
    with patch.object(pose_replay, "_request", AsyncMock()) as worker:
        await ws.send_json(subscription(camera, ts))
        assert not (await ws.receive_json())["success"]
        rt.options[protocol.ENABLED] = True
        readonly = await hass_ws_client(hass, hass_read_only_access_token)
        await readonly.send_json(subscription(camera, ts))
        assert not (await readonly.receive_json())["success"]
        rng = camera.removeprefix("camera.")
        rt.options["security_event_hidden_zones"] = [f"{rng.upper()}/Quiet"]
        hass.data[FRIGATE_ZONES] = {frigate.entry_id: {"Quiet": {"sample"}}}
        await ws.send_json(subscription(camera, ts, 11))
        assert not (await ws.receive_json())["success"]
        rt.options["security_event_hidden_zones"] = ["elsewhere/Quiet"]  # another camera's zone, by the same name
        owner = next(u for u in await hass.auth.async_get_users() if u.is_admin and not u.system_generated)
        assert not pose_replay.binding(hass, rt, owner, camera)
        rt.options["pose_hidden_zone_cameras"] = ["camera.elsewhere"]
        assert not pose_replay.binding(hass, rt, owner, camera)
        # Chosen by name in Settings, this camera's whole picture may be shown. Every other check still applies.
        rt.options["pose_hidden_zone_cameras"] = [camera]
        assert pose_replay.binding(hass, rt, owner, camera)
        rt.options["security_event_hidden_zones"] = [f"{rng}/Quiet"]
        assert pose_replay.binding(hass, rt, owner, camera)
        watched = rt.options.pop("clip_cameras")  # a camera no other security setting names
        assert pose_replay.binding(hass, rt, owner, camera)
        rt.options["pose_hidden_zone_cameras"] = []
        rt.options.pop("security_event_hidden_zones")
        assert not pose_replay.binding(hass, rt, owner, camera)
        rt.options.update({"clip_cameras": watched, "pose_hidden_zone_cameras": [camera],
                           "security_event_hidden_zones": [f"{rng}/Quiet"]})
        in_quiet = {"camera": rng, "zones": ["Quiet"]}
        assert not rt.security_events.in_scope(in_quiet)  # an event only in the hidden zone stays hidden
        set_guest_mode(hass, entry, True)
        assert not pose_replay.binding(hass, rt, owner, camera)
        set_guest_mode(hass, entry, False)
        rt.options.pop("security_event_hidden_zones")
        async_expose_entity(hass, "conversation", camera, False)
        assert not pose_replay.binding(hass, rt, owner, camera)
        await ws.send_json(subscription(camera, ts, 12))
        assert not (await ws.receive_json())["success"]
        worker.assert_not_awaited()


async def test_no_provider_or_stale_stats_and_cancellation_on_disable(hass, hass_ws_client):
    entry, frigate, camera = await setup_camera(hass, "http://127.0.0.1", **{protocol.ENABLED: True})
    rt = entry.runtime_data
    start = time.time() - 60
    at = dt_util.utc_from_timestamp(start).isoformat()
    ws = await hass_ws_client(hass)
    await ws.send_json(subscription(camera, at))
    assert (await ws.receive_json())["success"]
    assert (await ws.receive_json())["event"] == {"status": "missing"}
    rt.options.update({protocol.ORIGIN: "http://127.0.0.1:8765", protocol.TOKEN: TOKEN})
    publish(rt, stats(time.time() - 100))
    with patch.object(pose_replay.visual_search, "_get", AsyncMock()) as get, \
            patch.multiple(pose_replay, WAIT_SECONDS=0.05, WAIT_STEP=0.1):
        await ws.send_json(subscription(camera, at, 11))
        assert (await ws.receive_json())["success"]
        assert (await ws.receive_json())["event"] == {"status": "waiting"}
        assert (await ws.receive_json())["event"] == {"status": "busy"}
        get.assert_not_awaited()
    publish(rt)
    entered, cancelled = asyncio.Event(), asyncio.Event()

    async def blocking(*_args):
        entered.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    row = {"id": "test-event", "camera": "sample", "start_time": start, "end_time": start + 3,
           "label": "person", "has_clip": True}
    with patch.object(pose_replay.visual_search, "_get", AsyncMock(return_value=row)), patch.object(pose_replay, "_request", blocking):
        await ws.send_json(subscription(camera, at, 12))
        assert (await ws.receive_json())["success"]
        assert (await ws.receive_json())["event"]["status"] == "working"
        await asyncio.wait_for(entered.wait(), 3)
        # Ordinary camera events still reach the existing incident/alert path.
        rt.incidents.options["security_incidents"] = True
        other = {**row, "id": "ordinary-detection"}
        with patch.object(rt.incidents, "add", wraps=rt.incidents.add) as incident:
            rt.security_events.ingest(other, frigate)
        incident.assert_called_once()
        assert incident.call_args.kwargs["event_id"] == "ordinary-detection"
        await ws.send_json(subscription(camera, at, 13))
        assert (await ws.receive_json())["success"]
        assert (await ws.receive_json())["event"] == {"status": "waiting"}  # for the first viewer's recording
        hass.config_entries.async_update_entry(entry, options={**entry.options, protocol.ENABLED: False})
        ended = [await ws.receive_json(timeout=3) for _ in range(2)]
        assert {row["id"] for row in ended} == {12, 13}
        assert all(row["event"] == {"status": "unavailable", "revoked": True} for row in ended)
        await asyncio.wait_for(cancelled.wait(), 3)
    await hass.async_block_till_done()
    assert not rt.pose_replay._working and not rt.pose_replay._sessions


async def test_provider_checks_resource_pressure_independently(socket_enabled):
    entered = []
    request = job()

    async def bad_stats(_request):
        entered.append("stats")
        return web.json_response({**stats(), "gpu_usages": {"busy": {"gpu": "75%"}}})

    source = web.Application()
    source.router.add_get("/api/stats", bad_stats)
    from aiohttp import ClientSession

    async with TestServer(source) as source_server, ClientSession() as session:
        origin = str(source_server.make_url("/")).rstrip("/")
        async with TestServer(provider.app(origin, TOKEN, "dummy:engine")) as server:
            async with session.post(server.make_url("/v1/pose"), json=request, headers={"Authorization": f"Bearer {TOKEN}"}) as res:
                assert res.status == 503
    assert entered == ["stats"]


@pytest.mark.parametrize("codec", ["h264", "hevc"])
def test_portrait_worker_decodes_presented_frames_without_raising_the_pixel_cap(codec, monkeypatch):
    from importlib import import_module

    clip = (FIXTURE / f"portrait-{codec}.mp4").read_bytes()
    monkeypatch.syspath_prepend(str(FIXTURE))
    request = job()
    raw = provider.decode(clip, request, import_module("marker_engine").create)
    result = protocol.checked_result(raw, request)
    assert (result["width"], result["height"]) == (2304, 2592)
    assert result["sha256"] == hashlib.sha256(clip).hexdigest()
    assert [frame["pts_us"] for frame in raw["frames"]] == [0, 1000000, 2000000]
    assert [frame["pts_us"] for frame in result["frames"]] == [0, 1000000]
    assert result["frames"][0]["poses"][0]["points"][0][0] < result["frames"][1]["poses"][0]["points"][0][0]
    assert protocol.frame_size(2160, 3840)
    assert not protocol.frame_size(3840, 2161)
    with pytest.raises(ValueError):
        protocol.checked_result({**raw, "height": 3800}, request)


def test_a_frigate_clip_that_starts_early_still_covers_the_whole_event(monkeypatch):
    """Frigate copies from the key frame before the event, so a 16 s event can sit in a file of over 20 s."""
    from importlib import import_module

    clip = (FIXTURE / "frigate-lead-in.mp4").read_bytes()
    monkeypatch.syspath_prepend(str(FIXTURE))
    request = job()
    raw = provider.decode(clip, request, import_module("marker_engine").create)
    result = protocol.checked_result(raw, request)
    assert protocol.MAX_SECONDS * 1000000 < result["duration_us"] <= protocol.MAX_MEDIA_SECONDS * 1000000
    # Never more samples than before, and they're the last ones: the lead-in is what goes unchecked.
    # (The sound runs on past the last picture here, so the final slot has no frame to check.)
    assert result["coverage"]["expected"] == protocol.MAX_SECONDS and result["coverage"]["sampled"] == 15
    first = protocol.sample_slots(result["duration_us"], 1)[1]
    assert [frame["pts_us"] // 1000000 for frame in raw["frames"]] == list(range(first, first + 15))
    with pytest.raises(ValueError):  # a sample from the unchecked lead-in
        protocol.checked_result({**raw, "frames": [{**raw["frames"][0], "pts_us": 0}]}, request)
    with pytest.raises(ValueError):
        protocol.checked_result({**raw, "duration_us": protocol.MAX_MEDIA_SECONDS * 1000000 + 1}, request)
    assert protocol.sample_slots(15000000, 1)[1:] == (0, 15)
    assert protocol.sample_slots(24000000, 2)[1:] == (16, 48)


@pytest.mark.parametrize(("shape", "checked"), [(None, True), ("1/1", True), ("4/3", False)])
def test_a_camera_that_states_no_pixel_shape_is_checked(shape, checked):
    """Real cameras often leave it out, and FFmpeg then reports 0/1. Their frames also arrive unevenly."""
    from fractions import Fraction
    import io

    import av

    buffer = io.BytesIO()
    with av.open(buffer, "w", format="mp4", options={"movflags": "frag_keyframe+empty_moov"}) as media:
        stream = media.add_stream("libx264", rate=15)
        context = stream.codec_context
        context.width, context.height, context.pix_fmt = 320, 180, "yuv420p"
        context.time_base = Fraction(1, 90000)
        context.options = {"bf": "0"}
        if shape:
            context.sample_aspect_ratio = Fraction(shape)
        at = 0
        for i in range(30):
            frame = av.VideoFrame(320, 180, "yuv420p")
            frame.pts, frame.time_base = at, context.time_base
            media.mux(stream.encode(frame))
            at += (16167, 6641, 3935, 7233)[i % 4]
        media.mux(stream.encode())
    clip = buffer.getvalue()
    with av.open(io.BytesIO(clip)) as media:
        assert media.streams.video[0].sample_aspect_ratio == Fraction(shape or 0)
    if not checked:
        with pytest.raises(ValueError):
            provider.decode(clip, job(), lambda: lambda rgb: ([], []))
        return
    assert [f["pts_us"] // 1000000 for f in provider.decode(clip, job(), lambda: lambda rgb: ([], []))["frames"]] == [0, 1, 2]


async def test_an_event_over_the_limit_says_so_without_reaching_the_provider(hass, hass_ws_client):
    entry, _, camera = await setup_camera(hass, "http://127.0.0.1", **{
        protocol.ENABLED: True, protocol.ORIGIN: "http://127.0.0.1:8765", protocol.TOKEN: TOKEN,
    })
    publish(entry.runtime_data)
    start = time.time() - 60
    row = {"id": "test-event", "camera": "sample", "start_time": start, "end_time": start + 16.5,
           "label": "person", "has_clip": True}
    ws = await hass_ws_client(hass)
    with patch.object(pose_replay.visual_search, "_get", AsyncMock(return_value=row)), \
            patch.object(pose_replay, "_request", AsyncMock()) as worker:
        await ws.send_json(subscription(camera, dt_util.utc_from_timestamp(start).isoformat()))
        assert (await ws.receive_json())["success"]
        assert (await ws.receive_json())["event"] == {"status": "too_long"}
        worker.assert_not_awaited()


def test_a_long_recording_is_cut_up_without_a_gap():
    now = time.time()
    for length in (3, 16, 16.5, 40.123457, 95.9, 96.4, 187.3, 1234.567, protocol.MAX_VISIT):
        start = now - 60000.654321
        cut = pose_replay.pieces(start, start + length)
        assert cut[0][0] == cut[0][2] == start and cut[-1][1] == pytest.approx(start + length)
        assert all(a[1] == b[2] and b[0] <= b[2] < b[1] for a, b in zip(cut, cut[1:]))  # nothing missed, nothing new shown twice
        if length <= 96:
            assert [c[:2] for c in cut] == protocol.visit_parts(start, start + length)  # what the trial checked
        for first, last, _new in cut:
            if len(cut) > 1:
                assert protocol.checked_job({**job(), "start": start, "end": start + length, "window": [first, last]}, now)
    assert len(pose_replay.pieces(0, protocol.MAX_VISIT)) == 900


async def test_somebody_hanging_around_for_minutes_is_covered_from_start_to_end(hass, hass_ws_client):
    """29 Dec: "have been on camera for a couple of minutes. The overlay will reject it"."""
    entry, _, camera = await setup_camera(hass, "http://127.0.0.1", **{
        protocol.ENABLED: True, protocol.ORIGIN: "http://127.0.0.1:8765", protocol.TOKEN: TOKEN})
    publish(entry.runtime_data)
    begin = time.time() - 900
    # as Frigate splits it: three minutes, a second event inside it, one overlapping its end, then one after a gap
    spans = {"long": (0, 185.5), "inside": (20, 31), "overlap": (180, 200), "later": (230, 240)}
    rows = {name: {"id": name, "camera": "sample", "start_time": begin + a, "end_time": begin + b, "label": "person", "has_clip": True}
            for name, (a, b) in spans.items()}
    rows["car"] = {**rows["later"], "id": "car", "label": "car"}
    rows["going"] = {**rows["later"], "id": "going", "end_time": None}
    rows["elsewhere"] = {**rows["later"], "id": "elsewhere", "camera": "another"}
    asked = []

    async def frigate(_hass, _url, path, params=None):
        return rows.get(path.rsplit("/", 1)[1])

    async def provider_answer(_hass, _origin, _token, sent, _picture=False):
        asked.append(sent)
        return {"job": sent, "sha256": "a" * 64, "width": 160, "height": 120, "duration_us": 16000000, "frames": []}

    ws = await hass_ws_client(hass)
    with patch.object(pose_replay.visual_search, "_get", frigate), patch.object(pose_replay, "_request", provider_answer):
        at, seen, n = 0, [], 0
        while True:
            n += 1
            await ws.send_json({"id": n, "type": "sentient/pose_replay/clip", "events": ["later", *rows], "at": at})
            clip = (await ws.receive_json())["result"]
            n += 1
            await ws.send_json({"id": n, "type": "sentient/pose_replay", "camera": clip["camera"], "event": clip["event"],
                                "observed_at": clip["observed_at"], "piece": clip["piece"], "confirmed": True})
            assert (await ws.receive_json())["success"]
            assert (await ws.receive_json())["event"]["status"] == "working"
            assert (await ws.receive_json())["event"]["sha256"] == "a" * 64
            n += 1
            await ws.send_json({"id": n, "type": "unsubscribe_events", "subscription": n - 1})
            assert (await ws.receive_json())["success"]
            first, last = asked[-1].get("window") or (asked[-1]["start"], asked[-1]["end"])
            seen.append((clip["event"], first - begin, last - begin))
            if "window" in asked[-1]:  # the bytes played are the bytes checked
                assert clip["path"].split("?")[0] == f"/api/frigate/recording/sample/start/{first}/end/{last}" and "authSig=" in clip["path"]
            else:
                assert clip["path"] == f"/api/frigate/notifications/{clip['event']}/clip.mp4"
            assert clip["from"] == at and clip["index"] == len(seen) - 1
            if len(seen) == clip["pieces"]:
                break
            at = clip["to"]
        assert [name for name, *_ in seen] == ["long"] * 12 + ["overlap"] * 2 + ["later"]
        assert clip["to"] == clip["length"] == pytest.approx(200 + 10, abs=0.01)
        assert seen[0][1] == pytest.approx(0, abs=0.01) and all(b[1] <= a[2] + 0.01 for a, b in zip(seen[:-1], seen[1:-1]))
        for events, ok in ((["car"], False), (["going"], False), (["elsewhere"], False), (["gone"], False), (["../x"], False), (["inside"], True)):
            n += 1
            await ws.send_json({"id": n, "type": "sentient/pose_replay/clip", "events": events})
            assert (await ws.receive_json())["success"] is ok, events
        set_guest_mode(hass, entry, True)
        await ws.send_json({"id": n + 1, "type": "sentient/pose_replay/clip", "events": ["long"]})
        while (reply := await ws.receive_json())["type"] == "event":
            pass
        assert not reply["success"]


class FakeSession:
    """Stands in for ONNX Runtime with a chosen model layout and rows."""

    def __init__(self, rows=(), shape=(1, 3, 640, 640), columns=57):
        self.rows, self.shape, self.columns, self.runs = rows, list(shape), columns, 0

    def get_inputs(self):
        return [SimpleNamespace(name="images", shape=self.shape, type="tensor(float)")]

    def get_outputs(self):
        return [SimpleNamespace(name="output0", shape=[1, 300, self.columns])]

    def run(self, _names, feeds):
        import numpy as np

        assert feeds["images"].shape == (1, 3, 640, 640) and feeds["images"].max() <= 1
        self.runs += 1
        return [np.array([self.rows], dtype=np.float32)]


def yolo(monkeypatch, session):
    import sys

    from pose_worker import yolo26_engine

    calls = []
    runtime = SimpleNamespace(
        SessionOptions=lambda: SimpleNamespace(add_session_config_entry=lambda *_: None),
        InferenceSession=lambda path, options, providers: calls.append((path, options.intra_op_num_threads, providers)) or session)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    monkeypatch.setenv("SENTIENT_YOLO26_MODEL", "/models/yolo26n-pose.onnx")
    infer = yolo26_engine.create()
    assert calls == [("/models/yolo26n-pose.onnx", 2, ["CPUExecutionProvider"])]
    return infer


def test_yolo26_rows_return_to_the_frame_they_came_from(monkeypatch):
    import numpy as np

    # A 1000 x 2000 frame is scaled by 0.32 and padded by 160 pixels at each side of the square.
    def row(left, top, right, bottom, score, kind=0, points=None):
        return [left, top, right, bottom, score, kind, *(points or [300, 320, 0.9] * 16 + [100, 320, 0.9])]

    session = FakeSession([row(140, 64, 320, 576, 0.9), row(200, 64, 320, 576, 0.4), row(200, 64, 320, 576, 0.8, kind=1),
                           row(0, 0, 0, 0, 0)])
    boxes, candidates = yolo(monkeypatch, session)(np.zeros((2000, 1000, 3), dtype=np.uint8))
    assert boxes == [pytest.approx([0, 0.1, 0.5, 0.9])]  # clamped to the picture, only the confident person
    assert len(candidates) == 1 and session.runs == 1  # close enough already, so no second look
    assert candidates[0]["points"][0] == pytest.approx([0.4375, 0.5, 0.9])
    assert candidates[0]["points"][16] is None  # it was in the padding
    poses, count = protocol.match_frame(boxes, candidates)
    assert len(poses) == count == 1


def test_yolo26_looks_closer_at_distant_people_within_the_result_limits(monkeypatch):
    import numpy as np

    rows = [[20 + i * 40, 100, 50 + i * 40, 200, 0.9 - i / 100, 0, *[30 + i * 40, 150, 0.8] * 17] for i in range(15)]
    session = FakeSession(rows)
    boxes, candidates = yolo(monkeypatch, session)(np.zeros((640, 640, 3), dtype=np.uint8))
    assert session.runs == 5
    assert len(boxes) == protocol.MAX_PEOPLE < len(candidates) <= protocol.MAX_PEOPLE * 2
    protocol.match_frame(boxes, candidates)


def test_yolo26_searches_where_frigate_tracked_somebody_it_missed(monkeypatch):
    import numpy as np

    class FarAway(FakeSession):
        def run(self, names, feeds):
            # The person only shows up once the picture isn't shrunk: a white block, at least 60 pixels tall.
            ys, xs = np.where(feeds["images"][0, 0] > 0.9)
            tall = len(ys) and ys.max() - ys.min() >= 60
            box = [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1] if tall else [0, 0, 0, 0]
            self.rows = [[*box, 0.8 if tall else 0, 0, *[(box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 0.9] * 17]]
            return super().run(names, feeds)

    frame = np.zeros((1296, 2304, 3), dtype=np.uint8)
    frame[600:720, 1500:1550] = 255  # 120 pixels tall, 33 once the frame is squeezed to 640
    session = FarAway()
    infer = yolo(monkeypatch, session)
    assert infer(frame) == ([], []) and session.runs == 1
    boxes, candidates = infer(frame, (0.64, 0.47, 0.67, 0.56))
    assert session.runs == 3
    assert boxes == [pytest.approx([1500 / 2304, 600 / 1296, 1550 / 2304, 720 / 1296], abs=0.002)]
    poses, count = protocol.match_frame(boxes, candidates)
    assert len(poses) == count == 1
    assert infer(frame, (0.1, 0.1, 0.12, 0.2)) == ([], [])  # nobody where it pointed, so nobody is claimed

    # Somebody the first look already found there needs no search, and a crowd still fits the result limits.
    crowd = [[20 + i * 40, 100, 50 + i * 40, 200, 0.9 - i / 100, 0, *[30 + i * 40, 150, 0.8] * 17] for i in range(15)]
    for spot, runs in (((0.03, 0.16, 0.08, 0.31), 5), ((0.4, 0.7, 0.5, 0.9), 5)):
        session = FakeSession(crowd)
        boxes, candidates = yolo(monkeypatch, session)(np.zeros((640, 640, 3), dtype=np.uint8), spot)
        assert session.runs == runs
        protocol.match_frame(boxes, candidates)


def test_a_closer_look_never_counts_one_person_twice():
    from pose_worker import crops

    boxes = [[0.1, 0.1, 0.2, 0.5]]
    crops.add_new(boxes, [[0.11, 0.12, 0.2, 0.4], [0.6, 0.1, 0.7, 0.5]])  # half of the same person, and another one
    assert boxes == [[0.1, 0.1, 0.2, 0.5], [0.6, 0.1, 0.7, 0.5]]
    for near in ((0, 0, 0.01, 0.02), (0.95, 0.9, 1, 1), (0, 0, 1, 1)):
        left, top, right, bottom = crops.search_area(near, 2304, 1296)
        assert 0 <= left < right <= 2304 and 0 <= top < bottom <= 1296


def test_frigates_own_path_says_where_to_look_at_each_moment():
    event = {"data": {"box": [0.4, 0.2, 0.1, 0.4], "path_data": [[[0.5, 0.6], 110.0], [[0.3, 0.6], 100.0]]}}
    track = provider.tracked(event)
    assert provider.near(track, 97.9) is None  # not in view yet
    assert provider.near(track, 99) == pytest.approx((0.25, 0.2, 0.35, 0.6))
    assert provider.near(track, 105) == pytest.approx((0.35, 0.2, 0.45, 0.6))
    assert provider.near(track, 500) == pytest.approx((0.45, 0.2, 0.55, 0.6))  # Frigate adds no points for standing still
    long = {"data": {**event["data"], "path_data": [[[0.5, 0.6], 100 + i] for i in range(5000)]}}
    path = provider.tracked(long)["path"]
    assert len(path) == provider.SIGHTINGS and path[0][0] == 100 and path[-1][0] == 5099
    assert len(json.dumps(provider.tracked(long))) < 16384
    for data in (None, {}, {"box": [0.4, 0.2, 0, 0.4], "path_data": [[[0.5, 0.6], 110.0]]}, {"box": [1], "path_data": []},
                 {"box": [0.4, 0.2, 0.1, 0.4], "path_data": []}, {"box": [0.4, 0.2, 0.1, 0.4], "path_data": [[["x", 0.6], 1]]}):
        assert provider.tracked({"data": data}) is None
    assert provider.tracked({}) is None and provider.near(None, 100) is None


@pytest.mark.parametrize("part", [False, True])
def test_each_frame_is_searched_where_the_person_was_then(part, monkeypatch):
    from importlib import import_module

    monkeypatch.syspath_prepend(str(FIXTURE))
    request = job()
    clip = (FIXTURE / "marker.mp4").read_bytes()
    plain = provider.decode(clip, request, import_module("marker_engine").create)
    ends = request["end"]
    if part:  # one part of a longer visit: the clip ends with the part, long before the event does
        ends = request["end"] - 100
        request["window"] = [request["start"] - 100, ends]
    begins = ends - plain["duration_us"] / 1000000
    track = {"size": [0.1, 0.2], "path": [[begins, 0.2, 0.5], [ends, 0.8, 0.5]]}
    seen = []

    def create():
        def infer(rgb, near=None):
            seen.append(near)
            return [], []
        infer.uses_near = True
        return infer

    result = provider.decode(clip, request, create, track)
    middles = [(box[0] + box[2]) / 2 for box in seen]
    assert middles == pytest.approx([0.2 + 0.6 * f["pts_us"] / plain["duration_us"] for f in result["frames"]], abs=0.001)
    # An adapter written for a picture alone still works.
    assert provider.decode(clip, request, import_module("marker_engine").create, track)["frames"] == plain["frames"]


@pytest.mark.parametrize("session", [
    FakeSession(columns=8400),  # the export that still needs its overlaps removed
    FakeSession(shape=("batch_size", 3, 640, 640)),  # a conversion with normalised coordinates
    FakeSession(shape=(1, 3, 320, 320)),
])
def test_yolo26_refuses_a_file_it_would_misread(session, monkeypatch):
    with pytest.raises(ValueError):
        yolo(monkeypatch, session)


async def test_the_app_log_says_why_a_check_stopped_and_nothing_about_the_recording(socket_enabled, monkeypatch, capsys):
    from aiohttp import ClientSession

    request = job()
    clip = (FIXTURE / "marker.mp4").read_bytes()

    async def source(req):
        if req.path.endswith("/stats"):
            return web.json_response(stats())
        if req.path.endswith("/clip.mp4"):
            return web.Response(body=clip)
        return web.json_response({"camera": request["camera"], "id": request["event"], "has_clip": True,
                                  "label": "person", "start_time": request["start"], "end_time": request["end"]})

    source_app = web.Application()
    source_app.router.add_get("/api/{rest:.*}", source)
    monkeypatch.setenv("PYTHONPATH", str(FIXTURE))
    async with TestServer(source_app) as source_server, ClientSession() as session:
        origin = str(source_server.make_url("/")).rstrip("/")

        async def ask(engine):
            async with TestServer(provider.app(origin, TOKEN, engine)) as server:
                async with session.post(server.make_url("/v1/pose"), json=request,
                                        headers={"Authorization": f"Bearer {TOKEN}"}) as res:
                    assert res.status == 503
            return capsys.readouterr().out

        out = await ask("no_such_engine:create")
        assert provider.CHILD_REASONS[provider.ENGINE_FAILED] in out
        clip = b"not a recording"
        out += await ask("marker_engine:create")
        assert provider.CHILD_REASONS[provider.UNSUPPORTED_CLIP] in out
        for private in (TOKEN, request["event"], request["camera"], origin):
            assert private not in out


async def test_supervisor_origin_resolves_only_to_one_internal_address(monkeypatch):
    import socket

    origin = "http://00000000-sentient-pose:8765"
    options = {protocol.ORIGIN: origin, protocol.TOKEN: TOKEN}
    assert pose_replay._settings(options) is None
    assert pose_replay._settings(options, supervised=True)[0] == origin
    assert protocol.supervisor_origin("http://00000000-sentient-pose.attacker.invalid:8765", "pose") is None
    assert protocol.supervisor_origin("http://00000000-sentient-pose:8765/v1/pose", "pose") is None
    assert protocol.supervisor_origin("http://ccab4aaf-frigate:8971", "frigate") is None
    resolver = AsyncMock()
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolver)

    def records(*addresses):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 8765)) for address in addresses]

    resolver.return_value = records("172.30.33.50", "172.30.33.50")
    assert await protocol.resolve_supervisor_app(origin, "pose") == "http://172.30.33.50:8765"
    for answers in (records(), records("192.168.0.5"), records("172.30.32.1"),
                    records("172.30.33.50", "172.30.33.51"), records("172.30.33.50", "203.0.113.5")):
        resolver.return_value = answers
        with pytest.raises(ValueError):
            await protocol.resolve_supervisor_app(origin, "pose")


def test_supervisor_app_package_has_no_exposed_ports_and_uses_the_same_contract(tmp_path):
    import yaml

    from pose_worker import supervisor_app

    root = FIXTURE.parents[2]
    app_path = root / "pose_worker"
    assert (app_path / "pose_protocol.py").read_bytes() == Path(protocol.__file__).read_bytes()
    config = yaml.safe_load((app_path / "config.yaml").read_text())
    assert config["slug"] == "sentient_pose" and config["boot"] == "manual" and config["arch"] == ["amd64"]
    for opt in ("ports", "host_network", "ingress", "docker_api", "video", "devices", "privileged", "hassio_api",
                "homeassistant_api"):
        assert not config.get(opt)
    assert config["map"] == [{"type": "app_config", "path": "/models", "read_only": True}]
    assert supervisor_app.settings({"frigate_host": config["options"]["frigate_host"], "token": TOKEN,
                                    "cameras": ["sample"]}) == ("http://ccab4aaf-frigate:5000", TOKEN, {"sample"}, "mediapipe")
    with pytest.raises(ValueError):
        supervisor_app.settings(config["options"])
    with pytest.raises(ValueError):
        supervisor_app.settings({"frigate_host": "ccab4aaf-frigate:5000/path", "token": TOKEN, "cameras": ["sample"]})
    with pytest.raises(ValueError):
        supervisor_app.settings({"engine": "other", "frigate_host": "ccab4aaf-frigate", "token": TOKEN, "cameras": ["sample"]})
    # Every engine on the Configuration tab exists, and its code and native libraries are in the image.
    assert config["schema"]["engine"] == f"list({'|'.join(supervisor_app.ENGINES)})"
    assert config["options"]["engine"] in supervisor_app.ENGINES
    dockerfile, included = ((app_path / name).read_text() for name in ("Dockerfile", ".dockerignore"))
    for module in app_path.glob("*.py"):
        assert module.name in dockerfile and f"!{module.name}" in included, module.name
    for library in ("libegl1", "libgles2", "libgl1"):  # MediaPipe can't start without all three
        assert f" {library} " in dockerfile
    paths = [tmp_path / model for model in supervisor_app.ENGINES["mediapipe"][1].values()]
    assert not supervisor_app.models_ready(paths)
    for path in paths:
        path.write_bytes(b"synthetic file presence only")
    assert supervisor_app.models_ready(paths)
    paths[0].unlink()
    paths[0].symlink_to(paths[1])
    assert not supervisor_app.models_ready(paths)


def test_mediapipe_files_are_fetched_only_when_missing_and_kept_only_when_they_match(tmp_path, monkeypatch, capsys):
    import io

    from pose_worker import model_files, supervisor_app

    own, saved = tmp_path / "models", tmp_path / "data"
    own.mkdir()
    saved.mkdir()
    names = list(supervisor_app.ENGINES["mediapipe"][1].values())
    assert set(names) == set(model_files.SOURCES)  # and never the YOLO26 file
    for address, size, digest in model_files.SOURCES.values():
        assert address.startswith("https://storage.googleapis.com/mediapipe-models/") and "/latest/" not in address
        assert 0 < size <= supervisor_app.MAX_MODEL_BYTES and len(digest) == 64
    bodies = {f"https://example.invalid/{name}": name.encode() * 9 for name in names}
    monkeypatch.setattr(model_files, "SOURCES", {
        name: (address, len(body), hashlib.sha256(body).hexdigest())
        for name, (address, body) in zip(names, bodies.items(), strict=True)})
    asked = []

    class Reply(io.BytesIO):
        def geturl(self):
            return asked[-1]

    def urlopen(request, timeout):
        asked.append(request.full_url)
        return Reply(bodies[request.full_url])

    monkeypatch.setattr(model_files, "urlopen", urlopen)
    (own / names[0]).write_bytes(b"my own copy")
    supervisor_app.download("yolo26", own, saved)
    assert not asked
    good = bodies[f"https://example.invalid/{names[1]}"]
    bodies[f"https://example.invalid/{names[1]}"] = good[:-1] + b"?"
    supervisor_app.download("mediapipe", own, saved)
    assert not list(saved.iterdir()) and "isn't the expected one" in capsys.readouterr().out
    bodies[f"https://example.invalid/{names[1]}"] = good
    supervisor_app.download("mediapipe", own, saved)
    supervisor_app.download("mediapipe", own, saved)
    assert asked == [f"https://example.invalid/{names[1]}"] * 2 and [f.name for f in saved.iterdir()] == [names[1]]
    assert supervisor_app.locate(names[0], own, saved) == own / names[0]
    assert supervisor_app.locate(names[1], own, saved) == saved / names[1]
    (own / names[1]).write_bytes(b"my own copy")
    assert supervisor_app.locate(names[1], own, saved) == own / names[1]


async def test_app_rejects_untrusted_calls_and_does_not_fetch_clips_without_models(socket_enabled, monkeypatch):
    from aiohttp import ClientSession

    base = "http://ccab4aaf-frigate:5000"
    resolve = AsyncMock()
    monkeypatch.setattr(provider.protocol, "resolve_supervisor_app", resolve)
    test_app = provider.app(base, TOKEN, "dummy:engine", client="127.0.0.1", cameras={"sample"}, models_ready=lambda: False)
    async with TestServer(test_app) as server, ClientSession() as session:
        endpoint = server.make_url("/v1/pose")
        bearer = {"Authorization": f"Bearer {TOKEN}"}
        async with session.post(endpoint, json=job()) as response:
            assert response.status == 401
        async with session.post(endpoint, json={**job(), "camera": "another"}, headers=bearer) as response:
            assert response.status == 403
        async with session.post(endpoint, json=job(), headers=bearer) as response:
            assert response.status == 503
    resolve.assert_not_awaited()


async def test_cancelled_client_interrupts_worker_and_releases_its_slot(socket_enabled, monkeypatch):
    from aiohttp import ClientSession

    active, cancelled = asyncio.Event(), asyncio.Event()
    request = job()

    async def source(req):
        if req.path.endswith("/stats"):
            return web.json_response(stats())
        if req.path.endswith("/clip.mp4"):
            return web.Response(body=b"synthetic clip")
        return web.json_response({"camera": request["camera"], "id": request["event"], "has_clip": True,
                                  "label": "person", "start_time": request["start"], "end_time": request["end"]})

    async def inference(*_args):
        active.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    monkeypatch.setattr(provider, "infer", inference)
    source_app = web.Application()
    source_app.router.add_get("/api/{rest:.*}", source)
    async with TestServer(source_app) as source_server, ClientSession() as session:
        origin = str(source_server.make_url("/")).rstrip("/")
        async with TestServer(provider.app(origin, TOKEN, "dummy:engine"), handler_cancellation=True) as server:
            endpoint = server.make_url("/v1/pose")
            bearer = {"Authorization": f"Bearer {TOKEN}"}
            running = asyncio.create_task(session.post(endpoint, json=request, headers=bearer))
            try:
                await asyncio.wait_for(active.wait(), 3)
                async with session.post(endpoint, json=request, headers=bearer) as response:
                    assert response.status == 503
            finally:
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)
            await asyncio.wait_for(cancelled.wait(), 3)
            replacement = AsyncMock(return_value=b"{}")
            monkeypatch.setattr(provider, "infer", replacement)
            # The slot stays occupied until the disconnected handler has closed
            # its Frigate session as well as its inference process.
            async with asyncio.timeout(3):
                while True:
                    async with session.post(endpoint, json=request, headers=bearer) as response:
                        if response.status != 503:
                            assert response.status == 200
                            break
                    await asyncio.sleep(0.02)
            replacement.assert_awaited_once()


async def test_the_overlay_waits_for_frigate_and_then_carries_on(hass, hass_ws_client):
    """29 Dec, live: Gate dropped to 4.3 frames a second for 15 seconds, and every clip said Frigate was busy."""
    entry, _, camera = await setup_camera(hass, "http://127.0.0.1", **{
        protocol.ENABLED: True, protocol.ORIGIN: "http://127.0.0.1:8765", protocol.TOKEN: TOKEN})
    rt, start = entry.runtime_data, time.time() - 60
    row = {"id": "test-event", "camera": "sample", "start_time": start, "end_time": start + 3, "label": "person", "has_clip": True}
    slow = stats()
    slow["cameras"]["another"]["process_fps"] = 3.9
    publish(rt, slow)
    asked = []

    async def provider_answer(_hass, _origin, _token, job, _picture=False):
        asked.append(job)
        if len(asked) == 1:
            raise pose_replay.ProviderBusy  # the app looks at Frigate for itself, and saw it a moment later
        return {"job": job, "sha256": "a" * 64, "width": 160, "height": 120, "duration_us": 3000000, "frames": []}

    ws = await hass_ws_client(hass)
    with patch.object(pose_replay.visual_search, "_get", AsyncMock(return_value=row)), \
            patch.object(pose_replay, "_request", provider_answer), patch.object(pose_replay, "WAIT_STEP", 0.1):
        await ws.send_json(subscription(camera, dt_util.utc_from_timestamp(start).isoformat()))
        assert (await ws.receive_json())["success"]
        assert (await ws.receive_json())["event"] == {"status": "waiting"} and not asked
        publish(rt)
        said = []
        while not said or "sha256" not in said[-1]:
            said.append((await ws.receive_json(timeout=3))["event"])
    assert len(asked) == 2 and [s["status"] for s in said if s["status"] != "waiting"] == ["working", "working", "insufficient"]


async def test_a_busy_provider_asks_to_be_tried_again_and_a_bad_recording_does_not(socket_enabled, monkeypatch):
    request, figures = job(), stats()
    row = {"id": request["event"], "camera": "sample", "start_time": request["start"], "end_time": request["end"],
           "label": "person", "has_clip": True}

    async def frigate(incoming):
        if incoming.path.endswith("/stats"):
            return web.json_response(figures)
        return web.Response(body=b"not a video") if incoming.path.endswith("clip.mp4") else web.json_response(row)

    source = web.Application()
    source.router.add_get("/api/{rest:.*}", frigate)
    monkeypatch.setenv("PYTHONPATH", str(FIXTURE))
    async with TestServer(source) as server, ClientSession() as session, \
            TestServer(provider.app(str(server.make_url("/")).rstrip("/"), TOKEN, "marker_engine:create")) as worker:
        async def ask():
            async with session.post(worker.make_url("/v1/pose"), json=request, headers={"Authorization": f"Bearer {TOKEN}"}) as answer:
                return answer.status, answer.headers.get(protocol.WAIT_HEADER)

        assert await ask() == (503, None)
        figures["cameras"]["another"]["process_fps"] = 1
        assert await ask() == (503, "1")


def test_the_clearest_frame_comes_back_as_a_small_picture_around_the_person(monkeypatch):
    from base64 import b64decode
    from importlib import import_module
    from io import BytesIO

    from PIL import Image

    monkeypatch.syspath_prepend(str(FIXTURE))
    engine, request = import_module("marker_engine").create, job()
    clip = (FIXTURE / "marker.mp4").read_bytes()
    assert "picture" not in provider.decode(clip, request, engine)  # only when it's asked for
    raw = provider.decode(clip, request, engine, None, True)
    result = protocol.checked_result(raw, request)
    picture = result["picture"]
    frame = next(f for f in result["frames"] if f["pts_us"] == picture["pts_us"])
    left, top, right, bottom = picture["box"]
    points = [p for p in frame["poses"][0]["points"] if p]
    assert all(left < x < right and top < y < bottom for x, y, _ in points)
    with Image.open(BytesIO(b64decode(picture["jpeg"]))) as image:
        assert image.width <= protocol.PICTURE_SIZE[0] and image.height <= protocol.PICTURE_SIZE[1]
        x, y, _ = points[8]
        red, green, _ = image.convert("RGB").getpixel((int((x - left) / (right - left) * image.width), int((y - top) / (bottom - top) * image.height)))
        assert red > 130 and green < 100  # the landmark is on the red marker in the cropped picture too
    for bad in ({**picture, "pts_us": 5}, {**picture, "jpeg": "PHN2Zz4="}, {**picture, "jpeg": "?"}, {**picture, "box": [0, 0, 0, 1]},
                {**picture, "jpeg": "A" * 200000}, {**picture, "extra": 1}, None):
        with pytest.raises(ValueError):
            protocol.checked_result({**raw, "picture": bad}, request)
