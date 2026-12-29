"""Actual saved scenario baselines are followed up on the existing nightly learning path."""
from datetime import timedelta

import pytest
from homeassistant.core import EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import house_scenario, thermal
from tests.test_reliability import _setup
from tests.test_room_heating_history import configure, register, thermostat, temperature, LIVING, TEMP

SECOND = "sensor.second_room_temperature"


async def _forecast_house(hass, hass_ws_client, freezer, *, multi=True):
    # Always after the active recorder's start.
    freezer.tick(timedelta(minutes=20))
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, house_model=True, house_scenarios=True)
    rt = entry.runtime_data
    room, other = configure(hass, rt)
    if multi:
        area_registry.async_get(hass).async_update(room.id, temperature_entity_id=None)
        register(hass, room, SECOND, "sensor")
        temperature(hass, SECOND, 21)
    rt.options["heating_entities"] = [LIVING]
    fit = thermal.Room(.2, 3, 0, 0, 100, .45, 2, 20)
    model = rt.house_model
    model.rooms[room.id] = {"model": fit.dump()}
    model.zones[LIVING] = {"model": fit.dump()}
    thermostat(hass, LIVING, 19, 21, "heating")
    temperature(hass, TEMP, 19)
    temperature(hass, "sensor.outdoor_temperature", 9)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/house/scenario", "scenario": "open_window",
                        "room": room.id, "record": True, "hours": 1})
    response = await ws.receive_json()
    assert response["success"], response
    result = response["result"]
    prediction = result["predictions"][0]
    assert prediction["status"] == "pending"
    selected = next(row for row in result["rooms"] if row["area"] == room.id)
    assert selected["baseline"] != selected["scenario"]
    assert prediction["expected"] == selected["baseline"]
    assert "sources" not in prediction and "entity" not in prediction and "registry_id" not in prediction
    return entry, model, room, other, ws, prediction


async def _nightly(hass, model):
    # The registered existing nightly callback, not a new timer or manual forecast endpoint.
    model._nightly(dt_util.now())
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_nightly_checks_multi_sensor_saved_baseline_once(recorder_mock, hass, hass_ws_client, hass_admin_user, freezer):
    entry, model, room, _, ws, saved = await _forecast_house(hass, hass_ws_client, freezer)
    assert saved["sensor_count"] == 2
    calls = []
    remove = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "pending"
    target = dt_util.parse_datetime(saved["through"])
    freezer.move_to(target - timedelta(minutes=2))
    temperature(hass, TEMP, 20)
    freezer.move_to(target + timedelta(minutes=2))
    temperature(hass, SECOND, 22)
    await async_wait_recording_done(hass)
    freezer.move_to(target + timedelta(minutes=11))
    await _nightly(hass, model)
    # A long freezer jump expires the original test WebSocket heartbeat.
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json({"id": 2, "type": "sentient/house_model"})
    observed = (await ws.receive_json())["result"]["predictions"][0]
    assert observed["status"] == "observed" and observed["observed"] == 21
    assert observed["observed_sensors"] == observed["sensor_count"] == 2
    assert observed["difference"] == round(21 - saved["expected"], 1)
    assert observed["observed_from"] == (target - timedelta(minutes=2)).isoformat()
    assert observed["observed_through"] == (target + timedelta(minutes=2)).isoformat()
    assert "sources" not in observed and "entity" not in observed and "registry_id" not in observed
    await _nightly(hass, model)
    assert house_scenario.predictions(entry.runtime_data) == [observed]
    remove()
    assert not any(event.data.get("domain") in {"climate", "light", "switch"} for event in calls)


@pytest.mark.parametrize("gap", ["missing", "nearest_unavailable", "different_units", "too_far_apart"])
async def test_no_partial_or_cherry_picked_observation(recorder_mock, hass, hass_ws_client, freezer, gap):
    _, model, _, _, _, saved = await _forecast_house(hass, hass_ws_client, freezer)
    target = dt_util.parse_datetime(saved["through"])
    if gap == "too_far_apart":
        freezer.move_to(target - timedelta(minutes=9))
        temperature(hass, TEMP, 20)
        freezer.move_to(target + timedelta(minutes=9))
        temperature(hass, SECOND, 22)
    else:
        freezer.move_to(target - timedelta(minutes=4))
        temperature(hass, TEMP, 20)
        if gap == "nearest_unavailable":
            temperature(hass, SECOND, 22)
            freezer.move_to(target)
            temperature(hass, SECOND, "unavailable")
        elif gap == "different_units":
            freezer.move_to(target)
            temperature(hass, SECOND, 71.6, "°F")
    await async_wait_recording_done(hass)
    freezer.move_to(target + timedelta(minutes=11))
    await _nightly(hass, model)
    row = model.predictions[0]
    assert row["status"] == "unverified" and "observed" not in row and "difference" not in row
    assert row["sensor_count"] == 2
    assert row["observed_sensors"] == (2 if gap == "too_far_apart" else 1)
    assert row["reason"] == ("readings_too_far_apart" if gap == "too_far_apart" else "reading_missing")


async def test_changed_sources_and_guest_mode_never_rebind_or_read(recorder_mock, hass, hass_ws_client, freezer, monkeypatch):
    entry, model, room, other, _, saved = await _forecast_house(hass, hass_ws_client, freezer)
    target = dt_util.parse_datetime(saved["through"])
    freezer.move_to(target)
    temperature(hass, TEMP, 20)
    temperature(hass, SECOND, 22)
    await async_wait_recording_done(hass)
    freezer.move_to(target + timedelta(minutes=11))
    from custom_components.sentient import room_heating_history as history

    reads = []

    async def forbidden(*args):
        reads.append(args)
        pytest.fail("Private or reconfigured sources must not be read")

    monkeypatch.setattr(history, "_read", forbidden)
    rt = entry.runtime_data
    rt.speech.guest_mode = True
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "pending" and not reads
    rt.speech.guest_mode = False
    entity_registry.async_get(hass).async_update_entity(SECOND, area_id=other.id)
    rt.lists["rooms"].upsert({"name": "Private room", "areas": [other.id], "private": True})
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "pending" and not reads
    assert house_scenario.predictions(rt) == []
    # A removed/reconfigured non-private source is unverified, not replaced by the remaining sensor.
    entity_registry.async_get(hass).async_update_entity(SECOND, area_id=None)
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "unverified" and model.predictions[0]["reason"] == "source_changed"
    assert not reads


async def test_legacy_single_source_and_privacy_change_during_read(recorder_mock, hass, hass_ws_client, freezer, monkeypatch):
    entry, model, room, _, _, saved = await _forecast_house(hass, hass_ws_client, freezer, multi=False)
    row = model.predictions[0]
    old = row.pop("sources")[0]
    row.update(old)
    assert house_scenario.valid_saved_prediction(row)
    target = dt_util.parse_datetime(saved["through"])
    freezer.move_to(target)
    temperature(hass, TEMP, 20)
    await async_wait_recording_done(hass)
    freezer.move_to(target + timedelta(minutes=11))
    from custom_components.sentient import room_heating_history as history

    original = history._read

    async def interrupted(*args):
        result = await original(*args)
        entry.runtime_data.speech._privacy_generation += 1
        return result

    monkeypatch.setattr(history, "_read", interrupted)
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "pending"
    monkeypatch.setattr(history, "_read", original)
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "observed" and model.predictions[0]["observed"] == 20
    assert model.predictions[0]["observed_at"] == target.isoformat()


async def test_original_new_source_fingerprint_cannot_be_reused(recorder_mock, hass, hass_ws_client, freezer, monkeypatch):
    _, model, _, _, _, saved = await _forecast_house(hass, hass_ws_client, freezer)
    target = dt_util.parse_datetime(saved["through"])
    freezer.move_to(target)
    temperature(hass, TEMP, 20)
    temperature(hass, SECOND, 22)
    await async_wait_recording_done(hass)
    freezer.move_to(target + timedelta(minutes=11))
    registry = entity_registry.async_get(hass)
    before = registry.async_get(SECOND)
    registry.async_update_entity(SECOND, new_unique_id="changed_source")
    after = registry.async_get(SECOND)
    assert before.id == after.id and before.unique_id != after.unique_id
    from custom_components.sentient import room_heating_history as history

    async def forbidden(*_args):
        pytest.fail("A changed registry fingerprint must not be read")

    monkeypatch.setattr(history, "_read", forbidden)
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "unverified"
    assert model.predictions[0]["reason"] == "source_changed"


async def test_forecast_source_limit_and_disabled_followup(recorder_mock, hass, hass_ws_client, freezer):
    entry, model, room, _, ws, saved = await _forecast_house(hass, hass_ws_client, freezer)
    for i in range(3):
        entity = f"sensor.additional_temperature_{i}"
        register(hass, room, entity, "sensor")
        temperature(hass, entity, 20)
    await ws.send_json({"id": 2, "type": "sentient/house/scenario", "scenario": "open_window",
                        "room": room.id, "record": True, "hours": 1})
    result = (await ws.receive_json())["result"]
    assert not result.get("error") and result["record_warning"]
    assert len(model.predictions) == 1
    entry.runtime_data.options["house_scenarios"] = False
    target = dt_util.parse_datetime(saved["through"])
    freezer.move_to(target + timedelta(minutes=11))
    await _nightly(hass, model)
    assert model.predictions[0]["status"] == "pending"
