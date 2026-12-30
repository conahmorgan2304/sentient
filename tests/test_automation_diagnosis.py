"""Exact read-only automation evidence through the configured Assist entry."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.trace.const import DATA_TRACE
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from custom_components.sentient import investigation
from tests.test_automation_receipt import ShortTrace
from tests.test_guarded_command_reply import assist  # noqa: F401

ASK = "Why didn't the porch light automation run in the last hour?"
ENTITY = "automation.porch_light"


def configure(hass, rt, *, state="on", last=None):
    rt.options.update(unified_evidence=True, evidence_investigation=True, automation_review=True)
    entity_registry.async_get(hass).async_get_or_create("automation", "automation", "porch",
                                                      suggested_object_id="porch_light")
    hass.states.async_set(ENTITY, state, {"id": "porch", "friendly_name": "Porch light", "last_triggered": last})
    async_expose_entity(hass, "conversation", ENTITY, True)


@pytest.mark.parametrize("question", [
    ASK, "Why did not the porch light automation run yesterday?",
    "Why didn't automation.porch_light run today?",
])
def test_exact_automation_question(question):
    assert investigation.requested(question).kind == "automation_diagnosis"


@pytest.mark.parametrize("question", [
    "Why didn't the washing machine run today?",
    "Why didn't the porch light automation run today and fix it?",
    "Why didn't the porch light or garden automation run today?",
])
def test_ordinary_why_is_not_captured(question):
    assert investigation.requested(question) is None


async def test_retained_terminal_and_current_observations(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    now = dt_util.utcnow()
    began = now - timedelta(minutes=10)
    configure(hass, rt, state="off", last=began)
    hass.data[DATA_TRACE] = {"automation.porch": {
        "done": ShortTrace("done", began, began + timedelta(seconds=1)),
        "bad": ShortTrace("bad", began, began, execution="error", error="private exception text"),
        "pending": ShortTrace("pending", began, None, state="running"),
        "old": ShortTrace("old", began - timedelta(hours=2), began),
    }}
    calls = []
    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    said, listen, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    unsub()
    assert "currently disabled" in said
    assert "latest trigger at" in said and "within that window" in said
    assert "2 stopped runs: 1 marked finished, 1 with errors" in said
    assert "Trace metadata or outcomes not verified: 1" in said
    assert "current setting does not establish the historical setting" in said
    assert "whether a device action succeeded" in said
    assert "private exception text" not in said
    provider.assert_not_awaited()
    assert not calls and not listen


@pytest.mark.parametrize("policy", ["anonymous", "read_only", "guest", "hidden", "not_exposed", "duplicate", "review_disabled"])
async def test_before_trace_lookup(hass, assist, hass_admin_user, hass_read_only_user, policy):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    context = Context(user_id=hass_admin_user.id)
    if policy == "anonymous":
        context = Context()
    elif policy == "read_only":
        context = Context(user_id=hass_read_only_user.id)
    elif policy == "guest":
        rt.speech.guest_mode = True
    elif policy == "hidden":
        entity_registry.async_get(hass).async_update_entity(ENTITY, hidden_by=entity_registry.RegistryEntryHider.USER)
    elif policy == "not_exposed":
        async_expose_entity(hass, "conversation", ENTITY, False)
    elif policy == "duplicate":
        hass.states.async_set("automation.other", "on", {"id": "other", "friendly_name": "Porch light"})
    else:
        rt.options["automation_review"] = False
    with patch.object(investigation.automation_receipt, "sample") as sample:
        said, _, _ = await turn(ASK, context=context)
    assert "currently enabled" not in said
    assert "private" in said.lower() or "administrator" in said or "sign in" in said
    sample.assert_not_called()
    provider.assert_not_awaited()


async def test_changed_visibility_discards_observations(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    def sample(*args):
        async_expose_entity(hass, "conversation", ENTITY, False)
        return {"status": "observed", "terminal": 1, "finished": 1, "errors": 0, "other": 0, "unverified": 0}
    with patch.object(investigation.automation_receipt, "sample", side_effect=sample):
        said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    assert "administrator" in said and "marked finished" not in said
    provider.assert_not_awaited()


@pytest.mark.parametrize("duplicate_id", [True, False])
async def test_missing_trace_is_unknown(hass, assist, hass_admin_user, duplicate_id):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    if duplicate_id:
        hass.states.async_set("automation.other", "on", {"id": "porch", "friendly_name": "Other"})
    said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    assert "latest trigger time is not verified" in said
    assert "No reliable stopped run trace" in said
    assert "Retained traces can be incomplete" in said
    provider.assert_not_awaited()


async def test_signed_in_typed_path(hass, assist, hass_admin_user):
    from homeassistant.components import conversation

    _, provider, _, _, _, rt = assist
    configure(hass, rt)
    agent, = [e.entity_id for e in entity_registry.async_get(hass).entities.values()
              if e.domain == "conversation" and e.platform == "sentient" and e.unique_id.endswith("_voice")]
    result = await conversation.async_converse(hass, ASK, None, Context(user_id=hass_admin_user.id),
                                               language="en", agent_id=agent)
    assert "currently enabled" in result.response.speech["plain"]["speech"]
    provider.assert_not_awaited()


async def test_review_permission_rechecked_after_observation(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    def sample(*args):
        rt.options["automation_review"] = False
        return {"status": "observed", "terminal": 1, "finished": 1, "errors": 0, "other": 0, "unverified": 0}
    with patch.object(investigation.automation_receipt, "sample", side_effect=sample):
        said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    assert "private" in said and "marked finished" not in said
    provider.assert_not_awaited()


async def test_ordinary_why_still_uses_previous_route(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    configure(hass, rt)
    with patch.object(investigation.automation_receipt, "sample") as sample:
        await turn("Why didn't the washing machine run today?", "I don't have enough information.",
                   context=Context(user_id=hass_admin_user.id))
    sample.assert_not_called()
    provider.assert_awaited_once()


async def test_reports_actual_condition_block_without_guessing_which(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    now = dt_util.utcnow()
    began = now - timedelta(minutes=10)
    configure(hass, rt)
    hass.data[DATA_TRACE] = {"automation.porch": {
        "blocked": ShortTrace("blocked", began, began, execution="failed_conditions"),
    }}
    said, _, _ = await turn(ASK, context=Context(user_id=hass_admin_user.id))
    assert "1 run as blocked by conditions" in said
    assert "why conditions failed" in said
    provider.assert_not_awaited()
