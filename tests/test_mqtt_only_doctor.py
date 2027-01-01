"""Doctor must distinguish a live MQTT-only Frigate feed from a retained broker claim."""
import json
from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.frigate_health import STALE_AFTER


@pytest.mark.parametrize(("case", "expected"), [
    ("live_stats", "camera_source_offline"), ("live_event", "camera_source_offline"),
    ("retained_offline", None), ("retained_stats", None), ("retained_event", None),
    ("offline_only", None), ("wrong_camera", None), ("zero_rates", None), ("malformed_rates", None),
    ("old_event", None), ("expired", None), ("recovered", None), ("wrong_topic", None),
    ("disabled_frigate", None), ("ignored_frigate", None), ("broker_changed", None),
    ("camera_removed", None), ("health_disabled", None), ("feed_missing", "camera_event_feed_missing"),
])
async def test_mqtt_only_doctor_requires_fresh_positive_same_source(hass: HomeAssistant, hass_ws_client, mqtt_mock,
                                                            freezer, case, expected):
    hass.states.async_set("camera.drive", "idle")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        "security_event_evidence": True, "frigate_pipeline_health": True, "clip_cameras": ["camera.drive"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    rt = entry.runtime_data
    assert not hass.config_entries.async_entries("frigate")
    assert len(rt.frigate_health._subscriptions) == 3 and rt.security_events._unsub is not None

    async def fire(topic, payload, retain=False):
        async_fire_mqtt_message(hass, topic, payload if isinstance(payload, str) else json.dumps(payload), retain=retain)
        await hass.async_block_till_done()

    stats = {"cameras": {"drive": {"camera_fps": 5, "process_fps": 5}}}
    if case in {"live_event", "retained_event", "old_event"}:
        now = dt_util.utcnow().timestamp()
        when = now - 3600 if case == "old_event" else now - 10
        await fire("frigate/events", {"type": "end", "after": {"id": "sample", "label": "person", "camera": "drive",
                   "start_time": when, "end_time": when + 1}}, retain=case == "retained_event")
    elif case == "wrong_camera":
        await fire("frigate/stats", {"cameras": {"other": {"camera_fps": 5, "process_fps": 5}}})
    elif case == "zero_rates":
        await fire("frigate/stats", {"cameras": {"drive": {"camera_fps": 0, "process_fps": 0}}})
    elif case == "malformed_rates":
        await fire("frigate/stats", {"cameras": {"drive": {"camera_fps": True, "process_fps": True}}})
    elif case != "offline_only":
        await fire("other/stats" if case == "wrong_topic" else "frigate/stats", stats, retain=case == "retained_stats")

    if case == "disabled_frigate":
        MockConfigEntry(domain="frigate", disabled_by=ConfigEntryDisabler.USER).add_to_hass(hass)
    elif case == "ignored_frigate":
        MockConfigEntry(domain="frigate", source="ignore").add_to_hass(hass)
    elif case == "broker_changed":
        mqtt_entry, = hass.config_entries.async_entries("mqtt")
        freezer.tick(timedelta(seconds=1))
        hass.config_entries.async_update_entry(mqtt_entry, title="Changed broker")
    elif case == "camera_removed":
        hass.states.async_remove("camera.drive")

    if case == "feed_missing":
        rt.security_events._unsub()
        rt.security_events._unsub = None
    else:
        await fire("frigate/available", "stopped" if case == "live_event" else "offline",
                   retain=case == "retained_offline")
    if case == "expired":
        freezer.tick(STALE_AFTER + timedelta(seconds=1))
    elif case == "recovered":
        # Clock is frozen: a later positive report of the same timestamp must
        # still contradict the offline report received just before it.
        await fire("frigate/stats", stats)
    elif case == "health_disabled":
        rt.frigate_health.configure({})

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/doctor"})
    result = (await ws.receive_json())["result"]
    rows = [row for row in result["rows"] if row["name"] == "Camera history"]
    assert [row["code"] for row in rows] == ([expected] if expected else [])
    if expected == "camera_source_offline":
        assert "Frigate reported" in rows[0]["detail"]
        assert "camera.drive" not in str(rows)  # no private camera names in advice


async def test_background_headroom_honours_proven_mqtt_only_frigate_even_after_feed_goes_stale(hass, mqtt_mock, freezer):
    from custom_components.sentient.background_trial import resources_ready

    hass.states.async_set("camera.drive", "idle")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        "security_event_evidence": True, "frigate_pipeline_health": True, "clip_cameras": ["camera.drive"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    rt = entry.runtime_data
    assert not hass.config_entries.async_entries("frigate")
    assert resources_ready(hass, rt)  # No verified Frigate source in a generic MQTT setup.
    body = {"cameras": {"drive": {"camera_fps": 5, "process_fps": 5, "skipped_fps": 0}},
            "cpu_usages": {"frigate.full_system": {"cpu": "20"}}, "gpu_usages": {"intel": {"gpu": "15%"}}}

    async def fire(topic, payload, retain=False):
        async_fire_mqtt_message(hass, topic, payload if isinstance(payload, str) else json.dumps(payload), retain=retain)
        await hass.async_block_till_done()

    await fire("frigate/stats", body, retain=True)
    await fire("frigate/available", "offline", retain=True)
    assert resources_ready(hass, rt)  # Retained broker messages are not proof of use.
    await fire("frigate/available", "online")
    await fire("frigate/stats", body)
    assert resources_ready(hass, rt)
    await fire("frigate/available", "offline")
    assert not resources_ready(hass, rt)
    await fire("frigate/available", "online")
    await fire("frigate/stats", body)
    assert resources_ready(hass, rt)
    freezer.tick(STALE_AFTER + timedelta(seconds=1))
    assert not resources_ready(hass, rt)
    # Even unrelated events pruning recent evidence must not forget a known feed.
    await fire("frigate/events", {"type": "end", "after": {"id": "ignored"}})
    assert not resources_ready(hass, rt)
    await fire("frigate/stats", body)
    assert resources_ready(hass, rt)
    hass.states.async_remove("camera.drive")
    assert resources_ready(hass, rt)  # The only known camera was removed.
