"""Cameras with live video only (issue #515): a frame of it is used, never the integration's stand-in image."""

import asyncio
from base64 import b64decode
import io
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant import components
from homeassistant.components.camera import DATA_COMPONENT, Image as CameraImage, WebRTCAnswer, WebRTCError
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from PIL import Image
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import live_frame
from custom_components.sentient.ai import async_generate
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.spots import SpotUnavailable

from .test_spots import OPTIONS, _jpeg

PLACEHOLDER = (Path(components.__file__).parent / "nest" / "placeholder.png").read_bytes()
GRAB = "homeassistant.components.camera.async_get_image"
STAND_IN = CameraImage("image/png", PLACEHOLDER)
BOX = [0.2, 0.2, 0.8, 0.8]


async def _setup(hass: HomeAssistant, tmp_path, platform: str = "nest"):
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data=OPTIONS, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    er.async_get(hass).async_get_or_create("camera", platform, "front", suggested_object_id="front")
    hass.states.async_set("camera.front", "streaming", {"friendly_name": "Front"})
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": "A car is parked there."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    entry.runtime_data.spots.set("camera.front", "the drive", BOX)
    return entry.runtime_data, calls


class FakeNest:
    """A camera's end of a live stream, as strict about the offer as Google's published rules."""

    def __init__(self, hass: HomeAssistant, refuse: str | None = None) -> None:
        self.refuse, self.offers, self.closed, self.viewers = refuse, [], [], {}
        hass.data[DATA_COMPONENT] = SimpleNamespace(get_entity=lambda entity_id: self if entity_id == "camera.front" else None)

    def async_get_webrtc_client_configuration(self):
        return SimpleNamespace(configuration=SimpleNamespace(ice_servers=[]), data_channel="dataSendChannel")

    async def async_handle_async_webrtc_offer(self, offer: str, session_id: str, send_message) -> None:
        self.offers.append(offer)
        if self.refuse:
            send_message(WebRTCError("nest", self.refuse))
            return
        from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
        from av import VideoFrame

        parts = offer.split("\r\nm=")
        assert [p.split(" ")[0] for p in parts[1:]] == ["audio", "video", "application"]
        assert "a=recvonly" in parts[1] and "a=recvonly" in parts[2]
        assert [line for line in parts[1].splitlines() if line.startswith("a=rtpmap")] == ["a=rtpmap:96 opus/48000/2"]
        assert "H264/90000" in parts[2] and offer.endswith("\n")

        class Drive(VideoStreamTrack):
            """A green car on the left of a grey drive."""

            async def recv(self):
                pts, time_base = await self.next_timestamp()
                view = Image.new("RGB", (640, 480), (90, 90, 90))
                view.paste((0, 200, 0), (0, 0, 320, 480))
                frame = VideoFrame.from_image(view)
                frame.pts, frame.time_base = pts, time_base
                return frame

        pc = self.viewers[session_id] = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        await pc.setRemoteDescription(RTCSessionDescription(offer, "offer"))
        pc.addTrack(Drive())
        await pc.setLocalDescription(await pc.createAnswer())
        lines = pc.localDescription.sdp.split("\r\n")  # Google leaves the candidates' foundation out
        send_message(WebRTCAnswer("\r\n".join(
            "a=candidate: " + line.split(" ", 1)[1] if line.startswith("a=candidate:") else line for line in lines)))

    def close_webrtc_session(self, session_id: str) -> None:
        self.closed.append(session_id)

    async def finish(self) -> None:
        for pc in self.viewers.values():
            await pc.close()


@pytest.fixture
def loopback(monkeypatch, socket_enabled):
    """The test harness makes up the machine's network address; both ends of the stream are on this one."""
    monkeypatch.setattr("aioice.ice.get_host_addresses", lambda use_ipv4, use_ipv6: ["127.0.0.1"])


async def test_a_look_uses_a_frame_of_the_live_video(hass: HomeAssistant, tmp_path, hass_ws_client, loopback) -> None:
    rt, calls = await _setup(hass, tmp_path)
    nest = FakeNest(hass)
    ws = await hass_ws_client(hass)
    rt.spots.set("camera.front", "the drive", [0.0, 0.0, 0.4, 1.0])
    try:
        with patch(GRAB, return_value=STAND_IN):
            # the change check, the look and the page come one after another: one visit to the camera
            assert await rt.watches.unchanged("k", "camera.front", "drive") is False
            assert (await rt.watches.async_look("camera.front", "Is it empty?", "drive"))["answer"]
            assert (await rt.watches.async_look("camera.front", "What is there?"))["answer"]
            await ws.send_json({"id": 1, "type": "sentient/spots/picture", "camera": "camera.front"})
            page = (await ws.receive_json())["result"]
        assert len(nest.offers) == 1 and nest.closed == list(nest.viewers)  # and it left again
        crop, whole = (Image.open(tmp_path / "sentient" / c.data["attachments"][0]["media_content_id"].rsplit("/", 1)[1]) for c in calls)
        red, green, _blue = crop.convert("RGB").getpixel((crop.width // 2, crop.height // 2))
        assert green > 150 > red
        assert whole.size == (640, 480)
        drawn = Image.open(io.BytesIO(b64decode(page["picture"].split(",", 1)[1])))
        assert page["usable"] is True and drawn.size == (640, 480)
        assert drawn.getpixel((600, 240))[1] < 130  # the grey side, so it's the right way round
    finally:
        await nest.finish()


async def test_a_refused_stream_is_not_asked_for_again_at_once(hass: HomeAssistant, tmp_path, loopback) -> None:
    rt, calls = await _setup(hass, tmp_path)
    nest = FakeNest(hass, refuse="Rate limited")
    with patch(GRAB, return_value=STAND_IN):
        for _ in range(3):
            with pytest.raises(SpotUnavailable, match="only gives live video"):
                await rt.watches.async_look("camera.front", "Is it empty?", "drive")
        assert len(nest.offers) == len(nest.closed) == 1
        with patch.object(live_frame, "REST", -1), pytest.raises(SpotUnavailable):
            await rt.watches.async_look("camera.front", "Is it empty?", "drive")
    assert len(nest.offers) == 2 and not calls


async def test_a_caller_that_gives_up_leaves_the_visit_running(hass: HomeAssistant) -> None:
    ready = asyncio.Event()

    async def grab(_hass, _camera):
        await ready.wait()
        return b"frame"

    with patch.object(live_frame, "_async_grab", grab):
        with pytest.raises(TimeoutError):
            async with asyncio.timeout(0.01):
                await live_frame.async_live_frame(hass, "camera.front")
        ready.set()
        assert await live_frame.async_live_frame(hass, "camera.front") == b"frame"


# in the tests below the live video can't be had either (there is no such camera in the test house)
async def test_a_stand_in_picture_never_reaches_the_ai(hass: HomeAssistant, tmp_path) -> None:
    rt, calls = await _setup(hass, tmp_path)
    with patch(GRAB, return_value=STAND_IN):
        for spot in ("drive", None):
            with pytest.raises(SpotUnavailable, match="only gives live video"):
                await rt.watches.async_look("camera.front", "Is a car there?" if spot is None else "Is it empty?", spot)
        with pytest.raises(HomeAssistantError, match="only gives live video"):
            await rt.spots.async_learn("camera.front", "the gate")
        # any other job that attaches the live camera itself
        with pytest.raises(HomeAssistantError, match="only gives live video"):
            await async_generate(hass, {"task_name": "x", "instructions": "y", "attachments": [
                {"media_content_id": "media-source://camera/camera.front", "media_content_type": "image/jpeg"}]})
        assert (await rt.drive.async_check(force=True))["checked_now"] is False
    assert not calls
    assert rt.ai.fails_in_row == 0  # the AI didn't fail: it was never asked
    assert not list(tmp_path.rglob("*.jpg"))


async def test_a_stand_in_picture_is_not_an_unchanged_scene(hass: HomeAssistant, tmp_path) -> None:
    rt, _calls = await _setup(hass, tmp_path)
    with patch(GRAB, return_value=STAND_IN):
        for spot in ("drive", None):
            assert await rt.watches.unchanged("k", "camera.front", spot) is False
            assert await rt.watches.unchanged("k", "camera.front", spot) is False


async def test_the_doorbell_does_not_keep_a_stand_in_picture(hass: HomeAssistant, tmp_path, monkeypatch) -> None:
    rt, _calls = await _setup(hass, tmp_path)
    monkeypatch.setattr(type(rt.visitors), "camera", "camera.front")
    with patch(GRAB, return_value=STAND_IN):
        assert await rt.visitors._grab() is None
    with patch(GRAB, return_value=CameraImage("image/jpeg", _jpeg())):
        assert await rt.visitors._grab() is not None


async def test_real_pictures_still_work(hass: HomeAssistant, tmp_path) -> None:
    """An older Nest camera gives real stills through the same integration."""
    rt, calls = await _setup(hass, tmp_path)
    with patch(GRAB, return_value=CameraImage("image/jpeg", _jpeg())):
        assert (await rt.watches.async_look("camera.front", "Is it empty?", "drive"))["answer"]
        assert (await rt.watches.async_look("camera.front", "What is there?"))["answer"]
        await rt.watches.unchanged("k", "camera.front", "drive")
        assert await rt.watches.unchanged("k", "camera.front", "drive") is True
    assert len(calls) == 2


async def test_other_cameras_are_not_fetched_twice(hass: HomeAssistant, tmp_path) -> None:
    rt, calls = await _setup(hass, tmp_path, platform="frigate")
    with patch(GRAB, side_effect=AssertionError("fetched")) as grab:
        assert (await rt.watches.async_look("camera.front", "What's at the front?"))["answer"]
    assert len(calls) == 1 and not grab.called


async def test_the_spots_page_is_told(hass: HomeAssistant, tmp_path, hass_ws_client) -> None:
    await _setup(hass, tmp_path)
    ws = await hass_ws_client(hass)
    for i, (image, usable) in enumerate(((STAND_IN, False), (CameraImage("image/jpeg", _jpeg()), True)), 1):
        with patch(GRAB, return_value=image):
            await ws.send_json({"id": i, "type": "sentient/spots/picture", "camera": "camera.front"})
            assert (await ws.receive_json())["result"] == {"usable": usable, "picture": None}

async def test_live_frame_expires_without_another_request(hass: HomeAssistant, monkeypatch):
    monkeypatch.setattr(live_frame, "KEEP", 0.01)
    with patch.object(live_frame, "_async_grab", return_value=b"private frame"):
        assert await live_frame.async_live_frame(hass, "camera.front") == b"private frame"
        await asyncio.sleep(0.05)
        assert not hass.data.get(live_frame._CACHE)


async def test_forget_removes_completed_live_frame(hass: HomeAssistant, tmp_path):
    from custom_components.sentient.privacy import forget_recent

    rt, _ = await _setup(hass, tmp_path)
    with patch.object(live_frame, "_async_grab", return_value=b"private frame"):
        await live_frame.async_live_frame(hass, "camera.front")
        forget_recent(rt)
        assert not hass.data.get(live_frame._CACHE)


async def test_failed_live_frame_cooldown_expires_and_retries(hass: HomeAssistant, monkeypatch):
    monkeypatch.setattr(live_frame, "REST", 0.02)
    with patch.object(live_frame, "_async_grab", side_effect=[HomeAssistantError("offline"), b"new frame"]) as grab:
        for _ in range(2):
            with pytest.raises(HomeAssistantError, match="No picture"):
                await live_frame.async_live_frame(hass, "camera.front")
        assert grab.await_count == 1
        await asyncio.sleep(0.05)
        assert not hass.data.get(live_frame._CACHE)
        assert await live_frame.async_live_frame(hass, "camera.front") == b"new frame"
        assert grab.await_count == 2


@pytest.mark.parametrize("operation", ["forget", "unload"])
async def test_inflight_live_frame_cannot_survive_invalidation(hass: HomeAssistant, tmp_path, operation):
    from custom_components.sentient.privacy import forget_recent

    rt, _ = await _setup(hass, tmp_path)
    begun, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = 0

    async def grab(_hass, _camera):
        nonlocal calls
        calls += 1
        if calls > 1:
            return b"new frame"
        begun.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            # Some camera integrations may finish already-started work despite cancellation.
            await release.wait()
            return b"forgotten frame"

    with patch.object(live_frame, "_async_grab", grab):
        first = asyncio.create_task(live_frame.async_live_frame(hass, "camera.front"))
        await begun.wait()
        second = asyncio.create_task(live_frame.async_live_frame(hass, "camera.front"))
        await asyncio.sleep(0)
        assert calls == 1
        if operation == "forget":
            forget_recent(rt)
        else:
            entry = hass.config_entries.async_entries(DOMAIN)[0]
            assert await hass.config_entries.async_unload(entry.entry_id)
        await cancelled.wait()
        assert not hass.data.get(live_frame._CACHE)
        if operation == "forget":
            assert await live_frame.async_live_frame(hass, "camera.front") == b"new frame"
        release.set()
        for waiter in (first, second):
            with pytest.raises(HomeAssistantError, match="invalidated"):
                await waiter
        if operation == "forget":
            assert await live_frame.async_live_frame(hass, "camera.front") == b"new frame"
            assert calls == 2
        else:
            assert not hass.data.get(live_frame._CACHE)
            assert calls == 1


async def test_live_frame_caller_cancel_preserves_shared_visit(hass: HomeAssistant):
    started, release = asyncio.Event(), asyncio.Event()
    async def grab(_hass, _camera):
        started.set()
        await release.wait()
        return b"frame"

    with patch.object(live_frame, "_async_grab", side_effect=grab) as capture:
        first = asyncio.create_task(live_frame.async_live_frame(hass, "camera.front"))
        await started.wait()
        second = asyncio.create_task(live_frame.async_live_frame(hass, "camera.front"))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        release.set()
        assert await second == b"frame"
        assert capture.await_count == 1


async def test_unload_removes_completed_live_frame(hass: HomeAssistant, tmp_path):
    await _setup(hass, tmp_path)
    with patch.object(live_frame, "_async_grab", return_value=b"private frame"):
        assert await live_frame.async_live_frame(hass, "camera.front") == b"private frame"
        entry = hass.config_entries.async_entries(DOMAIN)[0]
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert not hass.data.get(live_frame._CACHE)


async def test_late_expiry_cannot_remove_replacement_frame(hass: HomeAssistant):
    with patch.object(live_frame, "_async_grab", side_effect=[b"old", b"new"]):
        assert await live_frame.async_live_frame(hass, "camera.front") == b"old"
        stale = hass.data[live_frame._CACHE]["camera.front"]
        # Model an event-loop timer delayed past the expiry before the next look.
        stale["done"] -= live_frame.KEEP + 1
        assert await live_frame.async_live_frame(hass, "camera.front") == b"new"
        live_frame._expire(hass, "camera.front", stale)
        assert await live_frame.async_live_frame(hass, "camera.front") == b"new"
