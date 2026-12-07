"""Current Frigate labels stay tied to an exact source, camera and tracked object."""
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.frigate_labels import CONF_FRIGATE_LABELS, FRESH_SECONDS, frigate_sources
from tests.test_websocket import _setup


def _setup_sources(hass, *prefixes):
    hass.data.setdefault("frigate", {})
    entities = er.async_get(hass)
    configured = []
    for idx, prefix in enumerate(prefixes):
        source = MockConfigEntry(domain="frigate", state=ConfigEntryState.LOADED, title=prefix)
        source.add_to_hass(hass)
        hass.data["frigate"][source.entry_id] = {"config": {"mqtt": {"enabled": True, "topic_prefix": prefix}}}
        camera = entities.async_get_or_create(
            "camera", "frigate", f"{source.entry_id}:camera:drive", config_entry=source,
            suggested_object_id=f"drive_{idx}", original_name="Drive",
        )
        hass.states.async_set(camera.entity_id, "recording", {"friendly_name": f"Drive {idx}"})
        configured.append((source, camera.entity_id))
    return configured


def _message(track, *, kind="update", camera="drive", label=None, plate=None, object_type="car", when=None,
             false_positive=False, retained=False, end=None):
    captured = when if when is not None else dt_util.utcnow().timestamp()
    return SimpleNamespace(retain=retained, payload=json.dumps({"type": kind, "after": {
        "camera": camera, "id": track, "label": object_type, "sub_label": label, "recognized_license_plate": plate,
        "false_positive": false_positive, "frame_time": captured, "end_time": end,
    }}))


async def test_two_cars_leave_independently_via_mqtt_and_admin_ws(hass, hass_ws_client, freezer):
    await _setup(hass)
    (left, left_cam), (right, right_cam) = _setup_sources(hass, "left", "right")
    mqtt_entry = MockConfigEntry(domain="mqtt")
    mqtt_entry.add_to_hass(hass)
    event_callbacks = {}
    close = Mock()
    broker = Mock(return_value=Mock())

    async def subscribe(_hass, topic, callback):
        event_callbacks[topic] = callback
        return close if not topic.startswith("frigate/") else Mock()

    async def send_event(topic, message):
        freezer.tick(timedelta(seconds=1))
        event_callbacks[topic](message() if callable(message) else message)
        await hass.async_block_till_done()

    ws = await hass_ws_client(hass)

    async def send_ws(request):
        request_id = getattr(send_ws, "num", 0) + 1
        send_ws.num = request_id
        await ws.send_json({"id": request_id, **request})
        response = await ws.receive_json()
        assert response["success"], response
        return response["result"]

    async def rows():
        response = await send_ws({"type": "sentient/security/frigate_labels"})
        assert response["enabled"]
        return {c["camera"]: [(x["label"], x["plate"]) for x in c["tracks"]] for c in response["cameras"]}

    with (
        patch("homeassistant.components.mqtt.async_wait_for_mqtt_client", AsyncMock(return_value=True)),
        patch("homeassistant.components.mqtt.async_subscribe", side_effect=subscribe),
        patch("homeassistant.components.mqtt.async_subscribe_connection_status", broker),
        patch("custom_components.sentient.frigate_labels.async_should_expose", return_value=True),
    ):
        assert (await send_ws({"type": "sentient/security/frigate_labels"})) == {"enabled": False}
        assert await send_ws({"type": "sentient/settings/save", "group": "camsec", "data": {CONF_FRIGATE_LABELS: True}})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert {topic for topic in event_callbacks if not topic.startswith("frigate/")} == {
            "left/available", "left/events", "right/available", "right/events",
        }
        assert frigate_sources(hass) == {"left": left.entry_id, "right": right.entry_id}
        await send_event("left/events", lambda: _message("same", kind="new", label=["Blue car", .94]))
        await send_event("left/events", lambda: _message("second", kind="new", plate="TEST 123"))
        await send_event("right/events", lambda: _message("same", kind="new", plate="TEST 456"))
        assert await rows() == {left_cam: [(None, "TEST 123"), ("Blue car", None)], right_cam: [(None, "TEST 456")]}
        await send_event("left/events", lambda: _message("same"))
        assert (await rows())[left_cam][0] == ("Blue car", None)

        await send_event("left/events", lambda: _message("same", kind="end",
                         when=dt_util.utcnow().timestamp() - FRESH_SECONDS - 1,
                         end=dt_util.utcnow().timestamp()))
        await send_event("left/events", lambda: _message("same", label=["Blue car", .94]))
        assert await rows() == {left_cam: [(None, "TEST 123")], right_cam: [(None, "TEST 456")]}
        await send_event("left/available", SimpleNamespace(payload="offline", retain=False))
        assert await rows() == {left_cam: [], right_cam: [(None, "TEST 456")]}
        await send_event("left/events", lambda: _message("third", label=["Wrong", .99]))
        assert await rows() == {left_cam: [], right_cam: [(None, "TEST 456")]}

        freezer.tick(timedelta(seconds=FRESH_SECONDS + 1))
        assert await rows() == {left_cam: [], right_cam: []}
        await send_ws({"type": "sentient/settings/save", "group": "camsec", "data": {CONF_FRIGATE_LABELS: False}})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert (await send_ws({"type": "sentient/security/frigate_labels"})) == {"enabled": False}
        assert close.call_count == 4


async def test_untrusted_and_stale_events_never_prolong_a_label(hass, hass_admin_user, freezer):
    from custom_components.sentient.frigate_labels import FrigateLabels

    (source, camera), = _setup_sources(hass, "known")
    guest = False
    monitor = FrigateLabels(hass, lambda: guest)
    monitor.options = {CONF_FRIGATE_LABELS: True}
    monitor._sources = {"known": source.entry_id}

    def send(message, suffix="events"):
        monitor._receive(source.entry_id, suffix, message.payload, message.retain)

    with patch("custom_components.sentient.frigate_labels.async_should_expose", return_value=True) as exposure:
        now = dt_util.utcnow().timestamp()
        send(_message("sample", retained=True, label="Retained"))
        send(_message("sample", false_positive=True, label="False"))
        send(_message("sample", when=now - FRESH_SECONDS - 1, label="Old"))
        send(_message("sample", label="Unconfirmed"), "tracked_object_update")
        send(_message("sample", when=now + 400, label="Future"))
        assert monitor.report(hass_admin_user)["cameras"][0]["tracks"] == []
        send(_message("sample", when=now, object_type="person"))
        send(_message("sample", when=now, label=["Accepted", .92], plate="NOT A PLATE", object_type="person"))
        freezer.tick(timedelta(seconds=90))
        send(_message("sample", when=now, label="Duplicate", object_type="person"))
        assert monitor.report(hass_admin_user)["cameras"][0]["tracks"][0]["label"] == "Accepted"
        assert monitor.report(hass_admin_user)["cameras"][0]["tracks"][0]["plate"] is None
        exposure.return_value = False
        assert monitor.report(hass_admin_user)["cameras"] == []
        exposure.return_value = True
        denied = SimpleNamespace(is_active=True, is_admin=True,
                                 permissions=SimpleNamespace(check_entity=lambda *_: False))
        assert monitor.report(denied)["cameras"] == []
        guest = True
        assert monitor.report(hass_admin_user) == {"enabled": False}
        guest = False
        freezer.tick(timedelta(seconds=91))
        assert monitor.report(hass_admin_user)["cameras"] == [{"camera": camera, "name": "Drive 0", "tracks": []}]
        send(_message("other", label="New"))
        monitor.clear()
        assert monitor.report(hass_admin_user)["cameras"][0]["tracks"] == []


async def test_guest_and_unauthorised_websocket_clients_cannot_retrieve_labels(hass, hass_ws_client, hass_read_only_access_token):
    entry = await _setup(hass)
    entry.runtime_data.frigate_labels.options = {CONF_FRIGATE_LABELS: True}
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    await ws.send_json({"id": 1, "type": "sentient/security/frigate_labels"})
    response = await ws.receive_json()
    assert not response["success"] and response["error"]["code"] == "unauthorized"
    admin = await hass_ws_client(hass)
    entry.runtime_data.speech.guest_mode = True
    await admin.send_json({"id": 1, "type": "sentient/security/frigate_labels"})
    assert (await admin.receive_json())["result"] == {"enabled": False}


async def test_reused_mqtt_prefix_is_ambiguous(hass):
    _setup_sources(hass, "same", "same")
    assert frigate_sources(hass) == {}
