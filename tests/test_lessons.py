"""Corrections that hold (lessons.py): the right one is found for a request, and the voice is kept to it.

22 Dec, live: the correction about "the heating" had been given three times. "Put the heating on" shared only one word
with it, so the AI never saw it, and nothing stopped the wrong heater when it did.
"""
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry
import pytest

from custom_components.sentient.lessons import Finder, is_rule
from custom_components.sentient.memory import Memory, MemoryStore

from tests.test_voice_self_check import HEATER, MAIN, _heat, _heaters, _say

HEATING = 'In this house, "the heating" means the main heating, not the lounge heater.'
NOTES = [
    HEATING,
    "Conah: When turning the heating up, do not turn the lounge heater on.",
    "When someone says it's cold, set the heating to twenty-one degrees.",
    'In the kitchen, "Brightwise" means a bright white light.',
    "Never say the car is on the drive without checking the camera first.",
    "When the kettle has boiled, don't offer to make a drink.",
    "The lounge cooler is no longer in use and should be ignored.",
    "When asked who was at the door, check the doorbell and the motion sensor.",
    "If the window is open, don't turn the lounge heater on.",
    "The kids' bedtime is half past seven.",
]


def _finder(notes=NOTES, **fields):
    store = MemoryStore.__new__(MemoryStore)
    names = [("lounge heater", HEATER), ("heating", MAIN), ("lounge cooler", "fan.cooler"), ("kettle", "switch.kettle"),
             ("lounge lamp", "light.lamp"), ("ceiling light", "light.ceiling"), ("lounge", "area:lounge"), ("kitchen", "area:kitchen")]
    store._names = lambda: sorted(names, key=lambda n: -len(n[0]))
    store._items = [Memory(t, "correction", id=str(i), source="voice", **fields) for i, t in enumerate(notes)]
    for m in store._items:
        m.links = store.links_for(m.text)
    return Finder(store, store._items)


@pytest.mark.parametrize("asked, first", [
    ("Put the heating on", "0"), ("turn the heating up", "0"), ("brightwise please", "3"), ("boil the kettle", "5"),
    ("is the car on the drive?", "4"), ("who was at the door", "7"), ("It's cold in here", "2")])
def test_the_right_correction_is_found(asked, first):
    assert first in [m.id for m in _finder().pick(asked)][:2]


@pytest.mark.parametrize("asked", ["what time is it", "set a timer for ten minutes", "play some music in the lounge", ""])
def test_nothing_is_dragged_in_by_a_room_or_an_everyday_word(asked):
    assert _finder().pick(asked) == []


def test_an_instruction_saved_as_a_preference_counts():
    assert is_rule(Memory("When turning the heating up, do not turn the heater on.", "preference"))
    assert not is_rule(Memory("Conah enjoys roast dinners.", "preference"))
    assert not is_rule(Memory("Never on a Sunday.", "person"))


def test_told_more_than_once():
    finder = _finder()
    assert "1" in [m.id for m in finder.repeats(finder.rules[0])]
    assert finder.repeats(next(m for m in finder.rules if m.id == "5")) == []
    apart = _finder(['In the kitchen, "the big light" means the ceiling light.', 'In the lounge, "the big light" means the ceiling light.'])
    assert apart.repeats(apart.rules[0]) == []  # the same words about two rooms


@pytest.mark.parametrize("said, entity, held", [
    (["Put the heating on"], HEATER, True),
    (["Yes please", "Shall I turn the heating up to 20?"], HEATER, True),
    (["Put the heating on"], MAIN, False),
    (["Warm the bathroom up"], HEATER, False),
    (["cool it down"], "fan.cooler", True),  # no longer in use: whatever was asked
    (["boil the kettle"], "switch.kettle", False),  # "don't offer" is about talking
])
def test_what_a_correction_rules_out(said, entity, held):
    assert (_finder().breaks(said, entity) is not None) is held


def test_a_condition_or_a_guess_is_only_shown():
    conditional = _finder(["If the window is open, don't turn the lounge heater on."])
    assert conditional.avoided(conditional.rules[0]) == {}
    assert conditional.pick("turn the lounge heater on") == conditional.rules  # still available as context
    assert _finder(["Don't turn the lounge heater on if the window is open."]).breaks(["turn the window heater on"], HEATER) is None
    assert _finder(["Don't turn the lounge heater off."]).avoided(SimpleNamespace(basis="said", text="Don't turn the lounge heater off.")) == {}
    guess = _finder([HEATING])
    guess.rules[0].source = "reflection"
    assert guess.breaks(["Put the heating on"], HEATER) is None


def test_what_a_name_means_in_one_room_only():
    finder = _finder(['In the lounge, "the light" means the lounge lamp, not the ceiling light.'])
    assert finder.breaks(["turn the light on"], "light.ceiling", "Lounge") is not None
    assert finder.breaks(["turn the light on"], "light.ceiling", "Kitchen") is None
    assert finder.breaks(["turn the light on in the lounge"], "light.ceiling", "Kitchen") is not None


# ----- the real agent -------------------------------------------------------------------------------------------------
async def _corrected(hass, **options):
    entry, agent_id, _calls = await _heaters(hass, **options)
    entity_registry.async_get(hass).async_update_entity(HEATER, labels=set())  # only the correction is at work
    memory = entry.runtime_data.memory
    memory._index = None  # the heaters have only just appeared
    return entry.runtime_data, agent_id, memory.add(HEATING, "correction", source="voice")


async def test_the_wrong_heater_is_put_back_and_the_right_one_used(hass: HomeAssistant):
    rt, agent_id, lesson = await _corrected(hass)
    said, sent, _ = await _say(hass, agent_id, "Turn the heating up to 20", [
        ([_heat(hass, HEATER)], "I've turned the heating up to 20."),
        ([_heat(hass, MAIN, on=False)], "I've turned the heating up to 20.")])
    assert hass.states.get(HEATER).state == "off" and hass.states.get(HEATER).attributes["temperature"] == 16
    assert hass.states.get(MAIN).attributes["temperature"] == 20
    assert len(sent) == 2 and HEATING in sent[1]
    assert said == "I've turned the heating up to 20."  # what they asked for: the slip isn't worth a sentence
    assert lesson.enforced == 1
    assert any(i["text"].startswith("Kept to a correction") for i in rt.timeline.items)


async def test_a_device_asked_for_by_name_is_never_put_back(hass: HomeAssistant):
    _rt, agent_id, lesson = await _corrected(hass)
    await _say(hass, agent_id, "Turn the lounge heater on at 20", [([_heat(hass, HEATER)], "The lounge heater's on at 20.")])
    assert hass.states.get(HEATER).state == "heat" and lesson.enforced == 0


async def test_an_unrelated_request_is_left_alone(hass: HomeAssistant):
    _rt, agent_id, lesson = await _corrected(hass)
    await _say(hass, agent_id, "Warm this room up a bit", [([_heat(hass, HEATER)], "It's warming up now.")])
    assert hass.states.get(HEATER).state == "heat" and lesson.enforced == 0


async def test_when_the_right_one_is_never_used_it_says_so(hass: HomeAssistant):
    _rt, agent_id, _lesson = await _corrected(hass, voice_self_check=False)
    said, _sent, _ = await _say(hass, agent_id, "Turn the heating up to 20", [([_heat(hass, HEATER)], "I've turned the heating up to 20.")])
    assert said == "I've left the lounge heater as it was, because you've told me not to use it for that."


async def test_switched_off_nothing_is_put_back(hass: HomeAssistant):
    _rt, agent_id, lesson = await _corrected(hass, keep_corrections=False)
    await _say(hass, agent_id, "Turn the heating up to 20", [([_heat(hass, HEATER)], "The heating's at 20.")])
    assert hass.states.get(HEATER).state == "heat" and lesson.enforced == 0


async def test_repeats_are_offered_in_the_check_up(hass: HomeAssistant):
    rt, _agent, _lesson = await _corrected(hass)
    second = rt.memory.add("When someone wants the heating on, never use the lounge heater.", "correction", source="voice")
    pairs = rt.memory.review()
    assert [p["kind"] for p in pairs] == ["duplicate"] and pairs[0]["newer"]["id"] == second.id
    rt.memory.reviewed.append(pairs[0]["pair"])  # "both fine"
    assert rt.memory.review() == []


async def test_what_is_used_is_counted(hass: HomeAssistant):
    """Nothing had been marked as used since the voice was given only what matches."""
    rt, _agent, _lesson = await _corrected(hass)
    fact = rt.memory.add("The spare front door key is with the neighbour.", "fact", source="service")
    assert rt.memory.for_prompt("where is the spare door key", 5, strict=True) == [fact]
    assert fact.hits == 1 and fact.used


@pytest.mark.parametrize("note", [
    "The lounge heater is no longer in use; use the heating instead.",
    "Use the heating, the lounge heater is no longer in use.",
    "The lounge heater should be ignored. Use the heating instead.",
])
def test_retired_device_does_not_rule_out_its_working_replacement(note):
    finder = _finder([note])
    assert finder.avoided(finder.rules[0]) == {HEATER: None}
    assert finder.breaks(["Warm the house up"], MAIN) is None
    assert finder.breaks(["Warm the house up"], HEATER) is finder.rules[0]


@pytest.mark.parametrize("note", [
    "If the window is open, don't turn the lounge heater on.",
    "Don't turn the lounge heater on, unless the window is closed.",
    "Unless someone is home, don't use the lounge heater.",
])
def test_explicit_condition_is_not_enforced_from_matching_words(note):
    finder = _finder([note])
    assert finder.avoided(finder.rules[0]) == {}
    assert finder.breaks(["Is the window open?", "Turn the heating on"], HEATER) is None


async def test_retired_heater_does_not_undo_the_preferred_heating(hass):
    rt, agent_id, original = await _corrected(hass)
    rt.memory.forget(original.id)
    lesson = rt.memory.add("The lounge heater is no longer in use; use the heating instead.",
                           "correction", source="voice")
    said, sent, _ = await _say(hass, agent_id, "Warm the house up to 20", [
        ([_heat(hass, MAIN, on=False)], "The heating is set to 20.")])
    assert hass.states.get(MAIN).attributes["temperature"] == 20
    assert len(sent) == 1 and lesson.enforced == 0
    assert said == "The heating is set to 20."


@pytest.mark.parametrize("note", [
    "Never say the lounge heater is no longer in use.",
    "The lounge heater is not no longer in use.",
    "The heating and the lounge heater are no longer in use.",
])
def test_an_ambiguous_retirement_is_context_only(note):
    finder = _finder([note])
    assert finder.avoided(finder.rules[0]) == {}


async def test_turn_mentioning_condition_does_not_undo_a_device_action(hass):
    rt, agent_id, original = await _corrected(hass)
    rt.memory.forget(original.id)
    lesson = rt.memory.add("If the window is open, don't turn the lounge heater on.",
                           "correction", source="voice")
    said, sent, _ = await _say(hass, agent_id, "The window isn't open, warm this room up to 20", [
        ([_heat(hass, HEATER)], "It's warming up now.")])
    assert hass.states.get(HEATER).state == "heat"
    assert lesson.enforced == 0 and len(sent) == 1
    assert said == "It's warming up now."
