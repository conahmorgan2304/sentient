"""A recorded clip, a system check and a request for a question aren't interchangeable."""
from unittest.mock import patch

from homeassistant.core import Context
from homeassistant.helpers import llm

from custom_components.sentient.llm_api import HouseCheckTool
from custom_components.sentient.security_voice import CameraActivityTool, HISTORY_UNVERIFIED
from tests.test_guarded_command_reply import assist  # noqa: F401


async def test_recorded_person_is_not_a_live_camera_card(assist, hass_admin_user):
    turn, _, actions, _, expose, rt = assist
    cam = "camera.front_door"
    expose(cam, "Front Door")
    rt.security_events.options["security_event_evidence"] = True
    request = "Can you show me the last person that was at the front door?"
    claim = "I've put the front door camera on your screen."
    said, listen, _ = await turn(request, claim, context=Context(user_id=hass_admin_user.id))
    assert "recorded clip was shown" in said and "put the" not in said
    assert HISTORY_UNVERIFIED in said
    assert not listen and not actions

    read = llm.ToolInput("sentient_camera_activity", {"camera": cam, "hours": 6, "label": "person"})
    receipt = {"camera_id": cam, "camera": "Front Door", "hours": 6, "label": "person",
               "source": "Frigate event history", "visits": [{"seen": ["person"], "from": "20:30"}]}
    with patch.object(CameraActivityTool, "async_call", return_value=receipt) as camera:
        said, listen, _ = await turn(request, [read], claim, context=Context(user_id=hass_admin_user.id))
    camera.assert_awaited_once()
    assert "saw a person" in said and "The latest was" in said
    assert "recorded clip was shown" in said and "put the" not in said
    assert not listen and not actions


async def test_unchecked_health_reply_asks_real_followup(assist):
    turn, _, actions, _, _, _ = assist
    request = "How was everything? Are you running fire? Asked me a question."
    said, listen, _ = await turn(request, "Everything's running fine here, with no issues on any of the systems.")
    assert said == "I haven't verified the system status. What was the best part of your day?"
    assert listen and not actions


async def test_checked_health_keeps_bounded_answer_and_actual_question(assist):
    turn, _, actions, _, _, _ = assist
    detail = {"security": {"summary": "Nothing is flagged"}, "house": "awake"}
    answer = "No issues were reported by the house check. How was your Sunday?"
    with patch.object(HouseCheckTool, "async_call", return_value=detail) as check:
        said, listen, _ = await turn("Are all the systems running? Ask me a question.",
                                     [llm.ToolInput("sentient_house_check", {})], answer)
    check.assert_awaited_once()
    assert said == answer
    assert listen and not actions


async def test_social_greeting_does_not_become_system_diagnostic(assist):
    turn, _, actions, _, _, _ = assist
    said, _, _ = await turn("How are you doing?", "I'm doing fine.")
    assert said == "I'm doing fine."
    assert not actions


async def test_mixed_health_receipt_does_not_back_an_all_clear(assist):
    turn, _, actions, _, _, _ = assist
    detail = {"security": {}, "house": "awake", "problems": ["A device is offline"]}
    with patch.object(HouseCheckTool, "async_call", return_value=detail):
        said, _, _ = await turn("Are all the systems running?",
                                [llm.ToolInput("sentient_house_check", {})], "All systems are fine.")
    assert "All systems are fine" not in said
    assert not actions


async def test_fixed_status_and_question_follow_selected_language_without_extra_ai(assist):
    turn, model, actions, _, _, _ = assist
    said, listen, _ = await turn(
        "Are all the systems running? Ask me a question.",
        "All systems are fine.", language="pl-PL",
    )
    assert said == "Nie udało mi się potwierdzić stanu systemu. Co było dziś dla Ciebie najlepsze?"
    assert listen and not actions
    model.assert_awaited_once()
