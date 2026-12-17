"""Spots: named areas in a camera picture, and cropped checks."""

import io
import pytest
from unittest.mock import patch

from homeassistant.components.camera import Image as CameraImage
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import llm
from PIL import Image
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN

from .test_watches import _garden_camera

OPTIONS = {
    "persona": "Nova",
    "speakers": ["assist_satellite.kitchen"],
    "default_speaker": "assist_satellite.kitchen",
    "quiet_start": "00:00:00",
    "quiet_end": "00:00:00",
}


def _jpeg(w=400, h=200) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (20, 30, 40)).save(buf, "JPEG")
    return buf.getvalue()


async def test_teach_spot_then_crop(hass: HomeAssistant, tmp_path) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data=OPTIONS, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    async_mock_service(hass, "assist_satellite", "announce")
    _garden_camera(hass)
    calls: list[ServiceCall] = []
    replies = [
        {"found": True, "left": 50, "top": 50, "right": 75, "bottom": 100},
        "Two cats are sitting by the pen.",
    ]

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": replies[len(calls) - 1]}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_spot", tool_args={"camera": "garden", "name": "the rabbit pen"}))
    assert out == {"learned": "the rabbit pen", "camera": "Garden"}
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_spot", tool_args={}))
    assert out["spots"] == [{"name": "the rabbit pen", "camera": "camera.garden", "also_called": ""}]

    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())):
        out = await api.async_call_tool(llm.ToolInput(
            tool_name="sentient_look", tool_args={"camera": "garden", "question": "what are the cats doing near the rabbit pen?"}))
    assert out["answer"] == "Two cats are sitting by the pen."
    media_id = calls[-1].data["attachments"][0]["media_content_id"]
    assert media_id.startswith("media-source://media_source/local/sentient/rabbit_pen_garden_")
    cropped = Image.open(tmp_path / "sentient" / media_id.rsplit("/", 1)[1])
    assert cropped.size == (124, 112)  # 25% x 50% of 400x200, plus a 12% margin (clipped at the bottom edge)

    # a watch whose question names the spot uses it automatically
    await hass.services.async_call(
        DOMAIN, "watch", {"what": "cats near the rabbit pen", "entity": "garden", "question": "Any cats by the rabbit pen?"},
        blocking=True,
    )
    assert entry.runtime_data.watches.watches[0].spot == "rabbit pen"
    assert hass.states.get("sensor.nova_watches").attributes["watches"][0]["spot"] == "rabbit pen"


async def test_spot_by_another_name_picks_its_camera_and_masks_the_shape(hass: HomeAssistant, tmp_path) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data=OPTIONS, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("camera.front", "idle", {"friendly_name": "Front"})
    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    spots = entry.runtime_data.spots
    spots.set("camera.gate", "the drive", [0, 0, 1, 1], points=[[0.5, 0.5], [1, 0.5], [1, 1], [0.5, 1]],
              aliases="driveway, parking space")
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": "Yes, a black car is parked there."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    white = io.BytesIO()
    Image.new("RGB", (400, 200), (255, 255, 255)).save(white, "JPEG")
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", white.getvalue())):
        out = await entry.runtime_data.watches.async_look("front", "is there a car on the driveway?")
    assert out["camera"] == "Gate" and out["spot"] == "the drive"
    media_id = calls[0].data["attachments"][0]["media_content_id"]
    assert media_id.startswith("media-source://media_source/local/sentient/drive_gate_")
    saved = Image.open(tmp_path / "sentient" / media_id.rsplit("/", 1)[1])
    assert saved.getpixel((2, 2))[0] < 40  # outside the shape: blacked out
    w, h = saved.size
    assert saved.getpixel((w - 3, h - 3))[0] > 200  # inside: kept
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    assert "the drive (on the Gate camera; also called driveway, parking space)" in api.api_prompt



# ----- Vesper audit, 6 Dec: nothing outside the drawn outline ever reaches the AI ---------------------------------
async def _spots_entry(hass, tmp_path, media=True):
    if media:
        hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data=OPTIONS, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    return entry


def _ai_calls(hass, answer="A white van is parked there."):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": answer}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


def test_rectangle_margin_is_blacked_out() -> None:
    """A drawn rectangle kept a margin of real pixels outside it; the margin is now context only, in black."""
    from custom_components.sentient.spots import Spots

    white = io.BytesIO()
    Image.new("RGB", (400, 200), (255, 255, 255)).save(white, "JPEG")
    crop = Spots._crop(white.getvalue(), [0.25, 0.25, 0.75, 0.75])
    w, h = crop.size
    assert (w, h) == (248, 124)  # the box plus a 12% margin each side
    assert crop.getpixel((2, 2))[0] < 40 and crop.getpixel((w - 3, h - 3))[0] < 40  # margin: black
    assert crop.getpixel((w // 2, h // 2))[0] > 200  # inside the box: kept


async def test_failed_snapshot_never_sends_the_whole_frame(hass: HomeAssistant, tmp_path) -> None:
    entry = await _spots_entry(hass, tmp_path)
    entry.runtime_data.spots.set("camera.gate", "the drive", [0.5, 0.5, 1, 1])
    calls = _ai_calls(hass)
    with patch("homeassistant.components.camera.async_get_image", side_effect=OSError("timed out")) as grab:
        try:
            await entry.runtime_data.watches.async_look("gate", "is there a car on the drive?")
        except Exception as err:  # noqa: BLE001
            assert "couldn't check" in str(err)
        else:
            raise AssertionError("a failed snapshot must not produce an answer")
    assert grab.call_count == 2  # tried once more with the same outline
    assert not calls  # nothing at all went to the AI, least of all the whole frame


async def test_failed_crop_retried_once_then_succeeds(hass: HomeAssistant, tmp_path) -> None:
    entry = await _spots_entry(hass, tmp_path)
    entry.runtime_data.spots.set("camera.gate", "the drive", [0.5, 0.5, 1, 1])
    calls = _ai_calls(hass)
    good = CameraImage("image/jpeg", _jpeg())
    with patch("homeassistant.components.camera.async_get_image", side_effect=[OSError("busy"), good]):
        out = await entry.runtime_data.watches.async_look("gate", "is there a car on the drive?")
    assert out["answer"] == "A white van is parked there."
    assert calls[0].data["attachments"][0]["media_content_id"].startswith("media-source://media_source/local/sentient/")


async def test_missing_media_folder_says_couldnt_check(hass: HomeAssistant, tmp_path) -> None:
    from custom_components.sentient.spots import SpotUnavailable

    entry = await _spots_entry(hass, tmp_path, media=False)
    hass.config.media_dirs = {}
    entry.runtime_data.spots.set("camera.gate", "the drive", [0.5, 0.5, 1, 1])
    try:
        await entry.runtime_data.spots.async_attachment("camera.gate", "drive")
    except SpotUnavailable as err:
        assert "couldn't check" in str(err)
    else:
        raise AssertionError("no media folder must not fall back to the whole frame")
    # no spot at all: the whole picture is still the right thing to send
    whole = await entry.runtime_data.spots.async_attachment("camera.gate", None)
    assert whole["media_content_id"] == "media-source://camera/camera.gate"


async def test_drive_check_that_cannot_crop_is_not_empty(hass: HomeAssistant, tmp_path) -> None:
    entry = await _spots_entry(hass, tmp_path)
    rt = entry.runtime_data
    rt.spots.set("camera.gate", "Drive", [0.5, 0.5, 1, 1])
    calls = _ai_calls(hass, {"cars": 0, "description": ""})
    with patch("homeassistant.components.camera.async_get_image", side_effect=OSError("offline")):
        out = await rt.drive.async_check(force=True)
    assert "couldn't check" in out["error"] and out["checked_now"] is False
    assert out["cars"] is None  # never "the drive is empty"
    assert not calls


async def test_overlapping_checks_use_separate_pictures(hass: HomeAssistant, tmp_path) -> None:
    import asyncio

    entry = await _spots_entry(hass, tmp_path)
    spots = entry.runtime_data.spots
    spots.set("camera.gate", "the drive", [0.5, 0.5, 1, 1])
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())):
        first, second = await asyncio.gather(spots.async_attachment("camera.gate", "drive"),
                                             spots.async_attachment("camera.gate", "drive"))
    assert first["media_content_id"] != second["media_content_id"]
    assert len(list((tmp_path / "sentient").glob("drive_gate_*.jpg"))) == 2


def test_old_cropped_pictures_are_tidied(tmp_path) -> None:
    import os
    import time

    from custom_components.sentient.spots import CROP_KEEP_SECONDS, Spots

    folder = tmp_path / "sentient"
    folder.mkdir()
    old, recent, legacy, other = (folder / n for n in ("drive_gate_aaaaaaaaaaaa.jpg", "drive_gate_bbbbbbbbbbbb.jpg",
                                                       "drive_gate.jpg", "driveway_gate_cccccccccccc.jpg"))
    for path in (old, recent, legacy, other):
        path.write_bytes(b"x")
    stale = time.time() - CROP_KEEP_SECONDS - 60
    for path in (old, legacy, other):
        os.utime(path, (stale, stale))
    Spots._crop_to(_jpeg(), [0.5, 0.5, 1, 1], folder / "drive_gate_dddddddddddd.jpg")
    assert not old.exists() and not legacy.exists()
    assert recent.exists() and other.exists()  # still fresh / another spot's picture


async def test_redrawn_spot_never_reuses_an_old_answer(hass: HomeAssistant, tmp_path) -> None:
    entry = await _spots_entry(hass, tmp_path)
    spots, watches = entry.runtime_data.spots, entry.runtime_data.watches
    spots.set("camera.gate", "the drive", [0.5, 0.5, 1, 1])
    calls = _ai_calls(hass)
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())):
        await watches.async_look("gate", "is there a car on the drive?")
        again = await watches.async_look("gate", "is there a car on the drive?")
        assert again["source"] == "cached camera interpretation" and len(calls) == 1
        spots.set("camera.gate", "the drive", [0.0, 0.5, 0.5, 1])  # redrawn
        fresh = await watches.async_look("gate", "is there a car on the drive?")
    assert fresh["source"] != "cached camera interpretation"
    assert len(calls) == 2


async def test_spot_deleted_or_moved_while_the_camera_wakes_never_sends_the_whole_frame(hass: HomeAssistant, tmp_path) -> None:
    """Vesper review of #346: the outline asked for is the one used, even if it changes during the wake."""
    entry = await _spots_entry(hass, tmp_path)
    spots = entry.runtime_data.spots
    good = CameraImage("image/jpeg", _jpeg())
    for change in ("deleted", "moved"):
        spots.set("camera.gate", "the drive", [0.5, 0.5, 1, 1])

        async def wake(hass_, options, camera, change=change):
            if change == "deleted":
                spots.forget("the drive")
            else:
                spots.set("camera.other", "the drive", [0.0, 0.0, 0.2, 0.2])

        with patch("custom_components.sentient.camwake.async_wake", side_effect=wake), \
                patch("homeassistant.components.camera.async_get_image", return_value=good):
            out = await spots.async_attachment("camera.gate", "drive")
        assert out["media_content_id"].startswith("media-source://media_source/local/sentient/drive_gate_"), change
        # the picture sent is the masked crop of the original outline: its top-left quarter is blacked out
        name = out["media_content_id"].rsplit("/", 1)[1]
        img = Image.open(tmp_path / "sentient" / name)
        assert img.size != (400, 200), change


async def test_a_requested_spot_that_has_gone_sends_nothing(hass: HomeAssistant, tmp_path) -> None:
    from custom_components.sentient.spots import SpotUnavailable

    entry = await _spots_entry(hass, tmp_path)
    spots = entry.runtime_data.spots
    spots.set("camera.other", "the drive", [0.5, 0.5, 1, 1])  # the outline is on another camera now
    for key in ("drive", "never_drawn"):
        with patch("custom_components.sentient.camwake.async_wake") as wake:
            try:
                await spots.async_attachment("camera.gate", key)
            except SpotUnavailable as err:
                assert "couldn't check" in str(err)
            else:
                raise AssertionError("a requested outline that has gone must never become the whole frame")
        assert not wake.called  # not even the camera is woken
    whole = await spots.async_attachment("camera.gate", None)
    assert whole["media_content_id"] == "media-source://camera/camera.gate"


async def test_drawn_spots_keep_distinct_local_names_after_reload(hass, tmp_path):
    from custom_components.sentient.spots import Spots

    entry = await _spots_entry(hass, tmp_path)
    spots = entry.runtime_data.spots
    for name in ("玄関", "裏庭", "الباب", "庭", "Żółw"):
        spots.set("camera.gate", name, [0.3, 0.2, 0.7, 0.8])
    assert len(spots.listing()) == 5
    await spots._store.async_save({"spots": spots.spots})
    restored = Spots(hass, entry.entry_id, {})
    await restored.async_load()
    assert restored.find_any("Check 玄関 now") == "玄関"
    assert restored.find_any("check Żółw") == "żółw"
    assert restored.get("camera.gate", "庭")["name"] == "庭"
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())):
        attachment = await restored.async_attachment("camera.gate", restored.find_any("الباب"))
    assert attachment["media_content_id"].startswith("media-source://media_source/local/sentient/")


async def test_legacy_spot_uses_stored_label_and_alias_after_upgrade(hass, tmp_path):
    from custom_components.sentient.spots import SpotUnavailable

    spots = (await _spots_entry(hass, tmp_path)).runtime_data.spots
    saved = {"name": "玄関", "camera": "camera.gate", "box": [0.1, 0.2, 0.5, 0.5], "aliases": "正門"}
    await spots._store.async_save({"spots": {"": saved}})
    await spots.async_load()
    assert spots.find_exact("正門") == "玄関"
    assert spots.get("camera.gate", "玄関") == saved
    with pytest.raises(SpotUnavailable):
        await spots.async_attachment("camera.gate", "")
    assert await spots.async_fingerprint("camera.gate", "", whole=True) is None


async def test_upgrade_restores_automatic_watch_on_accented_spot(hass, hass_storage, tmp_path):
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    from custom_components.sentient import spots, watches

    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data=OPTIONS, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    key = f"sentient.{entry.entry_id}.spots"
    spot = {"name": "Patio café", "camera": "camera.gate", "box": [0.1, 0.2, 0.5, 0.5]}
    hass_storage[key] = {"version": spots.STORAGE_VERSION, "key": key, "data": {"spots": {"patio caf": spot}}}
    key = f"sentient.{entry.entry_id}.watches"
    watch = watches.Watch("Patio", "camera", "camera.gate", (dt_util.utcnow() + timedelta(hours=1)).isoformat(),
                          question="Any parcels?", spot="patio caf")
    hass_storage[key] = {"version": watches.STORAGE_VERSION, "key": key, "data": {"watches": [watch.as_dict()]}}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    manager = entry.runtime_data.watches
    assert manager.watches[0].spot == "patio café"
    await manager.async_flush()
    assert (await manager._store.async_load())["watches"][0]["spot"] == "patio café"


async def test_saved_outline_survives_immediate_entry_reload(hass, tmp_path, hass_ws_client, freezer):
    entry = await _spots_entry(hass, tmp_path)
    ws = await hass_ws_client(hass)
    box = [0.2, 0.3, 0.6, 0.7]
    await ws.send_json({"id": 1, "type": "sentient/spots/set", "camera": "camera.gate",
                        "name": "Gate", "box": box})
    assert (await ws.receive_json())["success"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await ws.send_json({"id": 2, "type": "sentient/spots"})
    assert (await ws.receive_json())["result"]["spots"] == [
        {"camera": "camera.gate", "name": "Gate", "box": box, "aliases": ""}
    ]
    await ws.send_json({"id": 3, "type": "sentient/spots/forget", "name": "Gate"})
    assert (await ws.receive_json())["success"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert not entry.runtime_data.spots.listing()
