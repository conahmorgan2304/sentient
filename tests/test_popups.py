"""Camera pop-ups on wall tablets: the doorbell and camera summaries show up as a card on Kiosk Satellite tablets.

Before this, the camera summaries only reached the timeline, the AI VISION page and the voice; nothing appeared on the
tablets when someone was at the gate or the door.
"""

import asyncio
import json
from datetime import timedelta
from unittest.mock import patch

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.util import dt as dt_util

from custom_components.sentient import popups
from tests.test_clipwatch import WATCH, _review, _setup as _clip_setup
from tests.test_visitors import _ai, _setup as _visitor_setup


def _tablet(hass: HomeAssistant, name: str = "ks_hallway_notification", fields=popups.FIELDS) -> list[ServiceCall]:
    """A Kiosk Satellite tablet's notification action, with the schema ESPHome registers."""
    calls: list[ServiceCall] = []

    async def handle(call: ServiceCall):
        calls.append(call)

    hass.services.async_register("esphome", name, handle, schema=vol.Schema({vol.Required(f): object for f in fields}))
    return calls


async def test_kiosk_tablets_are_found_by_their_notification_action(hass: HomeAssistant):
    _tablet(hass, "ks_upstairs_notification")
    _tablet(hass, "ks_hallway_notification")
    _tablet(hass, "plain_node_notification", fields={"message"})  # some other ESPHome action of that name
    _tablet(hass, "ks_hallway_announce", fields={"message", "url"})
    assert popups.tablets(hass) == ["ks_hallway_notification", "ks_upstairs_notification"]


async def test_a_doorbell_ring_pops_up_with_a_fresh_picture(hass: HomeAssistant):
    entry = await _visitor_setup(hass, tablet_popups=True)
    hass.states.async_set("camera.doorbell", "idle", {"friendly_name": "Front door"})
    hallway = _tablet(hass)
    _ai(hass, [{"kind": "delivery", "description": "A driver.", "parcel": False}])
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    assert len(hallway) == 1
    card = hallway[0].data
    assert card["message"] == "Someone's at the door." and card["title"] == "Front door"
    assert card["image"] == "/api/camera_proxy/camera.doorbell" and card["chime"] is False
    assert card["duration"] == 15 and set(card) == popups.FIELDS
    # the same press bouncing doesn't put up a second card
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("binary_sensor.doorbell", "off")
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    assert len(hallway) == 1
    assert entry.runtime_data.popups.sent[0]["tablets"] == ["ks_hallway_notification"]


async def test_off_by_default_and_a_walk_past_is_not_a_ring(hass: HomeAssistant):
    await _visitor_setup(hass)
    hallway = _tablet(hass)
    _ai(hass, [{"kind": "delivery", "description": "A driver.", "parcel": False}])
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    assert hallway == []
    hass.states.async_set("binary_sensor.porch_person", "on", {"device_class": "occupancy"})
    assert not popups.is_bell(hass, "binary_sensor.porch_person")
    assert not popups.is_bell(hass, "binary_sensor.doorbell", ["binary_sensor.doorbell"])  # a doorstep zone
    assert popups.is_bell(hass, "binary_sensor.doorbell") and popups.is_bell(hass, "event.doorbell_ring")


async def test_a_frigate_summary_pops_up_with_what_frigate_saw(hass: HomeAssistant, tmp_path):
    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    entry = await _clip_setup(hass, tmp_path, **WATCH, clip_source="frigate", tablet_popups=True)
    hallway = _tablet(hass)
    upstairs = _tablet(hass, "ks_upstairs_notification")
    review = json.loads(_review(metadata={"shortSummary": "A person in a dark coat tried the gate",
                                          "potential_threat_level": 1}).payload)["after"]
    # test_clipwatch's START is fixed when that module is imported, which can be over the 10 minutes a pop-up stays
    # fresh by the time this runs in a long single-process run (the 1.69.0 release job failed that way).
    review["start_time"] = dt_util.utcnow().timestamp() - 30
    review["end_time"] = review["start_time"] + 12
    out = await entry.runtime_data.clipwatch.async_watch(review, frigate_summary=True)
    await hass.async_block_till_done()
    assert "recorded" in out
    assert len(hallway) == len(upstairs) == 1
    card = hallway[0].data
    assert card["message"] == "A person in a dark coat tried the gate."
    assert card["title"].startswith("Gate · ") and card["type"] == "warning" and card["icon"] == "mdi:cctv"
    assert card["image"] == "/api/frigate/notifications/ev1/thumbnail.jpg"


async def test_an_old_or_ordinary_summary(hass: HomeAssistant):
    from custom_components.sentient.popups import Popups

    hallway = _tablet(hass)
    hass.states.async_set("camera.gate", "idle", {"friendly_name": "Gate"})
    shown = Popups(hass, {"tablet_popups": True}, lambda: None)
    old = (dt_util.utcnow() - timedelta(minutes=30)).isoformat()
    assert not shown.clip({"time": old, "camera": "gate", "summary": "A van.", "kind": "visitor"})
    now = dt_util.utcnow().isoformat()
    assert shown.clip({"time": now, "camera": "gate", "summary": "A van stopped.", "kind": "visitor", "threat": 0})
    await hass.async_block_till_done()
    assert hallway[0].data["type"] == "info" and hallway[0].data["image"] == ""
    # Legacy grouped rows retained their first detection ID. It is not a link.
    assert shown.clip({"time": now, "camera": "gate", "summary": "Two people passed.",
                       "kind": "visitor", "event": "ev1", "event_bound": False})
    await hass.async_block_till_done()
    assert hallway[-1].data["image"] == ""
    assert not Popups(hass, {}, lambda: None).clip({"time": now, "camera": "gate", "summary": "A van."})


async def test_one_tablet_offline_doesnt_stop_the_other(hass: HomeAssistant):
    from custom_components.sentient.popups import Popups

    async def broken(call):
        raise RuntimeError("tablet asleep")

    hass.services.async_register("esphome", "ks_aaa_notification", broken,
                                 schema=vol.Schema({vol.Required(f): object for f in popups.FIELDS}))
    upstairs = _tablet(hass, "ks_upstairs_notification")
    hass.states.async_set("camera.doorbell", "idle", {"friendly_name": "Front door"})
    assert Popups(hass, {"tablet_popups": True}, lambda: None).ring("binary_sensor.doorbell", "camera.doorbell")
    await hass.async_block_till_done()
    assert len(upstairs) == 1


def _receipt_tablet(hass, name, *, pause=None, card_id=7):
    calls, dismissed = [], []

    async def show(call):
        calls.append(call)
        if pause is not None:
            await pause.wait()
        return {"id": card_id}

    async def dismiss(call):
        dismissed.append(call.data["id"])

    hass.services.async_register("esphome", name, show,
        schema=vol.Schema({vol.Required(f): object for f in popups.FIELDS}),
        supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register("esphome", f"{name}_dismiss", dismiss)
    return calls, dismissed


async def test_live_camera_reservation_targets_one_tablet_and_keeps_future_popups(hass):
    entry = await _visitor_setup(hass, tablet_popups=True)
    shown = entry.runtime_data.popups
    hall, hall_dismissed = _receipt_tablet(hass, "hall_notification")
    upstairs, up_dismissed = _receipt_tablet(hass, "up_notification")
    with patch.object(popups, "monotonic", return_value=100) as clock:
        assert shown.ring("first", None)
        await hass.async_block_till_done()
        await hass.services.async_call("sentient", "reserve_tablet_camera", {
            "tablets": ["esphome.hall_notification"], "seconds": 30,
        }, blocking=True)
        assert hall_dismissed == [7] and up_dismissed == []
        assert shown.ring("second", None)
        await hass.async_block_till_done()
        assert len(hall) == 1 and len(upstairs) == 2
        clock.return_value = 120
        await shown.async_reserve(["hall_notification"], 30)
        clock.return_value = 135
        assert shown.ring("third", None)
        await hass.async_block_till_done()
        assert len(hall) == 1 and len(upstairs) == 3
        clock.return_value = 151
        assert shown.ring("fourth", None)
        await hass.async_block_till_done()
        assert len(hall) == 2 and len(upstairs) == 4


async def test_live_view_reservation_dismisses_a_card_already_in_flight(hass):
    ready = asyncio.Event()
    service = "hall_notification"
    sent, dismissed = _receipt_tablet(hass, service, pause=ready)
    shown = popups.Popups(hass, {"tablet_popups": True}, lambda: None)
    assert shown.ring("first", None)
    async with asyncio.timeout(2):
        while not sent:
            await asyncio.sleep(0)
    task = hass.async_create_task(shown.async_reserve([service], 30))
    async with asyncio.timeout(2):
        while not shown._busy(service):
            await asyncio.sleep(0)
    assert not shown.ring("second", None)
    ready.set()
    await task
    await hass.async_block_till_done()
    assert dismissed == [7]


async def test_a_clear_all_or_expired_card_id_is_never_dismissed(hass):
    _sent, dismissed = _receipt_tablet(hass, "hall_notification")
    _invalid, invalid_dismissed = _receipt_tablet(hass, "other_notification", card_id=0)
    shown = popups.Popups(hass, {"tablet_popups": True}, lambda: None)
    with patch.object(popups, "monotonic", return_value=100) as clock:
        assert shown.ring("first", None)
        await hass.async_block_till_done()
        await shown.async_reserve(["other_notification"], 30)
        clock.return_value = 116
        await shown.async_reserve(["hall_notification"], 30)
    assert dismissed == invalid_dismissed == []

async def test_snapshot_duration_can_be_changed_in_settings(hass, hass_ws_client):
    entry = await _visitor_setup(hass, tablet_popups=True)
    service = "hall_notification"
    sent, dismissed = _receipt_tablet(hass, service)
    ws = await hass_ws_client(hass)
    key = popups.CONF_POPUP_SECONDS
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    result = (await ws.receive_json())["result"]
    assert result["data"][key] == 15
    assert result["depends"][key] == popups.CONF_POPUPS
    assert result["labels"][key] == "Snapshot pop-up duration"
    for request_id, seconds, valid in ((2, 4, False), (3, 121, False), (4, 45, True)):
        await ws.send_json({"id": request_id, "type": "sentient/settings/save", "group": "screen",
                            "data": {key: seconds}})
        response = await ws.receive_json()
        assert response["success"] is valid, response
    await hass.async_block_till_done()
    assert entry.options[key] == 45
    shown = entry.runtime_data.popups
    with patch.object(popups, "monotonic", return_value=100) as clock:
        assert shown.ring("first", None)
        await hass.async_block_till_done()
        assert sent[0].data["duration"] == 45
        clock.return_value = 116
        await shown.async_reserve([service], 30)
        assert dismissed == [7]
        assert shown._busy(service)
        clock.return_value = 146
        assert not shown._busy(service)
