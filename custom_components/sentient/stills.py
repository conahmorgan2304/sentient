"""Cameras with no still pictures: never treat an integration's stand-in image as what the camera sees.

A WebRTC-only Nest camera answers every request for a picture with the placeholder.png bundled in Home
Assistant's Nest integration. The request succeeds, so without this check the AI is asked about a blank
picture and a changing scene looks unchanged.
"""

from __future__ import annotations

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .spots import SpotUnavailable

_LOGGER = logging.getLogger(__name__)
_CACHE = "sentient_stand_in_pictures"
LIVE_PICTURE = "media-source://camera/"


class NoStillPicture(SpotUnavailable):
    """The camera has live video only, so there is nothing to look at."""

    def __init__(self) -> None:
        super().__init__(
            "That camera only gives Home Assistant live video, not still pictures, so I couldn't check it.")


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


async def async_is_stand_in(hass: HomeAssistant, camera: str, content: bytes) -> bool:
    """Whether this picture is the integration's stand-in rather than the camera's view."""
    return bool(content) and content == await _stand_in(hass, camera)


async def async_require_still(hass: HomeAssistant, camera: str) -> None:
    """Raise NoStillPicture if the camera hands over a stand-in; a camera that can't have one isn't fetched."""
    if await _stand_in(hass, camera) is None:
        return
    from homeassistant.components.camera import async_get_image

    try:
        image = await async_get_image(hass, camera)
    except Exception as err:  # noqa: BLE001 - a failed picture is reported by whoever asked for it
        _LOGGER.debug("No picture from %s to check: %s", camera, err)
        return
    if await async_is_stand_in(hass, camera, image.content):
        raise NoStillPicture


async def async_check_attachments(hass: HomeAssistant, attachments: list[dict] | None) -> None:
    """The same, for every live camera attached to an AI job."""
    for row in attachments or []:
        media = str(row.get("media_content_id") or "") if isinstance(row, dict) else ""
        if media.startswith(LIVE_PICTURE):
            await async_require_still(hass, media.removeprefix(LIVE_PICTURE))
