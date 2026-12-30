"""Exact Frigate inference can enrich an existing alert, not replace the alert or clip evidence."""
import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.util import dt as dt_util

from tests.test_clipwatch import _setup

SENSOR = "binary_sensor.gate_person"
CAMERA = "camera.gate"


@pytest.mark.parametrize("change", ["none", "span", "long", "ongoing", "title", "threat", "multiple", "zones",
                                    "hidden", "missing_clip", "identity", "sub_label", "verified_label", "uncertain", "conflict", "removed_detection", "replaced_detection",
                                    "stale_update", "other_camera", "other_source", "off",
                                    "expired", "invalidate", "privacy", "guest", "wrong_source", "source_changed", "coverage_changed", "unbound"])
async def test_exact_review_enrichment_reuses_only_matching_finished_event(hass, tmp_path, freezer, aioclient_mock, change):
    hass.states.async_set(CAMERA, "idle", {"friendly_name": "Gate"})
    hass.states.async_set(SENSOR, "on")
    entry = await _setup(hass, tmp_path, ai_task_entity="ai_task.main", clip_watch=True, clip_source="frigate",
                         clip_cameras=[CAMERA], share_clip_analysis=change != "off",
                         event_clips=True, security_event_evidence=True, camera_security=True,
                         camera_security_sensors=[SENSOR], camera_security_describe=False,
                         night_watch_announce=False, clip_whose=change == "identity")
    rt = entry.runtime_data
    cw = rt.clipwatch
    hass.states.async_set("ai_task.main", "idle")
    source = hass.config_entries.async_entries("frigate")[0]
    now = dt_util.utcnow().timestamp()
    start, end = now - 20, now - 8
    if change == "long":
        start = now - 50
    raw = {"id": "123.event", "camera": "gate", "label": "person", "start_time": start,
           "end_time": end, "has_snapshot": True, "has_clip": change != "missing_clip",
           "entered_zones": ["Zone1"]}
    rt.security_events.ingest(raw, source)
    metadata = {"shortSummary": "A courier left a parcel at the gate", "potential_threat_level": 0}
    review = {"id": "review1", "camera": "gate", "start_time": start, "end_time": end,
              "severity": "alert", "data": {"detections": [raw["id"]], "objects": ["person"],
                                            "zones": ["Zone1"], "metadata": metadata}}
    if change == "span":
        review["start_time"] -= 1
    elif change == "ongoing":
        review["end_time"] = None
    elif change == "title":
        metadata["title"] = metadata.pop("shortSummary")
    elif change == "threat":
        metadata["potential_threat_level"] = 2
    elif change == "multiple":
        review["data"]["detections"].append("another.event")
    elif change == "zones":
        review["data"]["zones"] = ["OtherZone"]
    elif change == "sub_label":
        review["data"]["sub_labels"] = ["A named person"]
    elif change == "verified_label":
        review["data"]["objects"] = ["person-verified"]
    elif change == "uncertain":
        metadata["shortSummary"] = "A courier left a parcel and was lingering by the door"

    def message(raw_review, kind="genai"):
        cw._message(SimpleNamespace(payload=json.dumps({"type": kind, "after": raw_review})))

    async def service(data):
        if data["task_name"] == "Sentient: clip watch":
            return {"data": {"summary": "A new clip was reviewed", "kind": "visitor", "worth": False}}
        return {"data": "A new clip was reviewed"}

    with patch.object(rt.ai, "_async_service", AsyncMock(side_effect=service)) as model, \
            patch.object(cw, "_video", AsyncMock(return_value="media-source://video.mp4")), \
            patch.object(rt.clips, "async_save_clip", AsyncMock(return_value="media-source://full.mp4")), \
            patch.object(cw, "_faces", AsyncMock(return_value={})), \
            patch("custom_components.sentient.clips.SETTLE", 0), \
            patch("custom_components.sentient.camsecurity.camera_for", return_value=CAMERA), \
            patch.object(rt.clips, "async_what_happened", wraps=rt.clips.async_what_happened) as ordinary:
        if change == "wrong_source":
            # A falsely attributed directly supplied review is not accepted;
            # the real exact event still has an ordinary review path.
            assert "skipped" in await cw.async_watch({**review, "_sentient_origin": "wrong"}, frigate_summary=True)
        else:
            message(review)
            await hass.async_block_till_done()
            assert cw.items[0]["summary"].startswith("A courier")
        assert model.await_count == 0  # accepted Frigate summaries do not dispatch another model

        stamp = rt.clips._stamp()
        if change == "conflict":
            # A later threat update can be held by cooldown; it must still
            # invalidate the former benign summary's eligibility.
            metadata["potential_threat_level"] = 2
            message(review)
            await hass.async_block_till_done()
        elif change in {"removed_detection", "replaced_detection", "stale_update", "other_camera", "other_source"}:
            # Same review identity can lose the original detection altogether.
            # A partial or stale contradictory update still invalidates the
            # proof; never allow a cached benign interpretation to override it.
            corrected = {**review, "data": {**review["data"], "detections": []}}
            if change == "removed_detection":
                message(corrected, "end")
            elif change == "replaced_detection":
                corrected["data"]["detections"] = ["another.event"]
                message(corrected)
            elif change == "stale_update":
                corrected["end_time"] = None
                message(corrected, "update")
            elif change == "other_camera":
                message({**corrected, "camera": "other"})
            else:
                assert "skipped" in await cw.async_watch(
                    {**corrected, "_sentient_origin": "wrong"}, frigate_summary=True)
            await hass.async_block_till_done()
        elif change == "hidden":
            rt.options["security_event_hidden_zones"] = ["gate/Zone1"]
        elif change == "source_changed":
            hass.config_entries.async_update_entry(source, data={"url": "http://replacement:5000"})
            aioclient_mock.get(f"http://replacement:5000/api/events/{raw['id']}", json=raw)
        elif change == "coverage_changed":
            rt.security_events.ingest({**raw, "end_time": end + 0.5}, source)
        elif change == "expired":
            freezer.tick(timedelta(minutes=11))
        elif change == "invalidate":
            cw.invalidate()
        elif change == "privacy":
            rt.speech._privacy_generation += 1
        elif change == "guest":
            rt.speech.guest_mode = True

        if change in {"none", "removed_detection", "replaced_detection", "stale_update", "other_camera", "other_source"}:
            # Real alert delivery first writes exactly one sensor alert and
            # schedules the background post-alert review for its matched event.
            await rt.camsec._async_alert(SENSOR, "Person reported", reason="night",
                                          when=dt_util.utc_from_timestamp(start + 1))
            await hass.async_block_till_done(wait_background_tasks=True)
            alerts = [row for row in rt.timeline.items if row.get("alert") is True]
            assert len(alerts) == 1 and alerts[0]["event_id"] == raw["id"]
            # Another enrichment request for the identical event cannot
            # duplicate the timeline entry or send another AI call.
            if change in {"none", "other_camera", "other_source"}:
                await rt.clips.async_after_alert(CAMERA, "Person reported", event_id=raw["id"])
        elif change == "unbound":
            with patch.object(rt.clips, "async_latest_event", AsyncMock(return_value=raw)):
                await rt.clips.async_after_alert(CAMERA, "Person reported")
        else:
            await rt.clips.async_after_alert(CAMERA, "Person reported", stamp, event_id=raw["id"])

        reused = [row for row in rt.timeline.items if row.get("source") == "frigate_review_reuse"]
        if change in {"none", "other_camera", "other_source"}:
            assert len(reused) == 1 and "Frigate review: A courier left a parcel" in reused[0]["text"]
            assert "not a new clip look" in reused[0]["detail"]
            assert not reused[0].get("alert") and reused[0]["event_link"] == "camera/time candidate"
            assert cw.skipped["post_alert_summary_reused"] == 2
            assert model.await_count == 0
            ordinary.assert_not_awaited()
        elif change in {"privacy", "guest"}:
            assert not reused and model.await_count == 0
            ordinary.assert_not_awaited()
        else:
            # A replaced server cannot authenticate the old event even if it
            # offers the same ID and timestamps. Ordinary lookup must fail
            # closed, not spend against the former source or reuse its summary.
            assert not reused and model.await_count == (0 if change == "source_changed" else 1)
            assert "post_alert_summary_reused" not in cw.skipped
            ordinary.assert_awaited_once()
