"""Appliance discovery and speaker exclusions during state and registry events."""

import asyncio
from collections import Counter
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient.appliances import Appliances
from custom_components.sentient.notice import Noticer
from custom_components.sentient.presence import ActivityTracker, is_presence
from tests.test_selfcheck import _setup


def device(hass, name):
    owner = MockConfigEntry(domain="demo")
    owner.add_to_hass(hass)
    return dr.async_get(hass).async_get_or_create(config_entry_id=owner.entry_id, identifiers={("demo", name)})


@pytest.mark.parametrize("with_appliance", [False, True])
async def test_unrelated_startup_burst_skips_global_discovery(hass, monkeypatch, with_appliance):
    registry = er.async_get(hass)
    for index in range(50):
        hass.states.async_set(f"sensor.telemetry_{index}", "100", {"unit_of_measurement": "W"})
    if with_appliance:
        washer = device(hass, "washer")
        entry = registry.async_get_or_create("sensor", "demo", "machine", device_id=washer.id,
                                              suggested_object_id="washing_machine_power")
        hass.states.async_set(entry.entity_id, "0", {"unit_of_measurement": "W"})
    options = {"appliances": [], "appliance_announce": False, "chattiness": "normal", "notice_entities": ["sensor.telemetry_0"]}
    app = Appliances(hass, "discovery", options, lambda: None)
    tracker = ActivityTracker(hass, options)
    notice = Noticer(hass, options, SimpleNamespace(mutes=None), None, None)
    notice.async_start()
    app.async_listen()
    notice.skip = app.handles
    await tracker.async_start()
    assert len(app.handled()) == int(with_appliance)

    calls = Counter()
    states = type(hass.states).async_all
    values = type(registry.entities).values
    entries = er.async_entries_for_device

    def count_states(collection, domain=None):
        if collection is hass.states and domain in ("vacuum", "sensor"):
            calls["state discovery"] += 1
        return states(collection, domain)

    def count_entries(collection):
        if collection is registry.entities:
            calls["registry discovery"] += 1
        return values(collection)

    def count_devices(*args, **kwargs):
        calls["device grouping"] += 1
        return entries(*args, **kwargs)

    monkeypatch.setattr(type(hass.states), "async_all", count_states)
    monkeypatch.setattr(type(registry.entities), "values", count_entries)
    monkeypatch.setattr(er, "async_entries_for_device", count_devices)
    try:
        for index in range(50):
            hass.states.async_set("sensor.telemetry_0", "100", {"unit_of_measurement": "W", "sample": index})
            hass.states.async_set(f"sensor.fresh_{index}", "0", {"unit_of_measurement": "W"})
            registry.async_get_or_create("sensor", "demo", f"fresh_{index}", suggested_object_id=f"fresh_{index}")
        assert len(app.handled()) == int(with_appliance)
        assert not calls and not notice._pending
        await app.async_start()
        hass.states.async_set("sensor.telemetry_0", "100", {"unit_of_measurement": "W", "sample": "after setup"})
        assert not calls
    finally:
        tracker.async_stop()
        notice.async_stop()
        app.async_stop()

    hass.states.async_set("vacuum.after_unload", "cleaning")
    hass.states.async_set("binary_sensor.after_unload", "on", {"device_class": "motion"})
    registry.async_get_or_create("binary_sensor", "demo", "after_unload", suggested_object_id="after_unload")
    assert not app.running and tracker.last_active("binary_sensor.after_unload") is None
    assert not calls


async def test_appliance_unload_while_store_is_loading(hass, monkeypatch):
    app = Appliances(hass, "discovery", {}, lambda: None)
    loading, loaded = asyncio.Event(), asyncio.Event()

    async def load():
        loading.set()
        await loaded.wait()
        return {"running": {"vacuum.robot": dt_util.utcnow().isoformat()}}

    monkeypatch.setattr(app._store, "async_load", load)
    task = hass.async_create_task(app.async_start())
    await loading.wait()
    app.async_stop()
    loaded.set()
    await task
    hass.states.async_set("vacuum.robot", "cleaning")
    assert not app.running and not app._unsubs


async def test_discovery_tracks_live_metadata_and_manual_fallback(hass):
    options = {"appliances": ["switch.appliance"]}
    app = Appliances(hass, "discovery", options, lambda: None)
    await app.async_start()
    try:
        sensor = "sensor.circuit"
        hass.states.async_set(sensor, "0", {"friendly_name": "Kitchen circuit", "unit_of_measurement": "W"})
        assert app.watched() == []
        hass.states.async_set(sensor, "0", {"friendly_name": "Dishwasher circuit", "unit_of_measurement": "W"})
        assert app.watched() == [sensor]
        hass.states.async_set(sensor, "0", {"friendly_name": "Dishwasher circuit", "unit_of_measurement": "Wh"})
        assert app.watched() == []
        hass.states.async_set(sensor, "0", {"friendly_name": "Dishwasher circuit", "device_class": "power"})
        assert app.watched() == [sensor]
        hass.states.async_set(sensor, "0", {"friendly_name": "Dishwasher circuit", "unit_of_measurement": "kW"})
        hass.states.async_set("vacuum.robot", "docked")
        assert app.watched() == ["vacuum.robot", sensor]
        hass.states.async_set("switch.appliance", "unavailable")
        assert app.watched() == ["switch.appliance"]
        hass.states.async_remove("switch.appliance")
        assert app.watched() == ["vacuum.robot", sensor]
        hass.states.async_remove(sensor)
        hass.states.async_remove("vacuum.robot")
        assert app.watched() == []
        hass.states.async_set(sensor, "0", {"friendly_name": "Spülmaschine", "unit_of_measurement": "W"})
        assert app.watched() == []
        options["appliance_names"] = "Spülmaschine"
        assert app.watched() == [sensor]
        hass.states.async_set("switch.appliance", "off")
        assert app.watched() == ["switch.appliance"]
        options["appliances"].clear()
        assert app.watched() == [sensor]
    finally:
        app.async_stop()


async def test_handled_device_membership_tracks_registry_edits(hass):
    registry = er.async_get(hass)
    first, second = device(hass, "first"), device(hass, "second")
    chosen = "switch.appliance"
    app = Appliances(hass, "discovery", {"appliances": [chosen]}, lambda: None)
    await app.async_start()
    try:
        registry.async_get_or_create("switch", "demo", "appliance", suggested_object_id="appliance")
        hass.states.async_set(chosen, "off")
        assert app.handled() == {chosen}
        registry.async_update_entity(chosen, device_id=first.id)
        assert app.handled() == {chosen}
        attached = registry.async_get_or_create("sensor", "demo", "attached", device_id=first.id)
        assert app.handled() == {chosen, attached.entity_id}
        registry.async_remove(attached.entity_id)
        spare = registry.async_get_or_create("sensor", "demo", "member", device_id=second.id)
        assert app.handled() == {chosen}
        registry.async_update_entity(spare.entity_id, device_id=first.id)
        assert app.handled() == {chosen, spare.entity_id}
        renamed = registry.async_update_entity(spare.entity_id, new_entity_id="sensor.renamed")
        assert app.handled() == {chosen, renamed.entity_id}
        registry.async_update_entity(renamed.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
        assert app.handled() == {chosen}
        registry.async_update_entity(renamed.entity_id, disabled_by=None)
        assert app.handled() == {chosen, renamed.entity_id}
        registry.async_update_entity(chosen, device_id=second.id)
        assert app.handled() == {chosen}
        registry.async_update_entity(chosen, device_id=first.id)
        assert app.handled() == {chosen, renamed.entity_id}
        registry.async_remove(renamed.entity_id)
        assert app.handled() == {chosen}
    finally:
        app.async_stop()


async def test_noticer_sees_same_event_and_appliance_learns_with_speech_off(hass, freezer):
    entity = "sensor.circuit"
    entry = await _setup(hass, appliance_announce=False, notice_entities=[entity], chattiness="normal")
    runtime = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    start = dt_util.utcnow()
    hass.states.async_set(entity, "0", {"unit_of_measurement": "W", "friendly_name": "Power circuit"})
    assert entity not in runtime.appliances.watched()
    attrs = {"unit_of_measurement": "W", "friendly_name": "Dishwasher circuit"}
    hass.states.async_set(entity, "100", attrs)
    assert runtime.appliances.handled() == {entity}
    assert not runtime.noticer._pending and entity in runtime.appliances.running
    freezer.move_to(start + timedelta(minutes=2))
    hass.states.async_set(entity, "0", attrs)
    freezer.move_to(start + timedelta(minutes=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert runtime.appliances.runs[entity] == [2.0]
    assert any(row["kind"] == "appliance" for row in runtime.timeline.items)
    assert not said


async def test_speaker_exclusions_use_current_association_and_state_class(hass):
    registry = er.async_get(hass)
    speaker = device(hass, "speaker")
    mic = registry.async_get_or_create("assist_satellite", "demo", "mic", device_id=speaker.id)
    speaking = registry.async_get_or_create("binary_sensor", "demo", "speaking")
    entity_id = speaking.entity_id
    hass.states.async_set(entity_id, "on", {"device_class": "presence"})
    assert is_presence(hass, hass.states.get(entity_id))
    registry.async_update_entity(entity_id, device_id=speaker.id)
    assert not is_presence(hass, hass.states.get(entity_id))
    hass.states.async_set(entity_id, "on", {"device_class": "motion"})
    assert is_presence(hass, hass.states.get(entity_id))
    hass.states.async_set(entity_id, "on", {"device_class": "occupancy"})
    assert not is_presence(hass, hass.states.get(entity_id))
    player = registry.async_get_or_create("media_player", "demo", "second_speaker", device_id=speaker.id)
    registry.async_remove(mic.entity_id)
    assert not is_presence(hass, hass.states.get(entity_id))
    registry.async_remove(player.entity_id)
    assert is_presence(hass, hass.states.get(entity_id))


@pytest.mark.parametrize("idle", [
    "Ready To Start", "No Program", "ready_to_start", "no_program",  # Electrolux (#518)
    "inactive", "delayedstart",  # Home Connect
    "not_running", "program_ended", "programmed", "waiting_to_start",  # Miele
    "stop", "finish",  # SmartThings
])
async def test_idle_wording_is_not_a_run_and_ends_one(hass, freezer, idle):
    entity = "sensor.oven_status"
    app = Appliances(hass, "idle", {"appliances": [entity]}, lambda: None)
    hass.states.async_set(entity, "off")
    await app.async_start()
    try:
        hass.states.async_set(entity, idle)
        assert entity not in app.running
        hass.states.async_set(entity, "Running")
        assert entity in app.running
        freezer.tick(timedelta(minutes=40))
        hass.states.async_set(entity, idle)
        assert entity not in app.running
        assert app.runs[entity] == [40.0]
    finally:
        app.async_stop()


@pytest.mark.parametrize("gap", ["pause", "paused", "not_connected"])
async def test_a_gap_partway_through_is_the_same_run(hass, freezer, gap):
    entity = "sensor.oven_status"
    app = Appliances(hass, "gap", {"appliances": [entity]}, lambda: None)
    hass.states.async_set(entity, "off")
    await app.async_start()
    try:
        hass.states.async_set(entity, "in_use")
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(entity, gap)
        assert entity in app.running and entity not in app.runs
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(entity, "in_use")
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(entity, "program_ended")
        assert entity not in app.runs  # completion is still reported, but the interrupted duration is unverified
        assert app.last[entity]["minutes"] is None
    finally:
        app.async_stop()


async def test_a_restart_clears_a_false_run_without_learning_it(hass, hass_storage):
    entity = "sensor.oven_status"
    hass_storage["sentient.old.appliances"] = {"version": 1, "key": "sentient.old.appliances", "data": {
        "runs": {}, "running": {entity: "2026-12-01T00:00:00+00:00"}, "last": {}, "stuck": {}}}
    hass.states.async_set(entity, "no_program")
    app = Appliances(hass, "old", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        assert not app.running and not app.runs
    finally:
        app.async_stop()
