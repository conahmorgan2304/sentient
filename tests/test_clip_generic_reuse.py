"""A generic event-clip question needn't pay for the same completed look twice."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.llm_api import WhatHappenedTool
from tests.test_phase3 import _setup
from tests.test_security_events import context, event


@pytest.mark.parametrize("change", ["none", "case", "custom", "identity", "long", "ongoing", "preview",
                                    "invalid_schema", "backup", "language_during", "provider", "language", "guest", "privacy", "expiry",
                                    "other_event", "source", "coverage", "disabled", "denied", "denied_after"])
async def test_explicit_generic_clip_question_reuses_only_complete_compatible_evidence(hass, freezer, change, hass_admin_user):
    entry = await _setup(hass, ai_task_entity="ai_task.main", share_clip_analysis=True, clip_watch=True,
                         clip_cameras=["camera.garden"], event_clips=True, security_event_evidence=True,
                         security_conversation_context=True, clip_whose=change == "identity")
    rt = entry.runtime_data
    source = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    source.add_to_hass(hass)
    hass.states.async_set("camera.garden", "idle")
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.other", "idle")
    if change == "backup":
        rt.options["backup_ai_task"] = "ai_task.other"
    raw = event(start_time=dt_util.utcnow().timestamp() - 60) if change == "long" else event()
    rt.security_events.ingest(raw, source)
    review = {**raw, "id": "review", "severity": "alert", "data": {"detections": [raw["id"]]}}
    if change == "preview":
        rt.clipwatch.hevc.add("garden")
    async def video_fetch(*_args):
        if change == "language_during":
            hass.config.language = "fr"  # different from the initial cache key
            rt.options["speak_house_language"] = True
        return "media-source://clip.mp4"

    response = {"summary": "A person left a parcel", "kind": "delivery", "worth": True}
    if change == "invalid_schema":
        response.pop("worth")

    async def service(data):
        if data["task_name"] == "Sentient: clip watch":
            if change == "backup" and data.get("entity_id") == "ai_task.main":
                raise RuntimeError("primary failed")
            return {"data": dict(response)}
        return {"data": "A fresh clip answer"}

    permission = (AsyncMock(side_effect=[True, True, True, False]) if change == "denied_after"
                  else AsyncMock(return_value=change != "denied"))
    with patch.object(rt.clipwatch, "_video", AsyncMock(side_effect=video_fetch)) as video, \
            patch.object(rt.clipwatch, "_download", AsyncMock(return_value=None)), \
            patch.object(rt.clipwatch, "_faces", AsyncMock(return_value={})), \
            patch.object(rt.clips, "async_save_clip", AsyncMock(return_value="media-source://full.mp4")) as fetch, \
            patch.object(rt.ai, "_async_service", AsyncMock(side_effect=service)) as model, \
            patch("custom_components.sentient.security_voice.allowed", permission):
        assert "recorded" in await rt.clipwatch.async_watch(review)
        initial_calls = 2 if change == "backup" else 1
        assert model.await_count == initial_calls
        question = "what happened?"
        if change == "case":
            question = " What happened "
        if change == "custom":
            question = "What happened after the person opened the door?"
        if change == "provider":
            rt.options["smart_ai_task"] = "ai_task.other"
        if change == "language_during":
            hass.config.language = "en"
            rt.options["speak_house_language"] = False
        if change == "language":
            hass.config.language = "fr"
            rt.options["speak_house_language"] = True
        if change == "guest":
            rt.speech.guest_mode = True
        if change == "privacy":
            rt.speech._privacy_generation += 1
        if change == "expiry":
            freezer.tick(timedelta(hours=7))
        if change == "disabled":
            rt.options["share_clip_analysis"] = False
        if change == "other_event":
            raw = {**raw, "id": "another.event"}
            rt.security_events.ingest(raw, source)
        if change == "coverage":
            raw = {**raw, "end_time": raw["end_time"] + 0.5}
            rt.security_events.ingest(raw, source)
        if change == "ongoing":
            raw = {**raw, "end_time": None}
        if change == "source":
            hass.config_entries.async_update_entry(source, data={"url": "http://replacement:5000"})
        # For the in-progress/new-source cases, exercise the latest-event
        # branch with its freshly fetched event metadata instead of the old
        # event index. Nothing from the former source may satisfy the request.
        if change in {"ongoing", "source"}:
            with patch.object(rt.clips, "async_latest_event", AsyncMock(return_value=raw)):
                result = await rt.clips.async_what_happened("camera.garden", question=question, force=True)
        else:
            tool = WhatHappenedTool()
            request = llm.ToolInput(tool_name=tool.name, tool_args={
                "camera": "garden", "event_id": raw["id"], "question": question})
            result = await tool.async_call(hass, request, context(hass_admin_user.id, device=None))
        if change in {"none", "case"}:
            assert result["what_happened"] == "A person left a parcel"
            assert result["source"] == "saved matching clip analysis"
            assert result["coverage_seconds"] == raw["end_time"] - raw["start_time"]
            assert model.await_count == 1 and rt.clip_analysis.hits == 1
            fetch.assert_not_awaited()
        elif change in {"denied", "denied_after", "guest"}:
            assert "error" in result and model.await_count == 1
            assert "what_happened" not in result
            assert rt.clip_analysis.hits == (1 if change == "denied_after" else 0)
            fetch.assert_not_awaited()
        else:
            assert result.get("what_happened") == "A fresh clip answer", result
            assert model.await_count == initial_calls + 1 and rt.clip_analysis.hits == 0
            fetch.assert_awaited_once()
        video.assert_awaited_once()


@pytest.mark.parametrize("change", ["none", "bytes", "preview", "provider", "language", "guest", "privacy",
                                    "scope", "expiry", "backup", "custom"])
async def test_cold_generic_clip_repeats_only_reuse_exact_original_bytes(hass, freezer, aioclient_mock, tmp_path, change):
    entry = await _setup(hass, ai_task_entity="ai_task.main", share_clip_analysis=True, event_clips=True,
                         security_event_evidence=True, clip_cameras=["camera.garden"])
    rt = entry.runtime_data
    source = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    source.add_to_hass(hass)
    hass.states.async_set("camera.garden", "idle")
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.other", "idle")
    hass.config.media_dirs = {"local": str(tmp_path)}
    raw = event()
    rt.security_events.ingest(raw, source)
    aioclient_mock.get("http://frigate:5000/api/events", json=[raw])
    clip_url = f"http://frigate:5000/api/events/{raw['id']}/clip.mp4"
    original = b"test original mp4 avc1 identical bytes"
    if change == "preview":
        original = b"hvc1 source"
        aioclient_mock.get(f"http://frigate:5000/api/garden/start/{int(raw['start_time'])}/end/{int(raw['end_time']) + 1}/preview.mp4",
                          content=b"avc1 preview")
    aioclient_mock.get(clip_url, content=original)
    if change == "backup":
        rt.options["backup_ai_task"] = "ai_task.other"
    attempts = 0

    async def model(data):
        nonlocal attempts
        attempts += 1
        if change == "backup" and attempts == 1:
            raise RuntimeError("primary failed")
        return {"data": "Someone walked past."}

    with patch.object(rt.ai, "_async_service", AsyncMock(side_effect=model)) as service:
        first = await rt.clips.async_what_happened("camera.garden", question="what happened?", force=True)
        assert first["what_happened"] == "Someone walked past."
        first_calls = 2 if change == "backup" else 1
        assert service.await_count == first_calls
        if change == "bytes":
            aioclient_mock.clear_requests()
            aioclient_mock.get("http://frigate:5000/api/events", json=[raw])
            aioclient_mock.get(clip_url, content=b"same event avc1 updated bytes")
        if change == "provider":
            rt.options["smart_ai_task"] = "ai_task.other"
        if change == "language":
            rt.options["speak_house_language"] = True
            hass.config.language = "fr"
        if change == "guest":
            rt.speech.guest_mode = True
        if change == "privacy":
            rt.speech._privacy_generation += 1
        if change == "scope":
            rt.options["security_event_evidence"] = False
        if change == "expiry":
            freezer.tick(timedelta(hours=1, seconds=1))
        second = await rt.clips.async_what_happened(
            "camera.garden", question="What was the person wearing?" if change == "custom" else "what happened?", force=True)
        if change == "none":
            assert second == {**first, "source": "saved matching clip analysis"}
            assert service.await_count == 1 and rt.ai.counts["clips"] == 1 and rt.clip_analysis.hits == 1
        else:
            assert second.get("what_happened") == "Someone walked past.", second
            assert service.await_count == first_calls + 1 and rt.ai.counts["clips"] == 2
            assert rt.clip_analysis.hits == 0
