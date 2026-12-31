"""Clip watching on chosen cameras, faces from chosen cameras, and strangers forgotten — each working when on
and doing nothing when off."""

import json
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}
URL = "http://frigate:5000"
START = int(time.time()) - 60
CLIP = f"{URL}/api/gate/start/{START}/end/{START + 13}/clip.mp4"


async def _setup(hass: HomeAssistant, tmp_path, **extra) -> MockConfigEntry:
    hass.config.media_dirs = {"local": str(tmp_path)}
    MockConfigEntry(domain="frigate", data={"url": URL}).add_to_hass(hass)
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    hass.states.async_set("notify.my_phone", "unknown")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _ai(hass: HomeAssistant, reply):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": reply}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


def _review(kind="end", severity="alert", zones=("Zone1",), camera="gate", metadata=None):
    start = START
    after = {"id": "rev1", "camera": camera, "start_time": start, "end_time": start + 12, "severity": severity,
             "data": {"detections": ["ev1"], "zones": list(zones), "objects": ["person"], "metadata": metadata}}
    return SimpleNamespace(payload=json.dumps({"type": kind, "after": after}))


WATCH = {"clip_watch": True, "clip_cameras": ["camera.gate"], "notify_targets": ["notify.my_phone"]}


async def test_gate_clip_watched_written_down_and_deleted(hass: HomeAssistant, aioclient_mock, tmp_path, hass_admin_user) -> None:
    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    entry = await _setup(hass, tmp_path, **WATCH, clip_notify="worth")
    aioclient_mock.get(CLIP,
                       content=b"\x00\x00\x00 ftypmp4 fake")
    ai = _ai(hass, {"summary": "A man walked a dog past the gate", "kind": "passer-by", "worth": False})
    phone = async_mock_service(hass, "notify", "mobile_app_my_phone")
    said = async_mock_service(hass, "assist_satellite", "announce")
    cw = entry.runtime_data.clipwatch
    cw._message(_review())
    await hass.async_block_till_done()
    assert ai and ai[0].data["attachments"][0]["media_content_type"] == "video/mp4"
    assert "sequence of frames to distinguish entering from exiting" in ai[0].data["instructions"]
    assert "leave the direction unspecified" in ai[0].data["instructions"]
    assert "whose" not in ai[0].data["structure"]  # names only when chosen
    item = cw.items[0]
    assert item["summary"] == "A man walked a dog past the gate." and item["event"] == "ev1"
    assert any(i["kind"] == "clip" and "a man walked a dog past" in i["text"] for i in entry.runtime_data.timeline.items)
    assert not (tmp_path / "sentient" / "clipwatch_gate.mp4").exists()  # deleted once watched
    assert not phone and not said  # not worth a look: nothing sent, and never spoken
    # the voice answers from what's already been watched — no new AI call
    from homeassistant.core import Context

    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=Context(user_id=hass_admin_user.id), language="en",
                                                                assistant=None, device_id=None))
    with patch("custom_components.sentient.security_voice.async_should_expose", return_value=True):
        out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_what_happened", tool_args={"camera": "gate"}))
    assert len(ai) == 1 and out["already_watched"][0]["what"] == "A man walked a dog past the gate."


async def test_scope_cooldown_and_notify(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    entry = await _setup(hass, tmp_path, **WATCH, clip_notify="suspicious")
    aioclient_mock.get(CLIP,
                       content=b"\x00 clip")
    ai = _ai(hass, {"summary": "Someone tried the car doors", "kind": "suspicious", "worth": True})
    phone = async_mock_service(hass, "notify", "mobile_app_my_phone")
    cw = entry.runtime_data.clipwatch
    cw._message(_review(severity="detection"))  # alerts only: a plain detection is skipped
    await hass.async_block_till_done()
    assert not ai and cw.skipped["not an alert"] == 1
    cw._message(_review())
    await hass.async_block_till_done()
    assert len(ai) == 1 and phone and phone[-1].data["data"]["image"] == "/api/frigate/notifications/ev1/thumbnail.jpg"
    cw._message(_review())  # the same camera again straight away: cooldown
    await hass.async_block_till_done()
    assert len(ai) == 1 and cw.skipped["cooldown"] == 1
    cw.options = {**cw.options, "clip_scope": "zones"}
    cw._last.clear()
    cw._message(_review(severity="detection", zones=()))
    await hass.async_block_till_done()
    assert len(ai) == 1 and cw.skipped["not in a zone"] == 1


async def test_frigate_summaries_need_no_ai(hass: HomeAssistant, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **WATCH, clip_source="frigate")
    ai = _ai(hass, {})
    cw = entry.runtime_data.clipwatch
    cw._message(_review())  # the end of the review: waits for Frigate's summary
    cw._message(_review(kind="genai", metadata={"shortSummary": "A courier left a parcel at the gate and drove off",
                                                 "potential_threat_level": 0}))
    await hass.async_block_till_done()
    assert not ai and cw.items[0]["summary"].startswith("A courier left a parcel")


async def test_whose_from_looks_when_the_face_is_hidden(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **WATCH, clip_whose=True,
                         clip_looks="Alex: red cycling helmet and a yellow coat, on a bike")
    aioclient_mock.get(f"{URL}/api/faces", json={"train": [], "Alex": ["Alex-1.webp"]})
    aioclient_mock.get(f"{URL}/clips/faces/Alex/Alex-1.webp", content=b"RIFF webp")
    aioclient_mock.get(CLIP,
                       content=b"\x00 clip")
    ai = _ai(hass, {"summary": "Someone in a red helmet cycled out of the gate", "kind": "household",
                    "worth": False, "whose": "alex", "known_by": "look"})
    cw = entry.runtime_data.clipwatch
    cw._message(_review())
    await hass.async_block_till_done()
    data = ai[0].data
    assert "cycling helmet" in data["instructions"] and "whose" in data["structure"]
    assert [a["media_content_type"] for a in data["attachments"]] == ["video/mp4", "image/webp"]
    assert cw.items[0]["whose"] == "Alex"
    assert "(probably Alex)" in entry.runtime_data.timeline.items[0]["text"]


async def test_clip_watch_off(hass: HomeAssistant, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, clip_cameras=["camera.gate"])
    ai = _ai(hass, {})
    entry.runtime_data.clipwatch._message(_review())
    await hass.async_block_till_done()
    assert not ai and not entry.runtime_data.clipwatch.items


async def test_strangers_forgotten(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    now = time.time()
    old = f"{now - 90000:.1f}-abc123-{now - 90000:.1f}-unknown-0.31.webp"
    new = f"{now - 600:.1f}-def456-{now - 600:.1f}-Sam-0.55.webp"
    entry = await _setup(hass, tmp_path, faces=True, face_forget_hours=24)
    aioclient_mock.get(f"{URL}/api/faces", json={"train": [old, new], "Sam": ["c.webp"]})
    aioclient_mock.post(f"{URL}/api/faces/train/delete", json={"success": True})
    out = await entry.runtime_data.faces.async_forget_old()
    assert out == {"forgotten": 1, "kept": 1}
    posted = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert posted[-1][2] == {"ids": [old]}


async def test_not_someone_we_know_deletes_the_face(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    train = "1793190000.5-abc123-1793190001.2-unknown-0.30.webp"
    entry = await _setup(hass, tmp_path, face_teach=True, face_teach_cameras=["camera.front_door_doorbell"],
                         notify_targets=["notify.my_phone"])
    phone = async_mock_service(hass, "notify", "mobile_app_my_phone")
    aioclient_mock.get(f"{URL}/api/faces", json={"train": [train], "Alex": [], "Sam": []})
    aioclient_mock.get(f"{URL}/api/events", json=[{"id": "1793190000.5-abc123"}])
    aioclient_mock.post(f"{URL}/api/faces/train/delete", json={"success": True})
    await entry.runtime_data.faces.async_ask("front_door_doorbell")
    actions = phone[-1].data["data"]["actions"]
    assert [a["title"] for a in actions] == ["Alex", "Sam", "Someone else…"]  # three at most, "someone else" always there
    hass.bus.async_fire("mobile_app_notification_action", {"action": actions[-1]["action"], "reply_text": "No"})
    await hass.async_block_till_done()
    posted = [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    assert str(posted[-1][1]).endswith("/faces/train/delete") and posted[-1][2] == {"ids": [train]}


async def test_forgetting_off_and_names_only_from_chosen_cameras(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    hass.states.async_set("sensor.frigate_sam_last_camera", "None", {"friendly_name": "Frigate Sam Last Camera"})
    hass.states.async_set("camera.front_door_doorbell", "idle", {"friendly_name": "Front door doorbell"})
    entry = await _setup(hass, tmp_path, faces=True, face_cameras=["camera.front_door_doorbell"])
    assert "skipped" in await entry.runtime_data.faces.async_forget_old()
    assert not aioclient_mock.mock_calls  # off: Frigate isn't touched
    hass.states.async_set("sensor.frigate_sam_last_camera", "gate", {"friendly_name": "Frigate Sam Last Camera"})
    await hass.async_block_till_done()
    assert entry.runtime_data.faces.recent() == []  # the gate isn't chosen
    hass.states.async_set("sensor.frigate_sam_last_camera", "Front Door Doorbell", {"friendly_name": "Frigate Sam Last Camera"})
    await hass.async_block_till_done()
    assert [s["name"] for s in entry.runtime_data.faces.recent()] == ["Sam"]


async def test_h265_camera_uses_frigates_preview(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **WATCH)
    aioclient_mock.get(CLIP, content=b"\x00\x00\x00 ftypisom....hev1....")
    aioclient_mock.get(CLIP.replace("clip.mp4", "preview.mp4"), content=b"\x00\x00\x00 ftypisom avc1 preview")
    aioclient_mock.get(f"{URL}/api/events/ev1/snapshot-clean.webp", content=b"RIFF webp")
    ai = _ai(hass, {"summary": "A woman walked through the gate", "kind": "visitor", "worth": True})
    cw = entry.runtime_data.clipwatch
    cw._message(_review())
    await hass.async_block_till_done()
    assert [a["media_content_type"] for a in ai[0].data["attachments"]] == ["video/mp4", "image/webp"]
    assert "gate" in cw.hevc and cw.items[0]["summary"] == "A woman walked through the gate."
    assert not list((tmp_path / "sentient").glob("clipwatch_*"))


async def test_extras_refused_then_the_clip_alone(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **WATCH)
    aioclient_mock.get(CLIP, content=b"....hev1....")
    aioclient_mock.get(CLIP.replace("clip.mp4", "preview.mp4"), content=b"avc1 preview")
    aioclient_mock.get(f"{URL}/api/events/ev1/snapshot-clean.webp", content=b"RIFF webp")
    calls = []

    async def generate(call: ServiceCall):
        calls.append(call)
        if len(call.data["attachments"]) > 1:
            raise ValueError("Request contains an invalid argument.")
        return {"conversation_id": "x", "data": {"summary": "A man walked past", "kind": "passer-by", "worth": False}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    entry.runtime_data.clipwatch._message(_review())
    await hass.async_block_till_done()
    assert len(calls) == 2 and entry.runtime_data.clipwatch.items[0]["summary"] == "A man walked past."


async def test_forget_now_is_refused_when_off_and_admin_only(hass: HomeAssistant, aioclient_mock, tmp_path, hass_read_only_user) -> None:
    """check_now faces_forget never wipes Frigate's library with the default 0 hours, and needs an admin."""
    import pytest
    from homeassistant.core import Context
    from homeassistant.exceptions import HomeAssistantError, Unauthorized

    await _setup(hass, tmp_path, faces=True)  # face_forget_hours left at 0
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("sentient", "check_now", {"what": "faces_forget"}, blocking=True, return_response=True)
    assert not [c for c in aioclient_mock.mock_calls if c[0] == "POST"]
    with pytest.raises(Unauthorized):
        await hass.services.async_call("sentient", "check_now", {"what": "rain"}, blocking=True, return_response=True,
                                       context=Context(user_id=hass_read_only_user.id))


@pytest.mark.parametrize(("case", "expected"), [
    ("current", ["person-event"]),
    ("stale", []),
    ("other_object", []),
    ("ambiguous", []),
    ("frigate_source", []),
])
async def test_occupancy_fallback_matches_the_recording(hass, aioclient_mock, tmp_path, freezer, case, expected):
    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, tmp_path, **WATCH, clip_scope="all",
                         clip_source="frigate" if case == "frigate_source" else "sentient")
    sensor = "binary_sensor.gate_person_occupancy"
    hass.states.async_set(sensor, "on")
    began = dt_util.utcnow().timestamp()
    freezer.tick(timedelta(seconds=12))
    event = {"id": "person-event", "camera": "gate", "label": "person", "has_clip": True,
             "start_time": began - 1, "end_time": began + 12, "zones": ["Gate"]}
    records = [event]
    if case == "stale":
        records = [{**event, "start_time": began - 600, "end_time": began - 590}]
    elif case == "other_object":
        records = [{**event, "label": "cat"}]
    elif case == "ambiguous":
        records.append({**event, "id": "another-person"})
    aioclient_mock.get(f"{URL}/api/events", json=records)
    with patch.object(entry.runtime_data.clipwatch, "async_watch", AsyncMock()) as watch:
        hass.states.async_set(sensor, "off")
        await hass.async_block_till_done()
    assert [call.args[0]["id"] for call in watch.await_args_list] == expected


async def test_play_clip_link_suits_each_phone(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    """An iPhone can't play Frigate's mp4 from the notification proxy but plays its stream; Android, a phone
    that can't be told apart and an unnamed system keep the mp4."""
    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    for name, system in (("My iPhone", "iOS"), ("My Pixel", "Android"), ("Old Tablet", "")):
        MockConfigEntry(domain="mobile_app", title=name, data={"device_name": name, "os_name": system}).add_to_hass(hass)
    MockConfigEntry(domain="mobile_app", title="Spare", disabled_by=ConfigEntryDisabler.USER,
                    data={"device_name": "Spare Phone", "os_name": "iOS"}).add_to_hass(hass)
    entry = await _setup(hass, tmp_path, **WATCH, clip_notify="worth",
                         phone_apps=["notify.mobile_app_my_iphone", "notify.mobile_app_my_pixel",
                                     "notify.mobile_app_old_tablet", "notify.mobile_app_spare_phone",
                                     "notify.mobile_app_my_phone"])
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    _ai(hass, {"summary": "Someone tried the car doors", "kind": "suspicious", "worth": True})
    sent = {name: async_mock_service(hass, "notify", f"mobile_app_{name}")
            for name in ("my_iphone", "my_pixel", "old_tablet", "spare_phone", "my_phone")}
    entry.runtime_data.clipwatch._message(_review())
    await hass.async_block_till_done()
    link = {name: calls[-1].data["data"]["actions"][0]["uri"] for name, calls in sent.items()}
    assert link["my_iphone"] == "/api/frigate/notifications/ev1/gate/master.m3u8"
    mp4 = "/api/frigate/notifications/ev1/clip.mp4"
    assert link["my_pixel"] == link["old_tablet"] == link["spare_phone"] == link["my_phone"] == mp4
    assert all(calls[-1].data["data"]["image"] == "/api/frigate/notifications/ev1/thumbnail.jpg" for calls in sent.values())


def _summary_sensor(hass: HomeAssistant):
    from homeassistant.helpers import entity_registry as er

    entity_id = next(e.entity_id for e in er.async_get(hass).entities.values()
                     if e.unique_id.endswith("_camera_summaries"))
    return hass.states.get(entity_id)


async def test_summaries_sensor_shows_the_newest_per_camera_without_names(hass: HomeAssistant, aioclient_mock,
                                                                          tmp_path) -> None:
    """Sentient Vision: dashboards and automations read Frigate's summaries from one Sentient sensor."""
    entry = await _setup(hass, tmp_path, **{**WATCH, "clip_cameras": ["camera.gate", "camera.front_door"]},
                         clip_source="frigate", clip_whose=True)
    _ai(hass, {})
    assert _summary_sensor(hass).state == "unknown"  # watching, nothing seen yet
    cw = entry.runtime_data.clipwatch
    cw._message(_review(kind="genai", metadata={"shortSummary": "A courier left a parcel at the gate",
                                                 "potential_threat_level": 0}))
    await hass.async_block_till_done()
    door = json.loads(_review(kind="genai", camera="front_door", metadata={
        "shortSummary": "Someone tried the door handle", "potential_threat_level": 2}).payload)
    door["after"].update(id="rev2", data={**door["after"]["data"], "detections": ["ev2"]})
    cw._message(SimpleNamespace(payload=json.dumps(door)))
    await hass.async_block_till_done()
    state = _summary_sensor(hass)
    assert state.state == "Someone tried the door handle."
    latest = state.attributes["latest"]
    assert latest["gate"]["summary"] == "A courier left a parcel at the gate." and latest["gate"]["threat"] == 0
    assert latest["front_door"]["threat"] == 2 and latest["front_door"]["kind"] == "suspicious"
    assert latest["front_door"]["thumbnail"] == "/api/frigate/notifications/ev2/thumbnail.jpg"
    assert [i["camera"] for i in state.attributes["recent"]] == ["front_door", "gate"]
    assert "whose" not in str(state.attributes)  # who it probably was never goes on a dashboard
    entry.runtime_data.speech.guest_mode = True
    from custom_components.sentient.const import EVENT_MODE_CHANGED

    hass.bus.async_fire(EVENT_MODE_CHANGED, {"guest_mode": True})
    await hass.async_block_till_done()
    state = _summary_sensor(hass)
    assert state.state == "unknown" and state.attributes["recent"] == [] and state.attributes["guest_mode"]


async def test_summaries_sensor_is_unavailable_when_off_and_empties_on_forget(hass: HomeAssistant, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **WATCH, clip_source="frigate")
    cw = entry.runtime_data.clipwatch
    cw._message(_review(kind="genai", metadata={"shortSummary": "A van stopped at the gate", "potential_threat_level": 0}))
    await hass.async_block_till_done()
    assert _summary_sensor(hass).state == "A van stopped at the gate."
    from custom_components.sentient.privacy import forget_recent

    forget_recent(entry.runtime_data)
    await hass.async_block_till_done()
    assert _summary_sensor(hass).state == "unknown"
    hass.config_entries.async_update_entry(entry, options={**entry.data, "clip_watch": False})
    await hass.async_block_till_done()
    assert _summary_sensor(hass).state == "unavailable"


async def test_check_now_reads_frigates_summary_for_every_chosen_camera(hass: HomeAssistant, aioclient_mock,
                                                                         tmp_path) -> None:
    """Live 18 Dec: with Frigate's summaries chosen, "check now" still did Sentient's own AI look, and only on the
    first camera."""
    entry = await _setup(hass, tmp_path, **{**WATCH, "clip_cameras": ["camera.gate", "camera.front_door"]},
                         clip_source="frigate")
    ai = _ai(hass, {"summary": "should not be asked"})
    for camera, summary in (("gate", "A van stopped at the gate"), ("front_door", None)):
        review = json.loads(_review(camera=camera, metadata={"shortSummary": summary, "potential_threat_level": 0}
                                    if summary else None).payload)["after"]
        aioclient_mock.get(f"{URL}/api/review?cameras={camera}&limit=1", json=[{**review, "id": f"rev-{camera}"}])
    out = await hass.services.async_call(DOMAIN, "check_now", {"what": "clip_watch"}, blocking=True,
                                         return_response=True)
    assert not ai
    assert set(out["cameras"]) == {"gate", "front_door"}
    assert out["cameras"]["front_door"] == {"skipped": "no Frigate summary"}
    assert entry.runtime_data.clipwatch.items[0]["summary"].startswith("A van stopped at the gate")


@pytest.mark.parametrize("detections", [["ev1"], ["ev1", "ev2"], []])
async def test_review_summary_uses_exact_event_links_only(hass, tmp_path, detections):
    from custom_components.sentient.incidents import public_evidence
    from tests.test_popups import _tablet

    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    entry = await _setup(hass, tmp_path, **WATCH, clip_source="frigate", clip_notify="all",
                         clip_whose=True, security_incidents=True, tablet_popups=True)
    rt = entry.runtime_data
    ai = _ai(hass, {})
    phone = async_mock_service(hass, "notify", "mobile_app_my_phone")
    tablet = _tablet(hass)
    raw = json.loads(_review(metadata={"shortSummary": "A person walked past the gate",
                                      "potential_threat_level": 0}).payload)["after"]
    raw.update(start_time=dt_util.utcnow().timestamp() - 20, end_time=dt_util.utcnow().timestamp() - 8)
    raw["data"]["detections"] = detections
    with patch.object(rt.visitors, "summary_arrived") as visitor:
        result = await rt.clipwatch.async_watch(raw, frigate_summary=True)
        await hass.async_block_till_done()
    item = result["recorded"]
    assert not ai and len(phone) == len(tablet) == 1
    exact = len(detections) == 1
    expected = "/api/frigate/notifications/ev1/thumbnail.jpg" if exact else ""
    assert item["event_bound"] is exact and item["event"] == ("ev1" if exact else None)
    assert tablet[0].data["image"] == expected
    assert phone[0].data["data"].get("image", "") == expected
    assert ("actions" in phone[0].data["data"]) is exact
    assert rt.clipwatch.summaries()["recent"][0].get("thumbnail", "") == expected
    assert rt.screen.cards[0]["camera"] == ("camera.gate" if exact else None)
    assert next(row for row in rt.timeline.items if row["kind"] == "clip").get("event") == item["event"]
    evidence = next(row for incident in rt.incidents.items for row in incident["evidence"] if row["kind"] == "clip")
    assert evidence.get("event_id") == item["event"]
    assert evidence.get("_review_id") == (None if exact else "rev1")
    assert "_review_id" not in public_evidence(evidence)
    if exact:
        visitor.assert_called_once_with(item)
    else:
        visitor.assert_not_called()
        before = sum(len(i["evidence"]) for i in rt.incidents.items)
        rt.incidents.add("camera.gate", item["summary"], "clip", evidence="inferred",
                         when=dt_util.utcnow(), review_id="rev1")
        assert sum(len(i["evidence"]) for i in rt.incidents.items) == before

        # Older persisted summaries had a first event ID even when unbound.
        # Replaying their notification or reading their sensor must not revive it.
        item["event"] = "ev1"
        rt.clipwatch._notify(item, item["summary"])
        await hass.async_block_till_done()
        assert phone[-1].data["data"].get("image", "") == "" and "actions" not in phone[-1].data["data"]
        assert "thumbnail" not in rt.clipwatch.summaries()["recent"][0]
        item.pop("event_bound")
        assert "thumbnail" not in rt.clipwatch.summaries()["recent"][0]


@pytest.mark.parametrize("change", ["none", "exact_competitor", "other_source", "unverified", "other_time", "other_text"])
async def test_legacy_grouped_incident_link_is_hidden_only_with_matching_provenance(hass, tmp_path, change):
    from custom_components.sentient.frigate_source import camera_source, origin

    entry = await _setup(hass, tmp_path, **WATCH, security_incidents=True)
    rt = entry.runtime_data
    when = dt_util.utcnow() - timedelta(seconds=20)
    camera = "camera.gate"
    legacy = {"camera": "gate", "time": when.isoformat(), "event": "ev1",
              "summary": "A grouped review.", "event_bound": False,
              "origin": origin(camera_source(hass, camera))}
    rt.clipwatch.items = [legacy]
    if change == "exact_competitor":
        rt.clipwatch.items.append({**legacy, "event_bound": True})
    elif change == "other_source":
        legacy["origin"] = "0" * 64
    elif change == "unverified":
        legacy.pop("origin")
    elif change == "other_time":
        legacy["time"] = (when - timedelta(seconds=1)).isoformat()
    elif change == "other_text":
        legacy["summary"] = "Different description."
    # Reproduce the previous on-disk shape: first event ID erroneously stored
    # on a grouped clip's inferred incident row. Separate genuine detection
    # evidence for that event must still be available.
    incident = rt.incidents.add(camera, "A grouped review.", "clip", evidence="inferred", when=when, event_id="ev1")
    rt.incidents.add(camera, "Person reported", "event", when=when, event_id="ev1")
    before = [dict(e) for e in incident["evidence"]]
    evidence = rt.incidents.recent()[0]["evidence"]
    clip = next(row for row in evidence if row["kind"] == "clip")
    actual = next(row for row in evidence if row["kind"] == "event")
    assert clip["text"] == "A grouped review."
    assert clip["event_id"] == (None if change == "none" else "ev1")
    assert actual["event_id"] == "ev1"
    assert incident["evidence"] == before  # no historical data migration or mutation


@pytest.mark.parametrize("case", ["current", "grouped", "legacy_grouped", "other_source", "ambiguous", "disabled",
                                 "legacy_exact", "legacy_conflict"])
async def test_retained_clip_media_is_authorised_for_current_proxy(hass, tmp_path, hass_ws_client, case):
    from custom_components.sentient.frigate_source import camera_source, origin

    entry = await _setup(hass, tmp_path, **WATCH)
    rt = entry.runtime_data
    fingerprint = origin(camera_source(hass, "gate"))
    item = {"camera": "gate", "event": "ev1", "event_bound": True,
            "time": dt_util.utcnow().isoformat(), "summary": "Words retained.", "origin": fingerprint}
    rt.clipwatch.items = [item]
    if case == "grouped":
        item["event_bound"] = False
    elif case == "legacy_grouped":
        item.pop("event_bound")
    elif case == "other_source":
        item["origin"] = "old-source"
    elif case == "ambiguous":
        MockConfigEntry(domain="frigate", data={"url": "http://another:5000"}).add_to_hass(hass)
    elif case == "disabled":
        await hass.config_entries.async_set_disabled_by(
            hass.config_entries.async_entries("frigate")[0].entry_id, ConfigEntryDisabler.USER)
    elif case in ("legacy_exact", "legacy_conflict"):
        item.pop("origin")
        if case == "legacy_conflict":
            rt.clipwatch.items.append({**item, "origin": "old-source"})
    usable = case in ("current", "legacy_exact")
    result = rt.clipwatch.summaries()["recent"][0]
    assert result["summary"] == "Words retained."
    assert result.get("thumbnail") == ("/api/frigate/notifications/ev1/thumbnail.jpg" if usable else None)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "sentient/clips"})
    result = await client.receive_json()
    assert result["success"]
    row = result["result"]["items"][0]
    assert row["summary"] == "Words retained."
    assert row["clip"] == ("/api/frigate/notifications/ev1/clip.mp4" if usable else None)
    assert "clip" not in item  # a read-time link, never stored or assigned as new provenance
