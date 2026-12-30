"""Paired hypothetical automation previews use one bounded local sample."""
from copy import deepcopy
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry

from custom_components.sentient.rehearse import async_paired_rehearse
from custom_components.sentient.personal_tools import EditAutomationTool
from tests.test_automation_care import EDIT, OFF, ON, PORCH, house  # noqa: F401
from tests.test_history_stats import _record, row
from tests.test_thinker import at


@pytest.fixture(autouse=True)
def midday(freezer):
    """Pin the historical window before HA starts, as conftest does for timed tests.

    In the evening, the proposed 18:05 trigger can have an extra observation
    today while the original 23:00 trigger has not happened.
    """


def _expose_porch(hass):
    hass.states.async_remove(PORCH)
    entry = entity_registry.async_get(hass).async_get_or_create(
        "light", "test", "porch", suggested_object_id="porch")
    assert entry.entity_id == PORCH
    hass.states.async_set(PORCH, "off", {"friendly_name": "Porch"})
    async_expose_entity(hass, "conversation", PORCH, True)


async def test_actual_edit_compares_one_read_and_leaves_file_and_services_alone(hass, house):
    rt, say, saved = house
    _expose_porch(hass)
    ledger = rt.brain.ledger
    assert ledger.enabled
    await _record(rt, [row(PORCH, at(9, 9), "off", "on"), row(PORCH, at(5, 18, 20), "on", "off")])
    service_calls = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, service_calls.append)
    with patch.object(ledger, "async_changes", wraps=ledger.async_changes) as records, \
         patch.object(ledger, "async_preceding", wraps=ledger.async_preceding) as preceding:
        asked = await say(EditAutomationTool(), **EDIT)
    unsubscribe()
    assert asked["paired_rehearsal"]["status"] == "observed_hypotheticals"
    pair = asked["paired_rehearsal"]
    assert pair["original"]["runs"] and pair["proposed"]["runs"]
    assert pair["original"]["trigger_moments"] == pair["original"]["runs"]
    assert pair["original"]["already"] == 5 and pair["proposed"]["already"] == 4
    assert pair["original"]["wanted"] == 0 and pair["proposed"]["wanted"] == 1
    assert records.await_count == preceding.await_count == 1
    assert records.await_args.kwargs["entities"] == [PORCH]
    assert records.await_args.kwargs["since"] == preceding.await_args.args[1]
    assert "not actual historical revisions" in pair["limits"]
    assert await saved() == [ON, OFF] and not service_calls
    # Existing approval remains the only way to write.
    assert (await say(EditAutomationTool(), yes=True, **EDIT, confirm=True))["saved"]


async def test_unexposed_reference_not_read(hass, house):
    rt, say, saved = house
    _expose_porch(hass)
    async_expose_entity(hass, "conversation", PORCH, False)
    ledger = rt.brain.ledger
    with patch.object(ledger, "async_changes", AsyncMock()) as records:
        asked = await say(EditAutomationTool(), **EDIT)
    assert asked["paired_rehearsal"]["status"] == "unverified"
    records.assert_not_awaited()
    assert await saved() == [ON, OFF]


async def test_permission_revocation_between_reads_discards_pair(hass, house):
    rt, say, saved = house
    _expose_porch(hass)
    await _record(rt, [row(PORCH, at(9, 9), "off", "on")])
    ledger = rt.brain.ledger
    async def revoke(*args, **kwargs):
        async_expose_entity(hass, "conversation", PORCH, False)
        return []
    with patch.object(ledger, "async_changes", side_effect=revoke), \
         patch.object(ledger, "async_preceding", AsyncMock()) as preceding:
        asked = await say(EditAutomationTool(), **EDIT)
    assert asked["paired_rehearsal"]["status"] == "unverified"
    assert "original" not in asked["paired_rehearsal"]
    preceding.assert_not_awaited()
    assert await saved() == [ON, OFF]


async def test_unknown_and_blocked_conditions_and_no_mutation(hass, house):
    rt, _, _ = house
    ledger = rt.brain.ledger
    guard = "binary_sensor.gate"
    await _record(rt, [row(PORCH, at(9, 9), "off", "on"),
                       row(guard, at(8, 9), "on", "off")])
    original = {**OFF, "conditions": [{"condition": "state", "entity_id": guard, "state": "on"}]}
    proposed = {**OFF, "conditions": [{"condition": "state", "entity_id": guard, "state": "off"}]}
    before = deepcopy((original, proposed))
    permit = AsyncMock(return_value=True)
    pair = await async_paired_rehearse(hass, ledger, original, proposed, permit)
    assert pair["status"] == "observed_hypotheticals"
    assert pair["original"]["blocked_conditions"] > 0
    assert pair["original"]["unknown_conditions"] > 0
    assert pair["proposed"]["runs"] > 0
    assert pair["original"]["trigger_moments"] == pair["proposed"]["trigger_moments"]
    assert (original, proposed) == before


async def test_old_unsupported_configuration_with_valid_replacement_not_read(hass, house):
    rt, _, _ = house
    ledger = rt.brain.ledger
    unsupported = {**OFF, "conditions": [{"condition": "numeric_state", "entity_id": "sensor.power", "above": 40}]}
    with patch.object(ledger, "async_changes", AsyncMock()) as records:
        pair = await async_paired_rehearse(hass, ledger, unsupported, OFF, AsyncMock(return_value=True))
    assert pair["status"] == "unverified"
    records.assert_not_awaited()


async def test_exact_old_unsupported_edit_reports_unknown(hass, house):
    from pathlib import Path
    from homeassistant.util.yaml import dump

    rt, say, saved = house
    original = {**OFF, "conditions": [{"condition": "template", "value_template": "{{ true }}"}]}
    # An existing editor rule may use a feature Sentient will not simulate.
    path = Path(hass.config.path("automations.yaml"))
    await hass.async_add_executor_job(path.write_text, dump([ON, original]))
    with patch.object(rt.brain.ledger, "async_changes", AsyncMock()) as records:
        asked = await say(EditAutomationTool(), automation="Porch off", changes={"conditions": []})
    assert asked["paired_rehearsal"]["status"] == "unverified"
    assert "unsupported" in asked["paired_rehearsal"]["reason"]
    records.assert_not_awaited()
    assert await saved() == [ON, original]


async def test_privacy_clear_during_shared_read_cannot_reintroduce_proposal(hass, house):
    rt, say, saved = house
    _expose_porch(hass)
    await _record(rt, [row(PORCH, at(9, 9), "off", "on")])
    async def clear(*args, **kwargs):
        rt.speech._privacy_generation = getattr(rt.speech, "_privacy_generation", 0) + 1
        rt.automation_pending.clear()
        return []
    with patch.object(rt.brain.ledger, "async_changes", side_effect=clear):
        asked = await say(EditAutomationTool(), **EDIT)
    assert "error" in asked and not rt.automation_pending
    assert "paired_rehearsal" not in asked
    assert await saved() == [ON, OFF]
