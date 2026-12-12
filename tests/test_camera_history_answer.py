"""Historical camera speech must not get ahead of the tool evidence."""
from unittest.mock import patch

import pytest
from homeassistant.helpers import llm

from custom_components.sentient.security_voice import CameraActivityTool, HISTORY_UNVERIFIED, checked_history_reply
from tests.test_guarded_command_reply import assist  # noqa: F401

QUESTION = "Was anyone seen on the garden camera this morning?"
CAMERA = "camera.garden"
SCOPE = {"camera_id": CAMERA, "hours": 2, "label": "person"}
EMPTY = {**SCOPE, "camera": "Garden camera", "source": "Frigate event history", "visits": []}
FAILURE = {**SCOPE, "error": "The source was unavailable", "reason": "evidence_unavailable"}


@pytest.mark.parametrize(("payload", "answer", "expected"), [
    (None, "Nobody was seen.", HISTORY_UNVERIFIED),
    (FAILURE, "Nobody was seen.", HISTORY_UNVERIFIED),
    (EMPTY, "Someone in a red coat was seen.",
     "According to Sentient's camera history, there are no matching person detections on Garden camera in the last 2 hours."),
    ({**EMPTY, "visits": [{"seen": ["person"]}]}, "Nobody was seen.",
     "According to Sentient's camera history, a person was detected on Garden camera in the last 2 hours."),
    ({**EMPTY, "visits": [{"seen": "person"}]}, "Nobody was seen.", HISTORY_UNVERIFIED),
])
def test_checked_reply_speaks_only_from_a_validated_receipt(payload, answer, expected):
    results = [] if payload is None else [{"tool_name": "sentient_camera_activity", "tool_result": payload}]
    assert checked_history_reply(answer, results, required=True) == expected


@pytest.mark.parametrize("lookup", [True, False])
async def test_short_camera_followup_cannot_speak_unverified_detections(assist, lookup):
    turn, provider, actions, _, _, rt = assist
    rt.security_events.options["security_event_evidence"] = True
    _, listen, cid = await turn(QUESTION, "Which camera should I check?")
    assert listen
    replies = ([llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})],
               "Nobody was seen in the garden.") if lookup else ("Nobody was seen in the garden.",)
    with patch.object(CameraActivityTool, "async_call", return_value=FAILURE) as called:
        reply, _, _ = await turn("Yes, check for me please", *replies, cid=cid)
        assert called.await_count == int(lookup)
    assert HISTORY_UNVERIFIED in reply
    assert "Nobody was seen" not in reply
    assert provider.await_count == len(replies)
    assert not actions


@pytest.mark.parametrize("camera,hours", [("camera.side", 2), (CAMERA, 3)])
async def test_history_with_wrong_camera_or_time_is_not_spoken(assist, camera, hours):
    turn, _, actions, _, expose, rt = assist
    rt.security_events.options["security_event_evidence"] = True
    expose(CAMERA, "Garden camera")
    expose("camera.side", "Side camera")
    tools = [llm.ToolInput("sentient_camera_activity", {"camera": camera, "hours": hours, "label": "person"})]
    payload = {**EMPTY, "camera_id": camera, "hours": hours, "visits": [{"seen": ["person"]}]}
    with patch.object(CameraActivityTool, "async_call", return_value=payload) as called:
        reply, _, _ = await turn("Was anyone seen on the garden camera in the last 2 hours?",
                                 tools, "Yes, somebody was seen.")
    called.assert_awaited_once()
    assert HISTORY_UNVERIFIED in reply
    assert "somebody was seen" not in reply
    assert not actions
