"""Cameras with no still pictures (issue #515): a Nest WebRTC camera hands over its integration's stand-in image."""

from pathlib import Path
from unittest.mock import patch

from homeassistant import components
from homeassistant.components.camera import Image as CameraImage
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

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


async def test_a_stand_in_picture_never_reaches_the_ai(hass: HomeAssistant, tmp_path) -> None:
    rt, calls = await _setup(hass, tmp_path)
    with patch(GRAB, return_value=STAND_IN):
        for spot in ("drive", None):
            with pytest.raises(SpotUnavailable, match="only gives Home Assistant live video"):
                await rt.watches.async_look("camera.front", "Is a car there?" if spot is None else "Is it empty?", spot)
        with pytest.raises(HomeAssistantError, match="only gives Home Assistant live video"):
            await rt.spots.async_learn("camera.front", "the gate")
        # any other job that attaches the live camera itself
        with pytest.raises(HomeAssistantError, match="only gives Home Assistant live video"):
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
            assert (await ws.receive_json())["result"] == {"usable": usable}
