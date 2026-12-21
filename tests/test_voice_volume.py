"""The speaker being spoken to: its volume, done on the spot (1.81).

20 Dec 13:57, live: "Volume 3" in the living room went to the AI, which set the speaker to 3%. Nobody could hear the next
few answers, and the speaker was restarted to find out why.
"""

from unittest.mock import AsyncMock, patch

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import device_registry, entity_registry
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import voice_volume
from custom_components.sentient.voice_volume import Ask, request
from tests.test_local_commands import AI_SAID, _house
from tests.test_local_commands import BackedUpAgent, intent

PLAYER, SATELLITE = "media_player.lounge_speaker", "assist_satellite.lounge_speaker"


@pytest.mark.parametrize(("text", "want"), [
    ("Volume 3.", Ask(30)), ("volume three", Ask(30)), ("Set the volume to 10", Ask(100)), ("volume to 50", Ask(50)),
    ("turn the volume down to 4 please", Ask(40)), ("Please set your volume at 35 percent", Ask(35)),
    ("volume 5%", Ask(5)), ("Can you turn the volume up?", Ask(step=10)), ("turn down the volume a bit", Ask(step=-5)),
    ("volume up", Ask(step=10)), ("a bit louder", Ask(step=5)), ("speak louder", Ask(step=10)), ("Quieter!", Ask(step=-10)),
    ("turn yourself down", Ask(step=-10)),
    # not this speaker's, not plain, or not a sensible level: the AI reads those
    ("volume 0", None), ("volume 300", None), ("set the kitchen speaker volume to 3", None), ("turn it up", None),
    ("turn the tv volume up", None), ("what's the volume", None), ("volume 3 in ten minutes", None), ("mute", None),
    ("turn the heating up to 3", None), ("", None),
])
def test_what_a_volume_command_asks_for(text, want):
    assert request(text) == want


async def _speaker(hass: HomeAssistant, level=0.65, responds=True, **options):
    entry, agent_id, _calls = await _house(hass, **options)
    owner = MockConfigEntry(domain="esphome")
    owner.add_to_hass(hass)
    device = device_registry.async_get(hass).async_get_or_create(config_entry_id=owner.entry_id, identifiers={("esphome", "l")})
    registry = entity_registry.async_get(hass)
    for entity_id in (PLAYER, SATELLITE):
        domain, name = entity_id.split(".")
        registry.async_get_or_create(domain, "esphome", name, suggested_object_id=name, device_id=device.id, config_entry=owner)
    hass.states.async_set(SATELLITE, "idle")
    hass.states.async_set(PLAYER, "idle", {"volume_level": level, "friendly_name": "Lounge speaker"})
    async_expose_entity(hass, "conversation", PLAYER, True)
    sent = []

    async def volume_set(call):
        sent.append(call.data["volume_level"])
        if responds:
            hass.states.async_set(PLAYER, "idle", {**hass.states.get(PLAYER).attributes, "volume_level": call.data["volume_level"]},
                                  context=call.context)

    hass.services.async_register("media_player", "volume_set", volume_set)
    return entry, agent_id, device.id, sent


async def _say(hass, agent_id, device_id, text):
    asked = []

    async def model(self, agent, user_input):
        asked.append(user_input.text)
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech(AI_SAID)
        return conversation.ConversationResult(response=reply)

    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
            patch.object(voice_volume, "SETTLE", 0.1), \
            patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
        result = await conversation.async_converse(hass, text, None, Context(), language="en", agent_id=agent_id,
                                                   device_id=device_id)
    return result.response.speech["plain"]["speech"], asked


async def test_volume_three_is_thirty_percent_without_the_ai(hass: HomeAssistant):
    entry, agent_id, device_id, sent = await _speaker(hass)
    assert await _say(hass, agent_id, device_id, "Volume 3.") == ("Volume is at 30%.", [])
    assert sent == [0.3]
    line = next(i for i in entry.runtime_data.timeline.items if i.get("kind") == "voice")
    assert line["text"] == "Volume is at 30%." and line["evidence"] == "verified"


async def test_steps_and_never_silent(hass: HomeAssistant):
    _entry, agent_id, device_id, sent = await _speaker(hass, level=0.12)
    assert (await _say(hass, agent_id, device_id, "turn the volume down"))[0] == "Volume is at 5%."
    assert (await _say(hass, agent_id, device_id, "quieter"))[0] == "Volume is at 5%."  # it can still be heard
    assert (await _say(hass, agent_id, device_id, "louder"))[0] == "Volume is at 15%."
    assert sent == [0.05, 0.05, 0.15]


async def test_a_speaker_that_doesnt_report_back_isnt_called_done(hass: HomeAssistant):
    _entry, agent_id, device_id, sent = await _speaker(hass, responds=False)
    said, asked = await _say(hass, agent_id, device_id, "volume 3")
    assert said == "I asked for volume 30%, but the speaker hasn't confirmed it yet." and asked == [] and sent == [0.3]


@pytest.mark.parametrize("why", ["off", "not this kind", "not exposed", "never touch", "tv on", "no speaker"])
async def test_what_still_goes_to_the_ai(hass: HomeAssistant, why):
    options = {"off": {"local_commands": False}, "not this kind": {"instant_command_kinds": ["brightness"]},
               "never touch": {"never_entities": [PLAYER]}}.get(why, {})
    _entry, agent_id, device_id, sent = await _speaker(hass, **options)
    if why == "not exposed":
        async_expose_entity(hass, "conversation", PLAYER, False)
    with patch.object(voice_volume, "playing_nearby", return_value=["media_player.tv"] if why == "tv on" else []):
        said, asked = await _say(hass, agent_id, "phone" if why == "no speaker" else device_id, "volume 3")
    assert said == AI_SAID and asked == ["volume 3"] and sent == []


async def test_the_ai_is_told_what_a_low_number_means(hass: HomeAssistant):
    from tests.test_phase1 import _prompt

    await _speaker(hass)
    assert '"volume 3" is 30 percent' in await _prompt(hass)


def test_every_new_line_is_in_the_house_language():
    from custom_components.sentient import ask_label, phrases, voice_volume

    assert phrases.load("pl") is not None
    for template in (*voice_volume.TEMPLATES, *ask_label.TEMPLATES):
        assert phrases.label(template, "pl") != template, template
