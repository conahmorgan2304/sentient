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
