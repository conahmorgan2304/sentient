"""Historical camera speech must not get ahead of the tool evidence."""
from unittest.mock import patch

import pytest
from homeassistant.helpers import llm

from custom_components.sentient.security_voice import CameraActivityTool, HISTORY_UNVERIFIED, checked_history_reply
from homeassistant.core import Context
from tests.test_guarded_command_reply import assist as base_assist  # noqa: F401


@pytest.fixture
async def assist(base_assist, hass_admin_user):
    turn, *rest = base_assist

    async def signed_turn(*args, **kwargs):
        kwargs.setdefault("context", Context(user_id=hass_admin_user.id))
        return await turn(*args, **kwargs)

    return signed_turn, *rest


QUESTION = "Was anyone seen on the garden camera this morning?"
CAMERA = "camera.garden"
SCOPE = {"camera_id": CAMERA, "hours": 2, "label": "person"}
EMPTY = {**SCOPE, "camera": "Garden camera", "source": "Frigate event history", "visits": []}
FAILURE = {**SCOPE, "error": "The source was unavailable", "reason": "evidence_unavailable"}


@pytest.mark.parametrize(("payload", "answer", "expected"), [
    (None, "Nobody was seen.", HISTORY_UNVERIFIED),
    (FAILURE, "Nobody was seen.", HISTORY_UNVERIFIED),
    (EMPTY, "Someone in a red coat was seen.",
     "The Garden camera returned no person detections in the last 2 hours."),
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
    rt.options["instant_answers"] = False  # deliberately test the provider path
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


@pytest.mark.parametrize("case", ["seen", "empty", "not_signed_in", "guest", "revoked", "unavailable"])
@pytest.mark.parametrize("rolling", [False, True])
async def test_assist_answers_yesterday_from_exact_day_without_provider(
        hass, hass_admin_user, freezer, assist, case, rolling):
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
        if rolling:
            before = today.timestamp()
            since = before - 7200
        assert since < before < (today + timedelta(seconds=1)).timestamp()

        async def activity(camera, start, label, *, before):
            if case == "revoked":
                async_expose_entity(hass, "conversation", CAMERA, False)
            if case == "unavailable":
                return None, None
            return ([{"labels": ["person"]}] if case in ("seen", "revoked") else []), "Frigate event history"

        read = AsyncMock(side_effect=activity)
        auth = None if case == "not_signed_in" else Context(user_id=hass_admin_user.id)
        if case == "guest":
            rt.speech.guest_mode = True
        with patch.object(rt.security_events, "async_activity", read):
            question = ("Has anyone been seen on the Garden camera in the last two hours?" if rolling
                        else "Was anybody seen on the garden camera yesterday?")
            spoken, _, _ = await turn(question, context=auth)
    provider.assert_not_awaited()
    assert not actions
    period = "in the last 2 hours" if rolling else "yesterday"
    if case == "seen":
        assert spoken == f"Garden camera recorded a person detection {period}."
    elif case == "empty":
        assert spoken == f"Frigate returned no person detections for Garden camera {period}."
    else:
        assert spoken == HISTORY_UNVERIFIED
    if case in ("seen", "empty", "revoked", "unavailable"):
        read.assert_awaited_once_with(CAMERA, since, "person", before=before)
    else:
        read.assert_not_awaited()


@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("rolling", [False, True])
async def test_signed_in_text_agent_can_check_yesterday(hass, hass_admin_user, assist, named, rolling):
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
        question = ("Has anyone been seen on the garden camera in the last two hours?" if rolling
                    else "Was anybody seen on the garden camera yesterday?")
        result = await hass.services.async_call(
            "conversation", "process", {"agent_id": agent, "text": question},
            blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id),
        )
    name = "Garden camera" if named else CAMERA
    period = "in the last 2 hours" if rolling else "yesterday"
    assert result["response"]["speech"]["plain"]["speech"] == f"Frigate returned no person detections for {name} {period}."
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


@pytest.mark.parametrize("case", ["positive", "empty-events", "midnight", "unavailable", "wrong-camera",
                                 "not-configured", "revoked"])
async def test_front_door_yesterday_uses_only_its_configured_frigate_recorder_evidence(
    hass, hass_admin_user, freezer, assist, case,
):
    from datetime import timedelta
    from types import SimpleNamespace

    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.security_voice import yesterday_window

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-17 13:42:00+00:00")
    turn, provider, actions, _, expose, rt = assist
    rt.options.update(instant_answers=True)
    rt.security_events.options["security_event_evidence"] = True
    front = "camera.frontdoor"
    config = MockConfigEntry(domain="frigate")
    config.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    front_device = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("frigate", "front")})
    side_device = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("frigate", "side")})
    for eid, device in ((front, front_device), ("camera.side", side_device)):
        object_id = eid.split(".", 1)[1]
        registry.async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:{object_id}",
                                     config_entry=config, device_id=device.id, suggested_object_id=object_id)
    expose(front, "Front door camera")
    expose("camera.front_door_doorbell", "Front Door Doorbell")
    expose("camera.side", "Side camera")
    sensor = registry.async_get_or_create(
        "binary_sensor", "frigate", f"{config.entry_id}:frontdoor:person_occupancy",
        config_entry=config, device_id=(side_device if case == "wrong-camera" else front_device).id,
        suggested_object_id="frontdoor_person_occupancy",
    ).entity_id
    rt.options["camera_security_sensors"] = [] if case == "not-configured" else [sensor]
    start, end = (dt_util.utc_from_timestamp(t) for t in yesterday_window(dt_util.now()))
    recorder = object()

    async def recorded(hass_arg, instance, entity, since, before):
        assert (hass_arg, instance, entity, since, before) == (hass, recorder, sensor, start, end)
        if case == "revoked":
            async_expose_entity(hass, "conversation", front, False)
        state, when = ("unavailable" if case == "unavailable" else "on"), start + timedelta(hours=21)
        return [SimpleNamespace(state=state, last_updated=end if case == "midnight" else when)]

    visits, source = ([], "Frigate event history") if case == "empty-events" else (None, None)
    with (patch.object(rt.security_events, "cameras", return_value={"frontdoor", "front_door_doorbell", "side"}),
          patch.object(rt.security_events, "async_activity", return_value=(visits, source)) as events,
          patch("custom_components.sentient.door_history.active_recorder", return_value=recorder),
          patch("custom_components.sentient.door_history.read_contact_history", side_effect=recorded) as history):
        spoken, _, _ = await turn("Did anyone come to the front door yesterday?",
                                  context=Context(user_id=hass_admin_user.id))
    events.assert_awaited_once_with(front, start.timestamp(), "person", before=end.timestamp())
    assert history.await_count == int(case not in ("not-configured", "wrong-camera"))
    assert spoken == ("Home Assistant recorded a person detection from Front door camera yesterday."
                      if case in ("positive", "empty-events") else HISTORY_UNVERIFIED)
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("query", ["Did anyone come to the front door yesterday?",
                                  "Did anyone come to the front door yesterday afternoon?",
                                  "Was anyone at the front door last night?"])
async def test_natural_calendar_presence_questions_never_speak_from_rolling_tools(assist, query):
    turn, _, actions, _, expose, rt = assist
    rt.options["instant_answers"] = False
    rt.security_events.options["security_event_evidence"] = True
    expose(CAMERA, "Garden camera")
    chosen = [llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 36, "label": "person"})]
    rolling = {**EMPTY, "hours": 36, "visits": [{"seen": ["person"]}]}
    with patch.object(CameraActivityTool, "async_call", return_value=rolling) as called:
        spoken, _, _ = await turn(query, chosen, "Someone was seen.")
    called.assert_awaited_once()
    assert spoken == HISTORY_UNVERIFIED
    assert not actions


async def test_yesterday_does_not_pick_between_two_exact_camera_names(assist, hass_admin_user):
    from homeassistant.core import Context

    turn, provider, _, _, expose, rt = assist
    rt.options["instant_answers"] = True
    rt.security_events.options["security_event_evidence"] = True
    expose("camera.frontdoor", "Front door camera")
    expose("camera.dup", "Front door")
    with patch.object(rt.security_events, "async_activity") as activity:
        spoken, _, _ = await turn("Did anyone come to the front door yesterday?",
                                  context=Context(user_id=hass_admin_user.id))
    assert spoken == HISTORY_UNVERIFIED
    activity.assert_not_awaited()
    provider.assert_not_awaited()


@pytest.mark.parametrize("case", ["positive", "real", "hidden", "unexposed", "revoked", "missing", "midnight", "guest"])
async def test_front_door_location_uses_selected_zone_not_duplicate_camera_alias(
    hass, hass_admin_user, freezer, assist, recorder_mock, case,
):
    from contextlib import nullcontext
    from datetime import timedelta
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.security_voice import yesterday_window

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-17 19:42:00+00:00")
    turn, provider, actions, _, expose, rt = assist
    rt.options.update(instant_answers=True, security_event_evidence=True, zone_visits=True,
                      door_camera="camera.front_door_doorbell")
    cfg = MockConfigEntry(domain="frigate")
    cfg.add_to_hass(hass)
    reg = er.async_get(hass)
    for name, label in (("frontdoor", "Front door camera"), ("front_door_doorbell", "Front Door Doorbell")):
        camera = reg.async_get_or_create("camera", "frigate", f"{cfg.entry_id}:camera:{name}",
                                         config_entry=cfg, suggested_object_id=name)
        reg.async_update_entity(camera.entity_id, aliases={"front door camera", "doorbell"})
        expose(camera.entity_id, label)
    zone = dr.async_get(hass).async_get_or_create(config_entry_id=cfg.entry_id,
                                                  identifiers={("frigate", f"{cfg.entry_id}:frontdoor_zone")})
    sensor = reg.async_get_or_create("binary_sensor", "frigate", f"{cfg.entry_id}:occupancy_sensor:frontdoor_zone_person",
                                      config_entry=cfg, device_id=zone.id,
                                      suggested_object_id="frontdoor_zone_person_occupancy").entity_id
    hass.states.async_set(sensor, "off")
    async_expose_entity(hass, "conversation", sensor, case != "unexposed")
    rt.options["doorstep_sensors"] = [sensor]
    rt.options["camera_security_sensors"] = [sensor]
    if case == "hidden":
        rt.options["security_event_hidden_zones"] = ["frontdoor/frontdoor_zone"]
    if case == "guest":
        rt.speech.guest_mode = True
    start, end = (dt_util.utc_from_timestamp(t) for t in yesterday_window(dt_util.now()))

    async def read(*args):
        assert args[2:] == (sensor, start, end)
        if case == "revoked":
            async_expose_entity(hass, "conversation", sensor, False)
        return [] if case == "missing" else [SimpleNamespace(
            state="on", last_updated=end if case == "midnight" else start + timedelta(hours=21))]
    history = AsyncMock(side_effect=read)
    if case == "real":
        from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

        for offset, state in ((20, "off"), (21, "on"), (22, "off")):
            freezer.move_to(start + timedelta(hours=offset))
            hass.states.async_set(sensor, state)
            await async_wait_recording_done(hass)
        freezer.move_to(end + timedelta(hours=19, minutes=42))
    with (patch.object(rt.security_events, "async_activity") as events,
          (nullcontext() if case == "real" else
           patch("custom_components.sentient.door_history.active_recorder", return_value=object())),
          (nullcontext() if case == "real" else
           patch("custom_components.sentient.door_history.read_contact_history", history))):
        spoken, _, _ = await turn("Did anyone come to the front door yesterday?",
                                  context=Context(user_id=hass_admin_user.id))
    if case in ("positive", "real"):
        assert spoken == "Home Assistant recorded a person detection at the front door yesterday."
    else:
        assert spoken == HISTORY_UNVERIFIED
    events.assert_not_awaited()
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("wording", ["Was there any person detection on the garden camera yesterday?",
                                     "Was anyone seen on camera.garden yesterday?"])
async def test_exact_exposed_frigate_camera_history_and_followup(hass, hass_admin_user, assist, aioclient_mock, freezer, wording):
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.sentient.security_voice import yesterday_window

    turn, provider, actions, _, expose, rt = assist
    rt.options.update(instant_answers=True, security_event_evidence=True)
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "camera", "frigate", f"{config.entry_id}:camera:garden", config_entry=config, suggested_object_id="garden")
    expose(CAMERA, "Garden camera")
    start, end = yesterday_window(dt_util.now())
    aioclient_mock.get("http://frigate:5000/api/events", json=[
        {"id": "live-shape", "camera": "garden", "label": "person", "start_time": start + 60,
         "end_time": start + 80, "zones": ["garden"], "false_positive": False},
    ])
    auth = Context(user_id=hass_admin_user.id)
    said, _, cid = await turn(wording, context=auth)
    assert said == "Garden camera recorded a person detection yesterday."
    assert not actions
    provider.assert_not_awaited()
    proof, _, _ = await turn("How do you know?", cid=cid, context=auth)
    assert "Frigate event history" in proof and "Garden camera" in proof and "yesterday" in proof
    provider.assert_not_awaited()
    reads = [c for c in aioclient_mock.mock_calls if c[1].path == "/api/events"]
    assert len(reads) == 1 and reads[0][1].query["include_thumbnails"] == "0"
    assert reads[0][1].query["before"] == str(int(end))


@pytest.mark.parametrize("has_event", [True, False])
async def test_rabbit_history_only_uses_rabbit_evidence(hass, hass_admin_user, assist, has_event):
    from homeassistant.core import Context
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.security_voice import yesterday_window
    from unittest.mock import AsyncMock

    turn, provider, actions, _, expose, rt = assist
    rt.options.update(instant_answers=True, security_event_evidence=True)
    expose(CAMERA, "Garden camera")
    rt.spots.set(CAMERA, "Rabbit pen", [0.2, 0.2, 0.8, 0.8])
    _, midnight = yesterday_window(dt_util.now())
    read = AsyncMock(return_value=([{"labels": ["rabbit"]}] if has_event else [], "Frigate event history"))
    with patch.object(rt.security_events, "cameras", return_value={"garden"}), patch.object(rt.security_events, "async_activity", read):
        said, _, _ = await turn("How have the rabbits been today?", context=Context(user_id=hass_admin_user.id))
    assert "rabbit" in said.lower() and ("does not establish" in said if has_event else "doesn't mean" in said)
    assert read.call_args.args[:3] == (CAMERA, midnight, "rabbit")
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("case", ["ignored", "unexposed", "guest", "hidden", "false_positive", "today"])
async def test_explicit_frigate_history_cannot_bypass_privacy_or_scope(hass, hass_admin_user, assist, aioclient_mock, case):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.sentient.security_voice import yesterday_window

    turn, provider, actions, _, expose, rt = assist
    rt.options.update(instant_answers=True, security_event_evidence=True)
    cfg = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    cfg.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("camera", "frigate", f"{cfg.entry_id}:camera:garden",
                                         config_entry=cfg, suggested_object_id="garden")
    expose(CAMERA, "Garden camera")
    if case == "ignored":
        rt.options["ignore_cameras"] = [CAMERA]
    elif case == "unexposed":
        async_expose_entity(hass, "conversation", CAMERA, False)
    elif case == "guest":
        rt.speech.guest_mode = True
    elif case == "hidden":
        rt.options["security_event_hidden_zones"] = ["garden/private"]
    since, midnight = yesterday_window(dt_util.now())
    start = midnight if case == "today" else since + 1
    aioclient_mock.get("http://frigate:5000/api/events", json=[
        {"id": "candidate", "label": "person", "camera": "garden", "start_time": start,
         "end_time": start + 4, "zones": ["private"], "false_positive": case == "false_positive"},
    ])
    period = "today" if case == "today" else "yesterday"
    spoken, _, _ = await turn(f"Was anyone seen on camera.garden {period}?", context=Context(user_id=hass_admin_user.id))
    assert spoken == ("Garden camera recorded a person detection today." if case == "today" else HISTORY_UNVERIFIED)
    reads = [q for q in aioclient_mock.mock_calls if q[1].path == "/api/events"]
    assert len(reads) == (0 if case in ("ignored", "unexposed", "guest") else 1)
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("failure", [{"success": False}, {"status": "failed"}, {"response_type": "error"}])
def test_failed_tool_envelopes_do_not_prove_an_empty_camera_history(failure):
    result = {"tool_name": "sentient_camera_activity", "result": {**failure, "data": EMPTY}}
    assert checked_history_reply("Nobody was seen.", [result], required=True) == HISTORY_UNVERIFIED


@pytest.mark.parametrize("visits", [["unexpected"], [{"from": "12:34"}]])
def test_external_count_alone_cannot_supply_a_visit_time(visits):
    result = {"tool_name": "frigate_query", "tool_result": {**SCOPE, "count": 1, "visits": visits}}
    assert checked_history_reply("Nobody was seen.", [result], required=True) == "The garden camera saw a person in the last 2 hours."


@pytest.mark.parametrize("question,matched", [
    ("Has anyone been seen on the Front Door Doorbell camera in the last two hours?", True),
    ("Was anybody detected on camera.front_door_doorbell in the past 2 hours?", True),
    ("Did you see anyone on the garden camera in the last hour?", True),
    ("Has anyone been seen on the gate and garden camera in the last two hours?", False),
    ("Has anyone been seen on the doorbell camera in the last two hours and what were they wearing?", False),
    ("Who was seen on the doorbell camera in the last two hours?", False),
    ("Has anyone been seen on the doorbell camera in the last 200 hours?", False),
    ("Has anyone been seen at the front door in the last two hours?", False),
])
def test_exact_rolling_person_scope(question, matched):
    from custom_components.sentient.security_voice import rolling_person_request

    assert rolling_person_request(question) == matched


@pytest.mark.parametrize("lookup", ["spot", "parent", "whole_camera"])
@pytest.mark.parametrize("seen", [True, False])
async def test_drawn_spot_rolling_history_is_not_proof_of_inside(
        hass, hass_admin_user, assist, aioclient_mock, lookup, seen):
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    turn, _, actions, _, expose, rt = assist
    rt.options.update(instant_answers=False, security_event_evidence=True)
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                         config_entry=config, suggested_object_id="garden")
    expose(CAMERA, "Driveway camera" if lookup == "whole_camera" else "Garden camera")
    rt.spots.set(CAMERA, "The driveway", [0.2, 0.2, 0.4, 0.4], aliases="drive")
    now = dt_util.utcnow().timestamp()
    # Only camera-wide evidence exists, explicitly labelled outside the outline.
    aioclient_mock.get("http://frigate:5000/api/events", json=([
        {"id": "road-event", "label": "person", "camera": "garden", "start_time": now - 600,
         "end_time": now - 590, "zones": ["road"], "has_snapshot": True}
    ] if seen else []))
    tools = [llm.ToolInput("sentient_camera_activity", {"camera": "Driveway" if lookup == "spot" else CAMERA,
                                                       "hours": 2, "label": "person"})]
    with patch.object(rt.security_events, "cameras", return_value={"garden"}):
        target = "driveway camera" if lookup == "whole_camera" else "driveway"
        said, _, _ = await turn(f"Was anyone seen on the {target} in the last two hours?", tools,
                                 "Someone was on the driveway." if seen else "Nobody was on the driveway.",
                                 context=Context(user_id=hass_admin_user.id))
    if lookup == "whole_camera":
        assert said.startswith("The Driveway camera saw" if seen else "The Driveway camera returned no person detections")
        assert "drawn spot" not in said
    else:
        assert "camera-wide records" in said and "couldn't verify the drawn spot" in said
        assert ("recorded a person detection" in said if seen else "returned no person detections" in said)
    assert not actions
    assert len([c for c in aioclient_mock.mock_calls if c[1].path == "/api/events"]) == 1


@pytest.mark.parametrize("seen", [True, False])
def test_spot_receipt_keeps_scope_when_checker_has_no_original_request(seen):
    receipt = {**EMPTY, "spot": "The driveway", "visits": [{"seen": ["person"], "zones": ["road"]}] if seen else []}
    said = checked_history_reply("Wrong area.", [{"tool_name": "sentient_camera_activity", "tool_result": receipt}],
                                 required=True)
    assert "camera-wide records" in said and "couldn't verify the drawn spot" in said


def test_named_spot_scope_rejects_wrong_camera_and_snapshot_prose():
    from custom_components.sentient.security_voice import SPOT_HISTORY_UNVERIFIED

    scope = {"expected_spots": {(CAMERA, "The driveway")}, "required": True}
    wrong = {"tool_name": "frigate_query", "tool_result": {**SCOPE, "camera_id": "camera.other", "count": 1}}
    assert checked_history_reply("A person on the driveway.", [wrong], **scope) == SPOT_HISTORY_UNVERIFIED
    description = {"tool_name": "sentient_security_event", "tool_result": {
        "camera_id": CAMERA, "event_id": "road-event", "source": "recorded event snapshot", "description": "Someone was on the road."}}
    assert checked_history_reply("A person on the driveway.", [description], **scope) == SPOT_HISTORY_UNVERIFIED


@pytest.mark.parametrize("question,spot_expected", [
    ("Was anyone seen on the driveway camera in the last two hours?", False),
    ("Was anyone seen on camera.garden in the last two hours?", False),
    ("Was anyone seen on the drive in the last two hours?", True),
    ("Was anyone seen on the driveway in the last two hours on the driveway camera?", True),
])
async def test_spot_scope_distinguishes_exact_camera_name_and_spot_alias(hass, question, spot_expected):
    from custom_components.sentient.security_voice import named_history_spots
    from custom_components.sentient.spots import Spots

    hass.states.async_set(CAMERA, "idle", {"friendly_name": "Driveway camera"})
    spots = Spots(hass, "test", {})
    spots.set(CAMERA, "The driveway", [0.2, 0.2, 0.4, 0.4], aliases="drive")
    assert named_history_spots(hass, spots, question) == (
        {(CAMERA, "The driveway")} if spot_expected else set())


async def test_exact_calendar_spot_does_not_fall_back_to_same_named_camera(hass, hass_admin_user, assist):
    from homeassistant.core import Context
    from unittest.mock import AsyncMock
    from custom_components.sentient.security_voice import SPOT_HISTORY_UNVERIFIED

    turn, provider, actions, _, expose, rt = assist
    rt.options.update(instant_answers=True, security_event_evidence=True)
    expose(CAMERA, "Driveway")
    rt.spots.set(CAMERA, "The driveway", [0.2, 0.2, 0.4, 0.4])
    read = AsyncMock()
    with patch.object(rt.security_events, "cameras", return_value={"garden"}), \
            patch.object(rt.security_events, "async_activity", read):
        said, _, _ = await turn("Was anyone seen on the driveway yesterday?", context=Context(user_id=hass_admin_user.id))
    assert said == SPOT_HISTORY_UNVERIFIED
    read.assert_not_awaited()
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("case", ["seen", "empty", "revoked", "unavailable"])
async def test_real_selftest_runs_same_exact_camera_lookup_without_model(hass, assist, case):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    _, provider, actions, _, expose, rt = assist
    rt.options["instant_answers"] = True
    rt.security_events.options["security_event_evidence"] = True
    expose(CAMERA, "Garden camera")
    visits = [{"labels": ["person"]}] if case in ("seen", "revoked") else []
    test = rt.selftest

    async def read(camera, since, label, *, before):
        assert camera == CAMERA and label == "person" and before - since == 7200
        if case == "revoked":
            async_expose_entity(hass, "conversation", CAMERA, False)
        return (None, None) if case == "unavailable" else (visits, "Frigate event history")

    with (patch.object(rt.security_events, "cameras", return_value={"garden"}),
          patch.object(rt.security_events, "activity", return_value=visits),
          patch.object(rt.security_events, "async_activity", side_effect=read) as lookup):
        q = next(q for q in test.household_questions(rt) if q.key == "camera")
        result = await test._run(force=True, only=[q])
    row, = result["results"]
    lookup.assert_awaited_once()
    provider.assert_not_awaited()
    assert not actions
    if case in ("seen", "empty"):
        assert row["right"] and row["outcome"] == "correct_with_evidence", row
        assert "local_camera_history" not in row["tools"]  # no fabricated provider result
    else:
        assert not row["right"]
        assert row["answer"] == HISTORY_UNVERIFIED


@pytest.mark.parametrize("count", [0, 1, 3])
async def test_real_visitor_log_selftest_is_polar_and_ignores_non_visits(hass, assist, count):
    _, provider, actions, _, _, rt = assist
    rt.options["instant_answers"] = True
    test = rt.selftest
    rows = [{"kind": "person", "description": "Visitor with no suspicious intent"}] * count + [
        {"kind": "nobody", "description": "No one present"},
        {"kind": "household", "description": "Household member"},
    ]
    with (patch.object(type(rt.visitors), "camera", "camera.front_door"),
          patch.object(rt.visitors, "today", return_value=rows)):
        q = next(q for q in test.household_questions(rt) if q.key == "visitors")
        result = await test._run(force=True, only=[q])
    row, = result["results"]
    assert row["right"], row
    assert row["answer"].startswith("Yes," if count else "No,")
    assert "suspicious" not in row["answer"]
    provider.assert_not_awaited()
    assert not actions


async def test_two_named_current_states_use_compound_path_in_actual_selftest(hass, assist):
    _, provider, actions, _, expose, rt = assist
    rt.options["instant_answers"] = True
    expose("light.girls_light", "Girls light")
    hass.states.async_set("light.girls_light", "on", {"friendly_name": "Girls light"})
    expose("binary_sensor.front_door", "Front door")
    hass.states.async_set("binary_sensor.front_door", "off", {"friendly_name": "Front door", "device_class": "door"})
    q = next(q for q in rt.selftest.household_questions(rt) if q.key == "two at once")
    row, = (await rt.selftest._run(force=True, only=[q]))["results"]
    assert row["right"] and row["outcome"] == "correct", row
    assert "Girls light is on" in row["answer"] and "Front door is closed" in row["answer"], row
    provider.assert_not_awaited()
    assert not actions


@pytest.mark.parametrize("rejection", [{"feedback": {"value": "cat"}}, {"feedback": {"value": "false_positive"}}, {"false_positive": True}])
def test_rejected_person_receipt_cannot_prove_a_sighting(rejection):
    result = {"tool_name": "sentient_camera_activity",
              "tool_result": {**EMPTY, "visits": [{"seen": ["person"], **rejection}]}}
    assert checked_history_reply("A person was seen.", [result], required=True) == HISTORY_UNVERIFIED


async def test_live_conversation_does_not_reassert_household_camera_correction(hass, hass_admin_user, aioclient_mock):
    from unittest.mock import AsyncMock

    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.sentient.conversation import BackedUpAgent
    from tests.test_phase3 import _setup
    from tests.test_security_events import event

    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "camera", "frigate", f"{config.entry_id}:camera:garden", config_entry=config,
        suggested_object_id="garden")
    hass.states.async_set(CAMERA, "idle", {"friendly_name": "Garden camera"})
    async_expose_entity(hass, "conversation", CAMERA, True)
    entry = await _setup(hass, instant_answers=True, security_event_evidence=True,
                         security_event_feedback=True, clip_cameras=[CAMERA],
                         voice_agent="conversation.unused_mock_provider")
    rt = entry.runtime_data
    raw = event()
    rt.security_events.ingest(raw, config)
    rt.security_events.feedback(raw["id"], "cat")
    aioclient_mock.get("http://frigate:5000/api/events", json=[raw])
    agent = er.async_get(hass).async_get_entity_id("conversation", entry.domain, f"{entry.entry_id}_voice")
    with patch.object(BackedUpAgent, "_converse", AsyncMock()) as provider:
        result = await hass.services.async_call(
            "conversation", "process", {"agent_id": agent, "text": "Has anyone been seen on the Garden camera in the last two hours?"},
            blocking=True, return_response=True, context=Context(user_id=hass_admin_user.id))
    assert result["response"]["speech"]["plain"]["speech"] == HISTORY_UNVERIFIED
    provider.assert_not_awaited()


@pytest.mark.parametrize("case", ["inside", "edge", "ongoing", "other_camera", "spot", "calendar"])
async def test_rolling_snapshot_description_spoken_only_from_exact_ended_event(hass, freezer, tmp_path, assist, case):
    """The real Assist/tool path must not pay for a description it cannot prove or speak."""
    from unittest.mock import AsyncMock
    from homeassistant.util import dt as dt_util

    turn, provider, actions, _, expose, rt = assist
    rt.options["instant_answers"] = False
    rt.security_events.options.update(security_event_evidence=True, camera_security_describe=True,
                                     clip_cameras=[CAMERA, "camera.side"])
    expose(CAMERA, "Garden camera")
    expose("camera.side", "Side camera")
    now = dt_util.utcnow().timestamp()
    camera = "camera.side" if case == "other_camera" else CAMERA
    data = {"id": "exact.rolling", "camera": camera.removeprefix("camera."), "label": "person",
            "start_time": now - (7201 if case == "edge" else 600),
            "end_time": None if case == "ongoing" else now - 550, "has_snapshot": True}
    assert rt.security_events.ingest(data)
    assert data["id"] in rt.security_events.items
    question = "Who did the garden camera see in the last 2 hours?"
    if case == "spot":
        rt.spots.set(CAMERA, "The driveway", [0.2, 0.2, 0.4, 0.4])
        question = "Who did the garden camera see on the driveway in the last 2 hours?"
    elif case == "calendar":
        question = "Who did the garden camera see yesterday?"
    photo = tmp_path / "synthetic-recorded.jpg"
    photo.write_bytes(b"synthetic fixture, not a real camera image")
    fetch = AsyncMock(return_value=("media-source://synthetic.jpg", photo))
    ai = AsyncMock(return_value={"data": "A person with a red jacket stood by the garden path."})
    with patch.object(rt.security_events, "async_snapshot", fetch), \
            patch("custom_components.sentient.security_voice.async_generate", ai):
        tool = llm.ToolInput("sentient_security_event", {"action": "describe", "event_id": data["id"], "camera": camera})
        said, _, _ = await turn(question, [tool], "It was someone in a red jacket.")
        if case == "inside":
            freezer.tick(60)
            # A second request needs its own verified window but not another
            # analysis of the very same finished snapshot.
            repeated, _, _ = await turn(question, [tool], "Another unsupported draft.")
            assert repeated == said
    if case == "inside":
        assert "The recorded snapshot description says: A person with a red jacket stood by the garden path." in said
        ai.assert_awaited_once()
        fetch.assert_awaited_once()
        assert not photo.exists()
    else:
        assert "red jacket" not in said
        ai.assert_not_awaited()
        fetch.assert_not_awaited()
    assert provider.await_count == 2 and not actions



def _rolling_description_receipt():
    return {"tool_name": "sentient_security_event", "tool_result": {
        "camera_id": CAMERA, "event_id": "exact.rolling", "label": "person",
        "source": "recorded event snapshot", "description": "Person in a red jacket.",
        "recorded_window": {"hours": 2, "since": 1000.0, "through": 8200.0, "event_start": 1100.0, "event_end": 1200.0},
    }}


@pytest.mark.parametrize("case", ["valid", "missing", "start_before", "end_after", "ongoing", "inverted", "wrong_duration",
                                  "wrong_hours", "boolean", "future", "wrong_camera", "spot", "calendar"])
def test_recorded_window_receipt_is_exact_and_typed(case):
    description = _rolling_description_receipt()
    proof = description["tool_result"]
    window = proof["recorded_window"]
    scope = {"required": True, "expected_cameras": {CAMERA}, "expected_hours": 2}
    if case == "missing":
        proof.pop("recorded_window")
    elif case == "start_before":
        window["event_start"] = 999.9
    elif case == "end_after":
        window["event_end"] = 8200.1
    elif case == "ongoing":
        window["event_end"] = None
    elif case == "inverted":
        window["event_end"] = 1099
    elif case == "wrong_duration":
        window["through"] = 8201
    elif case == "wrong_hours":
        window["hours"] = 3
    elif case == "boolean":
        window["event_start"] = True
    elif case == "future":
        window["event_end"] = float("inf")
    elif case == "wrong_camera":
        proof["camera_id"] = "camera.side"
    elif case == "spot":
        scope["expected_spots"] = {(CAMERA, "The driveway")}
    elif case == "calendar":
        scope["requires_calendar_window"] = True
    answer = checked_history_reply("Unsupported provider draft.", [description], **scope)
    assert ("Person in a red jacket." in answer) is (case == "valid")


@pytest.mark.parametrize("case", ["valid", "other_event", "empty", "different_window", "failed", "wrong_camera", "malformed", "rejected"])
def test_timed_snapshot_never_overrides_a_conflicting_history_lookup(case):
    lookup = {**EMPTY, "visits": [{"event_id": "exact.rolling", "seen": ["person"]}]}
    if case == "other_event":
        lookup["visits"][0]["event_id"] = "different.event"
    elif case == "empty":
        lookup["visits"] = []
    elif case == "different_window":
        lookup["hours"] = 3
    elif case == "failed":
        lookup = FAILURE
    elif case == "wrong_camera":
        lookup["camera_id"] = "camera.side"
    elif case == "malformed":
        lookup["visits"].append({"seen": "person"})
    elif case == "rejected":
        lookup["visits"][0]["feedback"] = {"value": "cat"}
    answer = checked_history_reply("An unverified draft.", [
        {"tool_name": "sentient_camera_activity", "tool_result": lookup}, _rolling_description_receipt(),
    ], required=True, expected_cameras={CAMERA}, expected_hours=2)
    assert ("Person in a red jacket." in answer) is (case == "valid")



@pytest.mark.parametrize("change", ["exposure", "source"])
async def test_rolling_description_withdrawn_when_scope_changes_after_paid_lookup(hass, freezer, tmp_path, assist, change):
    from unittest.mock import AsyncMock
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.util import dt as dt_util
    from tests import test_guarded_command_reply as harness

    turn, _, _, _, expose, rt = assist
    rt.options["instant_answers"] = False
    rt.security_events.options.update(security_event_evidence=True, camera_security_describe=True, clip_cameras=[CAMERA])
    config = None
    if change == "source":
        from homeassistant.helpers import entity_registry as er
        from pytest_homeassistant_custom_component.common import MockConfigEntry

        config = MockConfigEntry(domain="frigate", data={"url": "http://old-camera.invalid:5000"})
        config.add_to_hass(hass)
        registered = er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                                            config_entry=config, suggested_object_id="garden")
        assert registered.entity_id == CAMERA
    expose(CAMERA, "Garden camera")
    now = dt_util.utcnow().timestamp()
    row = rt.security_events.ingest({"id": "exact.rolling", "camera": "garden", "label": "person", "start_time": now - 100,
                                    "end_time": now - 50, "has_snapshot": True}, config)
    assert bool(row.get("origin")) == (change == "source")
    photo = tmp_path / "synthetic-recorded.jpg"
    photo.write_bytes(b"synthetic fixture")
    fetch = AsyncMock(return_value=("media-source://synthetic.jpg", photo))
    ai = AsyncMock(return_value={"data": "A person in a red jacket was visible."})
    original = harness.completion

    async def completion(reply):
        if isinstance(reply, str):  # model drafting, after the exact image lookup returned
            if config is not None:
                hass.config_entries.async_update_entry(config, data={"url": "http://replacement-camera.invalid:5000"})
            else:
                async_expose_entity(hass, "conversation", CAMERA, False)
        async for value in original(reply):
            yield value

    with patch.object(harness, "completion", completion), patch.object(rt.security_events, "async_snapshot", fetch), \
            patch("custom_components.sentient.security_voice.async_generate", ai):
        said, _, _ = await turn("Who did the garden camera see in the last 2 hours?", [llm.ToolInput("sentient_security_event", {
            "action": "describe", "event_id": "exact.rolling", "camera": CAMERA})], "A person in a red jacket was visible.")
    assert "red jacket" not in said and HISTORY_UNVERIFIED in said
    fetch.assert_awaited_once()
    ai.assert_awaited_once()
    assert not photo.exists()


@pytest.mark.parametrize("retained", [False, True])
@pytest.mark.parametrize("kind", ["future", "before_window"])
async def test_rolling_provider_history_cannot_speak_out_of_window_detection(
        hass, hass_admin_user, assist, aioclient_mock, freezer, retained, kind):
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    turn, _, actions, _, expose, rt = assist
    rt.options.update(instant_answers=False, security_event_evidence=True)
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                         config_entry=config, suggested_object_id="garden")
    expose(CAMERA, "Garden camera")
    now = dt_util.utcnow().timestamp()
    # A tolerated clock-skew event, or a track which began before the requested detector-start
    # window and ended inside it, must not be presented as a new detection in this period.
    start, end = (now + 20, now + 25) if kind == "future" else (now - 7230, now - 7190)
    raw = {"id": "outside", "label": "person", "camera": "garden", "start_time": start, "end_time": end}
    aioclient_mock.get("http://frigate:5000/api/events", json=[raw])
    with patch.object(rt.security_events, "cameras", return_value={"garden"}):
        if retained:
            rt.security_events.ingest(raw, config)
            assert "outside" in rt.security_events.items
        tools = [llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})]
        spoken, _, _ = await turn("Was anyone seen on the garden camera in the last two hours?", tools,
                                   "Someone was detected.", context=Context(user_id=hass_admin_user.id))
    assert spoken == HISTORY_UNVERIFIED
    assert not actions
    reads = [call for call in aioclient_mock.mock_calls if call[1].path == "/api/events"]
    assert len(reads) == 1 and "before" in reads[0][1].query


async def test_empty_rolling_camera_history_does_not_claim_scene_was_empty(
        hass, hass_admin_user, assist, aioclient_mock):
    from homeassistant.core import Context
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    turn, _, actions, _, expose, rt = assist
    rt.options.update(instant_answers=False, security_event_evidence=True)
    config = MockConfigEntry(domain="frigate", data={"url": "http://frigate:5000"})
    config.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:garden",
                                         config_entry=config, suggested_object_id="garden")
    expose(CAMERA, "Garden camera")
    hass.states.async_set(CAMERA, "unavailable", {"friendly_name": "Garden camera"})
    aioclient_mock.get("http://frigate:5000/api/events", json=[])
    with patch.object(rt.security_events, "cameras", return_value={"garden"}):
        tool = llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})
        spoken, _, _ = await turn("Was anyone seen on the garden camera in the last two hours?", [tool],
                                   "There was nobody at the garden.", context=Context(user_id=hass_admin_user.id))
    assert spoken == "The Garden camera returned no person detections in the last 2 hours."
    assert "saw no people" not in spoken and not actions
