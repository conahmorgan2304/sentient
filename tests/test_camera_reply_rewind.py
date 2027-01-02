"""Run camera replies and clip lookup through HA Assist, with synthetic vision and provider rounds."""
from datetime import timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest

from homeassistant.components.camera import Image as CameraImage
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.camera_reply import (
    CAMERA_CACHED, CAMERA_CHANGED, CAMERA_FAILED, CAMERA_NO_ANSWER, CACHE_PREFIX, observation,
)
from custom_components.sentient.request_evidence import CROP_FAILED, CROP_NO_ANSWER
from custom_components.sentient.spot_questions import CAMERA_NOT_SHARED
from tests.test_guarded_command_reply import assist
from tests.test_spots import _jpeg

CAMERA = "camera.garden"
VISUAL = "What is visible on the Garden camera?"
REWIND = "Find the recorded clip from the Garden camera today"
FICTION = "There was nobody there because the camera disconnected."


def look(camera=CAMERA, question="Describe what is visible"):
    return llm.ToolInput("sentient_look", {"camera": camera, "question": question})


@pytest.fixture
def camera_home(hass, assist):
    turn, provider, _, _, _, rt = assist
    config = MockConfigEntry(domain="frigate")
    config.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("camera", "frigate", "garden", config_entry=config, suggested_object_id="garden")
    hass.states.async_set(CAMERA, "idle", {"friendly_name": "Garden camera"})
    async_expose_entity(hass, "conversation", CAMERA, True)
    return turn, provider, rt


def vision(hass, result):
    worker = AsyncMock(return_value={"data": result})

    async def generate(call):
        return await worker(call)

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return worker


@pytest.mark.parametrize("reply", [FICTION, ""])
async def test_assist_uses_the_camera_receipt_even_if_provider_prose_is_wrong_or_empty(hass, camera_home, reply):
    turn, provider, _ = camera_home
    worker = vision(hass, "A parcel is visible near the gate.")
    said, listen, cid = await turn(VISUAL, [look(), look("Garden camera")], reply)
    assert said == "A parcel is visible near the gate." and not listen
    # Ollama makes one extra completion attempt when its round ends empty.
    # The camera check is still done once and Sentient never retries the agent.
    assert provider.await_count == (2 if reply else 3)
    worker.assert_awaited_once()
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert all(getattr(entry, "content", "") != FICTION for entry in log.content)


@pytest.mark.parametrize("returned", [
    "", None, {}, ["parcel"], "UNCONFIRMED", "I can't access the camera.", "The camera is offline.",
    "I can't see any detail in this image.", "I can't see any rabbits. The camera is offline.",
    "No image was provided.", "No camera feed available.", "The snapshot is unavailable.",
])
async def test_unconfirmed_vision_never_turns_into_an_explanation(hass, camera_home, returned):
    turn, provider, _ = camera_home
    worker = vision(hass, returned)
    said, listen, _ = await turn(VISUAL, [look()], FICTION)
    assert said == CAMERA_NO_ANSWER and not listen
    assert provider.await_count == 2
    worker.assert_awaited_once()


@pytest.mark.parametrize("asked", [VISUAL, "Anything to report from the garden gate?"])
async def test_legacy_streaming_cannot_read_out_the_providers_excuse(hass, camera_home, asked):
    turn, provider, rt = camera_home
    rt.options.update(guarded_control=False, stream_voice_replies=True)
    worker = vision(hass, "")
    worker.side_effect = HomeAssistantError("service unavailable (503)")
    tts = Mock(supports_streaming_input=True)
    said, _, _ = await turn(asked, [look()], FICTION, tts=tts)
    assert said == CAMERA_NO_ANSWER and provider.await_count == 2
    worker.assert_awaited_once()
    tts.async_set_message_stream.assert_not_called()
    tts.async_set_message.assert_called_once_with(CAMERA_NO_ANSWER)


async def test_no_tool_means_no_visual_claim_but_camera_clarification_is_preserved(hass, camera_home):
    turn, provider, _ = camera_home
    worker = vision(hass, "A parcel is visible.")
    said, _, _ = await turn(VISUAL, FICTION)
    assert said == CAMERA_FAILED
    provider.assert_awaited_once()
    said, listen, _ = await turn(VISUAL, "Which camera should I check?")
    assert said == "Which camera should I check?" and listen
    worker.assert_not_awaited()


@pytest.mark.parametrize("wording", [
    "Check the back gate now.",
    "Can you check the back gate now?",
    "Could you look at the back gate right now?",
])
async def test_live_check_of_named_crop_does_not_ask_the_conversation_model(hass, camera_home, tmp_path, wording):
    turn, provider, rt = camera_home
    hass.states.async_set("camera.unnamed", "idle", {"friendly_name": object()})
    rt.options["specific_clarification"] = True
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Back gate", [0.2, 0.2, 0.8, 0.8])
    worker = vision(hass, "A parcel is visible in this image.")
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())) as snapshot:
        said, listen, _ = await turn(wording, "Someone was detected over the last hour.")
    assert said == "A parcel is visible on the camera." and not listen
    provider.assert_not_awaited()
    snapshot.assert_awaited_once()
    worker.assert_awaited_once()
    attachment, = worker.call_args.args[0].data["attachments"]
    assert attachment["media_content_id"].startswith("media-source://media_source/local/sentient/")


async def test_bad_provider_cannot_retry_or_change_a_failed_cropped_look(hass, camera_home, tmp_path):
    turn, provider, rt = camera_home
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Rabbit pen", [0.15, 0.15, 0.75, 0.75])
    worker = vision(hass, "An observation that must not be generated.")
    with patch("homeassistant.components.camera.async_get_image", new_callable=AsyncMock) as snapshot:
        snapshot.side_effect = OSError("failure in synthetic crop fixture")
        said, _, _ = await turn("What can you see at the rabbit pen?",
                                [look("wrong camera"), look()], FICTION)
    assert said == CROP_FAILED
    assert provider.await_count == 2
    assert snapshot.await_count == 2  # the existing two fetch attempts both stay inside the crop
    worker.assert_not_awaited()


@pytest.mark.parametrize("answer", ["I can't see any rabbits in this image.", "I couldn’t see any rabbits in the cropped snapshot."])
async def test_scoped_negative_crop_is_spoken_without_claiming_the_whole_area(hass, camera_home, tmp_path, answer):
    turn, provider, rt = camera_home
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Rabbit pen", [0.2, 0.2, 0.8, 0.8])
    worker = vision(hass, answer)
    with patch("homeassistant.components.camera.async_get_image", new_callable=AsyncMock) as snapshot:
        snapshot.return_value = CameraImage("image/jpeg", _jpeg())
        said, listen, _ = await turn("Can you check the rabbit pen for rabbits?", [look()], FICTION)
    assert said == answer.split(" in ")[0] + " on the camera." and not listen
    assert provider.await_count == 2
    snapshot.assert_awaited_once()
    worker.assert_awaited_once()
    attachment, = worker.call_args.args[0].data["attachments"]
    assert attachment["media_content_id"].startswith("media-source://media_source/local/sentient/")
    assert "not infer it is absent" in worker.call_args.args[0].data["instructions"]


@pytest.mark.parametrize("answer", [
    "I can't see them from this camera right now.",  # Gemini's reply to "Check on the rabbits", 17 Dec
    "I can't see the rabbits from this camera right now.",
    "I cannot see any rabbits in the pen from this camera at the moment.",
])
async def test_not_in_view_answer_the_look_asks_for_is_spoken(hass, camera_home, tmp_path, answer):
    """The look's own prompt asks for this sentence; it used to be dropped as "no usable answer"."""
    turn, _provider, rt = camera_home
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Rabbit pen", [0.2, 0.2, 0.8, 0.8])
    worker = vision(hass, answer)
    with patch("homeassistant.components.camera.async_get_image", new_callable=AsyncMock) as snapshot:
        snapshot.return_value = CameraImage("image/jpeg", _jpeg())
        said, listen, _ = await turn("Check on the rabbits for me.", [look()], FICTION)
    assert said == answer and not listen
    assert CROP_NO_ANSWER not in said
    worker.assert_awaited_once()
    assert "I can't see <what was asked about> from this camera right now." in (
        worker.call_args.args[0].data["instructions"])


@pytest.mark.parametrize("answer", [
    "I can't see them from this camera right now.",
    "I can't see it from the camera.",
    "I couldn’t see anyone from this camera just now.",
    "I can't see the hutch door from this camera right now.",
    "I can't see any rabbits on the camera.",
])
def test_observation_keeps_a_not_in_view_sentence(answer):
    assert observation(answer) == " ".join(answer.split())


@pytest.mark.parametrize("answer", [
    "I can't see anything from this camera right now.",
    "I can't see the feed from this camera right now.",
    "I can't see the image from this camera.",
    "I can't see any detail from this camera right now.",
    "I can't see the rabbits in the picture from this camera.",
    "I can't see them from this camera right now. The camera is offline.",
    "I can't see the camera.",
    "I can't access this camera right now.",
    "UNCONFIRMED",
])
def test_observation_still_drops_failures_dressed_as_not_in_view(answer):
    assert observation(answer) == ""


@pytest.mark.parametrize("change", ["access", "privacy", "outline", "age", "camera_removed"])
async def test_new_evidence_invalidated_after_vision_is_withheld(hass, camera_home, freezer, tmp_path, change):
    turn, provider, rt = camera_home
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Rabbit pen", [0.2, 0.2, 0.8, 0.8])
    worker = vision(hass, "")

    def invalidate(call):
        assert call.data["attachments"][0]["media_content_id"].startswith("media-source://media_source/local/sentient/")
        if change == "access":
            async_expose_entity(hass, "conversation", CAMERA, False)
        elif change == "privacy":
            rt.speech._guest_generation = getattr(rt.speech, "_guest_generation", 0) + 1
        elif change == "outline":
            rt.spots.set(CAMERA, "Rabbit pen", [0.3, 0.3, 0.9, 0.9])
        elif change == "age":
            freezer.tick(timedelta(seconds=65))
        else:
            hass.states.async_remove(CAMERA)
        return {"data": "A private observation."}

    worker.side_effect = invalidate
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())):
        said, _, _ = await turn("What can you see at the rabbit pen?", [look()], "A private observation.")
    assert said == (CROP_NO_ANSWER if change == "age" else CAMERA_CHANGED)
    assert provider.await_count == 2
    worker.assert_awaited_once()


async def test_cached_observation_is_past_tense_and_has_local_proof(hass, camera_home, freezer):
    turn, provider, rt = camera_home
    rt.options["look_cache_minutes"] = 3
    worker = vision(hass, "A parcel was visible at the gate.")
    said, _, _ = await turn(VISUAL, [look()], FICTION)
    assert said == "A parcel was visible at the gate."
    freezer.tick(timedelta(seconds=30))
    said, _, cid = await turn(VISUAL, [look()], "The parcel is still there.")
    assert said.startswith(CACHE_PREFIX)
    assert provider.await_count == 2
    worker.assert_awaited_once()
    proof, _, _ = await turn("How do you know?", cid=cid)
    assert proof == CAMERA_CACHED
    provider.assert_not_awaited()
    worker.assert_awaited_once()


async def test_legacy_failed_provider_after_tool_does_not_call_backup(hass, camera_home):
    turn, provider, rt = camera_home
    rt.options["guarded_control"] = False
    worker = vision(hass, "The lawn is visible.")

    async def bad_round(_):
        yield {"message": {"role": "assistant", "content": ""}, "done": False}
        raise HomeAssistantError("provider exhausted")

    # Scripted Ollama tries a second conversation round after its first round used the tool.
    from tests.test_guarded_command_reply import completion as normal_completion
    with patch("tests.test_guarded_command_reply.completion",
               side_effect=lambda reply: bad_round(reply) if reply == "fail" else normal_completion(reply)):
        said, _, _ = await turn(VISUAL, [look()], "fail")
    assert said == "The lawn is visible."
    assert provider.await_count == 2
    worker.assert_awaited_once()


@pytest.mark.parametrize("restriction", ["hidden", "read", "guest", "private"])
async def test_camera_access_is_checked_without_a_vision_call(hass, camera_home, hass_read_only_user, restriction):
    turn, provider, rt = camera_home
    worker = vision(hass, "A private observation.")
    context = Context(user_id=hass_read_only_user.id)
    if restriction == "hidden":
        async_expose_entity(hass, "conversation", CAMERA, False)
    elif restriction == "guest":
        rt.speech.guest_mode = True
    elif restriction == "private":
        rt.profiles = Mock(for_device=Mock(return_value={"private": True}))
    if restriction == "read":
        with patch.object(type(hass_read_only_user.permissions), "check_entity",
                          side_effect=lambda entity, _: entity != CAMERA):
            said, _, _ = await turn(VISUAL, [look()], FICTION, context=context)
    else:
        said, _, _ = await turn(VISUAL, [look()], FICTION, context=context)
    if restriction == "hidden":  # the one thing the person can put right, so it's said (#515)
        assert said == CAMERA_NOT_SHARED
    else:
        assert said in (CAMERA_FAILED, CAMERA_CHANGED)
    worker.assert_not_awaited()
    assert provider.await_count == 2


def clip(rt, *, event="retained", when=None, bound=True):
    rt.clipwatch.items.append({"camera": "garden", "event": event,
                               "time": (when or dt_util.utcnow()).isoformat(), "event_bound": bound,
                               "whose": "private name", "summary": "private description"})


def rewind_on(rt):
    rt.options.update(rewind_voice=True, clip_watch=True, clip_cameras=[CAMERA])


async def test_rewind_finds_one_retained_clip_without_calling_either_provider(hass, camera_home, hass_admin_user):
    turn, provider, rt = camera_home
    rewind_on(rt)
    worker = vision(hass, "Unexpected vision call")
    clip(rt)
    said, listen, _ = await turn(REWIND, context=Context(user_id=hass_admin_user.id))
    assert said.startswith("I found a clip record for Garden camera today")
    assert "Clips Watched" in said and not listen
    assert not any(secret in said for secret in ("retained", "private name", "private description", "http"))
    provider.assert_not_awaited()
    worker.assert_not_awaited()


@pytest.mark.parametrize("case", ["stale", "future", "unbound", "missing", "ambiguous_clips", "ambiguous_camera",
                                  "guest", "private", "hidden", "other_account", "multiple_sources", "read"])
async def test_rewind_ambiguity_time_and_access(hass, camera_home, hass_read_only_user, case):
    turn, provider, rt = camera_home
    rewind_on(rt)
    context = Context(user_id=hass_read_only_user.id)
    if case == "stale":
        clip(rt, when=dt_util.utcnow() - timedelta(days=4))
    elif case == "future":
        clip(rt, when=dt_util.utcnow() + timedelta(seconds=20))
    elif case == "unbound":
        clip(rt, bound=False)
    elif case != "missing":
        clip(rt)
    if case == "ambiguous_clips":
        clip(rt, event="other")
    elif case == "ambiguous_camera":
        hass.states.async_set("camera.other", "idle", {"friendly_name": "Garden camera"})
    elif case == "guest":
        rt.speech.guest_mode = True
    elif case == "private":
        rt.profiles = Mock(for_device=Mock(return_value={"private": True}))
    elif case == "hidden":
        async_expose_entity(hass, "conversation", CAMERA, False)
    elif case == "other_account":
        rt.options["page_admin_only"] = True
    elif case == "multiple_sources":
        MockConfigEntry(domain="frigate").add_to_hass(hass)
    if case == "read":
        with patch.object(type(hass_read_only_user.permissions), "check_entity",
                          side_effect=lambda entity, _: entity != CAMERA):
            said, _, _ = await turn(REWIND, context=context)
    else:
        said, _, _ = await turn(REWIND, context=context)
    assert "I found a clip record" not in said and "private" not in said
    assert ("more than one" in said) == (case == "ambiguous_clips")
    provider.assert_not_awaited()


async def test_rewind_opt_out_leaves_ordinary_history_route(hass, camera_home, hass_admin_user):
    turn, provider, rt = camera_home
    clip(rt)
    said, _, _ = await turn(REWIND, "Please choose a recording.", context=Context(user_id=hass_admin_user.id))
    assert said == "Please choose a recording."
    provider.assert_awaited_once()


@pytest.mark.parametrize("invalidate", ["exposure", "fresh_age", "cache_age"])
async def test_camera_evidence_is_rechecked_after_conversation_provider(hass, camera_home, freezer, invalidate):
    from tests.test_guarded_command_reply import completion as normal_completion

    turn, provider, rt = camera_home
    rt.options["look_cache_minutes"] = 3
    worker = vision(hass, "A parcel is visible.")
    if invalidate == "cache_age":
        await turn(VISUAL, [look()], "Normal text")

    async def reply(round_reply):
        if round_reply == FICTION:
            if invalidate == "exposure":
                async_expose_entity(hass, "conversation", CAMERA, False)
            else:
                freezer.tick(timedelta(minutes=4 if invalidate == "cache_age" else 2))
        async for chunk in normal_completion(round_reply):
            yield chunk

    with patch("tests.test_guarded_command_reply.completion", side_effect=reply):
        said, _, _ = await turn(VISUAL, [look()], FICTION)
    assert said == CAMERA_CHANGED
    assert provider.await_count == 2
    worker.assert_awaited_once()


@pytest.mark.parametrize("guarded", [True, False])
async def test_live_request_cannot_use_another_camera(hass, camera_home, guarded):
    turn, _, rt = camera_home
    rt.options.update(guarded_control=guarded, specific_clarification=False)
    hass.states.async_set("camera.side", "idle", {"friendly_name": "Side camera"})
    async_expose_entity(hass, "conversation", "camera.side", True)
    worker = vision(hass, "A bicycle is visible.")
    said, _, _ = await turn(VISUAL, [look("camera.side")], FICTION)
    assert said == CAMERA_FAILED
    worker.assert_not_awaited()


@pytest.mark.parametrize("guarded", [True, False])
@pytest.mark.parametrize("use_history", [True, False])
async def test_current_check_cannot_be_answered_from_prose_or_history(hass, camera_home, guarded, use_history):
    from custom_components.sentient.security_voice import CameraActivityTool

    turn, _, rt = camera_home
    rt.options.update(guarded_control=guarded, specific_clarification=False, stream_voice_replies=True)
    rt.security_events.options["security_event_evidence"] = True
    tts = Mock(supports_streaming_input=True)
    history = llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})
    payload = {"camera_id": CAMERA, "camera": "Garden camera", "hours": 2, "label": "person",
               "source": "Frigate event history", "visits": [{"seen": ["person"]}]}
    replies = [[history]] if use_history else []
    with patch.object(CameraActivityTool, "async_call", return_value=payload):
        said, _, _ = await turn("Could you check the garden camera right now?", *replies, FICTION, tts=tts)
    assert said == CAMERA_FAILED
    tts.async_set_message_stream.assert_not_called()


async def test_spot_alone_selects_its_camera_through_assist(hass, camera_home, tmp_path):
    turn, _, rt = camera_home
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Back gate", [0.1, 0.1, 0.7, 0.7])
    worker = vision(hass, "A parcel is visible.")
    check = llm.ToolInput("sentient_look", {"spot": "Back gate", "question": "Is there a parcel?"})
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())):
        said, _, _ = await turn("Can you see a parcel by the back gate?", [check], FICTION)
    assert said == "A parcel is visible."
    attachment, = worker.call_args.args[0].data["attachments"]
    assert attachment["media_content_id"].startswith("media-source://media_source/local/sentient/")


async def test_unavailable_camera_cannot_supply_a_current_observation(hass, camera_home):
    turn, _, _ = camera_home
    worker = vision(hass, "A stale parcel is visible.")
    hass.states.async_set(CAMERA, "unavailable", {"friendly_name": "Garden camera"})
    said, _, _ = await turn(VISUAL, [look()], FICTION)
    assert said in (CAMERA_FAILED, CAMERA_CHANGED)
    worker.assert_not_awaited()


async def test_camera_failure_uses_voice_language_even_when_dashboard_text_is_off(hass, camera_home):
    turn, _, rt = camera_home
    hass.config.language = "de"
    rt.options.update(speak_house_language=True, voice_language="it", house_language_text=False)
    worker = vision(hass, "UNCONFIRMED")
    said, _, _ = await turn(VISUAL, [look()], FICTION)
    assert said == "La verifica della telecamera non ha dato un risultato utilizzabile."
    worker.assert_awaited_once()
    assert "Italian" in worker.call_args.args[0].data["instructions"]


@pytest.mark.parametrize("guarded", [True, False])
async def test_current_gate_request_with_only_history_cannot_speak_a_detection(hass, camera_home, guarded):
    from custom_components.sentient.security_voice import CameraActivityTool

    turn, _, rt = camera_home
    rt.options.update(guarded_control=guarded, specific_clarification=False)
    rt.security_events.options["security_event_evidence"] = True
    rt.spots.set(CAMERA, "Back gate", [0.1, 0.1, 0.8, 0.8])
    history = llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})
    payload = {"camera_id": CAMERA, "hours": 2, "label": "person",
               "source": "Frigate event history", "visits": [{"seen": ["person"]}]}
    with patch.object(CameraActivityTool, "async_call", return_value=payload):
        said, _, _ = await turn("Check the back gate now.", [history], "There's somebody at the gate.")
    assert said == CAMERA_FAILED


async def test_polite_drive_request_still_needs_a_crop(hass, camera_home):
    turn, _, rt = camera_home
    rt.options.update(specific_clarification=False)
    worker = vision(hass, "No cars.")
    said, _, _ = await turn("Could you check the driveway right now?", [look()], FICTION)
    assert said == CROP_FAILED
    worker.assert_not_awaited()


async def test_same_speaker_switches_from_yesterdays_front_door_events_to_now(
    hass, camera_home, hass_admin_user, freezer,
):
    from custom_components.sentient.security_voice import yesterday_window

    turn, provider, rt = camera_home
    rt.options.update(instant_answers=True, specific_clarification=False)
    rt.security_events.options["security_event_evidence"] = True
    front = "camera.front_door"
    hass.states.async_set(front, "idle", {"friendly_name": "Front door camera"})
    async_expose_entity(hass, "conversation", front, True)
    worker = vision(hass, "A parcel is beside the door.")
    context = Context(user_id=hass_admin_user.id)
    start, end = yesterday_window(dt_util.now())
    with (patch.object(rt.security_events, "cameras", return_value={"front_door"}),
          patch.object(rt.security_events, "async_activity", return_value=([], "Frigate event history")) as read):
        past, _, cid = await turn("Was anyone seen on the front door camera yesterday?", context=context)
        assert past == "Frigate returned no person detections for Front door camera yesterday."
        provider.assert_not_awaited()
        worker.assert_not_awaited()
        now, _, _ = await turn("Could you check the front door camera now?", [look(front)], FICTION,
                               context=Context(user_id=hass_admin_user.id), cid=cid)
        read.assert_awaited_once_with(front, start, "person", before=end)
    assert now == "A parcel is beside the door."
    worker.assert_awaited_once()
    assert worker.call_args.args[0].data["attachments"][0]["media_content_id"] == f"media-source://camera/{front}"


@pytest.mark.parametrize("first", ["history", "other"])
async def test_provider_can_correct_the_camera_tool_without_fetching_the_wrong_view(hass, camera_home, first):
    turn, provider, rt = camera_home
    rt.options.update(specific_clarification=False)
    rt.security_events.options["security_event_evidence"] = True
    hass.states.async_set("camera.side", "idle", {"friendly_name": "Side camera"})
    async_expose_entity(hass, "conversation", "camera.side", True)
    worker = vision(hass, "A bicycle is visible.")
    wrong = (llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})
             if first == "history" else look("camera.side"))
    with (patch.object(rt.security_events, "cameras", return_value={"garden"}),
          patch.object(rt.security_events, "async_activity", return_value=([], "Frigate event history")) as history):
        said, _, _ = await turn("Check the garden camera now.", [wrong], [look()], FICTION)
    assert said == "A bicycle is visible."
    history.assert_not_awaited()
    worker.assert_awaited_once()
    assert provider.await_count == 3


async def test_primary_camera_name_wins_over_doorbells_duplicate_alias(hass, camera_home):
    turn, provider, rt = camera_home
    rt.options["specific_clarification"] = True
    reg = er.async_get(hass)
    cfg = MockConfigEntry(domain="frigate")
    cfg.add_to_hass(hass)
    for name, label in (("frontdoor", "Front door camera"), ("front_door_doorbell", "Front Door Doorbell")):
        camera = reg.async_get_or_create("camera", "frigate", f"{cfg.entry_id}:camera:{name}",
                                         config_entry=cfg, suggested_object_id=name)
        reg.async_update_entity(camera.entity_id, aliases={"front door camera", "doorbell"})
        hass.states.async_set(camera.entity_id, "idle", {"friendly_name": label})
        async_expose_entity(hass, "conversation", camera.entity_id, True)
    worker = vision(hass, "The path is empty.")
    from custom_components.sentient.security_voice import camera_named, named_history_cameras

    assert camera_named(hass, "doorbell") is None
    assert camera_named(hass, "front door camera") == "camera.frontdoor"
    assert named_history_cameras(hass, "Could you check the front door camera now?") == {"camera.frontdoor"}
    said, _, _ = await turn("Could you check the front door camera now?")
    assert said == "The path is empty."
    provider.assert_not_awaited()
    worker.assert_awaited_once()
    assert worker.call_args.args[0].data["attachments"][0]["media_content_id"] == "media-source://camera/camera.frontdoor"


@pytest.mark.parametrize("wording,answer,expected", [
    ("Check the drive", "The view shows the interior of a car, including the steering wheel.", CROP_NO_ANSWER),
    ("How many cars are on the drive right now?", "A black SUV belonging to someone.", CROP_NO_ANSWER),
    ("How many cars are on the drive right now?", "One black SUV is visible.", "One black SUV is visible."),
    ("Can you see the rabbits in their pen right now?", "I can't see the rabbits from this camera right now.",
     "I can't see the rabbits from this camera right now."),
])
async def test_spot_queries_are_fresh_cropped_and_do_not_include_owner_context(
        hass, camera_home, tmp_path, wording, answer, expected):
    turn, provider, rt = camera_home
    rt.options.update(specific_clarification=True, known_cars="A person: black SUV")
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "The drive", [0.2, 0.2, 0.8, 0.8])
    rt.spots.set(CAMERA, "Rabbit pen", [0.1, 0.1, 0.4, 0.4])
    worker = vision(hass, answer)
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())) as snapshot:
        said, _, _ = await turn(wording)
    assert said == expected
    snapshot.assert_awaited_once()
    provider.assert_not_awaited()
    worker.assert_awaited_once()
    ai_input = worker.call_args.args[0].data
    assert "A person: black SUV" not in ai_input["instructions"]
    assert "local/sentient/" in ai_input["attachments"][0]["media_content_id"]


@pytest.mark.parametrize("question", ["Could you check the doorbell now?", "Check the Front Door Doorbell camera now"])
async def test_configured_doorbell_is_not_a_history_request(hass, camera_home, question):
    turn, provider, rt = camera_home
    rt.options.update(specific_clarification=True, door_camera="camera.doorbell")
    registry = er.async_get(hass)
    cfg = MockConfigEntry(domain="frigate")
    cfg.add_to_hass(hass)
    for name, label in (("frontdoor", "Front door camera"), ("doorbell", "Front Door Doorbell")):
        entry = registry.async_get_or_create("camera", "frigate", f"{cfg.entry_id}:camera:{name}",
                                             config_entry=cfg, suggested_object_id=name)
        registry.async_update_entity(entry.entity_id, aliases={"doorbell", "front door camera"})
        hass.states.async_set(entry.entity_id, "idle", {"friendly_name": label})
        async_expose_entity(hass, "conversation", entry.entity_id, True)
    worker = vision(hass, "A path is visible.")
    said, _, _ = await turn(question)
    assert said == "A path is visible."
    worker.assert_awaited_once()
    assert worker.call_args.args[0].data["attachments"][0]["media_content_id"] == "media-source://camera/camera.doorbell"
    provider.assert_not_awaited()


@pytest.mark.parametrize("change", ["registry", "frigate_url", "privacy"])
async def test_cached_camera_observation_does_not_cross_source_or_privacy_change(hass, camera_home, freezer, change):
    turn, _, rt = camera_home
    rt.options["look_cache_minutes"] = 3
    registry = er.async_get(hass)
    config = hass.config_entries.async_entries("frigate")[0]
    hass.config_entries.async_update_entry(config, data={"url": "http://old-frigate.invalid"})
    old = registry.async_get(CAMERA)
    registry.async_update_entity(CAMERA, new_unique_id=f"{config.entry_id}:camera:garden")
    worker = vision(hass, "A parcel is visible.")
    assert (await turn(VISUAL, [look()], FICTION))[0] == "A parcel is visible."
    freezer.tick(timedelta(seconds=10))
    # Same source reuses the previous observation rather than paying again.
    assert (await turn(VISUAL, [look()], FICTION))[0].startswith(CACHE_PREFIX)
    worker.assert_awaited_once()
    if change == "registry":
        registry.async_remove(CAMERA)
        hass.states.async_remove(CAMERA)
        replacement = registry.async_get_or_create("camera", "frigate", f"{config.entry_id}:camera:replacement",
                                                   config_entry=config, suggested_object_id="garden")
        assert replacement.entity_id == CAMERA and replacement.id != old.id
        hass.states.async_set(CAMERA, "idle", {"friendly_name": "Garden camera"})
        async_expose_entity(hass, "conversation", CAMERA, True)
    elif change == "frigate_url":
        hass.config_entries.async_update_entry(config, data={"url": "http://new-frigate.invalid"})
    else:
        rt.speech._guest_generation = getattr(rt.speech, "_guest_generation", 0) + 1
    worker.return_value = {"data": "A bicycle is visible."}
    assert (await turn(VISUAL, [look()], FICTION))[0] == "A bicycle is visible."
    assert worker.await_count == 2


@pytest.mark.parametrize("when", ["vision", "provider"])
async def test_frigate_source_change_withdraws_observation_during_assist(hass, camera_home, when):
    from tests.test_guarded_command_reply import completion as normal_completion

    turn, _, _ = camera_home
    config = hass.config_entries.async_entries("frigate")[0]
    registry = er.async_get(hass)
    registry.async_update_entity(CAMERA, new_unique_id=f"{config.entry_id}:camera:garden")
    hass.config_entries.async_update_entry(config, data={"url": "http://old-frigate.invalid"})
    worker = vision(hass, "A parcel is visible.")

    def replace_source():
        hass.config_entries.async_update_entry(config, data={"url": "http://new-frigate.invalid"})

    async def generate(_call):
        if when == "vision":
            replace_source()
        return {"data": "A parcel is visible."}

    async def reply(round_reply):
        if when == "provider" and round_reply == FICTION:
            replace_source()
        async for chunk in normal_completion(round_reply):
            yield chunk

    worker.side_effect = generate
    with patch("tests.test_guarded_command_reply.completion", side_effect=reply):
        assert (await turn(VISUAL, [look()], FICTION))[0] == CAMERA_CHANGED
    worker.assert_awaited_once()


@pytest.mark.parametrize("wording", [
    "Check the garden and shed camera. Tell me what you see.",
    "Check the garden and shed cameras",
    "Could you please look at the garden camera and the shed camera right now?",
])
@pytest.mark.parametrize("clarification", [True, False])
async def test_explicit_multi_camera_live_inspection_uses_each_own_receipt(
    hass, camera_home, wording, clarification,
):
    turn, provider, rt = camera_home
    rt.options["specific_clarification"] = clarification
    shed = "camera.shed"
    hass.states.async_set(shed, "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", shed, True)
    worker = vision(hass, "")
    worker.side_effect = [{"data": "A slide is visible."}, {"data": "A gate is visible."}]
    said, listen, _ = await turn(wording, FICTION)
    assert said == "Garden camera: A slide is visible. Shed camera: A gate is visible."
    assert not listen
    provider.assert_not_awaited()
    assert [call.args[0].data["attachments"][0]["media_content_id"] for call in worker.await_args_list] == [
        "media-source://camera/camera.garden", "media-source://camera/camera.shed",
    ]


async def test_explicit_multi_camera_failure_is_attributed_not_replaced_with_history(hass, camera_home):
    turn, provider, rt = camera_home
    rt.options["specific_clarification"] = True
    shed = "camera.shed"
    hass.states.async_set(shed, "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", shed, True)
    worker = vision(hass, "")
    worker.side_effect = [{"data": "A slide is visible."}, {"data": "UNCONFIRMED"}]
    said, _, _ = await turn("Check the garden and shed camera. Tell me what you see.", FICTION)
    assert said == f"Garden camera: A slide is visible. Shed camera: {CAMERA_NO_ANSWER}"
    provider.assert_not_awaited()
    assert worker.await_count == 2


async def test_explicit_multi_camera_never_fetches_unexposed_view(hass, camera_home):
    turn, provider, rt = camera_home
    rt.options["specific_clarification"] = True
    hass.states.async_set("camera.shed", "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", "camera.shed", False)
    worker = vision(hass, "A slide is visible.")
    said, _, _ = await turn("Check the garden and shed camera", FICTION)
    assert said == f"Garden camera: A slide is visible. Shed camera: {CAMERA_CHANGED}"
    worker.assert_awaited_once()
    provider.assert_not_awaited()


@pytest.mark.parametrize("wording", [
    "Check whether anyone was seen on the garden and shed camera yesterday",
    "Check the garden camera and turn off the shed light",
    "Check the garden camera or shed camera",
])
def test_multi_camera_grammar_does_not_take_history_actions_or_alternatives(wording):
    from custom_components.sentient.clarification import multi_camera_targets

    assert not multi_camera_targets(wording)


async def test_explicit_multi_camera_does_not_widen_a_named_outline(hass, camera_home):
    turn, provider, rt = camera_home
    rt.options["specific_clarification"] = True
    hass.states.async_set("camera.shed", "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", "camera.shed", True)
    rt.spots.set(CAMERA, "Garden", [0.2, 0.2, 0.8, 0.8])
    worker = vision(hass, "A slide is visible.")
    said, listen, _ = await turn("Check the garden and shed camera", FICTION)
    assert said == "Which camera do you mean?" and listen
    worker.assert_not_awaited()
    provider.assert_not_awaited()


async def test_legacy_multi_camera_history_result_is_not_live_evidence(hass, camera_home):
    from custom_components.sentient.security_voice import CameraActivityTool

    turn, _, rt = camera_home
    rt.options.update(guarded_control=False, conversation_sessions=False, specific_clarification=False)
    rt.security_events.options["security_event_evidence"] = True
    hass.states.async_set("camera.shed", "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", "camera.shed", True)
    history = llm.ToolInput("sentient_camera_activity", {"camera": CAMERA, "hours": 2, "label": "person"})
    payload = {"camera_id": CAMERA, "hours": 2, "label": "person",
               "source": "Frigate event history", "visits": [{"seen": ["person"]}]}
    with patch.object(CameraActivityTool, "async_call", return_value=payload):
        said, _, _ = await turn("Check the garden and shed camera. Tell me what you see.",
                                [history], "There is someone in the garden.")
    assert said == CAMERA_FAILED


async def test_camera_follow_up_keeps_the_scope_and_uses_fresh_images(hass, camera_home):
    turn, provider, rt = camera_home
    rt.options.update(specific_clarification=True, contextual_followups=True)
    shed = "camera.shed"
    hass.states.async_set(shed, "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", shed, True)
    worker = vision(hass, "")
    worker.side_effect = [{"data": text} for text in (
        "A bike is visible.", "A gate is visible.", "A bench is visible.", "A spool is visible.",
        "A wheel is visible.",
    )]
    _, _, cid = await turn("Check the garden and shed cameras", FICTION)
    said, _, cid = await turn("Check them again", FICTION, cid=cid)
    assert said == "Garden camera: A bench is visible. Shed camera: A spool is visible."
    provider.assert_not_awaited()
    said, _, _ = await turn("What about the shed camera?", FICTION, cid=cid)
    assert said == "A wheel is visible."
    provider.assert_not_awaited()
    assert [call.args[0].data["attachments"][0]["media_content_id"] for call in worker.await_args_list] == [
        "media-source://camera/" + eid for eid in (CAMERA, shed, CAMERA, shed, shed)
    ]


@pytest.mark.parametrize("direct", [False, True])
async def test_camera_history_rechecks_the_requested_window_on_each_feed(hass, camera_home, hass_admin_user, direct):
    from custom_components.sentient.security_voice import HISTORY_UNVERIFIED, yesterday_window

    turn, provider, rt = camera_home
    rt.options.update(specific_clarification=True, contextual_followups=True, instant_answers=True)
    rt.security_events.options["security_event_evidence"] = True
    shed = "camera.shed"
    hass.states.async_set(shed, "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", shed, True)
    worker = vision(hass, "An empty path is visible.")
    context = Context(user_id=hass_admin_user.id)
    cid = None
    if not direct:
        _, _, cid = await turn("Check the garden and shed cameras", FICTION, context=context)
        said, listen, _ = await turn("Was anyone there earlier?", FICTION, cid=cid, context=context)
        assert said == "Which time or occurrence do you mean?" and listen
        provider.assert_not_awaited()
    activity = AsyncMock(side_effect=[([{"labels": ["person"]}], "Frigate event history"), (None, None),
                                     ([], "Frigate event history"), ([], "Frigate event history")])
    with patch.object(rt.security_events, "cameras", return_value={"garden", "shed"}), \
            patch.object(rt.security_events, "async_activity", activity):
        question = "Was anyone seen on the garden and shed cameras yesterday?" if direct else "Yesterday"
        said, listen, cid = await turn(question, FICTION, cid=cid, context=context)
        assert "Garden camera recorded a person detection yesterday." in said
        assert f"Shed camera: {HISTORY_UNVERIFIED}" in said and not listen
        provider.assert_not_awaited()
        checked = activity.await_args_list
        assert [entry.args for entry in checked] == [
            (entity, yesterday_window(dt_util.now())[0], "person") for entity in (CAMERA, shed)
        ]
        assert {entry.kwargs["before"] for entry in checked} == {yesterday_window(dt_util.now())[1]}
        said, _, cid = await turn("What about in the last two hours?", FICTION, cid=cid, context=context)
        assert "Garden camera in the last 2 hours" in said and "Shed camera in the last 2 hours" in said
        provider.assert_not_awaited()
        checked = activity.await_args_list[-2:]
        assert {entry.kwargs["before"] for entry in checked} == {checked[0].kwargs["before"]}
        assert [entry.kwargs["before"] - entry.args[1] for entry in checked] == [7200, 7200]
        said, _, _ = await turn("What did they look like?", FICTION, cid=cid, context=context)
        assert said == HISTORY_UNVERIFIED
        provider.assert_not_awaited()
        assert activity.await_count == 4
    assert worker.await_count == (0 if direct else 2)


@pytest.mark.parametrize("change", ["exposure", "privacy", "device", "user", "unrelated"])
async def test_camera_follow_up_rechecks_access_and_scope(hass, camera_home, hass_admin_user, change):
    turn, _, rt = camera_home
    rt.options.update(specific_clarification=True, contextual_followups=True)
    shed = "camera.shed"
    hass.states.async_set(shed, "idle", {"friendly_name": "Shed camera"})
    async_expose_entity(hass, "conversation", shed, True)
    worker = vision(hass, "A wheel is visible.")
    _, _, cid = await turn("Check the garden and shed cameras", FICTION)
    extra = {}
    if change == "exposure":
        async_expose_entity(hass, "conversation", shed, False)
    elif change == "privacy":
        rt.speech._privacy_generation += 1
    elif change == "device":
        extra["device"] = "different_speaker"
    elif change == "user":
        extra["context"] = Context(user_id=hass_admin_user.id)
    else:
        await turn("What is a lunar eclipse?", "The moon passes into Earth's shadow.", cid=cid)
    said, _, _ = await turn("Check them again", "Which ones?", cid=cid, **extra)
    assert "A wheel" not in said
    if change in ("exposure", "privacy"):
        assert said == CAMERA_CHANGED
    assert worker.await_count == 2


async def test_camera_follow_up_does_not_turn_a_drawn_spot_into_a_full_view(hass, camera_home, hass_admin_user, tmp_path):
    from custom_components.sentient.security_voice import HISTORY_UNVERIFIED

    turn, provider, rt = camera_home
    rt.options.update(specific_clarification=True, contextual_followups=True)
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Patio", [0.2, 0.2, 0.8, 0.8])
    worker = vision(hass, {"answer": "A chair is visible."})
    context = Context(user_id=hass_admin_user.id)
    with patch("homeassistant.components.camera.async_get_image", return_value=CameraImage("image/jpeg", _jpeg())) as image:
        _, _, cid = await turn("Check the patio", FICTION, context=context)
        said, _, cid = await turn("Check it again", FICTION, cid=cid, context=context)
    assert "A chair is visible" in said
    assert image.await_count == worker.await_count == 2
    assert all(call.args[0].data["attachments"][0]["media_content_id"].startswith("media-source://media_source/local/sentient/")
               for call in worker.await_args_list)
    said, _, _ = await turn("Was anyone there yesterday?", FICTION, cid=cid, context=context)
    assert said == HISTORY_UNVERIFIED and worker.await_count == 2
    provider.assert_not_awaited()
