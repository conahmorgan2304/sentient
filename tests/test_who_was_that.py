"""Who and what a camera note is about: deliveries, passers-by and household members told apart, and the phone's door
alert brought up to date.

22 Dec, one house: Frigate wrote 30 notes in two days. All 30 were filed as "visitor" or "suspicious", none named, and
every door alert on the phone said only "someone at the door".
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient.clipwatch import sort_note
from tests.test_clipwatch import CLIP, URL, WATCH, _ai, _review, _setup
from tests.test_door_visits_frigate import FRIGATE
from tests.test_door_visits_frigate import _review as _door_review
from tests.test_zone_visits import ZONE, _flip, _house

LOOK = {**WATCH, "clip_source": "frigate", "clip_second_look": True, "clip_whose": True,
        "clip_looks": "Alex: red cycling helmet and a yellow coat"}


@pytest.mark.parametrize(("summary", "threat", "objects", "kind"), [
    ("A person in a high-visibility jacket arrives at the front door to deliver documents and then departs.", 0, ["person"], "delivery"),
    ("A courier left a parcel at the gate and drove off", 0, ["person", "car"], "delivery"),
    ("The postman puts letters through the door", 0, ["person"], "delivery"),
    ("A person walks past a residential driveway on a public street without interacting with the property.", 0, ["person"], "passer-by"),
    ("An individual walks past the front door of the home in a brief, direct movement.", 0, ["person"], "passer-by"),
    ("A man walks past a delivery van", 0, ["person", "car"], "passer-by"),
    ("A cat crosses the lawn", 0, ["cat"], "animal"),
    ("A white car reverses out of the drive", 0, ["car"], "vehicle"),
    ("Two individuals meet briefly on the driveway, exchange a few words, and then walk away.", 0, ["person"], None),
    ("Someone walks past, then comes back and tries the car doors", 1, ["person"], "suspicious"),
    ("A courier loiters by the door for a while", 1, ["person"], "suspicious"),  # words alone never clear a warning
    ("A cat crosses the lawn", 0, ["person-verified", "cat"], None),
    ("Eine Person steht am Tor", 0, [], None),  # no words it knows: not guessed
])
def test_what_the_words_alone_can_tell(summary, threat, objects, kind) -> None:
    assert sort_note(summary, threat, objects) == kind


async def _note(hass, entry, summary, threat=0, **kw):
    entry.runtime_data.clipwatch._message(_review(kind="genai", metadata={
        "shortSummary": summary, "potential_threat_level": threat}, **kw))
    await hass.async_block_till_done()
    return entry.runtime_data.clipwatch.items[0]


def _pictures(aioclient_mock) -> None:
    aioclient_mock.get(f"{URL}/api/faces", json={"train": []})
    aioclient_mock.get(CLIP, content=b"\x00 clip")


async def test_a_second_look_names_someone_from_the_house(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **LOOK)
    _pictures(aioclient_mock)
    ai = _ai(hass, {"summary": "Someone cycled in", "kind": "household", "worth": False, "whose": "Alex", "known_by": "look"})
    said = async_mock_service(hass, "assist_satellite", "announce")
    item = await _note(hass, entry, "A person stands by the gate with a bicycle")
    assert len(ai) == 1 and "A person stands by the gate" in ai[0].data["instructions"]
    assert item["kind"] == "household" and item["whose"] == "Alex" and item["worth"] is False
    assert item["summary"] == "A person stands by the gate with a bicycle."  # Frigate's words are kept
    assert item["threat"] == 0
    assert "(probably Alex)" in entry.runtime_data.timeline.items[0]["text"]
    assert not said  # a name is never spoken


def _known_face(aioclient_mock, sub_label) -> None:
    aioclient_mock.get(CLIP, content=b"\x00 clip")
    aioclient_mock.get(f"{URL}/api/faces", json={"train": ["x.webp"], "Alex": ["Alex-1.webp"]})
    aioclient_mock.get(f"{URL}/clips/faces/Alex/Alex-1.webp", content=b"RIFF webp")
    aioclient_mock.get(f"{URL}/api/events/ev1", json={"id": "ev1", "sub_label": sub_label})


@pytest.mark.parametrize(("sub_label", "known_by"), [(None, "face"), ("amazon", "face"), (None, "look"), (None, None)])
async def test_the_ai_alone_never_puts_a_name_to_a_face(hass: HomeAssistant, aioclient_mock, tmp_path, sub_label, known_by) -> None:
    """24 Dec, one house: two strangers at the front door, one with a hood up, were both named as the only person with a
    face photo. Frigate had scored the same faces 0.49 and 0.06 and left them unknown."""
    entry = await _setup(hass, tmp_path, **{**LOOK, "clip_looks": ""})
    _known_face(aioclient_mock, sub_label)
    ai = _ai(hass, {"summary": "A person walked by", "kind": "household", "worth": False, "whose": "Alex", "known_by": known_by})
    item = await _note(hass, entry, "A person walks across the front yard carrying a shopping bag")
    assert len(ai) == 1 and item["whose"] is None and item["kind"] == "visitor"
    assert "Alex" not in entry.runtime_data.timeline.items[0]["text"]


async def test_a_face_frigate_recognised_is_named(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **{**LOOK, "clip_looks": ""})
    _known_face(aioclient_mock, "alex")
    _ai(hass, {"summary": "A person walked in", "kind": "visitor", "worth": False})  # the AI wasn't sure: Frigate was
    item = await _note(hass, entry, "Someone lingers by the gate", 1)
    assert item["whose"] == "Alex" and item["kind"] == "household" and item["worth"] is False


async def test_a_face_is_named_without_its_photo_leaving_when_a_profile_says_so(
    hass: HomeAssistant, aioclient_mock, tmp_path,
) -> None:
    entry = await _setup(hass, tmp_path, **{**LOOK, "clip_looks": "", "people_profiles": True})
    _known_face(aioclient_mock, "Alex")
    ai = _ai(hass, {"summary": "A person walked in", "kind": "visitor", "worth": False})
    item = await _note(hass, entry, "A person stands by the gate")
    assert item["whose"] is None  # nobody's profile is linked to that face
    entry.runtime_data.members.save({"name": "Alex", "face": "Alex"})
    cw = entry.runtime_data.clipwatch
    for kept in (cw.items, cw._last, cw._looked):
        kept.clear()
    item = await _note(hass, entry, "A person stands by the gate")
    assert item["whose"] == "Alex" and len(ai) == 2
    assert all([a["media_content_type"] for a in call.data["attachments"]] == ["video/mp4"] for call in ai)


@pytest.mark.parametrize("with_someone", [False, True])
async def test_a_warning_is_cleared_only_by_a_recognised_face_on_its_own(
    hass: HomeAssistant, aioclient_mock, tmp_path, with_someone,
) -> None:
    entry = await _setup(hass, tmp_path, **LOOK)
    if with_someone:
        _known_face(aioclient_mock, "Alex")
    else:
        _pictures(aioclient_mock)
    ai = _ai(hass, {"summary": "Someone cycled in", "kind": "household", "worth": False, "whose": "Alex", "known_by": "look"})
    note = json.loads(_review(kind="genai", metadata={"shortSummary": "Someone lingers by the cars",
                                                      "potential_threat_level": 1}).payload)
    if with_someone:
        note["after"]["data"]["detections"] = ["ev1", "ev2"]
    entry.runtime_data.clipwatch._message(SimpleNamespace(payload=json.dumps(note)))
    await hass.async_block_till_done()
    item = entry.runtime_data.clipwatch.items[0]
    assert item["kind"] == "suspicious" and item["worth"] is True
    assert item["whose"] == (None if with_someone else "Alex")
    assert ("whose" in ai[0].data["structure"]) is not with_someone


async def test_a_second_look_never_clears_a_stranger_or_the_highest_warning(
    hass: HomeAssistant, aioclient_mock, tmp_path,
) -> None:
    entry = await _setup(hass, tmp_path, **LOOK)
    _pictures(aioclient_mock)
    ai = _ai(hass, {"summary": "A man stood there", "kind": "visitor", "worth": False})
    item = await _note(hass, entry, "Someone lingers by the cars", 1)
    assert len(ai) == 1 and item["kind"] == "suspicious" and item["worth"] is True
    cw = entry.runtime_data.clipwatch
    cw._last.clear()
    cw.items.clear()
    item = await _note(hass, entry, "Someone forces the car door", 2)
    assert len(ai) == 1  # recorded at once, without waiting for a look
    assert item["kind"] == "suspicious" and item["worth"] is True


async def test_no_second_look_when_the_words_are_enough_or_it_is_off(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **{**LOOK, "clip_second_look": False})
    ai = _ai(hass, {"summary": "x", "kind": "household", "worth": False, "whose": "Alex"})
    item = await _note(hass, entry, "A person stands by the gate")
    assert not ai and item["kind"] == "visitor" and item["whose"] is None
    cw = entry.runtime_data.clipwatch
    cw.options = {**cw.options, "clip_second_look": True}
    cw._last.clear()
    cw.items.clear()
    item = await _note(hass, entry, "A courier left a parcel at the gate")
    assert not ai and item["kind"] == "delivery"


@pytest.mark.parametrize("trouble", ["budget", "no clip", "ai"])
async def test_a_failed_second_look_still_leaves_the_note(hass: HomeAssistant, aioclient_mock, tmp_path, trouble) -> None:
    entry = await _setup(hass, tmp_path, **LOOK, **({"budget_clips": 1} if trouble == "budget" else {}))
    if trouble == "no clip":
        aioclient_mock.get(CLIP, status=404)
        aioclient_mock.get(f"{URL}/api/faces", json={})
    else:
        _pictures(aioclient_mock)
    ai = _ai(hass, None if trouble == "ai" else {"summary": "x", "kind": "household", "worth": False, "whose": "Alex"})
    if trouble == "budget":
        assert entry.runtime_data.watches.spend("clip watch")
    item = await _note(hass, entry, "A person stands by the gate")
    assert item["summary"] == "A person stands by the gate." and item["kind"] == "visitor" and item["whose"] is None
    assert len(ai) == (1 if trouble == "ai" else 0)


async def test_the_same_note_twice_during_a_look_is_written_once(hass: HomeAssistant, aioclient_mock, tmp_path) -> None:
    entry = await _setup(hass, tmp_path, **LOOK)
    _pictures(aioclient_mock)
    ai = _ai(hass, {"summary": "x", "kind": "visitor", "worth": False})
    cw = entry.runtime_data.clipwatch
    note = _review(kind="genai", metadata={"shortSummary": "A person stands by the gate", "potential_threat_level": 0})
    cw._message(note)
    cw._message(note)
    await hass.async_block_till_done()
    assert len(cw.items) == 1 and len(ai) == 1


# ----- the phone's door alert ------------------------------------------------------------------------------
PHONE = {**FRIGATE, "notify_targets": ["notify.my_phone"], "notify_when": ["visitors"],
         "phone_apps": ["notify.mobile_app_my_phone"]}


async def _someone_at_the_door(hass, **extra):
    hass.states.async_set("notify.my_phone", "unknown")
    sent = async_mock_service(hass, "notify", "mobile_app_my_phone")
    async_mock_service(hass, "notify", "send_message")
    said = async_mock_service(hass, "assist_satellite", "announce")
    entry = await _house(hass, **{**PHONE, "phone_buttons": ["door"], **extra})
    entry.runtime_data.clipwatch.via = "mqtt"
    with patch("custom_components.sentient.visitors.asyncio.sleep"):
        await _flip(hass, ZONE, "on")
    return entry, sent, said


async def test_the_door_alert_is_brought_up_to_date(hass: HomeAssistant) -> None:
    entry, sent, said = await _someone_at_the_door(hass)
    assert len(sent) == 1 and sent[0].data["message"] == "someone at the door"
    await entry.runtime_data.clipwatch.async_watch(
        _door_review("A delivery driver left a parcel by the front door"), frigate_summary=True)
    await hass.async_block_till_done()
    assert len(sent) == 2 and len(said) == 1  # the phone is updated; nothing more is said aloud
    first, update = sent[0].data, sent[1].data
    assert update["data"]["tag"] == first["data"]["tag"] and update["data"]["alert_once"] is True
    assert update["message"] == "A delivery driver left a parcel by the front door."
    assert update["title"].endswith("Delivery")
    row = next(i for i in entry.runtime_data.timeline.items if i["kind"] == "visitor")
    assert row["text"] == "a delivery driver left a parcel by the front door" and row["detail"] == "delivery"


async def test_the_door_alert_stays_as_it_was_when_switched_off(hass: HomeAssistant) -> None:
    entry, sent, _said = await _someone_at_the_door(hass, door_alert_details=False)
    await entry.runtime_data.clipwatch.async_watch(_door_review("A woman waits by the door"), frigate_summary=True)
    await hass.async_block_till_done()
    assert len(sent) == 1
    row = next(i for i in entry.runtime_data.timeline.items if i["kind"] == "visitor")
    assert row["text"] == "a woman waits by the door"  # the timeline is right either way


async def test_a_door_alert_not_sent_is_not_sent_late(hass: HomeAssistant) -> None:
    entry, sent, _said = await _someone_at_the_door(hass, notify_when=["critical"])
    await entry.runtime_data.clipwatch.async_watch(_door_review("A woman waits by the door"), frigate_summary=True)
    await hass.async_block_till_done()
    assert not sent


async def test_an_alert_sent_as_plain_text_is_not_sent_again(hass: HomeAssistant) -> None:
    entry, sent, _said = await _someone_at_the_door(hass, phone_buttons=[])  # not a companion app: text only
    await entry.runtime_data.clipwatch.async_watch(_door_review("A woman waits by the door"), frigate_summary=True)
    await hass.async_block_till_done()
    assert not sent


async def test_an_older_visits_news_does_not_replace_a_newer_alert(hass: HomeAssistant) -> None:
    entry, sent, _said = await _someone_at_the_door(hass)
    rt = entry.runtime_data
    old = next(i for i in rt.timeline.items if i["kind"] == "visitor")
    rt.timeline.add("visitor", "two children", "child")
    await hass.async_block_till_done()
    assert len(sent) == 2
    rt.notifier.door_update(old, "A courier called.", "delivery")
    await hass.async_block_till_done()
    assert len(sent) == 2  # the phone shows one door alert, and the newer caller is on it


async def test_plain_door_alerts_stay_separate(hass: HomeAssistant) -> None:
    from homeassistant.helpers import entity_registry as er

    er.async_get(hass).async_get_or_create("notify", "mobile_app", "phone", suggested_object_id="my_phone")
    entry, sent, _said = await _someone_at_the_door(hass, phone_buttons=[])
    rt = entry.runtime_data
    old = next(i for i in rt.timeline.items if i["kind"] == "visitor")
    rt.timeline.add("visitor", "two children", "child")
    await hass.async_block_till_done()
    tags = [call.data["data"]["tag"] for call in sent]
    assert len(set(tags)) == 2  # without buttons each caller keeps an alert of their own
    rt.notifier.door_update(old, "A courier called.", "delivery")
    await hass.async_block_till_done()
    assert sent[-1].data["data"]["tag"] == tags[0] and sent[-1].data["message"] == "A courier called."


async def test_someone_from_the_house_at_the_door(hass: HomeAssistant) -> None:
    entry, sent, said = await _someone_at_the_door(hass)
    rt = entry.runtime_data
    rt.visitors.summary_arrived({"time": dt_util.utcnow().isoformat(), "camera": "doorbell", "kind": "household",
                                 "summary": "A person with a bicycle unlocks the door.", "whose": "Alex"})
    await hass.async_block_till_done()
    visit = rt.visitors.log[0]
    assert visit["household"] is True and rt.visitors.today() == [] and "Alex" not in json.dumps(visit)
    row = next(i for i in rt.timeline.items if "from the house" in i["text"])
    assert row["kind"] == "noticed" and "front door opened" not in row["detail"]
    assert sent[-1].data["message"] == "Probably Alex, not a visitor. A person with a bicycle unlocks the door."
    assert len(said) == 1 and "Alex" not in str(said[0].data)


async def test_a_household_guess_without_a_name_stays_a_visit(hass: HomeAssistant) -> None:
    entry, _sent, _said = await _someone_at_the_door(hass)
    rt = entry.runtime_data
    rt.visitors.summary_arrived({"time": dt_util.utcnow().isoformat(), "camera": "doorbell", "kind": "household",
                                 "summary": "A person tries a key in the door.", "whose": None})
    visit = rt.visitors.log[0]
    assert not visit.get("household") and visit["description"] == "a person tries a key in the door"


async def test_two_callers_within_minutes_are_both_described(hass: HomeAssistant) -> None:
    """Frigate's note for a visit that's waiting for it isn't dropped by the pause between notes."""
    entry, _sent, _said = await _someone_at_the_door(hass)
    cw = entry.runtime_data.clipwatch
    cw._last["doorbell"] = dt_util.utcnow()
    out = await cw.async_watch(_door_review("A woman waits by the door"), frigate_summary=True)
    assert "recorded" in out
    out = await cw.async_watch(_door_review("A woman waits by the door", rid="rev2"), frigate_summary=True)
    assert out == {"skipped": "cooldown"}  # nobody is waiting for this one
