"""The house model: rooms learned from real recorder statistics, what devices cost, what's normal, and "what if?"."""

from datetime import datetime, timedelta
import math
import random

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.util import session_scope
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er, llm
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import thermal, what_if
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.house_model import calling, hourly, running_watts, usual

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.lounge"], "default_speaker": "assist_satellite.lounge",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00", "voice_agent": "conversation.ai", "energy_price": 25.0}
HEATER, OUTSIDE, LOUNGE = "climate.main", "sensor.outside_temperature", "sensor.lounge_temperature"
KETTLE, KETTLE_POWER = "sensor.kettle_energy", "sensor.kettle_power"
TRUE = thermal.Room(loss=0.03, gain=1.2, own_gain=0, steady=0, hours=0, error=0, nothing=0, checks=0)


def made_up(hours: int, first: int = 0, noise: float = 0.05, own: bool = False):
    """A made-up room that obeys the physics: on from 6 to 9 and from 16 to 21, and some of the odd hours."""
    rng = random.Random(7)
    temps, outside, on, extra = {}, {}, {}, {}
    temp = 17.0
    for h in range(first, first + hours):
        outside[h] = 6 + 4 * math.sin((h - 9) / 24 * 2 * math.pi) + 2 * math.sin(h / 60)
        on[h] = 1.0 if h % 24 in (6, 7, 8, 16, 17, 18, 19, 20) else 0.0
        extra[h] = 1.0 if own and h % 24 in (21, 22) and (h // 24) % 2 else 0.0
    for h in range(first, first + hours):
        temps[h] = temp + rng.uniform(-noise, noise)
        half = (on[h] + on.get(h + 1, 0)) / 2
        temp += TRUE.change(temp, outside[h], half) + 2.0 * (extra[h] + extra.get(h + 1, 0)) / 2
    return temps, outside, on, extra


# ----- the sums ------------------------------------------------------------------------------------------------
def test_a_room_is_learned_and_checked_on_days_it_never_saw() -> None:
    temps, outside, on, _ = made_up(24 * 14)
    room, why = thermal.learn(temps, outside, on)
    assert why == "learned"
    assert room.loss == pytest.approx(0.03, abs=0.006) and room.gain == pytest.approx(1.2, abs=0.12)
    assert room.error < 0.3 < room.nothing and room.checks >= thermal.MIN_CHECKS


def test_daily_room_pattern_recovers_a_previously_unqualified_fit():
    rng = random.Random(19)
    outside = {h: 7 + 2 * math.sin(h / 35) for h in range(336)}
    on = {h: float(rng.random() < .35) for h in outside}
    temps, temp = {}, 19.0
    for h in outside:
        temps[h] = temp + rng.uniform(-.03, .03)
        temp += .025 * (outside[h] - temp) + .8 * (on[h] + on.get(h + 1, 0)) / 2 + math.sin(math.tau * h / 24)
    assert thermal.learn(temps, outside, on)[0] is None
    model, why = thermal.learn(temps, outside, on, daily_patterns=True)
    assert why == "learned" and model.checks >= thermal.MIN_CHECKS
    assert model.daily_sin == pytest.approx(1.0, abs=.05)
    assert model.error < .25 and model.error < model.nothing * thermal.BETTER_THAN_NOTHING


def test_room_pattern_uses_absolute_hour_and_preserves_old_models():
    old = thermal.Room(.03, 1.2, 0, 0, 300, .2, .8, 50)
    old_fields = old.dump()
    for key in ("daily_sin", "daily_cos", "daily2_sin", "daily2_cos"):
        old_fields.pop(key)
    assert thermal.Room(**old_fields) == old
    cycle = thermal.Room(**old_fields, daily_sin=.3)
    morning = thermal.look_ahead(old, {"a": cycle}, {"a": 20}, 20, lambda _: 20, lambda _: None, 1,
                                start_hour=6)
    evening = thermal.look_ahead(old, {"a": cycle}, {"a": 20}, 20, lambda _: 20, lambda _: None, 1,
                                start_hour=18)
    assert morning["rooms"]["a"][-1] > 20 > evening["rooms"]["a"][-1]
    assert morning["zone"] == evening["zone"]
    assert morning["hours_on"] == evening["hours_on"] == 0


def test_a_rooms_own_heater_is_told_apart_from_the_main_heating() -> None:
    temps, outside, on, extra = made_up(24 * 14, own=True)
    room, _ = thermal.learn(temps, outside, on, extra)
    assert room.gain == pytest.approx(1.2, abs=0.15) and room.own_gain == pytest.approx(2.0, abs=0.25)


def test_nothing_is_claimed_without_evidence() -> None:
    temps, outside, on, _ = made_up(24 * 14)
    short = {h: t for h, t in temps.items() if h < 40}
    assert thermal.learn(short, outside, on)[0] is None and "usable hours" in thermal.learn(short, outside, on)[1]
    assert thermal.learn(temps, outside, dict.fromkeys(on, 0.0))[0] is None  # never heated: can't tell what heating does
    rng = random.Random(1)
    room, why = thermal.learn({h: 18 + rng.uniform(-2, 2) for h in temps}, outside, on)
    assert room is None and why != "learned"  # a sensor that wanders by itself is never taken for a model
    rng = random.Random(1)
    assert thermal.learn({h: 18 + rng.uniform(-2, 2) for h in temps}, outside, on, daily_patterns=True)[0] is None


def test_looking_ahead_holds_the_target_and_cools_when_off() -> None:
    room = thermal.Room(loss=0.03, gain=1.2, own_gain=0, steady=0, hours=300, error=0.2, nothing=0.8, checks=50)
    held = thermal.look_ahead(room, {"a": room}, {"a": 18.0}, 18.0, lambda _h: 5.0, lambda _h: 20.0, 12)
    assert max(held["zone"]) <= 20.001 and held["zone"][-1] == pytest.approx(20.0, abs=0.01)
    assert held["on"][-1] == pytest.approx(thermal.hold(room, 20.0, 5.0), abs=0.02)
    off = thermal.look_ahead(room, {}, {}, 20.0, lambda _h: 5.0, lambda _h: None, 10)
    assert off["hours_on"] == 0 and off["zone"][-1] == pytest.approx(5 + 15 * math.exp(-0.3), abs=0.1)
    assert thermal.first_at(held["zone"], 20.0, True) and thermal.first_at(off["zone"], 30.0, True) is None


def test_whether_a_thermostat_is_asking_for_heat(hass: HomeAssistant) -> None:
    def state(mode, **attrs):
        hass.states.async_set("climate.x", mode, attrs)
        return calling(hass.states.get("climate.x"))

    assert state("heat", hvac_action="idle", temperature=25, current_temperature=18) is False  # its own word wins
    assert state("heat_cool", temperature=20, current_temperature=18) is True
    assert state("heat_cool", temperature=15, current_temperature=18) is False
    assert state("off", temperature=20, current_temperature=18) is False
    assert state("unavailable") is None and state("heat", temperature=20) is None


def test_usual_needs_days_and_running_power_ignores_standby() -> None:
    assert usual([1.0] * 6, "energy") is None
    band = usual([1.0, 1.1, 0.9, 1.0, 1.2, 1.0, 1.0, 9.0], "energy")
    assert band["usual"] == 1.0 and band["high"] < 2  # one odd day doesn't widen what's normal
    assert running_watts([0.4, 0.4, 0.4, 2900, 3000, 0.4]) == 2950
    assert running_watts([0.4, 0.5]) is None and running_watts([]) is None


# ----- the whole thing, from the recorder ----------------------------------------------------------------------
async def _setup(hass: HomeAssistant, freezer, **extra) -> MockConfigEntry:
    """Two weeks of a made-up house in the real recorder, then Sentient with the house model on."""
    hass.config.currency = "GBP"
    lounge = ar.async_get(hass).async_get_or_create("Lounge")
    registry = er.async_get(hass)
    for name in ("lounge_temperature", "lounge_tablet_cpu_temperature"):
        entry = registry.async_get_or_create("sensor", "zha", name, suggested_object_id=name)
        registry.async_update_entity(entry.entity_id, area_id=lounge.id)
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    hours = 24 * 14
    first = int(now.timestamp() // 3600) - hours
    temps, outside, on, _ = made_up(hours, first)
    degrees = {"device_class": "temperature", "unit_of_measurement": "°C", "state_class": "measurement"}

    def at(h: int) -> datetime:
        return dt_util.utc_from_timestamp(h * 3600)

    batches = []

    def load(entity: str, unit: str, kind: str, rows: list[dict], total: bool = False) -> None:
        batches.append(({"mean_type": StatisticMeanType.NONE if total else StatisticMeanType.ARITHMETIC,
                         "has_sum": total, "name": None, "source": "recorder", "statistic_id": entity,
                         "unit_class": kind, "unit_of_measurement": unit}, rows))

    def write() -> None:
        """All at once: importing them one by one takes a minute in the test recorder."""
        with session_scope(hass=hass) as session:
            for meta, rows in batches:
                session.add(row := StatisticsMeta.from_meta(meta))
                session.flush()
                session.bulk_save_objects([Statistics.from_stats(row.id, r) for r in rows])

    for entity, values in ((LOUNGE, temps), (OUTSIDE, outside)):
        load(entity, "°C", "temperature", [{"start": at(h), "mean": v, "min": v, "max": v} for h, v in values.items()])
        hass.states.async_set(entity, f"{values[first + hours - 1]:.2f}", {**degrees, "friendly_name": entity})
    boils = {h: 0.1 if dt_util.as_local(at(h)).hour in (8, 13, 18) else 0.0 for h in temps}
    total, rows = 0.0, []
    for h, used in boils.items():
        total += used
        rows.append({"start": at(h), "state": total, "sum": total})
    load(KETTLE, "kWh", "energy", rows, total=True)
    load(KETTLE_POWER, "W", "power", [{"start": at(h), "mean": u * 1000, "min": 0, "max": 3000 if u else 0.5} for h, u in boils.items()])
    hass.states.async_set(KETTLE, str(total), {"device_class": "energy", "unit_of_measurement": "kWh",
                                               "state_class": "total", "source": KETTLE_POWER, "friendly_name": "Kettle energy"})
    hass.states.async_set(KETTLE_POWER, "0", {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"})
    await get_instance(hass).async_add_executor_job(write)
    for h in temps:  # the thermostat reads the lounge's air and asks for 21 when it's on
        hass.states.async_set(HEATER, "heat_cool", {"current_temperature": round(temps[h], 2), "temperature": 30 if on[h] else 5,
                                                    "friendly_name": "Heating"}, timestamp=h * 3600)
    hass.states.async_set(HEATER, "heat_cool", {"current_temperature": round(temps[max(temps)], 2), "temperature": 21,
                                                "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.lounge", "idle", {"supported_features": 3})
    await async_wait_recording_done(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={**OPTIONS, "house_model": True, "heating_entities": [HEATER], **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


@pytest.fixture
def kettle_on_the_energy_dashboard(monkeypatch):
    async def prefs(_hass):
        return {"device_consumption": [{"stat_consumption": KETTLE, "name": "Kettle"}]}

    monkeypatch.setattr("custom_components.sentient.energy._prefs", prefs)


async def test_it_learns_the_house_from_the_recorder(recorder_mock, hass: HomeAssistant, freezer, kettle_on_the_energy_dashboard) -> None:
    rt = (await _setup(hass, freezer)).runtime_data
    model = rt.house_model
    assert model.problem is None and model.learned_at  # nothing learned before: it learned as it started
    lounge = ar.async_get(hass).async_get_area_by_name("Lounge").id
    assert model.room_sensors() == {lounge: [LOUNGE]}  # never the tablet's own chip
    assert model.usuals[KETTLE]["latest"] == pytest.approx(0.3)  # yesterday: today, half over, is never taken for a whole day
    for learned in (model.room(lounge), model.zone(HEATER)):
        assert learned.loss == pytest.approx(0.03, abs=0.01) and learned.gain == pytest.approx(1.2, abs=0.2)
    kettle = model.device(KETTLE)
    assert kettle["kwh_a_day"] == pytest.approx(0.3, abs=0.01) and kettle["watts"] == 3000
    assert kettle["cost_a_day"] == pytest.approx(0.07, abs=0.011) and kettle["cost_an_hour"] == 0.75
    assert model.device("Kettle")["energy"] == KETTLE and model.device("switch.nothing") is None
    assert model.normal(KETTLE)["usual"] == pytest.approx(0.3, abs=0.01) and model.unusual() == []
    report = model.report()
    assert report["rooms"][0]["room"] == "Lounge" and report["rooms"][0]["learned"]


async def test_what_if_the_heating_were_off_or_higher(recorder_mock, hass: HomeAssistant, freezer, kettle_on_the_energy_dashboard) -> None:
    rt = (await _setup(hass, freezer, heating_burn_kw=10, heating_energy_price_kwh=0.07)).runtime_data
    off = await what_if.async_heating(hass, rt, temperature=None, hours=8)
    assert off["heating_on_hours"] == 0 and off["heating_on_hours_as_set_now"] > 0
    lounge = off["rooms"][0]
    assert lounge["room"] == "Lounge" and lounge["at_the_end"] < lounge["as_set_now"]
    assert off["cost"] == "£0.00" and off["cost_is"].startswith("an estimate")
    up = await what_if.async_heating(hass, rt, temperature=25, hours=12)
    assert up["thermostat"]["at_the_end"] == pytest.approx(25, abs=0.1) and ":" in up["reaches_it_at"]
    assert up["heating_on_hours"] > up["heating_on_hours_as_set_now"]
    assert (await what_if.async_heating(hass, rt, temperature=40, hours=2))["reaches_it_at"] == "not within 2 hours"
    assert hass.states.get(HEATER).attributes["temperature"] == 21  # asking changes nothing


async def test_a_cost_that_isnt_known_is_never_made_up(recorder_mock, hass: HomeAssistant, freezer, kettle_on_the_energy_dashboard) -> None:
    rt = (await _setup(hass, freezer, heating_energy_price_kwh=0.07)).runtime_data
    out = await what_if.async_heating(hass, rt, temperature=20, hours=4)
    assert out["cost"].startswith("not known") and "cost_as_set_now" not in out
    assert what_if.device(hass, rt, KETTLE, 0.5)["cost"] == "£0.38"
    assert "error" in what_if.device(hass, rt, "switch.nothing", 1)


async def _ask(hass: HomeAssistant, **args):
    from custom_components.sentient.llm_api import WhatIfTool

    tool = WhatIfTool()
    return await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=tool.parameters(args)),
                                 llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None))


async def test_the_voice_can_ask_and_off_means_off(recorder_mock, hass: HomeAssistant, freezer, kettle_on_the_energy_dashboard) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component

    await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, freezer)
    for entity in (HEATER, KETTLE):
        async_expose_entity(hass, "conversation", entity, True)
    assert (await _ask(hass, about="heating", temperature=None, hours=6))["heating_on_hours"] == 0
    assert (await _ask(hass, about="device", device=KETTLE, hours=1))["cost"] == "£0.75"
    assert (await _ask(hass, about="rooms"))["rooms"][0]["learned"]
    async_expose_entity(hass, "conversation", HEATER, False)
    assert "error" in await _ask(hass, about="heating", temperature=20)
    hass.config_entries.async_update_entry(entry, options={**entry.data, "house_model": False})
    await hass.async_block_till_done()
    model = entry.runtime_data.house_model
    assert "switched off" in (await _ask(hass, about="rooms"))["error"]
    assert model.room(next(iter(model.rooms))) is None and model.device(KETTLE) is None  # kept, but not used


async def test_history_that_cant_be_read_keeps_what_was_learned(recorder_mock, hass: HomeAssistant, freezer, monkeypatch, kettle_on_the_energy_dashboard) -> None:
    model = (await _setup(hass, freezer)).runtime_data.house_model
    before = dict(model.rooms)

    async def broken(_energy):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(model, "_async_read", broken)
    await model.async_learn()
    assert model.rooms == before and model.problem


def test_an_hour_with_a_hole_in_it_is_left_out(hass: HomeAssistant) -> None:
    states = []
    for stamp, value in ((0, "10"), (1800, "20"), (3600, "unavailable"), (5400, "20"), (7200, "30")):
        hass.states.async_set("sensor.x", value, timestamp=360000 + stamp, force_update=True)
        states.append(hass.states.get("sensor.x"))
    out = hourly(states, lambda s: float(s.state) if s.state != "unavailable" else None, dt_util.utc_from_timestamp(370800))
    assert out == {100: 15.0, 102: 30.0}



async def test_updated_fit_relearns_once_without_waiting_for_tomorrow(hass, freezer, monkeypatch):
    from unittest.mock import AsyncMock
    from custom_components.sentient.house_model import FIT_VERSION, HouseModel

    legacy = {"learned_at": dt_util.utcnow().isoformat(), "rooms": {"lounge": {"model": TRUE.dump()}}}
    old = HouseModel(hass, "legacy", {"house_model": True}, lambda: None)
    monkeypatch.setattr(old._store, "async_load", AsyncMock(return_value=legacy))
    run = AsyncMock()
    monkeypatch.setattr(old, "_async_nightly", run)
    await old.async_start()
    await hass.async_block_till_done(wait_background_tasks=True)
    run.assert_awaited_once()
    assert old.room("lounge") is not None  # existing evidence stays available while it refits
    old.async_stop()

    fresh = HouseModel(hass, "new", {"house_model": True}, lambda: None)
    monkeypatch.setattr(fresh._store, "async_load", AsyncMock(return_value={**legacy, "fit_version": FIT_VERSION}))
    run = AsyncMock()
    monkeypatch.setattr(fresh, "_async_nightly", run)
    await fresh.async_start()
    await hass.async_block_till_done(wait_background_tasks=True)
    run.assert_not_awaited()  # ordinary reloads still do not repeatedly refit
    fresh.async_stop()
