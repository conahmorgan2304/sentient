"""Explicit daily event counts use the matching recorded period, not a union."""
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import llm

from custom_components.sentient.fact_check import Checker, async_check
from tests.household_day import at, live_through
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401
from tests.test_household_questions import LIVE, where  # noqa: F401

TODAY={"from":"at 00:00","to":"now"}
YESTERDAY={"from":"yesterday at 00:00","to":"at 00:00"}


def checker(today=2,yesterday=7,*,today_window=TODAY,yesterday_window=YESTERDAY,other={}):
    c=Checker("Tell me about the back door today and yesterday")
    c.told({"device":"Back door","times_it_opened":today,**today_window})
    c.told({"device":"Back door","times_it_opened":yesterday,**yesterday_window,**other})
    return c


@pytest.mark.parametrize("sentence",[
    "The back door opened twice today.",
    "The back door opened seven times yesterday.",
    "Today the back door opened twice and yesterday seven times.",
    "The back door opened twice today and seven times yesterday.",
    "Yesterday the back door opened seven times and twice today.",
    "The back door opened twice today and seven times yesterday, nine times in total.",
    "The back door opened nine times in total today and yesterday.",
    "The back door opened nine times in total.",
    "It opened twice today.",
    "Twice today.",
])
def test_correct_counts_in_matching_day(sentence):
    assert not checker().doubtful(sentence),sentence


@pytest.mark.parametrize("sentence",[
    "The back door opened seven times today.",
    "The back door opened twice yesterday.",
    "Today the back door opened seven times and yesterday twice.",
    "The back door opened seven times today and twice yesterday.",
    "The back door opened twice yesterday and seven times today.",
    "The back door opened seven times in total today and yesterday.",
    "The back door opened at least seven times today.",
    "It opened seven times today.",
    "Seven times today.",
    "The front door opened twice today.",
])
def test_swapped_counts_and_unsupported_bound_doubtful(sentence):
    assert checker().doubtful(sentence),sentence


def test_literal_day_labels_and_aware_iso_windows():
    c=checker(today_window={"from":"today 00:00","to":"now"},yesterday_window={"from":"yesterday 00:00","to":"today 00:00"})
    assert not c.doubtful("The back door opened twice today.")
    assert c.doubtful("The back door opened twice yesterday.")
    now=at(18,"20:00")
    c=checker(today_window={"from":at(18,"00:00").isoformat(),"to":now.isoformat()},
              yesterday_window={"from":at(17,"00:00").isoformat(),"to":at(18,"00:00").isoformat()})
    assert not c.doubtful("The back door opened twice today.",now)
    assert c.doubtful("The back door opened seven times today.",now)


def test_unknown_partial_and_conflicting_periods_are_not_exact_day_proof():
    c=Checker()
    c.told({"device":"Back door","times_it_opened":2})
    assert c.doubtful("The back door opened twice today.")
    c=Checker()
    c.told({"device":"Back door","times_it_opened":2,"from":"at 10:00","to":"now"})
    assert c.doubtful("The back door opened twice today.")
    c=checker(other={"incomplete":"Part missing"})
    assert c.doubtful("The back door opened seven times yesterday.")
    assert not c.doubtful("The back door opened at least seven times yesterday.")
    assert c.doubtful("The back door opened at least eight times yesterday.")
    assert c.doubtful("The back door opened nine times in total today and yesterday.")
    c.told({"device":"Back door","times_it_opened":3,**TODAY})
    assert c.doubtful("The back door opened twice today.")
    assert c.doubtful("The back door opened three times today.")


def test_distinct_devices_are_not_mixed_when_filtering_day():
    c=checker()
    c.told({"device":"Kitchen window","times_it_opened":4,**TODAY})
    c.told({"device":"Kitchen window","times_it_opened":5,**YESTERDAY})
    assert not c.doubtful("The back door opened twice and the kitchen window opened four times today.")
    assert c.doubtful("The back door opened four times and the kitchen window opened twice today.")
    assert not c.doubtful("The back door and kitchen window opened six times combined today.")
    assert c.doubtful("The back door and kitchen window opened twelve times combined today.")
    assert not c.doubtful("The back door and kitchen window opened eighteen times combined today and yesterday.")
    assert c.doubtful("The back door and kitchen window opened twelve times combined today and yesterday.")


async def test_same_numeric_recheck_must_not_validate_a_different_day(hass):
    c=checker()
    ask=AsyncMock(return_value="The back door opened seven times yesterday.")
    text,fixes=await async_check(hass,c,"The back door opened seven times today.",
                                "How many times did the back door open yesterday?",ask)
    assert text=="The back door opened seven times yesterday."
    assert fixes and ask.await_count==1


@pytest.fixture
async def recorded_turn(recorder_mock,hass,assist,where,freezer):  # noqa: F811
    turn,provider,_,_,_,rt=assist
    rt.options.update(LIVE,guarded_control=False)
    await live_through(hass,freezer)
    return turn,provider,where


async def test_real_assist_corrects_swapped_days_after_two_history_tools(recorded_turn):
    turn,provider,where=recorded_turn
    tools=[llm.ToolInput("sentient_history",{"what":"back door","period":day,"hours":24}) for day in ("today","yesterday")]
    text,_,_=await turn("Tell me about the back door today and yesterday",tools,
                        "The back door opened twice today. The back door opened three times yesterday.","Nothing more.",**where)
    assert "twice today" not in text and "three times yesterday" not in text
    assert "three times today" in text and "twice yesterday" in text
    assert provider.await_count>=2


async def test_real_assist_correct_day_pair_preserved(recorded_turn):
    turn,provider,where=recorded_turn
    tools=[llm.ToolInput("sentient_history",{"what":"back door","period":day,"hours":24}) for day in ("today","yesterday")]
    said="The back door opened three times today and twice yesterday."
    text,_,_=await turn("Tell me about the back door today and yesterday",tools,said,"Nothing more.",**where)
    assert text==said
    assert provider.await_count>=2


def test_spaced_spoken_device_name_matches_compound_registry_name():
    c=Checker("Tell me about the back door today")
    c.told({"device":"Backdoor sensor","times_it_opened":2,**TODAY})
    assert not c.doubtful("The back door opened twice today.")
    assert c.doubtful("The back door opened seven times today.")
