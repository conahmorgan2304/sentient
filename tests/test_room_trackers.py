"""Room trackers (Bermuda and the like): say things where someone's phone is, else fall back to motion."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.room_trackers import describe, tracked_areas
from custom_components.sentient.selftest import UNVERIFIED_EVIDENCE
from tests.test_init import OPTIONS, ROOMS, _Clock, _rooms, _setup

PHONE = "sensor.bermuda_phone_area"
BASE = {**OPTIONS, "speakers": ["assist_satellite.kitchen", "assist_satellite.living", "assist_satellite.hallway"],
        "motion_window": 10, "room_tracking": True, "room_trackers": [PHONE]}


async def _house(hass, freezer, **extra):
    clock = _Clock(freezer)
    entry = await _setup(hass, {**BASE, **extra})
    ids = await _rooms(hass, ROOMS)
    calls = async_mock_service(hass, "assist_satellite", "announce")
    # someone moving about in the living room, the phone's owner sitting still in the kitchen
    clock.at(4)
    hass.states.async_set("binary_sensor.living_motion", "on", {"device_class": "motion"})
    clock.back()
    return entry, ids, calls


_SAID = iter(range(1000))


async def _say(hass):
    # a different message each time: the same words to the same speaker straight after are held as a repeat
    res = await hass.services.async_call(DOMAIN, "say", {"message": f"Hello number {next(_SAID)}"}, blocking=True,
                                         return_response=True)
    return sorted(res["speakers"])


async def test_said_where_the_phone_is_not_where_the_motion_is(hass: HomeAssistant, freezer) -> None:
    entry, ids, calls = await _house(hass, freezer)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    assert await _say(hass) == ["assist_satellite.kitchen"]
    assert [e for c in calls for e in c.data["entity_id"]] == ["assist_satellite.kitchen"]
    assert entry.runtime_data.speech.tracked_route
    assert describe(hass, entry.runtime_data.options) == [
        {"tracker": "My phone Area", "entity_id": PHONE, "room": "Kitchen"}]
    # it moves with the phone
    hass.states.async_set(PHONE, "Hallway", {"area_id": ids["Hallway"]})
    assert await _say(hass) == ["assist_satellite.hallway"]


async def test_falls_back_to_motion_when_no_tracker_knows(hass: HomeAssistant, freezer) -> None:
    entry, ids, _ = await _house(hass, freezer)
    for state in ("unknown", "unavailable", "not_home", ""):
        hass.states.async_set(PHONE, state)
        assert await _say(hass) == ["assist_satellite.living"], state  # motion, as before
        assert not entry.runtime_data.speech.tracked_route
    # a room without a speaker (the bathroom): the phone can't be spoken to there, so motion decides
    bathroom = ar.async_get(hass).async_create("Bathroom")
    hass.states.async_set(PHONE, "Bathroom", {"area_id": bathroom.id})
    assert await _say(hass) == ["assist_satellite.living"]
    # a tracker that names a room that isn't an area
    hass.states.async_set(PHONE, "Somewhere odd")
    assert await _say(hass) == ["assist_satellite.living"]


async def test_off_by_default_and_when_switched_off(hass: HomeAssistant, freezer) -> None:
    entry, ids, _ = await _house(hass, freezer, room_tracking=False)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    assert await _say(hass) == ["assist_satellite.living"]
    assert tracked_areas(hass, {"room_trackers": [PHONE]}) == []  # not set: off
    assert describe(hass, {"room_trackers": [PHONE]}) == []


async def test_matches_by_area_name_or_alias_without_an_area_id(hass: HomeAssistant, freezer) -> None:
    _, ids, _ = await _house(hass, freezer)
    hass.states.async_set(PHONE, "kitchen")  # any case
    assert await _say(hass) == ["assist_satellite.kitchen"]
    ar.async_get(hass).async_update(ids["Living Room"], aliases={"Lounge"})
    hass.states.async_set(PHONE, "Lounge")
    assert await _say(hass) == ["assist_satellite.living"]


async def test_two_people_in_two_rooms_both_hear(hass: HomeAssistant, freezer) -> None:
    other = "sensor.bermuda_tag_area"
    _, ids, _ = await _house(hass, freezer, room_trackers=[PHONE, other])
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    hass.states.async_set(other, "Hallway", {"area_id": ids["Hallway"]})
    assert await _say(hass) == ["assist_satellite.hallway", "assist_satellite.kitchen"]
    hass.states.async_set(other, "Kitchen", {"area_id": ids["Kitchen"]})  # same room: said once
    assert await _say(hass) == ["assist_satellite.kitchen"]


async def test_a_named_speaker_still_wins(hass: HomeAssistant, freezer) -> None:
    _, ids, calls = await _house(hass, freezer)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    res = await hass.services.async_call(DOMAIN, "say", {"message": "Hi", "speaker": "assist_satellite.living"},
                                         blocking=True, return_response=True)
    assert res["speakers"] == ["assist_satellite.living"]


async def test_a_phone_doesnt_make_the_house_think_someone_is_up(hass: HomeAssistant, freezer) -> None:
    """Only for choosing where to speak: a phone on a bedside table at 3am mustn't count as someone about."""
    clock = _Clock(freezer)
    entry = await _setup(hass, BASE)
    ids = await _rooms(hass, ROOMS)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    clock.back()
    assert entry.runtime_data.tracker.best_area() is None
    assert entry.runtime_data.tracker.occupied_areas() == []


async def test_a_backup_speaker_in_the_tracked_room_is_used(hass: HomeAssistant, freezer) -> None:
    """16 Nov live: the phone was in the living room, whose speaker is backup-only, and the motion guess (upstairs and
    the kitchen) was used instead."""
    entry, ids, _ = await _house(hass, freezer, fallback_speakers=["assist_satellite.living"])
    # motion in the kitchen now, so the main speakers have somewhere busy
    hass.states.async_set("binary_sensor.kitchen_motion", "on", {"device_class": "motion"})
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    assert await _say(hass) == ["assist_satellite.living"]
    assert entry.runtime_data.speech.tracked_route
    # not tracked: backups still wait for the main rooms to be empty, as before
    hass.states.async_set(PHONE, "unknown")
    assert await _say(hass) == ["assist_satellite.kitchen"]
    assert not entry.runtime_data.speech.tracked_route


async def test_a_room_with_a_main_and_a_backup_speaker_uses_the_main_one(hass: HomeAssistant, freezer) -> None:
    from homeassistant.helpers import entity_registry as er

    entry, ids, _ = await _house(hass, freezer, fallback_speakers=["assist_satellite.living"],
                                 speakers=["assist_satellite.living", "assist_satellite.kitchen",
                                           "assist_satellite.lounge_two"])
    ents = er.async_get(hass)
    extra = ents.async_get_or_create("assist_satellite", "test", "lounge_two", suggested_object_id="lounge_two")
    ents.async_update_entity(extra.entity_id, area_id=ids["Living Room"])
    hass.states.async_set("assist_satellite.lounge_two", "idle")
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    assert await _say(hass) == ["assist_satellite.lounge_two"]


async def test_the_voice_and_the_self_test_know_where_the_phone_is(hass: HomeAssistant, freezer) -> None:
    from homeassistant.helpers import llm

    from custom_components.sentient.room_trackers import whose

    entry, ids, _ = await _house(hass, freezer)
    rt = entry.runtime_data

    async def prompt() -> str:
        return (await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                     assistant=None, device_id=None))).api_prompt

    assert whose("My phone Area") == "My phone" and whose("Area") == "Area"
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    assert "My phone: Kitchen" in await prompt()
    q = {q.key: q for q in rt.selftest.household_questions(rt)}["room tracker"]
    assert q.ask == "Which room is My phone in?"
    assert q.check("It's in the kitchen.")[0] and not q.check("It's in the hallway.")[0]
    # not seen: the voice is told it can't tell, and the self-test doesn't ask
    hass.states.async_set(PHONE, "unknown", {"friendly_name": "My phone Area"})
    assert "My phone: not seen in any room just now" in await prompt()
    assert "room tracker" not in {q.key for q in rt.selftest.household_questions(rt)}
    # guests visiting: kept out of the prompt
    rt.speech.guest_mode = True
    assert "Room trackers" not in await prompt()


async def test_whos_where_does_not_hide_where_the_phone_is(hass: HomeAssistant, freezer) -> None:
    """31 Dec, live: "Know who's where" replaced the phone's line, so the voice searched the exposed devices for
    "Conah's phone Area", failed, and fetched the whole house to answer."""
    from homeassistant.helpers import llm

    entry, ids, _ = await _house(hass, freezer, who_where=True)
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    hass.states.async_set("person.alex", "home", {"friendly_name": "Alex"})
    prompt = (await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                   assistant=None, device_id=None))).api_prompt
    assert "Who's where" in prompt and "My phone: Kitchen" in prompt


async def test_the_self_test_accepts_a_room_the_tracker_gave_while_it_was_asked(hass: HomeAssistant, freezer) -> None:
    """10 Dec 03:25: the phone read Bedroom, hallway, Bedroom within five seconds. The question was built on
    Bedroom, the voice read the hallway in between and was marked wrong, although it had said what the tracker said."""
    entry, ids, _ = await _house(hass, freezer)
    rt = entry.runtime_data
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    q = {q.key: q for q in rt.selftest.household_questions(rt)}["room tracker"]
    assert q.watch == (PHONE,)
    stop = rt.selftest._watch(q)
    hass.states.async_set(PHONE, "Hallway", {"area_id": ids["Hallway"]})
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"]})
    await hass.async_block_till_done()
    stop()
    assert q.check("It's in the hallway.")[0] and q.check("It's in the kitchen.")[0]
    assert not q.check("It's in the living room.")[0]  # a room it never gave is still wrong
    assert "or the" in q.check("x")[1]
    # changes after the question was graded are not counted
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    await hass.async_block_till_done()
    assert not q.check("It's in the living room.")[0]


async def test_the_self_test_forgets_the_room_from_when_the_question_was_built(hass: HomeAssistant, freezer) -> None:
    """Built on the kitchen, but the phone has moved on before the question is asked: the kitchen is now wrong."""
    entry, ids, _ = await _house(hass, freezer)
    rt = entry.runtime_data
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    q = {q.key: q for q in rt.selftest.household_questions(rt)}["room tracker"]
    hass.states.async_set(PHONE, "Living Room", {"area_id": ids["Living Room"]})
    stop = rt.selftest._watch(q)
    await hass.async_block_till_done()
    stop()
    assert q.check("It's in the living room.")[0] and not q.check("It's in the kitchen.")[0]
    assert q.check("x")[1] == "the Living Room"


# These cases run the same capture/grade/summary path as the nightly test,
# with synthetic tracker reports and no provider or device calls.
@pytest.mark.parametrize(("baseline", "changes", "answer", "outcome", "right"), [
    ("Hallway", ("remove",), "It's in the Hallway.", "correct", True),
    ("Hallway", ("unknown",), "It's in the Hallway.", "correct", True),
    ("Hallway", ("Kitchen", "remove"), "It's in the Kitchen.", "correct", True),
    ("Hallway", ("Kitchen", "unknown", "Hallway"), "It's in the Kitchen.", "correct", True),
    ("remove", (), "It's in the Kitchen.", UNVERIFIED_EVIDENCE, False),
    ("unknown", (), "I don't know.", UNVERIFIED_EVIDENCE, False),
    ("unknown", ("Hallway",), "It's in the Hallway.", "correct", True),
    ("Hallway", ("remove",), "It's in the Living Room.", "incorrect_answer", False),
    ("Hallway", (), "It's in the Kitchen.", "incorrect_answer", False),
    ("Hallway", (), "It's in the Hallwayette.", "incorrect_answer", False),
    ("Hallway", (), "It's not in the Hallway; it's in the Living Room.", "incorrect_answer", False),
    ("Hallway", (), "It's in the Hallway and in the Living Room.", "incorrect_answer", False),
    ("Hallway", (), "It isn't in the Hallway.", "incorrect_answer", False),
    ("Hallway", (), "Maybe the Hallway.", "incorrect_answer", False),
    ("Hallway", (), "I think it's in the Hallway.", "incorrect_answer", False),
    ("Hallway", (), "It might be in the Hallway.", "incorrect_answer", False),
    ("Hallway", (), "The Hallway?", "incorrect_answer", False),
    ("Hallway", (), "The phone was in the Hallway earlier.", "incorrect_answer", False),
    ("Hallway", ("Kitchen",), "It's in the Hallway or the Kitchen.", "incorrect_answer", False),
    ("Hallway", (), "Hallway, probably.", "incorrect_answer", False),
    ("Hallway", (), "Hallway", "correct", True),
    ("Hallway", (), "The Hallway.", "correct", True),
    ("Hallway", (), "My phone is located in the Hallway.", "correct", True),
    ("Hallway", (), "Your phone is currently in the Hallway.", "correct", True),
    ("Hallway", (), "Your phone’s in the Hallway.", "correct", True),
    ("Hallway", (), "It’s in the Hallway right now.", "correct", True),
    ("unknown", (), "Maybe the Hallway.", UNVERIFIED_EVIDENCE, False),
])
async def test_room_selftest_runner_uses_only_observed_rooms(hass, freezer, baseline, changes, answer, outcome, right):
    entry, ids, _ = await _house(hass, freezer, voice_agent="conversation.ai", self_test="nightly")
    rt = entry.runtime_data
    test = rt.selftest
    hass.states.async_set(PHONE, "Kitchen", {"area_id": ids["Kitchen"], "friendly_name": "My phone Area"})
    q = next(q for q in test.household_questions(rt) if q.key == "room tracker")

    def report(value):
        if value == "remove":
            hass.states.async_remove(PHONE)
        else:
            # A stale area attribute on an unknown report isn't evidence.
            hass.states.async_set(PHONE, value, {"area_id": ids.get(value, ids["Kitchen"])})
    report(baseline)
    await hass.async_block_till_done()

    async def converse(_hass, text, cid, context, **kw):
        for value in changes:
            report(value)
        await hass.async_block_till_done()
        return SimpleNamespace(conversation_id=cid, response=SimpleNamespace(
            speech={"plain": {"speech": answer}}, response_type="query_answer"))

    with (patch.object(type(test), "questions", return_value=[q]),
          patch("homeassistant.components.conversation.async_converse", side_effect=converse) as model):
        result = await test.async_run(force=True)
    model.assert_awaited_once()
    row, = result["results"]
    assert row["right"] is right and row["outcome"] == outcome
    unknown, wrong = int(outcome == UNVERIFIED_EVIDENCE), int(not right and outcome != UNVERIFIED_EVIDENCE)
    summary = test.summary()
    assert (summary["right"], summary["total"], summary["unverified"], summary["failed"]) == (int(right), 1, unknown, wrong)
    assert len(test.issues()) == wrong
    timeline = next(i for i in rt.timeline.items if i["text"].startswith("Self-test:"))
    assert timeline["kind"] == ("health" if wrong else "mind")
    assert ("not verified" in timeline["text"]) == bool(unknown)
    # A later room report cannot turn a wrong answer into a pass.
    report("Living Room")
    await hass.async_block_till_done()
    assert not q.check("It's in the Living Room.")[0]
    assert not rt.conversations.test_tools and rt.conversations.testing is None


@pytest.mark.parametrize(("case", "expected"), [
    ("failed_conversation", "conversation_failure"),
    ("tool_error", "tool_error"),
    ("action", "unexpected_action"),
    ("revoked", UNVERIFIED_EVIDENCE),
    ("guest", "skipped"),
])
async def test_room_evidence_gaps_do_not_hide_independent_failures_or_privacy(hass, freezer, case, expected):
    entry, ids, _ = await _house(hass, freezer, voice_agent="conversation.ai", self_test="nightly")
    rt, test = entry.runtime_data, entry.runtime_data.selftest
    hass.states.async_set(PHONE, "Hallway", {"area_id": ids["Hallway"], "friendly_name": "My phone Area"})
    q = next(q for q in test.household_questions(rt) if q.key == "room tracker")
    if case not in ("revoked", "guest"):
        hass.states.async_remove(PHONE)
    await hass.async_block_till_done()

    async def converse(_hass, text, cid, context, **kw):
        if case == "revoked":
            test.options["room_trackers"] = []
        elif case == "guest":
            rt.speech.guest_mode = True
        elif case == "tool_error":
            rt.conversations._chat(cid, "content_added", {"content": {
                "role": "tool_result", "tool_name": "sentient_devices", "tool_result": {"error": "unavailable"},
            }})
        return SimpleNamespace(conversation_id=cid, response=SimpleNamespace(
            speech={"plain": {"speech": "It's in the Hallway."}},
            response_type="error" if case == "failed_conversation" else "query_answer"))

    with (patch.object(type(test), "questions", return_value=[q]),
          patch.object(type(test), "_tools_used", return_value=["HassTurnOn"] if case == "action" else []),
          patch("homeassistant.components.conversation.async_converse", side_effect=converse)):
        result = await test.async_run(force=True)
    if case == "guest":
        assert result == {"skipped": "guest mode changed during the self-test"} and not test.last
    else:
        row, = result["results"]
        assert not row["right"] and row["outcome"] == expected
        assert len(test.issues()) == int(expected != UNVERIFIED_EVIDENCE)
        if case == "revoked":
            assert "Hallway" not in row["expected"]


async def test_older_room_result_is_not_rejudged_with_current_tracker(hass, freezer):
    entry, ids, _ = await _house(hass, freezer, voice_agent="conversation.ai", self_test="nightly")
    rt, test = entry.runtime_data, entry.runtime_data.selftest
    hass.states.async_set(PHONE, "Hallway", {"area_id": ids["Hallway"], "friendly_name": "My phone Area"})
    q = next(q for q in test.household_questions(rt) if q.key == "room tracker")
    # Today's room matches the recorded answer, but we no longer have the
    # old question's observations to establish that the historical grade was wrong.
    row = {"key": q.key, "question": q.ask, "kind": q.kind, "answer": "It's in the Hallway.",
           "right": False, "expected": "the Hallway", "outcome": "incorrect_answer"}
    test.last = {"results": [dict(row)]}
    with patch.object(type(test), "questions", return_value=[q]):
        assert test.rejudge() == 0
    assert test.last["results"] == [row]



@pytest.mark.parametrize(("extra", "observed", "answer", "right"), [
    ("Upper Hallway", "Hallway", "It's in the Upper Hallway.", False),
    ("Upper Hallway", "Upper Hallway", "It's in the Upper Hallway.", True),
    ("Upper Hallway", "Hallway", "It's in the Hallway.", True),
    ("The Hallway", "Hallway", "It's in the Hallway.", False),
    ("The Hallway", "The Hallway", "It's in the The Hallway.", True),
    ("Hallway Right Now", "Hallway", "It's in the Hallway right now.", False),
])
async def test_room_selftest_runner_resolves_full_unambiguous_room_labels(hass, freezer, extra, observed, answer, right):
    entry, ids, _ = await _house(hass, freezer, voice_agent="conversation.ai", self_test="nightly")
    rt, test = entry.runtime_data, entry.runtime_data.selftest
    ids[extra] = ar.async_get(hass).async_create(extra).id
    hass.states.async_set(PHONE, observed, {"area_id": ids[observed], "friendly_name": "My phone Area"})
    q = next(q for q in test.household_questions(rt) if q.key == "room tracker")

    async def converse(_hass, text, cid, context, **kw):
        return SimpleNamespace(conversation_id=cid, response=SimpleNamespace(
            speech={"plain": {"speech": answer}}, response_type="query_answer"))

    with (patch.object(type(test), "questions", return_value=[q]),
          patch("homeassistant.components.conversation.async_converse", side_effect=converse) as model):
        result = await test.async_run(force=True)
    model.assert_awaited_once()
    row, = result["results"]
    assert row["right"] is right and row["outcome"] == ("correct" if right else "incorrect_answer")
    assert len(test.issues()) == int(not right)


async def test_named_room_tracker_question_uses_current_reading_without_cloud(hass, freezer):
    from unittest.mock import AsyncMock
    from custom_components.sentient.instant import async_answer

    entry, ids, _ = await _house(hass, freezer, instant_answers=True, personal_find_phone=True)
    rt = entry.runtime_data
    hass.states.async_set(PHONE,'Kitchen',{'area_id':ids['Kitchen'],'friendly_name':"Morgan's phone Area"})
    ask = lambda text: async_answer(hass, rt, text, None)  # noqa: E731
    assert await ask("Which room is Morgan's phone in?") == "The room tracker reports Morgan's phone in the Kitchen."
    hass.states.async_set(PHONE,'Hallway',{'area_id':ids['Hallway'],'friendly_name':"Morgan's phone Area"})
    assert await ask("Where is Morgan's phone?") == "The room tracker reports Morgan's phone in the Hallway."
    assert await ask("Where is Morgan?") is None  # the phone does not establish where a person is
    assert await ask("Where is my phone?") is None  # PersonalAssistance remains authoritative
    assert await ask("Where was Morgan's phone yesterday?") is None
    rt.profiles = SimpleNamespace(for_device=lambda _:None,for_speaker=lambda _:None,
                                  for_area=lambda area:{'private':True} if area==ids['Hallway'] else None)
    assert await ask("Where is Morgan's phone?") == "I can't verify that device's current room."
    rt.profiles.for_area=lambda _:None
    with patch('custom_components.sentient.llm_api._entity_read_permission',new=AsyncMock(return_value=lambda _:False)):
        assert await ask("Where is Morgan's phone?") == "I can't verify that device's current room."
    rt.speech.guest_mode=True
    assert await ask("Where is Morgan's phone?") is None
    rt.speech.guest_mode=False
    hass.states.async_set(PHONE,'unknown',{'friendly_name':"Morgan's phone Area"})
    assert await ask("Where is Morgan's phone?") == "I can't verify that device's current room."


async def test_conversation_answers_named_tracker_without_provider(hass):
    from unittest.mock import AsyncMock
    from tests.test_voice_sessions_control import agent, request, response

    area = ar.async_get(hass).async_create('Kitchen')
    hass.states.async_set(PHONE, 'Kitchen', {'area_id': area.id, 'friendly_name': "Morgan's phone Area"})
    obj, _ = agent(hass, {'instant_answers': True, 'room_tracking': True, 'room_trackers': [PHONE]})
    with patch.object(obj, '_async_process_legacy', AsyncMock(return_value=response('from the AI'))) as ai:
        result = await obj.async_process(request("Which room is Morgan's phone in?", cid=None))
        assert result.response.speech['plain']['speech'] == "The room tracker reports Morgan's phone in the Kitchen."
        ai.assert_not_awaited()


async def test_tracker_prompt_skips_private_and_unreadable_targets(hass, freezer):
    from homeassistant.helpers import llm
    from unittest.mock import AsyncMock

    entry, ids, _ = await _house(hass, freezer)
    rt = entry.runtime_data
    hass.states.async_set(PHONE, 'Kitchen', {'area_id': ids['Kitchen'], 'friendly_name': "Morgan's phone Area"})

    async def prompt():
        return (await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                       assistant=None, device_id=None))).api_prompt
    assert "Morgan's phone: Kitchen" in await prompt()
    rt.profiles = SimpleNamespace(for_device=lambda _: None, for_speaker=lambda _: None,
                                  for_area=lambda area: {'private': area == ids['Kitchen']})
    assert "Morgan's phone: Kitchen" not in await prompt()
    rt.profiles.for_area = lambda _: None
    with patch('custom_components.sentient.llm_api._entity_read_permission', new=AsyncMock(return_value=lambda eid: eid != PHONE)):
        assert "Morgan's phone: Kitchen" not in await prompt()
