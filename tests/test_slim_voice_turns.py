"""1.72: slimmer voice turns. Measured 19 Dec: the tools' descriptions were most of what the voice read each turn
(about 53,000 characters for every tool, against about 8,000 of instructions), and a request that matched no topic
got every tool. Now a plain command gets only what a command can need, chat gets the always-on tools, an unmatched
request gets everything but the specialists, and the prompt only explains tools the turn was given."""

import re

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.conversation_quality import TURN, ConversationQuality
from custom_components.sentient.focus import ALWAYS, COMMAND_TOOLS, SPECIALISTS, TOPICS, Focus, current_request
from custom_components.sentient.llm_api import tool_chars

# a house with most features on, as a real one is
OPTIONS = {
    "persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
    "quiet_start": "00:00:00", "quiet_end": "00:00:00", "focused_tools": True, "ask_later": True,
    "automation_builder": True, "big_plans": True, "books": True, "calendar_clashes": True, "camera_security": True,
    "capability_awareness": True, "clip_watch": True, "conversation_sessions": True, "floor_presence": True,
    "games": True, "goals": True, "holiday_mode": True, "house_ledger": True, "manuals": True, "memory_time": True,
    "put_right": True, "ready_tonight": True, "recipes": True, "rules": True, "security_audit": True,
    "security_coverage": True, "security_event_feedback": True, "security_incidents": True, "sequence_watches": True,
    "specific_clarification": True, "unified_evidence": True, "voice_lists": True, "warming_check": True,
    "weather_warnings": True, "voice_settings": True, "personal_zones": True, "telegram_enabled": True,
}


async def _house(hass: HomeAssistant, **extra) -> MockConfigEntry:
    assert await async_setup_component(hass, "homeassistant", {})
    hass.states.async_set("todo.shopping", "2", {"friendly_name": "Shopping"})
    hass.states.async_set("calendar.home", "off", {"friendly_name": "Home"})
    async_expose_entity(hass, "conversation", "calendar.home", True)
    hass.states.async_set("climate.heating", "heat", {"friendly_name": "Heating", "temperature": 20})
    hass.states.async_set("weather.home", "cloudy", {"temperature": 7})
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, **extra})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _turn(hass: HomeAssistant, asked: str | None):
    token = current_request.set(asked)
    try:
        return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(
            platform="t", context=Context(), language="en", assistant="conversation", device_id=None))
    finally:
        current_request.reset(token)


def _names(api) -> set[str]:
    return {t.name for t in api.tools}


async def test_a_plain_command_reads_less_than_half_what_it_did(hass: HomeAssistant) -> None:
    await _house(hass)
    every = await _turn(hass, None)
    command = await _turn(hass, "turn off the kitchen light")
    assert _names(command) <= COMMAND_TOOLS and "sentient_devices" in _names(command)
    before = len(every.api_prompt) + tool_chars(every.tools)
    after = len(command.api_prompt) + tool_chars(command.tools)
    assert after < before / 2, (after, before)
    assert tool_chars(command.tools) < 12000  # was about 19,000 with the always-on tools


async def test_chat_gets_only_the_always_on_tools(hass: HomeAssistant) -> None:
    await _house(hass)
    for asked in ("tell me a joke", "thanks Nova", "what time is it?", "how do you spell necessary",
                  "what's the capital of Peru", "how are you"):
        names = _names(await _turn(hass, asked))
        assert names <= ALWAYS, (asked, names - ALWAYS)


async def test_an_unmatched_request_gets_everything_but_the_specialists(hass: HomeAssistant) -> None:
    await _house(hass)
    every = _names(await _turn(hass, None))
    names = _names(await _turn(hass, "what do you reckon to pineapple on pizza"))
    assert names == every - SPECIALISTS
    assert {"sentient_watch", "sentient_remind", "sentient_house_check"} <= names
    assert not names & {"sentient_party", "sentient_book", "sentient_recipe", "sentient_make_rule"}
    # their own words still bring them in
    assert "sentient_book" in _names(await _turn(hass, "read me a bedtime story"))
    assert "sentient_recipe" in _names(await _turn(hass, "what can I cook for tea"))
    assert "sentient_party" in _names(await _turn(hass, "start a party"))


def test_every_specialist_has_a_topic_that_brings_it_in() -> None:
    reachable = set().union(*(tools for _words, tools in TOPICS.values()))
    assert not SPECIALISTS - reachable
    assert not SPECIALISTS & ALWAYS and not SPECIALISTS & COMMAND_TOOLS


def test_a_game_in_play_keeps_its_tools_whatever_is_said() -> None:
    available = set(ALWAYS) | {"sentient_look", "sentient_party"}
    tools = Focus().tools_for("turn the lantern on", "c1", available=available)  # sounds like a device command
    assert {"sentient_game", "sentient_game_set", "sentient_game_log"} <= tools
    idle = Focus().tools_for("turn the lantern on", "c1", available=available - {"sentient_game_set", "sentient_game_log"})
    assert "sentient_game" not in idle


def test_a_bare_yes_with_nothing_before_it_still_gets_everything() -> None:
    available = set(ALWAYS) | {"sentient_adopt_routine", "sentient_party"}
    assert Focus().tools_for("yes", "new", available=available) is None
    assert Focus().tools_for("yes please do", "new", available=available) is None


async def test_the_prompt_never_explains_a_tool_the_turn_was_not_given(hass: HomeAssistant) -> None:
    from tests.test_focus_threads import _all_sentient_tools

    await _house(hass)
    real = _all_sentient_tools()
    for asked in (None, "turn off the kitchen light", "tell me a joke", "is the back door locked",
                  "set the heating to 20", "what's on the calendar tomorrow", "who was at the door earlier",
                  "what do you reckon to pineapple on pizza"):
        api = await _turn(hass, asked)
        named = set(re.findall(r"\bsentient_[a-z_]+", api.api_prompt)) & real
        assert named <= _names(api), (asked, named - _names(api))


async def test_a_command_still_gets_the_rules_that_always_apply(hass: HomeAssistant) -> None:
    await _house(hass, house_rules="Never switch the fish tank off.")
    prompt = (await _turn(hass, "turn off the kitchen light")).api_prompt
    assert "Never switch the fish tank off." in prompt
    assert "Never use the words" in prompt  # the banned words stay, though sentient_remember isn't offered
    assert "sentient_remember" not in prompt or "sentient_remember" in COMMAND_TOOLS
    assert "You have no body" in prompt and "GetLiveContext takes no arguments" in prompt
    assert "sentient_calendar" not in prompt and "sentient_announce" not in prompt and "sentient_watch" not in prompt


async def test_a_zone_reminder_asked_on_a_speaker_is_still_explained(hass: HomeAssistant) -> None:
    """On a satellite there's no signed-in user, so the zone tool isn't there: the voice must still say to sign in."""
    await _house(hass)
    prompt = (await _turn(hass, "notify me when Emma gets home")).api_prompt
    assert "sentient_zone_reminder" in prompt and "sign in" in prompt
    assert "sentient_zone_reminder" not in (await _turn(hass, "tell me a joke")).api_prompt


async def test_each_turn_measures_its_tool_descriptions(hass: HomeAssistant) -> None:
    await _house(hass)
    meta: dict = {}
    token = TURN.set(meta)
    try:
        api = await _turn(hass, "turn off the kitchen light")
    finally:
        TURN.reset(token)
    assert meta["tools"] == len(api.tools) and meta["tool_chars"] == tool_chars(api.tools) > 1000
    quality = ConversationQuality()
    for n in range(12):
        quality.record(text=f"turn off light {n}", reply="Done.", carried=False, asked_back=False, error=False,
                       ms=900, prompt_chars=5000, tool_chars=8000, tools=9)
    speed = quality.summary()["speed"]
    assert speed["tool_chars"] == 8000 and speed["tools"] == 9 and speed["prompt_chars"] == 5000


async def test_the_preview_shows_what_given_words_would_get(hass: HomeAssistant, hass_ws_client) -> None:
    await _house(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/voice/prompt"})
    every = (await ws.receive_json())["result"]
    await ws.send_json({"id": 2, "type": "sentient/voice/prompt", "text": "turn off the kitchen light"})
    command = (await ws.receive_json())["result"]
    assert set(command["tool_names"]) <= COMMAND_TOOLS and command["tools"] == len(command["tool_names"])
    assert 0 < command["tool_chars"] < every["tool_chars"] / 3
    assert command["chars"] < every["chars"]
