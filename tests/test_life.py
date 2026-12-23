"""Life at home: one line a day kept for years, and "when did we last…?", month by month and "what was different?"."""

from datetime import date, timedelta

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.util import session_scope
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import life
from custom_components.sentient.const import DOMAIN

HEATER, DRYER, ENERGY, FRIDGE, OUTSIDE = ("climate.main", "switch.dryer", "sensor.dryer_energy", "sensor.fridge_energy",
                                          "sensor.outside_temperature")
OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.lounge"], "default_speaker": "assist_satellite.lounge",
           "quiet_start": "22:00:00", "quiet_end": "07:00:00", "voice_agent": "conversation.ai", "energy_price": 25.0,
           "heating_entities": [HEATER], "life_memory": True}
NIGHT = (22 * 60, 7 * 60)
H = 3600


def anything(_entity: str) -> bool:
    return True


# ----- the sums ------------------------------------------------------------------------------------------------
def test_a_night_belongs_to_the_evening_it_follows() -> None:
    d = life.day_of(date(2026, 1, 10), NIGHT)
    assert (d.night - d.start, d.morning - d.start, d.end - d.start) == (22 * H, 31 * H, 24 * H)
    late = life.day_of(date(2026, 1, 10), (30, 7 * 60))  # quiet from half past midnight
    assert (late.night - late.start, late.morning - late.start) == (24.5 * H, 31 * H)
    assert life.night_hours({"quiet_start": "00:00:00", "quiet_end": "00:00:00"}) == NIGHT


def test_a_stretch_nobody_recorded_is_not_known() -> None:
    known = life.stretches([(10, False, True), (20, True, False), (40, True, False), (50, False, None), (60, None, True)], 0, 70, False)
    assert known == [(0, 10, False), (10, 20, True), (40, 50, False), (60, 70, True)]  # 20 to 40: it came on unseen
    assert life.stretches([], 0, 10, None) == [] and life.stretches([], 0, 10, True) == [(0, 10, True)]


def test_heating_that_pauses_at_night_was_still_left_on_but_a_light_was_not() -> None:
    d = life.day_of(date(2026, 1, 10), NIGHT)
    changes = [(d.night - H, False, True), (d.night + 2 * H, True, False), (d.night + 3 * H, False, True), (d.morning + H, True, False)]
    known = life.stretches(changes, d.start, d.morning + 2 * H, False)
    heat, lamp = (life.add_up(e, e, changes, known, [d])[0] for e in ("climate.a", "light.a"))
    assert heat.night == heat.night_known == 9 * H and lamp.night == 8 * H
    assert heat.on == lamp.on == 3 * H and heat.known == 24 * H and heat.times == 1


# ----- the whole thing -----------------------------------------------------------------------------------------
def statistics(hass: HomeAssistant, series: dict[str, tuple[bool, dict[date, float]]]) -> None:
    """Daily figures written as one hourly row each, straight into the recorder's long-term statistics."""
    with session_scope(hass=hass) as session:
        for entity, (total, days) in series.items():
            session.add(meta := StatisticsMeta.from_meta({
                "mean_type": StatisticMeanType.NONE if total else StatisticMeanType.ARITHMETIC, "has_sum": total, "name": None,
                "source": "recorder", "statistic_id": entity, "unit_class": "energy" if total else "temperature",
                "unit_of_measurement": "kWh" if total else "°C"}))
            session.flush()
            running, rows = 0.0, []
            for d, value in sorted(days.items()):
                at = dt_util.as_utc(dt_util.start_of_local_day(d)) + timedelta(hours=12)
                running += value
                rows.append({"start": at, "state": running, "sum": running} if total
                            else {"start": at, "mean": value, "min": value - 3, "max": value + 3})
            session.bulk_save_objects([Statistics.from_stats(meta.id, r) for r in rows])


async def _setup(hass: HomeAssistant, monkeypatch, **extra) -> MockConfigEntry:
    """Ten weeks of a made-up house. Two weeks ago: colder, and the dryer was on for far longer."""
    async def prefs(_hass):
        return {"device_consumption": [{"stat_consumption": ENERGY, "name": "Dryer"}, {"stat_consumption": FRIDGE, "name": "Fridge"}]}

    monkeypatch.setattr("custom_components.sentient.energy._prefs", prefs)
    today = dt_util.now().date()
    odd = {monday(today) - timedelta(days=14 - n) for n in range(7)}
    days = [today - timedelta(days=n) for n in range(70, 0, -1)]
    energy = {"device_class": "energy", "unit_of_measurement": "kWh", "state_class": "total_increasing"}
    hass.states.async_set(DRYER, "off", {"friendly_name": "Dryer"})
    hass.states.async_set(ENERGY, "99", {**energy, "friendly_name": "Dryer energy"})
    hass.states.async_set(FRIDGE, "99", {**energy, "friendly_name": "Fridge energy"})
    hass.states.async_set(OUTSIDE, "8", {"friendly_name": "Outside temperature", "device_class": "temperature",
                                         "unit_of_measurement": "°C", "state_class": "measurement"})
    hass.states.async_set("assist_satellite.lounge", "idle", {"supported_features": 3})
    await get_instance(hass).async_add_executor_job(statistics, hass, {
        ENERGY: (True, {d: 6.0 if d in odd else 2.0 for d in days}), FRIDGE: (True, dict.fromkeys(days, 1.0)),
        OUTSIDE: (False, {d: 1.0 if d in odd else 9.0 for d in days})})
    # the heating: off at night, but left on all night five days ago
    left_on = today - timedelta(days=5)
    for n in range(8, 0, -1):
        d = today - timedelta(days=n)
        begin = dt_util.start_of_local_day(d).timestamp()
        for hour, target in ((7, 21), (22, 21 if d == left_on else 12)):
            hass.states.async_set(HEATER, "heat_cool", {"friendly_name": "Heating", "current_temperature": 18, "temperature": target},
                                  timestamp=begin + hour * H)
    await async_wait_recording_done(hass)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, "life_memory": False, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    rows = []
    for d in days:
        begin = dt_util.start_of_local_day(d).timestamp() + 10 * H
        hours = 5 if d in odd else 1.5
        rows += [(begin, DRYER, "Dryer", "switch", None, "off", "on", "device", None, None),
                 (begin + hours * H, DRYER, "Dryer", "switch", None, "on", "off", "device", None, None)]
    brain = entry.runtime_data.brain
    await brain.db.call(lambda c: brain.db.add_changes(c, rows))
    return entry


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


async def _switch(hass: HomeAssistant, entry: MockConfigEntry, **options) -> None:
    hass.config_entries.async_update_entry(entry, options={**entry.options, **options})
    await hass.async_block_till_done(wait_background_tasks=True)


async def _kept(entry: MockConfigEntry, entity: str | None = None) -> list[life.Row]:
    return await entry.runtime_data.brain.db.call(lambda c: life.read(c, [entity] if entity else None))


async def test_when_was_the_heating_last_on_all_night(recorder_mock, hass: HomeAssistant, freezer, monkeypatch) -> None:
    entry = await _setup(hass, monkeypatch)
    rt = entry.runtime_data
    assert await _kept(entry) == []  # switched off: nothing is kept
    await _switch(hass, entry, life_memory=True)
    today = dt_util.now().date()
    kept = await _kept(entry, DRYER)
    assert len(kept) == 70 and kept[-1].day == (today - timedelta(days=1)).isoformat()  # only once the night is over
    assert kept[0].times == 1 and kept[0].on == 1.5 * H

    out = await rt.life.async_last_time("the heating", anything, how="all_night")
    assert out["days_ago"] == 5 and out["times_since_the_record_starts"] == 1 and out["on_for"].startswith("9 h")
    assert out["last"].startswith("the night of") and out["night_means"] == "22:00 to 07:00"
    dryer = await rt.life.async_last_time("dryer", anything, hours=3)
    assert dryer["times_since_the_record_starts"] == 7 and dryer["days_ago"] == (today - monday(today)).days + 8
    never = await rt.life.async_last_time("dryer", anything, how="all_night")
    assert never["last"] is None and "Not since the record starts" in never["say"]
    cold = await rt.life.async_last_time("outside temperature", anything, below=0)
    assert cold["days_ago"] == (today - monday(today)).days + 8 and cold["it_was"] == -2 and cold["days_like_that"] == 7
    lots = await rt.life.async_last_time("dryer energy", anything, above=5)
    assert lots["it_was"] == 6 and lots["figures"] == "a day's total"
    assert "error" in await rt.life.async_last_time("dryer", lambda e: e != DRYER, how="on")


async def test_what_was_different_the_week_the_bill_jumped(recorder_mock, hass: HomeAssistant, freezer, monkeypatch) -> None:
    entry = await _setup(hass, monkeypatch)
    await _switch(hass, entry, life_memory=True)
    out = await entry.runtime_data.life.async_biggest_week(anything)
    week = monday(dt_util.now().date()) - timedelta(days=14)
    assert out["week_with_the_biggest_rise"].startswith(life.nice(week)) and (out["kwh"], out["weeks_before_kwh"]) == (49, 21)
    assert "not the whole house" in out["measured"]
    assert [(e["name"], e["extra_kwh"], e["cost_went"]) for e in out["energy"]] == [("Dryer", 28.0, "up")]  # never the fridge
    assert out["energy"][0]["extra_cost"].endswith("7.00")
    assert out["time_on"] == [{"name": "Dryer", "hours_a_day": 5.0, "before": 1.5, "counting": "on"}]
    assert out["temperatures"] == [{"name": "Outside temperature", "average": 1.0, "before": 9.0}]
    assert "doesn't prove" in out["say"]
    long_ago = await entry.runtime_data.life.async_what_changed(week - timedelta(days=365), week - timedelta(days=359), anything)
    assert long_ago["energy"] == [] and long_ago["not_known"]
    assert "error" in await entry.runtime_data.life.async_what_changed(week, week - timedelta(days=1), anything)


async def test_month_by_month(recorder_mock, hass: HomeAssistant, freezer, monkeypatch) -> None:
    entry = await _setup(hass, monkeypatch)
    await _switch(hass, entry, life_memory=True)
    book = entry.runtime_data.life
    on = await book.async_by_month("dryer", anything)
    assert 3 <= len(on["months"]) <= 4 and sum(m["times_on"] for m in on["months"]) == 70
    used = await book.async_by_month("dryer energy", anything)
    assert used["unit"] == "kWh" and sum(m["total"] for m in used["months"]) == pytest.approx(70 * 2 + 7 * 4)
    air = await book.async_by_month("outside temperature", anything, months=1)
    assert len(air["months"]) <= 1


async def test_forgetting_clearing_and_switching_off(recorder_mock, hass: HomeAssistant, freezer, monkeypatch) -> None:
    entry = await _setup(hass, monkeypatch)
    await _switch(hass, entry, life_memory=True)
    brain, book = entry.runtime_data.brain, entry.runtime_data.life
    now = dt_util.utcnow()
    since = now - timedelta(days=4)
    brain.forget_since(since)
    await brain.async_finish_forget()
    first = dt_util.as_local(since).date()
    assert (await _kept(entry, DRYER))[-1].day < first.isoformat() and (await _kept(entry, HEATER))[-1].day < first.isoformat()
    await book.async_keep()  # Home Assistant's own history still has the thermostat: it isn't worked out again
    assert (await _kept(entry, HEATER))[-1].day < first.isoformat()

    await _switch(hass, entry, life_memory=False)
    before = len(await _kept(entry))
    assert before and await book.async_keep() == 0 and len(await _kept(entry)) == before  # off: kept, and nothing added
    await brain.async_clear("ledger")
    assert await _kept(entry) == []
    await _switch(hass, entry, life_memory=True)
    assert await _kept(entry) == []


async def test_the_voice_can_ask_only_while_it_is_on(recorder_mock, hass: HomeAssistant, freezer, monkeypatch) -> None:
    entry = await _setup(hass, monkeypatch)
    monkeypatch.setattr("custom_components.sentient.llm_api._exposed", lambda *_: True)

    async def api():
        user = await hass.auth.async_get_owner() or await hass.auth.async_create_user("Owner", group_ids=["system-admin"])
        return await llm.async_get_api(hass, "sentient", llm.LLMContext(
            platform="test", context=Context(user_id=user.id), language="en", assistant="conversation", device_id=None))

    assert "sentient_look_back" not in {t.name for t in (await api()).tools}
    await _switch(hass, entry, life_memory=True)
    call = (await api()).async_call_tool
    out = await call(llm.ToolInput("sentient_look_back", {"ask": "last_time", "what": "heating", "how": "all_night"}))
    assert out["days_ago"] == 5
    week = monday(dt_util.now().date()) - timedelta(days=14)
    out = await call(llm.ToolInput("sentient_look_back", {"ask": "what_changed", "from": week.isoformat()}))
    assert out["period"].endswith(life.nice(week + timedelta(days=6))) and out["energy"][0]["name"] == "Dryer"
    assert "error" in await call(llm.ToolInput("sentient_look_back", {"ask": "what_changed", "from": "that week"}))
    entry.runtime_data.speech.guest_mode = True
    out = await call(llm.ToolInput("sentient_look_back", {"ask": "biggest_week"}))
    assert set(out) == {"error"}


@pytest.mark.parametrize("words", [
    "When did we last have the heating on all night?", "What was different the week the bill jumped?",
    "How much did we use the dryer each month this year?", "When was the last time it was below zero outside?"])
def test_the_question_brings_the_tool(words: str) -> None:
    from custom_components.sentient.focus import TOPICS

    assert TOPICS["look_back"][0].search(words)


@pytest.mark.parametrize("words", ["Turn the kitchen light on", "What's the weather like?", "Play the last song again"])
def test_other_requests_do_not(words: str) -> None:
    from custom_components.sentient.focus import TOPICS

    assert not TOPICS["look_back"][0].search(words)


async def test_last_confirmed_is_not_proof_across_missing_or_sparse_days(hass, monkeypatch, freezer):
    from unittest.mock import AsyncMock

    today = dt_util.now().date()
    freezer.move_to(dt_util.now().replace(hour=15))
    history = life.Life(hass, {}, lambda: None)
    monkeypatch.setattr(history, "find", lambda *_args, **_kwargs: ([DRYER], "Dryer"))
    rows = [life.Row((today - timedelta(days=n)).isoformat(), DRYER, "Dryer", 0, 60, 0, 0, 0) for n in (3, 1)]
    monkeypatch.setattr(history, "_rows", AsyncMock(return_value=rows))
    for how in ("on", "all_day", "all_night"):
        answer = await history.async_last_time("dryer", anything, how=how)
        assert answer["last"] is None and "can't tell" in answer["say"]
        assert answer["days_not_fully_recorded"] >= 2 and answer["days_missing"] == 1
    rows[0] = rows[0]._replace(on=60)
    answer = await history.async_last_time("dryer", anything)
    assert answer["last"] and "last confirmed" in answer["say"]


async def test_missing_daily_statistics_do_not_prove_a_threshold_was_never_crossed(hass, monkeypatch):
    from unittest.mock import AsyncMock

    history = life.Life(hass, {}, lambda: None)
    today = dt_util.now().date()
    days = {(today - timedelta(days=n)).isoformat(): {"mean": 1, "min": 0, "max": 3} for n in (3, 1)}
    monkeypatch.setattr(history, "_daily", AsyncMock(return_value={OUTSIDE: days}))
    answer = await history._last_reading(OUTSIDE, "Outside", 4, None, today)
    assert answer["last"] is None and "can't tell" in answer["say"] and answer["days_missing"] == 1
    days[min(days)]["max"] = 6
    answer = await history._last_reading(OUTSIDE, "Outside", 4, None, today)
    assert answer["it_was"] == 6 and "last confirmed" in answer["say"]
