"""Automation previews and learned drafts use recorded evidence, not today's state."""
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant

from custom_components.sentient.rehearse import History, _passes, async_rehearse
from tests.test_brain import _setup
from tests.test_history_stats import _record, row
from tests.test_thinker import PORCH, _habit, at


async def test_rehearsal_does_not_use_current_state_for_unrecorded_target(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    hass.states.async_set("light.porch", "on")
    await _record(rt, [row("light.other", at(9, 9), "off", "on")])
    result = await async_rehearse(hass, rt.brain.ledger, PORCH)
    assert result["ok"] and result["runs"] > 0
    assert (result["already"], result["wanted"], result["against"], result["unclear"]) == (0, 0, 0, result["runs"])
    assert "enough evidence" in result["says"]
    assert "never went against" not in result["says"]
    assert hass.states.get("light.porch").state == "on"


async def test_rehearsal_uses_recorded_baseline_before_window(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    hass.states.async_set("light.porch", "off")
    await _record(rt, [row("light.porch", at(40, 9), "off", "on")])
    result = await async_rehearse(hass, rt.brain.ledger, PORCH)
    assert result["ok"] and result["runs"] > 0
    assert result["already"] == result["runs"] and result["unclear"] == 0


def test_history_does_not_project_first_report_backwards_or_cross_missing_transitions(hass: HomeAssistant):
    history = History(hass, [row("light.porch", 100, "on", "off"),
                             row("light.porch", 200, "on", "off"),
                             row("light.porch", 300, "off", "unavailable"),
                             row("light.porch", 400, "unavailable", "on")], 0, 500)
    assert history.state("light.porch", 99) is None
    assert history.state("light.porch", 100) == "off"  # exact observation
    assert history.state("light.porch", 150) is None  # the next row's old state disagrees
    assert history.state("light.porch", 250) == "off"
    assert history.state("light.porch", 350) is None
    assert history.state("light.porch", 450) == "on"


@pytest.mark.parametrize(("operator", "known", "expected"), [
    ("and", "on", None), ("and", "off", False),
    ("or", "on", True), ("or", "off", None),
    ("not", "on", False), ("not", "off", None),
])
def test_unknown_conditions_propagate_through_logic(hass: HomeAssistant, operator, known, expected):
    history = History(hass, [row("light.known", 100, "unknown", known)], 0, 500)
    config = {"condition": operator, "conditions": [
        {"condition": "state", "entity_id": "light.missing", "state": "on"},
        {"condition": "state", "entity_id": "light.known", "state": "on"}]}
    assert _passes(hass, config, 200, history) is expected


async def test_unknown_negated_condition_is_not_a_confirmed_run_in_preview(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    hass.states.async_set("light.porch", "off")
    hass.states.async_set("binary_sensor.door", "off")
    await _record(rt, [row("light.porch", at(9, 9), "off", "on")])
    config = {**PORCH, "conditions": [{"condition": "not", "conditions": [
        {"condition": "state", "entity_id": "binary_sensor.door", "state": "on"}]}]}
    result = await async_rehearse(hass, rt.brain.ledger, config)
    assert result["ok"] and result["runs"] == 0 and result["unknown_conditions"] > 0
    assert "no confirmed runs" in result["says"] and "conditions couldn't be checked" in result["says"]
    preview = await rt.automation_care.async_preview(config)
    assert "conditions couldn't be checked" in preview["rehearsal"]
    assert hass.states.get("light.porch").state == "off"


async def test_multiple_targets_need_evidence_for_every_action(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    hass.states.async_set("light.hall", "on")
    await _record(rt, [row("light.porch", at(9, 9), "off", "on"),
                       row("light.porch", at(9, 10), "on", "off"),
                       row("light.porch", at(5, 18, 20), "off", "on")])
    config = {**PORCH, "actions": [{"action": "light.turn_on", "target": {"entity_id": ["light.porch", "light.hall"]}}]}
    result = await async_rehearse(hass, rt.brain.ledger, config)
    assert result["ok"] and result["runs"] > 0
    assert (result["wanted"], result["already"], result["unclear"]) == (0, 0, result["runs"])


async def test_missing_trigger_history_and_unmodelled_brightness_are_not_rehearsed(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    await _record(rt, [row("light.porch", at(9, 9), "off", "on")])
    no_trigger_history = {**PORCH, "triggers": [{"trigger": "state", "entity_id": "binary_sensor.door", "to": "on"}]}
    assert not (await async_rehearse(hass, rt.brain.ledger, no_trigger_history))["ok"]
    brightness = {**PORCH, "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.porch"},
                                        "data": {"brightness_pct": 30}}]}
    assert not (await async_rehearse(hass, rt.brain.ledger, brightness))["ok"]


async def test_proven_habit_is_not_drafted_if_recent_rehearsal_is_mostly_unknown(hass: HomeAssistant):
    rt = (await _setup(hass, automation_builder=True)).runtime_data
    routine, _ = _habit(rt)
    routine.proof_days = routine.proof_hits = 4
    assert routine.proven
    hass.states.async_set("light.porch", "off")
    # The older house-wide rows make a long rehearsal possible, but porch evidence
    # is only a single change, near the end of the window, with no earlier coverage.
    await _record(rt, [row("light.other", at(40, 9), "off", "on"),
                       row("light.porch", at(2, 9), "off", "on")])
    with patch("custom_components.sentient.skills.async_check_automation", return_value={"ok": True}):
        await rt.thinker._drafts(rt.brain)
    assert not any(item["kind"] == "draft" for item in rt.ideas.open)


def test_disabled_conditions_follow_ha_logic(hass: HomeAssistant):
    history = History(hass, [], 0, 100)
    disabled = {"condition": "state", "entity_id": "light.missing", "state": "on", "enabled": False}
    assert _passes(hass, {"condition": "or", "conditions": [disabled]}, 50, history) is False
    assert _passes(hass, {"condition": "not", "conditions": [disabled]}, 50, history) is True


async def test_a_devices_own_change_does_not_prove_a_person_wanted_it(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    await _record(rt, [row("light.porch", at(9, 9), "on", "off"),
                       row("light.porch", at(5, 18, 20), "off", "on", cause="device"),
                       row("light.porch", at(5, 23), "on", "off", cause="device")])
    result = await async_rehearse(hass, rt.brain.ledger, PORCH)
    assert result["ok"] and result["wanted"] == result["against"] == 0
    assert result["unclear"] == result["runs"]


async def test_group_targets_cannot_use_one_aggregate_state_as_proof(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    hass.states.async_set("light.porch", "on", {"entity_id": ["light.a", "light.b"]})
    await _record(rt, [row("light.porch", at(9, 9), "off", "on")])
    result = await async_rehearse(hass, rt.brain.ledger, PORCH)
    assert not result["ok"] and "group" in result["why"]


async def test_attribute_only_triggers_cannot_be_replayed_from_state_ledger(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    await _record(rt, [row("light.porch", at(9, 9), "off", "on")])
    config = {**PORCH, "triggers": [{"trigger": "state", "entity_id": "light.porch"}]}
    result = await async_rehearse(hass, rt.brain.ledger, config)
    assert not result["ok"] and "attribute changes" in result["why"]


async def test_a_wait_cannot_be_proven_over_an_inconsistent_state_chain(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    await _record(rt, [row("binary_sensor.door", at(9, 9), "off", "on"),
                       row("binary_sensor.door", at(9, 12), "off", "on")])
    config = {**PORCH, "triggers": [{"trigger": "state", "entity_id": "binary_sensor.door", "to": "on", "for": "00:30:00"}]}
    result = await async_rehearse(hass, rt.brain.ledger, config)
    assert not result["ok"] and "waiting period" in result["why"]


async def test_a_wait_without_a_later_corroborating_transition_is_not_proven(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    await _record(rt, [row("binary_sensor.door", at(9, 9), "off", "on")])
    config = {**PORCH, "triggers": [{"trigger": "state", "entity_id": "binary_sensor.door", "to": "on", "for": "00:30:00"}]}
    result = await async_rehearse(hass, rt.brain.ledger, config)
    assert not result["ok"] and "corroborated" in result["why"]


async def test_ordinary_trigger_does_not_treat_recovery_as_physical_change_but_explicit_outage_trigger_is_supported(hass: HomeAssistant):
    rt = (await _setup(hass)).runtime_data
    await _record(rt, [row("binary_sensor.door", at(9, 9), "off", "unavailable"),
                       row("binary_sensor.door", at(9, 10), "unavailable", "on"),
                       row("binary_sensor.door", at(9, 11), "on", "off")])
    config = {**PORCH, "triggers": [{"trigger": "state", "entity_id": "binary_sensor.door", "to": "on"}]}
    result = await async_rehearse(hass, rt.brain.ledger, config)
    assert not result["ok"] and "reporting back" in result["why"]
    config["triggers"][0]["to"] = "unavailable"
    result = await async_rehearse(hass, rt.brain.ledger, config)
    assert result["ok"] and result["runs"] == 1
