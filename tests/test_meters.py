"""Utility meters: today's use against the past week, and a leak worth saying out loud.

The numbers are litres, as a household would use them: a shower in the morning, the
dishwasher in the evening, nothing at night. A meter that runs through the night is a
leak; a busy evening is not.
"""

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


def litres(when: dict[int, float]) -> dict[int, float]:
    """Litres used in each hour, as the meter's own m³."""
    return {hour: amount / 1000 for hour, amount in when.items()}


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


def recorder(rows_for: dict[str, list[dict]], recent: dict[str, list[dict]] | None = None,
             units: dict[str, str] | None = None):
    """A recorder that hands back canned statistics rows."""
    async def executor(fn, *args):
        return fn(*args)

    def statistics_during_period(_hass, _start, _end, statistic_ids, period, _units, _types):
        source = recent if period == "5minute" else rows_for
        return {stat: (source or {}).get(stat, []) for stat in statistic_ids}

    def get_metadata(_hass, statistic_ids=None, **_kwargs):
        return {stat: (1, {"unit_of_measurement": unit, "has_sum": True})
                for stat, unit in (units or {}).items()}

    instance = SimpleNamespace(async_add_executor_job=executor)
    return (patch("homeassistant.components.recorder.get_instance", return_value=instance),
            patch("homeassistant.components.recorder.statistics.statistics_during_period",
                  side_effect=statistics_during_period),
            patch("homeassistant.components.recorder.statistics.get_metadata", side_effect=get_metadata))


async def report(hass: HomeAssistant, meters_list: list[dict], rows_for: dict[str, list[dict]],
                 away: dict | None = None, recent: dict[str, list[dict]] | None = None,
                 units: dict[str, str] | None = None) -> dict:
    """The report for these meters, with these readings."""
    recorded = {m["id"]: m["unit"] for m in meters_list if m.get("unit")}
    instance_patch, stats_patch, meta_patch = recorder(rows_for, recent, {**recorded, **(units or {})})
    hass.config.components.add("recorder")
    with patch.object(meters, "_meters", return_value=meters_list), instance_patch, stats_patch, meta_patch:
        return await meters.async_report(hass, away=away)


# a normal day: a shower in the morning, the dishwasher in the evening, nothing at night
NORMAL = litres({7: 40, 8: 25, 18: 25, 19: 20})
USUAL = litres({7: 35, 8: 25, 18: 20, 19: 15})
BUSY = litres({7: 40, 8: 25, 18: 90, 19: 60})


async def test_today_is_compared_with_the_past_week(hass: HomeAssistant, freezer) -> None:
    """Today so far against the same time over the past week."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    result = await report(hass, [meter()], {WATER: week(BUSY, USUAL)})
    section = result["media"][0]
    assert section["medium"] == "water"
    assert section["today"] == 215.0  # litres, not the meter's own m³
    assert section["usual"] == 95.0
    assert section["unusual"] is True
    assert section["times_usual"] == 2.3


async def test_the_past_days_are_compared_over_the_same_hours(hass: HomeAssistant, freezer) -> None:
    """Today and the past days are measured over the same number of hours."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = litres({hour: 20 for hour in range(0, 21)})
    past = litres({hour: 5 for hour in range(0, 22)})  # an hour more than today has
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["media"][0]["today"] == 420.0
    assert result["media"][0]["usual"] == 105.0


async def test_two_hours_of_water_at_night_are_a_leak(hass: HomeAssistant, freezer) -> None:
    """Nobody uses water at two in the morning: that is a leak, not a shower."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({2: 10, 3: 10})}
    result = await report(hass, [meter()], {WATER: week(today, USUAL)})
    assert [a["reason"] for a in result["alerts"]] == ["night"]
    assert result["alerts"][0]["litres"] == 20.0


async def test_water_every_night_is_not_a_leak(hass: HomeAssistant, freezer) -> None:
    """A household that always waters the garden at night is left alone."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({2: 10, 3: 10})}
    past = {**USUAL, **litres({2: 10, 3: 10})}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["alerts"] == []


async def test_water_hour_after_hour_in_empty_hours_is_a_leak(hass: HomeAssistant, freezer) -> None:
    """Three hours in a row in hours the household normally leaves empty."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({18: 12, 19: 12, 20: 12})}
    past = litres({7: 35, 8: 25})  # those evening hours are usually empty
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert [a["reason"] for a in result["alerts"]] == ["sustained"]


async def test_a_busy_evening_is_not_a_leak(hass: HomeAssistant, freezer) -> None:
    """The real numbers from a household: 21 and 20 litres in two evening hours.

    That is a shower and the dishwasher, not a leak: nothing runs through the night, and
    those hours are not usually empty.
    """
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({19: 21, 20: 20})}
    result = await report(hass, [meter()], {WATER: week(today, USUAL)})
    assert result["alerts"] == []


async def test_a_burst_is_spotted(hass: HomeAssistant, freezer) -> None:
    """A lot of water in one hour: a burst pipe, or something that will not stop."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({20: 250})}
    result = await report(hass, [meter()], {WATER: week(today, USUAL)})
    assert [a["reason"] for a in result["alerts"]] == ["burst"]
    assert result["alerts"][0]["litres"] == 250.0


async def test_a_much_busier_hour_than_usual_is_a_burst(hass: HomeAssistant, freezer) -> None:
    """Ten times the usual for that hour of the day is worth a look."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({20: 120})}
    past = {**USUAL, **litres({20: 5})}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert [a["reason"] for a in result["alerts"]] == ["burst"]
    assert result["alerts"][0]["litres"] == 120.0


async def test_a_slightly_busier_hour_is_not_a_burst(hass: HomeAssistant, freezer) -> None:
    """A bit more than usual is ordinary use."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({20: 30})}
    past = {**USUAL, **litres({20: 2})}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["alerts"] == []


async def test_water_running_with_nobody_home(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({20: 20})}
    away = {"away": True, "since": at(14, 22)}
    result = await report(hass, [meter()], {WATER: week(today, USUAL)}, away=away)
    assert [a["reason"] for a in result["alerts"]] == ["away"]


async def test_nobody_home_but_the_hour_was_not_empty_house_time(hass: HomeAssistant, freezer) -> None:
    """Water that ran before everyone left is not a leak."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, **litres({20: 20})}
    away = {"away": True, "since": at(20, 22) + timedelta(minutes=30)}
    result = await report(hass, [meter()], {WATER: week(today, USUAL)}, away=away)
    assert result["alerts"] == []


async def test_gas_is_never_called_a_leak(hass: HomeAssistant, freezer) -> None:
    """Heating runs on gas, so a busy hour is normal: only water is judged for leaks."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = litres({hour: 0.25 for hour in range(0, 18)})
    past = litres({hour: 0.005 for hour in range(0, 18)})
    result = await report(hass, [meter("gas", "m³", GAS)], {GAS: week(today, past)})
    assert result["alerts"] == []
    assert result["media"][0]["medium"] == "gas"


async def test_a_meter_that_was_reset_is_not_counted(hass: HomeAssistant, freezer) -> None:
    """A meter that went backwards is not consumption."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = {**NORMAL, 20: -0.4}  # the meter was reset
    result = await report(hass, [meter()], {WATER: week(today, USUAL)})
    assert result["media"][0]["today"] == 110.0  # without the reset


async def test_a_meter_without_history_is_not_called_unusual(hass: HomeAssistant, freezer) -> None:
    """A meter that has only just started has nothing to be unusual against."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    result = await report(hass, [meter()], {WATER: week(NORMAL, {})})
    assert result["media"][0]["unusual"] is False
    assert result["media"][0]["times_usual"] is None


async def test_meters_in_different_units_are_converted(hass: HomeAssistant, freezer) -> None:
    """Gallons are litres once converted: both meters count towards the total."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    other = meter("water", "gal", "sensor.gallons")
    result = await report(hass, [meter(), other],
                          {WATER: week(NORMAL, USUAL), "sensor.gallons": week(NORMAL, USUAL)})
    section = result["media"][0]
    assert section["today"] == 110.0 + round(0.11 * 3.785411784, 3)
    assert section["unconverted"] == []


async def test_a_meter_in_an_unknown_unit_is_left_out(hass: HomeAssistant, freezer) -> None:
    """A unit that can't be converted is not guessed at: it is left out of the total."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    other = meter("water", "barrels", "sensor.barrels")
    result = await report(hass, [meter(), other],
                          {WATER: week(NORMAL, USUAL), "sensor.barrels": week(NORMAL, USUAL)})
    section = result["media"][0]
    assert section["today"] == 110.0
    assert section["unconverted"] == ["Barrels"]
    assert "note" in section


async def test_the_unit_comes_from_the_recorder_when_the_entity_has_none(hass: HomeAssistant, freezer) -> None:
    """A meter that says nothing about its unit still counts, with the recorder's unit."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    plain = meter()
    plain["unit"] = None
    result = await report(hass, [plain], {WATER: week(NORMAL, USUAL)}, units={WATER: "m³"})
    assert result["media"][0]["today"] == 110.0
    assert result["media"][0]["unit"] == "L"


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
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    recent = [{"start": dt_util.as_utc(at(21, 22)).timestamp(), "change": 0.15},
              {"start": dt_util.as_utc(at(21, 22) + timedelta(minutes=5)).timestamp(), "change": 0.15}]
    result = await report(hass, [meter()], {WATER: week(NORMAL, USUAL)}, recent={WATER: recent})
    assert [a["reason"] for a in result["alerts"]] == ["burst"]
    assert result["alerts"][0]["litres"] == 300.0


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


async def test_a_slow_leak_is_found_in_the_background(hass: HomeAssistant, freezer) -> None:
    """Water that goes missing quietly, night after night: the hard-to-see loss.

    A leak runs in every hour of the night. Nobody showers every night, and a
    household that is away uses nothing at all.
    """
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    leaking = {**NORMAL, **litres({2: 2, 3: 2, 4: 2})}
    result = await report(hass, [meter()], {WATER: week(leaking, leaking)})
    assert [a["reason"] for a in result["alerts"]] == ["background"]
    assert result["alerts"][0]["litres_per_hour"] == 2.0
    assert result["alerts"][0]["nights"] == 8


async def test_current_away_flow_takes_priority_over_background_loss(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    leaking = {**USUAL, **litres({2: 2, 3: 2, 4: 2})}
    today = {**leaking, **litres({20: 12})}
    result = await report(hass, [meter()], {WATER: week(today, leaking)},
                          away={"away": True, "since": at(18, 22)})
    assert result["alerts"][0]["reason"] == "away"
    assert result["alerts"][0]["litres_per_hour"] == 12.0
    assert result["media"][0]["meters"][0]["background"]["litres_per_hour"] == 2.0


async def test_current_sustained_flow_takes_priority_over_old_night_flow(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    past = litres({2: 2, 3: 2, 4: 2, 7: 30})
    today = {**past, **litres({2: 6, 3: 6, 18: 10, 19: 11, 20: 12})}
    result = await report(hass, [meter()], {WATER: week(today, past)})
    assert result["alerts"][0]["reason"] == "sustained"
    assert result["alerts"][0]["litres_per_hour"] == 12.0


async def test_latest_recent_sustained_run_is_not_hidden_by_an_old_run(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    today = litres({12: 10, 13: 11, 14: 12, 16: 13, 17: 14, 18: 15, 19: 16, 20: 0})
    past = litres({hour: 0 for hour in range(24)})
    result = await report(hass, [meter()], {WATER: week(today, past)})
    [alert] = result["alerts"]
    assert alert["reason"] == "sustained" and alert["litres_per_hour"] == 16.0
    assert alert["since"] == at(17, 22).isoformat()


async def test_stale_run_and_incomplete_recent_run_do_not_alert(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    past = litres({hour: 0 for hour in range(24)})
    for today in (litres({12: 10, 13: 11, 14: 12, 20: 0}),
                  litres({12: 10, 13: 11, 14: 12, 17: 13, 19: 15, 20: 0}),
                  litres({12: 10, 13: 11, 14: 12})):
        result = await report(hass, [meter()], {WATER: week(today, past)})
        assert result["alerts"] == []


async def test_tied_background_nights_do_not_round_up_to_an_alert(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    found = {}
    for offset, amount in enumerate((0.0, 0.0, 0.8, 0.8)):
        found.update({at(hour, 22 - offset): amount for hour in (2, 3, 4)})
    assert meters._background(found) == (0.4, 4)
    assert meters._background_loss(found) is None


async def test_old_hour_is_not_current_away_flow(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    old = {**litres({7: 10}), **litres({8: 20})}
    result = await report(hass, [meter()], {WATER: week(old, old)},
                          away={"away": True, "since": at(6, 22)})
    assert not any(alert["reason"] == "away" for alert in result["alerts"])


async def test_old_burst_is_not_a_fresh_burst_warning(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    result = await report(hass, [meter()], {WATER: week(litres({8: 250}), USUAL)})
    assert not any(alert["reason"] == "burst" for alert in result["alerts"])


async def test_a_nightly_shower_is_not_a_background_loss(hass: HomeAssistant, freezer) -> None:
    """Water in one night hour is somebody up, not a leak."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    showering = {**NORMAL, **litres({2: 12})}
    result = await report(hass, [meter()], {WATER: week(showering, showering)})
    assert result["alerts"] == []
    assert result["media"][0]["meters"][0]["background"] is None


async def test_a_tiny_drip_is_shown_without_being_an_alarm(hass: HomeAssistant, freezer) -> None:
    """A little water every night is shown, but only a real loss is said out loud."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    dripping = {**NORMAL, **litres({2: 0.3, 3: 0.3, 4: 0.3})}
    result = await report(hass, [meter()], {WATER: week(dripping, dripping)})
    assert result["alerts"] == []
    assert result["media"][0]["meters"][0]["background"]["litres_per_hour"] == 0.3


async def test_two_nights_are_not_enough_to_call_a_leak(hass: HomeAssistant, freezer) -> None:
    """A leak needs a few nights before it can be believed."""
    freezer.move_to(at(21, 22) + timedelta(minutes=30))
    leaking = {**NORMAL, **litres({2: 2, 3: 2, 4: 2})}
    rows = week(leaking, leaking)
    # only two nights of history
    short = [row for row in rows if dt_util.as_local(
        dt_util.utc_from_timestamp(row["start"])).date().isoformat() >= "2026-10-21"]
    result = await report(hass, [meter()], {WATER: short})
    assert result["alerts"] == []


async def test_the_watch_says_a_leak_once_and_again_later(hass: HomeAssistant) -> None:
    """One alarm for a leak, another only after a few hours."""
    speech = SimpleNamespace(options={"speakers": ["speaker.kitchen"]}, async_say=AsyncMock())
    rt = SimpleNamespace(speech=speech, timeline=Mock(), away=None)
    watch = meters.MeterWatch(hass, "entry", {}, lambda: rt)
    watch._save = Mock()
    alert = {"id": WATER, "name": "Water", "medium": "water", "reason": "night",
             "litres": 20.0, "since": at(2, 22).isoformat()}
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
    now = dt_util.utcnow()
    watch.alerts = {WATER: {"reason": "night", "last_said": (now - timedelta(hours=2)).isoformat()}}
    with patch.object(meters, "async_report", return_value={"enabled": True, "media": [], "alerts": []}):
        await watch._async_check()
    assert WATER in watch.alerts
    rt.timeline.add.assert_not_called()
    with patch.object(meters, "async_report", return_value={
        "enabled": True, "media": [], "alerts": [], "stopped": {WATER: now.isoformat()},
    }):
        await watch._async_check()
    assert WATER not in watch.alerts
    assert rt.timeline.add.call_count == 1
    assert "stopped" in rt.timeline.add.call_args.args[1]



async def test_recorder_unit_beats_current_sensor_unit(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(23))
    hass.states.async_set(WATER, "700", {"unit_of_measurement": "L"})
    calls = []

    def convert_like_recorder(_hass, _start, _end, _ids, period, units, _types):
        calls.append(units)
        change = .25 if units and units.get("volume") == "m³" else 250
        return {WATER: rows({22: change})} if period == "hour" else {}

    with (
        patch.object(meters, "_meters", return_value=[meter(unit="L")]),
        patch("homeassistant.components.recorder.get_instance", return_value=SimpleNamespace(
            async_add_executor_job=AsyncMock(side_effect=lambda fn, *args: fn(*args)),
        )),
        patch.object(meters, "_recorder_units", return_value={WATER: "m³"}),
        patch("homeassistant.components.recorder.statistics.statistics_during_period",
              side_effect=convert_like_recorder),
    ):
        hass.config.components.add("recorder")
        result = await meters.async_report(hass)
    assert calls == [{"volume": "m³"}, {"volume": "m³"}]
    assert result["media"][0]["today"] == 250
    assert result["alerts"][0]["reason"] == "burst"


async def test_only_explicit_zero_bucket_reports_stopped(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(at(23))
    for reading in ({21: 0}, {22: .001}):
        result = await report(hass, [meter()], {WATER: rows(reading)})
        assert result["stopped"] == {}
    hass.states.async_set(WATER, "unavailable")
    result = await report(hass, [meter()], {WATER: rows({22: 0})})
    assert result["stopped"] == {}
    hass.states.async_set(WATER, "1")
    result = await report(hass, [meter()], {WATER: rows({22: 0})})
    assert WATER in result["stopped"]



async def test_flow_clearance_requires_fresh_non_restored_zero(hass: HomeAssistant) -> None:
    with patch.object(meters, "_flow_sensors", return_value=["sensor.flow"]):
        hass.states.async_set("sensor.flow", "0", {"unit_of_measurement": "L/min", "restored": True})
        stopped = {}
        meters._flow_alerts(hass, dt_util.now(), stopped)
        assert stopped == {}
        hass.states.async_set("sensor.flow", "0", {"unit_of_measurement": "L/min"})
        meters._flow_alerts(hass, dt_util.now() + timedelta(minutes=11), stopped)
        assert stopped == {}
        meters._flow_alerts(hass, dt_util.now(), stopped)
        assert "flow:sensor.flow" in stopped
