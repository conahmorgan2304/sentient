"""What's remembered reaches the voice: pinned every time, the rest when it's what was asked about.

22 Dec, live: 58 memories were kept, and seven of the fourteen pinned ones had never been given to the voice. It got one
only when two of its own words were in the request, and never one with a date or one worked out overnight. Corrections
weren't given at all for a look at a camera, which is what several of them were about.
"""
from datetime import timedelta

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
import pytest

from custom_components.sentient.focus import current_request
from custom_components.sentient.memory import GUESS_DAYS, MemoryStore, prompt_note
from custom_components.sentient.selftest import ACTIVE

from tests.test_lessons import _finder
from tests.test_phase3 import _setup

FACTS = [
    "Household: Sam (owner); partner Robin; kids Alex and Jo.",
    "Alex is the oldest.",
    "Robin's car is a black estate that parks on the drive.",
    "Sam has a motorcycle, a black and silver one.",
    "The two cats are named Biscuit and Olive.",
    "The rabbits live in the hutch by the shed.",
    "Heating preference: keep it above 18 degrees",
    "The coffee machine is used to make coffee late at night.",
    "Sam leaves for work in the morning between about 6:50 and 7:05.",
    "The spare front door key is with the neighbour.",
    "Sam likes a quiet morning.",
    "Sam works from the dining room.",
    "Sam plays the guitar.",
    "Sam doesn't eat mushrooms.",
]


def _store(hass) -> MemoryStore:
    store = MemoryStore(hass, "x")
    store.use_tags = True
    for text in FACTS:
        store.add(text, source="voice")
    return store


def _about(store, asked):
    return [m.text for m in store.for_prompt(asked, 25, strict=True)]


@pytest.mark.parametrize("asked, found", [
    ("Is Robin here?", "Robin's car"), ("Where are the rabbits?", "The rabbits live"), ("How are the cats?", "The two cats"),
    ("where's the spare key", "The spare front door key"), ("What time does Sam leave for work?", "Sam leaves for work"),
    ("who plays the guitar", "Sam plays the guitar")])
async def test_one_telling_word_is_enough(hass: HomeAssistant, asked, found):
    assert any(text.startswith(found) for text in _about(_store(hass), asked))


@pytest.mark.parametrize("asked", ["turn on the hallway light", "what time is it", "good morning", "set a timer for ten minutes",
                                   "what's the weather like tonight", "where is Sam", "is the front door open", "play some music"])
async def test_nothing_is_dragged_in(hass: HomeAssistant, asked):
    """A word lots of memories share, the sort of device, or the time of day says too little."""
    assert _about(_store(hass), asked) == []


async def test_the_related_words_count_but_less(hass: HomeAssistant):
    store = _store(hass)
    cats = next(m for m in store.items if m.text.startswith("The two cats"))
    store.set_tags(cats.id, ["pets", "feline", "food"])
    assert _about(store, "how are the pets") == [cats.text]
    assert _about(store, "what food goes with roast potatoes and gravy") == []  # one related word in a longer question
    store.use_tags = False  # "Recall by meaning" off
    assert _about(store, "how are the pets") == []


async def test_pinned_is_given_whatever_was_asked(hass: HomeAssistant):
    store = _store(hass)
    pinned = store.add("Robin is pronounced Robbin.", source="voice")
    store.pin(pinned.id)
    assert _about(store, "turn on the hallway light") == [pinned.text]
    assert pinned.hits == 0  # given every time: that isn't a sign it was any use
    assert pinned.text in _about(store, "Is Robin here?") and pinned.hits == 1
    store.for_prompt("Is Robin here?", 25, strict=True, count=False)
    assert pinned.hits == 1


async def test_pinned_about_a_day_gone_by_waits_to_be_asked(hass: HomeAssistant):
    store = _store(hass)
    done = store.add("The gate sensor battery was replaced on 30 November.", source="voice")
    done.expires, done.pinned = (dt_util.now().date() - timedelta(days=20)).isoformat(), True
    assert _about(store, "turn on the hallway light") == []
    assert _about(store, "when was the gate battery changed") == [done.text]
    assert prompt_note(done).startswith(" (about ")


async def test_a_dated_fact_is_given_with_its_day(hass: HomeAssistant):
    store = _store(hass)
    away = store.add("Robin is away until Friday.", source="voice")
    assert away.expires and away.text in _about(store, "Is Robin here?")
    assert prompt_note(away).startswith(" (up to Friday ")


async def test_overnight_learning_is_given_and_marked(hass: HomeAssistant):
    store = _store(hass)
    guess = store.add("The parrot sleeps under a blanket.", source="reflection")
    guess.expires = (dt_util.now().date() + timedelta(days=GUESS_DAYS)).isoformat()
    assert _about(store, "how is the parrot") == [guess.text]
    assert prompt_note(guess) == " (a guess)"  # when it's let go of says nothing about the parrot


async def test_what_was_announced_is_never_given_as_known(hass: HomeAssistant):
    store = _store(hass)
    for source in ("calendar", "briefing", "notification"):
        store.pin(store.add(f"The {source} parcel comes.", source=source).id)
    assert _about(store, "where is the parcel") == []


async def test_many_pinned_leave_room_for_what_was_asked(hass: HomeAssistant):
    store = _store(hass)
    for n in range(12):
        store.pin(store.add(f"Pinned note about subject{n}", source="voice").id)
    given = _about(store, "Where are the rabbits?")
    assert len(given) == 13
    few = [m.text for m in store.for_prompt("Where are the rabbits?", 4, strict=True)]
    assert len(few) == 4 and "Pinned note about subject11" in few and any(t.startswith("The rabbits") for t in few)


# ----- in the voice's own context -------------------------------------------------------------------
async def _prompt(hass, asked, platform="test"):
    token = current_request.set(asked)
    try:
        return (await llm.async_get_api(hass, "sentient", llm.LLMContext(
            platform=platform, context=Context(), language="en", assistant="conversation", device_id=None))).api_prompt
    finally:
        current_request.reset(token)


async def _house(hass):
    hass.states.async_set("camera.drive", "idle", {"friendly_name": "Drive"})
    entry = await _setup(hass, focused_tools=True)
    rt = entry.runtime_data
    rt.memory.pin(rt.memory.add("Robin is pronounced Robbin.", source="voice").id)
    rt.memory.add("The rabbits live in the hutch by the shed.", source="voice")
    rt.memory.add("Never claim Robin's car is on the drive without checking the camera first.", "correction", source="voice")
    return rt


@pytest.mark.parametrize("asked", ["turn the lamp off", "Look at the drive camera, is Robin's car there?", "what's on my calendar tomorrow"])
async def test_pinned_reaches_every_kind_of_request(hass: HomeAssistant, asked):
    await _house(hass)
    prompt = await _prompt(hass, asked)
    assert prompt.count("Robin is pronounced Robbin.") == 1 and "The rabbits live" not in prompt


async def test_a_look_at_a_camera_gets_its_corrections(hass: HomeAssistant):
    rt = await _house(hass)
    rt.memory.add("The drive camera saw a parcel.", source="voice")
    prompt = await _prompt(hass, "Look at the drive camera, is Robin's car there?")
    assert "without checking the camera first" in prompt
    assert "saw a parcel" not in prompt  # a stored fact could pass for what's there now


async def test_a_calendar_question_gets_no_correction_about_a_day(hass: HomeAssistant):
    rt = await _house(hass)
    rt.memory.add("The dentist appointment is on Friday, not Thursday.", "correction", source="voice")
    assert "not Thursday" not in await _prompt(hass, "When is the dentist appointment on my calendar?")


async def test_guests_dont_get_the_pinned_ones(hass: HomeAssistant):
    rt = await _house(hass)
    rt.speech.guest_mode = True
    assert "Robbin" not in await _prompt(hass, "turn the lamp off")
    assert "Robbin" not in await _prompt(hass, "Look at the drive camera")


async def test_looking_at_the_context_uses_nothing_up(hass: HomeAssistant):
    """The preview in the page counted as a use and could take a question that was waiting to be asked."""
    rt = await _house(hass)
    rt.options = {**rt.options, "ask_later": True}
    rt.threads.items = [{"question": "How did it go?", "about": "the match", "due": dt_util.utcnow().isoformat()}]
    rabbits = next(m for m in rt.memory.items if m.text.startswith("The rabbits"))
    prompt = await _prompt(hass, "Where are the rabbits?", platform="sentient_preview")
    assert "The rabbits live" in prompt and rabbits.hits == 0 and len(rt.threads.waiting()) == 1
    # nor do the self-test's questions: every night they made the same memories look used
    token = ACTIVE.set(True)
    try:
        assert "The rabbits live" in await _prompt(hass, "Where are the rabbits?")
    finally:
        ACTIVE.reset(token)
    assert rabbits.hits == 0 and len(rt.threads.waiting()) == 1
    await _prompt(hass, "Where are the rabbits?")
    assert rabbits.hits == 1


# ----- corrections that have nothing to do with it --------------------------------------------------
LIGHTS = [
    'In the kitchen, "Brightwise" means setting the light to a bright white.',
    "When asked to fade a light, use a gradual transition.",
    "When stopping party mode, verify the lights return to their original colour.",
    "In the kitchen, the kitchen speaker is also called the kitchen media player.",
]


@pytest.mark.parametrize("asked, ids", [
    ("turn on the kitchen light", []), ("turn the lights off", []), ("fade the light in the kitchen", ["1"]),
    ("brightwise", ["0"]), ("stop party mode", ["2"])])
def test_a_plain_light_request_brings_no_unrelated_corrections(asked, ids):
    finder = _finder(LIGHTS)
    finder.names = [*finder.names, ("kitchen", "media_player.kitchen")]
    for m in finder.rules:
        m.links = [*m.links, *(["media_player.kitchen"] if "speaker" in m.text else [])]
    assert [m.id for m in finder.pick(asked)] == ids
