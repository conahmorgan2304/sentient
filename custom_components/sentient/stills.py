"""Cameras with no still pictures: take one from the live video, never the integration's stand-in image.

A WebRTC-only Nest camera answers every request for a picture with the placeholder.png bundled in Home
Assistant's Nest integration. The request succeeds, so without this check the AI is asked about a blank
picture and a changing scene looks unchanged. When the stand-in is what comes back, a frame of the live video
is used instead (live_frame.py); if there's none to be had, whoever asked says it couldn't look.
"""

from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .spots import Spots, SpotUnavailable

_LOGGER = logging.getLogger(__name__)
_CACHE = "sentient_stand_in_pictures"
LIVE_PICTURE = "media-source://camera/"


class NoStillPicture(SpotUnavailable):
    """The camera has live video only, and no picture could be taken from it."""

    def __init__(self) -> None:
        super().__init__(
            "That camera only gives live video, and I couldn't get a picture from it, so I couldn't check it.")


async def _stand_in(hass: HomeAssistant, camera: str) -> bytes | None:
    """The stand-in image bundled with this camera's integration, if it has one."""
    entry = er.async_get(hass).async_get(camera)
    if entry is None:
        return None
    cache = hass.data.setdefault(_CACHE, {})
    if entry.platform not in cache:
        from homeassistant.loader import async_get_integration

        try:
            path = (await async_get_integration(hass, entry.platform)).file_path / "placeholder.png"
            cache[entry.platform] = await hass.async_add_executor_job(
                lambda: path.read_bytes() if path.is_file() else None)
        except Exception as err:  # noqa: BLE001 - an integration that can't be read has no known stand-in
            _LOGGER.debug("No stand-in picture known for %s: %s", camera, err)
            return None
    return cache[entry.platform]


async def async_real_picture(hass: HomeAssistant, camera: str, content: bytes) -> bytes:
    """The picture as it came, or a frame of the live video if it's the integration's stand-in."""
    if not content or content != await _stand_in(hass, camera):
        return content
    from .live_frame import async_live_frame

    try:
        return await async_live_frame(hass, camera)
    except HomeAssistantError as err:
        raise NoStillPicture from err


async def async_live_picture(hass: HomeAssistant, camera: str) -> bytes | None:
    """A frame of the live video if this camera hands over a stand-in, or None: its own picture is fine.

    A camera whose integration has no stand-in isn't asked for a picture at all.
    """
    if await _stand_in(hass, camera) is None:
        return None
    from homeassistant.components.camera import async_get_image

    try:
        image = await async_get_image(hass, camera)
    except Exception as err:  # noqa: BLE001 - a failed picture is reported by whoever asked for it
        _LOGGER.debug("No picture from %s to check: %s", camera, err)
        return None
    picture = await async_real_picture(hass, camera, image.content)
    return None if picture is image.content else picture


async def async_attachment(hass: HomeAssistant, camera: str) -> dict[str, str]:
    """An AI-task attachment of the whole camera view: the live camera, or a saved frame of its live video."""
    if (picture := await async_live_picture(hass, camera)) is None:
        return {"media_content_id": f"{LIVE_PICTURE}{camera}", "media_content_type": "image/jpeg"}
    local = (hass.config.media_dirs or {}).get("local")
    if not local:
        _LOGGER.warning("Can't look through %s: Home Assistant has no local media folder for its picture", camera)
        raise NoStillPicture
    path = Path(local) / "sentient" / f"live_{camera.split('.', 1)[1]}_{uuid4().hex[:12]}.jpg"

    def write() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(picture)
        Spots._tidy(path)

    await hass.async_add_executor_job(write)
    return {"media_content_id": f"media-source://media_source/local/sentient/{path.name}", "media_content_type": "image/jpeg"}


async def async_real_attachments(hass: HomeAssistant, attachments: list[dict]) -> list[dict]:
    """The same, for every live camera attached to an AI job."""
    out = []
    for row in attachments:
        media = str(row.get("media_content_id") or "") if isinstance(row, dict) else ""
        out.append(await async_attachment(hass, media.removeprefix(LIVE_PICTURE)) if media.startswith(LIVE_PICTURE) else row)
    return out
