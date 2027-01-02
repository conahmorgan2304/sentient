"""Synthetic Assist calls through the camera tool and the direct drawn-spot route."""
from io import BytesIO
from unittest.mock import Mock, patch

import pytest
from PIL import Image, ImageDraw

from homeassistant.components.camera import Image as CameraImage
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import llm

from custom_components.sentient.camera_reply import CAMERA_CHANGED, CACHE_PREFIX
from custom_components.sentient.drive import NO_VEHICLES, VEHICLE_CLARIFY, VEHICLE_MATCH, VEHICLE_NOT_VERIFIED
from custom_components.sentient.reliability import tool_payload
from custom_components.sentient.request_evidence import CROP_CACHED, CROP_FAILED, CROP_FRESH, CROP_NO_ANSWER
from custom_components.sentient.spot_questions import CAMERA_NOT_SHARED
from tests.test_camera_reply_rewind import CAMERA, camera_home, look, vision  # noqa: F401
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_spot_questions import ask
from tests.test_spots import _jpeg


ASKED = "Is Indra's car on the drive?"
OTHER = "camera.off_crop"
PROVIDER_QUESTION = "What can you see? Describe anyone or any animal there."
MASK_PREFIX = "media-source://media_source/local/sentient/"


@pytest.fixture
def parking(hass, camera_home, tmp_path):  # noqa: F811
    turn, provider, rt = camera_home
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.options["known_cars"] = "Indra: silver estate\nRowan: red van"
    rt.options["drive_spot"] = "Amber Bay"
    rt.spots.set(CAMERA, "Amber Bay", [0, 0, 1, 1],
                 points=[[0.5, 0.5], [1, 0.5], [1, 1], [0.5, 1]])
    hass.states.async_set(OTHER, "idle", {"friendly_name": "Other camera"})
    async_expose_entity(hass, "conversation", OTHER, True)
    return turn, provider, rt


def snapshot(content=None):
    return patch("homeassistant.components.camera.async_get_image",
                 return_value=CameraImage("image/jpeg", content or _jpeg()))


def calls_for(hass, cid, name):
    return [tool_payload(item.as_dict()) for item in hass.data[DATA_CHAT_LOGS][cid].content
            if item.role == "tool_result" and item.tool_name == name]


@pytest.mark.parametrize("asked", [
    "Is Ingrid's car pop on the drive?",
    "Is Indra's car pop on the drive?",
    "Is Ingrid's car on the drive?",
    "Is my car in Amber Bay?",
])
async def test_misheard_or_ambiguous_owner_never_falls_back(hass, parking, asked):
    turn, provider, _ = parking
    worker = vision(hass, {"cars": 1, "description": "silver estate"})
    with snapshot() as camera:
        said, _, _ = await turn(asked, [look(question=PROVIDER_QUESTION)], [look(question="Is there a car?")],
                                [llm.ToolInput("frigate_query", {"camera": OTHER, "label": "car"})],
                                "There are cars on the full camera view.")
    assert said == VEHICLE_CLARIFY
    provider.assert_not_awaited()
    worker.assert_not_awaited()
    camera.assert_not_awaited()


async def test_owner_observation_retries_empty_using_only_the_exact_crop(hass, parking, tmp_path):
    turn, provider, rt = parking
    original = Image.new("RGB", (400, 200), (45, 45, 45))
    road = ImageDraw.Draw(original)
    road.rectangle((200, 100, 399, 199), fill=(190, 190, 190))
    # A red toy car just outside the outline but inside the bounding crop's context margin.
    road.polygon([(178, 90), (181, 90), (184, 87), (194, 87), (197, 90), (199, 90),
                  (199, 98), (178, 98)], fill=(220, 20, 20))
    road.ellipse((181, 95, 185, 99), fill=(15, 15, 15))
    road.ellipse((193, 95, 197, 99), fill=(15, 15, 15))
    buffer = BytesIO()
    original.save(buffer, "JPEG")
    worker = vision(hass, None)
    worker.side_effect = [{"data": " \n "}, {"data": {"cars": 1, "description": "silver estate"}}]
    with snapshot(buffer.getvalue()) as camera:
        said, _, cid = await turn(ASKED, [look(OTHER, PROVIDER_QUESTION)], "Cars are visible elsewhere.")
    assert said == VEHICLE_MATCH
    assert {row["evidence_detail"] for row in rt.timeline.since(1, ["drive_check"], 5)} == {CROP_FRESH}
    assert (await turn("How do you know?", cid=cid))[0] == CROP_FRESH
    camera.assert_awaited_once()
    assert camera.call_args.args[1] == CAMERA
    provider.assert_not_awaited()
    assert worker.await_count == 2
    ids = []
    for call in worker.await_args_list:
        data = call.args[0].data
        sent = repr(data)
        assert not any(private in sent for private in ("Indra", "Rowan", "silver estate", "red van", PROVIDER_QUESTION))
        media_id = data["attachments"][0]["media_content_id"]
        assert media_id.startswith(MASK_PREFIX)
        ids.append(media_id)
    assert ids[0] == ids[1]
    with Image.open(tmp_path / "sentient" / ids[0].rsplit("/", 1)[-1]) as delivered:
        assert max(delivered.getpixel((14, 5))) < 10
        assert min(delivered.getpixel((delivered.width - 20, delivered.height - 20))) > 170


@pytest.mark.parametrize("response, expected", [
    ({"cars": 0, "description": ""}, NO_VEHICLES),
    ({"cars": 1, "description": "silver or grey estate"}, VEHICLE_NOT_VERIFIED),
    ({"cars": 2, "description": "silver estate, silver estate"}, VEHICLE_NOT_VERIFIED),
    ({"cars": 1, "description": "red van"}, VEHICLE_NOT_VERIFIED),
    ({"cars": 0, "description": "silver estate"}, CROP_NO_ANSWER),
    ({"cars": -1}, CROP_NO_ANSWER),
    ({"cars": 1.5}, CROP_NO_ANSWER),
    ({"cars": 0, "unsure": True}, CROP_NO_ANSWER),
])
async def test_vehicle_answers_report_only_usable_visible_evidence(hass, parking, response, expected):
    turn, provider, _ = parking
    worker = vision(hass, response)
    with snapshot():
        said, _, _ = await turn(ASKED)
    assert said == expected
    provider.assert_not_awaited()
    worker.assert_awaited_once()


@pytest.mark.parametrize("restriction,expected", [
    ("guest", CAMERA_CHANGED), ("private", CAMERA_CHANGED), ("hidden", CAMERA_NOT_SHARED),
    ("satellite", CAMERA_CHANGED), ("missing", CROP_FAILED), ("fetch", CROP_FAILED),
])
async def test_restricted_or_failed_crop_never_sends_another_camera(hass, parking, restriction, expected):
    turn, provider, rt = parking
    satellite = None
    if restriction == "guest":
        rt.speech.guest_mode = True
    elif restriction == "private":
        rt.profiles = Mock(for_device=Mock(return_value={"private": True}))
    elif restriction == "satellite":
        satellite = "assist_satellite.synthetic"
        rt.profiles = Mock(for_device=Mock(return_value={}), for_speaker=Mock(return_value={"private": True}))
    elif restriction == "hidden":
        async_expose_entity(hass, "conversation", CAMERA, False)
    elif restriction == "missing":
        rt.spots.forget("Amber Bay")
    worker = vision(hass, {"cars": 1, "description": "silver estate"})
    with patch("homeassistant.components.camera.async_get_image", side_effect=HomeAssistantError("synthetic")) as fetch:
        said, _, _ = await turn(ASKED, [look(OTHER)], "There are cars on that camera.", satellite=satellite)
    assert said == expected
    if restriction == "fetch":
        assert fetch.await_count == 2  # existing snapshot failure handling only
        assert {call.args[1] for call in fetch.await_args_list} == {CAMERA}
    else:
        fetch.assert_not_awaited()
    provider.assert_not_awaited()
    worker.assert_not_awaited()


async def test_missing_outline_blocks_full_camera_fallback_for_a_non_owner_question(hass, parking):
    turn, provider, rt = parking
    rt.spots.forget("Amber Bay")
    worker = vision(hass, "A car is visible on the full view.")
    said, _, _ = await turn("Is there a car on the drive?", [look(OTHER)], "Yes, there is a car.")
    assert said == CROP_FAILED
    provider.assert_not_awaited()
    worker.assert_not_awaited()


async def test_dashboard_uses_the_same_owner_check(hass, parking, hass_ws_client):
    _, _, rt = parking
    async_expose_entity(hass, "conversation", CAMERA, False)
    client = await hass_ws_client(hass)
    worker = vision(hass, {"cars": 1, "description": "silver estate"})
    with snapshot():
        result = (await ask(client, text=ASKED))["result"]
    assert result["answer"] == VEHICLE_MATCH
    worker.assert_awaited_once()
    rt.speech.guest_mode = True
    assert (await ask(client, text=ASKED))["result"]["answer"] == CAMERA_CHANGED
    worker.assert_awaited_once()


@pytest.mark.parametrize("change", ["privacy", "outline", "exposure", "delay"])
async def test_empty_response_does_not_retry_after_invalidation_or_delay(hass, parking, freezer, change):
    turn, _, rt = parking
    worker = vision(hass, None)

    def invalidate(_call):
        if change == "privacy":
            rt.speech._guest_generation = getattr(rt.speech, "_guest_generation", 0) + 1
        elif change == "outline":
            rt.spots.set(CAMERA, "Amber Bay", [0.1, 0.1, 0.9, 0.9])
        elif change == "exposure":
            async_expose_entity(hass, "conversation", CAMERA, False)
        else:
            freezer.tick(9)
        return {"data": ""}

    worker.side_effect = invalidate
    with snapshot():
        said, _, _ = await turn(ASKED)
    assert said == (CROP_NO_ANSWER if change == "delay" else CAMERA_CHANGED)
    worker.assert_awaited_once()


async def test_empty_response_after_configured_provider_failover_does_not_add_a_call(hass, parking):
    turn, provider, rt = parking
    primary, backup = "ai_task.synthetic_primary", "ai_task.synthetic_backup"
    hass.states.async_set(backup, "idle")
    rt.options.update(ai_task_entity=primary, backup_ai_task=backup)
    worker = vision(hass, None)
    worker.side_effect = [HomeAssistantError("synthetic provider unavailable"), {"data": " "}]
    with snapshot() as fetch:
        said, _, _ = await turn(ASKED)
    assert said == CROP_NO_ANSWER
    provider.assert_not_awaited()
    fetch.assert_awaited_once()
    assert [call.args[0].data["entity_id"] for call in worker.await_args_list] == [primary, backup]
    assert worker.await_args_list[0].args[0].data["attachments"] == worker.await_args_list[1].args[0].data["attachments"]


@pytest.mark.parametrize("provider_answer", ["", " \n\t ", "UNCONFIRMED", "No usable interpretation"])
async def test_named_spot_tool_preserves_question_and_reports_no_success(hass, parking, provider_answer):
    turn, _, _ = parking
    worker = vision(hass, provider_answer)
    asked = "Describe whether a car is parked in Amber Bay."
    with snapshot() as fetch:
        said, _, cid = await turn(asked, [look(OTHER, PROVIDER_QUESTION)], [look(OTHER, "Is a car there?")],
                                  "The other camera shows cars parked there.")
    assert said == CROP_NO_ANSWER
    fetch.assert_awaited_once()
    assert fetch.call_args.args[1] == CAMERA
    assert worker.await_count == (2 if not provider_answer.strip() else 1)
    assert all(asked in call.args[0].data["instructions"] for call in worker.await_args_list)
    results = calls_for(hass, cid, "sentient_look")
    assert len(results) == 2
    assert results[0] == {"error": CROP_NO_ANSWER}
    assert "already a camera check" in results[1]["error"]


async def test_missing_tool_arguments_still_work_when_the_user_named_one_spot(hass, parking):
    turn, _, _ = parking
    worker = vision(hass, "One silver estate is visible.")
    asked = "Describe whether a car is parked in Amber Bay."
    with snapshot() as fetch:
        said, _, _ = await turn(asked, [llm.ToolInput("sentient_look", {})], "A guess from the provider.")
    assert said == "One silver estate is visible."
    assert fetch.call_args.args[1] == CAMERA
    worker.assert_awaited_once()
    assert asked in worker.call_args.args[0].data["instructions"]


async def test_rephrased_owner_question_is_not_delegated_to_freeform_vision(hass, parking):
    turn, provider, _ = parking
    worker = vision(hass, "Yes, that is Indra's car.")
    with snapshot() as fetch:
        said, _, _ = await turn("Does Indra’s silver estate car appear in Amber Bay?", [look()], "Yes, it's there.")
    assert said == VEHICLE_CLARIFY
    provider.assert_not_awaited()
    fetch.assert_not_awaited()
    worker.assert_not_awaited()


@pytest.mark.parametrize("order", [("Amber Bay", "East Walk"), ("East Walk", "Amber Bay")])
@pytest.mark.parametrize("same_result", [False, True])
async def test_two_named_crops_on_one_camera_are_distinct_checks(hass, parking, order, same_result):
    turn, _, rt = parking
    rt.spots.set(CAMERA, "East Walk", [0.1, 0.1, 0.4, 0.5], aliases="Side Walk")
    worker = vision(hass, "")

    async def answer(call):
        instructions = call.data["instructions"]
        if 'drawn spot "Amber Bay"' in instructions:
            return {"data": "No person is visible." if same_result else "One car is visible."}
        assert 'drawn spot "East Walk"' in instructions
        return {"data": "No person is visible." if same_result else "One parcel is visible."}

    worker.side_effect = answer

    def check(spot):
        return llm.ToolInput("sentient_look", {"spot": spot, "question": PROVIDER_QUESTION})

    asked = "Describe the car in Amber Bay and the parcel by East Walk."
    with snapshot() as fetch:
        said, _, cid = await turn(asked, [look(), *(check(name) for name in order), check("Side Walk")],
                                  "The parcel is beside a car.")
    expected = ("Amber Bay: No person is visible. East Walk: No person is visible." if same_result
                else "Amber Bay: One car is visible. East Walk: One parcel is visible.")
    assert said == expected
    assert fetch.await_count == worker.await_count == 2
    for call in worker.await_args_list:
        assert asked in call.args[0].data["instructions"]
        assert call.args[0].data["attachments"][0]["media_content_id"].startswith(MASK_PREFIX)
    results = calls_for(hass, cid, "sentient_look")
    assert len(results) == 4 and sum("error" in result for result in results) == 2


async def test_recent_exact_drive_record_can_answer_with_its_age_and_will_not_outlive_it(hass, parking, freezer):
    turn, provider, rt = parking
    worker = vision(hass, {"cars": 1, "description": "silver estate"})
    with snapshot():
        await rt.drive.async_check(force=True)
        worker.assert_awaited_once()
        worker.reset_mock()
        said, _, cid = await turn(ASKED)
        assert said == CACHE_PREFIX + VEHICLE_MATCH
        assert (await turn("How do you know?", cid=cid))[0] == CROP_CACHED
        worker.assert_not_awaited()
        freezer.tick(61)
        assert (await turn(ASKED))[0] == VEHICLE_MATCH
        provider.assert_not_awaited()
        worker.assert_awaited_once()


async def test_unsure_background_drive_check_never_records_fresh_crop_proof(hass, parking):
    _, _, rt = parking
    worker = vision(hass, {"cars": 0, "unsure": True})
    with snapshot():
        await rt.drive.async_check(force=True)
    worker.assert_awaited_once()
    assert rt.timeline.since(1, ["drive_check"], 1)[0]["evidence_detail"] == CROP_NO_ANSWER
    assert rt.drive.recent_vehicle_record() is None


@pytest.mark.parametrize("response,expected,calls", [
    ({"answer": "A car is visible inside the masked outline."}, "A car is visible inside the masked outline.", 1),
    ({"answer": "I can't see any cars from this camera right now."},
     "I can't see any cars from this camera right now.", 1),
    ({"answer": "UNCONFIRMED"}, CROP_NO_ANSWER, 1),
    ({"answer": "I can't see the image from this camera right now."}, CROP_NO_ANSWER, 1),
    ({"answer": True}, CROP_NO_ANSWER, 2),
    ({"answer": ["One car."]}, CROP_NO_ANSWER, 2),
    ({"answer": "One car.", "unsure": True}, CROP_NO_ANSWER, 2),
    ({"answer": ""}, CROP_NO_ANSWER, 2),
    ("One car is visible.", "One car is visible.", 1),
])
async def test_plain_cropped_questions_use_a_single_structured_observation(hass, parking, response, expected, calls):
    turn, provider, _ = parking
    worker = vision(hass, response)
    with snapshot() as fetch:
        said, _, _ = await turn("Is there a car on the drive?")
    assert said == expected
    provider.assert_not_awaited()
    fetch.assert_awaited_once()
    assert worker.await_count == calls
    attachments = []
    for index, call in enumerate(worker.await_args_list):
        data = call.args[0].data
        if index == 0:
            assert set(data["structure"]) == {"answer"}
            assert data["structure"]["answer"]["required"]
            assert "drawn area" in data["structure"]["answer"]["description"]
        else:
            assert "structure" not in data
            assert "plain text" in data["instructions"]
        attachments.append(data["attachments"])
        assert data["attachments"][0]["media_content_id"].startswith(MASK_PREFIX)
    assert all(attachment == attachments[0] for attachment in attachments)


async def test_blank_structured_spot_retries_the_same_attachment_once(hass, parking):
    turn, provider, _ = parking
    worker = vision(hass, None)
    worker.side_effect = [{"data": {"answer": ""}},
                          {"data": {"answer": "A car is visible inside the masked outline."}}]
    with snapshot() as fetch:
        said, _, cid = await turn("Is there a car on the drive?")
    assert said == "A car is visible inside the masked outline."
    assert (await turn("How do you know?", cid=cid))[0] == CROP_FRESH
    provider.assert_not_awaited()
    fetch.assert_awaited_once()
    assert worker.await_count == 2
    first, second = [call.args[0].data for call in worker.await_args_list]
    assert first["attachments"] == second["attachments"]
    assert set(first["structure"]) == {"answer"}
    assert "structure" not in second


@pytest.mark.parametrize("answer,expected", [
    ("A frosted windscreen and bonnet of a car are visible. I can't determine its body type or the full count.",
     "A frosted windscreen and bonnet of a car are visible. I can't determine its body type or the full count."),
    ("UNCONFIRMED", CROP_NO_ANSWER),
    ("The interior of a car is visible.", CROP_NO_ANSWER),
    ("It is owned by a neighbour.", CROP_NO_ANSWER),
])
async def test_tight_driveway_crop_recovers_plain_text_without_widening(hass, parking, tmp_path, answer, expected):
    turn, provider, rt = parking
    # A synthetic tall composite: two outdoor regions, with the vehicle exterior
    # tightly filling the lower drawn area. An unrelated red object above is private.
    rt.spots.set(CAMERA, "Amber Bay", [0.15, 0.75, 0.75, 0.98],
                 points=[[0.15, 0.80], [0.45, 0.75], [0.75, 0.98], [0.2, 0.98]])
    original = Image.new("RGB", (400, 450), (220, 20, 20))
    draw = ImageDraw.Draw(original)
    draw.rectangle((60, 330, 300, 440), fill=(80, 90, 100))
    draw.polygon([(80, 360), (180, 340), (275, 405), (120, 405)], fill=(185, 195, 205))
    buffer = BytesIO()
    original.save(buffer, "JPEG")
    worker = vision(hass, None)

    async def respond(call):
        data = call.data
        assert "A tight crop may show just an exterior bonnet, windscreen" in data["instructions"]
        assert "full count, colour or body type cannot be determined" in data["instructions"]
        return {"data": {"answer": ""}} if "structure" in data else {"data": answer}

    worker.side_effect = respond
    with snapshot(buffer.getvalue()) as fetch:
        said, _, _ = await turn("Check the drive")
    assert said == expected
    assert worker.await_count == 2
    provider.assert_not_awaited()
    fetch.assert_awaited_once()
    first, second = [call.args[0].data for call in worker.await_args_list]
    assert first["attachments"] == second["attachments"]
    media_id = first["attachments"][0]["media_content_id"]
    assert media_id.startswith(MASK_PREFIX)
    with Image.open(tmp_path / "sentient" / media_id.rsplit("/", 1)[-1]) as delivered:
        # An unmistakable red pixel outside the outline must be masked.
        assert max(delivered.getpixel((10, 10))) < 15


@pytest.mark.parametrize("change", ["outline", "privacy", "source"])
async def test_background_drive_does_not_spend_on_invalidated_crop(hass, parking, change):
    _, _, rt = parking
    from homeassistant.helpers import entity_registry as er

    config = hass.config_entries.async_entries("frigate")[0]
    registry = er.async_get(hass)
    registry.async_update_entity(CAMERA, new_unique_id=f"{config.entry_id}:camera:garden")
    hass.config_entries.async_update_entry(config, data={"url": "http://old-frigate.invalid"})
    worker = vision(hass, {"cars": 1, "description": "silver estate"})
    calls = 0

    async def image(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:  # while the shared observation frame is acquired
            if change == "outline":
                rt.spots.set(CAMERA, "Amber Bay", [0.1, 0.1, 0.8, 0.8])
            elif change == "privacy":
                rt.speech._guest_generation = getattr(rt.speech, "_guest_generation", 0) + 1
            else:
                hass.config_entries.async_update_entry(config, data={"url": "http://new-frigate.invalid"})
        return CameraImage("image/jpeg", _jpeg())

    with patch("homeassistant.components.camera.async_get_image", side_effect=image):
        out = await rt.drive.async_check(force=True)
    assert calls == 1
    worker.assert_not_awaited()
    assert out.get("checked_now") is False
    assert rt.drive.state.get("cars") is None
    assert rt.drive.recent_vehicle_record() is None


@pytest.mark.parametrize("reply", [{"cars": -1}, {"cars": 1.5}, {"cars": False}, {"cars": 0, "description": "silver estate"}])
async def test_background_drive_does_not_record_malformed_count(hass, parking, reply):
    _, _, rt = parking
    worker = vision(hass, reply)
    with snapshot():
        out = await rt.drive.async_check(force=True)
    worker.assert_awaited_once()
    assert out.get("cars") is None
    assert rt.drive.recent_vehicle_record() is None
    assert rt.timeline.since(1, ["drive_check"], 1)[0]["evidence_detail"] == CROP_NO_ANSWER


async def test_background_drive_discards_result_when_source_changes_and_never_attributes_arrival(hass, parking):
    turn, _, rt = parking
    from homeassistant.helpers import entity_registry as er

    config = hass.config_entries.async_entries("frigate")[0]
    er.async_get(hass).async_update_entity(CAMERA, new_unique_id=f"{config.entry_id}:camera:garden")
    hass.config_entries.async_update_entry(config, data={"url": "http://old-frigate.invalid"})
    worker = vision(hass, {"cars": 1, "description": "silver estate"})
    with snapshot():
        await rt.drive.async_check(force=True)
        assert rt.drive.recent_vehicle_record() is not None

        async def generate(_call):
            hass.config_entries.async_update_entry(config, data={"url": "http://new-frigate.invalid"})
            return {"data": {"cars": 0}}

        worker.side_effect = generate
        out = await rt.drive.async_check(force=True)
        assert out.get("checked_now") is False
        assert rt.drive.state["cars"] == 1  # the previous observation isn't overwritten
        assert rt.drive.describe()["unclear"]
        assert rt.drive.recent_vehicle_record() is None
        assert not rt.timeline.since(1, ["drive"], 5)
        worker.side_effect = None
        worker.return_value = {"data": {"cars": 0}}
        # A new source cannot infer a departure by comparing to the old source's count.
        await rt.drive.async_check(force=True)
        assert rt.drive.state["cars"] == 0 and not rt.timeline.since(1, ["drive"], 5)
        assert (await turn(ASKED))[0] == CACHE_PREFIX + NO_VEHICLES
    assert worker.await_count == 3


async def test_drive_prefilter_and_analysis_use_one_identical_frame(hass, parking, freezer, tmp_path):
    """A change while preparing must not make the next real arrival invisible."""
    _, _, rt = parking
    first = Image.new("RGB", (400, 200), (50, 50, 50))
    second = first.copy()
    ImageDraw.Draw(first).rectangle((215, 105, 285, 190), fill=(200, 200, 200))
    ImageDraw.Draw(second).rectangle((310, 105, 390, 190), fill=(200, 200, 200))
    def jpeg(image):
        stream = BytesIO()
        image.save(stream, "JPEG")
        return CameraImage("image/jpeg", stream.getvalue())

    frames = [jpeg(first), jpeg(second)]
    worker = vision(hass, {"cars": 0})
    with patch("homeassistant.components.camera.async_get_image", side_effect=frames) as fetch:
        await rt.drive.async_check(force=True)
        assert fetch.await_count == 1
    assert worker.await_count == 1
    freezer.tick(3601)
    worker.return_value = {"data": {"cars": 1, "description": "silver estate"}}
    with snapshot(frames[1].content) as fetch:
        await rt.drive.async_check()
        fetch.assert_awaited_once()
    assert rt.drive.state["cars"] == 1
    assert worker.await_count == 2
    freezer.tick(3601)
    before = set(tmp_path.rglob("*.jpg"))
    with snapshot(frames[1].content) as fetch:
        await rt.drive.async_check()
        fetch.assert_awaited_once()
    assert set(tmp_path.rglob("*.jpg")) == before
    assert worker.await_count == 2



async def test_drive_rechecks_legacy_fingerprint_even_when_pixels_match(hass, parking, freezer):
    _, _, rt = parking
    worker = vision(hass, {"cars": 0})
    with snapshot():
        await rt.drive.async_check(force=True)
        rt.drive.state.pop("fingerprint_same_frame")
        freezer.tick(3601)
        await rt.drive.async_check()
    assert worker.await_count == 2
    assert rt.drive.state["fingerprint_same_frame"] is True
