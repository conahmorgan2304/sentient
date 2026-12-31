"""Timeline: one log of what the house did."""

from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import (
    DOMAIN,
    EVENT_HEALTH_CHANGED,
    EVENT_HELD,
    EVENT_NOTICED,
    EVENT_SPOKE,
    EVENT_WATCH_FIRED,
)
from custom_components.sentient.motion_lights import EVENT_MOTION_LIGHT
from custom_components.sentient.timeline import Timeline


async def test_timeline_records_and_answers(hass: HomeAssistant, hass_ws_client) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle", {"friendly_name": "Kitchen speaker"})
    bus = hass.bus
    bus.async_fire(EVENT_SPOKE, {"message": "The washing's done.", "speakers": ["assist_satellite.kitchen"]})
    bus.async_fire(EVENT_HELD, {"message": "It's raining.", "reason": "quiet_hours"})
    bus.async_fire(EVENT_NOTICED, {"changes": ["Weather: cloudy → rainy"], "result": "stayed quiet"})
    bus.async_fire(EVENT_NOTICED, {"changes": ["x"], "result": "skipped: quiet_hours"})
    bus.async_fire(EVENT_WATCH_FIRED, {"what": "washer", "message": "The washer has finished."})
    bus.async_fire(EVENT_MOTION_LIGHT, {"name": "Landing light", "what": "on with motion"})
    entry.runtime_data.timeline._started = dt_util.utcnow() - timedelta(hours=1)
    bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {}})
    bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {"offline:Waxmelt": "Waxmelt is offline"}})
    bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {}})
    await hass.async_block_till_done()
    tl = entry.runtime_data.timeline
    texts = [i["text"] for i in tl.since(1)]
    assert texts[:3] == ["Waxmelt is back to normal", "Waxmelt is offline", "Landing light: on with motion"]
    assert "x" not in texts and "Weather: cloudy → rainy" in texts
    said = next(i for i in tl.items if i["kind"] == "said")
    assert said["detail"] == "Kitchen speaker"
    assert tl.since(1, ["held"])[0]["detail"] == "held back: quiet hours"

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/timeline", "kinds": ["light"]})
    assert [i["text"] for i in (await ws.receive_json())["result"]["items"]] == ["Landing light: on with motion"]

    api = await llm.async_get_api(hass, "sentient", llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    res = await api.async_call_tool(llm.ToolInput(tool_name="sentient_timeline", tool_args={"hours": 2}))
    data = getattr(res, "data", res)
    whats = [e["what"] for e in data["events"]]
    assert "The washer has finished." in whats and "It's raining." not in whats


async def test_restart_keeps_offline_baseline(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    tl = entry.runtime_data.timeline
    tl._problems = {"offline:Frigate": "Frigate is offline"}  # known before the restart
    hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {}})  # first check after start
    hass.bus.async_fire(EVENT_HEALTH_CHANGED, {"problems": {"offline:Frigate": "Frigate is offline"}})
    await hass.async_block_till_done()
    assert not [i for i in tl.items if i["kind"] == "health"]


async def test_digest(hass: HomeAssistant, hass_ws_client) -> None:
    from homeassistant.core import ServiceCall, SupportsResponse

    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    seen = []

    async def generate(call: ServiceCall):
        seen.append(call.data["instructions"])
        return {"conversation_id": "x", "data": "A delivery came at noon and the washer finished."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.bus.async_fire(EVENT_WATCH_FIRED, {"what": "washer", "message": "The washer has finished."})
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/digest"})
    res = (await ws.receive_json())["result"]
    assert res["digest"].startswith("A delivery") and "The washer has finished." in seen[0]
    assert entry.runtime_data.timeline.items[0]["kind"] == "digest"


async def test_timeline_counts_recent_retry_of_older_held_remark(hass: HomeAssistant, freezer) -> None:
    timeline = Timeline(hass, "test")
    await timeline.async_start()
    try:
        payload = {"message": "It's raining.", "reason": "quiet_hours"}
        hass.bus.async_fire(EVENT_HELD, payload)
        await hass.async_block_till_done()
        first = timeline.items[0]["time"]
        freezer.tick(3600)
        timeline.add("noticed", "A newer observation.")
        freezer.tick(60)
        hass.bus.async_fire(EVENT_HELD, payload)
        await hass.async_block_till_done()

        recent = timeline.since(hours=0.5)
        assert [item["kind"] for item in recent] == ["held", "noticed"]
        assert recent[0]["times"] == 2
        assert recent[0]["time"] == first
        assert timeline.since(hours=0.5, kinds=["held"], limit=1) == recent[:1]
    finally:
        timeline.async_stop()


async def test_voice_timeline_prioritises_requested_quiet_decisions(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    timeline = entry.runtime_data.timeline
    timeline.add("held", "It may rain.", "held back: quiet hours")
    timeline.add("noticed", "The weather became cloudy.", "noticed, decided it wasn't worth saying")
    for i in range(41):
        timeline.add("light", f"Motion light change {i}")

    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    result = await api.async_call_tool(llm.ToolInput(
        tool_name="sentient_timeline", tool_args={"hours": 12, "kinds": ["held", "noticed"]}
    ))
    assert "events" in result, result
    assert [(event["kind"], event["what"]) for event in result["events"]] == [
        ("noticed", "The weather became cloudy."),
        ("held", "It may rain."),
    ]


async def test_context_window_preserves_actual_held_occurrences_and_reports_omissions(hass, freezer) -> None:
    timeline = Timeline(hass, "test")
    now = dt_util.utcnow()
    timeline.items.extend([
        {"time": (now - timedelta(minutes=2)).isoformat(), "kind": "noticed", "text": "Nearby log",
         "announcement_route": {"private": "not returned"}},
        {"time": (now - timedelta(hours=2)).isoformat(), "last": (now - timedelta(minutes=3)).isoformat(),
         "kind": "held", "text": "Repeated at a known time", "times": 10},
        {"time": (now - timedelta(hours=2)).isoformat(), "last": now.isoformat(),
         "kind": "held", "text": "No actual known occurrence in window"},
        {"time": (now - timedelta(hours=4)).isoformat(), "kind": "noticed", "text": "Old"},
    ])
    anchor = now - timedelta(minutes=20)
    result = timeline.context_window(anchor, anchor)
    assert result["items"] == []
    # The last held occurrence and nearby observation now fall in the window,
    # but no intervening retries of the coalesced record are invented.
    anchor = now - timedelta(minutes=3)
    result = timeline.context_window(anchor, anchor, limit=2)
    assert result["total"] == 3
    assert [row["text"] for row in result["items"]] == ["Repeated at a known time", "Nearby log"]
    assert result["items"][0]["occurrence"] == "last"
    assert "announcement_route" not in result["items"][1]
    assert result["to"] == now.isoformat()


async def test_context_websocket_selected_incident_only_and_private(hass, hass_ws_client, hass_read_only_user, freezer) -> None:
    from tests.test_phase3 import _setup
    entry = await _setup(hass, security_incidents=True)
    rt = entry.runtime_data
    now = dt_util.utcnow()
    event = rt.incidents.add("camera.garden", "Person reported", "detection", when=now - timedelta(minutes=10))
    rt.incidents.add("binary_sensor.gate", "No reading", "contact", evidence="unknown", when=now - timedelta(minutes=10))
    rt.incidents.add("camera.shed", "Another event", "detection", when=now)
    rt.timeline.items.extend([
        {"time": (now - timedelta(minutes=15)).isoformat(), "kind": "noticed", "text": "House log"},
        {"time": (now - timedelta(hours=1)).isoformat(), "kind": "health", "text": "Too early"},
    ])
    ws = await hass_ws_client(hass)
    request = {"type": "sentient/timeline/context", "incident_id": event["id"]}
    await ws.send_json({"id": 1, **request})
    reply = await ws.receive_json()
    assert reply["success"], reply
    data = reply["result"]
    assert [row["text"] for row in data["evidence"]] == ["Person reported", "No reading"]
    assert data["evidence"][1]["status"] == "unknown"
    assert "Too early" not in [row["text"] for row in data["items"]]
    assert "House log" in [row["text"] for row in data["items"]]
    await ws.send_json({"id": 2, "type": request["type"], "item_time": (now - timedelta(hours=1)).isoformat()})
    data = (await ws.receive_json())["result"]
    assert data["evidence"] == []
    assert [row["text"] for row in data["items"]] == ["Too early"]
    await ws.send_json({"id": 3, "type": request["type"], "incident_id": "unknown"})
    assert not (await ws.receive_json())["success"]
    rt.incidents.options["security_incidents"] = False
    await ws.send_json({"id": 4, **request})
    assert not (await ws.receive_json())["success"]
    rt.incidents.options["security_incidents"] = True
    rt.speech.guest_mode = True
    await ws.send_json({"id": 5, **request})
    assert not (await ws.receive_json())["success"]
    rt.speech.guest_mode = False
    refresh = await hass.auth.async_create_refresh_token(hass_read_only_user, client_id="https://test.example")
    other = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await other.send_json({"id": 1, **request})
    assert not (await other.receive_json())["success"]


async def test_context_window_preserves_exact_anchor_when_timestamps_tie(hass):
    timeline = Timeline(hass, "test")
    now = dt_util.utcnow()
    stamp = now.isoformat()
    for i in range(250):
        timeline.items.append({"time": stamp, "kind": "noticed", "text": f"Nearby {i}"})
    selected = {"time": stamp, "kind": "health", "text": "Exact request"}
    timeline.items.append(selected)
    replay = timeline.context_window(now, now, anchor_item=selected, limit=2)
    assert replay["total"] == 251 and len(replay["items"]) == 2
    assert [row["text"] for row in replay["items"] if row.get("anchor")] == ["Exact request"]


async def test_corrections_signal_reload_without_replaying_new_record_side_effects(hass, freezer):
    from custom_components.sentient.timeline import EVENT_TIMELINE, EVENT_TIMELINE_CHANGED

    created, changed = [], []
    hass.bus.async_listen(EVENT_TIMELINE, lambda event: created.append(event.data))
    hass.bus.async_listen(EVENT_TIMELINE_CHANGED, lambda event: changed.append(event.data))
    tl = Timeline(hass, "updates")
    await tl.async_start()
    try:
        payload = {"message": "Rain expected", "reason": "quiet_hours"}
        hass.bus.async_fire(EVENT_HELD, payload)
        await hass.async_block_till_done()
        freezer.tick(60)
        hass.bus.async_fire(EVENT_HELD, payload)
        await hass.async_block_till_done()
        assert len(created) == 1 and changed == [{"forgotten": False}]
        visit_time = dt_util.utcnow().isoformat()
        visit = tl.add("visitor", "Someone at the door", visit_time=visit_time)
        tl.mark(visit, phoned="At the door")
        tl.describe_visit({"time": visit_time, "description": "Delivery driver", "kind": "delivery"})
        tl.relabel_household_visit({"time": visit_time})
        await hass.async_block_till_done()
        assert len(created) == 2 and len(changed) == 4
        assert all(row == {"forgotten": False} for row in changed)
        assert visit["kind"] == "noticed"
        tl.changed(forgotten=True)
        await hass.async_block_till_done()
        assert changed[-1] == {"forgotten": True} and len(created) == 2
    finally:
        tl.async_stop()


async def test_direct_replay_selects_clicked_record_and_latest_held_occurrence(hass, hass_ws_client, hass_read_only_user, freezer):
    from tests.test_phase3 import _setup

    entry = await _setup(hass)
    rt = entry.runtime_data
    now = dt_util.utcnow()
    stamp = now.isoformat()
    rt.timeline.items.clear()
    for i in range(250):
        rt.timeline.items.append({"time": stamp, "kind": "noticed", "text": f"Simultaneous record {i}"})
    selected = {"time": (now - timedelta(hours=1)).isoformat(), "last": stamp, "kind": "held",
                "text": "Selected retry", "detail": "held back: two attempts",
                "announcement_route": {"private": "not in the visible fingerprint"}}
    rt.timeline.items.append(selected)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/timeline", "hours": 72, "limit": 1000})
    listed = (await ws.receive_json())["result"]["items"]
    clicked = next(row for row in listed if row["text"] == selected["text"])
    assert len(clicked["replay_key"]) == 64 and "announcement_route" not in clicked
    assert clicked["replay_key"] == rt.timeline.replay_key(selected)
    assert clicked["replay_key"] != next(row["replay_key"] for row in listed if row is not clicked)
    req = {"type": "sentient/timeline/context", "item_time": stamp}
    await ws.send_json({"id": 2, **req})
    assert not (await ws.receive_json())["success"]  # timestamp alone is ambiguous
    await ws.send_json({"id": 3, **req, "item_key": clicked["replay_key"]})
    data = (await ws.receive_json())["result"]
    assert data["total"] == 251 and len(data["items"]) == 200
    anchor, = [row for row in data["items"] if row.get("anchor")]
    assert anchor["text"] == "Selected retry" and anchor["time"] == stamp and anchor["occurrence"] == "last"
    assert "announcement_route" not in anchor
    # The old occurrence is also real and can be selected exactly, but replay
    # around the latest retry must not invent intervening occurrences.
    await ws.send_json({"id": 4, "type": req["type"], "item_time": selected["time"], "item_key": clicked["replay_key"]})
    data = (await ws.receive_json())["result"]
    assert data["items"][0]["anchor"] and data["items"][0]["occurrence"] == "first"
    selected["announcement_route"] = {"new": "private hidden metadata"}
    assert rt.timeline.replay_key(selected) == clicked["replay_key"]
    selected["detail"] = "corrected retained record"
    await ws.send_json({"id": 5, **req, "item_key": clicked["replay_key"]})
    assert not (await ws.receive_json())["success"]  # stale or replaced row
    # Even two exactly identical rows are not a unique anchor.
    rt.timeline.items.append(dict(selected))
    await ws.send_json({"id": 6, **req, "item_key": rt.timeline.replay_key(selected)})
    assert not (await ws.receive_json())["success"]
    refresh = await hass.auth.async_create_refresh_token(hass_read_only_user, client_id="https://test.example")
    other = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await other.send_json({"id": 1, "type": "sentient/timeline", "hours": 72, "limit": 1000})
    visible = await other.receive_json()
    if visible["success"]:
        assert all("replay_key" not in row for row in visible["result"]["items"])
    await other.send_json({"id": 2, **req, "item_key": rt.timeline.replay_key(selected)})
    assert not (await other.receive_json())["success"]
    rt.speech.guest_mode = True
    await ws.send_json({"id": 7, **req, "item_key": rt.timeline.replay_key(selected)})
    assert not (await ws.receive_json())["success"]
    rt.speech.guest_mode = False
    rt.timeline.items.pop()  # restore a unique corrected row
    assert rt.timeline.items[-1] is selected
    # Losing the account can also invalidate this websocket's authentication.
    # Check last, after all legitimate requests are finished.
    from unittest.mock import AsyncMock, patch

    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=None)):
        await ws.send_json({"id": 8, **req, "item_key": rt.timeline.replay_key(selected)})
        assert not (await ws.receive_json())["success"]


async def test_camera_forensics_replay_shows_raw_detector_and_correction_only_for_selected_event(hass, hass_ws_client, hass_read_only_user):
    from tests.test_phase3 import _setup
    from tests.test_security_events import event

    hass.states.async_set("camera.garden", "idle")
    entry = await _setup(hass, security_incidents=True, security_event_evidence=True,
                         security_event_feedback=True, clip_cameras=["camera.garden"])
    rt = entry.runtime_data
    raw = event(id="selected", start_time=dt_util.utcnow().timestamp() - 60)
    other = event(id="unlinked", start_time=dt_util.utcnow().timestamp() - 1800,
                  end_time=dt_util.utcnow().timestamp() - 1790)
    rt.security_events.ingest(raw)
    rt.security_events.ingest(other)
    rt.security_events.items["selected"]["false_positive"] = True
    rt.security_events.feedback("selected", "cat")
    # Preserve the incident's original observed detector report and its later correction separately.
    incident = next(i for i in rt.incidents.items if any(e.get("event_id") == "selected" for e in i["evidence"]))
    ws = await hass_ws_client(hass)
    request = {"type": "sentient/timeline/context", "event_id": "selected"}
    await ws.send_json({"id": 1, **request})
    answer = await ws.receive_json()
    assert answer["success"], answer
    row, = answer["result"]["camera_evidence"]
    assert row["label"] == "person" and row["detector_status"] == "rejected"
    assert row["review"] == "cat" and row["reviewed_at"] and row["link"] == "selected_record"
    assert "origin" not in row and "snapshot" not in row and "clip" not in row
    await ws.send_json({"id": 2, "type": request["type"], "incident_id": incident["id"]})
    answer = await ws.receive_json()
    assert answer["success"]
    row, = answer["result"]["camera_evidence"]
    assert row["event_id"] == "selected" and row["link"] == "incident_record"
    assert any(e["text"] == "Frigate reported person" for e in answer["result"]["evidence"])
    rt.security_events.options["security_event_feedback"] = False
    await ws.send_json({"id": 3, **request})
    row, = (await ws.receive_json())["result"]["camera_evidence"]
    assert row["review"] is None and row["reviewed_at"] is None and row["label"] == "person"
    rt.security_events.options["security_event_feedback"] = True
    rt.security_events.items["selected"]["zones"] = ["private_zone"]
    rt.security_events.options["security_event_hidden_zones"] = ["garden/private_zone"]
    await ws.send_json({"id": 4, **request})
    assert not (await ws.receive_json())["success"]
    rt.security_events.options["security_event_hidden_zones"] = []
    rt.speech.guest_mode = True
    await ws.send_json({"id": 5, **request})
    assert not (await ws.receive_json())["success"]
    rt.speech.guest_mode = False
    refresh = await hass.auth.async_create_refresh_token(hass_read_only_user, client_id="https://test.example")
    other_ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await other_ws.send_json({"id": 1, **request})
    assert not (await other_ws.receive_json())["success"]


async def test_camera_forensics_timeline_candidate_stays_distinct_and_wrong_camera_not_read(hass, hass_ws_client):
    from tests.test_phase3 import _setup
    from tests.test_security_events import event

    hass.states.async_set("camera.garden", "idle")
    entry = await _setup(hass, security_event_evidence=True, clip_cameras=["camera.garden"])
    rt = entry.runtime_data
    raw = event()
    rt.security_events.ingest(raw)
    stamp = dt_util.utcnow().isoformat()
    item = {"time": stamp, "kind": "security", "text": "Sensor reported movement",
            "event_id": raw["id"], "event_link": "camera/time candidate", "camera": "camera.garden"}
    rt.timeline.items.append(item)
    ws = await hass_ws_client(hass)
    request = {"type": "sentient/timeline/context", "item_time": stamp}
    await ws.send_json({"id": 1, **request})
    result = (await ws.receive_json())["result"]
    row, = result["camera_evidence"]
    assert row["link"] == "camera_time_candidate" and row["detector_status"] == "unknown"
    item["camera"] = "camera.shed"
    await ws.send_json({"id": 2, **request})
    result = (await ws.receive_json())["result"]
    assert result["camera_evidence"] == []


@pytest.mark.parametrize("genuine", [False, True])
async def test_incident_replay_does_not_revive_grouped_legacy_clip_link(hass, hass_ws_client, tmp_path, aioclient_mock, genuine):
    from custom_components.sentient.frigate_source import camera_source, origin
    from tests.test_clipwatch import _setup, WATCH, URL
    from tests.test_security_events import event

    aioclient_mock.get(f"{URL}/api/config", json={"cameras": {"gate": {"zones": {}}}})
    hass.states.async_set("camera.gate", "idle")
    entry = await _setup(hass, tmp_path, **WATCH, security_event_evidence=True)
    rt = entry.runtime_data
    when = dt_util.utcnow() - timedelta(seconds=20)
    raw = event(id="ev1", camera="gate", start_time=when.timestamp(), end_time=when.timestamp() + 10)
    rt.security_events.ingest(raw)  # incident evidence is not yet enabled
    rt.incidents.options["security_incidents"] = True
    rt.clipwatch.items = [{"camera": "gate", "time": when.isoformat(), "event": "ev1",
                          "summary": "A grouped review.", "event_bound": False,
                          "origin": origin(camera_source(hass, "camera.gate"))}]
    incident = rt.incidents.add("camera.gate", "A grouped review.", "clip", evidence="inferred",
                                when=when, event_id="ev1")
    if genuine:
        rt.incidents.add("camera.gate", "Frigate reported person", "event", when=when, event_id="ev1")
    before = [dict(e) for e in incident["evidence"]]
    shown = rt.incidents.recent()[0]["evidence"]
    assert next(row for row in shown if row["kind"] == "clip")["event_id"] is None
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/timeline/context", "incident_id": incident["id"]})
    response = await ws.receive_json()
    assert response["success"], response
    result = response["result"]
    assert [row["text"] for row in result["evidence"]] == [row["text"] for row in before]
    assert len(result["camera_evidence"]) == int(genuine)
    assert incident["evidence"] == before


@pytest.mark.parametrize("anchor", ["incident", "incident_nearby", "timeline", "clip_only"])
async def test_replay_does_not_link_reused_event_id_at_different_time(hass, hass_ws_client, anchor):
    from tests.test_phase3 import _setup
    from tests.test_security_events import event

    hass.states.async_set("camera.garden", "idle")
    entry = await _setup(hass, security_incidents=True, security_event_evidence=True,
                         clip_cameras=["camera.garden"])
    rt = entry.runtime_data
    now = dt_util.utcnow()
    old = now - timedelta(hours=2)
    first = event(id="reused", start_time=old.timestamp(), end_time=old.timestamp() + 10)
    if anchor == "clip_only":
        rt.incidents.options["security_incidents"] = False
    rt.security_events.ingest(first)
    if anchor == "clip_only":
        rt.incidents.options["security_incidents"] = True
        rt.incidents.add("camera.garden", "An inferred clip note", "clip", evidence="inferred",
                         when=old, event_id="reused")
    incident = next(i for i in rt.incidents.items if any(e.get("event_id") == "reused" for e in i["evidence"]))
    if anchor == "incident_nearby":
        rt.incidents.add("camera.garden", "An inferred clip note", "clip", evidence="inferred",
                         when=old, event_id="reused")  # the weaker link cannot override the exact observed start
    item = {"time": (old + timedelta(seconds=5)).isoformat(), "kind": "security", "text": "Old sensor report",
            "event_id": "reused", "event_link": "camera/time candidate", "camera": "camera.garden"}
    rt.timeline.items.append(item)
    ws = await hass_ws_client(hass)
    request = {"type": "sentient/timeline/context", **({"incident_id": incident["id"]} if anchor != "timeline"
               else {"item_time": item["time"]})}
    await ws.send_json({"id": 1, **request})
    before = (await ws.receive_json())["result"]
    assert len(before["camera_evidence"]) == 1
    # The bounded detector index can evict a row while the longer incident/Timeline store still retains its receipt.
    # A new tracked object on the same camera which reuses the ID must not be attached to the old record.
    del rt.security_events.items["reused"]
    replacement = old + timedelta(seconds=30) if anchor in ("incident_nearby", "clip_only") else now - timedelta(seconds=20)
    if anchor == "clip_only":
        rt.incidents.options["security_incidents"] = False  # only replace the retained detector index
    rt.security_events.ingest(event(id="reused", start_time=replacement.timestamp(), end_time=replacement.timestamp() + 10))
    if anchor == "clip_only":
        rt.incidents.options["security_incidents"] = True
    await ws.send_json({"id": 2, **request})
    after = (await ws.receive_json())["result"]
    assert after["camera_evidence"] == []
    assert after["evidence"] == before["evidence"]
    assert after["anchor_start"] == before["anchor_start"]
