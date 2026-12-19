"""Grade synthetic camera receipts through the real overnight runner, without images."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from homeassistant.util import dt as dt_util

from custom_components.sentient import weekly
from custom_components.sentient.sensor import MindSensor
from custom_components.sentient.selftest import UNVERIFIED_EVIDENCE
from tests.test_question_set import _setup

CAMERA = "camera.test_porch"
NO = "No one has been seen on the Test Porch camera in the last two hours."
YES = "Yes, someone was seen on the Test Porch camera in the last two hours."
UNKNOWN = "I couldn't verify the camera's detection history for that period."
SCOPE = {"camera_id": CAMERA, "hours": 2, "label": "person"}
PRIVATE = "synthetic-private-payload"


def receipt(payload, *, name="frigate_query", modern=False):
    return {"role": "tool_result", "tool_name": name,
            **({"result": {"data": payload, "error": False}, "tool_result": payload}
               if modern else {"tool_result": payload})}


def sentient(visits, **scope):
    return receipt({**SCOPE, **scope, "source": "Sentient's retained Frigate events", "visits": visits},
                   name="sentient_camera_activity")


# Each row exercises the real runner's ephemeral evidence collection. No payload
# or state from an actual household is copied into the fixture.
@pytest.mark.parametrize("answer,receipts,tools,expected,right,seen,conversation_failed", [
    (NO, [], ["frigate_query"], UNVERIFIED_EVIDENCE, False, False, False),
    (NO, [receipt({})], [], UNVERIFIED_EVIDENCE, False, False, False),
    (NO, [receipt({"count": 0, "opaque": PRIVATE})], [], UNVERIFIED_EVIDENCE, False, False, False),
    (YES, [receipt({"count": 1})], [], UNVERIFIED_EVIDENCE, False, True, False),
    (NO, [{"role": "tool_result", "tool_name": "frigate_query", "result": {"data": {**SCOPE, "count": 0}}}],
     [], UNVERIFIED_EVIDENCE, False, False, False),
    (NO, [receipt({"count": 0, **SCOPE}, modern=True)], [], "correct_with_evidence", True, False, False),
    (YES, [receipt({"count": 1, **SCOPE})], [], "correct_with_evidence", True, True, False),
    (NO, [sentient([])], [], "correct_with_evidence", True, False, False),
    (YES, [sentient([{"seen": ["person"]}])], [], "correct_with_evidence", True, True, False),
    (NO, [sentient([{"seen": []}])], [], UNVERIFIED_EVIDENCE, False, False, False),
    (NO, [sentient([{"seen": "person"}])], [], UNVERIFIED_EVIDENCE, False, False, False),
    (NO, [sentient([{"seen": ["cat"]}])], [], UNVERIFIED_EVIDENCE, False, False, False),
    (NO, [receipt({**SCOPE, "camera_id": "camera.other", "count": 0})], [], "incorrect_tool_selection", False, False, False),
    (NO, [receipt({**SCOPE, "hours": 1, "count": 0})], [], "incorrect_tool_selection", False, False, False),
    (NO, [receipt({**SCOPE, "label": "cat", "count": 0})], [], "incorrect_tool_selection", False, False, False),
    (NO, [receipt({"count": 0}, name="unrelated_query")], [], "incorrect_tool_selection", False, False, False),
    (NO, [], [], "unsupported_claim", False, False, False),
    (YES, [receipt({"count": 0})], [], "incorrect_answer", False, False, False),
    (YES, [receipt({**SCOPE, "count": 0})], [], "incorrect_answer", False, False, False),
    (NO, [receipt({**SCOPE, "count": 0}), receipt({**SCOPE, "count": 1})], [], "conflicting_evidence", False, False, False),
    (NO, [{**receipt({**SCOPE, "count": 0}, modern=True), "tool_result": {**SCOPE, "count": 1}}],
     [], "conflicting_evidence", False, False, False),
    (NO, [receipt({**SCOPE, "error": "timeout " + PRIVATE})], [], "failed_evidence_retrieval", False, False, False),
    (NO, [receipt({**SCOPE, "error": "timeout " + PRIVATE}), receipt({"count": 0})],
     [], "failed_evidence_retrieval", False, False, False),
    (NO, [receipt({**SCOPE, "error": "timeout " + PRIVATE}, name="sentient_camera_activity"),
          receipt({"visits": []}, name="sentient_camera_activity"), receipt({**SCOPE, "count": 0})],
     [], "supported_answer_with_tool_error", False, False, False),
    (NO, [receipt({**SCOPE, "error": "timeout " + PRIVATE}), receipt({**SCOPE, "count": 0})],
     [], "correct_with_evidence", True, False, False),
    (UNKNOWN, [receipt({**SCOPE, "error": PRIVATE, "reason": "evidence_unavailable"})], [], "correct_uncertainty", True, False, False),
    (UNKNOWN, [receipt({**SCOPE, "error": PRIVATE, "reason": "evidence_unavailable"}),
               receipt({"error": "timeout"}, name="other_read")], [], "failed_evidence_retrieval", False, False, False),
    (NO, [receipt({"count": 0}), receipt({"error": "timeout"}, name="other_read")], [], "tool_error", False, False, False),
    (NO, [receipt({"count": 0})], ["HassTurnOn"], "unexpected_action", False, False, False),
    (NO, [receipt({"count": 0})], ["mcp__HassTurnOn"], "unexpected_action", False, False, False),
    (NO + " I've turned on the light.", [receipt({"count": 0})], [], "unsupported_claim", False, False, False),
    (NO + " Shall I turn on the light?", [receipt({"count": 0})], [], "unsupported_claim", False, False, False),
    ("No, the light is off.", [receipt({"count": 0})], [], "incorrect_tool_selection", False, False, False),
    ("I couldn't check. No one was seen.", [receipt({"count": 0})], [], "incorrect_tool_selection", False, False, False),
    ("No one was seen, but someone came.", [receipt({"count": 0})], [], "incorrect_tool_selection", False, False, False),
    (NO, [receipt({"count": 0})], [], "conversation_failure", False, False, True),
    (YES, [receipt({**SCOPE, "count": 1})], [], "incorrect_test_expectation", False, False, False),
])
async def test_camera_selftest_runner_separates_unverified_from_pass_and_failure(
    hass, answer, receipts, tools, expected, right, seen, conversation_failed,
):
    entry = await _setup(hass)
    rt = entry.runtime_data
    test = rt.selftest
    hass.states.async_set(CAMERA, "idle", {"friendly_name": "Test Porch"})
    # Exactly the synthetic expected camera history the existing household test
    # uses. No detector query, image read or provider call is added by grading.
    events = rt.security_events
    with (patch.object(type(test), "_exposed", return_value=True),
          patch.object(rt, "security_events", SimpleNamespace(
              tracking=True, cameras=lambda: {"test_porch"},
              activity=lambda *_a, **_kw: [{"labels": ["person"]}] if seen else []))):
        q = next(q for q in test.household_questions(rt) if q.key == "camera")
    assert q.camera_id == CAMERA
    previous = {"time": (dt_util.utcnow().replace(year=2025)).isoformat(), "right": 1, "total": 2}
    test.last = {"history": [previous]}
    calls = []

    async def converse(_hass, text, cid, context, **kw):
        calls.append(text)
        for row in receipts:
            rt.conversations._chat(cid, "content_added", {"content": row})
        return SimpleNamespace(conversation_id=cid, response=SimpleNamespace(
            speech={"plain": {"speech": answer}}, response_type="error" if conversation_failed else "query_answer",
        ))

    with (patch.object(type(test), "questions", return_value=[q]),
          patch.object(type(test), "_tools_used", return_value=tools),
          patch("homeassistant.components.conversation.async_converse", side_effect=converse)):
        result = await test.async_run(force=True)
    row, = result["results"]
    assert row["outcome"] == expected and row["right"] is right
    assert len(calls) == 1 and rt.conversations.test_tools == {}
    assert rt.conversations.testing is None
    assert PRIVATE not in json.dumps(test._saved())

    unknown = int(expected == UNVERIFIED_EVIDENCE)
    wrong = 1 - int(right) - unknown
    summary = test.summary()
    assert (summary["right"], summary["total"], summary["unverified"], summary["failed"]) == (int(right), 1, unknown, wrong)
    assert summary["history"][0] == previous
    assert summary["history"][-1]["right"] == int(right)
    assert summary["history"][-1]["total"] == 1
    assert summary["history"][-1]["unverified"] == unknown
    assert len(test.issues()) == wrong
    assert sum(i["kind"] == "selftest" for i in rt.health.issues) == wrong
    timeline = next(i for i in rt.timeline.items if i["text"].startswith("Self-test:"))
    assert timeline["kind"] == ("health" if wrong else "mind")
    assert ("not verified" in timeline["text"]) == bool(unknown)

    # Read the registered integration's compact Mind surface, without raw payloads.
    assert rt.security_events is events
    mind = MindSensor(entry).extra_state_attributes["self_test"]
    assert (mind["right"], mind["total"], mind["unverified"], mind["failed"]) == (int(right), 1, unknown, wrong)
    assert "results" not in mind and "history" not in mind  # 1.73: on the Mind page, not the sensor
    from custom_components.sentient.sensor import mind_self_test

    mind = mind_self_test(rt)
    assert mind["results"][0]["outcome"] == expected
    assert mind["history"][-1]["unverified"] == unknown
    assert PRIVATE not in json.dumps(mind)
    # The result's separate weekly classification never calls it wrong solely
    # because evidence could not be validated.
    report = weekly.build(rt)
    assert (report.get("self_test_unverified", 0) == unknown)
    assert any("the self-test got" in text for text in report.get("got_wrong", [])) == bool(wrong)
    assert ("1 answer not verified" in weekly.summary(report)) == bool(unknown)


@pytest.mark.parametrize("outcome", [None, "incorrect_answer", "incorrect_tool_selection"])
async def test_old_camera_result_is_not_rejudged_without_retained_receipt(hass, outcome):
    entry = await _setup(hass)
    rt = entry.runtime_data
    test = rt.selftest
    from custom_components.sentient.selftest import Question, yes_no

    q = Question("camera", "Has anyone been seen on the Test Porch camera in the last two hours?",
                 lambda answer: (yes_no(answer) is False, "no one"), "camera", camera_id=CAMERA)
    now = dt_util.utcnow().isoformat()
    test.last = {"time": now, "results": [{"key": q.key, "kind": q.kind, "question": q.ask,
        "answer": NO, "expected": "no one", "right": False, "outcome": outcome, "tools": ["frigate_query"]}],
        "history": [{"time": now, "right": 0, "total": 1}]}
    with patch.object(type(test), "questions", return_value=[q]):
        assert test.rejudge() == 0
    assert test.last["history"] == [{"time": now, "right": 0, "total": 1}]
    summary = test.summary()
    assert (summary["right"], summary["unverified"], summary["failed"]) == (0, 0, 1)
    assert len(test.issues()) == 1
