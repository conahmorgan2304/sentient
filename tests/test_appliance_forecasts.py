"""Completion predictions use earlier runs and verify only later observed outcomes."""
from datetime import timedelta
from unittest.mock import AsyncMock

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


@pytest.mark.parametrize("gap", ["unavailable", "not_connected", "pause", "paused", "error"])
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
        assert app.runs[entity] == [30, 40, 50]
        assert app.last[entity]["minutes"] is None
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
        assert app.runs[entity] == [30, 40, 50]
        assert current["legacy_learning"] == {"runs": 3, "errors": 2}
        assert app.duration_samples(entity) == []
        hass.states.async_remove(entity)
        hass.states.async_set(entity, "running")
        assert app.listing()[0]["forecast_status"] == "unknown_progress"
        assert "done_about" not in app.listing()[0]
        freezer.tick(timedelta(minutes=20))
        hass.states.async_set(entity, "finished")
        assert app.runs[entity] == [30, 40, 50]  # first seen already running, no new duration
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
        assert app.runs[entity] == [30, 40, 50]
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
        assert entity not in app.forecast_errors
        assert entity not in app.runs and app.listing()[0]["usual_minutes"] is None
        hass.states.async_set(entity, "running")
        assert app.listing()[0]["forecast_status"] == "learning"
        freezer.tick(timedelta(minutes=25))
        hass.states.async_set(entity, "finished")
        assert app.runs[entity] == [25.0]
    finally:
        app.async_stop()


async def test_legacy_history_preserved_but_observed_samples_take_over(hass, freezer, hass_storage, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "washer_legacy").entity_id
    hass_storage["sentient.old_learning.appliances"] = {
        "version": 1, "key": "sentient.old_learning.appliances",
        "data": {"runs": {entity: [90, 100, 110]}, "forecast_errors": {entity: [20]}}}
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "old_learning", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        assert app.listing()[0]["legacy_learning"] == {"runs": 3, "errors": 1}
        assert app.listing()[0]["usual_minutes"] == 100
        assert not app.duration_samples(entity)  # old records do not drive wear comparisons
        for _ in range(3):
            hass.states.async_set(entity, "running")
            freezer.tick(timedelta(minutes=25))
            hass.states.async_set(entity, "finished")
        assert app.runs[entity] == [90, 100, 110, 25.0, 25.0, 25.0]
        assert app.duration_samples(entity) == [25.0] * 3
        assert app.listing()[0]["usual_minutes"] == 25
        assert app.listing()[0]["legacy_learning"]["runs"] == 3
    finally:
        app.async_stop()


async def test_migration_of_proven_replaced_source_does_not_inherit_learning(hass, hass_storage, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "old_washer").entity_id
    hass.states.async_set(entity, "off")
    original = Appliances(hass, "old_source", {"appliances": [entity]}, lambda: None)
    old_source = original._source(entity)
    entity_registry.async_update_entity(entity, new_unique_id="new_washer")
    hass_storage["sentient.old_source.appliances"] = {
        "version": 1, "key": "sentient.old_source.appliances",
        "data": {"runs": {entity: [30, 40, 50]}, "forecast_errors": {entity: [3]},
                 "forecast_outcomes": {entity: [{"status": "within", "source": old_source}]}}}
    app = Appliances(hass, "old_source", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        assert not app.duration_samples(entity)
        assert "start_forecast_checks" not in app.listing()[0]
        assert app.listing()[0]["usual_minutes"] is None
    finally:
        app.async_stop()


async def test_stable_registry_rename_moves_completed_history(hass, freezer, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "same_washer").entity_id
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "rename_learning", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        hass.states.async_set(entity, "running")
        freezer.tick(timedelta(minutes=25))
        hass.states.async_set(entity, "finished")
        new = entity_registry.async_update_entity(entity, new_entity_id="sensor.renamed_washer").entity_id
        assert app.duration_samples(new) == [25]
        assert entity not in app.runs
    finally:
        app.async_stop()


async def test_bound_history_keeps_verified_samples_across_restart_but_not_interrupted_run(
        hass, freezer, hass_storage, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "restart_washer").entity_id
    app = Appliances(hass, "bound_restart", {"appliances": [entity]}, lambda: None)
    source = app._source(entity)
    start = (dt_util.utcnow() - timedelta(minutes=40)).isoformat()
    hass_storage["sentient.bound_restart.appliances"] = {
        "version": 1, "key": "sentient.bound_restart.appliances",
        "data": {"runs": {entity: [30, 40, 50]}, "history_sources": {entity: source},
                 "forecast_errors": {entity: [5]}, "running": {entity: start},
                 "pending_forecasts": {entity: {"start": start, "estimate": 40, "low": 30,
                                                "high": 50, "source": source, "overrun": False}}}}
    hass.states.async_set(entity, "running")
    await app.async_start()
    try:
        assert app.duration_samples(entity) == [30, 40, 50]
        assert "legacy_learning" not in app.listing()[0]
        freezer.tick(timedelta(minutes=15))
        hass.states.async_set(entity, "finished")
        assert app.duration_samples(entity) == [30, 40, 50]
        assert app.forecast_errors[entity] == [5]
        assert app.listing()[0]["start_forecast_outcomes"]["unverified"] == 1
        assert app.last[entity]["minutes"] is None
    finally:
        app.async_stop()


async def test_registry_rename_between_reloads_keeps_bound_history(hass, freezer, hass_storage, entity_registry):
    former = entity_registry.async_get_or_create("sensor", "test", "rename_washer").entity_id
    app = Appliances(hass, "rename_restart", {}, lambda: None)
    source = app._source(former)
    new = entity_registry.async_update_entity(former, new_entity_id="sensor.new_washer").entity_id
    app.options["appliances"] = [new]
    hass_storage["sentient.rename_restart.appliances"] = {
        "version": 1, "key": "sentient.rename_restart.appliances",
        "data": {"runs": {former: [30, 40, 50]}, "history_sources": {former: source},
                 "forecast_errors": {former: [5]}}}
    hass.states.async_set(new, "off")
    await app.async_start()
    try:
        hass.states.async_set(new, "running")
        assert app.listing()[0]["forecast_samples"] == 3
        assert app.duration_samples(new) == [30, 40, 50]
        assert app.forecast_errors[new] == [5]
        freezer.tick(timedelta(minutes=40))
        hass.states.async_set(new, "finished")
        assert app.duration_samples(new) == [30, 40, 50, 40.0]
        assert former not in app.runs
    finally:
        app.async_stop()


@pytest.mark.parametrize("pause", ["pause", "paused"])
@pytest.mark.parametrize(("entity", "working", "resting"), [
    ("sensor.washer_status", "running", "finished"), ("vacuum.robot", "cleaning", "docked"),
])
async def test_explicit_pause_is_not_a_start_finish_or_stuck_warning(hass, freezer, pause, entity, working, resting):
    hass.states.async_set(entity, resting)
    app = Appliances(hass, "explicit_pause", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    app._async_say = AsyncMock()
    try:
        app.runs[entity] = [20, 25, 30]
        hass.states.async_set(entity, pause)
        assert entity not in app.running  # a pause alone is not a new run
        hass.states.async_set(entity, resting)
        hass.states.async_set(entity, working)
        start = app.running[entity]
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(entity, pause)
        assert app.running[entity] == start
        assert "Appliance run progress unverified:" in app.prompt_line()
        assert "Running now:" not in app.prompt_line()
        freezer.tick(timedelta(minutes=70))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert app.running[entity] == start and entity not in app.last
        assert entity not in app._warned and entity not in app.errors
        app._async_say.assert_not_awaited()
        hass.states.async_set(entity, working)
        assert app.running[entity] == start
        app._tick(dt_util.utcnow())
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(entity, resting)
        await hass.async_block_till_done()
        assert entity not in app.running
        assert app.last[entity]["minutes"] is None
        assert app.runs[entity] == [20, 25, 30]
        assert app.listing()[0]["start_forecast_outcomes"]["unverified"] == 1
        assert [c.args[1] for c in app._async_say.await_args_list] == ["finished"]
    finally:
        app.async_stop()


@pytest.mark.parametrize("gap", ["unavailable", "unknown", "not_connected", "missing", "restored", "assumed", "nan"])
async def test_low_power_settle_does_not_run_through_disconnection(hass, freezer, gap):
    entity = "sensor.washer_power"
    attrs = {"device_class": "power", "unit_of_measurement": "W"}
    hass.states.async_set(entity, "0", attrs)
    app = Appliances(hass, "low_gap", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    app._async_say = AsyncMock()
    try:
        app.runs[entity] = [20, 25, 30]
        hass.states.async_set(entity, "150", attrs)
        start = app.running[entity]
        freezer.tick(timedelta(minutes=20))
        hass.states.async_set(entity, "0", attrs)
        freezer.tick(timedelta(minutes=1))
        if gap == "missing":
            hass.states.async_remove(entity)
        elif gap in ("restored", "assumed"):
            hass.states.async_set(entity, "0", {**attrs, "restored" if gap == "restored" else "assumed_state": True})
        else:
            hass.states.async_set(entity, gap, attrs)
        freezer.tick(timedelta(minutes=65))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert app.running[entity] == start and entity not in app.last and entity not in app._low
        app._async_say.assert_not_awaited()
        hass.states.async_set(entity, "0", attrs)
        assert app._low[entity] == dt_util.utcnow()
        freezer.tick(timedelta(minutes=4))
        app._tick(dt_util.utcnow())
        assert app.running[entity] == start
        freezer.tick(timedelta(minutes=1))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert entity not in app.running and app.last[entity]["minutes"] is None
        assert app.runs[entity] == [20, 25, 30]
        assert [c.args[1] for c in app._async_say.await_args_list] == ["finished"]
    finally:
        app.async_stop()


@pytest.mark.parametrize("disconnected_after_finish", [False, True])
async def test_vacuum_idle_countdown_needs_current_off_dock_state(hass, freezer, disconnected_after_finish):
    entity = "vacuum.robot"
    hass.states.async_set(entity, "docked")
    app = Appliances(hass, "vacuum_gap", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    app._async_say = AsyncMock()
    try:
        hass.states.async_set(entity, "cleaning")
        freezer.tick(timedelta(minutes=20))
        hass.states.async_set(entity, "idle")
        if disconnected_after_finish:
            freezer.tick(timedelta(minutes=10))
            app._tick(dt_util.utcnow())
            await hass.async_block_till_done()
            assert entity not in app.running and entity in app._paused
        hass.states.async_set(entity, "unavailable")
        freezer.tick(timedelta(hours=2))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert entity not in app._paused and entity not in app.errors
        assert (entity in app.running) is not disconnected_after_finish
        if not disconnected_after_finish:
            app._async_say.assert_not_awaited()
            hass.states.async_set(entity, "idle")
            freezer.tick(timedelta(minutes=10))
            app._tick(dt_util.utcnow())
            await hass.async_block_till_done()
            assert entity not in app.running and app.last[entity]["minutes"] is None
            freezer.tick(timedelta(minutes=50))
            app._tick(dt_util.utcnow())
            assert len(app.errors[entity]) == 1  # genuine uninterrupted idle/off-dock policy remains
        assert [c.args[1] for c in app._async_say.await_args_list] == ["finished"]
    finally:
        app.async_stop()


async def test_timed_stuck_requires_fresh_working_report_after_threshold(hass, freezer):
    entity = "sensor.washer_status"
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "warn_evidence", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    app._async_say = AsyncMock()
    try:
        app.runs[entity] = [20, 25, 30]
        hass.states.async_set(entity, "running")
        freezer.tick(timedelta(minutes=60))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        app._async_say.assert_not_awaited()
        assert "Running now:" not in app.prompt_line()
        hass.states.async_set(entity, "running")  # genuine same-state report
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert app._async_say.await_count == 1 and app._async_say.await_args.args[1] == "stuck"
        assert entity in app._warned and "Running now:" in app.prompt_line()
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert app._async_say.await_count == 1
        hass.states.async_set(entity, "finished")
        await hass.async_block_till_done()
        assert [c.args[1] for c in app._async_say.await_args_list] == ["stuck", "finished"]
    finally:
        app.async_stop()


@pytest.mark.parametrize("pause", ["pause", "paused"])
async def test_restart_keeps_paused_run_without_learning_it(hass, freezer, hass_storage, pause):
    entity = "sensor.washer_status"
    start = (dt_util.utcnow() - timedelta(minutes=10)).isoformat()
    hass_storage["sentient.paused_restart.appliances"] = {
        "version": 1, "key": "sentient.paused_restart.appliances",
        "data": {"running": {entity: start}, "runs": {entity: [20, 25, 30]}}}
    hass.states.async_set(entity, pause)
    app = Appliances(hass, "paused_restart", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    try:
        assert app.running[entity] == start
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(entity, "running")
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(entity, "finished")
        assert entity not in app.running and app.last[entity]["minutes"] is None
        assert app.runs[entity] == [20, 25, 30]
    finally:
        app.async_stop()


async def test_actual_error_still_warns_once_but_restored_error_does_not(hass, freezer):
    entity = "vacuum.robot"
    hass.states.async_set(entity, "docked")
    app = Appliances(hass, "actual_error", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    app._async_say = AsyncMock()
    try:
        hass.states.async_set(entity, "cleaning")
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(entity, "error", {"restored": True})
        await hass.async_block_till_done()
        app._async_say.assert_not_awaited()
        hass.states.async_set(entity, "error")
        await hass.async_block_till_done()
        assert app._async_say.await_count == 1 and app._async_say.await_args.args[1] == "stuck"
        hass.states.async_set(entity, "error")
        await hass.async_block_till_done()
        assert app._async_say.await_count == 1 and entity in app.running
    finally:
        app.async_stop()


async def test_low_power_countdown_cannot_transfer_to_replacement(hass, freezer, entity_registry):
    entity = entity_registry.async_get_or_create("sensor", "test", "washer", suggested_object_id="washer").entity_id
    attrs = {"device_class": "power", "unit_of_measurement": "W"}
    hass.states.async_set(entity, "0", attrs)
    app = Appliances(hass, "low_replaced", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    app._async_say = AsyncMock()
    try:
        hass.states.async_set(entity, "150", attrs)
        freezer.tick(timedelta(minutes=20))
        hass.states.async_set(entity, "0", attrs)
        assert entity in app._low
        entity_registry.async_update_entity(entity, new_unique_id="replacement")
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=6))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert entity in app.running and entity not in app.last
        assert entity not in app._low
        app._async_say.assert_not_awaited()
    finally:
        app.async_stop()


@pytest.mark.parametrize("gap", ["unavailable", "unknown", "not_connected", "missing", "restored"])
async def test_running_disconnect_never_turns_elapsed_clock_into_stuck_warning(hass, freezer, gap):
    entity = "sensor.washer_status"
    hass.states.async_set(entity, "off")
    app = Appliances(hass, "run_gap_warning", {"appliances": [entity]}, lambda: None)
    await app.async_start()
    app._async_say = AsyncMock()
    try:
        app.runs[entity] = [20, 25, 30]
        hass.states.async_set(entity, "running")
        start = app.running[entity]
        freezer.tick(timedelta(minutes=10))
        if gap == "missing":
            hass.states.async_remove(entity)
        elif gap == "restored":
            hass.states.async_set(entity, "running", {"restored": True})
        else:
            hass.states.async_set(entity, gap)
        freezer.tick(timedelta(minutes=60))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        app._async_say.assert_not_awaited()
        assert app.running[entity] == start and entity not in app._warned
        if gap != "missing":
            assert "Appliance run progress unverified:" in app.prompt_line()
        hass.states.async_set(entity, "running")
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        app._async_say.assert_not_awaited()  # a resumed report cannot establish the interrupted duration
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(entity, "finished")
        await hass.async_block_till_done()
        assert [c.args[1] for c in app._async_say.await_args_list] == ["finished"]
        assert entity not in app.running and app.last[entity]["minutes"] is None
        assert app.runs[entity] == [20, 25, 30]
    finally:
        app.async_stop()


async def test_selected_power_sensor_uses_its_own_threshold(hass, freezer):
    from custom_components.sentient.appliances import configured_thresholds
    from custom_components.sentient.websocket import group_schema
    first, second = "sensor.washer_power", "sensor.dryer_power"
    attrs = {"device_class": "power", "unit_of_measurement": "W"}
    rows = [{"entity_id": first, "watts": 20.0}]
    settings = group_schema("appliances")({"appliances":[first,second],"appliance_thresholds":rows,"appliance_watts":5})
    assert settings["appliance_thresholds"] == rows
    assert configured_thresholds(rows+rows) is None
    assert configured_thresholds([{"entity_id":first,"watts":float("nan")}]) is None
    for entity in (first,second):
        hass.states.async_set(entity,"0",attrs)
    app = Appliances(hass, "threshold_test", settings, lambda: None)
    await app.async_start()
    try:
        for entity in (first,second):
            hass.states.async_set(entity,"10",attrs)
        assert first not in app.running and second in app.running
        hass.states.async_set(first,"0.025", {**attrs, "unit_of_measurement":"kW"})
        assert first in app.running
        freezer.tick(timedelta(minutes=20))
        # An unavailable, negative or non-power unit is not evidence of a finish.
        hass.states.async_set(first,"0", {**attrs,"unit_of_measurement":"kWh"})
        assert first not in app._low
        hass.states.async_set(first,"-1",attrs)
        assert first not in app._low
        hass.states.async_set(first,"10",attrs)
        assert first in app._low
        assert second in app.running
        assert app._threshold(first) == 20 and app._threshold(second) == 5
    finally:
        app.async_stop()
