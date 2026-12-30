"""Counting from the house ledger: most used, how long, by day, compared with before."""
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.sentient.history_stats import spell, tally
from tests.test_brain import _setup
from tests.test_guarded_command_reply import assist  # noqa: F401


@pytest.fixture(autouse=True)
def midday(freezer):
    """Days are counted back from now, so the time of day the tests run at mustn't matter (conftest pins it)."""


def row(entity, ts, old, new, cause="person", name=None):
    return {"entity": entity, "name": name or entity, "ts": ts, "old": old, "new": new, "cause": cause}


async def _record(rt, rows):
    data = [(r["ts"], r["entity"], r["name"], r["entity"].split(".")[0], None, r["old"], r["new"], r["cause"], r.get("who"), None)
            for r in rows]
    await rt.brain.db.call(lambda c: rt.brain.db.add_changes(c, data))


def test_a_use_is_coming_on_not_coming_back_online():
    out = tally([row("light.a", 100, "off", "on"), row("light.a", 200, "on", "unavailable"),
                 row("light.a", 230, "unavailable", "on"), row("light.a", 400, "on", "off", "automation")], 0, 1000, {})
    assert out["light.a"]["times"] == 1 and out["light.a"]["seconds"] == 270 and out["light.a"]["by"] == {"person": 1}


def test_time_on_covers_the_edges_of_the_period_and_admits_holes():
    out = tally([row("light.a", 100, "on", "off"), row("light.b", 900, "off", "on"),
                 row("light.c", 100, "off", "on"), row("light.c", 500, "off", "on")], 0, 1000, {"light.c": False})
    assert out["light.a"]["seconds"] == 100 and out["light.a"]["times"] == 0  # already on when it started
    assert out["light.b"]["seconds"] == 100  # still on now
    assert out["light.c"]["seconds"] == 0 and out["light.c"]["holes"] == 2  # never guessed


def test_brightness_and_playing_states_count_as_on():
    out = tally([row("media_player.tv", 0, "idle", "playing"), row("media_player.tv", 60, "playing", "paused"),
                 row("cover.blind", 0, "closed", "open")], 0, 100, {})
    assert out["media_player.tv"]["times"] == 1 and out["media_player.tv"]["seconds"] == 60
    assert out["cover.blind"]["times"] == 1
    assert (spell(90), spell(3600), spell(5400)) == ("2 min", "1 h", "1 h 30 min")


async def test_most_used_device_answers_from_the_record(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    now = dt_util.utcnow().timestamp()
    for e, state, extra in (("light.hall", "off", {}), ("switch.kettle", "off", {}), ("light.all", "off", {"entity_id": ["light.hall"]}),
                            ("sensor.power", "3", {}), ("light.secret", "off", {})):
        hass.states.async_set(e, state, extra)
    await hass.async_block_till_done()
    rows = [row("light.hall", now - 9 * 86400, "off", "on"), row("light.hall", now - 9 * 86400 + 60, "on", "off")]
    for i in range(5):
        rows += [row("switch.kettle", now - 50000 + i * 1000, "off", "on", name="Kettle"),
                 row("switch.kettle", now - 49900 + i * 1000, "on", "off", name="Kettle")]
    rows += [row("light.hall", now - 40000, "off", "on", "sentient", "Hall light"), row("light.hall", now - 4000, "on", "off", name="Hall light")]
    for i in range(9):
        rows += [row(e, now - 30000 + i * 100 + k, a, b) for e in ("light.all", "light.secret") for k, a, b in ((0, "off", "on"), (50, "on", "off"))]
    await _record(rt, rows)
    out = await rt.brain.async_history(None, 7 * 24, summary="most_used", allowed=lambda e: e != "light.secret")
    assert [d["device"] for d in out["most_often"]] == ["Kettle", "Hall light"]  # not the group, nor one it may not read
    assert out["most_often"][0]["times_on"] == 5 and out["longest_on"][0]["device"] == "Hall light"
    assert out["longest_on"][0]["time_on"] == "10 h" and "record_starts" not in out
    totals = await rt.brain.async_history("light.hall", 7 * 24, summary="totals")
    assert totals["devices"][0]["put_on_by"] == {"Sentient": 1}


async def test_a_thermostat_left_on_is_not_said_to_have_run_all_week(hass: HomeAssistant):
    """Live, 22 Dec: "what's been used the most?" ended with the heating "running continuously for the whole week"."""
    rt = (await _setup(hass)).runtime_data
    now = dt_util.utcnow().timestamp()
    hass.states.async_set("climate.main", "heat_cool", {"friendly_name": "Heating"})
    hass.states.async_set("light.hall", "off", {"friendly_name": "Hall light"})
    await _record(rt, [row("climate.main", now - 6 * 86400, "off", "heat_cool", name="Heating"),
                       row("light.hall", now - 7200, "off", "on", name="Hall light"),
                       row("light.hall", now - 3600, "on", "off", name="Hall light")])
    out = await rt.brain.async_history(None, 7 * 24, summary="most_used")
    assert [d["device"] for d in out["longest_on"]] == ["Hall light"]
    heating = (await rt.brain.async_history("climate.main", 7 * 24, summary="totals"))["devices"][0]
    assert "time_on" not in heating and heating["switched_on_for"] == "144 h" and "not how long it was heating" in heating["means"]
    by_day = await rt.brain.async_history("climate.main", 48, summary="by_day")
    assert "not how long it was heating" in by_day["means"]


async def test_compare_and_by_day_and_honest_limits(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    noon = dt_util.start_of_local_day() + timedelta(hours=1)
    hass.states.async_set("fan.bath", "off", {"friendly_name": "Bath fan"})
    hass.states.async_set("sensor.temp", "20", {"friendly_name": "Bath temperature"})
    rows = []
    for d, n in ((13, 1), (12, 1), (3, 2), (2, 2)):
        for i in range(n):
            at = (noon - timedelta(days=d)).timestamp() + i * 7200
            rows += [row("fan.bath", at, "off", "on", name="Bath fan"), row("fan.bath", at + 3600, "on", "off", name="Bath fan")]
    await _record(rt, rows)
    short = await rt.brain.async_history("bath fan", 7 * 24, summary="compare")
    assert "far enough" in short["error"]  # the record starts 13 days back: not a whole fortnight, so no comparison
    ok = await rt.brain.async_history("bath fan", 6 * 24, summary="compare")
    assert ok["devices"][0]["times_on"] == 4
    days = (await rt.brain.async_history("bath fan", 4 * 24, summary="by_day"))["days"]
    assert [d["times_on"] for d in days if d["times_on"]] == [2, 2] and [d["time_on"] for d in days if d["times_on"]] == ["2 h", "2 h"]
    long = await rt.brain.async_history("bath fan", 60 * 24, summary="totals")
    assert "record_starts" in long and long["devices"][0]["times_on"] == 6
    assert "error" in await rt.brain.async_history("bath temperature", 24, summary="totals")


async def test_changes_are_filtered_before_the_newest_are_picked(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    now = dt_util.utcnow().timestamp()
    await _record(rt, [row("light.hall", now - 5000, "off", "on")] + [row("sensor.busy", now - i, str(i), str(i - 1)) for i in range(1, 300)])
    out = await rt.brain.async_history(None, 24, allowed=lambda e: e == "light.hall")
    assert [c["entity_id"] for c in out["changes"]] == ["light.hall"]
    out = await rt.brain.async_history(None, 24, changed_to="ON")
    assert [c["entity_id"] for c in out["changes"]] == ["light.hall"]


async def test_named_history_period_does_not_include_today(hass, hass_admin_user, assist):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.helpers import llm
    from custom_components.sentient.llm_api import HistoryTool

    _, _, _, _, _, rt = assist
    midnight = dt_util.start_of_local_day().timestamp()
    yesterday = dt_util.start_of_local_day(dt_util.as_local(dt_util.utcnow()).date() - timedelta(days=1)).timestamp()
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall light"})
    async_expose_entity(hass, "conversation", "light.hall", True)
    await _record(rt, [row("light.hall", yesterday - 10, "off", "on"),
                       row("light.hall", yesterday + 60, "on", "off"),
                       row("light.hall", yesterday + 120, "off", "on"),
                       row("light.hall", yesterday + 180, "on", "off"),
                       row("light.hall", midnight, "off", "on"),
                       row("light.hall", midnight + 60, "on", "off")])
    context = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id),
                             language="en", assistant="conversation", device_id=None)
    async def tool(**args):
        return await HistoryTool().async_call(hass, llm.ToolInput(
            "sentient_history", {"hours": 24, **args}), context)

    found = await tool(period="yesterday", cause="person")
    assert len(found["changes"]) == 3
    assert all(change["when"].startswith(dt_util.as_local(dt_util.utc_from_timestamp(yesterday)).strftime("%a %d %b"))
               for change in found["changes"])
    assert "error" in await tool(period="a while back")
    # A historical aggregate must not add today's activity or stretch to the
    # current time based on the current light state.
    total = await tool(period="yesterday", summary="most_used")
    assert total["most_often"][0]["times_on"] == 1
    assert total["longest_on"][0]["time_on"] == "2 min"


async def test_named_usage_uses_recorded_end_not_live_state(hass):
    rt = (await _setup(hass)).runtime_data
    end = dt_util.utcnow().timestamp() - 3600
    start = end - 1800
    hass.states.async_set("light.hall", "off", {"friendly_name": "Hall light"})
    hass.states.async_set("light.now_on", "on", {"friendly_name": "Now on"})
    await _record(rt, [
        row("light.hall", start - 60, "on", "off"),
        row("light.hall", start, "off", "on"),
        row("light.hall", end, "on", "off"),
        row("light.now_on", end + 60, "off", "on"),
    ])
    found = await rt.brain.async_history("light.hall", summary="totals", bounds=(start, end))
    assert found["devices"][0]["times_on"] == 1
    assert found["devices"][0]["time_on"] == "30 min"
    missing = await rt.brain.async_history("light.now_on", summary="totals", bounds=(start, end))
    assert missing["devices"] == [] and "current states were not used" in missing["record_scope"]
    explicit = await rt.brain.async_history("light.hall", bounds=(start, end))
    assert len(explicit["changes"]) == 1
    assert explicit["changes"][0]["to"] == "on"
