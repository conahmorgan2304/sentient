"""Counts, times and temperatures from the record: the counting rules, the time words, and who may be told."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry, entity_registry, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import household_facts as facts
from custom_components.sentient.llm_api import HistoryTool
from tests.household_day import BACK, HEATING, WINDOW, at, live_through, put
from tests.test_guarded_command_reply import assist, power  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401
from tests.test_household_questions import LIVE, ask

START, END = at(18, "08:00"), at(18, "12:00")
COUNT = "How many times did the back door open today?"


def rows(*items):
    return [SimpleNamespace(state=state, attributes={}, last_updated=START + timedelta(minutes=minute)) for minute, state in items]


def folded(*items):
    return facts.fold("binary_sensor", rows(*items), START, END)


def test_a_drop_out_isnt_an_opening():
    found = folded((-5, "off"), (60, "unavailable"), (62, "off"), (90, "on"), (95, "off"))
    assert [state for _, state in found["changes"]] == [True, False]
    assert found["seconds"] == 300 and not found["partial"]


def test_a_change_nobody_saw_makes_it_at_least():
    found = folded((-5, "off"), (60, "unavailable"), (61, "on"), (70, "off"))
    assert [state for _, state in found["changes"]] == [False] and found["partial"]


def test_a_long_hole_is_left_out_of_the_time_on():
    found = folded((-5, "on"), (60, "unavailable"), (180, "on"))
    assert found["seconds"] == (60 + 60) * 60 and found["partial"]


def test_repeated_rows_arent_changes():
    assert len(folded((-5, "off"), (10, "on"), (11, "on"), (12, "on"), (13, "off"))["changes"]) == 2


def test_nothing_known_is_nothing_said():
    assert folded((10, "unknown")) is None


@pytest.mark.parametrize(("words", "start", "end"), [
    ("today", (18, "00:00"), (18, "20:00")), ("yesterday", (17, "00:00"), (18, "00:00")),
    ("last night", (17, "18:00"), (18, "07:00")), ("this morning", (18, "00:00"), (18, "12:00")),
    ("yesterday evening", (17, "17:00"), (18, "00:00")), ("since 3", (18, "15:00"), (18, "20:00")),
    ("since 9 30 am", (18, "09:30"), (18, "20:00")), ("since 11pm", (17, "23:00"), (18, "20:00")),
    ("between 9 and 5", (18, "09:00"), (18, "17:00")), ("between 22 00 and 6 am yesterday", (17, "22:00"), (18, "06:00")),
    ("in the last hour", (18, "19:00"), (18, "20:00")), ("on wednesday", (16, "00:00"), (17, "00:00")),
])
def test_time_words(words, start, end):
    found = facts.window(words, at(18, "20:00"))
    assert (found.start, found.end) == (at(*start), at(*end))


@pytest.mark.parametrize("words", ["between 9 and 5", "tonight"])
def test_a_time_that_hasnt_come_yet_isnt_answered(words):
    assert facts.window(words, at(18, "06:00")) is None


def test_the_day_the_clocks_change_is_the_right_length():
    now = dt_util.as_utc(dt_util.parse_datetime("2026-11-02T12:00:00").replace(tzinfo=dt_util.get_default_time_zone()))
    day = facts.window("yesterday", now)
    assert day.end - day.start == timedelta(hours=25)


@pytest.mark.parametrize(("local_now", "day_hours"), [
    ("2026-03-09T12:00:00", 23), ("2026-11-02T12:00:00", 25),
])
def test_since_yesterday_starts_at_local_midnight_across_clock_change(local_now, day_hours):
    now = dt_util.as_utc(dt_util.parse_datetime(local_now).replace(tzinfo=dt_util.get_default_time_zone()))
    yesterday = facts.window("yesterday", now)
    since = facts.window("since yesterday", now)
    assert yesterday.end - yesterday.start == timedelta(hours=day_hours)
    assert since.start == yesterday.start and since.end == now


@pytest.mark.parametrize("text", [
    "Turn on the kitchen light", "Open the back door", "How many times should I open the window today?",
    "How many times did the back door and front door open today?", "When did the back door open and who was there?",
    "How long is the film?", "How many times did it open today and yesterday morning?",
    "Did I leave the oven on?", "How long does it take to boil an egg?", "Is it warmer than yesterday?",
    "When will the heating come on?", "How many lights do we have?", "Did you turn on the light today?" * 5,
])
def test_leaves_other_things_alone(text):
    assert facts.requested(text) is None


@pytest.fixture
async def house(recorder_mock, hass, assist, registered_speaker, freezer):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE)
    await live_through(hass, freezer)
    device, satellite, area = registered_speaker
    return SimpleNamespace(turn=turn, provider=provider, rt=rt, area=area, freezer=freezer,
                           where=dict(context=Context(), device=device, satellite=satellite))


async def said(house, text, cid=None, **where):
    return await ask(house.turn, house.provider, text, {**house.where, **where}, cid)


async def test_switched_off_does_nothing(house):
    house.rt.options["household_facts"] = False
    answer, how, _, _ = await said(house, "How long was the heating on today?")
    assert how == "ai"
    answer, how, _, _ = await said(house, COUNT)
    assert "Home Assistant recorded 3 verified openings" in answer


async def test_a_speaker_that_isnt_allowed_history_gets_none(house):
    house.rt.options["history_from_speakers"] = False
    answer, how, _, _ = await said(house, COUNT)
    assert "three" not in answer and "sign in" in answer


async def test_guests_and_private_rooms_get_none(hass, house):
    house.rt.speech.guest_mode = True
    answer, _, _, _ = await said(house, COUNT)
    assert "three" not in answer and "16:40" not in answer


async def test_a_light_in_a_private_room_still_counts_when_its_on_now(hass, house):
    """27 Dec: "are all the lights off?" left out the boys' light, which was on. What was on earlier stays private."""
    area = area_registry.async_get(hass).async_get_or_create("Boys room")
    entry = entity_registry.async_get(hass).async_get_or_create("light", "test", "boys", suggested_object_id="boys_light")
    entity_registry.async_get(hass).async_update_entity(entry.entity_id, area_id=area.id)
    hass.states.async_set("light.boys_light", "on", {"friendly_name": "Boys light"})
    async_expose_entity(hass, "conversation", "light.boys_light", True)
    house.rt.profiles.for_area = lambda found: {"private": True} if found == area.id else None
    answer, how, _, _ = await said(house, "Are all the lights off?")
    assert how == "local" and answer.startswith("No") and "Boys light" in answer
    _, how, _, _ = await said(house, "How long was the boys light on today?")
    assert how == "ai"


async def test_a_window_that_cant_be_read_is_never_called_shut(hass, house):
    hass.states.async_set(WINDOW, "unavailable", {"friendly_name": "Kitchen Window", "device_class": "window"})
    hass.states.async_set("binary_sensor.loft", "off", {"friendly_name": "Loft Window", "device_class": "window"})
    async_expose_entity(hass, "conversation", "binary_sensor.loft", True)
    answer, how, _, _ = await said(house, "Are all the windows closed?")
    assert how == "local" and not answer.startswith("Yes") and "Kitchen Window" in answer


async def test_a_hidden_second_device_with_the_name_is_never_chosen_between(hass, house):
    hass.states.async_set("binary_sensor.other", "on", {"friendly_name": "Back Door", "device_class": "door"})
    async_expose_entity(hass, "conversation", "binary_sensor.other", False)
    _, how, _, _ = await said(house, COUNT)
    assert how == "ai"


async def test_a_device_kept_from_voice_isnt_told(hass, house):
    async_expose_entity(hass, "conversation", BACK, False)
    _, how, _, _ = await said(house, COUNT)
    assert how == "ai"


async def test_a_thermostat_that_doesnt_say_when_its_heating_is_left_to_the_ai(hass, house):
    hass.states.async_set("climate.other", "heat", {"friendly_name": "Bathroom heating"})
    async_expose_entity(hass, "conversation", "climate.other", True)
    await async_wait_recording_done(hass)
    _, how, _, _ = await said(house, "How long was the bathroom heating on today?")
    assert how == "ai"


async def test_a_follow_up_isnt_carried_to_another_speaker(house):
    _, _, _, cid = await said(house, COUNT)
    _, how, _, _ = await said(house, "And yesterday?", satellite=None, device="other_speaker")
    answer, _, _, _ = await said(house, "And yesterday?", satellite=None, device="other_speaker")
    assert "twice" not in answer


async def test_a_follow_up_ends_after_two_minutes(house):
    await said(house, COUNT)
    house.freezer.tick(timedelta(minutes=3))
    answer, _, _, _ = await said(house, "And yesterday?")
    assert "twice" not in answer


async def test_a_follow_up_ends_when_something_else_is_asked(house):
    _, _, _, cid = await said(house, COUNT)
    await said(house, "What time is it?", cid)
    answer, _, _, _ = await said(house, "And yesterday?", cid)
    assert "twice" not in answer


async def test_a_new_typed_conversation_starts_afresh(house, hass_admin_user):
    signed_in = dict(context=Context(user_id=hass_admin_user.id), satellite=None, device=None)
    _, _, _, cid = await said(house, COUNT, **signed_in)
    answer, _, _, _ = await said(house, "And yesterday?", **signed_in)
    assert "twice" not in answer
    _, _, _, cid = await said(house, COUNT, **signed_in)
    answer, _, _, _ = await said(house, "And yesterday?", cid, **signed_in)
    assert "twice" in answer


async def test_time_switched_off_makes_a_count_at_least(house, monkeypatch):
    """Home Assistant was down for an hour: a door could have opened without being seen."""
    monkeypatch.setattr(facts, "_downtime", lambda *_: 3600)
    answer, how, _, _ = await said(house, COUNT)
    assert how == "local" and "at least three times" in answer


async def test_the_ai_tool_gives_the_same_figures(hass, house):
    async def tool(**args):
        context = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
        return await HistoryTool().async_call(hass, llm.ToolInput("sentient_history", {"hours": 24, **args}), context)

    found = await tool(what="back door", period="today")
    assert found["times_it_opened"] == 3 and found["opened"][-1] == "at 16:40" and found["total_time_open"] == "12 minutes"
    found = await tool(what="heating", period="yesterday")
    assert found["times_it_came_on"] == 2 and found["total_time_on"] == "3 hours and 30 minutes"
    found = await tool(what="bedroom", period="last night", summary="temperature")
    assert found["lowest"] == "15.5°C at 03:00"
    # The agent can include the measurement in its subject, not just the room.
    assert await tool(what="Bedroom temperature", period="last night", summary="temperature") == found
    assert await tool(what="the bedroom temperature", period="last night", summary="temperature") == found
    assert "error" in await tool(what="back door", period="a while back")


@pytest.mark.parametrize("collision", ["exact_no_sensor", "private_exact", "duplicate_exact", "floor_exact",
                                       "floor_base", "private_base", "hidden_sensor"])
async def test_temperature_tool_subject_never_silently_changes_room(hass, house, collision):
    from homeassistant.helpers import floor_registry
    from tests.household_day import BED_TEMP

    areas = area_registry.async_get(hass)
    bedroom = areas.async_get_area_by_name("Bedroom")
    if collision in ("exact_no_sensor", "private_exact", "duplicate_exact"):
        exact = areas.async_get_or_create("Bedroom temperature")
        if collision == "private_exact":
            house.rt.profiles.for_area = lambda found: {"private": True} if found == exact.id else None
        elif collision == "duplicate_exact":
            areas.async_update(areas.async_get_or_create("Study").id, aliases={"Bedroom temperature"})
    elif collision in ("floor_exact", "floor_base"):
        floor_registry.async_get(hass).async_create("Bedroom temperature" if collision == "floor_exact" else "Bedroom")
    elif collision == "private_base":
        house.rt.profiles.for_area = lambda found: {"private": True} if found == bedroom.id else None
    else:
        async_expose_entity(hass, "conversation", BED_TEMP, False)

    context = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
    found = await HistoryTool().async_call(hass, llm.ToolInput("sentient_history", {
        "hours": 24, "what": "Bedroom temperature", "period": "last night", "summary": "temperature",
    }), context)
    assert "error" in found and "lowest" not in found and "highest" not in found
    if collision == "exact_no_sensor":
        assert "No temperature readings for Bedroom temperature" in found["error"]


async def test_unavailable_light_is_not_counted_as_off(hass, house):
    for entity, name, state in (("light.hallway_light", "Hallway light", "off"),
                                ("light.kitchen_light", "Kitchen light", "unavailable")):
        hass.states.async_set(entity, state, {"friendly_name": name})
        async_expose_entity(hass, "conversation", entity, True)
    answer, how, _, _ = await said(house, "Are all the lights off?")
    assert how == "local" and not answer.startswith("Yes") and "Kitchen light" in answer and "can't read" in answer
    hass.states.async_set("light.hallway_light", "unknown", {"friendly_name": "Hallway light"})
    answer, how, _, _ = await said(house, "Are all the lights off?")
    assert how == "local" and "can't read" in answer and "Hallway light" in answer


@pytest.mark.parametrize("text", [
    "Which room is the warmest, which is the coldest, and what's the difference?",
    "Which room is the warmest and which is the coldest right now, and what's the difference?",
    "Which rooms are the coldest and warmest and by how much?",
    "What are the warmest and coldest rooms now?",
])
def test_exact_room_range_question(text):
    query = facts.requested(text)
    assert query and query.kind == "room_range"
    assert facts.requested(text + " and turn on the heating") is None
    assert facts.requested(text + " yesterday") is None


async def test_room_extrema_and_difference_without_ai(hass, house):
    result, how, _, _ = await said(house, "Which room is the warmest, which is the coldest, and what's the difference?")
    assert how == "local"
    assert result == ("Of the rooms I can read, Kitchen is warmest at 21°C, and Bedroom is coldest at 19.5°C. "
                      "The difference is 1.5°C.")


async def test_room_extrema_ties_and_unavailable_rooms(hass, house):
    from tests.household_day import BED_TEMP, KIT_TEMP, LIV_TEMP

    put(hass, LIV_TEMP, 21)
    result, how, _, _ = await said(house, "Which rooms are warmest and coldest?")
    assert how == "local" and "Kitchen and Living room are warmest" in result and "1.5°C" in result
    put(hass, BED_TEMP, "unavailable")
    result, how, _, _ = await said(house, "Which rooms are warmest and coldest?")
    assert how == "local" and "2 rooms with usable readings" in result and "no measured difference" in result
    put(hass, KIT_TEMP, "20", restored=True)
    result, how, _, _ = await said(house, "Which rooms are warmest and coldest?")
    assert how == "local" and "only have a usable temperature reading for Living room" in result
    assert "can't compare rooms" in result


async def test_room_extrema_exclude_private_and_hidden_choice(hass, house):
    from tests.household_day import BED_TEMP, KIT_TEMP, LIV_TEMP

    areas, entities = area_registry.async_get(hass), entity_registry.async_get(hass)
    bedroom = areas.async_get_area_by_name("Bedroom")
    kitchen = areas.async_get_area_by_name("Kitchen")
    house.rt.profiles.for_area = lambda found: {"private": True} if found == bedroom.id else None
    put(hass, BED_TEMP, 40)
    result, how, _, _ = await said(house, "Which rooms are warmest and coldest?")
    assert how == "local" and "Bedroom" not in result and "20.2°C" in result
    # A hidden second sensor must stop the kitchen being silently treated as unambiguous.
    hidden = entities.async_get_or_create("sensor", "test", "extra_temp", suggested_object_id="extra_temp")
    entities.async_update_entity(hidden.entity_id, area_id=kitchen.id)
    hass.states.async_set(hidden.entity_id, "30", {"device_class": "temperature", "unit_of_measurement": "°C"})
    async_expose_entity(hass, "conversation", hidden.entity_id, False)
    result, how, _, _ = await said(house, "Which rooms are warmest and coldest?")
    assert how == "local" and "only have a usable temperature reading for Living room" in result
    assert "Kitchen" not in result and "Bedroom" not in result


async def test_room_extrema_exclude_configured_outside_areas(hass, house):
    from custom_components.sentient.const import CONF_OUTDOOR_AREAS

    areas, entities = area_registry.async_get(hass), entity_registry.async_get(hass)
    outside = []
    for name, value in (("Side patio", "3.2"), ("Detached greenhouse", "30.8")):
        area = areas.async_get_or_create(name)
        outside.append(area.id)
        entry = entities.async_get_or_create("sensor", "test", area.id + "_air_temp",
                                             suggested_object_id=area.id + "_air_temp")
        entities.async_update_entity(entry.entity_id, area_id=area.id)
        hass.states.async_set(entry.entity_id, value, {"device_class": "temperature", "unit_of_measurement": "°C"})
        async_expose_entity(hass, "conversation", entry.entity_id, True)

    question = "Which room is the warmest, which is the coldest, and what's the difference?"
    house.rt.options[CONF_OUTDOOR_AREAS] = outside
    result, how, _, _ = await said(house, question)
    assert how == "local"
    assert result == ("Of the rooms I can read, Kitchen is warmest at 21°C, and Bedroom is coldest at 19.5°C. "
                      "The difference is 1.5°C.")
    for question_one, name in (("Which room is warmest?", "Kitchen"), ("Which room is the coldest?", "Bedroom")):
        result, how, _, _ = await said(house, question_one)
        assert how == "local" and name in result
        assert "Side patio" not in result and "Detached greenhouse" not in result

    # Outdoor sensors remain usable when the person specifically asks about them.
    result, how, _, _ = await said(house, "Is the side patio colder than the kitchen?")
    assert how == "local" and result.startswith("Yes") and "3.2°C" in result and "21°C" in result
    result, how, _, _ = await said(house, "How warm is it in the side patio?")
    assert how == "local" and "3.2°C" in result

    # With no selected outdoor areas, all areas are intentionally treated as rooms.
    house.rt.options[CONF_OUTDOOR_AREAS] = []
    result, how, _, _ = await said(house, question)
    assert how == "local" and "Detached greenhouse" in result and "Side patio" in result and "27.6°C" in result

    # Even when several outside sensors are accessible, one indoor reading can't
    # establish an indoor warmest/coldest spread.
    house.rt.options[CONF_OUTDOOR_AREAS] = outside + [
        areas.async_get_area_by_name(room).id for room in ("Bedroom", "Living room")
    ]
    result, how, _, _ = await said(house, question)
    assert how == "local" and "only have a usable temperature reading for Kitchen" in result
    assert "can't compare rooms" in result


async def test_room_extrema_no_usable_readings_stays_local(hass, house):
    from tests.household_day import BED_TEMP, KIT_TEMP, LIV_TEMP

    for entity in (BED_TEMP, KIT_TEMP, LIV_TEMP):
        put(hass, entity, "unavailable")
    result, how, _, _ = await said(house, "Which room is the warmest and which is the coldest right now, and what's the difference?")
    assert how == "local" and "don't have any usable room temperature readings" in result


@pytest.mark.parametrize("question", ["What's the temperature difference between the kitchen and the bedroom?",
                                     "What is the temperature difference between bedroom and kitchen right now?",
                                     "How much warmer is the bedroom than the kitchen?"])
async def test_pairwise_room_temperature_difference_without_ai(hass, house, question):
    result, how, _, _ = await said(house, question)
    assert how == "local" and "Kitchen is 1.5°C warmer" in result and "21°C" in result and "19.5°C" in result


async def test_pairwise_room_temperature_difference_equal_or_unavailable(hass, house):
    from tests.household_day import BED_TEMP

    question = "What is the temperature difference between the kitchen and bedroom?"
    put(hass, BED_TEMP, 21)
    result, how, _, _ = await said(house, question)
    assert how == "local" and "the same" in result and "21°C" in result
    put(hass, BED_TEMP, "unavailable")
    result, how, _, _ = await said(house, question)
    assert how == "local" and "don't have usable temperature readings for both rooms" in result


@pytest.mark.parametrize("text", ["What is the temperature difference between the kitchen and bedroom yesterday?",
                                   "What's the temperature difference between the kitchen and bedroom and turn on heating",
                                   "What's the difference between the kitchen and bedroom?",
                                   "What's the temperature difference between the kitchen and bedroom tomorrow?"])
def test_room_difference_does_not_capture_other_requests(text):
    assert facts.requested(text) is None


async def test_pairwise_private_room_temperature_stays_private(hass, house):
    bedroom = area_registry.async_get(hass).async_get_area_by_name("Bedroom")
    house.rt.profiles.for_area = lambda found: {"private": True} if found == bedroom.id else None
    for question in ("What's the temperature difference between bedroom and kitchen?",
                     "What's the temperature difference between kitchen and bedroom?"):
        result, how, _, _ = await said(house, question)
        assert how == "local" and "don't have usable temperature readings for both rooms" in result
        assert "19.5" not in result


async def test_room_range_does_not_send_unapproved_speaker_query_to_ai(house):
    house.rt.options["history_from_speakers"] = False
    result, how, _, _ = await said(house, "Which rooms are warmest and coldest?")
    assert how == "local" and "sign in" in result


async def test_room_range_rejects_stale_readings(hass, house):
    from tests.household_day import KIT_TEMP

    house.freezer.move_to(dt_util.utcnow() + facts.STALE_READING + timedelta(minutes=1))
    put(hass, KIT_TEMP, 22)
    result, how, _, _ = await said(house, "Which rooms are warmest and coldest?")
    assert how == "local" and "only have a usable temperature reading for Kitchen" in result and "22°C" in result
    assert "Bedroom" not in result and "Living room" not in result


async def test_pairwise_difference_respects_temperature_unit(house):
    from custom_components.sentient.const import CONF_TEMPERATURE_UNIT

    house.rt.options[CONF_TEMPERATURE_UNIT] = "fahrenheit"
    result, how, _, _ = await said(house, "What is the temperature difference between bedroom and kitchen?")
    assert how == "local" and "Kitchen is 2.7°F warmer" in result and "69.8°F" in result and "67.1°F" in result
