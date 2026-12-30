"""Actual Assist fallback credits only a proven local record, not unsupported reply text."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import entity_registry, llm
from homeassistant.util import dt as dt_util

from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.llm_api import VisitorsTool
from tests.test_guarded_command_reply import assist  # noqa: F401


def _offline(rt):
    # Exercise the existing unguarded fallback rather than a native local
    # shortcut or the guarded mode that deliberately refuses unrestricted retries.
    rt.options.update(instant_answers=False, household_facts=False, native_household_questions=False,
                      show_answers=False, offline_answers=True, work_offline=False,
                      guarded_control=False, conversation_sessions=False, voice_self_check=False)


def _visit(rt, *, days=0):
    rt.visitors.log.appendleft({"time": (dt_util.utcnow() - timedelta(days=days)).isoformat(),
                               "description": "a courier delivered a parcel"})


@pytest.mark.parametrize("failed_tool", [False, True])
async def test_real_assist_offline_visitor_evidence_preserves_provider_failures(hass, assist, hass_admin_user, failed_tool):
    turn, rounds, calls, _, _, rt = assist
    _offline(rt)
    _visit(rt)
    replies = ([llm.ToolInput("sentient_visitors", {})], "") if failed_tool else ("",)
    marked_at = []
    mark = rt.reliability.from_records

    def record(conversation_id):
        marked_at.append(rounds.await_count)
        mark(conversation_id)

    with patch.object(BackedUpAgent, "_worth_retrying", return_value=False), patch.object(
            VisitorsTool, "async_call", new_callable=AsyncMock, return_value={"error": "visitor lookup unavailable"}) as tool, \
            patch.object(rt.reliability, "from_records", side_effect=record):
        said, listen, cid = await turn("Did anyone come round today?", *replies, context=Context(user_id=hass_admin_user.id))
    assert "a courier delivered a parcel" in said and "straight from the house" in said
    assert not listen and not calls
    assert marked_at == [rounds.await_count]  # no provider round after the local receipt
    assert rounds.await_count in ((2, 3) if failed_tool else (1,))
    assert tool.await_count == int(failed_tool)
    assert hass.data[DATA_CHAT_LOGS][cid].content[-1].content == said
    summary = rt.reliability.summary()
    assert summary["turns"] == 1
    assert summary["clean_turns"] == int(not failed_tool)
    assert {row["kind"]: row["count"] for row in summary["counts"]} == ({"tool_failed": 1} if failed_tool else {})
    if failed_tool:
        assert "visitor lookup unavailable" in summary["recent"][0]["problems"][0]["detail"]


@pytest.mark.parametrize(("question", "sample", "marked"), [
    ("Did anyone come round yesterday?", "today", False),
    ("Did anyone come round today?", "empty", False),  # an empty log doesn't prove absence
    ("Has anyone been logged at the door today?", "empty", True),  # explicit bounded log question
    ("Did anyone come round today?", "older_first", False),
    ("Did anyone come round today?", "future", False),
    ("Did anyone come round today?", "partial", False),
])
async def test_real_assist_offline_only_marks_matching_complete_log_evidence(
        hass, assist, hass_admin_user, question, sample, marked):
    turn, _, calls, _, _, rt = assist
    _offline(rt)
    if sample == "today":
        _visit(rt)
    elif sample == "older_first":
        _visit(rt)
        _visit(rt, days=1)
    elif sample == "future":
        _visit(rt, days=-1)
    elif sample == "partial":
        for _ in range(4):
            _visit(rt)
    with patch.object(BackedUpAgent, "_worth_retrying", return_value=False), patch.object(
            rt.reliability, "from_records", wraps=rt.reliability.from_records) as receipt:
        said, _, _ = await turn(question, "", context=Context(user_id=hass_admin_user.id))
    assert "straight from the house" in said and not calls
    assert receipt.call_count == int(marked)
    summary = rt.reliability.summary()
    assert summary["turns"] == 1
    assert ("no_evidence" in [r["kind"] for r in summary["counts"]]) is not marked


@pytest.mark.parametrize("question", ["What happened yesterday?", "When did the washing machine last finish?"])
async def test_real_assist_missing_or_refused_local_answer_does_not_mark_evidence(
        hass, assist, hass_admin_user, question):
    turn, _, calls, _, _, rt = assist
    _offline(rt)
    entity = entity_registry.async_get(hass).async_get_or_create(
        "sensor", "test", "washer", suggested_object_id="washing_machine_power").entity_id
    hass.states.async_set(entity, "0", {"friendly_name": "Washing machine power", "device_class": "power",
                                       "unit_of_measurement": "W"})
    rt.options["appliances"] = [entity]
    async_expose_entity(hass, "conversation", entity, False)
    with patch.object(BackedUpAgent, "_worth_retrying", return_value=False), patch.object(
            rt.reliability, "from_records", wraps=rt.reliability.from_records) as receipt:
        said, _, _ = await turn(question, "", context=Context(user_id=hass_admin_user.id))
    receipt.assert_not_called()
    assert not calls
    if "washing machine" in question:
        assert "authorised appliance" in said
    else:
        assert "straight from the house" not in said


async def test_real_assist_guest_visitor_fallback_does_not_mark_evidence(hass, assist, hass_admin_user):
    turn, _, calls, _, _, rt = assist
    _offline(rt)
    _visit(rt)
    rt.speech.guest_mode = True
    with patch.object(BackedUpAgent, "_worth_retrying", return_value=False), patch.object(
            rt.reliability, "from_records", wraps=rt.reliability.from_records) as receipt:
        said, _, _ = await turn("Did anyone come round today?", "", context=Context(user_id=hass_admin_user.id))
    receipt.assert_not_called()
    assert "courier" not in said and not calls


async def test_real_assist_private_visitor_lookup_never_attaches_a_reliability_record(hass, assist, hass_admin_user):
    turn, _, calls, _, _, rt = assist
    _offline(rt)
    _visit(rt)
    with patch.object(rt.profiles, "for_device", return_value={"private": True}), patch.object(
            BackedUpAgent, "_worth_retrying", return_value=False), patch.object(
            rt.reliability, "from_records", wraps=rt.reliability.from_records) as receipt:
        said, _, _ = await turn("Did anyone come round today?", "", context=Context(user_id=hass_admin_user.id))
    receipt.assert_not_called()
    assert rt.reliability.summary()["turns"] == 0 and not calls
    assert "courier" not in said


@pytest.mark.parametrize("scenario", ["verified", "disconnected_after_finish", "replaced", "paused", "disconnected"])
async def test_real_assist_local_verified_appliance_finish_receipt(hass, assist, hass_admin_user, freezer, scenario):
    turn, _, calls, _, _, rt = assist
    _offline(rt)
    entity = entity_registry.async_get(hass).async_get_or_create(
        "sensor", "test", "washer", suggested_object_id="washing_machine_power").entity_id
    attrs = {"friendly_name": "Washing machine power", "device_class": "power", "unit_of_measurement": "W"}
    rt.options["appliances"] = [entity]
    async_expose_entity(hass, "conversation", entity, True)
    hass.states.async_set(entity, "0", attrs)
    hass.states.async_set(entity, "150", attrs)
    freezer.tick(timedelta(minutes=5))
    if scenario in ("verified", "disconnected_after_finish", "replaced"):
        hass.states.async_set(entity, "0", attrs)
        freezer.tick(timedelta(seconds=31))
        rt.appliances._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert rt.appliances.voice_evidence(entity).get("last_finished_at")
        if scenario == "disconnected_after_finish":
            hass.states.async_set(entity, "unavailable", attrs)
        elif scenario == "replaced":
            entity_registry.async_get(hass).async_update_entity(entity, new_unique_id="replacement")
    else:
        hass.states.async_set(entity, "pause" if scenario == "paused" else "unavailable", attrs)
    await hass.async_block_till_done()
    verified = scenario in ("verified", "disconnected_after_finish")
    assert bool(rt.appliances.voice_evidence(entity).get("last_finished_at")) is verified
    question = "When did the washing machine last finish?"
    with patch.object(BackedUpAgent, "_worth_retrying", return_value=False), patch.object(
            rt.reliability, "from_records", wraps=rt.reliability.from_records) as receipt:
        said, _, _ = await turn(question, "", context=Context(user_id=hass_admin_user.id))
    assert "straight from the house" in said and not calls
    if verified:
        assert "washing machine last finished" in said
        receipt.assert_called_once()
        assert rt.reliability.summary()["counts"] == []
    else:
        assert "I don't have a verified recorded finish time" in said
        receipt.assert_not_called()
        assert rt.reliability.summary()["clean_turns"] == 0


async def test_private_offline_permitted_security_status_still_works(hass, assist, hass_admin_user):
    turn, _, calls, _, _, rt = assist
    _offline(rt)
    hass.states.async_set("binary_sensor.back_door", "on", {"device_class": "door", "friendly_name": "Back door"})
    async_expose_entity(hass, "conversation", "binary_sensor.back_door", True)
    with patch.object(rt.profiles, "for_device", return_value={"private": True}), patch.object(
            BackedUpAgent, "_worth_retrying", return_value=False), patch.object(
            rt.reliability, "from_records", wraps=rt.reliability.from_records) as receipt:
        said, _, _ = await turn("Is the house locked up?", "", context=Context(user_id=hass_admin_user.id))
    assert "Back door is open" in said and not calls
    receipt.assert_not_called()
    assert rt.reliability.summary()["turns"] == 0
