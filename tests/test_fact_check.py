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
