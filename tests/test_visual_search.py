"""Only non-identifying, camera-scoped retained Frigate evidence reaches Security."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import entity_registry
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import visual_search
from custom_components.sentient.camsecurity import FRIGATE_ZONES
from custom_components.sentient.security_events import SecurityEvents
from tests.test_reliability import _setup


async def test_exact_retained_event_is_verified_after_confirmation_and_never_called_playing(hass, hass_ws_client):
    assert await async_setup_component(hass, "homeassistant", {})
    frigate = MockConfigEntry(domain="frigate", data={"url": "http://frigate.invalid"})
    frigate.add_to_hass(hass)
    camera = entity_registry.async_get(hass).async_get_or_create(
        "camera", "frigate", f"{frigate.entry_id}:camera:drive", suggested_object_id="drive", config_entry=frigate,
    ).entity_id
    hass.states.async_set(camera, "idle")
    async_expose_entity(hass, "conversation", camera, True)
    with patch.object(SecurityEvents, "_async_zoned", new=AsyncMock()):
        entry = await _setup(hass, visual_evidence_search=True, security_event_evidence=True)
    rt = entry.runtime_data
    rt.security_events._zoned = {"drive"}
    rt.options["security_event_hidden_zones"] = ["drive/HIDDEN"]
    hass.data[FRIGATE_ZONES] = {frigate.entry_id: {
        "DriveWay": {"drive"}, "front": {"drive"}, "HiDdEn": {"drive"}, "other": {"elsewhere"},
    }}
    start = dt_util.utcnow() - timedelta(minutes=5)
    raw = {"id": "event-one", "camera": "drive", "label": "car", "start_time": start.timestamp(),
           "end_time": start.timestamp() + 3, "has_clip": True, "entered_zones": ["DRIVEway"],
           "sub_label": "Private person name", "recognized_license_plate": "Excised123"}
    hidden = {**raw, "id": "hidden-event", "entered_zones": ["hIddeN"]}
    human = {**raw, "id": "person-event", "label": "person"}
    front = {**raw, "id": "front-event", "entered_zones": ["front"]}
    copied = {**raw, "id": "other-event", "camera": "elsewhere"}
    ws = await hass_ws_client(hass)

    async def ask(i, **fields):
        await ws.send_json({"id": i, "type": "sentient/visual_evidence/search", "camera": camera, "object": "car", **fields})
        response = await ws.receive_json()
        assert response["success"], response
        return response["result"]

    provider = AsyncMock(side_effect=[
        [raw, hidden, human, front], raw, {"camera": "drive", "data": {"detections": [raw["id"]]}},
        None, [raw, hidden, human, front, copied], {**front, "id": raw["id"]}, [raw, hidden],
    ])
    with patch.object(visual_search, "_get", provider):
        assert "error" in await ask(1, scene="HidDen")
        assert "error" in await ask(2, scene="other")
        assert provider.await_count == 0
        result = await ask(3, scene="DrivEWay")
        assert len(result["events"]) == 1
        event = result["events"][0]
        assert event["event"] == raw["id"] and event["at"] == start.isoformat()
        assert event["proof"] and "frigate.invalid" not in str(event)
        assert result["image_verified"] is False and "Excised123" not in str(result)
        assert "error" in await ask(4, event=event["event"], observed_at=event["at"])
        assert provider.await_count == 1
        answer = await ask(5, event=event["event"], observed_at=event["at"], proof=event["proof"], confirmed=True, scene="driveway")
        assert answer["status"] == "accepted" and answer["playback_verified"] is False
        assert answer["review_verified"] and "/event-one/" in answer["path"]
        assert not rt.security_events.items  # search and confirmation do not ingest or extend retention

        result = await ask(6, scene="driveway")
        assert result["semantic_search"] == "unavailable" and result["detector_query"] == "available"
        assert [row["event"] for row in result["events"]] == [raw["id"]]
        assert provider.await_args.args[2] == "/api/events"
        assert provider.await_args.args[3]["zones"] == "DriveWay"
        assert "error" in await ask(7, event=raw["id"], observed_at=start.isoformat(), proof=result["events"][0]["proof"],
                                    confirmed=True, scene="driveway")
        additional = MockConfigEntry(domain="frigate", data={"url": "http://second.invalid"})
        additional.add_to_hass(hass)
        assert "error" in await ask(8, event=event["event"], observed_at=event["at"], proof=event["proof"], confirmed=True, scene="driveway")
        unscoped = await ask(9)
        assert [item["event"] for item in unscoped["events"]] == [raw["id"]]
        assert "proof" not in unscoped["events"][0]
        rt.speech.guest_mode = True
        await ws.send_json({"id": 10, "type": "sentient/visual_evidence/search", "camera": camera, "object": "car"})
        assert not (await ws.receive_json())["success"]
        assert provider.await_count == 7

    rt.speech.guest_mode = False
    await hass.config_entries.async_remove(additional.entry_id)

    async def hide_during_review(_hass, _url, path, _params=None):
        if path == "/api/events/search":
            return [raw]
        if path.startswith("/api/review/"):
            rt.options["security_event_hidden_zones"].append("drive/DRIVEWAY")
            return {"camera": "drive", "data": {"detections": [raw["id"]]}}
        return raw

    with patch.object(visual_search, "_get", side_effect=hide_during_review):
        results = await ask(11)
        denied = await ask(12, event=raw["id"], observed_at=start.isoformat(), proof=results["events"][0]["proof"], confirmed=True)
    assert "path" not in denied and "no longer authorised" in denied["error"]


async def test_offline_retained_search_uses_only_same_server_and_requested_zone(hass, hass_ws_client):
    assert await async_setup_component(hass, "homeassistant", {})
    first = MockConfigEntry(domain="frigate", data={"url": "http://first.invalid"})
    second = MockConfigEntry(domain="frigate", data={"url": "http://second.invalid"})
    first.add_to_hass(hass)
    second.add_to_hass(hass)
    camera = entity_registry.async_get(hass).async_get_or_create(
        "camera", "frigate", f"{second.entry_id}:camera:drive", suggested_object_id="drive", config_entry=second,
    ).entity_id
    hass.states.async_set(camera, "idle")
    async_expose_entity(hass, "conversation", camera, True)
    with patch.object(SecurityEvents, "_async_zoned", new=AsyncMock()):
        entry = await _setup(hass, visual_evidence_search=True, security_event_evidence=True, clip_cameras=[camera])
    rt = entry.runtime_data
    hass.data[FRIGATE_ZONES] = {second.entry_id: {"DriveWay": {"drive"}, "front": {"drive"}}}
    rt.security_events._zoned = {"drive"}
    start = dt_util.utcnow() - timedelta(minutes=5)
    raw = {"id": "exact", "camera": "drive", "label": "car", "start_time": start.timestamp(),
           "end_time": start.timestamp() + 3, "has_clip": True, "entered_zones": ["DriveWay"]}
    exact = rt.security_events.ingest(raw, second)
    assert exact and exact.get("origin")
    legacy = {**exact, "id": "legacy"}
    legacy.pop("origin")
    rt.security_events.items["legacy"] = legacy
    rt.security_events.items["wrong"] = {**exact, "id": "wrong", "origin": "wrong-server"}
    rt.security_events.ingest({**raw, "id": "different-zone", "entered_zones": ["front"]}, second)
    with patch.object(visual_search, "_get", AsyncMock(return_value=None)) as remote:
        ws = await hass_ws_client(hass)
        await ws.send_json({"id": 1, "type": "sentient/visual_evidence/search", "camera": camera,
                            "object": "car", "scene": "DriveWay"})
        reply = await ws.receive_json()
        assert reply["success"], reply
        assert [row["event"] for row in reply["result"]["events"]] == ["exact"]
        assert reply["result"]["events"][0]["clip_reported"] is False
        assert reply["result"]["image_verified"] is False and "Missing results" in reply["result"]["coverage"]
        assert remote.await_count == 2  # two bounded metadata attempts, no vision model


@pytest.mark.parametrize("change", ["source", "missing", "unknown", "event", "time", "object", "hours", "zone",
                                    "expiry", "privacy", "settings", "capacity", "other_owner", "exposure"])
async def test_confirmation_needs_live_proof_of_original_exact_search(hass, hass_ws_client, freezer, change):
    assert await async_setup_component(hass, "homeassistant", {})
    source = MockConfigEntry(domain="frigate", data={"url": "http://original.invalid"})
    source.add_to_hass(hass)
    camera = entity_registry.async_get(hass).async_get_or_create(
        "camera", "frigate", f"{source.entry_id}:camera:drive", suggested_object_id="drive", config_entry=source,
    ).entity_id
    hass.states.async_set(camera, "idle")
    async_expose_entity(hass, "conversation", camera, True)
    with patch.object(SecurityEvents, "_async_zoned", new=AsyncMock()):
        entry = await _setup(hass, visual_evidence_search=True, security_event_evidence=True)
    rt = entry.runtime_data
    hass.data[FRIGATE_ZONES] = {source.entry_id: {"DriveWay": {"drive"}, "front": {"drive"}}}
    rt.security_events._zoned = {"drive"}
    start = dt_util.utcnow() - timedelta(minutes=5)
    raw = {"id": "exact", "camera": "drive", "label": "car", "start_time": start.timestamp(),
           "end_time": start.timestamp() + 3, "has_clip": True, "entered_zones": ["DriveWay"]}
    ws = await hass_ws_client(hass)
    request = {"type": "sentient/visual_evidence/search", "camera": camera, "object": "car", "scene": "DriveWay"}
    provider = AsyncMock(side_effect=[[raw], raw, {"camera": "drive", "data": {"detections": [raw["id"]]}}])
    with patch.object(visual_search, "_get", provider):
        await ws.send_json({"id": 1, **request})
        result = (await ws.receive_json())["result"]["events"][0]
        confirm = {**request, "event": result["event"], "observed_at": result["at"],
                   "proof": result["proof"], "confirmed": True}
        if change == "source":
            # Exact same metadata on another configured server is not proof
            # that it is the recording originally selected by the user.
            hass.config_entries.async_update_entry(source, data={"url": "http://replacement.invalid"})
        elif change == "missing":
            confirm.pop("proof")
        elif change == "unknown":
            confirm["proof"] = "unknown"
        elif change == "event":
            confirm["event"] = "different"
        elif change == "time":
            confirm["observed_at"] = (start + timedelta(seconds=1)).isoformat()
        elif change == "object":
            confirm["object"] = "cat"
        elif change == "hours":
            confirm["hours"] = 48
        elif change == "zone":
            confirm["scene"] = "front"
        elif change == "expiry":
            freezer.tick(visual_search.PROOF_AGE)
        elif change == "privacy":
            rt.speech._privacy_generation += 1
        elif change == "settings":
            rt.security_events.invalidate()
        elif change == "other_owner":
            from homeassistant.auth.const import GROUP_ID_ADMIN

            other = await hass.auth.async_create_user("Another admin", group_ids=[GROUP_ID_ADMIN])
            refresh = await hass.auth.async_create_refresh_token(other, client_id="https://test.example")
            ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
        elif change == "exposure":
            async_expose_entity(hass, "conversation", camera, False)
        elif change == "capacity":
            for n in range(visual_search.MAX_PROOFS):
                visual_search._issue_proof(rt, ("unrelated", n))
            assert len(rt.security_events._visual_search_proofs) == visual_search.MAX_PROOFS
        await ws.send_json({"id": 2, **confirm})
        denied = await ws.receive_json()
        assert denied["success"] and "error" in denied["result"] and "path" not in denied["result"]
        assert provider.await_count == 1  # rejected before any event/clip metadata request
        if change != "exposure":
            assert denied["result"]["search_again"] is True
            assert denied["result"]["error"] == "Search again to verify the recording."
