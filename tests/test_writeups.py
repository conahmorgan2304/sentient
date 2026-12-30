"""Faults it can't put right, written up with evidence and a suggested change (writeups.py)."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest

from custom_components.sentient import writeups
from custom_components.sentient.selftest import SelfTest
from custom_components.sentient.writeups import as_text, check_fix, faults, plain_question, source_of
from tests.test_phase3 import _setup

ANSWER = {"cause": "The tool returned nothing for that name.", "where": "llm_api.py", "fix": "def f():\n    return 1",
          "test": "Ask again.", "sure": "high"}


def _row(asked, said="I don't know.", kind="unanswered", detail="used sentient_house_check", tools=("sentient_house_check",), ago=1):
    return {"time": (dt_util.utcnow() - timedelta(hours=ago)).isoformat(), "room": "Lounge", "asked": asked, "said": said,
            "tools": list(tools), "problems": [{"kind": kind, "detail": detail}]}


def test_the_same_fault_is_one_fault():
    rows = [_row("turn the blanket off", kind="tool_failed", detail="sentient_alarm: I couldn't find switch.blanket", ago=n) for n in (1, 2)]
    rows += [_row("turn the lamp off", kind="tool_failed", detail="sentient_alarm: I couldn't find light.lamp", ago=3)]
    rows += [_row("what's the time", kind="second_look", detail="caught first", ago=4)]
    found = faults(rows)
    assert len(found) == 1 and len(found[0]["turns"]) == 3 and found[0]["tool"] == "sentient_alarm"
    assert faults([_row("what is on?")]) == []  # once isn't a pattern
    assert len(faults([_row("mark that off", kind="claimed_done")])) == 1  # but one false "done" is enough
    retried = [_row("x", kind="tool_failed", detail="show_camera: TemplateError (put right on a retry)", ago=n) for n in range(3)]
    assert faults(retried) == [] and len(faults([*retried, {**retried[0], "time": _row("x", ago=9)["time"]}])) == 1


@pytest.mark.parametrize("asked, safe", [
    ("What's the most used device in this house?", True), ("Did anyone come to the door last night?", True),
    ("Can you show me the last person at the door?", False), ("Turn the lamp off", False), ("What if you turn the lamp off", False),
    ("Is it", False)])
def test_only_a_plain_question_is_asked_again(asked, safe):
    assert plain_question(asked) is safe


def test_the_code_behind_a_tool_and_what_is_wrong_with_a_fix():
    name, source = source_of("sentient_correction")
    assert name == "llm_api.py" and source.startswith("class ") and "sentient_correction" in source
    assert source_of("no_such_tool") is None
    assert check_fix("made_up.py", "x = 1") == "there's no made_up.py in Sentient"
    assert check_fix("llm_api.py", "    if x:\n        return 1") is None  # a piece from inside a function
    assert "isn't valid" in check_fix("llm_api.py", "if x then return")
    assert check_fix("script.show_camera", "sequence: []") is None


async def _house(hass, rows, **options):
    entry = await _setup(hass, voice_agent="conversation.test", **options)
    rt = entry.runtime_data
    rt.reliability.records = rows
    return rt


async def test_written_up_once_with_its_evidence(hass: HomeAssistant):
    rt = await _house(hass, [_row("mark that off", "All done.", "claimed_done", "no action in this turn succeeded", ["sentient_lists"])])
    with patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})) as ai:
        assert await rt.writeups.async_look() is not None
        assert await rt.writeups.async_look() is None  # written up already
    assert ai.await_count == 1
    asked = ai.await_args.args[1]["instructions"]
    assert "mark that off" not in asked and "All done." not in asked and "Code, " in asked and 'name = "sentient_lists"' in asked
    text = rt.writeups.listing()[0]["text"]
    assert "All done." in text and "It hasn't been tried" in text and "(high confidence)" in text
    assert any("Wrote up" in i["text"] for i in rt.timeline.items)


async def test_a_question_answered_properly_now_is_let_go(hass: HomeAssistant):
    rt = await _house(hass, [_row("What is the most used device?", ago=n) for n in (1, 2)])
    with patch.object(SelfTest, "async_again", AsyncMock(return_value={"said": "The hall light, 40 times.", "why": None})), \
            patch("custom_components.sentient.ai.async_generate", AsyncMock()) as ai:
        assert await rt.writeups.async_look() is None
    ai.assert_not_awaited()
    assert rt.writeups.items == [] and [s["how"] for s in rt.writeups.settled.values()] == ["answered"]
    # it goes wrong again later: written up after all
    rt.reliability.records = [_row("What is the most used device?", ago=-n) for n in (1, 2)] + rt.reliability.records
    with patch.object(SelfTest, "async_again", AsyncMock(return_value={"said": "I don't know.", "why": "couldn't answer"})), \
            patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})):
        assert await rt.writeups.async_look() is not None
    assert "Still wrong: couldn't answer" in as_text(rt.writeups.items[0])


async def test_asking_again_uses_the_self_test_and_keeps_nothing(hass: HomeAssistant):
    rt = await _house(hass, [])
    before = dict(rt.selftest.last)

    async def converse(*_args, **_kwargs):
        from types import SimpleNamespace

        assert rt.conversations.testing.startswith("What is on?")
        return SimpleNamespace(conversation_id=None, response=SimpleNamespace(
            speech={"plain": {"speech": "I don't know."}}, response_type="action_done"))

    with patch("homeassistant.components.conversation.async_converse", side_effect=converse):
        found = await rt.selftest.async_again("What is on?")
    assert found["said"] == "I don't know." and found["why"] == "couldn't answer"
    assert rt.selftest.last == before and rt.conversations.testing is None


async def test_dismissed_stays_gone_until_a_new_version_gets_it_wrong(hass: HomeAssistant):
    rt = await _house(hass, [_row("mark that off", kind="claimed_done")])
    with patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})):
        fault = await rt.writeups.async_look()
        assert rt.writeups.dismiss(fault) and not rt.writeups.dismiss(fault)
        rt.reliability.records.insert(0, _row("mark that off", kind="claimed_done", ago=-1))
        assert await rt.writeups.async_look() is None
        with patch.object(writeups.WriteUps, "_version", return_value="99.0.0"):
            assert await rt.writeups.async_look() == fault


async def test_a_doubtful_fix_says_so_and_a_failed_ai_writes_nothing(hass: HomeAssistant):
    rt = await _house(hass, [_row("mark that off", kind="claimed_done")])
    with patch("custom_components.sentient.ai.async_generate", AsyncMock(side_effect=RuntimeError("busy"))):
        assert await rt.writeups.async_look() is None and rt.writeups.items == []
    with patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": {**ANSWER, "where": "magic.py"}})):
        await rt.writeups.async_look()
    assert rt.writeups.items[0]["sure"] == "low" and "there's no magic.py" in rt.writeups.listing()[0]["text"]


@pytest.mark.parametrize("how", ["off", "log_off", "guests"])
async def test_not_when_off_or_with_guests(hass: HomeAssistant, how):
    rt = await _house(hass, [_row("mark that off", kind="claimed_done")])
    rt.writeups.items = [{"id": "x", "made": dt_util.utcnow().isoformat()}]
    if how == "off":
        rt.writeups.options = {**rt.writeups.options, "write_ups": False}
        rt.writeups.configure()
        assert rt.writeups.items == []
    elif how == "log_off":
        rt.reliability.options = {**rt.reliability.options, "reliability_log": False}
    else:
        rt.speech.guest_mode = True
    with patch("custom_components.sentient.ai.async_generate", AsyncMock()) as ai:
        assert await rt.writeups.async_look() is None
    ai.assert_not_awaited()


async def test_the_page_lists_and_dismisses(hass: HomeAssistant, hass_ws_client):
    rt = await _house(hass, [_row("mark that off", kind="claimed_done")])
    with patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})):
        await rt.writeups.async_look()
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/writeups"})
    items = (await ws.receive_json())["result"]["items"]
    assert items[0]["times"] == 1 and items[0]["sure"] == "high"
    await ws.send_json({"id": 2, "type": "sentient/writeups/dismiss", "item": items[0]["id"]})
    assert (await ws.receive_json())["success"] and rt.writeups.items == []


async def test_write_up_does_not_send_script_or_raw_turn_to_ai_task(hass: HomeAssistant):
    from types import SimpleNamespace

    rt = await _house(hass, [_row("mark synthetic-private off", "synthetic-reply", "claimed_done",
                                  "synthetic-error", ["my_script"])])
    hass.data["script"] = SimpleNamespace(get_entity=lambda _: SimpleNamespace(raw_config={"token": "synthetic-key"}))
    with patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})) as ai:
        assert await rt.writeups.async_look()
    assert "synthetic-" not in str(ai.await_args.args[1])
    assert "synthetic-private" in rt.writeups.listing()[0]["text"]


async def test_a_sensitive_question_is_not_retried_or_sent_as_fault_evidence(hass):
    rt = await _house(hass, [_row("What is my access code for synthetic-example?", ago=n) for n in (1, 2)])
    with patch.object(SelfTest, "async_again", AsyncMock(return_value=None)) as retry, \
            patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})) as ai:
        assert await rt.writeups.async_look()
    retry.assert_not_awaited()
    assert "synthetic-example" not in str(ai.await_args.args[1])


async def test_disabling_background_thinking_during_retry_prevents_ai_task(hass):
    rt = await _house(hass, [_row("What is on?", ago=n) for n in (1, 2)])

    async def pause(*args, **kwargs):
        rt.writeups.options = {**rt.writeups.options, "background_thinker": False}
        return {"said": "I don't know.", "why": "couldn't answer"}

    with patch.object(SelfTest, "async_again", side_effect=pause) as retry, \
            patch("custom_components.sentient.ai.async_generate", AsyncMock()) as ai:
        assert await rt.writeups.async_look() is None
    retry.assert_awaited_once()
    ai.assert_not_awaited()
    assert not rt.writeups.items

async def test_real_fault_trial_checks_exact_source_without_serving_candidate(hass):
    import asyncio
    from tests.test_background_trial import finish

    rt = await _house(hass, [_row("mark private item off", kind="claimed_done", tools=["sentient_lists"])],
                      ai_task_entity="ai_task.main", ai_routing_enabled=True,
                      ai_routing_alternative="ai_task.local", ai_routing_alternative_cost=0,
                      ai_routing_background_trial=True)
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    start, release = asyncio.Event(), asyncio.Event()

    async def service(data):
        if data["entity_id"] == "ai_task.local":
            start.set()
            await release.wait()
            return {"data": {**ANSWER, "where":"reliability.py"}}
        return {"data": ANSWER}

    with patch.object(rt.ai, "_async_service", AsyncMock(side_effect=service)):
        assert await rt.writeups.async_look()
        await asyncio.wait_for(start.wait(), 2)
        assert rt.writeups.items[0]["where"] == "llm_api.py"
        release.set()
        await finish(rt.ai)
    row = next(row for row in rt.ai.background_trial.report()["readiness"] if row["job"] == "write up a fault")
    assert row["checks"] == row["primary_passed"] == 1
    assert row["candidate_passed"] == 0 and row["reason"] == "guard_failed"
    assert not row["eligible_to_serve"]



def _checked_question(question, *, key="light", right=True, outcome="correct", expected="on", answer="Yes, it is on."):
    return {"key": key, "kind": "everyday", "question": question, "right": right, "outcome": outcome,
            "expected": expected, "answer": answer, "tool_errors": {}}


@pytest.mark.parametrize("advance", [timedelta(hours=1), timedelta(hours=7, minutes=30), timedelta(hours=16)])
async def test_repair_lab_compares_only_retained_faults_and_independently_graded_tests(hass, hass_ws_client, freezer, advance):
    question = "Is the porch light on?"
    rt = await _house(hass, [_row(question, ago=n) for n in (1, 2)], learn_skills=False, reflection=False)
    # This test runs the write-up explicitly. Advancing the clock must not
    # launch the independently scheduled thinker (which learns skills and
    # writes up faults via the same AI function) while checking a passive read.
    rt.thinker.async_stop()
    rt.writeups.record_selftest([_checked_question(question, right=False, outcome="incorrect_answer")],
                                 (dt_util.utcnow() - timedelta(hours=1)).isoformat())
    with patch.object(SelfTest, "async_again", AsyncMock(return_value=None)), \
            patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})):
        assert await rt.writeups.async_look()
    before = rt.writeups.listing()[0]["repair_lab"]
    assert before["faults_before"] == 2
    assert before["selftest_before"]["failed"] == 1 and before["selftest_after"] is None
    assert before["recurrences_observed"] == 0 and before["repair_applied"] is None
    ws = await hass_ws_client(hass)
    freezer.tick(advance)
    rt.reliability.records.insert(0, _row(question, ago=0))
    rt.writeups.record_selftest([_checked_question(question),
                                 _checked_question("Is another light on?"),
                                 _checked_question(question, key="asked often")], dt_util.utcnow().isoformat())
    with patch("custom_components.sentient.ai.async_generate", AsyncMock()) as ai, \
            patch.object(SelfTest, "async_again", AsyncMock()) as retry:
        await ws.send_json({"id": 1, "type": "sentient/writeups"})
        item = (await ws.receive_json())["result"]["items"][0]
    ai.assert_not_awaited()
    retry.assert_not_awaited()
    lab = item["repair_lab"]
    assert lab["recurrences_observed"] == 1
    assert lab["selftest_before"]["failed"] == 1
    # Contradictory duplicate grades are conservative; "asked often" is not an independently graded pass.
    assert lab["selftest_after"]["unverified"] == 1 and lab["selftest_after"]["passed"] == 0
    assert lab["repair_applied"] is None and "does not mean the fault is fixed" in item["text"]
    rt.writeups.record_selftest([_checked_question(question)], dt_util.utcnow().isoformat())
    assert rt.writeups.listing()[0]["repair_lab"]["selftest_after"]["passed"] == 1
    assert "repair was applied or caused a change" in rt.writeups.listing()[0]["text"]


async def test_repair_lab_unknown_evidence_and_legacy_drafts_never_count_as_success(hass, freezer):
    from custom_components.sentient.repair_lab import snapshot

    q = "Is the porch light on?"
    for row in (
        _checked_question(q, outcome="correct_uncertainty"),
        _checked_question(q, expected="opening state unavailable"),
        _checked_question(q, key="asked often"),
        _checked_question(q, answer="I don't know."),
    ):
        assert snapshot([row], dt_util.utcnow().isoformat(), "2.17.0")["checks"][0]["status"] == "unverified"
    rt = await _house(hass, [_row(q, ago=n) for n in (1, 2)])
    with patch.object(SelfTest, "async_again", AsyncMock(return_value=None)), \
            patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})):
        assert await rt.writeups.async_look()
    rt.writeups.items[0].pop("repair_baseline")
    freezer.tick(timedelta(hours=1))
    rt.writeups.record_selftest([_checked_question(q)], dt_util.utcnow().isoformat())
    assert rt.writeups.listing()[0]["repair_lab"]["selftest_after"] is None
    rt.writeups.clear()
    assert not rt.writeups.last_test and not rt.writeups.items


async def test_repair_lab_is_private_in_guest_mode_and_stops_when_disabled(hass, hass_ws_client):
    question = "Is the porch light on?"
    rt = await _house(hass, [_row(question, ago=n) for n in (1, 2)])
    with patch.object(SelfTest, "async_again", AsyncMock(return_value=None)), \
            patch("custom_components.sentient.ai.async_generate", AsyncMock(return_value={"data": ANSWER})):
        assert await rt.writeups.async_look()
    item = rt.writeups.items[0]["id"]
    rt.speech.guest_mode = True
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/writeups"})
    assert (await ws.receive_json())["result"]["items"] == []
    await ws.send_json({"id": 2, "type": "sentient/writeups/dismiss", "item": item})
    assert not (await ws.receive_json())["success"] and rt.writeups.items
    rt.writeups.record_selftest([_checked_question(question)], dt_util.utcnow().isoformat())
    assert not rt.writeups.last_test
    rt.speech.guest_mode = False
    rt.writeups.options = {**rt.writeups.options, "write_ups": False}
    rt.writeups.configure()
    rt.writeups.record_selftest([_checked_question(question)], dt_util.utcnow().isoformat())
    assert not rt.writeups.last_test and not rt.writeups.items



async def test_versioned_selftest_evidence_survives_restart_and_reports_only_matched_grades(hass, hass_storage, freezer):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    from custom_components.sentient.const import DOMAIN
    from custom_components.sentient.sensor import mind_learning

    rt = await _house(hass, [], learn_skills=False, reflection=False)
    rt.thinker.async_stop()
    old = [_checked_question(f"Synthetic fixture question {n}?", right=n < 4,
                             outcome="correct" if n < 4 else "incorrect_answer") for n in range(8)]
    new = [_checked_question(f"Synthetic fixture question {n}?", right=n < 6,
                             outcome="correct" if n < 6 else "incorrect_answer") for n in range(8)]
    old.append(_checked_question("Shared unverified fixture?"))
    new.append(_checked_question("Shared unverified fixture?", expected="unavailable"))
    old.append(_checked_question("Only in old release?"))
    new.append(_checked_question("Only in new release?"))
    with patch.object(writeups.WriteUps, "_version", return_value="2.43.6"):
        rt.writeups.record_selftest(old, (dt_util.utcnow() - timedelta(hours=1)).isoformat())
    assert not mind_learning(rt)["learning_effectiveness"]["before_after_comparison"]["measured"]
    with patch.object(writeups.WriteUps, "_version", return_value="2.43.7"):
        rt.writeups.record_selftest(new, dt_util.utcnow().isoformat())
    result = mind_learning(rt)["learning_effectiveness"]["before_after_comparison"]
    assert result["measured"] and result["before"] == .5 and result["after"] == .75
    assert result["difference"] == .25 and result["causal_improvement"] is None
    assert result["matched_questions"] == 9 and result["comparable_pairs"] == 8 and result["unverified_pairs"] == 1
    assert result["improved_pairs"] == 2 and result["regressed_pairs"] == 0
    freezer.tick(timedelta(seconds=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}.writeups"]["data"]
    assert "Synthetic fixture" not in str(saved) and len(saved["test_history"]) == 2
    restored = writeups.WriteUps(hass, entry.entry_id, rt.options, lambda: rt)
    await restored.async_load()
    rt.writeups = restored
    assert mind_learning(rt)["learning_effectiveness"]["before_after_comparison"] == result
    restored.clear()
    assert not restored.test_history and not mind_learning(rt)["learning_effectiveness"]["before_after_comparison"]["measured"]


def test_selftest_comparison_rejects_tiny_duplicate_stale_or_unverified_samples():
    from datetime import datetime, timezone
    from custom_components.sentient.learning_effectiveness import compare_selftests, retain_selftests
    from custom_components.sentient.repair_lab import snapshot

    now = datetime.now(timezone.utc)
    old = snapshot([_checked_question("Repeat?")] * 32, (now - timedelta(days=1)).isoformat(), "2.43.6")
    new = snapshot([_checked_question("Repeat?")] * 32, now.isoformat(), "2.43.7")
    result = compare_selftests([old, new], now=now)
    assert not result["measured"] and result["comparable_pairs"] == 1
    stale = dict(old, time=(now - timedelta(days=31)).isoformat())
    assert len(retain_selftests([stale, new], now=now)) == 1
    assert not compare_selftests([old, dict(new, version=old["version"])], now=now)["measured"]
    unordered = dict(new, time=old["time"])
    assert not compare_selftests([old, unordered], now=now)["measured"]
