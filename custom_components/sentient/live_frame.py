"""One picture from a camera that only streams live video over WebRTC (a newer Nest).

Such a camera has no still picture to ask for, so Sentient joins the live stream as a viewer would, keeps
the first whole frame, and leaves. Google's SDM API wants the offer in a set order (audio, video, data channel)
and allows only a few streams a minute, so a frame is shared for a few seconds and a failure isn't retried at once.

The WebRTC library is fetched by Home Assistant the first time such a camera is looked at; nobody else needs it.
"""

from __future__ import annotations

import asyncio
import io
import logging
from time import monotonic
from uuid import uuid4

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

_LOGGER = logging.getLogger(__name__)
REQUIREMENT = "aiortc>=1.14.0"
_CACHE = "sentient_live_frames"
_GENERATION = "sentient_live_frame_generation"
WITHIN = 25  # seconds for the whole visit: signalling, connecting and the first whole frame
KEEP = 10  # seconds a frame is shared: a change check and the look after it are one visit
REST = 20  # seconds before trying again after a failure


async def async_live_frame(hass: HomeAssistant, camera: str) -> bytes:
    """A JPEG of what the camera's live stream shows now; raises HomeAssistantError if there's none to be had."""
    generation = hass.data.get(_GENERATION)
    cache = hass.data.setdefault(_CACHE, {})
    row = cache.get(camera)
    if row is not None and row["done"] is not None and monotonic() - row["done"] > (REST if row["failed"] else KEEP):
        _expire(hass, camera, row)
        cache = hass.data.setdefault(_CACHE, {})
        row = None
    if row is None:
        row = cache[camera] = {"done": None, "failed": False, "invalidated": False, "expiry": None}
        row["task"] = hass.async_create_background_task(_async_visit(hass, camera, row), f"sentient live frame {camera}")
    # a caller that gives up doesn't end the visit: whoever asks next can still use the frame
    try:
        frame = await asyncio.shield(row["task"])
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling() or generation is hass.data.get(_GENERATION):
            raise
        raise HomeAssistantError("Live camera picture was invalidated") from None
    if generation is not hass.data.get(_GENERATION):
        raise HomeAssistantError("Live camera picture was invalidated")
    if frame is None:
        raise HomeAssistantError(f"No picture could be taken from the live video of {camera}")
    return frame


async def _async_visit(hass: HomeAssistant, camera: str, row: dict) -> bytes | None:
    try:
        async with asyncio.timeout(WITHIN):
            frame = await _async_grab(hass, camera)
            return None if row["invalidated"] else frame
    except Exception as err:  # noqa: BLE001 - said once here; every caller then reports that it couldn't look
        row["failed"] = True
        _LOGGER.warning("Couldn't take a picture from the live video of %s: %s", camera, err or type(err).__name__)
        return None
    finally:
        row["done"] = monotonic()
        # A completed Task owns the frame bytes, so evict the whole row even
        # when nobody asks for another picture. Forgotten/replaced rows
        # must not remove or repopulate a newer visit.
        if hass.data.get(_CACHE, {}).get(camera) is row:
            row["expiry"] = asyncio.get_running_loop().call_later(
                REST if row["failed"] else KEEP, _expire, hass, camera, row)


@callback
def _expire(hass: HomeAssistant, camera: str, row: dict) -> None:
    if (expiry := row.get("expiry")) is not None:
        expiry.cancel()
        row["expiry"] = None
    cache = hass.data.get(_CACHE)
    if cache is not None and cache.get(camera) is row:
        cache.pop(camera)
        if not cache:
            hass.data.pop(_CACHE, None)


@callback
def clear(hass: HomeAssistant) -> None:
    """Drop cached images and invalidate all existing visits and waiters."""
    hass.data[_GENERATION] = object()
    for row in hass.data.pop(_CACHE, {}).values():
        row["invalidated"] = True
        if (expiry := row.get("expiry")) is not None:
            expiry.cancel()
            row["expiry"] = None
        if not row["task"].done():
            row["task"].cancel()


async def _async_library(hass: HomeAssistant):
    from homeassistant.requirements import async_process_requirements

    from .const import DOMAIN

    await async_process_requirements(hass, DOMAIN, [REQUIREMENT], is_built_in=False)

    def load():
        import aiortc
        import aiortc.mediastreams

        return aiortc

    return await hass.async_add_executor_job(load)


def _tidy_answer(sdp: str) -> str:
    """Google leaves the foundation out of its ICE candidates, which strict readers refuse (newer HA adds it)."""
    lines, number = [], 0
    for line in sdp.splitlines():
        if line.startswith("a=candidate: "):
            number += 1
            line = line.replace("a=candidate: ", f"a=candidate:{number} ", 1)
        lines.append(line)
    return "\r\n".join(lines) + "\r\n"


def _jpeg(frame) -> bytes:
    out = io.BytesIO()
    frame.to_image().save(out, "JPEG", quality=90)
    return out.getvalue()


async def _async_grab(hass: HomeAssistant, camera: str) -> bytes:
    from homeassistant.components.camera import DATA_COMPONENT, WebRTCAnswer, WebRTCError

    entity = hass.data[DATA_COMPONENT].get_entity(camera) if DATA_COMPONENT in hass.data else None
    if entity is None:
        raise HomeAssistantError("the camera isn't available")
    rtc = await _async_library(hass)
    config = entity.async_get_webrtc_client_configuration()
    servers = [rtc.RTCIceServer(urls=s.urls, username=s.username, credential=s.credential)
               for s in config.configuration.ice_servers]
    pc = rtc.RTCPeerConnection(rtc.RTCConfiguration(iceServers=servers))
    session_id, offered = uuid4().hex, False
    loop = asyncio.get_running_loop()
    answer: asyncio.Future[str] = loop.create_future()
    video: asyncio.Future = loop.create_future()

    @callback
    def message(msg) -> None:
        if answer.done():
            return
        if isinstance(msg, WebRTCAnswer):
            answer.set_result(msg.answer)
        elif isinstance(msg, WebRTCError):
            answer.set_exception(HomeAssistantError(msg.message))

    @pc.on("track")
    def track(item) -> None:
        if item.kind == "video" and not video.done():
            video.set_result(item)

    try:
        audio = pc.addTransceiver("audio", direction="recvonly")
        # Google takes no other sound codec
        audio.setCodecPreferences([c for c in rtc.RTCRtpReceiver.getCapabilities("audio").codecs
                                   if c.mimeType.lower() == "audio/opus"])
        pc.addTransceiver("video", direction="recvonly")
        pc.createDataChannel(config.data_channel or "data")
        await pc.setLocalDescription(await pc.createOffer())
        offered = True
        await entity.async_handle_async_webrtc_offer(pc.localDescription.sdp, session_id, message)
        await pc.setRemoteDescription(rtc.RTCSessionDescription(sdp=_tidy_answer(await answer), type="answer"))
        source = await video
        while True:
            frame = await source.recv()
            if not getattr(frame, "is_corrupt", False):
                return await hass.async_add_executor_job(_jpeg, frame)
    finally:
        if answer.done() and not answer.cancelled():
            answer.exception()  # read, so an unused error isn't reported as lost
        if offered:
            entity.close_webrtc_session(session_id)  # ends the stream at the camera's end too
        await pc.close()
