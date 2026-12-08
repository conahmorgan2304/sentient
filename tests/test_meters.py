"""Utility meters: today's use against the past week, and a leak worth saying out loud."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.sentient import meters

WATER = "sensor.water"
GAS = "sensor.gas"


def at(hour: int, day: int = 22) -> datetime:
    """A local time on the 22nd of October 2026."""
    return datetime(2026, 10, day, hour, 0, tzinfo=dt_util.get_default_time_zone())


def rows(hours: dict[int, float], day: int = 22) -> list[dict]:
    """Statistics rows for one day: what changed in each hour."""
    return [{"start": dt_util.as_utc(at(hour, day)).timestamp(), "change": change}
            for hour, change in hours.items()]


def week(today: dict[int, float], past: dict[int, float]) -> list[dict]:
    """Eight days of rows: today, and the same hours over the past week."""
    out: list[dict] = []
    for day_offset in range(0, 8):
        day = 22 - day_offset
        out += rows(today if day_offset == 0 else past, day)
    return out


def meter(medium: str = "water", unit: str = "m³", entity_id: str = WATER) -> dict:
    """A meter as the settings and the Energy dashboard would describe it."""
    return {"id": entity_id, "medium": medium, "name": entity_id.split(".")[-1].capitalize(),
            "unit": unit, "kind": "total_increasing", "state_class": "total_increasing"}


def recorder(rows_for: dict[str, list[dict]], recent: dict[str, list[dict]] | None = None):
    """A recorder that hands back canned statistics rows."""
    async def executor(fn, *args):
        return fn(*args)

    def statistics_during_period(_hass, _start, _end, statistic_ids, period, _units, _types):
        source = recent if period == "5minute" else rows_for
        return {stat: (source or {}).get(stat, []) for stat in statistic_ids}

    instance = SimpleNamespace(async_add_executor_job=executor)
    return (patch("homeassistant.components.recorder.get_instance", return_value=instance),
            patch("homeassistant.components.recorder.statistics.statistics_during_period",
                  side_effect=statistics_during_period))


async def report(hass: HomeAssistant, meters_list: list[dict], rows_for: dict[str, list[dict]],
                 away: dict | None = None, recent: dict[str, list[dict]] | None = None) -> dict:
    """The report for these meters, with these readings."""
    instance_patch, stats_patch = recorder(rows_for, recent)
    hass.config.components.add("recorder")
    with patch.object(meters, "_meters", return_value=meters_list), instance_patch, stats_patch:
        return await meters.async_report(hass, away=away)


async def test_today_is_compared_with_the_past_week(hass: HomeAssistant, freezer) -> None:
    """Today so far against the same time over the past week."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.02 for hour in range(0, 18)}  # 20 litres an hour
    past = {hour: 0.005 for hour in range(0, 18)}  # 5 litres an hour
    result = await report(hass, [meter()], {WATER: week(today, past)})
    section = result["media"][0]
    assert section["medium"] == "water"
    assert section["today"] == 360.0  # litres, not the meter's own m³
    assert section["usual"] == 90.0
    assert section["unusual"] is True
    assert section["times_usual"] == 4.0


async def test_the_past_days_are_compared_over_the_same_hours(hass: HomeAssistant, freezer) -> None:
    """Today and the past days are measured over the same number of hours."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.02 for hour in range(0, 18)}
    past = {hour: 0.005 for hour in range(0, 19)}  # one hour more than today has
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["media"][0]["today"] == 360.0
    assert result["media"][0]["usual"] == 90.0


async def test_one_busy_hour_is_not_yet_a_leak(hass: HomeAssistant, freezer) -> None:
    """A single busy hour is ordinary use, not a tap that will not stop."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 17)}
    today[17] = 0.02  # 20 litres in the last hour, but only that hour
    past = {hour: 0.005 for hour in range(0, 18)}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["alerts"] == []


async def test_two_hours_of_water_are_called_a_leak(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 16)}
    today[16] = 0.02
    today[17] = 0.02
    past = {hour: 0.005 for hour in range(0, 18)}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert [a["reason"] for a in result["alerts"]] == ["sustained"]
    assert result["alerts"][0]["litres_per_hour"] == 20.0


async def test_a_burst_is_spotted(hass: HomeAssistant, freezer) -> None:
    """A lot of water in one hour: a burst pipe, or something that will not stop."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 17)}
    today[17] = 0.25  # 250 litres in one hour
    past = {hour: 0.005 for hour in range(0, 18)}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert [a["reason"] for a in result["alerts"]] == ["burst"]
    assert result["alerts"][0]["litres"] == 250.0


async def test_water_running_with_nobody_home(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 17)}
    today[17] = 0.02
    past = {hour: 0.005 for hour in range(0, 18)}
    away = {"away": True, "since": at(14, 22)}
    result = await report(hass, [meter()], {WATER: week(today, past)}, away=away)
    assert [a["reason"] for a in result["alerts"]] == ["away"]


async def test_nobody_home_but_the_hour_was_not_empty_house_time(hass: HomeAssistant, freezer) -> None:
    """Water that ran before everyone left is not a leak."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 17)}
    today[17] = 0.02
    past = {hour: 0.005 for hour in range(0, 18)}
    away = {"away": True, "since": at(17, 22) + timedelta(minutes=30)}
    result = await report(hass, [meter()], {WATER: week(today, past)}, away=away)
    assert result["alerts"] == []


async def test_gas_is_never_called_a_leak(hass: HomeAssistant, freezer) -> None:
    """Heating runs on gas, so a busy hour is normal: only water is judged for leaks."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.25 for hour in range(0, 18)}
    past = {hour: 0.005 for hour in range(0, 18)}
    result = await report(hass, [meter("gas", "m³", GAS)], {GAS: week(today, past)})
    assert result["alerts"] == []
    assert result["media"][0]["medium"] == "gas"


async def test_a_meter_that_was_reset_is_not_counted(hass: HomeAssistant, freezer) -> None:
    """A meter that went backwards is not consumption."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 18)}
    today[17] = -0.4  # the meter was reset
    past = {hour: 0.005 for hour in range(0, 18)}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["media"][0]["today"] == 85.0  # 17 hours of 5 litres, the reset left out


async def test_meters_in_different_units_are_converted(hass: HomeAssistant, freezer) -> None:
    """Gallons are litres once converted: both meters count towards the total."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.02 for hour in range(0, 18)}
    past = {hour: 0.005 for hour in range(0, 18)}
    other = meter("water", "gal", "sensor.gallons")
    result = await report(hass, [meter(), other], {WATER: week(today, past), "sensor.gallons": week(today, past)})
    section = result["media"][0]
    assert section["today"] == 361.363  # 360 litres and 0.36 gallons
    assert section["unconverted"] == []


async def test_a_meter_in_an_unknown_unit_is_left_out(hass: HomeAssistant, freezer) -> None:
    """A unit that can't be converted is not guessed at: it is left out of the total."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.02 for hour in range(0, 18)}
    past = {hour: 0.005 for hour in range(0, 18)}
    other = meter("water", "barrels", "sensor.barrels")
    result = await report(hass, [meter(), other], {WATER: week(today, past), "sensor.barrels": week(today, past)})
    section = result["media"][0]
    assert section["today"] == 360.0
    assert section["unconverted"] == ["Barrels"]
    assert "note" in section


async def test_the_energy_dashboard_water_meter_is_found(hass: HomeAssistant) -> None:
    """The Water tab on the Energy dashboard is read without any list to keep."""
    prefs = {"energy_sources": [{"type": "water", "stat_energy_from": WATER}],
             "device_consumption_water": [{"stat_consumption": "sensor.tap"}]}
    with patch.object(meters, "_prefs", return_value=prefs):
        found = await meters._meters(hass)
    assert [m["id"] for m in found] == [WATER, "sensor.tap"]
    assert [m["medium"] for m in found] == ["water", "water"]


async def test_a_chosen_sensor_is_used_when_there_is_no_dashboard(hass: HomeAssistant) -> None:
    """A meter chosen in the settings counts too."""
    hass.states.async_set(WATER, "12.5", {"device_class": "water", "state_class": "total_increasing",
                                          "unit_of_measurement": "m³"})
    with patch.object(meters, "_manual", return_value=[WATER]):
        found = await meters._meters(hass)
    assert found[0]["id"] == WATER
    assert found[0]["medium"] == "water"
    assert found[0]["unit"] == "m³"


async def test_a_flow_sensor_spots_a_burst_at_once(hass: HomeAssistant) -> None:
    """A flow sensor says how fast the water is running, so a burst is seen straight away."""
    hass.states.async_set("sensor.flow", "12", {"unit_of_measurement": "L/min",
                                                "state_class": "measurement"})
    with patch.object(meters, "_flow_sensors", return_value=["sensor.flow"]):
        alerts = meters._flow_alerts(hass, at(18, 22))
    assert alerts[0]["reason"] == "flow"
    assert alerts[0]["litres_per_hour"] == 720.0


async def test_a_slow_flow_is_not_a_burst(hass: HomeAssistant) -> None:
    """A trickle is not a burst."""
    hass.states.async_set("sensor.flow", "0.5", {"unit_of_measurement": "L/min",
                                                 "state_class": "measurement"})
    with patch.object(meters, "_flow_sensors", return_value=["sensor.flow"]):
        assert meters._flow_alerts(hass, at(18, 22)) == []


async def test_a_burst_in_the_last_half_hour_is_spotted(hass: HomeAssistant, freezer) -> None:
    """A meter that reports often enough shows the burst before the hour is over."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 18)}
    past = {hour: 0.005 for hour in range(0, 18)}
    recent = [{"start": dt_util.as_utc(at(18, 22)).timestamp(), "change": 0.15},
              {"start": dt_util.as_utc(at(18, 22) + timedelta(minutes=5)).timestamp(), "change": 0.15}]
    result = await report(hass, [meter()], {WATER: week(today, past)}, recent={WATER: recent})
    assert [a["reason"] for a in result["alerts"]] == ["burst"]
    assert result["alerts"][0]["litres"] == 300.0


async def test_a_much_busier_hour_than_usual_is_a_burst(hass: HomeAssistant, freezer) -> None:
    """Ten times the usual for that hour of the day is worth a look."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 17)}
    today[17] = 0.12  # 120 litres, where 5 is usual
    past = {hour: 0.005 for hour in range(0, 18)}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert [a["reason"] for a in result["alerts"]] == ["burst"]
    assert result["alerts"][0]["litres"] == 120.0


async def test_a_slightly_busier_hour_is_not_a_burst(hass: HomeAssistant, freezer) -> None:
    """A bit more than usual is ordinary use."""
    freezer.move_to(at(18, 22) + timedelta(minutes=30))
    today = {hour: 0.005 for hour in range(0, 17)}
    today[17] = 0.03  # 30 litres, where 2 is usual
    past = {hour: 0.002 for hour in range(0, 18)}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["alerts"] == []


async def test_the_watch_says_a_leak_once_and_again_later(hass: HomeAssistant) -> None:
    """One alarm for a leak, another only after a few hours."""
    speech = SimpleNamespace(options={"speakers": ["speaker.kitchen"]}, async_say=AsyncMock())
    rt = SimpleNamespace(speech=speech, timeline=Mock(), away=None)
    watch = meters.MeterWatch(hass, "entry", {}, lambda: rt)
    watch._save = Mock()
    alert = {"id": WATER, "name": "Water", "medium": "water", "reason": "sustained",
             "litres_per_hour": 20.0, "since": at(16, 22).isoformat()}
    with patch.object(meters, "async_report", return_value={"enabled": True, "media": [], "alerts": [alert]}):
        await watch._async_check()
        await watch._async_check()
    assert speech.async_say.await_count == 1
    assert rt.timeline.add.call_count == 1

    watch.alerts[WATER]["last_said"] = (dt_util.utcnow() - timedelta(hours=7)).isoformat()
    with patch.object(meters, "async_report", return_value={"enabled": True, "media": [], "alerts": [alert]}):
        await watch._async_check()
    assert speech.async_say.await_count == 2


async def test_the_watch_says_when_the_water_stops(hass: HomeAssistant) -> None:
    """A leak that stops is worth a word too."""
    speech = SimpleNamespace(options={}, async_say=AsyncMock())
    rt = SimpleNamespace(speech=speech, timeline=Mock(), away=None)
    watch = meters.MeterWatch(hass, "entry", {}, lambda: rt)
    watch._save = Mock()
    watch.alerts = {WATER: {"reason": "sustained", "last_said": dt_util.utcnow().isoformat()}}
    with patch.object(meters, "async_report", return_value={"enabled": True, "media": [], "alerts": []}):
        await watch._async_check()
    assert WATER not in watch.alerts
    assert rt.timeline.add.call_count == 1
    assert "stopped" in rt.timeline.add.call_args.args[1]
