"""Earned freedom: one bad call drops a type of job a rung, a good run earns it back, never past what Settings allows."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.sentient.freedom import ALWAYS_WAITS, JOBS, Freedom
from tests.test_brain import _setup as _brain_setup
from tests.test_history_stats import _record
from tests.test_thinker import _motion, at, switched
from tests.test_trust import LAMP, _setup


@pytest.fixture(autouse=True)
def midday(freezer):
    """Days are counted back from now (conftest pins the clock)."""


def _freedom(hass, **options):
    notes = []
    rt = SimpleNamespace(timeline=SimpleNamespace(add=lambda *a: notes.append(a[1])))
    return Freedom(hass, "x", options, lambda: rt), notes


async def test_one_bad_call_drops_a_rung_and_a_good_run_earns_it_back(hass: HomeAssistant):
    f, notes = _freedom(hass)
    assert f.level("lights") == "do"
    f.bad("lights", "someone put the lamp back")
    assert f.level("lights") == "tell"
    for _ in range(4):
        f.good("lights", "")
    assert f.level("lights") == "tell"
    f.bad("lights", "again")  # one short of the run: starts over, a rung lower
    assert f.level("lights") == "ask"
    f.bad("lights", "again")
    assert f.level("lights") == "ask"  # the most careful a routine it was told to take over gets
    for _ in range(10):
        f.good("lights", "")
    assert f.level("lights") == "do"
    assert notes[0] == "Lights in learned routines: back to saying so first" and notes[-1].endswith("now just doing it")
    assert f.level("heating") == "do"  # each job by itself


async def test_never_past_what_settings_allows(hass: HomeAssistant):
    f, _ = _freedom(hass, trust_lights="ask", self_repair="ask")
    for _ in range(50):
        f.good("lights", "")
        f.good("repair_reload", "")
    assert f.level("lights") == "ask" and f.level("repair_reload") == "ask"
    for job in ALWAYS_WAITS | {"lock", "alarm_control_panel", "garage"}:
        for _ in range(50):
            f.good(job, "")
        assert f.level(job) == "suggest" and job not in JOBS


async def test_new_jobs_start_at_suggest_and_a_no_starts_the_run_again(hass: HomeAssistant):
    f, _ = _freedom(hass)
    assert f.level("adapt_motion") == "suggest"
    f.good("adapt_motion", ""), f.good("adapt_motion", "")
    f.no("adapt_motion")
    f.good("adapt_motion", ""), f.good("adapt_motion", "")
    assert f.level("adapt_motion") == "suggest"
    f.good("adapt_motion", "")
    assert f.level("adapt_motion") == "ask"
    for _ in range(3):
        f.good("adapt_motion", "")
    assert f.level("adapt_motion") == "do"


async def test_switched_off_is_what_settings_says(hass: HomeAssistant):
    f, notes = _freedom(hass, earned_freedom=False, trust_lights="tell", self_repair="auto")
    f.bad("lights", "x")
    assert f.level("lights") == "tell" and f.level("repair_reload") == "do" and f.level("adapt_motion") == "suggest"
    assert not notes and f.listing() == []


async def test_it_survives_a_restart(hass: HomeAssistant):
    f, _ = _freedom(hass)
    f.bad("heating", "x")
    await f.async_flush()
    again, _ = _freedom(hass)
    await again.async_load()
    assert again.level("heating") == "tell" and again.jobs["heating"]["bad"] == 1


async def _acts(hass, entry):
    context = Context()
    await entry.runtime_data.trust.async_act("light.lamp", "Putting the lamp on", "Shall I put the lamp on?",
                                             lambda: _on(hass), "test")
    return context


async def _on(hass):
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    return True


async def test_putting_the_lamp_back_means_it_says_so_next_time(hass: HomeAssistant):
    entry = await _setup(hass)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _acts(hass, entry)
    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"}, context=Context())
    await hass.async_block_till_done()
    assert rt.trust.level("light.lamp") == "tell" and not said
    await _acts(hass, entry)
    await hass.async_block_till_done()
    assert said
    assert not [x for x in rt.trust.findings() if x["kind"] == "trust_down"]
    assert rt.trust.level("cover.garage") == "ask"


async def test_left_alone_for_two_minutes_is_a_good_one(hass: HomeAssistant, freezer):
    entry = await _setup(hass)
    rt = entry.runtime_data
    await _acts(hass, entry)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=3))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert rt.freedom.jobs["lights"]["good"] == 1 and rt.freedom.jobs["lights"]["bad"] == 0


async def _idea(hass, rung):
    rt = (await _brain_setup(hass)).runtime_data
    rule = await _motion(hass, rt, respect_quiet=False)
    rt.freedom._record("adapt_motion")["rung"] = rung
    await _record(rt, sum((switched("light.hall", at(d, 5)) for d in (2, 3, 4)), []))
    await rt.thinker.async_think()
    return rt, rt.motion_lights.rules[rule.id]


async def test_an_earned_motion_change_is_made_owned_up_to_and_can_be_put_back(hass: HomeAssistant):
    rt, rule = await _idea(hass, "do")
    assert rule.quiet_start and not rt.ideas.open and rt.ideas.done[0]["by_itself"]
    pick = rt.inner.to_share(dt_util.now().replace(hour=18, minute=0))
    assert pick["text"].startswith("I changed something by myself: leave the")
    assert (await rt.ideas.async_undo())["changed"]
    assert not rt.motion_lights.rules[rule.id].quiet_start
    assert rt.freedom.level("adapt_motion") == "ask"


@pytest.mark.parametrize("answer,changed", [("yes", True), ("no", False)])
async def test_at_ask_it_asks_out_loud_and_a_yes_does_it(hass: HomeAssistant, answer, changed):
    rt, rule = await _idea(hass, "ask")
    assert not rule.quiet_start
    asked = {}

    async def ask(text, on_answer=None, **kwargs):
        asked.update(text=text, answer=on_answer)
        return SimpleNamespace(spoken=True)

    rt.speech.async_ask = ask
    local = dt_util.now().replace(hour=18, minute=0)
    pick = rt.inner.to_share(local)
    assert await rt.inner.async_share(pick, local)
    assert asked["text"].startswith("I have a suggestion. Shall I leave the")
    assert await asked["answer"](answer) == ("Done." if changed else "Okay, I'll leave it.")
    assert bool(rt.motion_lights.rules[rule.id].quiet_start) is changed


async def test_the_mind_page_and_settings(hass: HomeAssistant, hass_ws_client):
    rt = (await _brain_setup(hass)).runtime_data
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "sentient/brain"})
    rows = (await client.receive_json())["result"]["freedom"]
    assert {r["job"] for r in rows} == set(JOBS)
    assert next(r for r in rows if r["job"] == "adapt_motion")["to_go"] == 3
    assert rt.trust.freedom is rt.ideas.freedom is rt.freedom


async def test_legacy_motion_authority_requalifies_without_erasing_history(hass):
    f, _ = _freedom(hass)
    old = {"rung": "do", "run": 2, "good": 12, "bad": 1, "last": {"text": "earlier"}}
    heating = {"rung": "tell", "run": 2, "good": 4, "bad": 1, "last": None}
    await f._store.async_save({"jobs": {"adapt_motion": old, "heating": heating}})
    await f.async_load()
    rec = f.jobs["adapt_motion"]
    assert f.level("adapt_motion") == "suggest" and rec["run"] == 0
    assert rec["good"] == 12 and rec["bad"] == 1 and rec["historical_learning"] == old
    assert rec["verified_good"] == 0 and f.jobs["heating"] == heating
    for _ in range(3):
        f.good("adapt_motion", "verified")
    assert f.level("adapt_motion") == "ask"
    for _ in range(3):
        f.good("adapt_motion", "verified")
    assert f.level("adapt_motion") == "do" and rec["verified_good"] == 6
    await f.async_flush()
    again, _ = _freedom(hass)
    await again.async_load()
    assert again.level("adapt_motion") == "do"
    assert again.jobs["adapt_motion"]["historical_learning"] == old
    again.options["earned_freedom"] = False
    assert again.level("adapt_motion") == "suggest"


async def test_legacy_motion_do_does_not_apply_a_new_idea_automatically(hass):
    rt = (await _brain_setup(hass)).runtime_data
    rule = await _motion(hass, rt, respect_quiet=False)
    await rt.freedom._store.async_save({"jobs": {"adapt_motion": {"rung": "do", "good": 6, "bad": 0, "run": 0}}})
    await rt.freedom.async_load()
    await _record(rt, sum((switched("light.hall", at(d, 5)) for d in (2, 3, 4)), []))
    await rt.thinker.async_think()
    assert rt.ideas.open and not rt.ideas.done
    assert rt.motion_lights.rules[rule.id].quiet_start is None
