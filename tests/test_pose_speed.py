"""The pose speed test: rising rates through the real provider, where it stops, and what it suggests."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest

from custom_components.sentient import pose_protocol as protocol, pose_speed
from custom_components.sentient.switch import set_guest_mode
from pose_worker import provider
from tests.test_body_checks import event, ready
from tests.test_pose_replay import FIXTURE, TOKEN, publish, stats

GOOD = {"sha256": "a" * 64, "coverage": {"sampled": 10, "expected": 10}}


async def over(speed):
    for _ in range(400):
        if not speed._task:
            return speed.report()
        await asyncio.sleep(0.05)
    raise AssertionError("the speed test didn't finish")


async def with_recording(hass, **settings):
    entry, rt, camera = await ready(hass, **{"pose_body_checks": False, **settings})
    rt.security_events._message(SimpleNamespace(payload=json.dumps({"type": "end", "after": event("visit", ago=60, length=8)})))
    return entry, rt, camera


@pytest.fixture
def at_once():
    with patch.multiple(pose_speed, LOAD_SHOWS=0, LONGEST=0):
        yield


def answers(rt, reply):
    asked = []

    async def check(_rt, entity, event_id, start, part, *, fps, watch):
        asked.append(fps)
        publish(rt)
        watch()
        return reply(fps)

    rt.pose_replay.async_check = check
    return asked


async def test_every_rate_goes_through_the_real_provider(hass, hass_ws_client, monkeypatch, at_once):
    monkeypatch.setenv("PYTHONPATH", str(FIXTURE))
    clip, row = (FIXTURE / "marker.mp4").read_bytes(), event("visit", ago=60, length=8)

    async def frigate(request):
        if request.path.endswith("/stats"):
            publish(rt)  # and over MQTT
            return web.json_response(stats())
        if request.path.endswith("/clip.mp4"):
            return web.Response(body=clip, content_type="video/mp4")
        return web.json_response(row)

    source = web.Application()
    source.router.add_get("/api/{rest:.*}", frigate)
    async with TestServer(source) as server:
        origin = str(server.make_url("/")).rstrip("/")
        async with TestServer(provider.app(origin, TOKEN, "marker_engine:create"), handler_cancellation=True) as worker:
            _, rt, _ = await ready(hass, origin, **{protocol.ORIGIN: str(worker.make_url("/")), "pose_body_checks": False})
            rt.security_events._message(SimpleNamespace(payload=json.dumps({"type": "end", "after": row})))
            ws = await hass_ws_client(hass)
            await ws.send_json({"id": 1, "type": "sentient/pose_speed/test", "start": True})
            started = (await ws.receive_json())["result"]
            assert started["running"] and started["suggested"] is None
            await over(rt.pose_speed)
            await ws.send_json({"id": 2, "type": "sentient/pose_speed"})
            report = (await ws.receive_json())["result"]
    assert [r["fps"] for r in report["rows"]] == list(pose_speed.RATES[:len(report["rows"])]) and len(report["rows"]) >= 3
    assert [r["frames"] for r in report["rows"][:3]] == [3, 6, 12]
    assert report["rows"][0]["process"] == 5 and report["rows"][0]["load"] is not None
    assert report["suggested"] >= 4 and report["chosen"] == 1  # it suggests and changes nothing
    assert "visit" not in json.dumps(report)


async def test_it_stops_at_the_first_rate_that_is_too_much(hass, at_once):
    _, rt, _ = await with_recording(hass)
    asked = answers(rt, lambda fps: GOOD if fps < 6 else {"status": "busy"})
    assert rt.pose_speed.start() and not rt.pose_speed.start()
    report = await over(rt.pose_speed)
    assert asked == [1, 2, 4, 6] and report["suggested"] == 4 and report["ended"] == "busy"
    answers(rt, lambda fps: GOOD if fps < 2 else {"status": "unavailable"})
    rt.pose_speed.start()
    report = await over(rt.pose_speed)
    assert report["suggested"] == 1 and report["ended"] == "failed"
    answers(rt, lambda fps: {**GOOD, "coverage": {"sampled": 5 if fps > 4 else 10, "expected": 10}})
    rt.pose_speed.start()
    report = await over(rt.pose_speed)
    assert report["suggested"] == 4 and report["ended"] == "recording"
    with patch.object(pose_speed, "PACE", 0):
        answers(rt, lambda fps: GOOD)
        rt.pose_speed.start()
        report = await over(rt.pose_speed)
    assert report["suggested"] is None and report["ended"] == "slow" and len(report["rows"]) == 1


async def test_a_rate_is_held_until_frigate_reports_the_load(hass):
    _, rt, _ = await with_recording(hass)
    asked = []

    async def check(*_args, fps, watch):
        asked.append(fps)
        await asyncio.sleep(0.02)
        if len(asked) == 3:
            publish(rt)
        watch()
        return GOOD

    rt.pose_replay.async_check = check
    with patch.multiple(pose_speed, LOAD_SHOWS=0.01, RATES=(1,)):
        rt.pose_speed.start()
        report = await over(rt.pose_speed)
    assert asked == [1, 1, 1] and report["suggested"] == 1 and report["ended"] == "done"


async def test_no_recording_guest_mode_and_a_changed_provider(hass, at_once):
    entry, rt, _ = await ready(hass, pose_body_checks=False)
    rt.pose_speed.start()
    assert (await over(rt.pose_speed))["ended"] == "no_recording"
    rt.security_events._message(SimpleNamespace(payload=json.dumps({"type": "end", "after": event("visit", ago=60, length=8)})))
    waiting = asyncio.Event()

    async def check(*_args, **_kwargs):
        waiting.set()
        await asyncio.sleep(60)

    rt.pose_replay.async_check = check
    rt.pose_speed.start()
    await waiting.wait()
    set_guest_mode(hass, entry, True)
    assert rt.pose_speed._task is None and rt.pose_speed.report() == {"available": False} and not rt.pose_speed.start()
    set_guest_mode(hass, entry, False)
    assert rt.pose_speed.report()["ended"] == "stopped"
    rt.pose_speed.rows = [{"fps": 1, "why": None}]
    rt.pose_speed.configure({**rt.options, protocol.FPS: 4})
    assert rt.pose_speed.rows and rt.pose_speed.report()["chosen"] == 4
    rt.pose_speed.configure({**rt.options, protocol.ORIGIN: "http://127.0.0.1:9999"})
    assert not rt.pose_speed.rows


async def test_only_an_administrator_can_run_it(hass, hass_ws_client, hass_read_only_access_token):
    await with_recording(hass)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    for i, msg in enumerate(({"type": "sentient/pose_speed"}, {"type": "sentient/pose_speed/test", "start": True}), 1):
        await ws.send_json({"id": i, **msg})
        assert (await ws.receive_json())["error"]["code"] == "unauthorized"
