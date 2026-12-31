"""A camera asked about by its own name answers from Frigate, even when another camera has that name as an alias."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er, llm
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.security_events import SecurityEvents
from custom_components.sentient.security_voice import (
    HISTORY_UNVERIFIED, CameraActivityTool, checked_history_reply, named_history_cameras,
    named_history_hours, stated_history_hours,
)

QUESTION = "Has anyone been seen on the front door camera in the last two hours?"


def _house(hass, **options):
    """The live house of 21 Dec: the overview camera is called "Front door camera", and the doorbell
    (the only one with Sentient's own event records) carries "front door camera" as an alias."""
    entry = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)

    def camera(name, label, aliases):
        made = registry.async_get_or_create("camera", "frigate", f"{entry.entry_id}:camera:{name}",
                                            config_entry=entry, suggested_object_id=name)
        registry.async_update_entity(made.entity_id, aliases=set(aliases))
        hass.states.async_set(made.entity_id, "recording", {"friendly_name": label})
        return made.entity_id

    overview = camera("frontdoor", "Front door camera", {"front door overview camera", "front porch camera"})
    doorbell = camera("front_door_doorbell", "Front Door Doorbell", {"front door camera", "doorbell"})
    rt = SimpleNamespace(spots=None)
    rt.security_events = SecurityEvents(hass, "test", {"security_event_evidence": True, "door_camera": doorbell,
                                                        **options}, lambda: rt)
    rt.options = rt.security_events.options
    return rt, overview, doorbell


async def _ask(hass, rt, target, hours=2, *, user):
    tool = CameraActivityTool()
    context = llm.LLMContext(platform="test", context=Context(user_id=user), language="en", assistant=None, device_id=None)
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.allowed", return_value=True):
        result = await tool.async_call(hass, llm.ToolInput(tool.name, {"camera": target, "hours": hours, "label": "person"}),
                                       context)
    return getattr(result, "data", result)


async def test_front_door_camera_history_reads_that_cameras_frigate_record(hass, aioclient_mock, hass_admin_user):
    rt, overview, _doorbell = _house(hass)
    aioclient_mock.get("http://frigate:5000/api/events", json=[])
    out = await _ask(hass, rt, "front door camera", user=hass_admin_user.id)
    assert out["camera_id"] == overview and out["visits"] == [] and out["source"] == "Frigate event history"
    assert aioclient_mock.mock_calls[-1][1].query["cameras"] == "frontdoor"
    # the spoken answer names the camera that was checked, and the question bound that same camera
    expected = named_history_cameras(hass, QUESTION)
    assert expected == {overview}
    said = checked_history_reply("Nobody.", [{"tool_name": "sentient_camera_activity", "tool_result": out}],
                                 required=True, expected_cameras=expected, asked=QUESTION)
    assert said == "The Front door camera returned no person detections in the last 2 hours."
    rt.security_events.async_stop()


async def test_named_camera_history_still_refuses_an_ignored_camera(hass, aioclient_mock, hass_admin_user):
    rt, overview, _doorbell = _house(hass, ignore_cameras=["camera.frontdoor"])
    # an ignored camera stays out, however plainly it is named
    assert (await _ask(hass, rt, "front door camera", user=hass_admin_user.id))["reason"] == "camera_not_configured"
    assert (await _ask(hass, rt, overview, user=hass_admin_user.id))["reason"] == "camera_not_configured"
    assert not aioclient_mock.mock_calls
    rt.security_events.async_stop()


async def test_camera_history_by_the_cameras_own_id_as_the_voice_asked_live(hass, aioclient_mock, hass_admin_user):
    """Live 21 Dec on 1.80.2 the AI asked for camera "frontdoor" (no label), and Frigate's own tool answered
    only in prose: the refusal still turned a right answer into "I couldn't verify"."""
    rt, overview, _doorbell = _house(hass)
    aioclient_mock.get("http://frigate:5000/api/events", json=[])
    tool = CameraActivityTool()
    context = llm.LLMContext(platform="test", context=Context(user_id=hass_admin_user.id), language="en", assistant=None, device_id=None)
    with patch("custom_components.sentient.security_voice._runtime", return_value=rt), \
            patch("custom_components.sentient.security_voice.allowed", return_value=True):
        result = await tool.async_call(hass, llm.ToolInput(tool.name, {"camera": "frontdoor", "hours": 2}), context)
    out = getattr(result, "data", result)
    assert out["camera_id"] == overview and out["visits"] == [] and out["source"] == "Frigate event history"
    frigate = {"tool_name": "frigate_query",
               "tool_result": {"response": "No one has been detected on the Frontdoor camera in the last two hours."}}
    said = checked_history_reply("No one's been seen on the front door camera over the last two hours.",
                                 [{"tool_name": "sentient_camera_activity", "tool_result": out}, frigate],
                                 required=True, expected_cameras=named_history_cameras(hass, QUESTION), asked=QUESTION)
    assert said == "The Front door camera returned no matching detections in the last 2 hours."
    rt.security_events.async_stop()


async def test_named_camera_history_needs_the_camera_named_outright(hass, aioclient_mock, hass_admin_user):
    rt, _overview, doorbell = _house(hass)
    # a word that only partly matches a camera ("front porch camera") doesn't name it, so it isn't read
    assert (await _ask(hass, rt, "porch", user=hass_admin_user.id))["reason"] == "camera_not_configured"
    assert not aioclient_mock.mock_calls
    # the configured doorbell answers by its own name as before
    aioclient_mock.get("http://frigate:5000/api/events", json=[])
    out = await _ask(hass, rt, "Front Door Doorbell", user=hass_admin_user.id)
    assert out["camera_id"] == doorbell and out["visits"] == []
    rt.security_events.async_stop()


async def test_named_camera_history_stops_when_evidence_is_switched_off(hass, aioclient_mock, hass_admin_user):
    rt, _overview, _doorbell = _house(hass)
    rt.security_events.options["security_event_evidence"] = False
    out = await _ask(hass, rt, "front door camera", user=hass_admin_user.id)
    assert out["reason"] in ("evidence_disabled", "camera_not_configured")
    assert not aioclient_mock.mock_calls
    rt.security_events.async_stop()


async def test_the_persons_own_words_settle_a_shortened_camera_name(hass, aioclient_mock, hass_admin_user):
    """Live 21 Dec on 1.80.3 the AI sometimes asked for camera "front door", which fits both cameras. The person
    had said "the front door camera", so that camera is read; a question that names neither stays ambiguous."""
    from custom_components.sentient.focus import current_request

    rt, overview, doorbell = _house(hass)
    aioclient_mock.get("http://frigate:5000/api/events", json=[])
    token = current_request.set(QUESTION)
    try:
        out = await _ask(hass, rt, "front door", user=hass_admin_user.id)
    finally:
        current_request.reset(token)
    assert out["camera_id"] == overview and out["visits"] == []
    token = current_request.set("Has anyone been at the front door in the last two hours?")
    try:
        unsure = await _ask(hass, rt, "front door", user=hass_admin_user.id)
    finally:
        current_request.reset(token)
    assert unsure["reason"] == "camera_unresolved" and doorbell in unsure["cameras"]
    rt.security_events.async_stop()


def test_a_camera_name_the_tool_couldnt_pin_down_doesnt_overrule_a_checked_lookup():
    unresolved = {"tool_name": "sentient_camera_activity", "tool_result": {
        "error": "Choose an unambiguous exposed camera with event records", "reason": "camera_unresolved",
        "cameras": ["camera.front_door_doorbell"]}}
    frigate = {"tool_name": "frigate_query", "tool_result": {"response": "No people have been detected."}}
    checked = {"tool_name": "sentient_camera_activity", "tool_result": {
        "camera": "Front door camera", "camera_id": "camera.frontdoor", "source": "Frigate event history",
        "label": None, "hours": 2.0, "visits": []}}
    scope = {"expected_cameras": frozenset({"camera.frontdoor"}), "required": True, "asked": QUESTION}
    # the live failure: nothing but prose to go on is still not a receipt
    assert checked_history_reply("Nobody.", [unresolved, frigate], **scope) == HISTORY_UNVERIFIED
    # a checked lookup of the asked camera after the unresolved name answers
    assert checked_history_reply("Nobody.", [unresolved, frigate, checked], **scope) == (
        "The Front door camera returned no matching detections in the last 2 hours.")
    # a refusal about access still overrules everything
    private = {"tool_name": "sentient_camera_activity", "tool_result": {
        "error": "Camera history is private for this request", "reason": "camera_access"}}
    assert checked_history_reply("Nobody.", [private, checked], **scope) == HISTORY_UNVERIFIED
    # and a lookup of another camera than the one asked about doesn't answer it
    other = {"tool_name": "sentient_camera_activity", "tool_result": {
        **checked["tool_result"], "camera": "Front Door Doorbell", "camera_id": "camera.front_door_doorbell"}}
    assert checked_history_reply("Nobody.", [unresolved, other], **scope) == HISTORY_UNVERIFIED


async def test_an_ai_that_picks_the_alias_camera_still_reads_the_camera_the_answer_is_checked_against(hass, aioclient_mock, hass_admin_user):
    """Live 21 Dec on 1.80.4, about 1 run in 4: the AI read the doorbell (its alias is "front door camera"), and the
    answer, checked against the camera whose own name is "Front door camera", became "I couldn't verify"."""
    from custom_components.sentient.focus import current_request, turn_flags

    rt, overview, doorbell = _house(hass)
    aioclient_mock.get("http://frigate:5000/api/events", json=[])
    expected = named_history_cameras(hass, QUESTION)
    # as the voice turn scopes the check before the AI runs
    flags = {"camera_history_scope": {"expected_cameras": expected, "expected_hours": None,
                                      "requires_calendar_window": False}}
    request, flagged = current_request.set(QUESTION), turn_flags.set(flags)
    try:
        out = await _ask(hass, rt, "front_door_doorbell", user=hass_admin_user.id)
        by_id = await _ask(hass, rt, doorbell, user=hass_admin_user.id)
    finally:
        turn_flags.reset(flagged)
        current_request.reset(request)
    assert out["camera_id"] == overview and by_id["camera_id"] == overview
    assert "not the Front Door Doorbell's" in out["note"]
    assert aioclient_mock.mock_calls[-1][1].query["cameras"] == "frontdoor"
    said = checked_history_reply("Someone was seen on the doorbell.",
                                 [{"tool_name": "sentient_camera_activity", "tool_result": out}],
                                 required=True, expected_cameras=expected, asked=QUESTION)
    assert said == "The Front door camera returned no person detections in the last 2 hours."
    rt.security_events.async_stop()


async def test_only_a_camera_the_persons_words_also_fit_is_swapped(hass, aioclient_mock, hass_admin_user):
    from custom_components.sentient.focus import current_request, turn_flags

    rt, overview, doorbell = _house(hass, clip_cameras=["camera.gate"])
    registry = er.async_get(hass)
    frigate = hass.config_entries.async_entries("frigate")[0]
    gate = registry.async_get_or_create("camera", "frigate", f"{frigate.entry_id}:camera:gate",
                                        config_entry=frigate, suggested_object_id="gate").entity_id
    hass.states.async_set(gate, "recording", {"friendly_name": "Gate"})
    aioclient_mock.get("http://frigate:5000/api/events", json=[])

    async def asked(question, camera, scoped=True):
        flags = {"camera_history_scope": {"expected_cameras": named_history_cameras(hass, question)}} if scoped else {}
        request, flagged = current_request.set(question), turn_flags.set(flags)
        try:
            return await _ask(hass, rt, camera, user=hass_admin_user.id)
        finally:
            turn_flags.reset(flagged)
            current_request.reset(request)

    # the gate is another camera altogether: the AI's lookup of it stays the gate's
    assert (await asked(QUESTION, "gate"))["camera_id"] == gate
    # the person named the doorbell, so the doorbell is read
    doorbell_question = "Has anyone been seen on the doorbell camera in the last two hours?"
    assert (await asked(doorbell_question, "front_door_doorbell"))["camera_id"] == doorbell
    # with no checked answer to match (not a history turn), the AI's own choice stands
    unscoped = await asked(QUESTION, "front_door_doorbell", scoped=False)
    assert unscoped["camera_id"] == doorbell and "not the" not in unscoped["note"]
    # and a lookup the person's words do settle names nothing it wasn't asked
    assert "not the" not in (await asked(QUESTION, "front door camera"))["note"]
    assert overview in named_history_cameras(hass, QUESTION)
    rt.security_events.async_stop()


@pytest.mark.parametrize(("text", "hours"), [
    ("Has anyone been seen on the doorbell camera in the last two hours?", 2),
    ("Has anyone been seen on the doorbell camera in the past 24 hours?", 24),
    ("Who was on the gate camera in the last hour?", 1), ("Anyone at the gate in the last few hours?", None),
    ("Anyone on the gate camera in the last hours?", None), ("Has anyone been seen on the gate camera today?", None),
])
def test_the_period_somebody_states_in_words_is_understood(text, hours):
    assert stated_history_hours(text) == hours


async def test_the_period_the_person_stated_is_the_one_looked_up(hass, aioclient_mock, hass_admin_user):
    """27 Dec self-test: "in the last two hours" ended in "I couldn't verify". Looked up over two different periods, two
    right answers don't agree on the question, so neither was used."""
    from custom_components.sentient.focus import current_request, turn_flags

    rt, overview, _ = _house(hass)
    aioclient_mock.get("http://frigate:5000/api/events", json=[])
    scope = {"expected_cameras": named_history_cameras(hass, QUESTION), "expected_hours": named_history_hours(QUESTION),
             "requires_calendar_window": False}
    request, flagged = current_request.set(QUESTION), turn_flags.set({"camera_history_scope": scope})
    try:
        results = [{"tool_name": "sentient_camera_activity", "tool_result": await _ask(hass, rt, "front door camera", hours=hours, user=hass_admin_user.id)}
                   for hours in (12, 2)]
    finally:
        turn_flags.reset(flagged)
        current_request.reset(request)
    assert [r["tool_result"]["hours"] for r in results] == [2, 2]
    assert checked_history_reply("Nobody.", results, required=True, asked=QUESTION, **scope) == (
        "The Front door camera returned no person detections in the last 2 hours.")
    rt.security_events.async_stop()


@pytest.mark.parametrize("empty", [True, False])
async def test_changed_history_source_never_certifies_a_spoken_positive_or_empty_result(hass, empty, hass_admin_user):
    rt, overview, _ = _house(hass)
    config = hass.config_entries.async_entries("frigate")[0]
    now = dt_util.utcnow().timestamp()

    async def received():
        hass.config_entries.async_update_entry(config, data={"url": "http://replacement.invalid"})
        return [] if empty else [{"id": "old-person", "camera": "frontdoor", "label": "person",
                                  "start_time": now - 60, "end_time": now - 30, "has_snapshot": True}]

    response = SimpleNamespace(status=200, json=AsyncMock(side_effect=received))
    transport = AsyncMock()
    transport.__aenter__.return_value = response
    client = SimpleNamespace(get=Mock(return_value=transport))
    with patch("custom_components.sentient.security_events.async_get_clientsession", return_value=client):
        result = await _ask(hass, rt, "front door camera", user=hass_admin_user.id)
    assert result["reason"] == "evidence_unavailable" and result["camera_id"] == overview
    assert "visits" not in result and "source" not in result
    answer = checked_history_reply("Nobody." if empty else "A person was seen.",
                                   [{"tool_name": "sentient_camera_activity", "tool_result": result}],
                                   required=True, expected_cameras={overview}, asked=QUESTION)
    assert answer == HISTORY_UNVERIFIED
    client.get.assert_called_once()
    rt.security_events.async_stop()


@pytest.mark.parametrize("end_kind", ["missing", "future", "known"])
async def test_rolling_camera_tool_does_not_infer_detector_completion(hass, hass_admin_user, aioclient_mock, freezer, end_kind):
    rt, overview, _ = _house(hass)
    now = dt_util.utcnow().timestamp()
    end = {"missing": None, "future": now + 3600, "known": now - 10}[end_kind]
    aioclient_mock.get("http://frigate:5000/api/events", json=[{
        "id": "tracked", "camera": "frontdoor", "label": "person", "start_time": now - 60,
        "end_time": end}])
    try:
        out = await _ask(hass, rt, "Front door camera", user=hass_admin_user.id)
        assert out["camera_id"] == overview
        visit, = out["visits"]
        assert visit["to"] == (dt_util.as_local(dt_util.utc_from_timestamp(end)).strftime("%H:%M")
                               if end_kind == "known" else None)
        assert "before" in aioclient_mock.mock_calls[-1][1].query
    finally:
        rt.security_events.async_stop()


async def test_future_end_cannot_merge_separate_recorded_detections(hass, hass_admin_user, aioclient_mock, freezer):
    rt, overview, _ = _house(hass)
    now = dt_util.utcnow().timestamp()
    aioclient_mock.get("http://frigate:5000/api/events", json=[
        {"id": "old", "camera": "frontdoor", "label": "person", "start_time": now - 180,
         "end_time": now + 3600},
        {"id": "latest", "camera": "frontdoor", "label": "person", "start_time": now - 10,
         "end_time": now - 1}])
    try:
        out = await _ask(hass, rt, "Front door camera", user=hass_admin_user.id)
        assert out["camera_id"] == overview
        assert [visit["event_id"] for visit in out["visits"]] == ["latest", "old"]
        assert out["visits"][1]["to"] is None
    finally:
        rt.security_events.async_stop()
