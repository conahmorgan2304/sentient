"""Local pose admission, matching and recording replay through Sentient's websocket."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web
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
        rt.options.pop("security_event_hidden_zones")
        async_expose_entity(hass, "conversation", camera, False)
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
    with patch.object(pose_replay.visual_search, "_get", AsyncMock()) as get:
        await ws.send_json(subscription(camera, at, 11))
        assert (await ws.receive_json())["success"]
        assert (await ws.receive_json())["event"] == {"status": "unavailable"}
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
        assert (await ws.receive_json())["event"] == {"status": "unavailable"}
        hass.config_entries.async_update_entry(entry, options={**entry.options, protocol.ENABLED: False})
        assert (await ws.receive_json(timeout=3))["event"] == {"status": "unavailable", "revoked": True}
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
                                    "cameras": ["sample"]}) == ("http://ccab4aaf-frigate:5000", TOKEN, {"sample"})
    with pytest.raises(ValueError):
        supervisor_app.settings(config["options"])
    with pytest.raises(ValueError):
        supervisor_app.settings({"frigate_host": "ccab4aaf-frigate:5000/path", "token": TOKEN, "cameras": ["sample"]})
    paths = [tmp_path / model for model in supervisor_app.MODEL_FILES.values()]
    assert not supervisor_app.models_ready(paths)
    for path in paths:
        path.write_bytes(b"synthetic file presence only")
    assert supervisor_app.models_ready(paths)
    paths[0].unlink()
    paths[0].symlink_to(paths[1])
    assert not supervisor_app.models_ready(paths)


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
