"""A plain question about a camera spot is answered by looking, not by hunting for a sensor (#515)."""
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.components.camera import Image as CameraImage
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import llm

from custom_components.sentient.focus import current_request
from custom_components.sentient.request_evidence import CROP_FRESH
from custom_components.sentient.spot_questions import CAMERA_NOT_SHARED, named, requested
from tests.test_camera_reply_rewind import CAMERA, camera_home, look, vision  # noqa: F401
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_spots import _jpeg

ASKED = "Is there a car on the driveway?"
SEEN = "Yes, a dark car is parked on the driveway."
NO_SENSOR = "There is no sensor to detect cars on the driveway."


def snapshot():
    return patch("homeassistant.components.camera.async_get_image",
                 AsyncMock(return_value=CameraImage(content=_jpeg(), content_type="image/jpeg")))


def spots(**names):
    from custom_components.sentient.spots import Spots

    store = Spots.__new__(Spots)
    store.spots = {}
    for name, aliases in names.items():
        name = name.replace("_", " ")
        store.spots[name.lower().removeprefix("the ")] = {"name": name, "camera": f"camera.{len(store.spots)}", "aliases": aliases}
    return store


@pytest.mark.parametrize("text", [
    ASKED, "is there a car on the driveway right now", "Are there any cars on the drive?", "Is the car still on the driveway?",
    "Any cars on the drive?", "Can you see a blue delivery van on our driveway?", "Is anyone on the driveway?",
    "How many cars are on the driveway?", "What's on the driveway?", "What is happening on the driveway at the moment?",
    "Is the driveway empty?", "Can you check if there's a car on the driveway?", "Are the bins out on the driveway?",
    "Is there anything parked on the driveway, please?",
])
def test_questions_a_look_can_answer(text):
    assert requested(text, spots(Driveway="", Side_gate="alley"))["name"] == "Driveway"


@pytest.mark.parametrize("text", [
    "Was there a car on the driveway earlier?", "Has anyone been on the driveway today?", "Is the driveway light on?",
    "Is there a light on in the driveway?", "Turn on the driveway light", "Is there a car on the road?", "What's on TV?",
    "Is there a delivery due on the driveway tomorrow?", "Whose car is on the driveway?", "Who's on the driveway?",
    "Tell me when there's a car on the driveway", "Is there an alarm sensor on the driveway?", "Is the driveway gate open?",
    "Is Dad's car on the driveway?", "", None,
])
def test_everything_else_is_left_to_the_agent(text):
    assert requested(text, spots(Driveway="", Side_gate="alley")) is None


def test_other_names_and_shared_names():
    assert requested("Is anyone in the alley?", spots(Side_gate="alley, the passage"))["name"] == "Side gate"
    assert requested("Is anyone in the alley?", spots(Side_gate="alley", Back_gate="alley")) is None
    both = spots(Drive="", Driveway="")
    assert requested("Is there a car on the drive?", both)["name"] == "Drive"
    assert requested(ASKED, both)["name"] == "Driveway"
    assert requested(ASKED, spots()) is None and requested(ASKED, None) is None


def test_a_named_spot_is_noticed_in_any_language_but_not_in_a_command():
    house = spots(Einfahrt="")
    assert named("Steht ein Auto in der Einfahrt?", house)["name"] == "Einfahrt"
    assert named("Turn on the Einfahrt light", house) is None and named("Einfahrt yesterday", house) is None


@pytest.fixture
def driveway(hass, camera_home, tmp_path):  # noqa: F811
    turn, provider, rt = camera_home
    hass.config.media_dirs = {"local": str(tmp_path)}
    rt.spots.set(CAMERA, "Driveway", [0.2, 0.2, 0.8, 0.8])
    return turn, provider, rt


@pytest.mark.parametrize("sessions", [True, False])
async def test_voice_looks_at_the_spot_without_the_agent(hass, driveway, sessions):
    turn, provider, rt = driveway
    rt.options["conversation_sessions"] = sessions
    worker = vision(hass, SEEN)
    with snapshot():
        said, listen, cid = await turn(ASKED, NO_SENSOR)
    assert said == SEEN and not listen
    provider.assert_not_awaited()
    worker.assert_awaited_once()
    assert ASKED in worker.await_args.args[0].data["instructions"]
    assert any(getattr(entry, "content", "") == SEEN for entry in hass.data[DATA_CHAT_LOGS][cid].content)
    if sessions:
        proof, _, _ = await turn("How do you know?", cid=cid)
        assert proof == CROP_FRESH
        provider.assert_not_awaited()


async def test_voice_says_when_only_the_exposure_switch_is_in_the_way(hass, driveway):
    turn, provider, _ = driveway
    async_expose_entity(hass, "conversation", CAMERA, False)
    worker = vision(hass, SEEN)
    said, _, _ = await turn(ASKED, NO_SENSOR)
    assert said == CAMERA_NOT_SHARED
    provider.assert_not_awaited()
    worker.assert_not_awaited()


async def test_the_agents_own_look_says_so_too(hass, driveway):
    turn, _, _ = driveway
    async_expose_entity(hass, "conversation", CAMERA, False)
    worker = vision(hass, SEEN)
    said, _, _ = await turn("Describe the Driveway for me", [look()], NO_SENSOR)
    assert said == CAMERA_NOT_SHARED
    worker.assert_not_awaited()


async def test_a_failed_look_is_never_filled_in(hass, driveway):
    turn, provider, _ = driveway
    vision(hass, "UNCONFIRMED")
    with snapshot():
        said, _, _ = await turn(ASKED, NO_SENSOR)
    assert said not in (NO_SENSOR, "UNCONFIRMED") and "cropped snapshot" in said
    provider.assert_not_awaited()


async def test_other_agents_are_told_the_spot_is_a_camera_view(hass, driveway):
    """Steht ein Auto… matches no English topic: the look tool is still offered, with the spot named."""
    from custom_components.sentient.llm_api import SentientAPI

    _, _, rt = driveway
    api = next(a for a in llm.async_get_apis(hass) if type(a) is SentientAPI)
    context = llm.LLMContext(platform="ollama", context=Context(), language="de", assistant="conversation", device_id=None)
    token = current_request.set("Steht gerade jemand bei Driveway? Danke")
    try:
        instance = await api.async_get_api_instance(context)
    finally:
        current_request.reset(token)
    assert "sentient_look" in {t.name for t in instance.tools}
    assert 'names the camera spot "Driveway"' in instance.api_prompt
    token = current_request.set("Turn on the lamp")
    try:
        instance = await api.async_get_api_instance(context)
    finally:
        current_request.reset(token)
    assert "names the camera spot" not in instance.api_prompt


async def ask(client, **message):
    await client.send_json_auto_id({"type": "sentient/ask_spot", **message})
    return await client.receive_json()


async def test_the_pages_ask_box_looks_whatever_agent_it_uses(hass, driveway, hass_ws_client):
    """As "Ask the camera" on the same page: an administrator needs no exposure to Assist."""
    async_expose_entity(hass, "conversation", CAMERA, False)
    worker = vision(hass, SEEN)
    client = await hass_ws_client(hass)
    with snapshot():
        first = (await ask(client, text=ASKED, agent_id="conversation.other"))["result"]
    assert first["answer"] == SEEN and first["conversation_id"]
    assert [getattr(c, "content", "") for c in hass.data[DATA_CHAT_LOGS][first["conversation_id"]].content][-2:] == [ASKED, SEEN]
    assert (await ask(client, text="How warm is it?"))["result"] == {"answer": None, "conversation_id": None}
    assert (await ask(client, text=ASKED, language="de"))["result"]["answer"] is None
    worker.assert_awaited_once()


async def test_only_an_administrator_can_ask_that_way(hass, driveway, hass_ws_client, hass_read_only_access_token):
    worker = vision(hass, SEEN)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert not (await ask(client, text=ASKED))["success"]
    worker.assert_not_awaited()
