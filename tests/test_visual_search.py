"""Only non-identifying, camera-scoped retained Frigate evidence reaches Security."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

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
        None, [raw, hidden, human, front, copied], front, [raw, hidden],
    ])
    with patch.object(visual_search, "_get", provider):
        assert "error" in await ask(1, scene="HidDen")
        assert "error" in await ask(2, scene="other")
        assert provider.await_count == 0
        result = await ask(3, scene="DrivEWay")
        assert len(result["events"]) == 1
        event = result["events"][0]
        assert event["event"] == raw["id"] and event["at"] == start.isoformat()
        assert result["image_verified"] is False and "Excised123" not in str(result)
        assert "error" in await ask(4, event=event["event"], observed_at=event["at"])
        assert provider.await_count == 1
        answer = await ask(5, event=event["event"], observed_at=event["at"], confirmed=True, scene="driveway")
        assert answer["status"] == "accepted" and answer["playback_verified"] is False
        assert answer["review_verified"] and "/event-one/" in answer["path"]
        assert not rt.security_events.items  # search and confirmation do not ingest or extend retention

        result = await ask(6, scene="driveway")
        assert result["semantic_search"] == "unavailable" and result["detector_query"] == "available"
        assert [row["event"] for row in result["events"]] == [raw["id"]]
        assert provider.await_args.args[2] == "/api/events"
        assert provider.await_args.args[3]["zones"] == "DriveWay"
        assert "error" in await ask(7, event=front["id"], observed_at=start.isoformat(), confirmed=True, scene="driveway")
        additional = MockConfigEntry(domain="frigate", data={"url": "http://second.invalid"})
        additional.add_to_hass(hass)
        assert "error" in await ask(8, event=event["event"], observed_at=event["at"], confirmed=True, scene="driveway")
        unscoped = await ask(9)
        assert [item["event"] for item in unscoped["events"]] == [raw["id"]]
        rt.speech.guest_mode = True
        await ws.send_json({"id": 10, "type": "sentient/visual_evidence/search", "camera": camera, "object": "car"})
        assert not (await ws.receive_json())["success"]
        assert provider.await_count == 7

    rt.speech.guest_mode = False
    await hass.config_entries.async_remove(additional.entry_id)

    async def hide_during_review(_hass, _url, path, _params=None):
        if path.startswith("/api/review/"):
            rt.options["security_event_hidden_zones"].append("drive/DRIVEWAY")
            return {"camera": "drive", "data": {"detections": [raw["id"]]}}
        return raw

    with patch.object(visual_search, "_get", side_effect=hide_during_review):
        denied = await ask(11, event=raw["id"], observed_at=start.isoformat(), confirmed=True)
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
