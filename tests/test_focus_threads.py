"""Focused voice tools and asking later how something went — both optional, both off by default."""

import pytest
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import Focus, current_request

OPTIONS = {"persona": "Nova", "speakers": [], "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _api(hass, asked: str | None = None):
    token = current_request.set(asked)
    try:
        return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                    assistant=None, device_id=None))
    finally:
        current_request.reset(token)


def test_topics_and_follow_ups() -> None:
    focus = Focus()
    tools = focus.tools_for("is anyone at the gate?", "c1")
    assert "sentient_look" in tools and "sentient_remember" in tools and "sentient_party" not in tools
    assert "sentient_look" in focus.tools_for("yes please", "c1")  # a short answer keeps the last topic's tools
    assert focus.tools_for("what do you reckon to pineapple on pizza", "c2") is None  # no clear match: everything


async def test_focused_tools_through_the_voice_agent_only(hass: HomeAssistant) -> None:
    await _setup(hass)  # always on now
    every = {t.name for t in (await _api(hass, None)).tools}
    assert "sentient_party" in every
    focused = {t.name for t in (await _api(hass, "is anyone at the gate?")).tools}
    assert "sentient_look" in focused and "sentient_party" not in focused and len(focused) < len(every)
    assert {t.name for t in (await _api(hass, None)).tools} == every  # not through the voice agent: everything


async def test_asks_once_when_due_and_never_mid_command(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass, ask_later=True)
    api = await _api(hass, "we're taking the cat to the vet tomorrow")
    assert "sentient_ask_later" in {t.name for t in api.tools}
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_ask_later", tool_args={
        "question": "How did the vet go with the cat?", "about": "the cat's vet visit", "hours": 20}))
    assert out["saved"] == "the cat's vet visit"
    assert "How did the vet go" not in (await _api(hass, "hello")).api_prompt  # not due yet
    freezer.tick(timedelta(hours=21))
    assert "How did the vet go" not in (await _api(hass, "turn the kitchen light off")).api_prompt  # a plain command
    assert "How did the vet go" in (await _api(hass, "how's the weather looking")).api_prompt
    assert "How did the vet go" not in (await _api(hass, "how's the weather looking")).api_prompt  # only once
    assert any(i["kind"] == "mind" and "vet" in i["text"] for i in entry.runtime_data.timeline.items)


async def test_ask_later_off_and_cleared(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ask_later=True)
    entry.runtime_data.threads.add("How was the trip?", "the trip", 1)
    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "ask_later": False})
    await hass.async_block_till_done()
    assert not entry.runtime_data.threads.items
    api = await _api(hass, "hello")
    assert "sentient_ask_later" not in {t.name for t in api.tools} and "sentient_ask_later" not in api.api_prompt


def test_plain_command_gets_only_the_essentials() -> None:
    tools = Focus().tools_for("turn the kitchen light off")
    assert tools is not None and "sentient_remember" in tools and "sentient_look" not in tools


def test_focus_keeps_location_and_schedule_edit_tools_available() -> None:
    focus = Focus()
    assert "sentient_zone_reminder" in focus.tools_for("Notify me when Emma gets home")
    assert "sentient_zone_reminder" in focus.tools_for("Let me know when Emma leaves the house")
    assert "sentient_zone_reminder" not in focus.tools_for("Remind me at 3 pm to leave for work")
    assert "sentient_edit_automation" in focus.tools_for("Change the trigger time to 2 pm")


@pytest.mark.parametrize("text", [
    "Put that change back", "Put the last change back", "Put that automation back", "Undo my last automation change",
    "Put back that change", "Put it back how it was", "Change the porch automation back",
])
def test_putting_an_automation_back_keeps_its_tool(text) -> None:
    """27 Dec, on the house: "put that change back" are the words Sentient suggests, and they didn't reach the tool."""
    assert "sentient_ideas" in Focus().tools_for(text)


def test_focus_keeps_asked_sequence_watch_available() -> None:
    tools = Focus().tools_for(
        "Let me know if the back door opens, then the garden sensor turns on, but the gate doesn't open in two minutes."
    )
    assert tools is not None and "sentient_watch_sequence" in tools


async def test_the_voice_knows_it_cant_do_physical_things(hass: HomeAssistant) -> None:
    """14 Nov 13:09: "Shall I pop out and feed them now?" about the rabbits."""
    await _setup(hass)
    prompt = (await _api(hass, "have the rabbits been fed?")).api_prompt
    assert "You have no body" in prompt and "Never offer to do anything physical yourself" in prompt


def test_cross_domain_investigations_keep_all_tools_available() -> None:
    from custom_components.sentient.focus import Focus
    focus = Focus()
    assert focus.tools_for("Why did the garden camera and heating automation stop working?") is None
    selected = focus.tools_for("Is the garden camera working?")
    assert selected is not None and "sentient_camera_activity" in selected


async def test_a_game_request_is_told_to_start_and_ask_so_the_conversation_stays_open(hass: HomeAssistant) -> None:
    """30 Nov: "Let's play a quick game of twenty questions" got "Sounds fun." and the conversation closed."""
    await _setup(hass)
    asked = (await _api(hass, "Let's play a quick game of twenty questions")).api_prompt
    assert "start it straight away" in asked and "never just say it sounds fun" in asked
    assert "start it straight away" not in (await _api(hass, "What's the weather like?")).api_prompt


def _all_sentient_tools() -> set[str]:
    """Every Sentient tool class's name, from the classes themselves (so a new tool can't be forgotten)."""
    import importlib
    import pkgutil

    import custom_components.sentient as pkg

    for mod in pkgutil.iter_modules(pkg.__path__):
        importlib.import_module(f"{pkg.__name__}.{mod.name}")
    seen: set[str] = set()
    todo = list(llm.Tool.__subclasses__())
    while todo:
        cls = todo.pop()
        todo.extend(cls.__subclasses__())
        name = getattr(cls, "name", None)
        if (cls.__module__.startswith(pkg.__name__) and isinstance(name, str) and name.startswith("sentient_")):
            seen.add(name)
    return seen


def test_every_tool_is_reachable_when_focused() -> None:
    """Live 7 Dec (1.42.0): with focused tools on, 'anyone upstairs?' and 'is the hallway warming up?' never reached
    their tools, and neither could music, holiday mode, ready-tonight or scenes, because no topic listed them."""
    from custom_components.sentient.focus import ALWAYS, TOPICS

    reachable = set(ALWAYS).union(*(tools for _words, tools in TOPICS.values()))
    tools = _all_sentient_tools() - {"sentient_control"}  # guarded control adds it after focusing, every time
    assert len(tools) > 50
    assert not tools - reachable, f"tools no focused request can reach: {sorted(tools - reachable)}"
    assert not reachable - tools, f"topic names with no such tool: {sorted(reachable - tools)}"


def test_live_questions_get_their_tools() -> None:
    focus = Focus()
    for asked, tool in [
        ("Is anyone upstairs?", "sentient_floor_presence"),
        ("is anybody downstairs", "sentient_floor_presence"),
        ("Is the house empty?", "sentient_floor_presence"),
        ("Is the hallway warming up?", "sentient_room_warming"),
        ("is the lounge getting any warmer", "sentient_room_warming"),
        ("put some Coldplay on in the kitchen", "sentient_music"),
        ("play something calm", "sentient_music"),
        ("we're going on holiday until Sunday", "sentient_holiday"),
        ("is everything sorted for the night?", "sentient_ready_tonight"),
        ("make sure everything's ready for tonight", "sentient_ready_tonight"),
        ("something cosy for movie night, set a scene", "sentient_scene"),
    ]:
        tools = focus.tools_for(asked)
        assert tools is not None and tool in tools, asked


async def test_floor_and_warming_tools_offered_through_focused_voice(hass: HomeAssistant) -> None:
    await _setup(hass, focused_tools=True, floor_presence=True, warming_check=True)
    assert "sentient_floor_presence" in {t.name for t in (await _api(hass, "Is anyone upstairs?")).tools}
    assert "sentient_room_warming" in {t.name for t in (await _api(hass, "Is the hallway warming up?")).tools}


def test_a_yes_with_more_words_keeps_the_last_topics_tools() -> None:
    """Live 7 Dec 2026: "Yes, check for me please." after a drive/camera question matched only the
    general "house" topic, so sentient_camera_activity was dropped and the model's call to it failed."""
    focus = Focus()
    assert "sentient_camera_activity" in focus.tools_for("Is Kayleigh's car on the drive?", "c1")
    for reply in ("Yes, check for me please.", "Yeah go on, have a look", "Ok, do that", "Please do"):
        assert "sentient_camera_activity" in focus.tools_for(reply, "c1"), reply
    # the topic still carries to the turn after
    assert "sentient_camera_activity" in focus.tools_for("yes please", "c1")


def test_a_new_named_topic_after_yes_does_not_inherit_everything() -> None:
    focus = Focus()
    focus.tools_for("Is anyone at the gate?", "c1")
    # a fresh, fully named request on another topic still narrows, as before
    assert "sentient_camera_activity" not in focus.tools_for("Turn the heating up to 20 degrees", "c1")



async def test_standalone_simple_chat_has_real_prompt_savings(hass):
    """Compare the actual API schema and prompt before/after, without a provider call."""
    from unittest.mock import patch
    from custom_components.sentient.llm_api import tool_chars
    from custom_components.sentient.focus import SMALL_CHAT_TOOLS

    await _setup(hass, ask_later=True)
    for asked in ("Tell me a joke", "How do you spell rhythm?", "What is 2+2?", "What is 27 ÷ 3?", "What is two plus two?"):
        with patch("custom_components.sentient.focus.standalone_small_chat", return_value=False):
            baseline = await _api(hass, asked)
        compact = await _api(hass, asked)
        old, new = {t.name for t in baseline.tools}, {t.name for t in compact.tools}
        assert new == old & SMALL_CHAT_TOOLS, (asked, new)
        assert {"sentient_session", "sentient_recall", "sentient_correction", "sentient_ask_later"} <= new
        assert tool_chars(compact.tools) < tool_chars(baseline.tools) * .5
        assert len(compact.api_prompt) <= len(baseline.api_prompt)
        assert "sentient_correction" in compact.api_prompt
        print(f"{asked}: {len(old)}->{len(new)} tools, {tool_chars(baseline.tools)}->{tool_chars(compact.tools)} "
              f"tool chars, {len(baseline.api_prompt)}->{len(compact.api_prompt)} prompt chars")


async def test_small_chat_never_changes_ambiguous_and_household_routes(hass):
    from unittest.mock import patch

    await _setup(hass, ask_later=True)
    for asked in (
        "Tell me another joke", "Tell me a riddle", "What is the capital of France?",
        "What is 21 degrees", "What is 27 divided by 3?", "How do you spell camera?", "What does chest pain mean?",
        "How is the heating?", "Did the gate open earlier?", "Remember to tell me a joke",
        "Tell me a joke and turn the heating on", "Yes please", "What about the shed?",
        "Ask me a question", "What is 2+2? And is the front door open?", "What is my phone number?",
    ):
        with patch("custom_components.sentient.focus.standalone_small_chat", return_value=False):
            baseline = await _api(hass, asked)
        actual = await _api(hass, asked)
        assert {t.name for t in actual.tools} == {t.name for t in baseline.tools}, asked


async def test_small_chat_keeps_context_game_routine_and_pending_questions(hass):
    from unittest.mock import patch
    from types import SimpleNamespace
    from homeassistant.components.conversation.chat_log import current_chat_log
    from custom_components.sentient.conversation_quality import TURN
    from custom_components.sentient.sessions import current_session, VoiceSession
    from homeassistant.util import dt as dt_util

    entry = await _setup(hass, ask_later=True, games=True)
    rt = entry.runtime_data
    asked = "Tell me a joke"
    with patch("custom_components.sentient.focus.standalone_small_chat", return_value=False):
        old = {t.name for t in (await _api(hass, asked)).tools}

    def assert_old(api):
        assert {t.name for t in api.tools} >= old

    # Existing provider history prevents slimming even if the current words
    # exactly match a simple request.
    prior = SimpleNamespace(conversation_id="prior", content=[
        SimpleNamespace(role="user", content="Can we play a game?"),
        SimpleNamespace(role="assistant", content="What shall we play?"),
        SimpleNamespace(role="user", content=asked)])
    token = current_chat_log.set(prior)
    try:
        assert_old(await _api(hass, asked))
    finally:
        current_chat_log.reset(token)
    token = TURN.set({"carried": True})
    try:
        assert_old(await _api(hass, asked))
    finally:
        TURN.reset(token)
    token = current_session.set(VoiceSession("prior", (None, None, None), dt_util.utcnow(), turn=2))
    try:
        assert_old(await _api(hass, asked))
    finally:
        current_session.reset(token)

    # The same exact words can name a user-authored routine, so don't slim.
    rt.shortcuts.upsert({"name": "Tell me a joke"})
    assert_old(await _api(hass, asked))
    rt.shortcuts.items.clear()

    rt.speech._questions["assist_satellite.kitchen"] = {"question": "An earlier ask-first question"}
    assert_old(await _api(hass, asked))
    rt.speech._questions.clear()

    assert rt.games.enabled
    rt.games.save_game("Twenty questions")
    assert rt.games.start("Twenty questions") is not None and rt.games.active is not None
    names = {t.name for t in (await _api(hass, asked)).tools}
    assert old <= names and {"sentient_game_set", "sentient_game_log"} <= names


async def test_due_social_followup_is_still_offered_in_small_chat(hass, freezer):
    entry = await _setup(hass, ask_later=True)
    entry.runtime_data.threads.add("How did the trip go?", "the trip", 1)
    freezer.tick(timedelta(hours=2))
    api = await _api(hass, "Tell me a joke")
    assert "sentient_ask_later" in {t.name for t in api.tools}
    assert "How did the trip go?" in api.api_prompt



async def test_real_first_provider_turn_is_eligible_for_small_chat(hass):
    from homeassistant.components.conversation.chat_log import async_get_chat_log
    from homeassistant.helpers import chat_session
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.sessions import current_session, VoiceSession
    from custom_components.sentient.focus import SMALL_CHAT_TOOLS
    from tests.test_voice_sessions_control import request

    await _setup(hass, ask_later=True)
    asked = "Tell me a joke"
    incoming = request(asked, cid=None, device=None)
    with chat_session.async_get_chat_session(hass, None) as session, async_get_chat_log(hass, session, incoming) as log:
        session_token = current_session.set(VoiceSession(log.conversation_id, (None, None, None),
                                                        dt_util.utcnow(), turn=1))
        try:
            api = await _api(hass, asked)
            assert {t.name for t in api.tools} <= SMALL_CHAT_TOOLS
            assert "sentient_session" in {t.name for t in api.tools}
        finally:
            current_session.reset(session_token)
