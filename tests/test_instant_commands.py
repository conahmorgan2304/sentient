"""1.76: more plain commands done on the spot with no AI call: a brightness, a heating temperature, several devices.

Each goes through the same checks as guarded control (exposed, never-touch, permission, "ask first") and is confirmed
by the device's own report. Anything less plain still goes to the AI. These use the real Sentient agent with an AI that
must not be asked.
"""

from unittest.mock import AsyncMock, patch

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry, entity_registry, intent
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import local_commands
from custom_components.sentient.conversation import BackedUpAgent
from tests.test_phase3 import _setup

AI_SAID = "The AI handled it."
DIMMABLE = {"supported_color_modes": ["brightness"], "color_mode": "brightness"}


async def _house(hass: HomeAssistant, *, honest_lamp=True, **options):
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen light", **DIMMABLE})
    hass.states.async_set("light.landing", "on", {"friendly_name": "Landing light", **DIMMABLE, "brightness": 255})
    hass.states.async_set("light.plain", "off", {"friendly_name": "Porch light", "supported_color_modes": ["onoff"]})
    hass.states.async_set("fan.desk", "on", {"friendly_name": "Desk fan"})
    hass.states.async_set("switch.heater", "off", {"friendly_name": "Living room heater"})
    hass.states.async_set("climate.heating", "heat", {"friendly_name": "Heating", "temperature": 19,
                                                      "current_temperature": 18.5, "min_temp": 7, "max_temp": 35})
    calls = []

    async def light_on(call):
        calls.append(("light", "turn_on", dict(call.data)))
        for entity_id in [call.data["entity_id"]] if isinstance(call.data["entity_id"], str) else call.data["entity_id"]:
            old = hass.states.get(entity_id)
            attrs = dict(old.attributes)
            if "brightness_pct" in call.data:  # a lamp that ignores it comes back on at full
                attrs["brightness"] = (round(call.data["brightness_pct"] * 2.55)
                                       if honest_lamp or entity_id != "light.kitchen" else 255)
            hass.states.async_set(entity_id, "on", attrs, context=call.context)

    def power(domain, value):
        async def _handle(call):
            calls.append((domain, f"turn_{value}", dict(call.data)))
            for entity_id in [call.data["entity_id"]] if isinstance(call.data["entity_id"], str) else call.data["entity_id"]:
                old = hass.states.get(entity_id)
                hass.states.async_set(entity_id, value, dict(old.attributes), context=call.context)
        return _handle

    async def set_temperature(call):
        calls.append(("climate", "set_temperature", dict(call.data)))
        old = hass.states.get(call.data["entity_id"])
        hass.states.async_set(call.data["entity_id"], old.state, {**old.attributes, "temperature": call.data["temperature"]},
                              context=call.context)

    provider = MockConfigEntry(domain="openai_conversation", options={"llm_hass_api": ["assist"]})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create("conversation", provider.domain, "test", config_entry=provider).entity_id
    entry = await _setup(hass, voice_agent=provider_id, conversation_sessions=True, **options)
    hass.services.async_register("light", "turn_on", light_on)
    hass.services.async_register("light", "turn_off", power("light", "off"))
    for domain in ("switch", "fan"):
        for value in ("on", "off"):
            hass.services.async_register(domain, f"turn_{value}", power(domain, value))
    hass.services.async_register("climate", "set_temperature", set_temperature)
    hass.services.async_register("climate", "turn_off", power("climate", "off"))
    for entity_id in ("light.kitchen", "light.landing", "light.plain", "fan.desk", "switch.heater", "climate.heating"):
        async_expose_entity(hass, "conversation", entity_id, True)
    agent_id = registry.async_get_entity_id("conversation", entry.domain, f"{entry.entry_id}_voice")
    return entry, agent_id, calls


async def _say(hass: HomeAssistant, agent_id: str, text: str, *, context=None):
    asked = []

    async def model(self, agent, user_input):
        asked.append(user_input.text)
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech(AI_SAID)
        return conversation.ConversationResult(response=reply)

    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
            patch("custom_components.sentient.verify.WINDOW", 0.2), \
            patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
        result = await conversation.async_converse(hass, text, None, context or Context(), language="en",
                                                   agent_id=agent_id, device_id="kitchen")
    return result.response.speech["plain"]["speech"], asked


async def test_a_brightness_is_set_without_the_ai(hass: HomeAssistant):
    entry, agent_id, calls = await _house(hass)
    said, asked = await _say(hass, agent_id, "Set the kitchen light to 40%")
    assert asked == [] and said == "Kitchen light is at 40%."
    assert calls == [("light", "turn_on", {"entity_id": "light.kitchen", "brightness_pct": 40})]
    said, asked = await _say(hass, agent_id, "dim the landing light to 20 percent")
    assert (said, asked) == ("Landing light is at 20%.", [])
    line = next(i for i in entry.runtime_data.timeline.items if i.get("kind") == "voice")
    assert line.get("evidence") == "verified"


async def test_a_light_that_doesnt_change_is_reported_honestly(hass: HomeAssistant):
    _entry, agent_id, _calls = await _house(hass, honest_lamp=False)
    said, asked = await _say(hass, agent_id, "set the kitchen light to 40%")
    assert asked == []
    assert said == "I asked the Kitchen light for 40%, but it hasn't changed yet."


async def test_a_heating_temperature_is_set_without_the_ai(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)
    said, asked = await _say(hass, agent_id, "set the heating to 20")
    assert (said, asked) == ("Heating is set to 20 degrees.", [])
    assert calls == [("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 20.0})]
    said, asked = await _say(hass, agent_id, "turn the heating down to 18.5 degrees")
    assert (said, asked) == ("Heating is set to 18.5 degrees.", [])


async def test_a_big_rise_or_an_odd_number_still_goes_the_normal_way(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)
    for text in ("set the heating to 25", "set the heating to 23", "set the heating to 2", "set the heating to 20 tomorrow"):
        said, asked = await _say(hass, agent_id, text)
        assert asked == [text] and said == AI_SAID, text
    hass.states.async_set("climate.heating", "off", {"friendly_name": "Heating", "temperature": 19})
    said, asked = await _say(hass, agent_id, "set the heating to 20")
    assert asked == ["set the heating to 20"]  # a thermostat that's off isn't turned on by a number
    assert calls == []


async def test_several_named_devices_at_once(hass: HomeAssistant):
    entry, agent_id, calls = await _house(hass)
    said, asked = await _say(hass, agent_id, "turn off the landing light and the desk fan")
    assert asked == [] and said == "Landing light and Desk fan are off."
    assert [(d, s, c["entity_id"]) for d, s, c in calls] == [("light", "turn_off", "light.landing"),
                                                          ("fan", "turn_off", "fan.desk")]
    said, asked = await _say(hass, agent_id, "turn on the kitchen light, the landing light and the desk fan")
    assert (said, asked) == ("Kitchen light, Landing light and Desk fan are on.", [])


async def test_several_falls_back_when_any_part_is_unclear(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)
    area_registry.async_get(hass).async_create("Kitchen and dining")
    for text in ("turn off the landing light and the attic light",  # no attic light
                 "turn on the landing light and the living room heater",  # a switch turned on asks first
                 "turn off the kitchen and dining",  # a room
                 "turn off the landing light and the landing light"):
        said, asked = await _say(hass, agent_id, text)
        assert asked == [text] and said == AI_SAID, text
    assert calls == []


async def test_what_the_lane_still_leaves_to_the_ai(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)
    for text in ("set the porch light to 40%",  # can't dim
                 "make the kitchen light blue",  # colours stay with the AI
                 "set the kitchen light to 40% in five minutes"):
        said, asked = await _say(hass, agent_id, text)
        assert asked == [text], text
    assert calls == []


async def test_the_setting_chooses_what_else_is_instant(hass: HomeAssistant):
    entry, agent_id, calls = await _house(hass, instant_command_kinds=["several"])
    for text in ("set the kitchen light to 40%", "set the heating to 20"):
        said, asked = await _say(hass, agent_id, text)
        assert asked == [text], text
    said, asked = await _say(hass, agent_id, "turn off the landing light and the desk fan")
    assert asked == []
    said, asked = await _say(hass, agent_id, "turn on the kitchen light")  # plain on/off for one is always instant
    assert asked == []
    assert local_commands.jobs(hass, "set the heating to 20", {"instant_command_kinds": []}) is None


async def test_ask_first_label_and_permissions_still_apply(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)
    with patch("custom_components.sentient.control.Control.needs_confirmation", return_value=True):
        said, asked = await _say(hass, agent_id, "set the kitchen light to 40%")
    assert asked == ["set the kitchen light to 40%"] and calls == []


async def test_heating_that_reports_late_gets_one_reply(hass: HomeAssistant):
    """29 Dec: said "it hasn't changed yet", then announced a few seconds later that it had."""
    entry, agent_id, _calls = await _house(hass)
    follow = entry.runtime_data.followthrough
    old = hass.states.get("climate.heating")

    async def ignored_for_now(call):
        pass

    hass.services.async_register("climate", "set_temperature", ignored_for_now)
    voice = Context()
    hass.states.async_set("assist_satellite.kitchen", "listening", context=voice)
    hass.states.async_set("assist_satellite.kitchen", "processing", context=voice)
    said, asked = await _say(hass, agent_id, "set the heating to 20", context=voice)
    assert (said, asked) == ("I've asked the heating for 20 degrees. I'll tell you if it doesn't change.", [])
    with patch.object(type(follow), "_async_caught_up", autospec=True) as caught_up:
        hass.states.async_set("climate.heating", old.state, {**old.attributes, "temperature": 20})
        await hass.async_block_till_done()
    assert not caught_up.called
    line = next(i for i in entry.runtime_data.timeline.items if i.get("kind") == "voice")
    assert line.get("evidence") == "attempted"


async def test_heating_that_reports_late_without_matching_voice_context(hass: HomeAssistant):
    """Do not promise a follow-up based on an unrelated listening satellite."""
    entry, agent_id, _calls = await _house(hass)
    follow = entry.runtime_data.followthrough
    async def ignored_for_now(call):
        pass

    hass.services.async_register("climate", "set_temperature", ignored_for_now)
    hass.states.async_set("assist_satellite.kitchen", "listening", context=Context())
    hass.states.async_set("assist_satellite.kitchen", "processing", context=Context())
    said, asked = await _say(hass, agent_id, "set the heating to 20")
    assert (said, asked) == ("I asked the heating for 20 degrees, but it hasn't changed yet.", [])
    assert not follow.watching("climate.heating")
