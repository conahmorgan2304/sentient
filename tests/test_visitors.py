"""The quiet visitor log and parcel check."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.visitors import STORAGE_VERSION

OPTIONS = {
    "persona": "Nova",
    "speakers": ["assist_satellite.kitchen"],
    "default_speaker": "assist_satellite.kitchen",
    "quiet_start": "00:00:00",
    "quiet_end": "00:00:00",
    "door_camera": "camera.doorbell",
    "door_triggers": ["binary_sensor.doorbell", "event.doorbell_ring"],
}


async def _setup(hass: HomeAssistant, *, entry_id=None, **extra) -> MockConfigEntry:
    ids = {"entry_id": entry_id} if entry_id else {}
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data={**OPTIONS, **extra}, unique_id=DOMAIN, **ids)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    hass.states.async_set("camera.doorbell", "idle")
    hass.states.async_set("binary_sensor.doorbell", "off")
    hass.states.async_set("event.doorbell_ring", "2026-10-21T10:00:00+00:00")
    await hass.async_block_till_done()
    return entry


def _ai(hass: HomeAssistant, replies: list[dict]):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": replies[min(len(calls), len(replies)) - 1]}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


async def test_logs_quietly_then_says_parcel_left(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, [
        {"kind": "delivery", "description": "A delivery driver holding a small parcel.", "parcel": True},
        {"parcel_left": True},
    ])
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    assert len(ai) == 1 and ai[0].data["attachments"][0]["media_content_id"] == "media-source://camera/camera.doorbell"
    assert not said  # who it was is never announced by default
    sensor = hass.states.get("sensor.nova_visitors")
    assert sensor.state == "1" and sensor.attributes["recent"][0]["description"] == "A delivery driver holding a small parcel"
    freezer.tick(timedelta(seconds=181))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["A parcel's been left at the front door."]
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    assert "Visitors to the door today: 1" in api.api_prompt
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_visitors", tool_args={}))
    assert out["visitors"][0].endswith("A delivery driver holding a small parcel (left a parcel)")
    facts = await hass.services.async_call(DOMAIN, "briefing", {"speak": False}, blocking=True, return_response=True)
    assert "left a parcel" in facts["visitors_today"][0]


async def test_event_entity_trigger_cooldown_and_announce_option(hass: HomeAssistant) -> None:
    await _setup(hass, announce_visitors=True, parcel_alerts=False)
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, [{"kind": "visitor", "description": "A man in a red coat"}])
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("event.doorbell_ring", "2026-10-21T19:00:00+00:00", {"event_type": "ring"})
        await hass.async_block_till_done()
        hass.states.async_set("event.doorbell_ring", "2026-10-21T19:00:20+00:00", {"event_type": "ring"})
        await hass.async_block_till_done()
    assert len(ai) == 1  # second ring inside a minute isn't looked at again
    assert said[-1].data["message"] == "Someone's at the door: A man in a red coat."


@pytest.mark.parametrize(("language", "enabled", "written"), [("it", True, True), ("it", False, False), ("en", True, False)])
async def test_fresh_doorbell_caption_uses_house_language_in_the_same_request(
    hass, hass_storage, hass_ws_client, language, enabled, written,
):
    hass.config.language = language
    key = "sentient.visitor-caption.visitors"
    old = {"description": "Saved English caption", "kind": "visitor", "time": "2026-10-21T09:00:00+00:00"}
    hass_storage[key] = {"version": STORAGE_VERSION, "key": key, "data": {"visits": [old]}}
    entry = await _setup(hass, entry_id="visitor-caption", house_language_text=enabled,
                         announce_visitors=True, parcel_alerts=False, speak_house_language=False)
    sensor = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_visitors")
    said = async_mock_service(hass, "assist_satellite", "announce")
    response = {"kind": "visitor", "description": "A person holding a bag.", "parcel": False,
                "written_description": "Una persona con una borsa."}
    calls = _ai(hass, [response])
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    assert len(calls) == 1
    assert ("Italian" in calls[0].data["instructions"]) is written
    assert ("written_description" in calls[0].data["structure"]) is written
    assert calls[0].data["structure"]["kind"]["selector"]["select"]["options"]
    assert [call.data["message"] for call in said] == ["Someone's at the door: A person holding a bag."]
    fresh, saved = hass.states.get(sensor).attributes["recent"]
    assert fresh["kind"] == "visitor" and not fresh["parcel"]
    assert fresh["description"] == "A person holding a bag" and saved == old
    assert fresh.get("written_description") == (response["written_description"] if written else None)
    if written:
        ws = await hass_ws_client(hass)
        await ws.send_json({"id": 1, "type": "sentient/settings/save", "group": "voice",
                            "data": {"house_language_text": False}})
        assert (await ws.receive_json())["success"]
        await hass.async_block_till_done()
        assert "written_description" not in hass.states.get(sensor).attributes["recent"][0]
        assert entry.runtime_data.visitors.log[0]["written_caption"]["text"] == response["written_description"]
        assert len(calls) == 1


async def test_written_doorstep_caption_preserves_parcel_bools_and_falls_back(hass):
    hass.config.language = "it"
    entry = await _setup(hass)
    visitors = entry.runtime_data.visitors
    sensor = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_visitors")
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls = _ai(hass, [
        {"parcel_left": True, "description": "a small box", "written_description": "Qualcuno ha lasciato un pacco."},
        {"kind": "visitor", "written_description": "   "},
    ])
    assert await visitors.async_doorstep_check() is True
    await hass.async_block_till_done()
    fresh = hass.states.get(sensor).attributes["recent"][0]
    assert fresh["kind"] == "delivery" and fresh["parcel"] and fresh["parcel_left"]
    assert fresh["description"] == "someone left a small box without ringing"
    assert fresh["written_description"] == "Qualcuno ha lasciato un pacco."
    assert [call.data["message"] for call in said] == ["A parcel's been left at the front door."]
    visitors._mark_household(visitors.log[0])
    await hass.async_block_till_done()
    assert "written_description" not in hass.states.get(sensor).attributes["recent"][0]
    await visitors.async_visit()
    await hass.async_block_till_done()
    fresh = hass.states.get(sensor).attributes["recent"][0]
    assert fresh["description"] == "someone at the door" and "written_description" not in fresh
    assert len(calls) == 2


async def test_recognised_name_is_used_when_fresh(hass: HomeAssistant) -> None:
    await _setup(hass, announce_visitors=True, parcel_alerts=False, face_sensor="sensor.doorbell_face", faces=True)
    said = async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, [{"kind": "visitor", "description": "A man in a red coat"}])
    hass.states.async_set("sensor.doorbell_face", "alex")
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    assert said[-1].data["message"] == "Alex's at the door."
    log = hass.states.get("sensor.nova_visitors").attributes["recent"]
    assert log[0]["name"] == "Alex"


async def test_doorstep_visit_without_ring_checks_for_parcel_once(hass: HomeAssistant, freezer) -> None:
    await _setup(hass, doorstep_sensors=["binary_sensor.front_garden_person"])
    hass.states.async_set("binary_sensor.front_garden_person", "off")
    await hass.async_block_till_done()
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, [
        {"parcel_left": True, "description": "A small brown box."},
        {"parcel_left": True, "description": "A small brown box."},
        {"parcel_left": False},
        {"parcel_left": True, "description": "Some post"},
    ])

    async def visit(minutes: int) -> None:
        hass.states.async_set("binary_sensor.front_garden_person", "on")
        await hass.async_block_till_done()
        hass.states.async_set("binary_sensor.front_garden_person", "off")
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=11))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=minutes))

    await visit(3)
    assert len(ai) == 1 and "without" in ai[0].data["instructions"]
    assert [c.data["message"] for c in said] == ["A parcel's been left at the front door."]
    log = hass.states.get("sensor.nova_visitors").attributes["recent"]
    assert log[0]["description"] == "someone left A small brown box without ringing"
    await visit(3)  # same parcel still there: not said again
    await visit(3)  # taken in
    await visit(3)  # new post
    # only the doorstep checks: other parts of the house may make their own calls while the clock jumps
    assert len([c for c in ai if "doorstep" in c.data["task_name"]]) == 4
    assert len(said) == 2


async def test_doorstep_check_skipped_after_a_ring_and_when_parcels_off(hass: HomeAssistant, freezer) -> None:
    await _setup(hass, doorstep_sensors=["binary_sensor.front_garden_person"])
    hass.states.async_set("binary_sensor.front_garden_person", "off")
    await hass.async_block_till_done()
    ai = _ai(hass, [{"kind": "visitor", "description": "A man in a red coat"}])
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.front_garden_person", "on")
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.front_garden_person", "off")
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(ai) == 1  # only the doorbell look


async def test_the_picture_is_taken_the_moment_the_visit_starts(hass: HomeAssistant, tmp_path) -> None:
    """14 Nov: the AI fetched the live camera seconds later and logged "nobody" for a quick caller."""
    from homeassistant.components.camera import Image

    hass.config.media_dirs = {"local": str(tmp_path)}
    await _setup(hass)
    seen: list[bool] = []

    async def generate(call: ServiceCall):
        media = call.data["attachments"][0]["media_content_id"]
        seen.append(media.startswith("media-source://media_source/local/sentient/visitor_")
                    and (tmp_path / "sentient" / media.rsplit("/", 1)[1]).read_bytes() == b"\xff\xd8caller")
        return {"conversation_id": "x", "data": {"kind": "visitor", "description": "a man in a red coat"}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    with patch("homeassistant.components.camera.async_get_image", return_value=Image("image/jpeg", b"\xff\xd8caller")) as grab:
        hass.states.async_set("binary_sensor.doorbell", "on")
        await hass.async_block_till_done()
    assert grab.called and seen == [True]
    assert not list((tmp_path / "sentient").iterdir())  # tidied away once looked at


@pytest.mark.parametrize(("write", "strict", "caption", "expected"), [
    (True, False, "Una persona con una borsa.", "C'è qualcuno alla porta: Una persona con una borsa."),
    (False, False, "Una persona con una borsa.", "C'è qualcuno alla porta: Una persona con una borsa."),
    (True, True, "Una persona con una borsa.", "C'è qualcuno alla porta: Una persona con una borsa."),
    (True, False, "One person holding a bag.", "C'è qualcuno alla porta."),
    (False, True, None, "C'è qualcuno alla porta."),
])
async def test_doorbell_uses_voice_language_without_extra_ai_calls(hass, write, strict, caption, expected):
    hass.config.language = "it"
    entry = await _setup(
        hass, announce_visitors=True, parcel_alerts=False, house_language_text=write,
        speak_house_language=True, strict_speech_language=strict,
    )
    said = async_mock_service(hass, "assist_satellite", "announce")
    field = "written_description" if write else "spoken_description"
    ai = _ai(hass, [{"kind": "visitor", "description": "A person holding a bag.", field: caption}])

    hass.states.async_set("binary_sensor.doorbell", "on")
    await hass.async_block_till_done()

    assert len(ai) == 1
    prompt = ai[0].data
    assert "Italian" in prompt["instructions"]
    assert field in prompt["structure"]
    assert ("spoken_description" in prompt["structure"]) is not write
    assert prompt["attachments"][0]["media_content_id"] == "media-source://camera/camera.doorbell"
    assert [call.data["message"] for call in said] == [expected]
    assert entry.runtime_data.visitors.log[0]["description"] == "A person holding a bag"
    if write:
        row = entry.runtime_data.visitors.recent(1)[0]
        assert row["written_description"] == (caption if caption.startswith("Una") else "Campanello premuto")


@pytest.mark.parametrize("write", [True, False])
async def test_new_correction_lessons_follow_written_not_spoken_language(hass, write):
    hass.config.language = "it"
    await _setup(hass, house_language_text=write, voice_language="en-GB", speak_house_language=True)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    assert ("lesson argument of sentient_correction in Italian" in api.api_prompt) is write
    if write:
        assert "Keep quoted aliases" in api.api_prompt


async def test_nested_camera_fields_keep_doorbell_and_parcel_notification(hass):
    hass.config.language = "it"
    entry = await _setup(hass, announce_visitors=True, speak_house_language=True)
    visitors = entry.runtime_data.visitors
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, [
        {"kind": "visitor", "description": {"text": "Unverified"}, "written_description": ["Unverified"]},
        {"parcel_left": True, "description": ["a box"], "written_description": {"text": "Unverified"}},
    ])
    hass.states.async_set("binary_sensor.doorbell", "on")
    await hass.async_block_till_done()
    assert [call.data["message"] for call in said] == ["C'è qualcuno alla porta."]
    assert visitors.recent(1)[0]["description"] == "someone at the door"
    assert await visitors.async_doorstep_check() is True
    assert visitors.recent(1)[0]["description"] == "someone left a parcel without ringing"
    assert visitors.recent(1)[0]["written_description"] == "È stato lasciato un pacco davanti alla porta d'ingresso."
    assert len(ai) == 2


async def test_no_ring_parcel_does_not_label_english_text_as_italian(hass):
    hass.config.language = "it"
    entry = await _setup(hass)
    visitors = entry.runtime_data.visitors
    async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, [{"parcel_left": True, "description": "a brown box",
                     "written_description": "A brown box has been left by the door."}])
    assert await visitors.async_doorstep_check() is True
    row = visitors.recent(1)[0]
    assert row["written_description"] == "È stato lasciato un pacco davanti alla porta d'ingresso."
    assert row["description"] == "someone left a brown box without ringing"
    assert len(ai) == 1


async def test_today_visitors_are_bounded_and_format_only_actual_today_records(hass, freezer):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.local_answers import _visitors
    freezer.move_to("2027-01-01T12:00:00+00:00")
    await _setup(hass)
    from custom_components.sentient.llm_api import _runtime
    rt = _runtime(hass)
    rt.visitors.log.clear()
    now = dt_util.utcnow()
    rt.visitors.log.extend([
        {"time":(now - timedelta(days=1)).isoformat(), "description":"yesterday only"},
        {"time":(now - timedelta(hours=3)).isoformat(), "description":"today earlier"},
        {"time":(now + timedelta(hours=1)).isoformat(), "description":"future clock error"},
        {"time":(now - timedelta(hours=1)).isoformat(), "description":"today latest"},
    ])
    assert [row["description"] for row in rt.visitors.today()] == ["today latest", "today earlier"]
    reply = _visitors(rt, question="Did anyone come round today?")
    assert "today latest" in reply and "today earlier" in reply
    assert "yesterday only" not in reply and "future clock error" not in reply


@pytest.mark.parametrize(("now","start","end"), [
    ("2026-03-30T12:00:00+01:00","2026-03-29T00:00:00+00:00","2026-03-29T23:00:00+00:00"),
    ("2026-10-26T12:00:00+00:00","2026-10-24T23:00:00+00:00","2026-10-26T00:00:00+00:00"),
])
async def test_yesterday_local_visitor_answer_uses_exact_local_day(hass, freezer, now, start, end):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.local_answers import async_answer as offline
    from custom_components.sentient.instant import async_answer as instant
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(now)
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.options["instant_answers"] = True
    a, b = dt_util.parse_datetime(start), dt_util.parse_datetime(end)
    rows = [
        {"time":b.isoformat(),"kind":"visitor","description":"Today's visitor"},
        {"time":(a-timedelta(seconds=1)).isoformat(),"kind":"visitor","description":"Previous day's visitor"},
        {"time":a.isoformat(),"kind":"visitor","description":"Yesterday at midnight"},
        {"time":(b-timedelta(seconds=1)).isoformat(),"kind":"delivery","description":"Yesterday's courier","parcel_left":True},
        {"time":(a+timedelta(hours=1)).isoformat(),"kind":"nobody","description":"No visitor was visible"},
    ]
    rt.visitors.log.extend(rows)
    reply = await instant(hass, rt, "Did anyone come round yesterday?", None)
    assert reply and "Yesterday's courier" in reply and "Yesterday at midnight" in reply
    assert all(text not in reply for text in ("Today's visitor","Previous day's visitor","No visitor was visible"))
    assert "visitor log" in reply.casefold()
    evidence = {}
    offline_reply = await offline(hass, rt, "Did anyone come round yesterday?", None, evidence=evidence)
    assert reply in offline_reply and evidence.get("from_records")
    parcel = await instant(hass, rt, "Did a parcel arrive yesterday?", None)
    assert "Yesterday's courier" in parcel and "Yesterday at midnight" not in parcel
    rt.visitors.log.clear()
    assert await instant(hass, rt, "Did anyone come round yesterday?", None) is None
    assert await offline(hass, rt, "Did anyone come round yesterday?", None) is None
