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
     "The Garden camera saw no people in the last 2 hours."),
    ({**EMPTY, "visits": [{"seen": ["person"]}]}, "Nobody was seen.",
     "The Garden camera saw a person in the last 2 hours."),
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


@pytest.mark.parametrize(("day", "count"), [("2026-03-30", 23), ("2026-10-26", 25)])
def test_yesterday_window_uses_local_midnights_at_clock_change(day, count):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from custom_components.sentient.security_voice import yesterday_window

    london = ZoneInfo("Europe/London")
    now = datetime.fromisoformat(day + "T12:41").replace(tzinfo=london)
    since, before = yesterday_window(now)
    assert (before - since) / 3600 == count
    assert datetime.fromtimestamp(since, london).hour == datetime.fromtimestamp(before, london).hour == 0
    assert datetime.fromtimestamp(before, london).date() == now.date()


@pytest.mark.parametrize("wording", ["yesterday", "yesterday afternoon", "last night"])
async def test_calendar_camera_answer_cannot_use_rolling_history(assist, wording):
    turn, _, actions, _, expose, rt = assist
    rt.options["instant_answers"] = False  # deliberately test the provider path
    rt.security_events.options["security_event_evidence"] = True
    expose(CAMERA, "Garden camera")
    tools = [llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})]
    with patch.object(CameraActivityTool, "async_call", return_value={**EMPTY, "visits": [{"seen": ["person"]}]}) as called:
        spoken, _, _ = await turn(f"Was anyone seen on the garden camera {wording}?", tools, "Someone was seen.")
    called.assert_awaited_once()
    assert spoken == HISTORY_UNVERIFIED
    assert not actions


@pytest.mark.parametrize("case", ["seen", "empty", "not_signed_in", "guest", "revoked"])
async def test_assist_answers_yesterday_from_exact_day_without_provider(
        hass, hass_admin_user, freezer, assist, case):
    from datetime import timedelta
    from unittest.mock import AsyncMock

    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.util import dt as dt_util

    from custom_components.sentient.security_voice import yesterday_window

    turn, provider, actions, _, expose, rt = assist
    rt.options["instant_answers"] = True
    rt.security_events.options["security_event_evidence"] = True
    expose(CAMERA, "Garden camera")
    with patch.object(rt.security_events, "cameras", return_value={"garden"}):
        today = dt_util.now()
        since, before = yesterday_window(today)
        assert since < before < (today + timedelta(seconds=1)).timestamp()

        async def activity(camera, start, label, *, before):
            if case == "revoked":
                async_expose_entity(hass, "conversation", CAMERA, False)
            return ([{"labels": ["person"]}] if case in ("seen", "revoked") else []), "Frigate event history"

        read = AsyncMock(side_effect=activity)
        auth = None if case == "not_signed_in" else Context(user_id=hass_admin_user.id)
        if case == "guest":
            rt.speech.guest_mode = True
        with patch.object(rt.security_events, "async_activity", read):
            spoken, _, _ = await turn("Was anybody seen on the garden camera yesterday?", context=auth)
    provider.assert_not_awaited()
    assert not actions
    if case == "seen":
        assert spoken == "Garden camera recorded a person detection yesterday."
    elif case == "empty":
        assert spoken == "Frigate returned no person detections for Garden camera yesterday."
    else:
        assert spoken == HISTORY_UNVERIFIED
    if case in ("seen", "empty", "revoked"):
        read.assert_awaited_once_with(CAMERA, since, "person", before=before)
    else:
        read.assert_not_awaited()


@pytest.mark.parametrize("named", [True, False])
async def test_signed_in_text_agent_can_check_yesterday(hass, hass_admin_user, assist, named):
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er

    _, provider, actions, _, expose, rt = assist
    rt.options["instant_answers"] = True
    rt.security_events.options["security_event_evidence"] = True
    expose(CAMERA, "Garden camera")
    hass.states.async_set("camera.unnamed", "idle", {"friendly_name": object()})
    if not named:
        hass.states.async_set(CAMERA, "idle", {"friendly_name": object()})
    agent, = [entry.entity_id for entry in er.async_get(hass).entities.values()
              if entry.domain == "conversation" and entry.platform == "sentient" and entry.unique_id.endswith("_voice")]

    with patch.object(rt.security_events, "cameras", return_value={"garden"}), \
            patch.object(rt.security_events, "async_activity", return_value=([], "Frigate event history")) as read:
        result = await hass.services.async_call(
            "conversation", "process", {"agent_id": agent, "text": "Was anybody seen on the garden camera yesterday?"},
            blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
        )
    name = "Garden camera" if named else CAMERA
    assert result["response"]["speech"]["plain"]["speech"] == f"Frigate returned no person detections for {name} yesterday."
    read.assert_awaited_once()
    provider.assert_not_awaited()
    assert not actions


async def test_history_reply_reads_naturally_and_names_its_window(hass, freezer):
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-14 12:00:00+00:00")
    visits = [{"seen": ["person", "car"], "from": "10:42"}, {"seen": ["cat"]}]
    payload = {**EMPTY, "camera": "Drive", "hours": 6, "label": None, "visits": visits}
    results = [{"tool_name": "sentient_camera_activity", "tool_result": {**payload, "hours": 6}}]
    scope = {"camera_id": CAMERA, "hours": 6, "label": None}
    results[0]["tool_result"].update(scope)
    said = checked_history_reply("x", results, required=True, asked="What has the drive camera seen this morning?")
    assert said == "The Drive camera saw a car, a cat and a person since 6 am. The latest was at 10:42 am."
    who = checked_history_reply("x", results, required=True, asked="Who has the drive camera seen today?")
    assert who == ("The Drive camera saw a person since 6 am. The latest was at 10:42 am. "
                   "A detection shows someone was there, not who it was.")
