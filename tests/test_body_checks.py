"""Automatic body checks: finished person clips through the real provider to the Security page, and the trial's end."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import hashlib
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.sentient import body_checks, pose_protocol as protocol, pose_replay, posture
from custom_components.sentient.camsecurity import FRIGATE_ZONES
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.privacy import forget_recent
from custom_components.sentient.switch import set_guest_mode
from pose_worker import provider
from tests.test_pose_replay import FIXTURE, TOKEN, job, publish, setup_camera, stats

STANDING = {"shoulder": (50, 20), "hip": (50, 45), "knee": (50, 68), "ankle": (50, 90)}
CROUCHING = {"shoulder": (52, 45), "hip": (50, 70), "knee": (62, 72), "ankle": (52, 90)}
LYING = {"shoulder": (20, 80), "hip": (45, 82), "knee": (65, 83), "ankle": (88, 84)}
BENDING = {"shoulder": (25, 42), "hip": (50, 45), "knee": (50, 68), "ankle": (50, 90)}


def body(places, *, wrist=None, across=0):
    """Seventeen landmarks from the middle of each pair of joints, as fractions of a 100 by 100 picture."""
    points = [None] * 17
    for name, (left, right) in {"shoulder": (5, 6), "hip": (11, 12), "knee": (13, 14), "ankle": (15, 16)}.items():
        if place := places.get(name):
            points[left] = points[right] = ((place[0] + across) / 100, place[1] / 100, 0.9)
    if wrist:
        points[9] = (wrist[0] / 100, wrist[1] / 100, 0.9)
    return points


def result(*frames, sampled=None, fps=1):
    """A checked result with one list of bodies for each sample."""
    sampled = sampled or len(frames)
    rows = [{"pts_us": (i * 1000000 + 100000) // fps, "poses": [{"score": 0.9, "points": p} for p in people]}
            for i, people in enumerate(frames) if people]
    matched = sum(len(r["poses"]) for r in rows)
    return {"status": "ready", "sha256": "a" * 64, "width": 100, "height": 100, "duration_us": 16000000, "frames": rows,
            "coverage": {"sampled": sampled, "expected": sampled, "matched": matched, "detected": matched}}


@pytest.mark.parametrize(("places", "expected"), [
    (STANDING, "standing"), (CROUCHING, "low"), (LYING, "lying"), (BENDING, "bent"),
    ({k: STANDING[k] for k in ("shoulder", "hip")}, None),  # the legs are out of sight
    ({k: STANDING[k] for k in ("shoulder", "knee")}, None),
])
def test_posture_from_landmarks(places, expected):
    assert posture.posture(body(places), 100, 100) == expected
    # the same body on a wide picture keeps its shape once the picture's size is taken into account
    squeezed = [p and (p[0] / 4, p[1], p[2]) for p in body(places)]
    assert posture.posture(squeezed, 400, 100) == expected


def test_somebody_upright_whose_legs_run_off_the_picture_is_not_called_low():
    # shoulders, hips and guessed knees as the doorbell saw a person standing right beside it, 640 by 480
    close = [None] * 17
    close[5], close[6], close[11], close[12] = (0.782, 0.687, 0.99), (0.682, 0.668, 0.99), (0.727, 0.901, 0.96), (0.685, 0.886, 0.96)
    close[13], close[14] = (0.602, 0.867, 0.84), (0.665, 0.877, 0.62)
    assert posture.posture(close, 640, 480) is None
    assert posture.summarise([{**result([close], [close], [close]), "width": 640, "height": 480}], 1)["doing"] == {}
    # crouching still counts when the feet are in view, or are hidden with plenty of picture below
    assert posture.posture(body(CROUCHING), 100, 100) == "low"
    hidden = {k: (x, y - 30) for k, (x, y) in CROUCHING.items() if k != "ankle"}
    assert posture.posture(body(hidden), 100, 100) == "low"


def test_one_odd_sample_is_not_reported_and_two_together_are():
    odd = posture.summarise([result([body(STANDING)], [body(CROUCHING)], [body(STANDING)], [body(STANDING)])], 1)
    assert odd["doing"] == {"standing": 2} and odd["found"] == 4
    both = posture.summarise([result([body(STANDING)], [body(CROUCHING)], [body(CROUCHING)], [body(CROUCHING)])], 1)
    assert both["doing"] == {"low": 3}
    gap = posture.summarise([result([body(CROUCHING)], [], [body(CROUCHING)])], 1)
    assert gap["doing"] == {} and gap["found"] == 2 and gap["sampled"] == 3
    split = posture.summarise([result([body(CROUCHING)]), result([body(CROUCHING)])], 1)
    assert split["doing"] == {}  # two parts of a long visit aren't next to each other


def test_movement_and_a_raised_arm():
    walking = posture.summarise([result(*[[body(STANDING, across=20 * i)] for i in range(4)])], 1)
    assert walking["movement"] == "moving"
    waving = posture.summarise([result(*[[body(STANDING, wrist=(50, 5))]] * 3)], 1)
    assert waving["doing"] == {"standing": 3, "arm_raised": 3}
    together = posture.summarise([result(*[[body(STANDING), body(STANDING, across=30)]] * 3)], 1)
    assert together["people"] == 2 and together["movement"] is None  # can't say which of them moved


def test_four_samples_a_second_catch_a_quick_reach_without_calling_jitter_walking():
    wobble = [body(STANDING, across=4 * (i % 2)) for i in range(12)]
    still = posture.summarise([result(*[[p] for p in wobble], fps=4)], 4)
    assert still["movement"] == "still" and still["doing"] == {"standing": 3}
    walking = posture.summarise([result(*[[body(STANDING, across=5 * i)] for i in range(12)], fps=4)], 4)
    assert walking["movement"] == "moving"
    down, reach = [body(STANDING)], [body(STANDING, wrist=(50, 5))]
    quick = posture.summarise([result(down, down, reach, reach, [], reach, down, down, fps=4)], 4)
    assert quick["doing"] == {"standing": 2, "arm_raised": 1}  # one lost sample doesn't break it
    glitch = posture.summarise([result(down, down, reach, reach, down, down, down, down, fps=4)], 4)
    assert "arm_raised" not in glitch["doing"]  # half a second at this rate is still likely to be noise


@pytest.mark.parametrize(("found", "sampled", "fps", "expected"), [
    (1, 3, 1, True), (1, 16, 1, False), (2, 16, 1, True), (3, 64, 4, False), (4, 64, 4, True), (2, 6, 4, True), (0, 1, 1, False), (0, 0, 1, False),
])
def test_a_body_needs_about_a_second_of_samples(found, sampled, fps, expected):
    assert body_checks.body_found({"found": found, "sampled": sampled, "fps": fps}) is expected


def test_a_long_visit_is_checked_in_parts_the_provider_accepts():
    assert protocol.visit_parts(100, 110) == [(100, 110)]
    assert protocol.visit_parts(100, 120) == [(100, 116), (104, 120)]
    parts = protocol.visit_parts(1000.25, 1300.75)
    assert len(parts) == protocol.MAX_PARTS and parts[0][0] == 1000.25 and parts[-1][1] == pytest.approx(1300.75)
    now = time.time()
    visit = {**job(), "start": now - 400.123457, "end": now - 99.7}
    with pytest.raises(ValueError):
        protocol.checked_job(visit, now)  # not without saying which part
    for part in protocol.visit_parts(visit["start"], visit["end"]):
        assert protocol.checked_job(json.loads(json.dumps({**visit, "window": list(part)})), now)
    for bad in ([visit["start"] - 1, visit["start"] + 5], [visit["start"], visit["start"] + 17],
                [visit["end"] - 5, visit["end"] + 5], [visit["start"] + 5, visit["start"]], [visit["start"]], "part"):
        with pytest.raises(ValueError):
            protocol.checked_job({**visit, "window": bad}, now)


async def ready(hass, origin="http://127.0.0.1", **settings):
    entry, _, camera = await setup_camera(hass, origin, **{
        protocol.ENABLED: True, protocol.ORIGIN: "http://127.0.0.1:8765", protocol.TOKEN: TOKEN,
        "pose_body_checks": True, "pose_body_cameras": ["camera.fixture_view"], **settings})
    publish(entry.runtime_data)
    return entry, entry.runtime_data, camera


def event(name="visit", ago=60, length=3, **changes):
    start = time.time() - ago
    return {"id": name, "camera": "sample", "start_time": start, "end_time": start + length, "label": "person",
            "has_clip": True, "has_snapshot": True, "zones": [], **changes}


async def finished(checks):
    for _ in range(300):
        if not checks._task and not checks._timer:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the checks didn't finish")


@pytest.fixture
def quickly():
    with patch.multiple(body_checks, SETTLE=0, GAP=0, EARLIER_GAP=0):
        yield


async def test_a_finished_clip_is_checked_by_itself_and_shown_in_security(hass, hass_ws_client, monkeypatch, quickly):
    clip = (FIXTURE / "marker.mp4").read_bytes()
    monkeypatch.setenv("PYTHONPATH", str(FIXTURE))
    rows = {r["id"]: r for r in (event("short"), event("long", ago=200, length=60))}
    calls = []

    async def frigate(request):
        calls.append(request.path)
        if request.path.endswith("/stats"):
            return web.json_response(stats())
        if request.path.endswith("/clip.mp4"):
            return web.Response(body=clip, content_type="video/mp4")
        return web.json_response(rows[request.path.rsplit("/", 1)[1]])

    source = web.Application()
    source.router.add_get("/api/{rest:.*}", frigate)
    async with TestServer(source) as server:
        origin = str(server.make_url("/")).rstrip("/")
        async with TestServer(provider.app(origin, TOKEN, "marker_engine:create"), handler_cancellation=True) as worker:
            _, rt, _ = await ready(hass, origin, **{protocol.ORIGIN: str(worker.make_url("/"))})
            for row in rows.values():
                rt.security_events._message(SimpleNamespace(payload=json.dumps({"type": "end", "after": row})))
            assert rt.body_checks._task
            await finished(rt.body_checks)
    checked = rt.body_checks.results
    assert set(checked) == {"short", "long"}, calls
    assert checked["short"]["sampled"] == 3 and checked["short"]["found"] == 2 and checked["short"]["parts"] == 1
    assert checked["long"]["parts"] == checked["long"]["checked"] == 4 and checked["long"]["sampled"] == 12
    assert calls.count("/api/events/short/clip.mp4") == 1 and "/api/events/long/clip.mp4" not in calls
    assert sum(path.startswith("/api/sample/start/") for path in calls) == 4
    assert checked["short"]["picture"]["jpeg"] and checked["short"]["picture"]["part"] == 0 and len(checked["long"]["tracks"]) == 4

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/mind/details"})
    details = (await ws.receive_json())["result"]
    assert {v["id"]: v["body"]["body"] for v in details["security_visits"]} == {"short": True, "long": True}
    report = details["body_checks"]
    assert report["day"] == 1 and not report["finished"] and [r["id"] for r in report["recent"]] == ["short", "long"]
    assert sum(report["cameras"][0]["day"]) + sum(report["cameras"][0]["night"]) == 4
    assert not any(r.get("alerts") for r in rt.security_events.items.values())

    # the page's own data stays small; the pictures and the landmarks come when they're asked for
    assert "jpeg" not in json.dumps(details) and "sha256" not in json.dumps(details) and all(r["picture"] for r in report["recent"])
    await ws.send_json({"id": 10, "type": "sentient/security/body_checks/pictures", "event_ids": ["short", "gone"]})
    pictures = (await ws.receive_json())["result"]
    assert set(pictures) == {"short"} and all(0 <= v <= 1 for p in pictures["short"]["poses"][0] for v in p)
    await ws.send_json({"id": 11, "type": "sentient/security/body_checks/clip", "event": "short"})
    whole = (await ws.receive_json())["result"]
    assert whole["path"] == "/api/frigate/notifications/short/clip.mp4" and whole["skeleton"] and not whole["long"] and whole["at"] == 0
    await ws.send_json({"id": 12, "type": "sentient/security/body_checks/clip", "event": "long"})
    parts = (await ws.receive_json())["result"]
    assert parts["long"] and parts["at"] == [0, 16, pytest.approx(30.667, abs=0.01), pytest.approx(45.333, abs=0.01)][checked["long"]["picture"]["part"]]
    row = rows["long"]
    assert {f"/api/sample/start/{first}/end/{last}/clip.mp4" for first, last, _ in pose_replay.pieces(row["start_time"], row["end_time"])} == {
        path for path in calls if path.startswith("/api/sample/start/")}  # it plays the same bytes
    # and the skeleton is the one the check found, with nothing asked of Frigate or the app again
    asked = len(calls)
    for n, extra in ((13, {}), (14, {"piece": 2})):
        await ws.send_json({"id": n, "type": "sentient/pose_replay", "camera": parts["camera"], "event": "long" if extra else "short",
                            "observed_at": (parts if extra else whole)["observed_at"], "confirmed": True, **extra})
        assert (await ws.receive_json())["success"]
        event_data = (await ws.receive_json())["event"]
        assert event_data["sha256"] == hashlib.sha256(clip).hexdigest() and len(event_data["frames"]) == 2 and event_data["expires_in"]
        assert len(event_data["frames"][0]["poses"][0]["points"]) == 17
    assert len(calls) == asked
    await ws.send_json({"id": 15, "type": "sentient/security/body_checks/clip", "event": "gone"})
    assert not (await ws.receive_json())["success"]

    await ws.send_json({"id": 20, "type": "sentient/security/body_checks/review", "event_ids": ["short"], "value": "wrong"})
    assert (await ws.receive_json())["result"]["review"] == "wrong"
    assert rt.body_checks.report()["wrong"] == 1
    await ws.send_json({"id": 21, "type": "sentient/security/body_checks/review", "event_ids": ["gone"], "value": "right"})
    assert not (await ws.receive_json())["success"]


async def test_results_and_controls_are_for_administrators(hass, hass_ws_client, hass_read_only_access_token):
    _, rt, _ = await ready(hass)
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    for n, message in enumerate((
        {"type": "sentient/security/body_checks/review", "event_ids": ["visit"], "value": "right"},
        {"type": "sentient/security/body_checks/pictures", "event_ids": ["visit"]},
        {"type": "sentient/security/body_checks/clip", "event": "visit"},
        {"type": "sentient/security/body_checks/trial", "again": False}), 1):
        await ws.send_json({"id": n, **message})
        assert (await ws.receive_json())["error"]["code"] == "unauthorized"
    assert rt.body_checks.trial


@pytest.mark.parametrize("change", ["off", "pose off", "guest", "another camera", "hidden zone", "outside zones", "no clip",
                                    "still there", "a car", "too old"])
async def test_what_is_never_checked(hass, quickly, change):
    options = {"off": {"pose_body_checks": False}, "pose off": {protocol.ENABLED: False},
               "another camera": {"pose_body_cameras": ["camera.elsewhere"]},
               "hidden zone": {"security_event_hidden_zones": ["fixture_view/private"]}}.get(change, {})
    row = event(**{"no clip": {"has_clip": False}, "still there": {"end_time": None}, "a car": {"label": "car"},
                   "too old": {"start_time": time.time() - 73 * 3600, "end_time": time.time() - 73 * 3600 + 5}}.get(change, {}))
    with patch.object(pose_replay, "_request", AsyncMock()) as worker, \
            patch.object(pose_replay.visual_search, "_get", AsyncMock(return_value=row)) as get:
        entry, rt, _ = await ready(hass, **options)
        if change == "guest":
            set_guest_mode(hass, entry, True)
        if change == "outside zones":
            rt.security_events._zoned = {"sample"}
        rt.security_events.ingest(row)
        await finished(rt.body_checks)
        worker.assert_not_awaited()
        get.assert_not_awaited()
    assert not rt.body_checks.results


async def test_a_busy_frigate_is_waited_for_and_a_failing_app_is_given_up_on(hass, quickly):
    _, rt, _ = await ready(hass)
    checks = rt.body_checks
    checks.pause()
    with patch.object(checks, "kick"):
        rt.security_events.ingest(event())
    row = next(iter(rt.security_events.items.values()))
    with patch.object(rt.pose_replay, "async_check", AsyncMock(return_value={"status": "busy"})):
        for _ in range(5):
            await checks._check(row)
    assert not checks.results and checks._pending() and checks._later["visit"] > time.time() + 30
    with patch.object(rt.pose_replay, "async_check", AsyncMock(return_value={"status": "unavailable"})):
        for _ in range(body_checks.MOST_TRIES):
            assert not checks.results
            await checks._check(row)
    assert checks.results["visit"]["checked"] == 0
    assert checks.report()["failed"] == 1 and checks.report()["problem"]
    assert checks.visit(["visit"])["checked"] is False and not checks._pending()
    checks.stop()


async def test_one_part_that_fails_leaves_the_others(hass, quickly):
    _, rt, _ = await ready(hass)
    checks = rt.body_checks
    with patch.object(checks, "kick"):
        rt.security_events.ingest(event(ago=100, length=30))
    good = result(*[[body(STANDING)]] * 3)
    with patch.object(rt.pose_replay, "async_check", AsyncMock(side_effect=[{"status": "unavailable"}, good])):
        await checks._check(next(iter(rt.security_events.items.values())))
    assert checks.results["visit"]["parts"] == 2 and checks.results["visit"]["checked"] == 1
    checks.stop()


async def test_an_overlay_and_a_check_never_use_the_provider_together(hass, quickly):
    _, rt, camera = await ready(hass)
    row = event()
    working, most = 0, 0

    async def slow(*_args):
        nonlocal working, most
        working += 1
        most = max(most, working)
        await asyncio.sleep(0.1)
        working -= 1

    with patch.object(pose_replay, "_request", slow), patch.object(pose_replay.visual_search, "_get", AsyncMock(return_value=row)):
        part = (row["start_time"], row["end_time"])
        first = asyncio.create_task(rt.pose_replay.async_check(rt, camera, "visit", row["start_time"], part))
        await asyncio.sleep(0.02)
        assert (await rt.pose_replay.async_check(rt, camera, "visit", row["start_time"], part))["status"] == "busy"
        user = await hass.auth.async_create_system_user("Admin", group_ids=["system-admin"])
        said = []
        rt.pose_replay.subscribe(rt, user, {"camera": camera, "event": "visit", "observed_at": dt_util.utc_from_timestamp(row["start_time"]).isoformat()},
                                 lambda: True, said.append)
        await first
        while rt.pose_replay._sessions:
            await asyncio.sleep(0.02)
    assert most == 1 and said == [{"status": "working"}, {"status": "unavailable"}]


async def test_the_trial_starts_with_earlier_recordings_newest_first(hass, quickly):
    _, rt, _ = await ready(hass)
    checks = rt.body_checks
    with patch.object(checks, "kick"), patch.object(body_checks, "EARLIER", 2):
        for n, ago in enumerate((3000, 2000, 1000)):
            rt.security_events.ingest(event(f"old-{n}", ago=ago))
        checks.trial["started"] = time.time() - 500
        rt.security_events.ingest(event("new-0", ago=400))
        rt.security_events.ingest(event("new-1", ago=100))
        assert [r["id"] for r in checks._pending()] == ["new-1", "new-0", "old-2", "old-1"]
        checks.trial["earlier"] = False
        assert [r["id"] for r in checks._pending()] == ["new-1", "new-0"]
    checks.stop()


async def test_the_trial_ends_with_a_question_and_stops_checking(hass, hass_ws_client, freezer, quickly):
    entry, rt, _ = await ready(hass)
    ws = await hass_ws_client(hass)  # signed in now: a login doesn't last the week
    checks, issues = rt.body_checks, ir.async_get(hass)
    assert checks.running and not issues.async_get_issue(DOMAIN, body_checks.ISSUE)
    freezer.tick(timedelta(days=body_checks.TRIAL_DAYS, seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert checks.report()["finished"] and not checks.running
    assert issues.async_get_issue(DOMAIN, body_checks.ISSUE)
    rt.security_events.ingest(event())
    assert not checks._pending() and not checks._task

    # still finished, and still asking, after a restart
    await checks._store.async_save({"trial": checks.trial, "results": []})
    again = body_checks.BodyChecks(hass, entry.entry_id, rt.options, lambda: rt)
    ir.async_delete_issue(hass, DOMAIN, body_checks.ISSUE)
    await again.async_start()
    assert again.trial["finished"] and issues.async_get_issue(DOMAIN, body_checks.ISSUE)
    again.stop()

    await ws.send_json({"id": 1, "type": "sentient/security/body_checks/trial", "again": True})
    assert (await ws.receive_json())["success"]
    assert checks.running and not checks.trial["earlier"] and not issues.async_get_issue(DOMAIN, body_checks.ISSUE)
    await ws.send_json({"id": 2, "type": "sentient/security/body_checks/trial", "again": False})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert not entry.options["pose_body_checks"] and not checks.trial and not checks.results and checks.report() is None


async def test_forgetting_removes_the_results_too(hass, quickly):
    _, rt, _ = await ready(hass)
    now = time.time()
    rt.body_checks.results = {name: {"id": name, "camera": "fixture_view", "start": now - ago, "at": now - ago, "dark": False,
                                     "checked": 0, "sampled": 0, "found": 0} for name, ago in (("new", 600), ("old", 90000))}
    gone = forget_recent(rt, 1)
    assert gone["body_checks"] == 1 and set(rt.body_checks.results) == {"old"}


async def test_a_chosen_camera_needs_no_other_security_setting(hass, quickly):
    _, rt, camera = await ready(hass, clip_cameras=[])
    checks = rt.body_checks
    assert "fixture_view" not in rt.security_events.cameras() and pose_replay.binding(hass, rt, None, camera)
    asked = []

    async def check(_rt, entity, event_id, *_):
        asked.append((entity, event_id))
        return result([body(STANDING)], [body(STANDING)])

    rt.pose_replay.async_check = check
    with patch.object(checks, "kick"):
        for row in (event("visit"), event("gone", ago=90), event("car", label="car"), event("other", camera="elsewhere")):
            rt.security_events._message(SimpleNamespace(payload=json.dumps({"type": "end", "after": row})))
    assert set(checks._extra) == {"visit", "gone"} and not rt.security_events.items
    checks.forget(dt_util.utc_from_timestamp(time.time() - 95), time.time() - 80)
    assert set(checks._extra) == {"visit"} and checks.report()["waiting"] == 1
    checks.kick()
    await finished(checks)
    assert asked == [(camera, "visit")] and not checks._extra
    assert checks.report()["recent"][0]["id"] == "visit" and not checks.report()["refused"]
    assert not rt.security_events.items  # and it still isn't on the security list
    # a hidden zone still rules it out, unless the camera is on the list that accepts that
    rt.options["security_event_hidden_zones"] = ["fixture_view/Quiet"]
    hass.data.setdefault(FRIGATE_ZONES, {})[hass.config_entries.async_entries("frigate")[0].entry_id] = {}
    assert not pose_replay.binding(hass, rt, None, camera)


def with_picture(checked):
    return {**checked, "picture": {"pts_us": checked["frames"][0]["pts_us"], "box": [0.25, 0, 0.75, 1], "jpeg": "/9j/"}}


async def test_only_the_latest_checks_keep_a_picture_and_it_goes_with_the_result(hass, quickly):
    entry, rt, _ = await ready(hass)
    checks = rt.body_checks
    checks.pause()
    with patch.object(checks, "kick"), patch.object(body_checks, "RECENT", 2):
        for n in range(3):
            rt.security_events.ingest(event(f"visit-{n}", ago=300 - n * 60))
        for row in list(rt.security_events.items.values()):
            with patch.object(rt.pose_replay, "async_check", AsyncMock(return_value=with_picture(result([body(STANDING)], [body(STANDING)])))):
                await checks._check(row)
    assert [("picture" in r, "tracks" in r) for r in checks._newest()] == [(True, True), (True, True), (False, False)]
    kept = checks.pictures(["visit-0", "visit-1", "visit-2"])
    assert set(kept) == {"visit-1", "visit-2"} and kept["visit-2"]["poses"][0][5] == [0.5, 0.2]  # half way across the crop
    at = dt_util.utc_from_timestamp(checks.results["visit-2"]["start"]).isoformat()
    track = checks.track("visit-2", None, at)
    assert track["frames"][0]["poses"][0]["points"][5][:2] == [0.5, 0.2] and track["frames"][0]["poses"][0]["points"][0] is None
    assert not checks.track("visit-2", None, "2026-01-01T00:00:00+00:00") and not checks.track("visit-2", 3, at) and not checks.track("visit-0", None, at)

    # a long visit checked before 2.12.0 kept neither its end nor any landmarks: the overlay looks again, and doesn't fall over
    older = checks.results["visit-1"]
    older["parts"] = 3
    del older["end"], older["tracks"]
    assert checks.track("visit-1", 1, dt_util.utc_from_timestamp(older["start"]).isoformat()) is None

    rt.options["pose_body_cameras"] = []  # a camera that may no longer be checked doesn't show what it kept either
    checks.options = rt.options
    assert not checks.pictures(["visit-2"])
    rt.options["pose_body_cameras"] = ["camera.fixture_view"]
    set_guest_mode(hass, entry, True)
    assert not checks.pictures(["visit-2"]) and not checks.clip("visit-2", None)
    set_guest_mode(hass, entry, False)
    checks.forget(dt_util.utc_from_timestamp(time.time() - 250))
    assert not checks.pictures(["visit-1", "visit-2"]) and not checks.results
    checks.stop()
