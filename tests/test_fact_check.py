"""Figures the AI is about to say are checked against what it looked up, whether or not the reply starts early."""
from time import process_time
from unittest.mock import Mock

import pytest
from homeassistant.helpers import llm

from custom_components.sentient import fact_check
from tests.household_day import at, live_through
from tests.spoken_facts import ASK, LOOKUPS, RIGHT, WRONG
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401
from tests.test_household_questions import LIVE, where  # noqa: F401

OPENING = "Right, I've had a look through the records for you and here is what they have to say about that one. "


@pytest.fixture
async def reply(recorder_mock, hass, assist, where, freezer):  # noqa: F811
    turn, provider, _, _, _, rt = assist
    rt.options.update(LIVE, stream_voice_replies=True, guarded_control=False)
    await live_through(hass, freezer)

    async def ask(looked_up, said, early=False):
        spoken = []
        tts = None
        if early:
            tts = Mock(supports_streaming_input=True)

            def streaming(stream):
                async def read():
                    async for piece in stream:
                        spoken.append(piece)
                hass.async_create_task(read())
            tts.async_set_message_stream = Mock(side_effect=streaming)
        text, _, _ = await turn(ASK[looked_up], [llm.ToolInput("sentient_history", {"hours": 24, **LOOKUPS[looked_up]})],
                                (OPENING if early else "") + said, "Nothing more.", tts=tts, **where)
        await hass.async_block_till_done()
        assert provider.await_count >= 2, "the reply has to come from the AI"
        if early:
            assert tts.async_set_message_stream.called, "this one is meant to start early"
            assert "".join(spoken).startswith(OPENING.strip()[:40])
            return "".join(spoken)
        return text

    return ask


WEATHER = {"forecast": [{"datetime": "2026-12-19T15:00:00+00:00", "temperature": 7.4, "precipitation_probability": 80, "wind_speed": 22},
                        {"datetime": "2026-12-19T21:00:00+00:00", "temperature": 3.1, "precipitation_probability": 10, "wind_speed": 9}]}
CALENDAR = {"events": [{"summary": "Dentist", "start": "2026-12-19T17:30:00+00:00", "end": "2026-12-19T18:00:00+00:00"},
                       {"summary": "Football", "start": "2026-12-20T02:00:00+00:00", "end": "2026-12-20T03:30:00+00:00"}]}
CONTEXT = {"success": True, "result": "- names: Desk Lamp\n  domain: light\n  state: 'on'\n  attributes:\n    brightness: '40%'\n"
           "- names: Hall thermostat\n  domain: climate\n  state: heat\n  attributes:\n    current_temperature: 18.4\n    temperature: 21\n"}
VISITS = {"visits": [{"camera": "Driveway", "seen": "person", "start": 1797633000.0}, {"camera": "Driveway", "seen": "car", "start": 1797640200.0},
                     {"camera": "Garden", "seen": "person", "start": 1797644000.0}]}
DEVICES = {"devices": [{"name": "Lamp", "state": "on", "brightness": 128}, {"name": "Tablet", "battery": 34}], "offline": ["Plug A", "Plug B"]}


@pytest.mark.parametrize(("told", "said"), [
    (WEATHER, "It's 7 degrees tomorrow morning with an 80 percent chance of rain, and it was dry at 1 pm."),
    (WEATHER, "There's an 80% chance of rain at 7 am."), (CALENDAR, "There are two events: the dentist is at half past nine."),
    (CALENDAR, "Football is at 6 pm and it's an hour and a half long."), (CALENDAR, "The dentist is at 9:30 and it's for 30 minutes."),
    (CONTEXT, "The desk lamp is on at 40 percent."), (CONTEXT, "The hall is at 18 degrees and the thermostat's set to 21."),
    (VISITS, "There were three visits, two of them on the driveway."), (VISITS, "A person was on the driveway at 14:30."),
    (VISITS, "Someone was in the garden at 5:33 pm."), (DEVICES, "The lamp's at 50 percent and the tablet has 34% battery."),
    (DEVICES, "There are two devices offline."), (DEVICES, "It's all fine, nothing needs doing."),
])
def test_right_replies_from_other_lookups(told, said):
    checker = fact_check.Checker("What's going on?")
    checker.told(told)
    assert not checker.doubtful(said, at(18, "20:00"))


@pytest.mark.parametrize(("told", "said"), [
    (CALENDAR, "The dentist is at half past ten."), (CONTEXT, "The desk lamp is on at 70 percent."), (VISITS, "There were five visits."),
    (CONTEXT, "The thermostat's set to 24 degrees."), (VISITS, "A person was on the driveway at 11:15."), (DEVICES, "The tablet has 80% battery."),
])
def test_wrong_ones_from_other_lookups(told, said):
    checker = fact_check.Checker("What's going on?")
    checker.told(told)
    assert checker.doubtful(said, at(18, "20:00"))


def test_a_time_in_the_instructions_is_fair_to_repeat():
    checker = fact_check.Checker("When do the bins go?")
    checker.told({"jobs": ["bins"]})
    assert checker.doubtful("The bins were collected at 06:45.")
    checker.knows(["Bins are collected at 06:45."])
    assert not checker.doubtful("The bins were collected at 06:45.")


def test_a_big_result_is_still_quick():
    checker = fact_check.Checker("What changed?")
    began = process_time()  # its own work, not how busy the computer running the tests is
    checker.told({"changes": [{"device": f"Light {i}", "when": "Fri 18 Dec 16:40", "from": "off", "to": "on"} for i in range(1500)]})
    for _ in range(10):
        checker.doubtful("The back door opened three times today, last at 16:40.")
    assert process_time() - began < 0.5


async def test_switched_off_nothing_is_changed(reply, assist):  # noqa: F811
    assist[-1].options["fact_check"] = False
    assert await reply("back", "The back door opened five times today.") == "The back door opened five times today."


async def test_only_the_wrong_sentence_is_held_back(reply, assist):  # noqa: F811
    said = "The back door has been busy. It opened five times today. It's closed now."
    assert await reply("back", said) == ("The back door has been busy. The back door opened three times today, most recently at 16:40. "
                                         "It's closed now.")
    record = assist[-1].reliability.records[0]
    assert record["caught"] and "five times" in record["said"]


@pytest.mark.parametrize("early", [False, True], ids=["whole", "starts_early"])
async def test_wrong_figures_are_caught(reply, early):
    missed = [(said, heard) for looked_up, said, wrong in WRONG
              if wrong.lower() in (heard := await reply(looked_up, said, early)).lower()]
    print("\nCAUGHT", len(WRONG) - len(missed), "of", len(WRONG), *missed, sep="\n")
    assert len(WRONG) - len(missed) >= 38


@pytest.mark.parametrize("early", [False, True], ids=["whole", "starts_early"])
async def test_right_replies_are_left_as_they_are(reply, early):
    changed = [(said, heard) for looked_up, said in RIGHT if said not in (heard := await reply(looked_up, said, early))]
    print("\nCHANGED", len(changed), "of", len(RIGHT), *changed, sep="\n")
    assert len(changed) <= 1


from custom_components.sentient.fact_check import Checker  # noqa: E402


def test_when_a_visit_began_counts_but_the_window_asked_about_doesnt():
    checker = Checker("who was at the door?")
    checker.told({"from": "06:00", "to": "12:00", "visits": [{"seen": ["person"], "from": "20:30", "to": "20:32"}]})
    assert not checker.doubtful("The latest was at 8:30 pm.")
    assert checker.doubtful("The latest was at 6 am.")


def test_doing_something_isnt_looking_something_up():
    checker = Checker("turn the light on")
    checker.told({"response_type": "action_done", "data": {"success": [{"name": "Kitchen light"}]}}, looked=False)
    assert not checker.doubtful("The heating is at 21 degrees.")
    checker.told({"rooms": [{"room": "Lounge", "temperature": 19}]})
    assert checker.doubtful("The heating is at 23 degrees.")


@pytest.mark.parametrize("sentence,wrong", [
    ("The kitchen light came on 11 times and the hallway light came on 32 times.", []),
    ("The kitchen light came on 32 times and the hallway light came on 11 times.", [32, 11]),
    ("The kitchen light and hallway light came on 43 times combined.", []),
    ("The kitchen light and hallway light came on 64 times combined.", [64]),
    ("The kitchen light came on 22 times in total.", [22]),
    ("The kitchen light and hallway light came on 32 times.", [32]),
    ("The kitchen light and hallway light came on 32 times each.", [32]),
])
def test_counts_stay_with_the_device_and_combined_totals_use_distinct_devices(sentence, wrong):
    checker = Checker("How often were the lights on yesterday?")
    for name, count in (("Kitchen light", 11), ("Hallway light", 32)):
        checker.told({"device": name, "times_it_came_on": count, "from": "yesterday 00:00", "to": "today 00:00"})
    assert [f.values[0] for f in checker.doubtful(sentence)] == wrong


def test_equal_counts_can_belong_to_two_distinct_devices():
    checker = Checker("How often were the lights on yesterday?")
    for name in ("Kitchen light", "Hallway light"):
        checker.told({"device": name, "times_it_came_on": 11, "from": "yesterday 00:00", "to": "today 00:00"})
    assert not checker.doubtful("The kitchen light and hallway light came on 22 times combined.")


@pytest.mark.parametrize("other", [{"from": "today 00:00", "to": "now"}, {"incomplete": "Part missing"}])
def test_combined_counts_need_the_same_complete_window(other):
    checker = Checker("How often were the lights on yesterday?")
    base = {"from": "yesterday 00:00", "to": "today 00:00"}
    checker.told({"device": "Kitchen light", "times_it_came_on": 11, **base})
    checker.told({"device": "Hallway light", "times_it_came_on": 32, **base, **other})
    assert checker.doubtful("The kitchen light and hallway light came on 43 times combined.")


DAY = {"from": "yesterday 00:00", "to": "today 00:00"}


def _two_lights(asked="How often were the lights on yesterday?"):
    checker = Checker(asked)
    for name, count in (("Kitchen light", 11), ("Hallway light", 32)):
        checker.told({"device": name, "times_it_came_on": count, **DAY})
    return checker


@pytest.mark.parametrize("sentence", [
    "The kitchen light came on 11 times and the hallway light 32 times, so 43 times in total.",
    "The lights came on 43 times in total.",
    "Altogether that's 43 times.",
    "It came on 32 times, so with the kitchen light that's 43 times in total.",
    "Between them, the kitchen light and hallway light came on 43 times.",
    "The kitchen light and the hallway light came on 11 and 32 times.",
    "The kitchen light and hallway light came on 11 times and 32 times respectively.",
    "It came on 11 times for the kitchen light and 32 times for the hallway light.",
    "It came on 11 times in the kitchen, so the kitchen light beat the hallway light.",
    "The hallway light came on 32 times, but the kitchen light was used less.",
    "The hallway light came on 32 times, more than the kitchen light at 11 times.",
    "The hallway light came on more often than the kitchen light, 32 times yesterday.",
    "The hallway light was used more than the kitchen light: it came on 32 times.",
    "The kitchen light and hallway light came on at least 40 times.",
])
def test_right_counts_about_two_devices_are_left_alone(sentence):
    assert not _two_lights().doubtful(sentence)


@pytest.mark.parametrize("sentence", [
    "The kitchen light came on 11 times and the hallway light 32 times, so 44 times in total.",
    "The lights came on 44 times in total.",
    "Altogether that's 64 times.",
    "The kitchen light came on 43 times in total.",
    "The kitchen light and hallway light came on 32 times combined.",
    "The kitchen light and hallway light came on 32 times and 11 times respectively.",
    "The kitchen light and the hallway light came on 32 and 11 times.",
    "It came on 11 times for the hallway light and 32 times for the kitchen light.",
    "The hallway light came on 11 times, but the kitchen light was used less.",
])
def test_wrong_counts_about_two_devices_are_still_caught(sentence):
    assert _two_lights().doubtful(sentence)


def test_totals_from_the_house_record():
    """Its long record gives one period for every device, and what they come to."""
    checker = Checker("Which lights were used most this week?")
    checker.told({"period": "Mon 21 Dec 00:00 to Sun 27 Dec 09:00", "devices": [
        {"device": "Kitchen light", "times_on": 11}, {"device": "Hallway light", "times_on": 32}, {"device": "Lamp", "times_on": 5}],
        "all_devices": {"times_on": 60, "devices": 9}})
    assert not checker.doubtful("The lights came on 60 times in total.")
    assert not checker.doubtful("The kitchen light and the hallway light came on 43 times altogether.")
    assert checker.doubtful("The kitchen light and the hallway light came on 48 times altogether.")
    assert not checker.doubtful("The kitchen light came on 11 times, and it was 60 times in total for the house.")


def test_one_devices_days_are_added_only_when_they_follow_on():
    said = "The kitchen light came on 19 times in total."
    checker = Checker("How often was the kitchen light on yesterday and today?")
    checker.told({"device": "Kitchen light", "times_it_came_on": 11, **DAY})
    checker.told({"device": "Kitchen light", "times_it_came_on": 8, "from": "today 00:00", "to": "now"})
    assert not checker.doubtful(said)
    checker = Checker("How often was the kitchen light on?")  # the last stretch includes part of yesterday
    checker.told({"device": "Kitchen light", "times_it_came_on": 11, **DAY})
    checker.told({"device": "Kitchen light", "times_it_came_on": 8, "from": "yesterday 10:00", "to": "now"})
    assert checker.doubtful(said)


def _live(*rooms) -> dict:
    """Home Assistant's own live context: text, with the unit on a different line from the reading."""
    return {"result": "Live Context: An overview of the areas and the devices in this smart home:\n" + "".join(
        f"- names: {name}\n  domain: sensor\n  state: '{state}'\n  areas: {name}\n  attributes:\n"
        f"    unit_of_measurement: {unit}\n    device_class: {kind}\n" for name, state, unit, kind in rooms)}


def test_a_difference_between_two_rooms_is_worked_out_not_refused():
    """29 Dec: "which room is the warmest, which is the coldest, and what's the difference?" got only "I can't confirm the
    exact temperature.", because the live readings weren't recognised as temperatures."""
    checker = Checker("which room is the warmest and which is the coldest?")
    checker.told(_live(("Kitchen", "15.8", "°C", "temperature"), ("Lounge", "24.6", "°C", "temperature"),
                       ("Study", "21.2", "°C", "temperature"), ("Hall", "46.0", "'%'", "humidity")))
    for right in ("The lounge is the warmest at 24.6 degrees and the kitchen is the coldest at 15.8, a difference of 8.8 degrees.",
                  "The lounge is 8.8 degrees warmer than the kitchen.", "The difference is about nine degrees."):
        assert not checker.doubtful(right), right
    for wrong in ("The difference is 12 degrees.", "The kitchen is at 8.8 degrees."):
        assert checker.doubtful(wrong), wrong


def test_a_difference_is_worked_out_from_device_readings_too():
    checker = Checker()
    checker.told({"devices": [{"name": "Kitchen", "state": "15.8", "unit_of_measurement": "°C"},
                              {"name": "Lounge", "state": "24.6", "unit_of_measurement": "°C"}]})
    assert not checker.doubtful("The lounge is the warmest, 8.8 degrees more than the others.")
    assert checker.doubtful("The lounge is the warmest, 5 degrees more than the others.")


def test_hours_said_as_words_are_checked():
    """29 Dec: visits at 18:04 and 18:50 were read out as "between eight and nine this evening"."""
    checker = Checker("who came to the door?")
    checker.told({"visits": [{"at": "6:04pm today"}, {"at": "6:50pm today"}, {"at": "4:13pm today"}, {"at": "8:05am today"}]})
    for wrong in ("Someone was at the front door between eight and nine this evening.", "Someone was there at eight this evening.",
                  "Someone was there at five thirteen this afternoon.", "Someone was there at five thirteen.",
                  "Somebody was there between 1 and 2 o'clock."):
        assert checker.doubtful(wrong), wrong
    for right in ("Someone was at the front door between six and seven this evening.", "Someone was there at four thirteen this afternoon.",
                  "Someone was there at eight oh five this morning.", "Someone was there at four thirteen.",
                  "There were between two and three visits.", "It was between 15 and 20 minutes."):
        assert not [f for f in checker.doubtful(right) if f.kind in ("time", "between")], right


def test_a_range_of_hours_in_the_question_can_be_repeated():
    checker = Checker("did anyone come between eight and nine this evening?")
    checker.told({"visits": [], "checked": "18:00"})
    assert not checker.doubtful("No, nobody was seen between eight and nine this evening.")


def test_a_range_over_midnight():
    checker = Checker()
    checker.told({"opened": "00:20"})
    assert not checker.doubtful("It was opened between 11 and 1 o'clock.")


def test_nothing_in_an_hour_is_a_fair_thing_to_say():
    checker = Checker("has anyone been to the door tonight?")
    checker.told({"visits": [{"at": "6:04pm today"}, {"at": "6:50pm today"}]})
    for right in ("Nobody was seen between eight and nine this evening.", "There wasn't anyone between eight and nine tonight.",
                  "There were no visits between eight and nine this evening."):
        assert not checker.doubtful(right), right
