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
    correction = next(m for m in rt.memory.items if m.category == "correction")
    preview = await _prompt(hass, "Look at the drive camera, is Robin's car there?", platform="sentient_preview")
    assert "without checking the camera first" in preview and correction.hits == 0 and correction.used is None
    prompt = await _prompt(hass, "Look at the drive camera, is Robin's car there?")
    assert "without checking the camera first" in prompt and correction.hits == 1 and correction.used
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


async def test_nonstrict_selection_preview_is_read_only(hass: HomeAssistant):
    store = MemoryStore(hass, "preview")
    memory = store.add("The parrot is called Pip.")
    assert memory in store.for_prompt("What is the parrot called?", 4, count=False)
    assert memory.used is None and memory.hits == 0
    assert memory in store.for_prompt("What is the parrot called?", 4)
    assert memory.used and memory.hits == 1


async def test_only_memories_that_fit_the_real_prompt_earn_retention(hass: HomeAssistant, monkeypatch):
    from unittest.mock import Mock

    from custom_components.sentient import llm_api, memory as storage

    rt = (await _setup(hass, focused_tools=True)).runtime_data
    omitted = rt.memory.add("The parrot sleeps in a large cage by the conservatory window and enjoys a blanket.")
    included = rt.memory.add("The parrot is called Pip.")
    # Both are ranked for the request, but only the short one fits.
    query = "What is the parrot called?"
    assert set(m.id for m in rt.memory.for_prompt(query, 20, strict=True, count=False)) == {omitted.id, included.id}
    monkeypatch.setattr(llm_api, "ABOUT_CHARS", 50)
    save = Mock()
    monkeypatch.setattr(rt.memory._store, "async_delay_save", save)

    preview = await _prompt(hass, query, platform="sentient_preview")
    assert included.text in preview and omitted.text not in preview
    assert all(m.hits == 0 and m.used is None for m in (included, omitted))
    save.assert_not_called()
    prompt = await _prompt(hass, query)
    assert included.text in prompt and omitted.text not in prompt
    assert included.hits == 1 and included.used
    assert omitted.hits == 0 and omitted.used is None
    save.assert_called_once()
    persisted = {m["id"]: m for m in save.call_args.args[0]()["items"]}
    assert persisted[included.id]["hits"] == 1 and persisted[included.id]["used"]
    assert persisted[omitted.id]["hits"] == 0 and persisted[omitted.id]["used"] is None
    # A falsely credited omitted memory would be protected from eviction.
    monkeypatch.setattr(storage, "MEMORY_MAX_ITEMS", len(rt.memory.all_items))
    rt.memory.add("The spare book is downstairs.")
    assert rt.memory.get(omitted.id) is None and rt.memory.get(included.id) is included


async def test_legacy_speaker_scope_counts_only_their_final_memories(hass: HomeAssistant, monkeypatch):
    from types import SimpleNamespace

    from custom_components.sentient import voice_id

    rt = (await _setup(hass, focused_tools=True, speaker_memories=True, voice_id=True)).runtime_data
    monkeypatch.setattr(voice_id, "enabled", lambda *_: True)
    mine = rt.memory.add("Alex prefers jasmine tea.", "preference", owner="alex")
    hidden = rt.memory.add("Sam prefers peppermint tea.", "preference", owner="sam")
    query = "What tea do we prefer?"
    assert hidden in rt.memory.for_prompt(query, 20, strict=True, count=False)
    token = voice_id.current_speaker.set(SimpleNamespace(display_name="Alex", share_name=True))
    try:
        prompt = await _prompt(hass, query)
    finally:
        voice_id.current_speaker.reset(token)
    assert mine.text in prompt and hidden.text not in prompt
    assert mine.hits == 1 and mine.used
    assert hidden.hits == 0 and hidden.used is None


async def test_recall_alternative_queries_credit_each_returned_memory_once(hass: HomeAssistant):
    from custom_components.sentient.conversation_quality import TURN
    from custom_components.sentient.llm_api import RecallTool

    rt = (await _setup(hass, focused_tools=True)).runtime_data
    remembered = rt.memory.add("The parrot is called Pip.")
    input = llm.ToolInput("sentient_recall", {"query": "parrot", "also": ["parrot", "Pip"]})

    def context(platform):
        return llm.LLMContext(platform=platform, context=Context(), language="en", assistant="conversation", device_id=None)

    assert (await RecallTool().async_call(hass, input, context("sentient_preview")))["memories"][0]["id"] == remembered.id
    assert remembered.hits == 0 and remembered.used is None
    token = ACTIVE.set(True)
    try:
        assert (await RecallTool().async_call(hass, input, context("test")))["memories"][0]["id"] == remembered.id
    finally:
        ACTIVE.reset(token)
    assert remembered.hits == 0 and remembered.used is None
    rows = (await RecallTool().async_call(hass, input, context("test")))["memories"]
    assert [m["id"] for m in rows] == [remembered.id]
    assert remembered.hits == 1 and remembered.used

    # Provider retry or recall in the same turn is the same use, not a new
    # request. A later turn can still earn its own hit.
    token = TURN.set({})
    try:
        assert remembered.text in await _prompt(hass, "What is the parrot called?")
        assert remembered.text in await _prompt(hass, "What is the parrot called?")
        await RecallTool().async_call(hass, input, context("test"))
        assert remembered.hits == 2
    finally:
        TURN.reset(token)
    token = TURN.set({})
    try:
        await RecallTool().async_call(hass, input, context("test"))
        assert remembered.hits == 3
    finally:
        TURN.reset(token)



async def test_legacy_hidden_pinned_memory_cannot_consume_only_prompt_slot(hass, monkeypatch):
    from types import SimpleNamespace
    from custom_components.sentient import voice_id

    rt = (await _setup(hass, focused_tools=True, speaker_memories=True, voice_id=True,
                       prompt_memories=1)).runtime_data
    rt.options["prompt_memories"] = 1
    monkeypatch.setattr(voice_id, "enabled", lambda *_: True)
    shared = rt.memory.add("The spare blankets are stored in the hallway cupboard.")
    hidden = rt.memory.add("Sam prefers peppermint tea.", "preference", owner="sam")
    rt.memory.pin(hidden.id)
    query = "Where are the spare blankets stored?"
    assert hidden in rt.memory.for_prompt(query, 1, strict=True, count=False)
    token = voice_id.current_speaker.set(SimpleNamespace(display_name="Alex", share_name=True))
    try:
        said = await _prompt(hass, query)
    finally:
        voice_id.current_speaker.reset(token)
    assert shared.text in said
    assert hidden.text not in said and hidden.hits == 0


@pytest.mark.parametrize("change", ["guest", "guest_cycle", "forgotten", "deleted", "edited", "reclassified", "new_options", "private_satellite"])
async def test_real_recall_never_returns_or_credits_memory_after_scope_changes(hass, change, monkeypatch):
    from unittest.mock import AsyncMock
    from custom_components.sentient.conversation_quality import TURN

    entry = await _setup(hass, focused_tools=False)
    rt = entry.runtime_data
    remembered = rt.memory.add("The parrot is called Pip.")
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    original_hits = remembered.hits
    satellite_private = False

    async def search(*args):
        nonlocal satellite_private
        if change == "guest":
            rt.speech.guest_mode = True
        elif change == "guest_cycle":
            from custom_components.sentient.switch import set_guest_mode
            set_guest_mode(hass, entry, True)
            set_guest_mode(hass, entry, False)
        elif change == "forgotten":
            rt.speech._privacy_generation += 1
        elif change == "deleted":
            assert rt.memory.forget(remembered.id) is remembered
        elif change == "edited":
            rt.memory.update(remembered.id, "The parrot is called Poppy.")
        elif change == "reclassified":
            remembered.level = "private"
        elif change == "new_options":
            rt.options = dict(rt.options)
        elif change == "private_satellite":
            satellite_private = True
        return [{"text": "A historical entry"}]

    monkeypatch.setattr(rt.profiles, "for_speaker", lambda _: {"private": True} if satellite_private else None)
    lookup = AsyncMock(side_effect=search)
    monkeypatch.setattr(rt.brain, "async_search", lookup)
    token = TURN.set({"history_satellite": "assist_satellite.study"})
    try:
        result = await api.async_call_tool(llm.ToolInput("sentient_recall", {"query": "parrot"}))
    finally:
        TURN.reset(token)
    lookup.assert_awaited_once()
    rows = getattr(result, "data", result)
    assert rows["memories"] == []
    assert not rows.get("earlier")
    assert remembered.hits == original_hits


async def test_real_recall_and_correction_cannot_bypass_guest_history_privacy(hass):
    rt = (await _setup(hass, focused_tools=False)).runtime_data
    remembered = rt.memory.add("The parrot is called Pip.")
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    rt.speech.guest_mode = True  # a tool already advertised before the mode changed
    result = await api.async_call_tool(llm.ToolInput("sentient_recall", {"query": "parrot"}))
    assert getattr(result, "data", result)["memories"] == []
    assert remembered.hits == 0
    token = current_request.set("No, I meant the lamp")
    try:
        result = await api.async_call_tool(llm.ToolInput("sentient_correction", {"lesson": "The light means the lamp."}))
    finally:
        current_request.reset(token)
    assert "learned" not in getattr(result, "data", result)
    assert rt.memory.items == [remembered]


@pytest.mark.parametrize("blocked", ["guest", "private_satellite", "unknown"])
async def test_real_correction_cannot_write_shared_learning_when_private(hass, blocked, monkeypatch):
    from types import SimpleNamespace
    from custom_components.sentient import voice_id
    from custom_components.sentient.conversation_quality import TURN

    rt = (await _setup(hass, focused_tools=False, voice_id_unknown=True)).runtime_data
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    if blocked == "guest":
        rt.speech.guest_mode = True
    elif blocked == "private_satellite":
        monkeypatch.setattr(rt.profiles, "for_speaker", lambda _: {"private": True})
    turn = TURN.set({"history_satellite": "assist_satellite.study"})
    speaker = voice_id.current_speaker.set(SimpleNamespace(display_name=None) if blocked == "unknown" else None)
    request = current_request.set("No, I meant the lamp")
    try:
        result = await api.async_call_tool(llm.ToolInput("sentient_correction", {"lesson": "The light means the lamp."}))
        assert "learned" not in getattr(result, "data", result)
        assert not TURN.get().get("corrected")
    finally:
        current_request.reset(request)
        voice_id.current_speaker.reset(speaker)
        TURN.reset(turn)
    assert not rt.memory.items


async def test_real_shared_correction_requires_house_memory_permission(hass, hass_admin_user, hass_read_only_user):
    rt = (await _setup(hass, focused_tools=False)).runtime_data
    async def call(user):
        ctx = llm.LLMContext(platform="test", context=Context(user_id=user.id), language="en",
                             assistant="conversation", device_id=None)
        api = await llm.async_get_api(hass, "sentient", ctx)
        request = current_request.set("No, I meant the lamp")
        try:
            result = await api.async_call_tool(llm.ToolInput("sentient_correction", {"lesson": "The light means the lamp."}))
            return getattr(result, "data", result)
        finally:
            current_request.reset(request)

    assert "learned" not in await call(hass_read_only_user)
    assert not rt.memory.items
    assert (await call(hass_admin_user))["learned"] == "The light means the lamp."
    assert len(rt.memory.items) == 1


@pytest.mark.parametrize("mode", ["guest", "private_satellite"])
@pytest.mark.parametrize("action", ["remember", "forget"])
async def test_real_memory_write_and_forget_obey_private_scope(hass, mode, action, monkeypatch):
    from custom_components.sentient.conversation_quality import TURN

    rt = (await _setup(hass, focused_tools=False)).runtime_data
    remembered = rt.memory.add("The parrot is called Pip.")
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    if mode == "guest":
        rt.speech.guest_mode = True
    else:
        monkeypatch.setattr(rt.profiles, "for_speaker", lambda _: {"private": True})
    token = TURN.set({"history_satellite": "assist_satellite.study"})
    try:
        if action == "remember":
            await api.async_call_tool(llm.ToolInput("sentient_remember", {"text": "Another household fact."}))
        else:
            await api.async_call_tool(llm.ToolInput("sentient_forget", {"what": remembered.id}))
        assert rt.memory.items == [remembered]
    finally:
        TURN.reset(token)


@pytest.mark.parametrize("target", ["other", "hidden"])
async def test_real_legacy_forget_cannot_delete_hidden_or_other_speakers_memory(hass, target, monkeypatch):
    from types import SimpleNamespace
    from custom_components.sentient import voice_id

    rt = (await _setup(hass, focused_tools=False, speaker_memories=True, voice_id=True)).runtime_data
    monkeypatch.setattr(voice_id, "enabled", lambda *_: True)
    mine = rt.memory.add("Alex prefers jasmine tea.", owner="alex")
    other = rt.memory.add("Sam prefers peppermint tea.", owner="sam")
    hidden = rt.memory.add("Alex's private note.", owner="alex", level="private")
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
    token = voice_id.current_speaker.set(SimpleNamespace(display_name="Alex", share_name=True))
    try:
        api = await llm.async_get_api(hass, "sentient", ctx)
        item = other if target == "other" else hidden
        result = await api.async_call_tool(llm.ToolInput("sentient_forget", {"what": item.id}))
        assert not getattr(result, "data", result)["forgotten"]
        assert rt.memory.get(item.id) is item
        result = await api.async_call_tool(llm.ToolInput("sentient_forget", {"what": mine.id}))
        assert getattr(result, "data", result)["forgotten"] == mine.text
        assert rt.memory.get(mine.id) is None
    finally:
        voice_id.current_speaker.reset(token)


@pytest.mark.parametrize("scope", ["private", "other_speaker", "shared"])
async def test_memory_rarity_uses_only_the_speakers_authorised_corpus(hass, scope, monkeypatch):
    """An unrelated person's private notes cannot suppress a useful household fact."""
    from types import SimpleNamespace
    from custom_components.sentient import voice_id

    rt = (await _setup(hass, focused_tools=True, speaker_memories=True, voice_id=True)).runtime_data
    monkeypatch.setattr(voice_id, "enabled", lambda *_: True)
    shared = rt.memory.add("The parrot is called Pip.")
    query = "How is the parrot?"
    token = voice_id.current_speaker.set(SimpleNamespace(display_name="Alex", share_name=True))
    try:
        before = await _prompt(hass, query)
        assert shared.text in before and shared.hits == 1
        fields = ({"level": "private", "owner": "alex"} if scope == "private" else
                  {"owner": "sam"} if scope == "other_speaker" else {})
        noise = [rt.memory.add(text, **fields) for text in (
            "The parrot has green feathers.",
            "The parrot prefers millet for breakfast.",
            "The parrot whistles a tune.",
            "The parrot sleeps beneath a blanket.",
        )]
        assert len({m.id for m in [shared, *noise]}) == 5
        after = await _prompt(hass, query)
        if scope == "shared":
            # A genuinely common topic still needs more detail.
            assert shared.text not in after and shared.hits == 1
        else:
            assert shared.text in after and shared.hits == 2
            assert all(m.text not in after for m in noise)
        assert all(m.hits == 0 and m.used is None for m in noise)
    finally:
        voice_id.current_speaker.reset(token)


@pytest.mark.parametrize("known,asked", [
    ("The sofa is being collected on Friday.", "When are they taking the settee?"),
    ("The washing machine leaks on a fast spin.", "Is there anything wrong with the washer?"),
    ("The broadband renewal is due in March.", "When does the internet contract end?"),
    ("The downstairs toilet flush sticks.", "What's up with the loo?"),
    ("The holiday to Spain is booked for June.", "When is our vacation?"),
])
async def test_a_memory_is_found_when_asked_for_in_another_everyday_word(hass, known, asked):
    store = MemoryStore(hass, "words")
    for text in (known, "The bins go out on Tuesday night.", "The shed key hangs by the back door."):
        store.add(text)
    assert [m.text for m in store.matching(asked)] == [known]
    assert store.search(asked, 3, count_hits=False)[0].text == known
