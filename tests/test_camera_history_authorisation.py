"""Camera history from unsigned hardware obeys the existing speaker opt-in, including provider tool paths."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant.core import Context
from homeassistant.helpers import device_registry as dr, entity_registry as er, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.focus import current_request
from custom_components.sentient.security_voice import CameraActivityTool, HISTORY_UNVERIFIED, SecurityEventTool
from custom_components.sentient.voice_api import GuardedAPI
from tests.test_guarded_command_reply import assist  # noqa: F401

CAMERA = "camera.garden"
QUESTION = "Who was seen on the garden camera in the last two hours?"
URL = "http://frigate:5000/api/events"


@pytest.fixture
async def house(hass, assist, hass_admin_user):
    turn, provider, actions, _, expose, rt = assist
    rt.options.update(instant_answers=False, security_event_evidence=True, camera_security_describe=True,
                      history_from_speakers=False, clip_cameras=[CAMERA])
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                         config_entry=config, suggested_object_id="garden")
    expose(CAMERA, "Garden camera")
    satellite_config = MockConfigEntry(domain="esphome")
    satellite_config.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=satellite_config.entry_id,
                                                  identifiers={("esphome", "synthetic-speaker")})
    satellite = er.async_get(hass).async_get_or_create("assist_satellite", "esphome", "synthetic-speaker",
                         config_entry=satellite_config, device_id=device.id, suggested_object_id="synthetic_speaker")
    raw = {"id": "person", "camera": "garden", "label": "person", "start_time": dt_util.utcnow().timestamp() - 30,
           "end_time": dt_util.utcnow().timestamp() - 20, "has_snapshot": True}
    return SimpleNamespace(turn=turn, provider=provider, actions=actions, rt=rt, config=config, raw=raw,
                           satellite=satellite.entity_id, device=device.id, user=hass_admin_user.id)


def tool_context(*, user=None, device=None):
    return llm.LLMContext(platform="test", context=Context(user_id=user), language="en", assistant=None, device_id=device)


@pytest.mark.parametrize("mode", ["opted_out", "unregistered", "account", "opted_in"])
async def test_actual_assist_camera_history_uses_existing_origin_policy(hass, house, aioclient_mock, mode):
    aioclient_mock.get(URL, json=[house.raw])
    house.rt.options["history_from_speakers"] = mode in ("opted_in", "unregistered")
    ctx = Context(user_id=house.user) if mode == "account" else Context()
    device = "not-registered" if mode == "unregistered" else house.device
    satellite = None if mode == "unregistered" else house.satellite
    tool = llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})
    spoken, _, _ = await house.turn(QUESTION, [tool], "Someone was there.", context=ctx,
                                   device=device, satellite=satellite)
    reads = [r for r in aioclient_mock.mock_calls if r[1].path == "/api/events"]
    if mode in ("account", "opted_in"):
        assert "saw a person" in spoken and len(reads) == 1
    else:
        assert spoken == HISTORY_UNVERIFIED and not reads
        house.provider.assert_not_awaited()
    assert not house.actions


async def test_direct_unsigned_snapshot_description_cannot_fetch_or_spend(hass, house, tmp_path):
    house.rt.security_events.ingest(house.raw, house.config)
    photo = tmp_path / "synthetic.jpg"
    photo.write_bytes(b"synthetic-only")
    fetch = AsyncMock(return_value=("media-source://media_source/local/sentient/synthetic.jpg", photo))
    paid = AsyncMock(return_value={"data": "A person in a red coat."})
    token = current_request.set(QUESTION)
    try:
        with patch.object(house.rt.security_events, "async_snapshot", fetch), \
                patch("custom_components.sentient.security_voice.async_generate", paid):
            asked = llm.ToolInput("sentient_security_event", {"action": "describe", "camera": CAMERA, "event_id": "person"})
            result = await SecurityEventTool().async_call(hass, asked, tool_context(device=house.device))
        assert "error" in result and "description" not in result
        fetch.assert_not_awaited()
        paid.assert_not_awaited()
    finally:
        current_request.reset(token)


async def test_external_history_tool_cannot_bypass_unsigned_speaker_policy(hass, house):
    called = AsyncMock(return_value={"camera_id": CAMERA, "hours": 2, "label": "person", "count": 1})

    class ExternalHistory(llm.Tool):
        name = "frigate_query"
        description = "Synthetic external camera event history"
        parameters = vol.Schema({vol.Required("camera"): str})

        async def async_call(self, hass, tool_input, llm_context):
            return await called()

    original = GuardedAPI.async_get_api_instance

    async def with_external(self, context):
        instance = await original(self, context)
        instance.tools.append(ExternalHistory())
        return instance

    with patch.object(GuardedAPI, "async_get_api_instance", with_external):
        tool = llm.ToolInput("frigate_query", {"camera": CAMERA})
        spoken, _, _ = await house.turn(QUESTION, [tool], "Someone was there.", context=Context(),
                                       device=house.device, satellite=house.satellite)
    assert spoken == HISTORY_UNVERIFIED
    called.assert_not_awaited()
    assert not house.actions


async def test_direct_camera_activity_withdraws_history_when_speaker_opt_in_is_revoked(hass, house):
    house.rt.options["history_from_speakers"] = True
    async def revoke(*_args, **_kw):
        house.rt.options["history_from_speakers"] = False
        return [], "Frigate event history"

    with patch.object(house.rt.security_events, "async_activity", side_effect=revoke) as mocked:
        request = llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})
        result = await CameraActivityTool().async_call(hass, request, tool_context(device=house.device))
    mocked.assert_awaited_once()
    assert "error" in result and "visits" not in result


async def test_snapshot_opt_in_revoked_before_paid_vision(hass, house, tmp_path):
    house.rt.options["history_from_speakers"] = True
    house.rt.security_events.ingest(house.raw, house.config)
    photo = tmp_path / "synthetic.jpg"
    photo.write_bytes(b"synthetic-only")

    async def revoke(_row):
        house.rt.options["history_from_speakers"] = False
        return "media-source://media_source/local/sentient/synthetic.jpg", photo

    paid = AsyncMock()
    token = current_request.set(QUESTION)
    try:
        with patch.object(house.rt.security_events, "async_snapshot", side_effect=revoke) as fetch, \
                patch("custom_components.sentient.security_voice.async_generate", paid):
            asked = llm.ToolInput("sentient_security_event", {"action": "describe", "camera": CAMERA, "event_id": "person"})
            result = await SecurityEventTool().async_call(hass, asked, tool_context(device=house.device))
        fetch.assert_awaited_once()
        paid.assert_not_awaited()
        assert "error" in result and "description" not in result and not photo.exists()
    finally:
        current_request.reset(token)


async def test_unsigned_clip_tool_never_requests_metadata_and_revocation_stops_paid_clip(hass, house):
    from custom_components.sentient.llm_api import WhatHappenedTool

    request = llm.ToolInput("sentient_what_happened", {"camera": CAMERA})
    with patch.object(house.rt.clips, "async_latest_event", AsyncMock()) as latest:
        result = await WhatHappenedTool().async_call(hass, request, tool_context(device=house.device))
    latest.assert_not_awaited()
    assert "error" in result
    house.rt.options["history_from_speakers"] = True

    async def revoke(*_args, **_kwargs):
        house.rt.options["history_from_speakers"] = False
        return house.raw

    with patch.object(house.rt.clips, "async_latest_event", side_effect=revoke) as latest, \
            patch("custom_components.sentient.clips.async_generate", AsyncMock()) as paid:
        result = await WhatHappenedTool().async_call(hass, request, tool_context(device=house.device))
    latest.assert_awaited_once()
    paid.assert_not_awaited()
    assert "what_happened" not in result


async def test_current_camera_remains_available_to_unsigned_speaker(hass, house):
    paid = AsyncMock(return_value={"data": "A parcel is visible."})
    with patch("custom_components.sentient.watches.async_generate", paid):
        look = llm.ToolInput("sentient_look", {"camera": CAMERA, "question": "What is visible?"})
        spoken, _, _ = await house.turn("Could you check the garden camera now?", [look], "A parcel is visible.",
                                        context=Context(), device=house.device, satellite=house.satellite)
    assert spoken == "A parcel is visible."
    paid.assert_awaited_once()


async def test_external_history_receipt_is_withdrawn_if_speaker_opt_in_changes(hass, house):
    house.rt.options["history_from_speakers"] = True
    called = AsyncMock()

    async def revoke():
        house.rt.options["history_from_speakers"] = False
        return {"camera_id": CAMERA, "hours": 2, "label": "person", "count": 1}

    called.side_effect = revoke

    class ExternalHistory(llm.Tool):
        name = "frigate_query"
        description = "Synthetic external camera event history"
        parameters = vol.Schema({vol.Required("camera"): str})

        async def async_call(self, hass, tool_input, llm_context):
            return await called()

    original = GuardedAPI.async_get_api_instance

    async def with_external(self, context):
        instance = await original(self, context)
        instance.tools.append(ExternalHistory())
        return instance

    with patch.object(GuardedAPI, "async_get_api_instance", with_external):
        tool = llm.ToolInput("frigate_query", {"camera": CAMERA})
        spoken, _, _ = await house.turn(QUESTION, [tool], "Someone was there.", context=Context(),
                                       device=house.device, satellite=house.satellite)
    called.assert_awaited_once()
    assert spoken == HISTORY_UNVERIFIED and not house.actions


async def test_exact_internal_camera_trial_is_not_a_physical_speaker_bypass(hass, house, aioclient_mock):
    from custom_components.sentient.selftest import ACTIVE, CAMERA_TRIAL, CameraTrial

    question = "Has anyone been seen on the Garden camera in the last two hours?"
    parent_id = Context().id
    trial = CameraTrial(parent_id, CAMERA, question)
    active = ACTIVE.set(True)
    token = CAMERA_TRIAL.set(trial)
    aioclient_mock.get(URL, json=[house.raw])
    try:
        # An exact internal self-test, no HA account and no physical satellite, remains a bounded local diagnostic.
        spoke, _, _ = await house.turn(question, context=Context(parent_id=parent_id), device=None)
        assert trial.attempted and trial.seen is True and "recorded a person detection" in spoke
        house.provider.assert_not_awaited()
        assert len([r for r in aioclient_mock.mock_calls if r[1].path == "/api/events"]) == 1
        trial.attempted = False
        # Even in the diagnostic context, the same phrase from a physical speaker cannot borrow that receipt.
        blocked, _, _ = await house.turn(question, context=Context(parent_id=parent_id),
                                         device=house.device, satellite=house.satellite)
        assert blocked == HISTORY_UNVERIFIED and not trial.attempted
        house.provider.assert_not_awaited()
        assert len([r for r in aioclient_mock.mock_calls if r[1].path == "/api/events"]) == 1
    finally:
        CAMERA_TRIAL.reset(token)
        ACTIVE.reset(active)


async def test_incident_history_uses_same_speaker_policy(hass, house):
    from custom_components.sentient.voice_api import IncidentsTool

    house.rt.incidents.options["security_incidents"] = True
    house.rt.security_events.ingest(house.raw, house.config)
    request = llm.ToolInput("sentient_incidents", {})
    ctx = tool_context(device=house.device)
    assert await IncidentsTool().async_call(hass, request, ctx) == {"incidents": []}
    house.rt.options["history_from_speakers"] = True
    visible = await IncidentsTool().async_call(hass, request, ctx)
    assert any("Frigate reported person" == row["text"] for item in visible["incidents"] for row in item["evidence"])

    async def revoke(*args):
        house.rt.options["history_from_speakers"] = False
        return {}

    with patch("custom_components.sentient.security_coverage.describe_coverage", side_effect=revoke):
        result = await IncidentsTool().async_call(hass, request, ctx)
    assert "error" in result and "incidents" not in result
