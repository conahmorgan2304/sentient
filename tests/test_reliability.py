"""Where the voice went wrong: each voice turn checked with plain rules, for the Mind page."""

import pytest
from homeassistant.core import Context, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.reliability import classify

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen"}


def _kinds(*args, **kw) -> list[str]:
    return [p["kind"] for p in classify(*args, **kw)]


def test_a_wrong_argument_put_right_on_a_retry_is_still_noted() -> None:
    """14 Nov: "Watch" failed with wrong arguments, then worked."""
    tools = [{"tool_name": "sentient_watch", "tool_result": {"error": "wrong arguments: not a valid option"}},
             {"tool_name": "sentient_watch", "tool_result": {"ok": True}}]
    found = classify("watch the rabbit pen for an hour", "I'll keep an eye on the rabbit pen.", tools, frozenset({"sentient_watch"}))
    assert [p["kind"] for p in found] == ["tool_failed"] and "put right on a retry" in found[0]["detail"]


def test_offering_to_feed_the_rabbits_is_noted() -> None:
    """14 Nov: it offered to feed the rabbits."""
    assert _kinds("are the rabbits ok?", "They look settled. Would you like me to feed the rabbits?",
                  [{"tool_name": "sentient_look", "tool_result": {"answer": "two rabbits"}}]) == ["offered_impossible"]
    assert _kinds("is the heating on?", "It is. Would you like me to turn it up?",
                  [{"tool_name": "GetLiveContext", "tool_result": {}}]) == []


def test_couldnt_answer_and_answering_the_past_without_looking() -> None:
    """14 Nov: "has anyone been to the rabbits?" — "no one" without looking at the camera history."""
    assert _kinds("has anyone been to the rabbits?", "No one has been to the rabbits today.", []) == ["no_evidence"]
    assert _kinds("has anyone been to the rabbits?", "I couldn't find any visits on the garden camera.",
                  [{"tool_name": "sentient_camera_activity", "tool_result": {"visits": []}}]) == ["unanswered"]
    assert _kinds("has anyone been to the rabbits?", "Yes, someone was there at 16:10.",
                  [{"tool_name": "sentient_camera_activity", "tool_result": {"visits": [1]}}]) == []
    assert _kinds("what's the weather like?", "Cold and clear.", []) == []  # now, not the past


def test_saying_its_done_when_nothing_was() -> None:
    assert _kinds("turn off the landing light", "Done, I've turned off the landing light.", []) == ["claimed_done"]
    done = [{"tool_name": "HassTurnOff", "tool_result": {"data": {"success": [{"name": "Landing light"}], "failed": []}}}]
    assert _kinds("turn off the landing light", "Done, I've turned off the landing light.", done) == []
    half = [{"tool_name": "HassTurnOff", "tool_result": {"data": {"success": [{"name": "Hall"}], "failed": [{"name": "Landing"}]}}}]
    assert _kinds("turn off the hall and landing", "I've turned them off.", half) == ["action_failed"]


def test_current_reminders_are_not_treated_as_a_history_question() -> None:
    assert _kinds("What reminders have I got?", "You have no reminders set.", []) == []
    assert _kinds("What reminders did I have yesterday?", "There were no reminders yesterday.", []) == ["no_evidence"]


@pytest.mark.parametrize(("question", "tool", "result"), [
    ("What reminders and watches do you have now?", "sentient_watches", {"watches": []}),
    ("What watches and reminders do you have running right now? Give me each one's timing.",
     "sentient_watches", {"watches": []}),
    ("Do I have any recipes saved? What's in the recipes folder?", "sentient_recipe", {"recipes": []}),
])
def test_current_records_do_not_need_historical_evidence(question, tool, result):
    assert _kinds(question, "Here is the current list.", [{"tool_name": tool, "tool_result": result}]) == []


def test_current_record_exceptions_preserve_historical_checks():
    assert _kinds("What watches and reminders did you have yesterday?", "None.", []) == ["no_evidence"]
    assert _kinds("What recipes did I have saved yesterday?", "None.", []) == ["no_evidence"]


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data={**OPTIONS, **extra}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_voice_turns_are_checked_and_shown_on_the_mind_page(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    rt = entry.runtime_data
    conv = rt.conversations
    conv.attach("c1", None)
    conv._chat("c1", "content_added", {"content": {"role": "user", "content": "has the parcel come?"}})
    conv._chat("c1", "content_added", {"content": {"role": "assistant", "content": "Yes, it came this morning."}})
    conv._chat("c1", "content_added", {"content": {"role": "user", "content": "turn on the kitchen light"}})
    conv._chat("c1", "content_added", {"content": {"role": "tool_result", "tool_name": "HassTurnOn", "tool_result": {
        "data": {"success": [{"name": "Kitchen light"}], "failed": []}}}})
    conv._chat("c1", "content_added", {"content": {"role": "assistant", "content": "I've turned it on."}})
    # a background AI job that doesn't use Sentient isn't counted
    conv._chat("bg", "content_added", {"content": {"role": "user", "content": "did anything happen?"}})
    conv._chat("bg", "content_added", {"content": {"role": "assistant", "content": "Done."}})
    summary = rt.reliability.summary()
    assert summary["turns"] == 2 and summary["clean_turns"] == 1
    assert summary["recent"][0]["asked"] == "has the parcel come?"
    assert summary["recent"][0]["problems"][0]["kind"] == "no_evidence"
    mind = next(s for s in hass.states.async_all("sensor") if "reliability" in s.attributes)
    assert mind.attributes["reliability"]["enabled"] is True


@pytest.mark.parametrize("in_created", [True, False])
async def test_the_first_thing_said_is_counted_once_on_every_home_assistant(hass: HomeAssistant, in_created: bool) -> None:
    """23 Dec, live: 196 speaker runs in a week, 3 turns in the voice log. Home Assistant 2026.12 puts a new
    conversation's first message in "created"; before that it came by itself in "content_added"."""
    entry = await _setup(hass)
    rt = entry.runtime_data
    conv = rt.conversations
    system = {"role": "system", "content": "You are a voice assistant."}
    asked = {"role": "user", "content": "has the parcel come?"}
    conv._chat("c1", "created", {"chat_log": {"conversation_id": "c1",
                                              "content": [system, asked] if in_created else [system]}})
    if not in_created:
        conv._chat("c1", "content_added", {"content": asked})
    conv.attach("c1", None)
    conv._chat("c1", "content_added", {"content": {"role": "assistant", "content": "Yes, it came this morning."}})
    assert [(t["who"], t["text"]) for t in conv._open["c1"]["turns"]] == [
        ("them", "has the parcel come?"), ("me", "Yes, it came this morning.")]
    summary = rt.reliability.summary()
    assert summary["turns"] == 1 and summary["recent"][0]["asked"] == "has the parcel come?"


async def test_the_first_thing_the_self_test_asks_is_not_counted(hass: HomeAssistant) -> None:
    from custom_components.sentient.selftest import ACTIVE

    entry = await _setup(hass)
    rt = entry.runtime_data
    conv = rt.conversations
    conv.testing = "running"
    token = ACTIVE.set(True)
    try:
        conv._chat("t1", "created", {"chat_log": {"content": [{"role": "user", "content": "did anyone come?"}]}})
        conv.attach("t1", None)
        conv._chat("t1", "content_added", {"content": {"role": "assistant", "content": "Nobody came."}})
    finally:
        ACTIVE.reset(token)
    assert "t1" not in conv._open and rt.reliability.summary()["turns"] == 0


async def test_a_real_new_chat_is_logged_from_its_first_message(hass: HomeAssistant) -> None:
    """Through Home Assistant's own chat log, so a change to its events in any version tested shows up here."""
    from homeassistant.components import conversation
    from homeassistant.components.conversation.chat_log import async_get_chat_log
    from homeassistant.helpers.chat_session import async_get_chat_session

    entry = await _setup(hass)
    rt = entry.runtime_data
    conv = rt.conversations

    def heard(text: str, cid: str) -> conversation.ConversationInput:
        return conversation.ConversationInput(
            text=text, context=Context(), conversation_id=cid, device_id=None, satellite_id=None, language="en",
            agent_id="conversation.test")

    asked = ["has the parcel come?", "did anyone call?"]
    with async_get_chat_session(hass) as session:
        cid = session.conversation_id
    for text in asked:  # a new chat, then a follow-up in it
        with async_get_chat_session(hass, cid) as session, async_get_chat_log(hass, session, heard(text, cid)) as log:
            conv.attach(cid, None)
            log.async_add_assistant_content_without_tools(
                conversation.AssistantContent(agent_id="conversation.test", content="Yes, this morning."))
    assert [t["text"] for t in conv._open[cid]["turns"] if t["who"] == "them"] == asked
    assert rt.reliability.summary()["turns"] == 2


def test_a_script_that_reports_success_did_something() -> None:
    """15 Nov: "Show camera on Echo Show" ran and put the doorbell up, but it was logged as "said it was done, but
    nothing was done" — a script's {"success": true} wasn't counted as an action."""
    from custom_components.sentient.reliability import classify

    shown = {"tool_name": "jarvis_show_camera_on_echo_show", "tool_result": {"success": True, "result": None}}
    assert classify("the doorbell camera", "I've put the doorbell feed up on the screen.", [shown]) == []
    failed = {"tool_name": "jarvis_show_camera_on_echo_show", "tool_result": {"success": False, "message": "no"}}
    kinds = [p["kind"] for p in classify("the doorbell camera", "I've put it on the screen.", [failed])]
    assert "claimed_done" in kinds and "tool_failed" in kinds


async def test_a_relayed_answer_is_counted_once_keeping_the_tools(hass: HomeAssistant) -> None:
    """15 Nov: Sentient Voice Recognition passes the request to this agent, then relays the answer in its own
    conversation — every voice request was counted twice, the relayed copy with no tools."""
    entry = await _setup(hass)
    rt = entry.runtime_data
    conv = rt.conversations
    for cid, tools in (("inner", True), ("outer", False)):
        conv.attach(cid, None)
        conv._chat(cid, "content_added", {"content": {"role": "user", "content": "The doorbell camera."}})
        if tools:
            conv._chat(cid, "content_added", {"content": {"role": "tool_result", "tool_name": "jarvis_show_camera",
                                                          "tool_result": {"success": True}}})
        conv._chat(cid, "content_added", {"content": {"role": "assistant",
                                                      "content": "I've put the doorbell feed up on the screen."}})
    summary = rt.reliability.summary()
    assert summary["turns"] == 1 and summary["recent"] == []
    # the other way round: the relayed copy first, then the real one — the real one's tools are what's judged
    conv.attach("outer2", None)
    conv._chat("outer2", "content_added", {"content": {"role": "user", "content": "did anyone come?"}})
    conv._chat("outer2", "content_added", {"content": {"role": "assistant", "content": "Nobody came."}})
    assert rt.reliability.summary()["recent"][0]["problems"][0]["kind"] == "no_evidence"
    conv.attach("inner2", None)
    conv._chat("inner2", "content_added", {"content": {"role": "user", "content": "did anyone come?"}})
    conv._chat("inner2", "content_added", {"content": {"role": "tool_result", "tool_name": "sentient_visitors",
                                                       "tool_result": {"visitors": []}}})
    conv._chat("inner2", "content_added", {"content": {"role": "assistant", "content": "Nobody came."}})
    summary = rt.reliability.summary()
    assert summary["turns"] == 2 and summary["recent"] == []


async def test_the_voice_is_told_to_look_things_up_not_reuse_answers(hass: HomeAssistant) -> None:
    from custom_components.sentient.security_voice import CameraActivityTool

    assert "when did you last see the rabbits" in CameraActivityTool.description
    assert "not from an earlier answer" in CameraActivityTool.description


def test_action_tool_without_completion_evidence_is_not_a_success() -> None:
    pending = {"tool_name": "sentient_watch", "tool_result": {"status": "pending"}}
    assert "unverified" in _kinds(
        "watch the garden", "Done, I'm watching.", [pending],
        actions=frozenset({"sentient_watch"}),
    )
    no_targets = {"tool_name": "HassTurnOn", "tool_result": {"data": {"success": [], "failed": []}}}
    assert "claimed_done" in _kinds("turn on the light", "Done.", [no_targets])


def test_unrelated_tool_does_not_count_as_historical_evidence() -> None:
    unrelated = {"tool_name": "HassGetState", "tool_result": {"state": "on"}}
    assert "no_evidence" in _kinds(
        "when was the gate last opened?", "It was opened earlier.", [unrelated])
    supported = {"tool_name": "sentient_history", "tool_result": {"changes": []}}
    assert "no_evidence" not in _kinds(
        "when was the gate last opened?", "No history found.", [supported])


async def test_independent_identical_turns_are_not_deduplicated(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    rt = entry.runtime_data
    for cid in ("separate1", "separate2"):
        rt.conversations.attach(cid, None)
        rt.conversations._chat(cid, "content_added", {"content": {"role": "user", "content": "is the light on?"}})
        rt.conversations._chat(cid, "content_added", {"content": {"role": "assistant", "content": "Yes."}})
    assert rt.reliability.summary()["turns"] == 2


async def test_unified_evidence_is_optional_and_preserves_source_gaps(hass: HomeAssistant, hass_admin_user) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    from custom_components.sentient.llm_api import SentientAPI, UnifiedEvidenceTool
    from homeassistant.core import Context
    from homeassistant.helpers import llm

    entry = await _setup(hass)
    rt = entry.runtime_data
    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id), language="en",
                         assistant="conversation", device_id=None)
    api = await SentientAPI(hass).async_get_api_instance(ctx)
    assert "sentient_evidence" not in {t.name for t in api.tools}
    rt.options["unified_evidence"] = True
    api = await SentientAPI(hass).async_get_api_instance(ctx)
    assert "sentient_evidence" in {t.name for t in api.tools}

    tool = UnifiedEvidenceTool()
    with patch("custom_components.sentient.llm_api.TimelineTool.async_call",
               new_callable=AsyncMock, return_value={"events": [{"what": "door opened"}]}) as timeline, \
         patch("custom_components.sentient.security_voice.CameraActivityTool.async_call",
               new_callable=AsyncMock, return_value={"error": "not exposed"}) as camera, \
         patch.object(rt.brain, "on", return_value=False):
        got = await tool.async_call(
            hass, SimpleNamespace(tool_args={"camera": "garden", "hours": 2}), ctx)
    data = got.data if hasattr(got, "data") else got
    assert data["sources"]["timeline"]["available"] is True
    assert data["sources"]["ledger"]["available"] is False
    assert data["sources"]["camera_activity"]["available"] is False
    assert "not exposed" in data["sources"]["camera_activity"]["reason"]
    timeline.assert_awaited_once()
    camera.assert_awaited_once()


async def test_unified_evidence_queries_a_named_diagnostic_with_the_actual_recorder_window(hass: HomeAssistant, hass_admin_user) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.helpers import llm
    from homeassistant.setup import async_setup_component
    from homeassistant.util import dt as dt_util

    from custom_components.sentient.llm_api import UnifiedEvidenceTool

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.options["unified_evidence"] = True
    diagnostic = "sensor.pump_signal_strength"
    token = "sensor.pump_access_token"
    hass.states.async_set(diagnostic, "-64", {"friendly_name": "Pump signal strength"})
    hass.states.async_set(token, "fixture", {"friendly_name": "Pump access token"})
    async_expose_entity(hass, "conversation", diagnostic, False)
    async_expose_entity(hass, "conversation", token, False)

    async def run(job):
        return job()

    recorder = SimpleNamespace(async_add_executor_job=run)
    tool = UnifiedEvidenceTool()
    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id), language="en", assistant="conversation", device_id=None)
    with patch("custom_components.sentient.llm_api.TimelineTool.async_call", new_callable=AsyncMock, return_value={}), \
            patch.object(rt.brain, "on", return_value=False), \
            patch("homeassistant.components.recorder.get_instance", return_value=recorder), \
            patch("homeassistant.components.recorder.history.get_significant_states",
                  return_value={diagnostic: [hass.states.get(diagnostic)]}) as query:
        got = await tool.async_call(hass, llm.ToolInput(tool.name, {"what": diagnostic, "hours": 48}), ctx)
        data = getattr(got, "data", got)["sources"]["recorder"]
        assert data["available"] and data["hours"] == 24
        assert (dt_util.utcnow() - dt_util.parse_datetime(data["since"])).total_seconds() == pytest.approx(86400, abs=3)
        assert data["entities"][diagnostic][0]["state"] == "-64"
        assert query.call_args.args[3] == [diagnostic]
        assert query.call_args.kwargs == {
            "significant_changes_only": False, "no_attributes": True, "include_start_time_state": False,
        }
        refused = await tool.async_call(hass, llm.ToolInput(tool.name, {"what": token, "hours": 12}), ctx)
        assert not getattr(refused, "data", refused)["sources"]["recorder"]["available"]
        query.assert_called_once()


async def test_identical_turns_on_different_devices_remain_distinct(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    log = entry.runtime_data.reliability
    for cid, device, has_tools in (("first", "satellite.one", True),
                                   ("second", "satellite.two", False)):
        log.asked(cid, "did anyone visit?")
        if has_tools:
            log.tool(cid, {"tool_name": "sentient_visitors", "tool_result": {"visitors": []}})
        log.answered(cid, "No one visited.", room="Livingroom", device_id=device)
    assert log.summary()["turns"] == 2


def test_failed_historical_lookup_does_not_count_as_evidence() -> None:
    failed = {"tool_name": "sentient_history", "tool_result": {"error": "ledger unavailable"}}
    assert "no_evidence" in _kinds("when did the door open?", "It was at 2 am.", [failed])


def test_unified_evidence_all_sources_unavailable_is_not_a_successful_lookup() -> None:
    empty = {"tool_name": "sentient_evidence",
             "tool_result": {"sources": {"timeline": {"available": False},
                                         "ledger": {"available": False}}}}
    good = {"tool_name": "sentient_evidence",
            "tool_result": {"sources": {"timeline": {"available": True, "data": {"events": []}}}}}
    assert "no_evidence" in _kinds("what happened overnight?", "Nothing happened.", [empty])
    assert "no_evidence" not in _kinds("what happened overnight?", "No events recorded.", [good])


def test_existing_why_tool_counts_as_historical_evidence() -> None:
    tool = {"tool_name": "sentient_why", "tool_result": {"investigation": {"findings": []}}}
    assert "no_evidence" not in _kinds(
        "why did the hall light go off?", "I found no recorded reason.", [tool])


def test_sentient_actions_that_worked_are_not_voice_problems() -> None:
    """16 Nov: 1.11.11 logged every reminder, watch or announcement that worked as "reported completion without a
    recognised success result"."""
    from custom_components.sentient.conversations import SENTIENT_ACTIONS

    actions = frozenset(SENTIENT_ACTIONS)
    reminder = {"tool_name": "sentient_remind", "tool_result": {"reminder": {"what": "Bins", "when": "19:00"}}}
    assert _kinds("remind me at seven to put the bins out", "Done, I'll remind you at seven.", [reminder],
                  actions=actions) == []
    spoken = {"tool_name": "sentient_announce", "tool_result": {"spoken": True, "speakers": ["Kitchen"]}}
    assert _kinds("tell the kitchen tea's ready", "Done, I've told the kitchen.", [spoken], actions=actions) == []
    # an action that failed, then "done", is still a false claim — not merely unverified
    failed = {"tool_name": "sentient_remind", "tool_result": {"error": "That time has passed"}}
    kinds = _kinds("remind me at seven", "Done.", [failed], actions=actions)
    assert "claimed_done" in kinds and "unverified" not in kinds
    # and one that says it hasn't happened yet is still unverified
    waiting = {"tool_name": "sentient_watch", "tool_result": {"status": "queued"}}
    assert "unverified" in _kinds("watch the gate", "Done, I'm watching it.", [waiting], actions=actions)


def _tool(name, result=None):
    return {"tool_name": name, "tool_result": result if result is not None else {"ok": True}}


def test_questions_about_the_conversation_need_no_lookup() -> None:
    # 20 and 21 Nov live: logged as "answered about the past without looking"
    assert classify("What did you say?", "I asked which room the pencils are in.", []) == []
    assert classify("Was you not watching the gate camera originally?",
                    "I wasn't watching it with an alert set up until you asked.", [_tool("sentient_session")]) == []
    # a question about the house still needs looking up, even phrased to the voice
    assert [p["kind"] for p in classify("Have you seen anyone at the gate today?", "No one.", [])] == ["no_evidence"]


def test_a_saved_picture_counts_as_looking() -> None:
    # 21 Nov 18:36: "What did the person look like at 6:14?" looked at a camera snapshot
    assert classify("What did the person look like at 6:14?", "A white hooded top.",
                    [_tool("sentient_what_happened")]) == []
    assert classify("What did the person look like earlier?", "A white hooded top.",
                    [_tool("recall_snapshot")]) == []


async def test_kept_notes_are_judged_again_with_todays_rules(hass: HomeAssistant) -> None:
    from custom_components.sentient.reliability import Reliability

    rel = Reliability(hass, "test", {})
    now = "2026-11-21T18:40:00+00:00"
    rel.records = [
        {"time": now, "asked": "Was you not watching the gate camera originally?", "tools": ["sentient_session"],
         "problems": [{"kind": "no_evidence", "detail": "no relevant historical tool was used"}]},
        {"time": now, "asked": "Can you watch for cars?", "tools": ["sentient_watch"],
         "problems": [{"kind": "tool_failed", "detail": "sentient_watch: wrong arguments"}]},
        {"time": now, "asked": "What did the person look like at 6:14?", "tools": ["jarvis_recall_snapshot"],
         "problems": [{"kind": "no_evidence", "detail": "x"}, {"kind": "tool_failed", "detail": "y"}]},
        {"time": now, "asked": "Has anyone been to the shed today?", "tools": [],
         "problems": [{"kind": "no_evidence", "detail": "no relevant historical tool was used"}]},
    ]
    assert rel.rejudge() == 1
    assert [r["asked"] for r in rel.records] == ["Can you watch for cars?", "What did the person look like at 6:14?",
                                                 "Has anyone been to the shed today?"]
    # A stored tool name doesn't establish that the historical lookup worked.
    assert [p["kind"] for p in rel.records[1]["problems"]] == ["no_evidence", "tool_failed"]



@pytest.mark.parametrize("tool", [
    {"tool_name": "sentient_history", "tool_result": {"error": "recorder unavailable"}},
    {"tool_name": "recall_snapshot", "tool_result": {"response_type": "error", "data": {"snapshot": "unavailable"}}},
])
async def test_restart_never_converts_failed_history_tool_name_into_evidence(hass, tool):
    from custom_components.sentient.reliability import Reliability

    before = Reliability(hass, "failed_history_restart", {})
    await before.async_start()
    ask = "When was the front door last opened?"
    before.asked("failed", ask)
    before.tool("failed", tool)
    before.answered("failed", "It was at two yesterday.")
    before.asked("valid", ask)
    before.tool("valid", {"tool_name": "sentient_history", "tool_result": {"changes": []}})
    before.answered("valid", "There were no recorded changes.")
    summary = before.summary()
    assert summary["turns"] == 2 and summary["clean_turns"] == 1
    assert {row["kind"]: row["count"] for row in summary["counts"]} == {"no_evidence": 1, "tool_failed": 1}
    await before._store.async_save(before._saved())
    after = Reliability(hass, "failed_history_restart", {})
    await after.async_start()
    assert after.summary() == summary  # real startup rejudge and retained Mind counts
    assert after.rejudge() == 0


async def test_restart_does_not_rejudge_a_question_whose_historical_clause_was_truncated(hass):
    from custom_components.sentient.reliability import Reliability

    before = Reliability(hass, "truncated_history_restart", {})
    question = "I would appreciate a careful description of the house and the devices, " + "please " * 12 + "Did anyone come yesterday?"
    before.asked("long", question)
    before.answered("long", "Nobody came yesterday.")
    assert before.records[0]["asked"].endswith("…")
    assert before.records[0]["problems"][0]["kind"] == "no_evidence"
    summary = before.summary()
    await before._store.async_save(before._saved())
    after = Reliability(hass, "truncated_history_restart", {})
    await after.async_start()
    assert after.summary() == summary
    assert after.rejudge() == 0



def test_displaying_a_camera_feed_is_not_offering_physical_work() -> None:
    camera = {"tool_name": "ask_camera", "tool_result": {"answer": "The path is quiet."}}
    assert _kinds("Check the back.", "It's quiet. Shall I put the garden feed up on the screen?", [camera]) == []
    assert _kinds("Check the back.", "I can remind you to feed the rabbits.", [camera]) == []
    assert _kinds("Check the back.", "I can't feed the rabbits.", [camera]) == []
    assert _kinds("Check the back.", "Shall I quickly feed the rabbits?", [camera]) == ["offered_impossible"]


def test_a_recent_camera_observation_can_report_nobody_in_view() -> None:
    asked = "What can you see at the back at the moment?"
    said = "It's quiet right now, and I can't see anyone about."
    success = {"tool_name": "frigate_query", "result": {"data": {"count": 0}, "error": False}}
    assert _kinds(asked, said, [success]) == []
    assert _kinds(asked, said, []) == ["unanswered"]
    failed = {"tool_name": "frigate_query", "result": {"data": {"reason": "timeout"}, "error": True}}
    assert _kinds(asked, said, [failed]) == ["tool_failed", "unanswered"]
    assert _kinds(asked, "I can't see anyone because the camera is offline.", [success]) == ["unanswered"]
    assert _kinds(asked, said + " I can't check the other camera.", [success]) == ["unanswered"]
    assert _kinds("Have you seen anyone today?", "I can't see anyone about.", [success]) == ["unanswered"]


async def test_voice_rate_survives_trimming_details_and_separate_grading(hass, monkeypatch):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient import reliability

    monkeypatch.setattr(reliability, "KEEP_MAX", 2)
    rel = reliability.Reliability(hass, "rate", {})
    for cid in ("first", "second", "third"):
        rel.asked(cid, "Did anyone visit?")
        rel.answered(cid, "They did.")
    rel.asked("fourth", "What time is it?")
    rel.answered("fourth", "It's three.")
    assert len(rel.records) == 2
    assert rel.summary()["clean_rate"] == 0.25

    rel.add_graded(time=dt_util.utcnow().isoformat(), room=None, asked="Is the light on?",
                   said="It's on.", detail="The light was off.")
    assert rel.summary()["clean_turns"] == 1
    assert rel.summary()["clean_rate"] == 0.25

    await rel._store.async_save(rel._saved())
    restored = reliability.Reliability(hass, "rate", {})
    await restored.async_start()
    assert restored.summary()["clean_rate"] == 0.25

    assert rel.add_graded(time=rel.turns[-1], room=None, asked="What time is it?",
                          said="It's three.", detail="A later check found an error.")
    assert rel.summary()["clean_rate"] == 0
    assert not rel.add_graded(time=rel.turns[-1], room=None, asked="What time is it?",
                              said="It's three.", detail="A later check found an error.")
    assert rel.summary()["turns"] == 4


def test_corrected_schedule_arguments_do_not_verify_a_saved_action():
    tools = [{"tool_name": "sentient_alarm", "tool_result": {"error": "Unknown device"}},
             {"tool_name": "sentient_alarm", "tool_result": {"read_back": "Switch off the test lamp at 9pm"}}]
    found = classify("Switch off the test lamp at 9pm", "Done.", tools, frozenset({"sentient_alarm"}))
    assert {item["kind"] for item in found} == {"tool_failed", "unverified"}
    assert "put right on a retry" in found[0]["detail"]  # arguments fixed, no schedule saved


@pytest.mark.parametrize("pending", [{"read_back": "Switch off the lamp?"}, {"alarms": []}])
def test_alarm_list_or_proposal_in_ha_tool_result_cannot_verify_a_save(pending):
    row = {"tool_name": "sentient_alarm", "result": {"data": pending, "error": False}}
    assert _kinds("Schedule the test lamp", "Done.", [row], frozenset({"sentient_alarm"})) == ["unverified"]
    row["result"]["data"] = {"set": "Evening", "id": "test"}
    assert not _kinds("Schedule the test lamp", "Done.", [row], frozenset({"sentient_alarm"}))


def test_an_unnamed_or_enclosing_failure_is_still_a_failed_action():
    from custom_components.sentient.reliability import _tool_outcome

    for payload in ({"success": False, "data": {"success": [{"name": "Lamp"}]}},
                    {"data": {"failed": [{"entity_id": "light.lamp"}]}}):
        _, error, done = _tool_outcome({"tool_name": "HassTurnOn", "tool_result": payload})
        assert error and not done


async def test_an_answer_from_the_houses_own_records_is_not_called_a_guess(hass: HomeAssistant) -> None:
    """28 Dec, live: "Who was at the gate yesterday?" was answered from the camera record and logged as not looking."""
    entry = await _setup(hass)
    log = entry.runtime_data.reliability
    asked, said = "Who was at the gate yesterday?", "The camera saw a person at 19:34 yesterday."
    log.asked("local", asked)
    log.from_records("local")
    log.answered("local", said, "Hallway")
    assert log.records == [] and len(log.turns) == 1
    # a voice add-on relaying that answer in its own conversation is the same request, not a second one that guessed
    log.asked("relay", asked)
    log.answered("relay", said, "Hallway")
    assert log.records == [] and len(log.turns) == 1
    # an AI answering the same thing without looking is still noted
    log.asked("ai", asked)
    log.answered("ai", "Nobody came to the gate yesterday.", "Hallway")
    assert [p["kind"] for p in log.records[0]["problems"]] == ["no_evidence"]
    # and it only covers where the answer came from, not what the answer says
    log.asked("local2", "Did you turn the lamp off earlier?")
    log.from_records("local2")
    log.answered("local2", "I couldn't find any record of that.", "Hallway")
    assert log.records[0]["problems"][0]["kind"] == "unanswered"


def test_a_change_with_its_own_receipt_is_not_a_false_claim() -> None:
    """27 Dec, on the house: "Done, I've removed that automation" was logged as nothing done, though it had been."""
    from custom_components.sentient.conversations import SENTIENT_ACTIONS

    actions = frozenset(SENTIENT_ACTIONS)
    said = "Done, I've removed that automation."
    for tool, result in (
        ("sentient_ideas", {"changed": True, "put_back": "New automation: Test"}),
        ("sentient_create_automation", {"saved": True, "id": "1"}),
        ("sentient_edit_automation", {"saved": True, "id": "1"}),
        ("sentient_make_rule", {"removed": "Test"}),
        ("sentient_settings", {"done": True, "on": False}),
        ("sentient_plan", {"said": "Done.", "done": ["Lamp off"]}),
        ("sentient_house_goal", {"stopped": "Warm by seven"}),
    ):
        assert classify("Remove it", said, [_tool(tool, result)], actions) == [], tool
    # read back, turned down, listed or failed: nothing was changed, so "done" is still a false claim
    for tool, result in (
        ("sentient_ideas", {"read_back": "Put back: New automation"}), ("sentient_ideas", {"changed": False}),
        ("sentient_ideas", {"ideas": []}), ("sentient_ideas", {"error": "There's no such idea waiting"}),
        ("sentient_create_automation", {"read_back": "At nine"}), ("sentient_make_rule", {"read_back": "At nine"}),
        ("sentient_settings", {"settings": []}), ("sentient_plan", {"said": "It didn't work", "done": []}),
        ("sentient_house_goal", {"goals": []}),
    ):
        assert "claimed_done" in [p["kind"] for p in classify("Remove it", said, [_tool(tool, result)], actions)], (tool, result)


def test_asking_to_hear_it_again_is_not_a_question_it_could_not_answer() -> None:
    """28 Dec, on the house: a half-heard sentence was asked again and tried as a new skill overnight."""
    said = "I couldn't quite catch that, and I'm not able to open doors anyway. Could you say that again?"
    assert classify("Someone open the back, get it as an unusual account so.", said, []) == []
    # it heard perfectly well and has no answer, or looked and found nothing: still counted
    assert _kinds("What did the washer cost?", "I couldn't find that. Could you say it again?", []) == ["unanswered"]
    assert "unanswered" in _kinds("What did the washer cost?", said, [_tool("sentient_energy")])


def test_present_greeting_is_not_a_historical_claim():
    from custom_components.sentient.reliability import needs_evidence

    assert not needs_evidence("How are we today?")
    assert needs_evidence("How are we today? Who was at the gate?")
    assert needs_evidence("How many people came to the gate today?")


async def test_unified_evidence_uses_the_requested_window_and_includes_unsaid_observations(hass, hass_admin_user):
    from unittest.mock import AsyncMock, patch
    from homeassistant.core import Context
    from homeassistant.helpers import llm
    from custom_components.sentient.llm_api import UnifiedEvidenceTool, TimelineTool, RootCauseTool

    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.options["unified_evidence"] = True
    rt.timeline.add("held", "An alert was held.", "quiet hours")
    rt.timeline.add("noticed", "An observation was not announced.")
    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id),
                         language="en", assistant="conversation", device_id=None)
    with patch.object(rt.brain, "on", return_value=True), \
            patch.object(rt.brain, "async_root_cause", new_callable=AsyncMock, return_value={"device":"fixture"}) as cause, \
            patch("custom_components.sentient.llm_api.HistoryTool.async_call", new_callable=AsyncMock, return_value={}):
        got = await UnifiedEvidenceTool().async_call(
            hass, llm.ToolInput("sentient_evidence", {"what":"fixture", "hours":0.25, "explain":True}), ctx)
    data = got["sources"]
    assert data["timeline"]["data"]["hours"] == 0.25
    assert {row["kind"] for row in data["timeline"]["data"]["events"]} >= {"held","noticed"}
    start, end = cause.call_args.kwargs["bounds"]
    assert end - start == 900
    assert data["root_cause"]["available"]


async def test_unified_evidence_does_not_return_opaque_timeline_to_restricted_account(hass, hass_admin_user):
    from unittest.mock import AsyncMock, patch
    from homeassistant.core import Context
    from homeassistant.helpers import llm
    from custom_components.sentient.llm_api import UnifiedEvidenceTool, TimelineTool

    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.options["unified_evidence"] = True
    rt.timeline.add("said", "Synthetic private household details.")
    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id),
                         language="en", assistant="conversation", device_id=None)
    with patch.object(type(hass_admin_user.permissions), "access_all_entities", return_value=False), \
            patch.object(rt.brain, "on", return_value=True), \
            patch("custom_components.sentient.llm_api.HistoryTool.async_call",
                  new_callable=AsyncMock, return_value={"changes":[]}) as ledger:
        timeline = await TimelineTool().async_call(hass, llm.ToolInput("sentient_timeline", {}), ctx)
        combined = await UnifiedEvidenceTool().async_call(hass, llm.ToolInput("sentient_evidence", {}), ctx)
    assert "error" in timeline and "events" not in timeline
    assert not combined["sources"]["timeline"]["available"]
    assert combined["sources"]["ledger"]["available"]
    ledger.assert_awaited_once()
    assert "Synthetic private household details" not in str(combined)


async def test_unified_evidence_rechecks_recorder_visibility_after_camera_read(hass, hass_admin_user):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.helpers import llm
    from homeassistant.setup import async_setup_component
    from custom_components.sentient.llm_api import UnifiedEvidenceTool

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.options["unified_evidence"] = True
    entity = "sensor.pump_signal_strength"
    hass.states.async_set(entity, "-64", {"friendly_name": "Pump signal strength"})
    async_expose_entity(hass, "conversation", entity, False)

    async def run(job):
        return job()

    async def camera_read(*args, **kwargs):
        hass.states.async_set(entity, "fixture-secret", {"friendly_name": "Pump access token"})
        return {"events": []}

    ctx = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id),
                         language="en", assistant="conversation", device_id=None)
    with patch("custom_components.sentient.llm_api.TimelineTool.async_call", new_callable=AsyncMock, return_value={}), \
            patch.object(rt.brain, "on", return_value=False), \
            patch("homeassistant.components.recorder.get_instance",
                  return_value=SimpleNamespace(async_add_executor_job=run)), \
            patch("homeassistant.components.recorder.history.get_significant_states",
                  return_value={entity: [hass.states.get(entity)]}), \
            patch("custom_components.sentient.security_voice.CameraActivityTool.async_call", side_effect=camera_read):
        got = await UnifiedEvidenceTool().async_call(
            hass, llm.ToolInput("sentient_evidence", {"what": entity, "camera": "fixture", "hours": 1}), ctx)
    assert got["sources"]["camera_activity"]["available"]
    assert not got["sources"]["recorder"]["available"]
    assert "-64" not in str(got)
    assert "fixture-secret" not in str(got)


def test_an_answer_from_the_house_that_says_what_it_could_not_see_is_still_an_answer():
    """31 Dec: "Are any lights on upstairs?" was logged as "Couldn't answer" for saying it couldn't see every device."""
    said = "None of the lights I can verify upstairs report on. I can't verify all devices in that scope."
    assert not classify("Are any lights on upstairs?", said, [], from_records=True)
    # a model saying the same with nothing looked up, or records with nothing to give, is still not an answer
    assert [p["kind"] for p in classify("Are any lights on upstairs?", said, [])] == ["unanswered"]
    assert [p["kind"] for p in classify("Who rang?", "I couldn't find any record of that.", [], from_records=True)] == ["unanswered"]
