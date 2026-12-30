"""Legacy depletion estimates must never inherit a different source's percentage history."""
from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.sentient.watchdog import Watchdog

ATTRS = {"device_class": "battery", "unit_of_measurement": "%"}


def sample(hass, freezer, dog, entity, values, attrs=ATTRS):
    for value in values:
        freezer.tick(timedelta(days=1))
        hass.states.async_set(entity, str(value), attrs)
        dog._daily(dt_util.utcnow())


async def test_replaced_registry_source_cannot_inherit_depletion_estimate(hass, freezer, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "battery").entity_id
    dog = Watchdog(hass, "depletion_source", {}, lambda: None)
    await dog.async_start()
    try:
        sample(hass, freezer, dog, entity, [50, 45, 40, 35, 30])
        assert dog.battery_forecasts()[0]["days"] == 6
        entity_registry.async_update_entity(entity, new_unique_id="replacement")
        hass.states.async_set(entity, "28", ATTRS)
        assert not dog.battery_forecasts()  # no new estimate before the daily sampler runs
        sample(hass, freezer, dog, entity, [28])
        assert not dog.battery_forecasts()
        assert len(dog.batteries[entity]) == 1
        sample(hass, freezer, dog, entity, [27, 26, 25, 24])
        assert dog.battery_forecasts()[0]["days"] == 24
    finally:
        dog.async_stop()


async def test_legacy_history_preserved_marked_and_replaced_by_bound_samples(hass, freezer, hass_storage, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "legacy_battery").entity_id
    today = dt_util.now().date()
    rows = [[(today - timedelta(days=i)).isoformat(), 30 + 5 * i] for i in range(4, -1, -1)]
    hass_storage["sentient.depletion_legacy.watchdog"] = {
        "version": 1, "key": "sentient.depletion_legacy.watchdog", "data": {"batteries": {entity: rows}}}
    hass.states.async_set(entity, "30", ATTRS)
    dog = Watchdog(hass, "depletion_legacy", {}, lambda: None)
    await dog.async_start()
    try:
        estimate = dog.battery_forecasts()[0]
        assert estimate["days"] == 6 and estimate["source_unverified"]
        assert "older readings lack a verified source" in estimate["text"]
        assert dog.batteries[entity] == rows
        sample(hass, freezer, dog, entity, [29, 28, 27, 26, 25])
        assert dog.battery_forecasts()[0]["days"] == 25
        assert not dog.battery_forecasts()[0]["source_unverified"]
        assert len(dog.batteries[entity]) == 10
    finally:
        dog.async_stop()


@pytest.mark.parametrize("stored_binding", [False, True])
async def test_proven_replacement_in_older_storage_does_not_mix_sources(
        hass, freezer, hass_storage, entity_registry, stored_binding):
    entity = entity_registry.async_get_or_create("sensor", "test", "different_battery").entity_id
    dog = Watchdog(hass, "depletion_replaced", {}, lambda: None)
    original = dog._battery_source(entity)
    entity_registry.async_update_entity(entity, new_unique_id="different_source")
    current = dog._battery_source(entity)
    today = dt_util.now().date()
    rows = [[(today - timedelta(days=i)).isoformat(), 30 + 5 * i] for i in range(4, -1, -1)]
    data = {"batteries": {entity: rows}, "battery_plan_samples": {
        entity: {"source": original, "stamp": "old", "days": [row[0] for row in rows]}}}
    if stored_binding:
        data["battery_sources"] = {entity: original}
    hass_storage["sentient.depletion_replaced.watchdog"] = {
        "version": 1, "key": "sentient.depletion_replaced.watchdog", "data": data}
    hass.states.async_set(entity, "28", ATTRS)
    await dog.async_start()
    try:
        assert not dog.battery_forecasts()
        assert not dog.batteries[entity]
        assert dog.battery_sources[entity] == current
    finally:
        dog.async_stop()


async def test_unchanged_source_and_renamed_entity_keep_bound_history(hass, freezer, hass_storage, entity_registry):
    original = entity_registry.async_get_or_create("sensor", "test", "same_battery").entity_id
    dog = Watchdog(hass, "depletion_rename", {}, lambda: None)
    await dog.async_start()
    sample(hass, freezer, dog, original, [50, 45, 40, 35, 30])
    data = {"batteries": dog.batteries, "battery_sources": dog.battery_sources}
    dog.async_stop()
    hass_storage["sentient.depletion_rename.watchdog"] = {
        "version": 1, "key": "sentient.depletion_rename.watchdog", "data": data}
    new = entity_registry.async_update_entity(original, new_entity_id="sensor.renamed_source_battery").entity_id
    hass.states.async_remove(original)
    hass.states.async_set(new, "30", ATTRS)
    resumed = Watchdog(hass, "depletion_rename", {}, lambda: None)
    await resumed.async_start()
    try:
        sample(hass, freezer, resumed, new, [25])
        assert resumed.battery_forecasts()[0]["days"] == 5
        assert not resumed.battery_forecasts()[0]["source_unverified"]
        assert original not in resumed.batteries
        assert len(resumed.batteries[new]) == 6
    finally:
        resumed.async_stop()


async def test_explicit_replacement_date_invalidates_lower_level_and_threshold_plan(hass, freezer, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "battery_replaced").entity_id
    dog = Watchdog(hass, "depletion_cell", {}, lambda: None)
    await dog.async_start()
    try:
        sample(hass, freezer, dog, entity, [50, 45, 40, 35, 30])
        assert dog.battery_forecasts() and dog.battery_planning()["upcoming"]
        freezer.tick(timedelta(hours=1))
        attrs = {**ATTRS, "battery_last_replaced": dt_util.utcnow().isoformat()}
        hass.states.async_set(entity, "27", attrs)  # a partially charged replacement need not rebound by five points
        assert not dog.battery_forecasts()
        assert not dog.battery_planning()["upcoming"]
        assert not dog.batteries[entity]  # actual state event prunes immediately
        assert dog.battery_planning()["outcomes"]["unverified"] == 1
        hass.states.async_set(entity, "27", ATTRS)
        assert not dog.battery_forecasts()  # even if the replacement attribute disappears
        sample(hass, freezer, dog, entity, [26, 25, 24, 23, 22])
        assert dog.battery_forecasts()[0]["days"] == 22
    finally:
        dog.async_stop()


async def test_future_replacement_timestamp_does_not_discard_legitimate_history(hass, freezer, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "future_battery").entity_id
    dog = Watchdog(hass, "depletion_future", {}, lambda: None)
    await dog.async_start()
    try:
        sample(hass, freezer, dog, entity, [50, 45, 40, 35, 30])
        future = (dt_util.utcnow() + timedelta(minutes=10)).isoformat()
        hass.states.async_set(entity, "30", {**ATTRS, "battery_last_replaced": future})
        assert dog.battery_forecasts()[0]["days"] == 6
        assert len(dog.batteries[entity]) == 5
    finally:
        dog.async_stop()


async def test_rebound_in_legacy_record_cannot_be_skipped_by_bound_estimate(hass, hass_storage, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "rebound_battery").entity_id
    dog = Watchdog(hass, "depletion_rebound", {}, lambda: None)
    today = dt_util.now().date()
    values = [70, 65, 60, 55, 50, 80, 45]
    rows = [[(today - timedelta(days=6-i)).isoformat(), value] for i, value in enumerate(values)]
    hass_storage["sentient.depletion_rebound.watchdog"] = {
        "version": 1, "key": "sentient.depletion_rebound.watchdog",
        "data": {"batteries": {entity: rows}, "battery_sources": {entity: dog._battery_source(entity)},
                 "battery_legacy_days": {entity: [rows[-2][0]]}}}
    hass.states.async_set(entity, "45", ATTRS)
    await dog.async_start()
    try:
        # The recharge to 80% is evidence regardless of provenance. Only two days of
        # subsequent readings remain, not enough to estimate the present discharge.
        assert not dog.battery_forecasts()
    finally:
        dog.async_stop()
