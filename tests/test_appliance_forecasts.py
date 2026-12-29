"""Completion predictions use earlier runs and verify only later observed outcomes."""
from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.sentient.appliances import Appliances


async def test_completion_estimate_adapts_and_scores_original_forecast(hass, freezer):
    entity = "sensor.washing_machine_status"
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "forecast", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        app.runs[entity] = [30, 40, 60, 70, 90]
        start = dt_util.utcnow()
        hass.states.async_set(entity, "running")
        initial = app.listing()[0]
        assert initial["forecast_status"] == "estimated"
        assert initial["forecast_samples"] == 5
        assert initial["done_about"] == dt_util.as_local(start + timedelta(minutes=60)).strftime("%H:%M")
        assert "estimated done about" in app.prompt_line()
        freezer.tick(timedelta(minutes=45))
        later = app.listing()[0]
        assert later["forecast_samples"] == 3
        assert later["done_about"] == dt_util.as_local(start + timedelta(minutes=70)).strftime("%H:%M")
        freezer.tick(timedelta(minutes=26))
        overdue = app.listing()[0]
        assert overdue["running"] and overdue["forecast_status"] == "too_few_longer_runs"
        assert "done_about" not in overdue
        assert "no reliable completion estimate" in app.prompt_line()
        freezer.tick(timedelta(minutes=9))
        hass.states.async_set(entity, "finished")
        observed = app.listing()[0]
        assert not observed["running"]
        assert observed["start_forecast_checks"] == 1
        assert observed["start_forecast_mean_error_minutes"] == 20
        assert app.forecast_errors[entity] == [20.0]
        assert app.runs[entity][-1] == 80.0
    finally:
        app.async_stop()


@pytest.mark.parametrize("gap", ["unavailable", "not_connected", "pause", "error"])
async def test_interrupted_run_never_scores_an_uncertain_outcome(hass, freezer, gap):
    entity = "sensor.washing_machine_status"
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "gap_forecast", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        app.runs[entity] = [30, 40, 50]
        hass.states.async_set(entity, "running")
        assert app.listing()[0]["forecast_status"] == "estimated"
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(entity, gap)
        assert app.listing()[0]["forecast_status"] == "unknown_progress"
        assert "done_about" not in app.listing()[0]
        hass.states.async_set(entity, "running")
        assert "done_about" not in app.listing()[0]
        freezer.tick(timedelta(minutes=40))
        hass.states.async_set(entity, "finished")
        assert entity not in app.forecast_errors
        # A new, observed start recovers the ordinary estimator.
        hass.states.async_set(entity, "running")
        assert app.listing()[0]["forecast_status"] == "estimated"
        freezer.tick(timedelta(minutes=40))
        hass.states.async_set(entity, "finished")
        assert len(app.forecast_errors[entity]) == 1
    finally:
        app.async_stop()


async def test_first_seen_running_and_restart_do_not_claim_a_start(hass, freezer, hass_storage):
    entity = "sensor.dishwasher_status"
    old_start = dt_util.utcnow() - timedelta(minutes=5)
    hass_storage["sentient.restart_forecast.appliances"] = {
        "version": 1, "key": "sentient.restart_forecast.appliances",
        "data": {"runs": {entity: [30, 40, 50]}, "running": {entity: old_start.isoformat()},
                 "forecast_errors": {entity: [3, -2, "bad", 5]}}}
    hass.states.async_set(entity, "running")
    app = Appliances(hass, "restart_forecast", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        current = app.listing()[0]
        assert current["forecast_status"] == "unknown_progress"
        assert "done_about" not in current
        assert current["start_forecast_checks"] == 2
        assert current["start_forecast_mean_error_minutes"] == 4
        freezer.tick(timedelta(minutes=30))
        hass.states.async_set(entity, "finished")
        assert app.forecast_errors[entity] == [3, 5]
        hass.states.async_remove(entity)
        hass.states.async_set(entity, "running")
        assert app.listing()[0]["forecast_status"] == "unknown_progress"
        assert "done_about" not in app.listing()[0]
    finally:
        app.async_stop()


async def test_restored_reading_invalidates_pending_forecast(hass, freezer):
    entity = "sensor.washing_machine_status"
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "restored_forecast", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        app.runs[entity] = [30, 40, 50]
        hass.states.async_set(entity, "running")
        assert app.listing()[0]["done_about"]
        freezer.tick(timedelta(minutes=40))
        hass.states.async_set(entity, "finished", {"restored": True})
        assert entity not in app.forecast_errors
    finally:
        app.async_stop()


async def test_power_pause_has_no_estimate_until_power_returns(hass, freezer):
    entity = "sensor.washing_machine_power"
    attrs = {"device_class": "power", "unit_of_measurement": "W"}
    hass.states.async_set(entity, "0", attrs)
    app = Appliances(hass, "power_forecast", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        app.runs[entity] = [30, 40, 50]
        hass.states.async_set(entity, "1500", attrs)
        assert app.listing()[0]["forecast_status"] == "estimated"
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(entity, "0", attrs)
        assert app.listing()[0]["forecast_status"] == "unknown_progress"
        hass.states.async_set(entity, "1500", attrs)
        assert app.listing()[0]["forecast_status"] == "estimated"
    finally:
        app.async_stop()


async def test_forecast_coverage_records_both_within_and_outside(hass, freezer):
    entity = "sensor.washing_machine_status"
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "forecast_outcomes", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        app.runs[entity] = [30, 40, 60, 70, 90]
        hass.states.async_set(entity, "running")
        freezer.tick(timedelta(minutes=80))
        hass.states.async_set(entity, "finished")
        hass.states.async_set(entity, "running")
        freezer.tick(timedelta(minutes=100))
        hass.states.async_set(entity, "finished")
        item = app.listing()[0]
        assert item["start_forecast_outcomes"] == {"within": 1, "outside": 1, "overrun": 0, "unverified": 0}
        assert item["start_forecast_checks"] == 2
    finally:
        app.async_stop()


@pytest.mark.parametrize("fresh", [False, True])
async def test_coverage_distinguishes_observed_overrun_from_stale_running(hass, freezer, fresh):
    entity = "sensor.washing_machine_status"
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "forecast_overrun", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        app.runs[entity] = [30, 40, 50]
        hass.states.async_set(entity, "running")
        freezer.tick(timedelta(minutes=55))
        if fresh:
            # Identical state report may not fire state_changed; the existing tick can see it.
            hass.states.async_set(entity, "running")
        app._tick(dt_util.utcnow())
        hass.states.async_set(entity, "unavailable")
        hass.states.async_set(entity, "unknown")
        item = app.listing()[0]
        assert item["start_forecast_outcomes"] == {"within": 0, "outside": 0,
                                                  "overrun": int(fresh), "unverified": int(not fresh)}
        assert "start_forecast_checks" not in item
        hass.states.async_set(entity, "finished")
        assert app.listing()[0]["start_forecast_outcomes"] == item["start_forecast_outcomes"]
    finally:
        app.async_stop()


@pytest.mark.parametrize("overrun", [False, True])
async def test_restart_settles_pending_forecast_without_scoring_completion(hass, freezer, hass_storage, overrun):
    entity = "sensor.washing_machine_status"
    start = (dt_util.utcnow() - timedelta(minutes=60)).isoformat()
    hass_storage["sentient.coverage_restart.appliances"] = {
        "version": 1, "key": "sentient.coverage_restart.appliances",
        "data": {"runs": {entity: [30, 40, 50]}, "running": {entity: start},
                 "pending_forecasts": {entity: {"start": start, "estimate": 40, "low": 30,
                                                "high": 50, "source": None, "overrun": overrun}}}}
    hass.states.async_set(entity, "running")
    app = Appliances(hass, "coverage_restart", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        expected = {"within": 0, "outside": 0, "overrun": int(overrun), "unverified": int(not overrun)}
        assert app.listing()[0]["start_forecast_outcomes"] == expected
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(entity, "finished")
        assert app.listing()[0]["start_forecast_outcomes"] == expected
        assert entity not in app.forecast_errors
    finally:
        app.async_stop()


async def test_coverage_does_not_transfer_when_source_replaced(hass, freezer, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "washer", suggested_object_id="washer").entity_id
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "forecast_source", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        app.runs[entity] = [30, 40, 50]
        hass.states.async_set(entity, "running")
        freezer.tick(timedelta(minutes=40))
        hass.states.async_set(entity, "finished")
        assert app.listing()[0]["start_forecast_outcomes"]["within"] == 1
        hass.states.async_set(entity, "running")
        entity_registry.async_update_entity(entity, new_unique_id="replacement")
        assert entity_registry.async_get(entity).unique_id == "replacement"
        freezer.tick(timedelta(minutes=40))
        hass.states.async_set(entity, "finished")
        assert "start_forecast_outcomes" not in app.listing()[0]
        assert app.forecast_errors[entity] == [0.0]
    finally:
        app.async_stop()
