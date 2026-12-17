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
