"""Automation changes made by voice: tried against the past, checked for clashes, undone exactly, and looked at a week later."""
from datetime import timedelta
import json
from pathlib import Path

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import dump, load_yaml
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient.automation_care import clashes
from custom_components.sentient.focus import current_request
from custom_components.sentient.llm_api import CreateAutomationTool, IdeasTool
from custom_components.sentient.personal_tools import EditAutomationTool
from tests.test_personal_assistance import call, setup_entry

PORCH, HALL = "light.porch", "light.hall"


def light(alias, at, action, entity=PORCH, item=None, **extra):
    return {"id": item or alias.lower().replace(" ", "_"), "alias": alias, "triggers": [{"trigger": "time", "at": at}],
            "actions": [{"action": f"light.turn_{action}", "target": {"entity_id": entity}}], **extra}


ON = light("Porch on", "18:00:00", "on")
OFF = light("Porch off", "23:00:00", "off")


@pytest.fixture
async def house(hass, hass_admin_user, tmp_path):
    """Real automations, loaded by Home Assistant from the editor's own file."""
    hass.config.config_dir = str(tmp_path)
    for entity in (PORCH, HALL):
        hass.states.async_set(entity, "off", {"friendly_name": entity.split(".")[1].title()})
    async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "light", "turn_off")
    path = Path(hass.config.path("automations.yaml"))
    await hass.async_add_executor_job(path.write_text, dump([ON, OFF]))

    async def config(*_args, **_kwargs):
        return {"automation": await hass.async_add_executor_job(load_yaml, str(path)) or []}

    from unittest.mock import patch

    with patch("homeassistant.config.load_yaml_config_file", side_effect=lambda *a, **k: {"automation": load_yaml(str(path)) or []}):
        assert await async_setup_component(hass, "automation", await config())
        entry = await setup_entry(hass, automation_review=True, automation_builder=True)

        async def say(tool, yes=False, **args):
            token = current_request.set("yes" if yes else "please")
            try:
                return await call(hass, tool, Context(user_id=hass_admin_user.id), **args)
            finally:
                current_request.reset(token)

        async def saved():
            return await hass.async_add_executor_job(load_yaml, str(path))

        yield entry.runtime_data, say, saved


EDIT = {"automation": "Porch off", "changes": {"triggers": [{"trigger": "time", "at": "18:05:00"}]}}


async def test_an_edit_names_the_automation_it_clashes_with_before_the_yes(house):
    _, say, saved = house
    asked = await say(EditAutomationTool(), **EDIT)
    assert "Porch on" in asked["clash"] and "18:00" in asked["clash"]
    assert await saved() == [ON, OFF]


async def test_an_edit_is_tried_against_the_past_or_says_why_not(house):
    _, say, _ = house
    asked = await say(EditAutomationTool(), **EDIT)
    assert asked.get("rehearsal") or asked.get("not_rehearsed")


async def test_every_edit_can_be_put_back_exactly(house):
    rt, say, saved = house
    await say(EditAutomationTool(), **EDIT)
    assert (await say(EditAutomationTool(), yes=True, **EDIT, confirm=True))["saved"]
    assert (await saved())[1]["triggers"] == EDIT["changes"]["triggers"]
    asked = await say(IdeasTool(), action="undo")
    assert "Porch off" in asked["read_back"]
    assert (await say(IdeasTool(), yes=True, action="undo", confirm=True))["changed"]
    assert await saved() == [ON, OFF]


async def test_an_edit_sent_as_json_text_works_the_same(house):
    """Home Assistant gives Google's AI no way to send free-form fields except as {"json": "..."}."""
    _, say, saved = house
    wrapped = {"automation": "Porch off", "changes": {"json": json.dumps(EDIT["changes"])}}
    asked = await say(EditAutomationTool(), **wrapped)
    assert "Porch on" in asked["clash"] and asked["changes"] == EDIT["changes"]
    assert (await say(EditAutomationTool(), yes=True, **wrapped, confirm=True))["saved"]
    assert (await saved())[1]["triggers"] == EDIT["changes"]["triggers"]


@pytest.mark.parametrize("text", ["not json", "[1]", '"on"'])
async def test_json_text_that_isnt_fields_changes_nothing(house, text):
    _, say, saved = house
    with pytest.raises(HomeAssistantError):
        await say(EditAutomationTool(), automation="Porch off", changes={"json": text})
    assert await saved() == [ON, OFF]


async def test_every_read_back_asks_so_a_speaker_keeps_listening(house):
    _, say, _ = house
    new = {k: v for k, v in light("Hall on", "19:00:00", "on", HALL).items() if k != "id"}
    made = await say(CreateAutomationTool(), **new)
    edited = await say(EditAutomationTool(), **EDIT)
    await say(EditAutomationTool(), yes=True, **EDIT, confirm=True)
    undone = await say(IdeasTool(), action="undo")
    assert all("?" in asked["next"] for asked in (made, edited, undone))


async def test_a_new_automation_can_be_taken_away_again(hass, house):
    rt, say, saved = house
    new = {k: v for k, v in light("Hall on", "19:00:00", "on", HALL).items() if k != "id"}
    assert "clash" not in await say(CreateAutomationTool(), **new)
    assert (await say(CreateAutomationTool(), yes=True, **new, confirm=True))["saved"]
    assert len(await saved()) == 3 and hass.states.get("automation.hall_on")
    await say(IdeasTool(), action="undo")
    assert (await say(IdeasTool(), yes=True, action="undo", confirm=True))["changed"]
    assert await saved() == [ON, OFF] and hass.states.get("automation.hall_on") is None


async def test_one_changed_by_hand_since_is_left_alone(hass, house):
    rt, say, saved = house
    await say(EditAutomationTool(), **EDIT)
    await say(EditAutomationTool(), yes=True, **EDIT, confirm=True)
    rows = await saved()
    rows[1]["alias"] = "Porch off, mine"
    await hass.async_add_executor_job(Path(hass.config.path("automations.yaml")).write_text, dump(rows))
    result = await rt.ideas.async_undo()
    assert "error" in result and (await saved())[1]["alias"] == "Porch off, mine"


async def test_a_week_later_it_says_how_often_it_ran_and_whether_anyone_undid_it(hass, house, freezer):
    rt, say, _ = house
    await say(EditAutomationTool(), **EDIT)
    await say(EditAutomationTool(), yes=True, **EDIT, confirm=True)
    entity = next(s.entity_id for s in hass.states.async_all("automation") if s.attributes.get("id") == "porch_off")
    for _ in range(3):
        hass.bus.async_fire("automation_triggered", {"name": "Porch off", "entity_id": entity})
    hass.bus.async_fire("automation_triggered", {"name": "Porch on", "entity_id": "automation.porch_on"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(days=6))
    await rt.automation_care.async_look_back()
    assert rt.ideas.done[-1]["outcome"] is None
    freezer.tick(timedelta(days=1, minutes=5))
    await rt.automation_care.async_look_back()
    done = rt.ideas.done[-1]
    assert "Trigger events observed by Sentient: 3" in done["outcome"]
    assert "after: not verified" in done["outcome"]
    assert any("Trigger events observed by Sentient: 3" in str(row) for row in rt.timeline.items)
    before = len(rt.timeline.items)
    await rt.automation_care.async_look_back()
    assert len(rt.timeline.items) == before  # said once


async def test_a_later_edit_takes_over_the_look_back(house):
    rt, say, saved = house
    for at in ("18:05:00", "19:30:00"):
        args = {"automation": "Porch off", "changes": {"triggers": [{"trigger": "time", "at": at}]}}
        await say(EditAutomationTool(), **args)
        assert (await say(EditAutomationTool(), yes=True, **args, confirm=True))["saved"]
    assert [d["outcome"] for d in rt.ideas.done] == ["it was changed again", None]
    await rt.ideas.async_undo()
    assert (await saved())[1]["triggers"][0]["at"] == "18:05:00"
    await rt.ideas.async_undo()  # and the one before it, exactly
    assert await saved() == [ON, OFF]


async def test_switched_off_edits_work_as_before(house):
    rt, say, _ = house
    rt.options["automation_care"] = False
    asked = await say(EditAutomationTool(), **EDIT)
    assert not {"clash", "rehearsal", "not_rehearsed", "dependency_impact", "dependency_unchecked"} & asked.keys()
    await say(EditAutomationTool(), yes=True, **EDIT, confirm=True)
    assert not rt.ideas.undoable()


@pytest.mark.parametrize(("other", "expected"), [
    (light("A", "18:10:00", "off"), True), (light("A", "20:00:00", "off"), False), (light("A", "18:10:00", "off", HALL), False),
    (light("A", "18:00:00", "on"), True),  # already does the same thing
    ({**light("A", "18:10:00", "off"), "conditions": [{"condition": "time", "weekday": ["sat", "sun"]}]}, False),
    ({"id": "a", "alias": "A", "trigger": {"platform": "time", "at": "18:10:00"}, "action": {"service": "light.turn_off", "entity_id": PORCH}}, True),
    ({"id": "a", "alias": "A", "triggers": [{"trigger": "time", "at": "18:10:00"}],
      "actions": [{"if": [], "then": [{"action": "light.turn_off", "target": {"entity_id": [PORCH]}}]}]}, True),
    ({"id": "a", "alias": "A", "use_blueprint": {"path": "x"}}, False), ({"id": "a", "alias": "A", "triggers": [], "actions": "{{ 1 }}"}, False),
])
async def test_what_counts_as_a_clash(hass, other, expected):
    hass.states.async_set(PORCH, "off", {"friendly_name": "Porch"})
    new = {**ON, "conditions": [{"condition": "time", "weekday": ["mon", "tue", "wed", "thu", "fri"]}]}
    assert bool(clashes(hass, new, [other])) is expected


async def test_the_same_trigger_doing_opposite_things_is_a_clash(hass):
    hass.states.async_set(PORCH, "off", {"friendly_name": "Porch"})
    door = {"trigger": "state", "entity_id": "binary_sensor.door", "to": "on"}
    a, b = ({**light(name, "18:00:00", want), "triggers": [door]} for name, want in (("A", "on"), ("B", "off")))
    assert "when binary_sensor.door" not in clashes(hass, a, [b])[0] and "same moment" in clashes(hass, a, [b])[0]


async def test_preview_reports_shared_dependencies_and_changed_references_without_saving(house):
    _, say, saved = house
    asked = await say(EditAutomationTool(), automation="Porch off", changes={
        "actions": [{"action": "light.turn_off", "target": {"entity_id": HALL}}]})
    impact = asked["dependency_impact"]
    assert impact["changes"]["added_references"] == [HALL]
    assert impact["changes"]["removed_references"] == [PORCH]
    assert impact["related_count"] == 1
    [shared] = impact["related_automations"]
    assert shared["automation"] == "automation.porch_on"
    assert shared["shared_before"] == [PORCH] and shared["shared_after"] == []
    assert await saved() == [ON, OFF]


async def test_confirmed_edit_compares_real_retained_trace_metadata_without_dispatching_at_review(hass, house, freezer):
    from homeassistant.components.trace.const import DATA_TRACE

    rt, say, saved = house
    entity = "automation.porch_off"
    # A real Home Assistant trace from a test-only, mocked service.
    await hass.services.async_call("automation", "trigger", {"entity_id": entity}, blocking=True)
    await hass.async_block_till_done()
    assert hass.data[DATA_TRACE].get("automation.porch_off")
    freezer.tick(timedelta(seconds=1))
    await say(EditAutomationTool(), **EDIT)
    assert (await say(EditAutomationTool(), yes=True, **EDIT, confirm=True))["saved"]
    record = rt.ideas.done[-1]
    assert record["data"]["trace_review"]["before"]["finished"] == 1
    freezer.tick(timedelta(seconds=1))
    await hass.services.async_call("automation", "trigger", {"entity_id": entity}, blocking=True)
    await hass.async_block_till_done()
    # Drain unrelated scheduled automation ticks caused by advancing the clock
    # before checking that the review itself never dispatches.
    rt.automation_care.async_stop()
    rt.thinker.async_stop()
    freezer.tick(timedelta(days=7))
    await hass.async_block_till_done()
    assert record["outcome"] is None
    before_file = await saved()
    from unittest.mock import patch, AsyncMock

    with patch.object(type(hass.services), "async_call", AsyncMock()) as dispatch:
        await rt.automation_care.async_look_back()
    dispatch.assert_not_awaited()
    review = record["data"]["trace_review"]
    assert review["editor_fingerprint_verified"]
    assert review["approved_fingerprint"] == record["undo"]["fingerprint"]
    assert review["after"]["finished"] == 1
    assert not review["per_trace_revision_verified"]
    assert "does not establish that devices changed" in record["outcome"]
    assert await saved() == before_file


async def test_manual_editor_change_makes_later_trace_review_unknown(hass, house, freezer):
    rt, say, saved = house
    await say(EditAutomationTool(), **EDIT)
    assert (await say(EditAutomationTool(), yes=True, **EDIT, confirm=True))["saved"]
    record = rt.ideas.done[-1]
    rows = await saved()
    rows[1]["alias"] = "changed separately"
    await hass.async_add_executor_job(Path(hass.config.path("automations.yaml")).write_text, dump(rows))
    freezer.tick(timedelta(days=7, seconds=1))
    await rt.automation_care.async_look_back()
    review = record["data"]["trace_review"]
    assert not review["editor_fingerprint_verified"] and review["after"]["status"] == "unknown"
    assert review["device_result"]["status"] == "unknown"
    assert "fingerprint differs" in review["after"]["reason"]
    assert "trigger coverage not verified" in record["outcome"]
    assert await saved() == rows



async def test_new_automation_receipt_has_no_before_sample_and_keeps_undo(hass, house, freezer):
    rt, say, saved = house
    new = {k: v for k, v in light("Hall on", "19:00:00", "on", HALL).items() if k != "id"}
    await say(CreateAutomationTool(), **new)
    made = await say(CreateAutomationTool(), yes=True, **new, confirm=True)
    assert made["saved"]
    record = rt.ideas.done[-1]
    assert record["data"]["trace_review"]["before"] is None
    assert record["data"]["trace_review"]["loaded"] is True
    assert record["undo"]["fingerprint"]
    rt.automation_care.async_stop()
    freezer.tick(timedelta(days=7, seconds=1))
    await rt.automation_care.async_look_back()
    assert record["data"]["trace_review"]["after"]["status"] == "unknown"
    assert "before: not verified" in record["outcome"]
    assert (await rt.ideas.async_undo())["changed"]
    assert await saved() == [ON, OFF]


async def test_failed_reload_keeps_undo_but_does_not_claim_trace_verification(hass, house, freezer):
    from unittest.mock import patch, AsyncMock

    rt, say, saved = house
    await say(EditAutomationTool(), **EDIT)
    with patch("custom_components.sentient.skills.async_activate", AsyncMock(return_value={"loaded": False, "active": False})):
        result = await say(EditAutomationTool(), yes=True, **EDIT, confirm=True)
    assert result["saved"] and not result["loaded"]
    record = rt.ideas.done[-1]
    assert record["data"]["trace_review"]["loaded"] is False and record["undo"]["fingerprint"]
    rt.automation_care.async_stop()
    freezer.tick(timedelta(days=7, seconds=1))
    await rt.automation_care.async_look_back()
    assert record["data"]["trace_review"]["after"]["status"] == "unknown"
    assert "reload was not verified" in record["outcome"]
    assert (await rt.ideas.async_undo())["changed"]
    assert await saved() == [ON, OFF]


async def test_approved_edit_observes_exact_context_device_reports(hass, house, freezer):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.helpers import entity_registry

    rt, say, saved = house
    hass.states.async_remove(PORCH)  # fixture created an unregistered state; bind its exact ID first
    entry = entity_registry.async_get(hass).async_get_or_create("light", "test", "porch", suggested_object_id="porch")
    assert entry.entity_id == PORCH
    async_expose_entity(hass, "conversation", PORCH, True)
    hass.states.async_set(PORCH, "on")
    await say(EditAutomationTool(), **EDIT)
    assert (await say(EditAutomationTool(), yes=True, **EDIT, confirm=True))["saved"]
    record = rt.ideas.done[-1]
    review = record["data"]["trace_review"]
    evidence = review["device_evidence"]
    assert evidence["targets"][PORCH]["want"] == "off"
    entity = next(s.entity_id for s in hass.states.async_all("automation") if s.attributes.get("id") == "porch_off")

    calls = []
    async def report_off(call):
        calls.append(call)
        hass.states.async_set(PORCH, "off", context=call.context)

    hass.services.async_register("light", "turn_off", report_off)
    freezer.tick(timedelta(seconds=1))
    await hass.services.async_call("automation", "trigger", {"entity_id": entity}, blocking=True)
    await hass.async_block_till_done()
    assert len(calls) == 1
    assert evidence["needed"] == 1 and evidence["matched"] == 1
    # A no-op run finds the entity already correct. It does not prove a new change.
    freezer.tick(timedelta(seconds=1))
    await hass.services.async_call("automation", "trigger", {"entity_id": entity}, blocking=True)
    await hass.async_block_till_done()
    assert evidence["already"] == 1 and evidence["matched"] == 1

    # A different context, even a child context, is not proof of this run's action.
    hass.states.async_set(PORCH, "on")
    await hass.async_block_till_done()
    ctx = Context()
    hass.bus.async_fire("automation_triggered", {"entity_id": entity}, context=ctx)
    await hass.async_block_till_done()
    hass.states.async_set(PORCH, "off", context=Context(parent_id=ctx.id))
    await hass.async_block_till_done()
    assert evidence["needed"] == 2 and evidence["matched"] == 1

    # Unavailable and assumed/restored states do not establish a measured transition.
    hass.states.async_set(PORCH, "unavailable")
    await hass.async_block_till_done()
    ctx2 = Context()
    hass.bus.async_fire("automation_triggered", {"entity_id": entity}, context=ctx2)
    await hass.async_block_till_done()
    hass.states.async_set(PORCH, "off", context=ctx2)
    await hass.async_block_till_done()
    assert evidence["unknown_start"] == 1 and evidence["matched"] == 1

    # A run link cannot survive its window, even with an exact context.
    hass.states.async_set(PORCH, "on")
    await hass.async_block_till_done()
    aged = Context()
    hass.bus.async_fire("automation_triggered", {"entity_id": entity}, context=aged)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=6))
    hass.states.async_set(PORCH, "off", context=aged)
    await hass.async_block_till_done()
    assert evidence["needed"] == 3 and evidence["matched"] == 1

    # A restored/assumed start is not a device reading, and a restored report
    # cannot verify a valid start. Subsequent privacy changes stop pending work.
    hass.states.async_set(PORCH, "on", {"assumed_state": True})
    await hass.async_block_till_done()
    assumed = Context()
    hass.bus.async_fire("automation_triggered", {"entity_id": entity}, context=assumed)
    await hass.async_block_till_done()
    hass.states.async_set(PORCH, "off", context=assumed)
    await hass.async_block_till_done()
    assert evidence["unknown_start"] == 2 and evidence["matched"] == 1

    hass.states.async_set(PORCH, "on")
    await hass.async_block_till_done()
    restored = Context()
    hass.bus.async_fire("automation_triggered", {"entity_id": entity}, context=restored)
    hass.bus.async_fire("automation_triggered", {"entity_id": entity}, context=restored)
    await hass.async_block_till_done()
    hass.states.async_set(PORCH, "off", {"restored": True}, context=restored)
    await hass.async_block_till_done()
    assert evidence["needed"] == 4 and evidence["matched"] == 1

    hass.states.async_set(PORCH, "on")
    await hass.async_block_till_done()
    private = Context()
    hass.bus.async_fire("automation_triggered", {"entity_id": entity}, context=private)
    await hass.async_block_till_done()
    rt.speech.guest_mode = True
    hass.states.async_set(PORCH, "off", context=private)
    await hass.async_block_till_done()
    rt.speech.guest_mode = False
    assert evidence["needed"] == 5 and evidence["matched"] == 1
    rt.automation_care.async_stop()
    rt.thinker.async_stop()
    freezer.tick(timedelta(days=7))
    await hass.async_block_till_done()
    before = await saved()
    from unittest.mock import patch, AsyncMock

    with patch.object(type(hass.services), "async_call", AsyncMock()) as dispatch:
        await rt.automation_care.async_look_back()
    dispatch.assert_not_awaited()
    assert review["device_result"]["matched"] == 1
    assert review["device_result"]["without_matching_report"] == 4
    assert "1 matching state transition" in record["outcome"]
    assert "not proven failures" in record["outcome"]
    assert "do not prove physical operation" in record["outcome"]
    assert await saved() == before


async def test_real_failed_condition_trace_is_not_reported_as_unknown_or_success(hass, house, freezer):
    from custom_components.sentient.automation_receipt import sample
    from homeassistant.util import dt as dt_util

    rt, say, _saved = house
    args = {"automation": "Porch off", "changes": {"conditions": [{"condition": "state", "entity_id": PORCH, "state": "on"}]}}
    await say(EditAutomationTool(), **args)
    assert (await say(EditAutomationTool(), yes=True, **args, confirm=True))["saved"]
    entity = next(s.entity_id for s in hass.states.async_all("automation") if s.attributes.get("id") == "porch_off")
    hass.states.async_set(PORCH, "off")
    freezer.tick(timedelta(seconds=1))
    await hass.services.async_call("automation", "trigger", {"entity_id": entity, "skip_condition": False}, blocking=True)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=1))
    now = dt_util.utcnow()
    evidence = sample(hass, "porch_off", now - timedelta(minutes=1), now)
    assert evidence["conditions_blocked"] == 1
    assert evidence["finished"] == 0 and evidence["errors"] == 0 and evidence["unverified"] == 0
