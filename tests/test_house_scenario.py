"""Scenarios use the existing Mind API and the trained-house representation."""
from datetime import timedelta

from homeassistant.core import EVENT_CALL_SERVICE
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.sentient import thermal
from tests.test_reliability import _setup
from tests.test_room_heating_history import configure, thermostat, temperature, LIVING, TEMP


async def test_mind_scenarios_compare_rooms_goals_and_overlapping_loads_without_dispatch(hass, hass_ws_client):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, house_model=True, house_scenarios=True, goal_plans=True)
    rt = entry.runtime_data
    living, _ = configure(hass, rt)
    rt.options["heating_entities"] = [LIVING]
    model = rt.house_model
    room = thermal.Room(loss=.2, gain=3, own_gain=0, steady=0, hours=100, error=.45, nothing=2, checks=20)
    model.rooms[living.id] = {"model": room.dump()}
    model.zones[LIVING] = {"model": room.dump()}
    thermostat(hass, LIVING, 19, 21, "heating")
    temperature(hass, TEMP, 19)
    temperature(hass, "sensor.outdoor_temperature", 9)
    model.devices.update({
        "sensor.washer_energy": {"watts": 800, "days": 10, "name": "Washer", "kwh_a_day": 1.4},
        "sensor.dryer_energy": {"watts": 1200, "days": 10, "name": "Dryer", "kwh_a_day": 2.4},
    })
    now = dt_util.now()
    minute = now.hour * 60 + now.minute
    rt.goal_plans.goals = [
        {"kind": "ready", "warm": 21, "by": (now + timedelta(hours=1)).isoformat()},
        {"kind": "budget", "warm": 21, "start": (minute + 15) % 1440, "end": (minute + 45) % 1440},
    ]
    ws = await hass_ws_client(hass)

    async def ask(i, **options):
        await ws.send_json({"id": i, "type": "sentient/house/scenario", **options})
        msg = await ws.receive_json()
        assert msg["success"], msg
        return msg["result"]

    calls = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    result = await ask(1, scenario="open_window", room=living.id, record=True, hours=3)
    row = result["rooms"][0]
    assert row["scenario"] < row["baseline"]
    assert row["historical_3h_mean_error"] == round(room.error, 1)
    assert result["predictions"][0]["status"] == "pending"
    assert "entity" not in result["predictions"][0]
    result = await ask(2, scenario="heating_off", hours=3)
    assert [goal["kind"] for goal in result["preflight"]] == ["ready", "budget"]
    assert result["preflight"][1]["scenario"] < result["preflight"][1]["baseline"]
    assert result["heating_hours_scenario"] == 0
    result = await ask(3, scenario="appliance_overlap", hours=2, loads=["sensor.washer_energy", "sensor.dryer_energy"])
    assert (result["overlap_watts"], result["separate_watts"], result["energy_kwh"]) == (2000, 1200, 4)
    assert result["currency_cost"] is None
    rt.lists["rooms"].upsert({"name": "Private room", "areas": [living.id], "private": True})
    private = await ask(4, scenario="open_window", room=living.id, hours=3)
    assert "error" in private and private["predictions"] == []
    unsubscribe()
    assert not calls

    rt.options["house_scenarios"] = False
    await ws.send_json({"id": 5, "type": "sentient/house/scenario"})
    assert not (await ws.receive_json())["success"]


async def test_saved_baseline_records_later_recorder_evidence(recorder_mock, hass, hass_ws_client, hass_admin_user, freezer):
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, house_model=True, house_scenarios=True)
    rt = entry.runtime_data
    living, _ = configure(hass, rt)
    rt.options["heating_entities"] = [LIVING]
    model = rt.house_model
    room = thermal.Room(loss=.2, gain=3, own_gain=0, steady=0, hours=100, error=.45, nothing=2, checks=20)
    model.rooms[living.id] = {"model": room.dump()}
    model.zones[LIVING] = {"model": room.dump()}
    thermostat(hass, LIVING, 19, 21, "heating")
    temperature(hass, TEMP, 19)
    temperature(hass, "sensor.outdoor_temperature", 9)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/house/scenario", "scenario": "open_window",
                        "room": living.id, "record": True, "hours": 1})
    initial = (await ws.receive_json())["result"]["predictions"][0]
    target = dt_util.parse_datetime(initial["through"])
    freezer.move_to(target)
    temperature(hass, TEMP, 20.3)
    await async_wait_recording_done(hass)
    freezer.move_to(target + timedelta(minutes=11))
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json({"id": 2, "type": "sentient/house/scenario", "prediction": initial["id"]})
    result = (await ws.receive_json())["result"]["predictions"][0]
    assert result["status"] == "observed" and result["observed"] == 20.3
    assert result["difference"] == round(20.3 - initial["expected"], 1)
    assert result["observed_at"] == target.isoformat()
