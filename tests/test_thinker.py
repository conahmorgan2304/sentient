"""The background thinker: what people put back, habits as rehearsed automations, drift, and only ever ideas."""
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import dump, load_yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient import adapt, drift
from custom_components.sentient.learning import Routine
from custom_components.sentient.rehearse import async_rehearse
from tests.test_brain import _setup
from tests.test_history_stats import _record, row


@pytest.fixture(autouse=True)
def midday(freezer):
    """Days are counted back from now, so the time of day the tests run at mustn't matter (conftest pins it)."""


def at(days_ago, hour, minute=0, second=0):
    day = dt_util.now().date() - timedelta(days=days_ago)
    return datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=dt_util.get_default_time_zone()).timestamp()


def switched(entity, ts, back=30, cause="sentient", who="motion lights", by="person", to="on"):
    was = "off" if to == "on" else "on"
    rows = [{**row(entity, ts, was, to, cause, "Hallway light"), "who": who}]
    if back:
        rows.append({**row(entity, ts + back, to, was, by, "Hallway light"), "who": "Someone"})
    return rows


# ----- what keeps being put back -------------------------------------------------------------
def test_three_days_at_the_same_time_is_a_habit_and_twice_is_not():
    rows = sum((switched("light.hall", at(d, 23, 10 * d)) for d in (2, 3)), [])
    assert adapt.put_backs(adapt.acts(rows)) == []
    rows = sorted(rows + switched("light.hall", at(4, 23, 50)), key=lambda r: r["ts"])
    [found] = adapt.put_backs(adapt.acts(rows))
    assert (found["days"], found["times"], adapt.clock(found["start"]), adapt.clock(found["end"])) == (3, 3, "23:00", "00:00")


def test_across_midnight_counts_as_one_time_of_day():
    rows = sorted(switched("light.hall", at(5, 23, 40)) + switched("light.hall", at(3, 0, 20)) + switched("light.hall", at(1, 0, 40)),
                  key=lambda r: r["ts"])
    [found] = adapt.put_backs(adapt.acts(rows))
    assert found["days"] == 3 and adapt.clock(found["start"]) == "23:30" and adapt.clock(found["end"]) == "01:00"


@pytest.mark.parametrize("change", ["device", "automation", "slow", "offline", "mostly_left", "group", "spread"])
def test_what_isnt_someone_putting_it_back(change):
    kw = {"by": change} if change in ("device", "automation") else {"back": 600} if change == "slow" else {}
    hours = {2: 7, 3: 13, 4: 20} if change == "spread" else {2: 23, 3: 23, 4: 23}
    rows = sum((switched("light.hall", at(d, h), **kw) for d, h in hours.items()), [])
    if change == "offline":
        for r in rows:
            if r["cause"] == "person":
                r["old"] = "unavailable"
    if change == "mostly_left":
        rows += sum((switched("light.hall", at(d, 23, 20 + 5 * i), back=0) for d in range(1, 9) for i in range(3)), [])
    rows.sort(key=lambda r: r["ts"])
    assert adapt.put_backs(adapt.acts(rows, {"light.hall"} if change == "group" else set())) == []


def test_joining_quiet_times():
    assert adapt.join((1320, 420), (300, 360)) == (1320, 420)  # already inside
    assert adapt.join((1320, 300), (240, 420)) == (1320, 420)
    assert adapt.join((1320, 300), (720, 780)) is None


async def _motion(hass, rt, **rule):
    hass.states.async_set("light.hall", "off", {"friendly_name": "Hallway light"})
    hass.states.async_set("binary_sensor.hall", "off")
    return rt.motion_lights.upsert({"light": "light.hall", "motion": ["binary_sensor.hall"], **rule})


async def test_a_motion_light_people_keep_switching_off_gets_quiet_times_on_a_yes_and_can_be_put_back(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    rule = await _motion(hass, rt, respect_quiet=False)
    await _record(rt, sum((switched("light.hall", at(d, 5, 5 + d)) for d in (2, 3, 4)), []))
    await rt.thinker.async_think()
    [idea] = rt.ideas.listing()
    assert "Leave the Hallway light off between 04:30 and 05:30" in idea["change"] and "3 of the 3 times" in idea["because"]
    assert rt.motion_lights.rules[rule.id].quiet_start is None  # nothing changes without a yes
    assert (await rt.ideas.async_answer(idea["id"], True))["changed"]
    now = rt.motion_lights.rules[rule.id]
    assert (now.respect_quiet, now.quiet_start, now.quiet_end) == (True, "04:30", "05:30")
    assert (await rt.ideas.async_undo())["changed"]
    now = rt.motion_lights.rules[rule.id]
    assert (now.respect_quiet, now.quiet_start) == (False, None)
    await rt.thinker.async_think()
    assert rt.ideas.listing() == []  # put back: not suggested again for a month


async def test_new_quiet_times_never_lose_the_ones_it_keeps(hass: HomeAssistant):
    rt = (await _setup(hass, quiet_start="22:00:00", quiet_end="05:00:00")).runtime_data
    await _motion(hass, rt)
    habit = {"entity": "light.hall", "start": 270, "end": 360}
    assert rt.thinker._motion_window(habit) == (22 * 60, 360)
    assert rt.thinker._motion_window({**habit, "start": 720, "end": 780}) is None


async def test_a_no_is_remembered_and_switching_off_clears_what_waits(hass: HomeAssistant):
    entry = await _setup(hass)
    rt = entry.runtime_data
    await _motion(hass, rt, respect_quiet=False)
    await _record(rt, sum((switched("light.hall", at(d, 5)) for d in (2, 3, 4)), []))
    await rt.thinker.async_think()
    await rt.ideas.async_answer(rt.ideas.open[0]["id"], False)
    await rt.thinker.async_think()
    assert rt.ideas.open == []
    rt.ideas.declined.clear()
    await rt.thinker.async_think()
    assert len(rt.ideas.open) == 1
    hass.config_entries.async_update_entry(entry, options={**entry.options, "background_thinker": False})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert rt.ideas.open == [] and await rt.thinker.async_think() == {}


async def test_it_waits_for_a_quiet_house(hass: HomeAssistant, freezer):
    rt = (await _setup(hass)).runtime_data
    calls = []

    async def think():
        calls.append(1)

    with patch.object(rt.thinker, "async_think", think), patch("custom_components.sentient.presence.moved_recently", return_value=True) as moved:
        now = dt_util.utcnow() + timedelta(hours=1)
        rt.thinker._tick(now)
        moved.return_value = False
        hass.states.async_set("assist_satellite.kitchen", "listening")
        rt.thinker._tick(now)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert calls == []
        hass.states.async_set("assist_satellite.kitchen", "idle")
        rt.thinker._tick(now)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [1]


# ----- automations ---------------------------------------------------------------------------
async def _automations(hass, items):
    path = hass.config.path("automations.yaml")
    await hass.async_add_executor_job(Path(path).write_text, dump(items))
    for e in ("light.porch", "light.hall"):
        hass.states.async_set(e, "off")
    assert await async_setup_component(hass, "light", {})
    from homeassistant import config as conf

    async def fresh(_hass):
        return {"automation": await hass.async_add_executor_job(load_yaml, path)}

    patcher = patch.object(conf, "async_hass_config_yaml", side_effect=fresh)
    patcher.start()
    assert await async_setup_component(hass, "automation", {"automation": items})
    await hass.async_block_till_done()
    return path, patcher


PORCH = {"id": "porch", "alias": "Porch", "triggers": [{"trigger": "time", "at": "18:00:00"}],
         "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}]}


async def test_an_automation_people_undo_is_kept_from_running_then(hass: HomeAssistant, tmp_path):
    hass.config.config_dir = str(tmp_path)
    path, patcher = await _automations(hass, [PORCH, {**PORCH, "id": "other", "alias": "Other"}])
    try:
        rt = (await _setup(hass)).runtime_data
        await _record(rt, sum((switched("light.porch", at(d, 18), cause="automation", who="Porch") for d in (2, 3, 4)), []))
        await rt.thinker.async_think()
        [idea] = rt.ideas.listing()
        assert "Stop the automation \"Porch\" running between 17:30 and 18:30" in idea["change"]
        assert (await rt.ideas.async_answer(idea["id"], True)).get("changed"), rt.timeline.items[-1]
        saved = await hass.async_add_executor_job(load_yaml, path)
        assert saved[0]["conditions"] == [{"condition": "time", "after": "18:30:00", "before": "17:30:00"}]
        assert saved[1]["alias"] == "Other" and "conditions" not in saved[1]
        assert (await rt.ideas.async_undo())["changed"]
        assert (await hass.async_add_executor_job(load_yaml, path))[0] == PORCH
    finally:
        patcher.stop()


async def test_its_own_automation_is_offered_back_and_a_busy_one_left_alone(hass: HomeAssistant, tmp_path):
    hass.config.config_dir = str(tmp_path)
    mine = {**PORCH, "description": "Made by Sentient from a learned routine."}
    busy = {**PORCH, "id": "busy", "alias": "Busy", "actions": [*PORCH["actions"], {"action": "light.turn_on", "target": {"entity_id": "light.hall"}}]}
    _path, patcher = await _automations(hass, [mine, busy])
    try:
        rt = (await _setup(hass)).runtime_data
        rows = sum((switched("light.porch", at(d, 18), cause="automation", who="Porch")
                    + switched("light.hall", at(d, 18), cause="automation", who="Busy") for d in (2, 3, 4)), [])
        await _record(rt, sorted(rows, key=lambda r: r["ts"]))
        await rt.thinker.async_think()
        [idea] = rt.ideas.listing()
        assert "which I made" in idea["change"]
        assert (await rt.ideas.async_answer(idea["id"], True))["changed"]
        assert hass.states.get("automation.porch").state == "off" and hass.states.get("automation.busy").state == "on"
        assert (await rt.ideas.async_undo())["changed"] and hass.states.get("automation.porch").state == "on"
    finally:
        patcher.stop()



@pytest.mark.parametrize(("scenario", "outcome", "detail"), [
    ("off", "unverified", "The automation is currently off; its effect is unverified"),
    ("manual_on", "did not help", "A recorded enable reversed the approved stop"),
    ("unsigned_on", "unverified", "The automation is currently on; its effect is unverified"),
    ("on_then_off", "unverified", "The automation is currently off; its effect is unverified"),
    ("missing", "unverified", "Not enough verified evidence to judge the stopped automation"),
    ("restored", "unverified", "Not enough verified evidence to judge the stopped automation"),
    ("legacy", "unverified", "Not enough verified evidence to judge the stopped automation"),
    ("replaced", "unverified", "Not enough verified evidence to judge the stopped automation"),
])
async def test_stopped_automation_is_never_credited_without_evidence(hass, tmp_path, freezer, scenario, outcome, detail):
    hass.config.config_dir = str(tmp_path)
    mine = {**PORCH, "description": "Made by Sentient from a learned routine."}
    _path, patcher = await _automations(hass, [mine])
    try:
        rt = (await _setup(hass)).runtime_data
        rt.thinker._unsub()  # the test invokes the normal thinker at the review deadline
        rt.thinker._unsub = None
        await _record(rt, sum((switched("light.porch", at(d, 18), cause="automation", who="Porch")
                               for d in (2, 3, 4)), []))
        await rt.thinker.async_think()
        [idea] = rt.ideas.listing()
        assert (await rt.ideas.async_answer(idea["id"], True))["changed"]
        done = rt.ideas.done[-1]
        assert done["kind"] == "adapt_stop" and done["undo"]["stop_source"]
        assert hass.states.get("automation.porch").state == "off"
        started = dt_util.utcnow()
        freezer.tick(timedelta(days=2))
        if scenario in ("manual_on", "unsigned_on", "on_then_off", "restored"):
            user = await hass.auth.async_create_user("Tester")
            context = Context(user_id=user.id) if scenario != "unsigned_on" else Context()
            await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.porch"},
                                           blocking=True, context=context)
            await hass.async_block_till_done(wait_background_tasks=True)
            await rt.brain.ledger.async_flush()
            if scenario == "on_then_off":
                freezer.tick(timedelta(seconds=5))
                await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.porch"},
                                               blocking=True, context=context)
        if scenario == "missing":
            hass.states.async_remove("automation.porch")
        elif scenario == "legacy":
            done["undo"].pop("stop_source")
        elif scenario == "replaced":
            registry = er.async_get(hass)
            st = hass.states.get("automation.porch")
            registry.async_remove(st.entity_id)
            replacement = registry.async_get_or_create("automation", "automation", "replacement",
                                                       suggested_object_id="replacement")
            hass.states.async_remove(st.entity_id)
            hass.states.async_set(replacement.entity_id, "off", dict(st.attributes))
        await hass.async_block_till_done(wait_background_tasks=True)
        freezer.move_to(started + timedelta(days=8))
        await hass.async_block_till_done(wait_background_tasks=True)
        if scenario == "restored":
            # The real HA automation entity may refresh its attributes during
            # the async ledger read. Simulate the restored placeholder exactly
            # when the review receives its actual history, before judging.
            read = rt.thinker._acts

            async def restored(brain):
                result = await read(brain)
                st = hass.states.get("automation.porch")
                hass.states.async_set(st.entity_id, st.state, {**st.attributes, "restored": True})
                assert hass.states.get(st.entity_id).attributes.get("restored") is True
                return result

            with patch.object(rt.thinker, "_acts", side_effect=restored):
                await rt.thinker.async_think()
        else:
            await rt.thinker.async_think()
        assert done["outcome"] == outcome
        assert any(item.get("detail") == detail for item in rt.timeline.items)
        assert done["undo"]["automation"] == "porch"  # the existing undo remains available
    finally:
        patcher.stop()



def _habit(rt, hits=range(1, 40), learned_days=2):
    routine = Routine(entity_id="light.porch", name="porch light", state="on", minute=18 * 60, days="every day", support=0.9, seen=12,
                      spread=5, learned=(dt_util.utcnow() - timedelta(days=learned_days)).isoformat())
    rt.learner.routines[routine.id] = routine
    rows = []
    for d in hits:
        rows += [row("light.porch", at(d, 18, 10), "off", "on"), row("light.porch", at(d, 22), "on", "off")]
    return routine, sorted(rows, key=lambda r: r["ts"])


async def test_a_habit_is_checked_and_rehearsed_then_drafted(hass: HomeAssistant, tmp_path):
    hass.config.config_dir = str(tmp_path)
    path, patcher = await _automations(hass, [])
    try:
        rt = (await _setup(hass, automation_builder=True)).runtime_data
        routine, rows = _habit(rt)
        await _record(rt, rows)
        await rt.thinker.async_think()
        [idea] = rt.ideas.listing()
        assert idea["change"].startswith("Make an automation for this: the porch light usually goes on")
        assert "I rehearsed it: in the last 28 days it would have run 2" in idea["because"] and "never went against" in idea["because"]
        assert await hass.async_add_executor_job(load_yaml, path) == []  # only an idea
        assert rt.learner.routines[routine.id].suggested  # not asked aloud too
        assert (await rt.ideas.async_answer(idea["id"], True)).get("changed"), rt.timeline.items[-1]
        [made] = await hass.async_add_executor_job(load_yaml, path)
        assert made["triggers"] == [{"trigger": "time", "at": "18:00:00"}] and routine.id not in rt.learner.routines
        assert (await rt.ideas.async_undo())["changed"]
        assert next(iter(hass.states.async_all("automation"))).state == "off"
    finally:
        patcher.stop()


@pytest.mark.parametrize("why", ["off", "new", "against", "never", "label"])
async def test_a_habit_not_worth_drafting(hass: HomeAssistant, tmp_path, why):
    hass.config.config_dir = str(tmp_path)
    _path, patcher = await _automations(hass, [])
    try:
        options = {"automation_builder": why != "off", **({"never_entities": ["light.porch"]} if why == "never" else {})}
        rt = (await _setup(hass, **options)).runtime_data
        _routine, rows = _habit(rt, range(1, 12) if why == "new" else range(1, 40))
        if why == "against":  # half the days someone had only just put it off
            rows = sorted(rows + [r for d in range(1, 28, 2) for r in (row("light.porch", at(d, 17, 40), "off", "on"),
                                                                      row("light.porch", at(d, 17, 50), "on", "off"))], key=lambda r: r["ts"])
        await _record(rt, rows)
        with patch("custom_components.sentient.ask_label.asks_first", return_value=why == "label"):
            await rt.thinker.async_think()
        assert rt.ideas.listing() == []
    finally:
        patcher.stop()


# ----- rehearsing ----------------------------------------------------------------------------
async def test_rehearsal_counts_what_people_did(hass: HomeAssistant, freezer):  # an 18:00 trigger: the clock has to stand still
    rt = (await _setup(hass)).runtime_data
    hass.states.async_set("light.porch", "off")
    rows = [row("light.porch", at(9, 9), "off", "on"), row("light.porch", at(9, 10), "on", "off")]
    rows += [row("light.porch", at(5, 18, 20), "off", "on"), row("light.porch", at(5, 23), "on", "off")]  # wanted
    rows += [row("light.porch", at(4, 17), "off", "on"), row("light.porch", at(4, 23), "on", "off")]  # already
    rows += [row("light.porch", at(3, 17), "off", "on"), row("light.porch", at(3, 17, 55), "on", "off")]  # against
    await _record(rt, rows)
    out = await async_rehearse(hass, rt.brain.ledger, PORCH)
    assert out["ok"] and (out["wanted"], out["already"], out["against"]) == (1, 1, 1) and out["runs"] in (8, 9)
    assert "once someone wanted the opposite" in out["says"]
    door = {"triggers": [{"trigger": "state", "entity_id": "light.porch", "to": "on", "for": "00:30:00"}],
            "conditions": [{"condition": "time", "after": "17:00:00", "before": "18:30:00"}],
            "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.hall"}}]}
    assert (await async_rehearse(hass, rt.brain.ledger, door))["runs"] == 2  # 17:30 twice; 18:50 is too late
    assert not (await async_rehearse(hass, rt.brain.ledger, {**PORCH, "triggers": [{"trigger": "webhook"}]}))["ok"]
    assert not (await async_rehearse(hass, rt.brain.ledger, {**PORCH, "conditions": ["{{ true }}"]}))["ok"]
    assert not (await async_rehearse(hass, rt.brain.ledger, {**PORCH, "actions": [{"delay": 5}]}))["ok"]


async def test_rehearsal_follows_the_sun(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    await _record(rt, [row("light.porch", at(9, 9), "off", "on"), row("light.porch", at(9, 10), "on", "off")])
    sun = {**PORCH, "triggers": [{"trigger": "sun", "event": "sunset", "offset": "-00:30:00"}],
           "conditions": [{"condition": "sun", "after": "sunset", "before": "sunrise"}]}
    assert (await async_rehearse(hass, rt.brain.ledger, sun))["runs"] == 0
    sun["triggers"][0]["offset"] = "00:30:00"
    assert (await async_rehearse(hass, rt.brain.ledger, sun))["runs"] >= 8


# ----- did it help ---------------------------------------------------------------------------
async def test_what_was_done_is_judged_a_week_later(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    done = {"kind": "adapt_motion", "change": "Leave it off", "undo": {}, "outcome": None,
            "data": {"entity": "light.hall", "who": "motion lights", "to": "on", "times": 4},
            "time": (dt_util.utcnow() - timedelta(days=8)).isoformat()}
    rt.ideas.done = [{**done, "id": "a"}, {**done, "id": "b", "data": {**done["data"], "entity": "light.porch"}},
                     {**done, "id": "c", "time": dt_util.utcnow().isoformat()}]
    rows = sorted(sum((switched("light.porch", at(d, 5)) for d in (2, 3, 4)), []), key=lambda r: r["ts"])
    rt.thinker._judge(adapt.acts(rows))
    assert [d["outcome"] for d in rt.ideas.done] == ["unverified", "unverified", None]
    assert rt.freedom.level("adapt_motion") == "suggest"


@pytest.mark.parametrize(("scenario", "outcome"), [
    ("observed", "helped"), ("empty", "unverified"), ("same_day", "unverified"),
    ("reconnected", "unverified"), ("restored", "unverified"), ("guest", "unverified"),
    ("changed", "unverified"), ("daylight", "unverified"), ("manual_on", "did not help"),
    ("one_manual_on", "unverified"), ("wrong_window", "unverified"),
    ("private", "unverified"), ("stale", "unverified"), ("truncated", "unverified"),
])
async def test_motion_adaptation_uses_real_quiet_events_not_missing_history(hass, freezer, scenario, outcome):
    rt = (await _setup(hass)).runtime_data
    async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "light", "turn_off")
    if scenario == "private":
        room = ar.async_get(hass).async_create("A room")
        for domain in ("light", "binary_sensor"):
            ent = er.async_get(hass).async_get_or_create(domain, "test", "hall", suggested_object_id="hall")
            er.async_get(hass).async_update_entity(ent.entity_id, area_id=room.id)
    original = await _motion(hass, rt, respect_quiet=False, only_dark=scenario == "daylight", stay_off_by_hand=False)
    if scenario == "daylight":
        hass.states.async_set("sun.sun", "above_horizon")
    await _record(rt, sum((switched("light.hall", at(d, 5)) for d in (2, 3, 4)), []))
    await rt.thinker.async_think()
    [idea] = rt.ideas.listing()
    assert (await rt.ideas.async_answer(idea["id"], True))["changed"]
    done = rt.ideas.done[-1]
    assert done["undo"]["proof_scope"]
    started = dt_util.utcnow()
    user = await hass.auth.async_create_user("Tester")
    if scenario == "guest":
        rt.speech.guest_mode = True
    if scenario == "private":
        rt.lists["rooms"].upsert({"name": "Private", "areas": [room.id], "private": True})
    for day in range(1, 4) if scenario != "empty" else ():
        t = (dt_util.as_local(started) + timedelta(days=day if scenario != "same_day" else 1)).replace(
            hour=5 if scenario != "wrong_window" else 9, minute=day * 5, second=0)
        freezer.move_to(dt_util.as_utc(t))
        if scenario != "stale":
            hass.states.async_set("light.hall", "off")
        old = "unavailable" if scenario == "reconnected" else "off"
        hass.states.async_set("binary_sensor.hall", old)
        await hass.async_block_till_done()
        hass.states.async_set("binary_sensor.hall", "on", {"restored": True} if scenario == "restored" else {})
        await hass.async_block_till_done()
        if scenario == "manual_on" or (scenario == "one_manual_on" and day == 1):
            freezer.tick(timedelta(seconds=10))
            hass.states.async_set("light.hall", "on", context=Context(user_id=user.id))
            await hass.async_block_till_done(wait_background_tasks=True)
            await rt.brain.ledger.async_flush()
    if scenario == "changed":
        rt.motion_lights.upsert({"id": original.id, "brightness": 42})
    rt.speech.guest_mode = False
    from custom_components.sentient.thinker import ROWS

    with patch("custom_components.sentient.thinker.ROWS", 1 if scenario == "truncated" else ROWS):
        freezer.move_to(started + timedelta(days=8))
        await hass.async_block_till_done(wait_background_tasks=True)
        await rt.thinker.async_think()
    assert done["outcome"] == outcome
    rec = rt.freedom.jobs.get("adapt_motion", {})
    assert rec.get("good", 0) == int(outcome == "helped")
    assert rec.get("verified_good", 0) == int(outcome == "helped")
    assert rec.get("bad", 0) == int(outcome == "did not help")
    if scenario in ("observed", "manual_on", "one_manual_on", "changed"):
        assert any(row.get("motion_proof", {}).get("scope") == done["undo"]["proof_scope"]
                   for row in rt.timeline.items)
    elif scenario in ("guest", "restored", "reconnected", "daylight", "private", "stale"):
        assert not any(row.get("motion_proof") for row in rt.timeline.items)


# ----- drifting ------------------------------------------------------------------------------
def test_dropping_more_than_usual_but_not_when_everything_dropped():
    now, day = 5_000_000.0, 86400
    first = now - 35 * day
    drops = [(now - 2 * day, "a"), (now - 3 * day, "a"), (now - 2 * day - 5000, "b"), (now - 3 * day - 5000, "b"), *(
        (now - d * day, "b") for d in (9, 12, 17, 24, 30))]
    drops += [(now - k * 7000, f"x{i}") for k in (1, 2) for i in range(6)]
    assert [(d["device"], d["times"]) for d in drift.dropping(drops, now, first)] == [("a", 2)]
    assert drift.dropping(drops, now, now - 10 * day) == []  # it hasn't known them long enough


def test_gone_quiet_and_chattering():
    today = 1000
    steady = {d: 10 for d in range(960, 1001)}
    dead = {d: 10 for d in range(960, 995)}
    loose = {**{d: 5 for d in range(960, 998)}, 998: 200, 999: 180}
    fine = lambda _e: True  # noqa: E731
    quiet, chatty = drift.sensors({"s": steady, "s2": steady, "dead": dead, "loose": loose}, today, 955, fine)
    assert [q["entity"] for q in quiet] == ["dead"] and quiet[0]["days"] == 6 and [c["entity"] for c in chatty] == ["loose"]
    assert drift.sensors({"dead": dead, "dead2": dead, "s": steady}, today, 955, fine)[0] == []  # an empty house
    assert drift.sensors({"dead": dead, "s": steady, "s2": steady}, today, 955, lambda _e: False)[0] == []


async def test_a_sensor_gone_quiet_reaches_house_health(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    other = MockConfigEntry(domain="demo_things")
    other.add_to_hass(hass)
    ents = er.async_get(hass)
    ids = []
    for n in range(3):
        device = dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("x", str(n))}, name=f"Thing {n}")
        ids.append(ents.async_get_or_create("sensor", "demo_things", str(n), device_id=device.id, config_entry=other).entity_id)
        hass.states.async_set(ids[-1], "20", {"friendly_name": f"Reading {n}"})
    await _record(rt, sorted((row(e, at(d, 9), "20", "21") for i, e in enumerate(ids) for d in range(6 if i == 0 else 0, 30)),
                             key=lambda r: r["ts"]))
    await rt.thinker.async_think()
    assert [i["name"] for i in rt.thinker.issues()] == ["Reading 0 gone quiet"]
    assert any("Reading 0 says it's online" in line for line in rt.health.describe())
    rt.health.options = {**rt.health.options, "health_ignore": [ids[0]]}
    rt.health.async_check()
    assert not any("Reading 0" in line for line in rt.health.describe())
