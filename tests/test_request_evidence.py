"""Exercise the existing camera/speech entry points and the voice evidence follow-up."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.components.camera import Image as CameraImage
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import SupportsResponse
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service
import pytest

from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.llm_api import AnnounceTool
from custom_components.sentient.request_evidence import (
    CROP_CACHED, CROP_FAILED, CROP_FRESH, NOT_AVAILABLE, SPEECH_ACCEPTED, SPEECH_UNCONFIRMED, SPEECH_VERIFIED,
)
from tests.test_phase3 import _setup
from tests.test_spots import _jpeg
from tests.test_voice_grounding import spoken
from tests.test_voice_sessions_control import request, response

CAMERA = "camera.gate"
SPEAKER = "assist_satellite.kitchen"


async def _house(hass):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, conversation_sessions=True, specific_clarification=True, voice_agent="conversation.primary",
                         speakers=[SPEAKER], default_speaker=SPEAKER, quiet_start="00:00:00", quiet_end="00:00:00")
    agent = BackedUpAgent(entry)
    agent.hass = hass
    return agent, entry.runtime_data


async def test_exact_drive_request_and_followup_use_no_additional_ai(hass, tmp_path, freezer):
    hass.config.media_dirs = {"local": str(tmp_path)}
    agent, rt = await _house(hass)
    hass.states.async_set(CAMERA, "idle", {"friendly_name": "Drive"})
    async_expose_entity(hass, "conversation", CAMERA, True)
    rt.spots.set(CAMERA, "The drive", [0.2, 0.2, 0.8, 0.8], aliases="driveway")
    calls = []

    async def generate(call):
        calls.append(call)
        return {"conversation_id": "synthetic", "data": "A white van is visible."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())), \
            patch.object(agent, "_converse", AsyncMock()) as provider:
        assert spoken(await agent.async_process(request("Check the drive"))) == "A white van is visible."
        assert spoken(await agent.async_process(request("How do you know?"))) == CROP_FRESH
        assert spoken(await agent.async_process(request("How did you check the drive?", device="different"))) == NOT_AVAILABLE
        async_expose_entity(hass, "conversation", CAMERA, False)
        assert spoken(await agent.async_process(request("How did you check the drive?"))) == NOT_AVAILABLE
        async_expose_entity(hass, "conversation", CAMERA, True)
        freezer.tick(timedelta(seconds=rt.sessions.seconds + 1))
        assert spoken(await agent.async_process(request("How did you check the drive?"))) == NOT_AVAILABLE
        provider.assert_not_awaited()
    assert len(calls) == 1
    assert "local/sentient/drive_gate_" in calls[0].data["attachments"][0]["media_content_id"]
    proof, = rt.timeline.since(1, ["drive_check"])
    assert proof["evidence_detail"] == CROP_FRESH
    assert "drive_gate_" not in str(proof) and "van" not in str(proof)


async def test_drive_timeline_distinguishes_fresh_cache_and_failed_crop(hass, tmp_path):
    hass.config.media_dirs = {"local": str(tmp_path)}
    _, rt = await _house(hass)
    hass.states.async_set(CAMERA, "idle")
    rt.spots.set(CAMERA, "The drive", [0.2, 0.2, 0.8, 0.8])
    generate = AsyncMock(return_value={"data": "No cars are visible."})
    with patch("custom_components.sentient.watches.async_generate", generate):
        with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())):
            await rt.watches.async_look(CAMERA, "What is visible?", "The drive")
            await rt.watches.async_look(CAMERA, "What is visible?", "The drive")
        with patch("homeassistant.components.camera.async_get_image", side_effect=OSError("timed out")):
            from custom_components.sentient.spots import SpotUnavailable
            with pytest.raises(SpotUnavailable):
                await rt.watches.async_look(CAMERA, "What is visible?", "The drive", fresh=True)
    assert generate.await_count == 1
    assert [r["evidence_detail"] for r in rt.timeline.since(1, ["drive_check"])] == [CROP_FAILED, CROP_CACHED, CROP_FRESH]


async def test_exact_drive_request_never_substitutes_a_camera_named_drive(hass):
    agent, _ = await _house(hass)
    hass.states.async_set(CAMERA, "idle", {"friendly_name": "Drive"})
    async_expose_entity(hass, "conversation", CAMERA, True)
    with patch.object(agent, "_converse", AsyncMock()) as provider, \
            patch("custom_components.sentient.watches.async_generate", AsyncMock()) as generate:
        assert spoken(await agent.async_process(request("Check the drive"))) == CROP_FAILED
    generate.assert_not_awaited()
    provider.assert_not_awaited()


async def test_announcement_receipt_is_not_playback_and_followup_is_local(hass):
    agent, rt = await _house(hass)
    hass.states.async_set(SPEAKER, "idle", {"friendly_name": "Kitchen speaker"})
    announce = async_mock_service(hass, "assist_satellite", "announce")

    async def provider(turn):
        ctx = llm.LLMContext(platform="test", context=turn.context, language="en",
                             assistant="conversation", device_id=turn.device_id)
        result = await AnnounceTool().async_call(hass, llm.ToolInput("sentient_announce", {
            "message": "This is a synthetic announcement.", "speaker": SPEAKER}), ctx)
        assert result["deliveries"][0]["playback"] == "unverified"
        return response("Sent to the speaker.")

    with patch.object(agent, "_async_process_legacy", side_effect=provider) as model:
        assert "Sent to the speaker." in spoken(await agent.async_process(request("Announce this in the kitchen.")))
        assert spoken(await agent.async_process(request("How do you know?"))) == SPEECH_ACCEPTED
        rt.speech._privacy_generation += 1
        assert spoken(await agent.async_process(request("Can you verify that announcement?"))) == NOT_AVAILABLE
    assert model.await_count == 1 and len(announce) == 1
    await hass.async_block_till_done()
    proof, = rt.timeline.since(1, ["said"])
    assert proof["evidence_detail"] == SPEECH_ACCEPTED


@pytest.mark.parametrize(("status", "playback", "proof"), [
    ("accepted", "verified", SPEECH_VERIFIED),
    ("accepted", "unverified", SPEECH_ACCEPTED),
    ("timed_out", "unverified", SPEECH_UNCONFIRMED),
])
def test_delivery_needs_an_explicit_playback_receipt(status, playback, proof):
    from custom_components.sentient.request_evidence import speech_evidence
    assert speech_evidence({"deliveries": [{"status": status, "playback": playback}]}) == proof


async def test_explicit_spot_without_a_spots_manager_never_sends_a_frame(hass):
    _, rt = await _house(hass)
    hass.states.async_set(CAMERA, "idle")
    rt.watches.spots = None
    from custom_components.sentient.spots import SpotUnavailable
    with patch("custom_components.sentient.watches.async_generate", AsyncMock()) as generate, \
            pytest.raises(SpotUnavailable):
        await rt.watches.async_look(CAMERA, "What is visible?", "The drive")
    generate.assert_not_awaited()
    assert rt.timeline.since(1, ["drive_check"])[0]["evidence_detail"] == CROP_FAILED


async def test_provider_cannot_turn_an_exact_drive_request_into_a_full_camera_look(hass):
    _, rt = await _house(hass)
    hass.states.async_set(CAMERA, "idle")
    async_expose_entity(hass, "conversation", CAMERA, True)
    assert not rt.drive.spot()
    from custom_components.sentient.focus import current_request
    from custom_components.sentient.llm_api import LookTool
    ctx = llm.LLMContext(platform="test", context=request("Check the drive").context, language="en",
                         assistant="conversation", device_id="kitchen")
    token = current_request.set("Check the drive")
    try:
        with patch("custom_components.sentient.watches.async_generate", AsyncMock()) as generate:
            out = await LookTool().async_call(hass, llm.ToolInput("sentient_look", {
                "camera": CAMERA, "question": "What's visible on this camera?"}), ctx)
        assert "couldn't check" in out["error"]
        generate.assert_not_awaited()
    finally:
        current_request.reset(token)
    assert rt.timeline.since(1, ["drive_check"])[0]["evidence_detail"] == CROP_FAILED


async def test_exact_drive_provider_lookup_requires_camera_exposure(hass):
    _, rt = await _house(hass)
    hass.states.async_set(CAMERA, "idle")
    rt.spots.set(CAMERA, "The drive", [0.2, 0.2, 0.8, 0.8])
    async_expose_entity(hass, "conversation", CAMERA, False)
    from custom_components.sentient.focus import current_request
    from custom_components.sentient.llm_api import LookTool
    ctx = llm.LLMContext(platform="test", context=request("Check the drive").context, language="en",
                         assistant="conversation", device_id="kitchen")
    token = current_request.set("Check the drive")
    try:
        with patch("custom_components.sentient.watches.async_generate", AsyncMock()) as generate:
            out = await LookTool().async_call(hass, llm.ToolInput("sentient_look", {
                "camera": CAMERA, "question": "What's visible on this camera?"}), ctx)
        assert "not available" in out["error"]
        generate.assert_not_awaited()
    finally:
        current_request.reset(token)
    assert not rt.timeline.since(1, ["drive_check"])
