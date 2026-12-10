"""Exercise existing Rules, HA service/state contexts, and the Mind read-only view."""
from datetime import timedelta

import pytest
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.sentient.rule_outcomes import KEEP_DAYS, WINDOW_SECONDS
from custom_components.sentient.storage import async_flush_pending
from custom_components.sentient.switch import set_guest_mode
from tests.test_phase3 import _setup

TARGET = "light.kitchen"
TRIGGER = "binary_sensor.back_door"
RULE = {
    "name": "Back door light", "when_entity": TRIGGER, "when_to": "on",
    "actions": [{"action": "light.turn_on", "target": {"entity_id": TARGET}}],
}


@pytest.fixture
async def house(hass):
    entry = await _setup(hass, rules=True, rule_outcomes=True)
    rt = entry.runtime_data
    item = rt.rules.items.upsert(RULE)
    hass.states.async_set(TARGET, "off")
    hass.states.async_set(TRIGGER, "off")
    calls, mode = [], {"report": "own"}

    async def turn_on(call):
        calls.append(call)
        assert call.data["entity_id"] in (TARGET, [TARGET])
        report = mode["report"]
        if report == "failure":
            raise HomeAssistantError("synthetic error")
        if report == "reverse":
            hass.states.async_set(TARGET, "on", context=call.context)
            hass.states.async_set(TARGET, "off", context=call.context)
        elif report == "own":
            hass.states.async_set(TARGET, "on", context=call.context)
        elif report == "unlinked":
            hass.states.async_set(TARGET, "on", context=Context())
        elif report == "unavailable":
            hass.states.async_set(TARGET, "unavailable", context=call.context)

    hass.services.async_register("light", "turn_on", turn_on)
    return entry, item, calls, mode


async def _trigger(hass):
    hass.states.async_set(TRIGGER, "on")
    await hass.async_block_till_done()


async def _expire(hass, freezer):
    freezer.tick(timedelta(seconds=WINDOW_SECONDS + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _view(rt):
    return rt.rules.outcomes.summary()


@pytest.mark.parametrize(("report", "expected"), [
    ("own", "reported_target"), ("reverse", "reported_other"), ("failure", "action_error"),
    ("unlinked", "unconfirmed"), ("no_report", "unconfirmed"), ("unavailable", "unavailable"),
])
async def test_actual_rule_dispatch_has_one_observed_outcome(hass, house, freezer, report, expected):
    entry, item, calls, mode = house
    mode["report"] = report
    rt = entry.runtime_data
    ai_before = rt.ai.service_attempts
    await _trigger(hass)
    await _expire(hass, freezer)

    assert len(calls) == 1
    assert rt.ai.service_attempts == ai_before
    row, = rt.timeline.rule_outcomes
    assert row["rule"] == item["id"] and row["opportunity"] is True
    assert row["outcome"] == expected
    assert set(row) == {"rule", "revision", "time", "opportunity", "outcome"}
    assert _view(rt) == [{"id": item["id"], "name": RULE["name"], "supported": True,
                          "opportunities": 1, "outcomes": {expected: 1}}]


async def test_another_action_only_gets_its_own_outcome(hass, house, freezer):
    entry, item, calls, mode = house
    mode["report"] = "no_report"
    await _trigger(hass)
    mode["report"] = "own"
    external = Context(parent_id=Context().id)
    await hass.services.async_call("light", "turn_on", {"entity_id": TARGET}, blocking=True, context=external)
    await hass.async_block_till_done()
    await _expire(hass, freezer)

    rt = entry.runtime_data
    assert len(calls) == 2 and calls[0].context.id != external.id
    assert rt.timeline.rule_outcomes[0]["rule"] == item["id"]
    assert _view(rt)[0]["outcomes"] == {"other_actor": 1}


@pytest.mark.parametrize(("start", "expected"), [("on", "already_target"), ("unavailable", "unavailable")])
async def test_no_op_or_unavailable_baseline_is_not_an_opportunity(hass, house, freezer, start, expected):
    entry, _, calls, _ = house
    hass.states.async_set(TARGET, start)
    await _trigger(hass)
    await _expire(hass, freezer)
    record, = _view(entry.runtime_data)
    assert record["opportunities"] == 0 and record["outcomes"] == {expected: 1}
    assert len(calls) == 1  # the evidence does not skip an existing action


@pytest.mark.parametrize("mode", ["feature_off", "rule_off", "condition", "unsupported", "never", "stale_trigger"])
async def test_no_inferred_opportunity_for_ineligible_rules(hass, house, freezer, mode):
    entry, item, calls, _ = house
    rt = entry.runtime_data
    if mode == "feature_off":
        rt.options["rule_outcomes"] = False
    elif mode == "rule_off":
        rt.rules.items.update(item["id"], enabled=False)
    elif mode == "condition":
        rt.rules.items.update(item["id"], only_if="binary_sensor.unavailable")
    elif mode == "unsupported":
        rt.rules.items.update(item["id"], actions=[{**item["actions"][0], "data": {"brightness_pct": 50}}])
    elif mode == "never":
        rt.options["never_entities"] = [TARGET]
    if mode == "stale_trigger":
        old = hass.states.get(TRIGGER)
        stale = State(TRIGGER, "on", last_changed=dt_util.utcnow() - timedelta(minutes=2))
        hass.bus.async_fire(EVENT_STATE_CHANGED, {"entity_id": TRIGGER, "old_state": old, "new_state": stale})
        await hass.async_block_till_done()
    else:
        await _trigger(hass)
    await _expire(hass, freezer)
    assert rt.timeline.rule_outcomes == []
    assert bool(calls) == (mode in {"unsupported", "stale_trigger", "feature_off"})
    if mode == "feature_off":
        assert _view(rt) is None
    if mode == "unsupported":
        assert _view(rt)[0]["supported"] is False


async def test_repeated_trigger_evidence_is_counted_once(hass, house, freezer):
    entry, item, calls, _ = house
    rt = entry.runtime_data
    await _trigger(hass)
    trigger = hass.states.get(TRIGGER)
    # A second delivery from the same transition gets no second evidence ticket.
    await rt.rules.async_run(item, trigger=trigger)
    await _expire(hass, freezer)
    assert len(calls) == 2  # do not change the pre-existing action runner
    assert _view(rt)[0]["outcomes"] == {"reported_target": 1}


@pytest.mark.parametrize("change", ["rule_edit", "delete", "guest", "forget", "option_off", "learn_clear"])
async def test_pending_observations_cannot_reappear_after_invalidation(hass, house, freezer, change):
    entry, item, _, _ = house
    rt = entry.runtime_data
    await _trigger(hass)
    assert rt.rules.outcomes._active
    if change == "rule_edit":
        rt.rules.items.update(item["id"], times="00:00-00:01")
    elif change == "delete":
        rt.rules.items.remove(item["id"])
    elif change == "guest":
        set_guest_mode(hass, entry, True)
        assert _view(rt) is None
        set_guest_mode(hass, entry, False)
    elif change == "forget":
        from custom_components.sentient.privacy import forget_recent

        forget_recent(rt)
    elif change == "learn_clear":
        await rt.brain.async_clear("learning")
    else:
        rt.options["rule_outcomes"] = False
    await _expire(hass, freezer)
    assert rt.timeline.rule_outcomes == []
    assert not rt.rules.outcomes._active


async def test_completed_evidence_survives_reload_and_respects_retention_and_deletion(hass, house, freezer):
    entry, item, calls, _ = house
    rt = entry.runtime_data
    await _trigger(hass)
    await _expire(hass, freezer)
    await rt.rules.items.async_flush()
    await async_flush_pending([rt.timeline._store])
    stored = await rt.timeline._store.async_load()
    stored["rule_outcomes"].append({**stored["rule_outcomes"][0], "time": "2026-15-08T00:00:00Z"})
    await rt.timeline._store.async_save(stored)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    recorded, = _view(rt)
    assert recorded["id"] == item["id"] and recorded["outcomes"] == {"reported_target": 1}
    assert len(calls) == 1

    rt.rules.items.update(item["id"], name="Renamed rule")
    assert _view(rt)[0]["outcomes"] == {"reported_target": 1}
    rt.rules.items.update(item["id"], only_if="binary_sensor.somewhere_else")
    assert _view(rt)[0]["outcomes"] == {}  # the original specification had the opportunity
    rt.rules.items.update(item["id"], only_if=None)
    freezer.tick(timedelta(days=KEEP_DAYS + 1))
    assert _view(rt)[0]["outcomes"] == {}
    rt.rules.items.remove(item["id"])
    assert _view(rt) == [] and rt.timeline.rule_outcomes == []


async def test_forget_and_clear_learning_drop_completed_rule_evidence(hass, house, freezer):
    from custom_components.sentient.privacy import async_forget_recent

    entry, _, _, _ = house
    rt = entry.runtime_data
    await _trigger(hass)
    await _expire(hass, freezer)
    assert len(rt.timeline.rule_outcomes) == 1
    assert (await async_forget_recent(rt))["rule_outcomes"] == 1
    assert _view(rt)[0]["outcomes"] == {}
    await async_flush_pending([rt.timeline._store])
    data = await rt.timeline._store.async_load()
    assert not data.get("rule_outcomes")

    freezer.tick(timedelta(minutes=2))
    hass.states.async_set(TRIGGER, "off")
    hass.states.async_set(TARGET, "off")
    await _trigger(hass)
    await _expire(hass, freezer)
    assert _view(rt)[0]["opportunities"] == 1
    await rt.brain.async_clear("learning")
    assert _view(rt)[0]["outcomes"] == {} and rt.rules.items.enabled()


async def test_mind_endpoint_shows_evidence_only_to_admins_outside_guest_mode(
    hass, house, freezer, hass_ws_client, hass_read_only_access_token,
):
    entry, item, _, _ = house
    await _trigger(hass)
    await _expire(hass, freezer)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/brain"})
    data = (await ws.receive_json())["result"]
    assert data["rule_outcomes"] == [{"id": item["id"], "name": RULE["name"], "supported": True,
                                     "opportunities": 1, "outcomes": {"reported_target": 1}}]
    assert {"prediction", "outcome", "independence"} <= data.keys()

    restricted = await hass_ws_client(hass, hass_read_only_access_token)
    await restricted.send_json({"id": 1, "type": "sentient/brain"})
    assert "rule_outcomes" not in (await restricted.receive_json())["result"]

    set_guest_mode(hass, entry, True)
    await ws.send_json({"id": 2, "type": "sentient/brain"})
    assert "rule_outcomes" not in (await ws.receive_json())["result"]


async def test_late_device_report_is_not_credited(hass, house, freezer):
    entry, _, calls, mode = house
    mode["report"] = "no_report"
    await _trigger(hass)
    freezer.tick(timedelta(seconds=WINDOW_SECONDS + 1))
    hass.states.async_set(TARGET, "on", context=calls[0].context)
    await hass.async_block_till_done()
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    rule, = _view(entry.runtime_data)
    assert rule["opportunities"] == 1 and rule["outcomes"] == {"unconfirmed": 1}
    assert len(calls) == 1
