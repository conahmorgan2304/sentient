"""The existing daily watchdog learns, issues and checks evidence-led battery plans."""
from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.sentient.watchdog import Watchdog

BATTERY = "sensor.porch_battery"
ATTRS = {"device_class": "battery", "unit_of_measurement": "%"}
NO_OUTCOMES = {"hit": 0, "false_alarm": 0, "miss": 0, "correct_clear": 0, "unverified": 0}


def sample(hass, freezer, dog, values, *, entity=BATTERY):
    for value in values:
        freezer.tick(timedelta(days=1))
        hass.states.async_set(entity, str(value), ATTRS)
        dog._daily(dt_util.utcnow())


@pytest.mark.parametrize(("history", "later", "outcome"), [
    ([50, 45, 40, 35, 30], [25, 20, 15], "hit"),
    ([50, 45, 40, 35, 30], [30] * 7, "false_alarm"),
    ([90, 89, 88, 87, 86], [80, 70, 19], "miss"),
    ([90] * 5, [80, 70, 19], "miss"),
    ([90, 89, 88, 87, 86], [85, 84, 83, 82, 81, 80, 79], "correct_clear"),
    ([50, 45, 40, 35, 30], [90], "unverified"),
])
async def test_daily_battery_forecasts_report_only_observed_outcomes(hass, freezer, history, later, outcome):
    dog = Watchdog(hass, "battery_trend", {"battery_threshold": 20}, lambda: None)
    await dog.async_start()
    try:
        sample(hass, freezer, dog, history)
        first = dog.battery_plans[BATTERY].copy()
        assert first["predicted"] is (history[0] == 50)
        if first["predicted"]:
            assert dog.battery_planning()["upcoming"][0]["through"] == first["due"]
        sample(hass, freezer, dog, later)
        expected = {**NO_OUTCOMES, outcome: 1}
        assert dog.battery_planning()["outcomes"] == expected
    finally:
        dog.async_stop()


async def test_no_fresh_report_no_verified_sample_and_missing_days_unverified(hass, freezer):
    dog = Watchdog(hass, "battery_missing", {}, lambda: None)
    await dog.async_start()
    try:
        sample(hass, freezer, dog, [50, 45, 40, 35, 30])
        assert dog.battery_planning()["upcoming"]
        for _ in range(7):
            freezer.tick(timedelta(days=1))
            dog._daily(dt_util.utcnow())
        assert dog.battery_planning()["outcomes"]["unverified"] == 1
        assert not dog.battery_planning()["upcoming"]
        assert len(dog.battery_plan_samples[BATTERY]["days"]) == 5
    finally:
        dog.async_stop()


async def test_old_rate_and_changed_source_do_not_create_new_forecast(hass, freezer, entity_registry):
    dog = Watchdog(hass, "battery_source", {}, lambda: None)
    await dog.async_start()
    try:
        entity = entity_registry.async_get_or_create("sensor", "test", "battery", suggested_object_id="porch_battery").entity_id
        sample(hass, freezer, dog, [50, 45, 40, 35, 30], entity=entity)
        assert dog.battery_planning()["upcoming"]
        entity_registry.async_update_entity(entity, new_unique_id="new_battery")
        assert not dog.battery_planning()
        sample(hass, freezer, dog, [28], entity=entity)
        assert entity not in dog.battery_plans
        assert len(dog.battery_plan_samples[entity]["days"]) == 1
        assert dog.battery_plan_outcomes[entity][0]["outcome"] == "unverified"
    finally:
        dog.async_stop()


async def test_personal_and_ignored_devices_and_disabled_setting(hass, freezer):
    options = {"health_ignore": ["sensor.ignored_battery"]}
    dog = Watchdog(hass, "battery_private", options, lambda: None)
    await dog.async_start()
    try:
        for value in (50, 45, 40, 35, 30):
            freezer.tick(timedelta(days=1))
            for entity in (BATTERY, "sensor.phone_battery", "sensor.ignored_battery"):
                hass.states.async_set(entity, str(value), ATTRS)
            dog._daily(dt_util.utcnow())
        assert list(dog.battery_plans) == [BATTERY]
        assert list(dog.battery_plan_samples) == [BATTERY]
        options["battery_forecast"] = False
        assert not dog.battery_planning()
        dog._daily(dt_util.utcnow())
        assert not dog.battery_plans and not dog.battery_plan_samples
    finally:
        dog.async_stop()


async def test_private_ws_does_not_expose_planning_to_guests_or_non_admins(
        hass, freezer, hass_ws_client, hass_read_only_access_token):
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain="sentient", data={"persona": "Nova"}, unique_id="sentient")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    admin = await hass_ws_client(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    sample(hass, freezer, rt.watchdog, [50, 45, 40, 35, 30])
    assert rt.watchdog.battery_planning()["upcoming"]
    for i, client in enumerate((admin, reader, admin), 1):
        if i == 3:
            rt.speech.guest_mode = True
        await client.send_json({"id": i, "type": "sentient/mind/details"})
        result = (await client.receive_json())["result"]
        if i == 1:
            assert result["battery_planning"]["upcoming"][0]["level"] == 30
        else:
            assert "battery_planning" not in result


async def test_restart_keeps_original_horizon_and_unverified_coverage(hass, freezer, hass_storage):
    dog = Watchdog(hass, "persist_plan", {"battery_threshold": 20}, lambda: None)
    await dog.async_start()
    sample(hass, freezer, dog, [50, 45, 40, 35, 30])
    original = dog.battery_plans[BATTERY].copy()
    data = {"batteries": dog.batteries, "battery_plans": dog.battery_plans,
            "battery_plan_samples": dog.battery_plan_samples}
    dog.async_stop()
    hass_storage["sentient.persist_plan.watchdog"] = {"version": 1, "key": "sentient.persist_plan.watchdog", "data": data}
    freezer.tick(timedelta(days=2))
    hass.states.async_set(BATTERY, "28", ATTRS)
    app = Watchdog(hass, "persist_plan", {"battery_threshold": 20}, lambda: None)
    await app.async_start()
    try:
        app._daily(dt_util.utcnow())
        assert app.battery_plans[BATTERY]["due"] == original["due"]
        assert app.battery_plans[BATTERY]["days_seen"] == 1
        sample(hass, freezer, app, [28] * 5)
        assert app.battery_planning()["outcomes"]["unverified"] == 1
    finally:
        app.async_stop()
