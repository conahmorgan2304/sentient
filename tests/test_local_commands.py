"""Simple commands done on the spot: "turn off the kitchen light" needs no AI call.

On 18 Dec the voice's median answer took 1.7 s and only 3% of answers were instant, because even a plain on/off for
one named device went to the AI. These tests use the real Sentient agent with an AI that must not be asked.
"""

from unittest.mock import AsyncMock, patch

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry, intent
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import local_commands
from custom_components.sentient.conversation import BackedUpAgent
from tests.test_phase3 import _setup

AI_SAID = "The AI handled it."


async def _house(hass: HomeAssistant, *, responds=True, **options):
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    devices = {"light.kitchen": ("off", "Kitchen light"), "switch.heater": ("off", "Living room heater"),
               "fan.desk": ("on", "Desk fan"), "light.landing": ("on", "Landing light")}
    for entity_id, (state, name) in devices.items():
        hass.states.async_set(entity_id, state, {"friendly_name": name})
    calls = []

    def handler(domain, power):
        async def _handle(call):
            calls.append((domain, power, call.data["entity_id"], call.context))
            if responds:
                for entity_id in [call.data["entity_id"]] if isinstance(call.data["entity_id"], str) else call.data["entity_id"]:
                    old = hass.states.get(entity_id)
                    hass.states.async_set(entity_id, power, dict(old.attributes), context=call.context)
        return _handle

    provider = MockConfigEntry(domain="openai_conversation", options={"llm_hass_api": ["assist"]})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create("conversation", provider.domain, "test", config_entry=provider).entity_id
    entry = await _setup(hass, voice_agent=provider_id, conversation_sessions=True, **options)
    for domain in ("light", "switch", "fan"):  # after set-up: Sentient's own switches load the real switch services
        for power in ("on", "off"):
            hass.services.async_register(domain, f"turn_{power}", handler(domain, power))
    for entity_id in devices:
        async_expose_entity(hass, "conversation", entity_id, True)
    agent_id = registry.async_get_entity_id("conversation", entry.domain, f"{entry.entry_id}_voice")
    return entry, agent_id, calls


async def _say(hass: HomeAssistant, agent_id: str, text: str):
    asked = []

    async def model(self, agent, user_input):
        asked.append(user_input.text)
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech(AI_SAID)
        return conversation.ConversationResult(response=reply)

    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
            patch("custom_components.sentient.verify.WINDOW", 0.2), \
            patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
        result = await conversation.async_converse(hass, text, None, Context(), language="en",
                                                   agent_id=agent_id, device_id="kitchen")
    return result.response.speech["plain"]["speech"], asked


async def test_a_plain_command_is_done_without_the_ai(hass: HomeAssistant):
    entry, agent_id, calls = await _house(hass)
    said, asked = await _say(hass, agent_id, "Turn on the kitchen light")
    assert asked == []  # no AI call
    assert said == "Kitchen light is on."
    assert [(d, p, e) for d, p, e, _ in calls] == [("light", "on", "light.kitchen")]
    assert calls[0][3].parent_id is None  # the person's own context, like the AI's call would carry
    assert hass.states.get("light.kitchen").state == "on"
    line = next(i for i in entry.runtime_data.timeline.items if i.get("kind") == "voice")
    assert line["text"] == "Kitchen light is on." and line.get("evidence") == "verified"


async def test_fans_and_switching_a_switch_off_are_local_too(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)
    said, asked = await _say(hass, agent_id, "switch the desk fan off")
    assert (said, asked) == ("Desk fan is off.", [])
    hass.states.async_set("switch.heater", "on", {"friendly_name": "Living room heater"})
    said, asked = await _say(hass, agent_id, "turn off the living room heater")
    assert (said, asked) == ("Living room heater is off.", [])
    assert [e for _, _, e, _ in calls] == ["fan.desk", "switch.heater"]


async def test_already_in_that_state_says_so(hass: HomeAssistant):
    _entry, agent_id, _calls = await _house(hass)
    said, asked = await _say(hass, agent_id, "turn on the landing light")
    assert (said, asked) == ("Landing light was already on.", [])


async def test_a_device_that_doesnt_report_back_is_not_called_done(hass: HomeAssistant):
    entry, agent_id, calls = await _house(hass, responds=False)
    told = []
    with patch.object(type(entry.runtime_data.followthrough), "told", autospec=True,
                      side_effect=lambda self, eid, context_id, want: told.append(eid)):
        said, asked = await _say(hass, agent_id, "Turn on the kitchen light")
    assert asked == [] and len(calls) == 1  # sent once, never handed to the AI as well
    assert said == "I asked the kitchen light to turn on, but it hasn't confirmed it yet."
    assert told == ["light.kitchen"]  # follow-through says "caught up" later instead of a second warning


async def test_anything_less_plain_goes_to_the_ai(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)
    for text in ("turn on the living room heater",  # a switch being turned on always needs the normal route
                 "turn on the kitchen light in five minutes", "turn the kitchen light on and the fan off",
                 "turn on all the lights", "turn on the kitchen light to 50%", "turn on the porch light"):
        said, asked = await _say(hass, agent_id, text)
        assert asked == [text] and said == AI_SAID, text
    assert calls == []


async def test_never_touch_ask_first_and_not_exposed_go_to_the_ai(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass, never_entities=["light.kitchen"])
    said, asked = await _say(hass, agent_id, "turn on the kitchen light")
    assert asked and said == AI_SAID
    async_expose_entity(hass, "conversation", "fan.desk", False)
    said, asked = await _say(hass, agent_id, "turn off the desk fan")
    assert asked and said == AI_SAID
    assert calls == []


async def test_the_switch_and_voice_undo_leave_it_to_the_ai(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass, local_commands=False)
    said, asked = await _say(hass, agent_id, "turn on the kitchen light")
    assert asked and said == AI_SAID and calls == []


async def test_guarded_voice_undo_keeps_lights_on_the_guarded_route(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass, voice_undo=True, guarded_control=True)
    said, _asked = await _say(hass, agent_id, "turn on the kitchen light")
    assert said != "Kitchen light is on." and calls == []  # the lane left it alone
    said, asked = await _say(hass, agent_id, "turn off the desk fan")
    assert (said, asked) == ("Desk fan is off.", [])


async def test_without_guarded_control_a_light_is_local_and_can_be_put_back(hass: HomeAssistant):
    """Live: voice undo is on but guarded control is off, so undo is the AI's sentient_undo_last (the guard)."""
    entry, agent_id, calls = await _house(hass, voice_undo=True)
    said, asked = await _say(hass, agent_id, "turn on the kitchen light")
    assert (said, asked) == ("Kitchen light is on.", [])
    restored = await entry.runtime_data.conversations.guard.async_undo(["", "kitchen"])
    assert restored == ["Kitchen light"] and [p for _, p, _, _ in calls] == ["on", "off"]


async def test_request_needs_one_exact_name_and_never_a_room(hass: HomeAssistant):
    from homeassistant.helpers import area_registry

    assert await async_setup_component(hass, "homeassistant", {})
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen light"})
    hass.states.async_set("light.kitchen_2", "off", {"friendly_name": "Hall lamp"})
    hass.states.async_set("light.hall", "off", {"friendly_name": "Hall lamp"})
    hass.states.async_set("climate.heating", "heat", {"friendly_name": "Heating"})
    for entity_id in ("light.kitchen", "light.kitchen_2", "light.hall", "climate.heating"):
        async_expose_entity(hass, "conversation", entity_id, True)
    area_registry.async_get(hass).async_create("Office")
    assert local_commands.request(hass, "turn off the kitchen light") == ("light.kitchen", "off")
    assert local_commands.request(hass, "Turn the Kitchen Light on.") == ("light.kitchen", "on")
    assert local_commands.request(hass, "turn off the hall lamp") is None  # two devices share the name
    assert local_commands.request(hass, "turn off the office") is None  # a room
    assert local_commands.request(hass, "turn off the heating") is None  # not a light, fan or switch
    hass.states.async_set("light.kitchen", "unavailable", {"friendly_name": "Kitchen light"})
    assert local_commands.request(hass, "turn off the kitchen light") is None


async def test_house_heating_no_op_during_discussion(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass, heating_entities=["climate.central"])
    hass.states.async_set("climate.central", "heat_cool", {"friendly_name": "Central thermostat", "hvac_action": "idle"})
    hass.states.async_set("climate.room_heater", "off", {"friendly_name": "Room heater"})
    async_expose_entity(hass, "conversation", "climate.central", True)
    async_expose_entity(hass, "conversation", "climate.room_heater", True)
    climate_call = AsyncMock()
    hass.services.async_register("climate", "turn_on", climate_call)
    hass.services.async_register("climate", "set_hvac_mode", climate_call)
    said, asked = await _say(hass, agent_id, "Yes, please. Can you turn the house heating on as well?")
    assert said == "The house heating is already enabled."
    assert not asked and not calls
    climate_call.assert_not_awaited()
    assert hass.states.get("climate.central").attributes["hvac_action"] == "idle"
    assert hass.states.get("climate.room_heater").state == "off"


async def test_house_heating_no_op_requires_exact_request_and_one_enabled_exposed_target(hass: HomeAssistant):
    _entry, _, _calls = await _house(hass)
    target = "climate.central"
    options = {"heating_entities": [target]}
    request = "Turn on the house heating"
    hass.states.async_set(target, "heat")
    async_expose_entity(hass, "conversation", target, True)
    enabled = local_commands.enabled_house_heating
    assert enabled(hass, request, options) == target
    for text in ("Turn on the house heating at 9pm", "Turn off the house heating", "Don't turn on the house heating",
                 "Turn on the room heater", "Turn on the house heating and the hallway light",
                 "Can you turn the house heating on before I get back?", "Is the house heating on?"):
        assert enabled(hass, text, options) is None
    assert enabled(hass, request, {**options, "local_commands": False}) is None
    assert enabled(hass, request, {**options, "instant_command_kinds": ["brightness"]}) is None
    assert enabled(hass, request, {"heating_entities": [target, "climate.second"]}) is None
    assert enabled(hass, request, {}) is None
    for mode in ("off", "cool", "auto", "unavailable", "unknown"):
        hass.states.async_set(target, mode)
        assert enabled(hass, request, options) is None
    hass.states.async_set(target, "heat")
    async_expose_entity(hass, "conversation", target, False)
    assert enabled(hass, request, options) is None


async def test_named_power_sequence_dispatch_and_provider_counts(hass: HomeAssistant):
    """Count real Assist-boundary calls with a provider and services that only act in the fixture."""
    entry, agent_id, calls = await _house(hass)
    cases = {
        "turn on the kitchen light": (1, 0),
        "turn the desk fan off": (1, 0),
        "turn off the landing light and switch on the desk fan": (2, 0),
        "switch on the landing light, then turn off the kitchen light": (2, 0),
        "turn off the kitchen light and don't turn on the desk fan": (0, 0),
        "turn off the kitchen light and turn on the living room heater": (0, 0),
        "turn on the kitchen light and turn off the kitchen light": (0, 0),
        "turn on the kitchen light and turn off the missing fan": (0, 0),
        "What is a lunar eclipse?": (0, 1),
        "Which birds migrate in winter?": (0, 1),
    }
    measured = {}
    for text in cases:
        before = len(calls)
        _said, asked = await _say(hass, agent_id, text)
        measured[text] = (len(calls) - before, len(asked))
    print(f"Assist corpus ({len(cases)} requests): {sum(r[0] for r in measured.values())} HA service calls, "
          f"{sum(r[1] for r in measured.values())} provider calls; {measured}")
    assert measured == cases
    assert entry.runtime_data.options["conversation_sessions"]


async def test_power_sequence_stops_between_dispatches_if_access_changes(hass: HomeAssistant):
    _entry, agent_id, calls = await _house(hass)

    async def revoke(call):
        calls.append(call.data["entity_id"])
        old = hass.states.get("light.kitchen")
        hass.states.async_set(old.entity_id, "on", old.attributes, context=call.context)
        async_expose_entity(hass, "conversation", "fan.desk", False)

    hass.services.async_register("light", "turn_on", revoke)
    said, asked = await _say(hass, agent_id, "Turn on the kitchen light and turn off the desk fan")
    assert calls == ["light.kitchen"]
    assert asked == []
    assert "Kitchen light is on." in said
    assert "I stopped before sending the rest of the requests." in said


async def test_power_sequence_leaves_ambiguous_hidden_and_unapproved_targets_alone(hass: HomeAssistant):
    entry, agent_id, calls = await _house(hass)
    question = "Turn on the kitchen light and turn off the desk fan"
    with patch.object(entry.runtime_data.control, "needs_confirmation", return_value=True):
        said, asked = await _say(hass, agent_id, question)
    assert said == "I couldn't confirm the whole request." and not asked and not calls
    hass.states.async_set("fan.duplicate_desk", "unavailable", {"friendly_name": "Desk fan"})
    for text in (question, "Don't turn on the kitchen light and turn off the desk fan",
                 "Turn on the kitchen light or turn off the desk fan"):
        said, asked = await _say(hass, agent_id, text)
        assert said == "I couldn't confirm the whole request." and not asked and not calls
