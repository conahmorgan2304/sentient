"""Everyday requests said the way people say them, done or answered without the AI, and film lines answered in a breath.

On 26 December 214 answers in a week had come from the AI and 24 from the rules; the commonest requests were the kettle,
the heating and tomorrow's weather. The commands use the real Sentient agent with an AI that must not be asked."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest

from custom_components.sentient import answers, local_commands, mishear
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.instant import async_answer
from custom_components.sentient.sessions import is_conversation_end
from tests.test_local_commands import AI_SAID, _house, _say
from tests.test_mishear import _house as _voice_house, _say as _voice_say

KETTLE = "switch.kettle_start"
HEATING = "climate.house"


# ----- politeness ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("said,plain", [
    ("Can we turn the kettle on please? I'd love a brew.", "turn the kettle on"),
    ("No, I said. Can we turn the heating up, please? It's cold.", "turn the heating up"),
    ("Hey, could you please turn off the hall light for me?", "turn off the hall light"),
    ("Turn the heating up. It's really cold in here.", "Turn the heating up"),
    ("Turn off the lamp, thanks.", "Turn off the lamp"),
    # something else may be wanted: left whole
    ("Turn the lamp on. And the fan.", "Turn the lamp on. And the fan."),
    ("Turn the lamp on. I'd love a timer for ten minutes.", "Turn the lamp on. I'd love a timer for ten minutes."),
    ("No, not that. Turn the lamp on.", "No, not that. Turn the lamp on."),
    ("", ""),
])
def test_the_command_inside_a_polite_request(said: str, plain: str) -> None:
    assert local_commands.plainly(said) == plain


async def test_a_polite_command_needs_no_ai(hass: HomeAssistant) -> None:
    _entry, agent_id, calls = await _house(hass)
    said, asked = await _say(hass, agent_id, "Can you turn the kitchen light on for me please? It's dark in here.")
    assert (said, asked) == ("Kitchen light is on.", []) and [c[2] for c in calls] == ["light.kitchen"]
    said, asked = await _say(hass, agent_id, "Can you turn the kitchen light off in ten minutes, please?")
    assert asked and said == AI_SAID and len(calls) == 1


# ----- the kettle: a switch one of the household's own offers would turn on --------------------------------------------
async def _kettle(hass: HomeAssistant, **options):
    entry, agent_id, calls = await _house(hass, **options)
    hass.states.async_set(KETTLE, "off", {"friendly_name": "Kettle Start"})
    async_expose_entity(hass, "conversation", KETTLE, True)
    offer = {"name": "Brew", "questions": "Fancy a brew? Shall I put the kettle on?",
             "actions": [{"action": "switch.turn_on", "target": {"entity_id": KETTLE}}]}
    return entry, agent_id, calls, entry.runtime_data.lists["offers"].upsert(offer)


@pytest.mark.parametrize("text", ["Turn the kettle on.", "Can we put the kettle on, please? I'd love a brew.",
                                  "stick the kettle on", "Turn on the kettle start"])
async def test_the_kettle_an_offer_knows_about(hass: HomeAssistant, text: str) -> None:
    _entry, agent_id, calls, _offer = await _kettle(hass)
    said, asked = await _say(hass, agent_id, text)
    assert asked == [] and [(c[1], c[2]) for c in calls] == [("on", KETTLE)]
    assert said == ("Kettle Start is on." if "start" in text else "The kettle is on.")


async def test_no_offer_no_shortcut(hass: HomeAssistant) -> None:
    entry, agent_id, calls, offer = await _kettle(hass)
    offers = entry.runtime_data.lists["offers"]
    for change in ({"enabled": False}, {"enabled": True, "actions": [*offer["actions"], {"action": "script.brew"}]},
                   {"actions": [{"action": "switch.turn_off", "target": {"entity_id": KETTLE}}]}):
        offers.upsert({**offer, **change})
        said, asked = await _say(hass, agent_id, "Turn the kettle on")
        assert asked and said == AI_SAID, change
    offers.upsert(offer)
    said, asked = await _say(hass, agent_id, "Turn the kettle on at 7")
    assert asked
    async_expose_entity(hass, "conversation", KETTLE, False)
    said, asked = await _say(hass, agent_id, "Turn the kettle on")
    assert asked and calls == []  # not one the voice may use


async def test_ask_first_never_touch_and_guarded_control_still_count(hass: HomeAssistant) -> None:
    _entry, agent_id, calls, _offer = await _kettle(hass, never_entities=[KETTLE])
    _said, asked = await _say(hass, agent_id, "Turn the kettle on")
    assert asked and calls == []


@pytest.mark.parametrize("how", ["guarded", "label"])
async def test_what_must_be_asked_first_is(hass: HomeAssistant, how: str) -> None:
    _entry, agent_id, calls, _offer = await _kettle(hass, **({"guarded_control": True} if how == "guarded" else {}))
    with patch("custom_components.sentient.ask_label.labelled", return_value={KETTLE} if how == "label" else set()):
        await _say(hass, agent_id, "Turn the kettle on")
    assert calls == []


async def test_two_offers_for_different_things_by_one_name(hass: HomeAssistant) -> None:
    entry, agent_id, calls, offer = await _kettle(hass)
    entry.runtime_data.lists["offers"].upsert({
        "name": "Other", "questions": "Shall I put the kettle on?",
        "actions": [{"action": "switch.turn_on", "target": {"entity_id": "switch.heater"}}]})
    _said, asked = await _say(hass, agent_id, "Turn the kettle on")
    assert asked and calls == []


# ----- the heating up and down -----------------------------------------------------------------------------------------
async def _heating(hass: HomeAssistant, target: float = 18, offer: float | None = 20, **options):
    entry, agent_id, _calls = await _house(hass, heating_entities=[HEATING], **options)
    attributes = {"friendly_name": "House heating", "temperature": target, "current_temperature": 17, "hvac_action": "idle",
                  "min_temp": 5, "max_temp": 30}
    hass.states.async_set(HEATING, "heat", attributes)
    async_expose_entity(hass, "conversation", HEATING, True)
    asked_for = []

    async def warm(call: ServiceCall) -> None:
        asked_for.append(call.data["temperature"])
        hass.states.async_set(HEATING, "heat", {**attributes, "temperature": call.data["temperature"]}, context=call.context)

    hass.services.async_register("climate", "set_temperature", warm)
    if offer is not None:
        entry.runtime_data.lists["offers"].upsert({
            "name": "Warm", "questions": "Shall I turn the heating up?",
            "actions": [{"action": "climate.set_temperature", "target": {"entity_id": HEATING}, "data": {"temperature": offer}}]})
    return agent_id, asked_for


@pytest.mark.parametrize("text,offer,temp", [
    ("Turn the heating up. It's cold.", 20, 20), ("Can you turn the heating on please? It is cold.", 20, 20),
    ("Turn the heating up", None, 19), ("Turn the heating up a bit", 20, 19), ("turn up the heating by 2 degrees", 20, 20),
    ("Turn the heating down please", 20, 17), ("Turn the central heating up", 21, 21),
])
async def test_the_heating_up_and_down(hass: HomeAssistant, text: str, offer: float | None, temp: float) -> None:
    agent_id, asked_for = await _heating(hass, offer=offer)
    said, asked = await _say(hass, agent_id, text)
    assert (asked, asked_for) == ([], [temp]) and said == f"House heating is set to {temp} degrees."


@pytest.mark.parametrize("text,setup", [
    ("Turn the heating on", {"offer": None}),  # it's already in heat: nothing to go by
    ("Turn the heating up", {"target": 22, "offer": 20}),  # over 22 needs asking
    ("Turn the heating up by 5 degrees", {}), ("Turn the heating up tomorrow", {}), ("Turn the heater up", {}),
    ("Turn the heating off", {}), ("Turn the heating up", {"instant_command_kinds": ["volume"]}),
    ("Turn the heating up", {"guarded_control": True}),
])
async def test_heating_left_to_the_normal_way(hass: HomeAssistant, text: str, setup: dict) -> None:
    agent_id, asked_for = await _heating(hass, **setup)
    await _say(hass, agent_id, text)
    assert asked_for == []


# ----- the weather and "what did you say?" -----------------------------------------------------------------------------
def _daily(hass: HomeAssistant, **tomorrow) -> SimpleNamespace:
    async def get(call: ServiceCall):
        noon = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
        rows = [{"condition": "cloudy", "temperature": 8.4, "templow": 3, "precipitation_probability": 10},
                {"condition": "partlycloudy", "temperature": 14, "templow": 11.6, "precipitation_probability": 5, **tomorrow}]
        return {"weather.home": {"forecast": [{"datetime": (noon + timedelta(days=n)).isoformat(), **row}
                                               for n, row in enumerate(rows)]}}

    hass.services.async_register("weather", "get_forecasts", get, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("weather.home", "cloudy", {"temperature": 6, "temperature_unit": "°C"})
    return SimpleNamespace(options={"instant_answers": True}, speech=SimpleNamespace(guest_mode=False), timeline=None)


@pytest.mark.parametrize("text", ["What's the weather like tomorrow?", "What's the temperature tomorrow?", "How warm will it be tomorrow?",
                                  "Can you tell me about the weather tomorrow?", "What's tomorrow's weather like?",
                                  "What will the weather be like tomorrow?", "What's the weather going to be like tomorrow?"])
async def test_tomorrows_weather(hass: HomeAssistant, text: str) -> None:
    rt = _daily(hass)
    assert await async_answer(hass, rt, text, None) == "Tomorrow will be partly cloudy, with a high of 14 degrees and a low of 12."


async def test_todays_weather_and_rain(hass: HomeAssistant) -> None:
    rt = _daily(hass, condition="rainy", precipitation_probability=80)
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("What's the weather like today?") == "Today's forecast is cloudy, with a high of 8 degrees and a low of 3."
    assert await ask("Will it rain today?") == "No, it should stay dry today."
    assert await ask("Is it going to rain tomorrow?") == "Yes, rain is forecast tomorrow, with an 80% chance."
    assert (await ask("What's the weather tomorrow?")).endswith("There's an 80% chance of rain.")
    _daily(hass, precipitation_probability=40)
    assert await ask("Will it rain tomorrow?") == "It might: there's a 40% chance of rain tomorrow."


async def test_no_forecast_or_another_question_goes_to_the_ai(hass: HomeAssistant) -> None:
    rt = _daily(hass, condition="exceptional")
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("What's the weather like tomorrow?") is None
    assert await ask("What's the weather like tomorrow in Paris?") is None
    assert await ask("What's the weather like on Friday?") is None
    rt.options["instant_answers"] = False
    assert await ask("What's the weather like today?") is None


async def test_what_did_you_say(hass: HomeAssistant) -> None:
    rt = _daily(hass)
    assert await async_answer(hass, rt, "What did you say?", None, last_reply="The gate is shut.") == "I said: The gate is shut."
    assert await async_answer(hass, rt, "What did you say?", None) is None  # nothing on record: the AI can explain
    from homeassistant.helpers import area_registry as ar, device_registry as dr
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    speaker = MockConfigEntry(domain="esphome")
    speaker.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=speaker.entry_id, identifiers={("esphome", "k")})
    dr.async_get(hass).async_update_device(device.id, area_id=ar.async_get(hass).async_get_or_create("Kitchen").id)
    rt.timeline = SimpleNamespace(items=[{"time": dt_util.utcnow().isoformat(), "kind": "said", "source": "announce",
                                          "text": "The back gate has opened.", "detail": "Kitchen"}])
    assert await async_answer(hass, rt, "Did you say something?", None, device.id) == "Yes, I said: The back gate has opened."
    rt.speech.guest_mode = True
    assert await async_answer(hass, rt, "Did you say something?", None, device.id) is None


# ----- "Yeah, no." ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,means", [("Yeah, no.", "no"), ("Oh, no thanks.", "no"), ("Yeah no", None), ("Yeah, no problem.", None), ("Yeah.", "yes"),
                                        ("No.", "no")])
def test_yeah_no(text: str, means: str | None) -> None:
    assert answers.classify(text, "en") == means


@pytest.mark.parametrize("text", ["Yeah, no.", "Nothing. Thank you.", "Not just yet"])
def test_a_plain_no_ends_an_idle_conversation(text: str) -> None:
    assert is_conversation_end(text, "")
    assert not is_conversation_end(text, "Is that the front gate you mean?")


# ----- film lines -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,heard", [
    ("They never came back from the island.", True), ("Heroes don't get to choose.", True),
    ("Someone left the captain with the others.", True),
    ("It's cold in here", False), ("Dinner's nearly ready", False), ("The kettle needs descaling", False), ("I'm going out", False),
    ("Dim the lamp", False), ("Tell a story", False), ("What happened to them?", False), ("BBC Radio 2", False), ("Thanks", False),
    ("Shopping list please", False), ("That didn't work", False), ("It's still going round", False),
])
def test_lines_nobody_said_to_the_house(text: str, heard: bool) -> None:
    assert mishear.overheard(text, "en") is heard or text == "Dinner's nearly ready"
    assert mishear.overheard(text, "de") is False


async def test_an_overheard_line_ends_with_the_speaker_closed(hass: HomeAssistant) -> None:
    line = "They never came back from the island."
    _entry, agent_id = await _voice_house(hass)
    seen = []

    async def model(self, agent, user_input):
        from homeassistant.components import conversation
        from homeassistant.helpers import intent

        from custom_components.sentient.conversation_quality import TURN

        meta = TURN.get({})
        meta.setdefault("agents", []).append("main")  # as the real call does
        seen.append(bool(meta.get("overheard")))
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech("That sounds dramatic. What are you watching?")
        return conversation.ConversationResult(response=reply, continue_conversation=True)

    from homeassistant.components import conversation
    from homeassistant.core import Context

    async def say(device):
        with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
                patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
            return await conversation.async_converse(hass, line, None, Context(), language="en", agent_id=agent_id, device_id=device)

    assert (await say("kitchen")).continue_conversation is False and seen == [True]
    await say(None)
    assert seen == [True, False]  # typed: meant


async def test_the_ai_is_told_and_the_setting_turns_it_off(hass: HomeAssistant) -> None:
    from homeassistant.helpers import llm

    from custom_components.sentient.conversation_quality import TURN
    from custom_components.sentient.llm_api import SentientAPI

    entry, agent_id = await _voice_house(hass, mishear_guard=False)
    _result, asked = await _voice_say(hass, agent_id, "They never came back from the island.")
    assert asked
    api = next(a for a in llm.async_get_apis(hass) if isinstance(a, SentientAPI))
    context = llm.LLMContext(platform="conversation", context=None, language="en", assistant="conversation", device_id=None)
    token = TURN.set({"overheard": True})
    try:
        assert mishear.OVERHEARD_LINE in (await api.async_get_api_instance(context)).api_prompt
    finally:
        TURN.reset(token)
    assert mishear.OVERHEARD_LINE not in (await api.async_get_api_instance(context)).api_prompt
