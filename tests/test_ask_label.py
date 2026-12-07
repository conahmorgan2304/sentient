"""Ask first, by label: a Home Assistant label makes Sentient ask before changing a device, and does nothing when off."""

from unittest.mock import Mock

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, label_registry as lr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient.ask_label import labelled
from custom_components.sentient.control import Control
from tests.test_phase1 import _prompt
from tests.test_trust import LAMP, _setup

ON = {"ask_first_by_label": True}


def _label(hass: HomeAssistant, entity_id: str, name: str = "Sentient: ask first") -> str:
    labels = lr.async_get(hass)
    label = labels.async_get_label_by_name(name) or labels.async_create(name)
    reg = er.async_get(hass)
    entry = reg.async_get(entity_id)
    if entry is None:
        st = hass.states.get(entity_id)
        hass.states.async_remove(entity_id)  # so the registry gives it this id
        entry = reg.async_get_or_create(entity_id.split(".")[0], "test", entity_id,
                                        suggested_object_id=entity_id.split(".")[1])
        if st is not None:
            hass.states.async_set(entity_id, st.state, st.attributes)
    assert entry.entity_id == entity_id
    reg.async_update_entity(entry.entity_id, labels={label.label_id})
    return label.label_id


async def test_off_by_default_the_label_means_nothing(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    _label(hass, "light.lamp")
    assert labelled(hass, entry.runtime_data.options) == set()
    assert entry.runtime_data.trust.level("light.lamp") == "do"
    on = async_mock_service(hass, "light", "turn_on")
    await entry.runtime_data.learner._async_do(entry.runtime_data.learner.get(LAMP.id))
    assert on  # just done, as before


async def test_a_labelled_device_is_asked_about_whatever_the_trust_level(hass: HomeAssistant) -> None:
    entry = await _setup(hass, **ON)
    _label(hass, "light.lamp")
    rt = entry.runtime_data
    assert rt.trust.level("light.lamp") == "ask"
    on = async_mock_service(hass, "light", "turn_on")
    asked = async_mock_service(hass, "assist_satellite", "start_conversation")
    await rt.learner._async_do(rt.learner.get(LAMP.id))
    assert asked[-1].data["start_message"] == "Shall I put the lamp on?" and not on  # nothing before a yes


async def test_unlabelled_devices_keep_their_trust_level(hass: HomeAssistant) -> None:
    entry = await _setup(hass, **ON)
    hass.states.async_set("light.other", "off", {"friendly_name": "Other"})
    _label(hass, "light.other")
    assert entry.runtime_data.trust.level("light.lamp") == "do"
    assert entry.runtime_data.trust.level("light.other") == "ask"


async def test_a_renamed_label_is_followed_and_the_old_name_is_not(hass: HomeAssistant) -> None:
    entry = await _setup(hass, **ON, ask_first_label="Careful")
    _label(hass, "light.lamp")  # the default name: not the one asked for
    assert entry.runtime_data.trust.level("light.lamp") == "do"
    _label(hass, "light.lamp", "Careful")
    assert entry.runtime_data.trust.level("light.lamp") == "ask"


def test_guarded_control_asks_for_a_labelled_device_even_to_switch_it_off(hass: HomeAssistant) -> None:
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})
    _label(hass, "light.lamp")
    off = [{"entity_id": "light.lamp", "action": "turn_off"}]
    assert Control(hass, ON, Mock()).needs_confirmation(off)
    assert not Control(hass, {}, Mock()).needs_confirmation(off)  # setting off: as before
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall"})
    assert not Control(hass, ON, Mock()).needs_confirmation([{"entity_id": "light.hall", "action": "turn_off"}])


async def test_the_voice_is_told_only_about_exposed_labelled_devices(hass: HomeAssistant) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    assert await async_setup_component(hass, "homeassistant", {})
    await _setup(hass, **ON)
    hass.states.async_set("light.other", "off", {"friendly_name": "Hidden lamp"})
    _label(hass, "light.lamp")
    _label(hass, "light.other")
    async_expose_entity(hass, "conversation", "light.lamp", True)
    async_expose_entity(hass, "conversation", "light.other", False)
    prompt = await _prompt(hass)
    assert "Ask first: before you change Lamp," in prompt and "Hidden lamp" not in prompt


async def test_no_prompt_line_when_off(hass: HomeAssistant) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    assert await async_setup_component(hass, "homeassistant", {})
    await _setup(hass)
    _label(hass, "light.lamp")
    async_expose_entity(hass, "conversation", "light.lamp", True)
    assert "before you change Lamp" not in await _prompt(hass)




async def test_ask_first_and_the_off_thermostat_rule_both_reach_the_voice(hass: HomeAssistant) -> None:
    """A labelled thermostat that's off: the voice gets the ask-first line and the temperature-only rule, unchanged."""
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    assert await async_setup_component(hass, "homeassistant", {})
    hass.states.async_set("climate.lounge", "off", {"friendly_name": "Lounge heater", "hvac_modes": ["off", "heat"]})
    await _setup(hass, **ON)
    _label(hass, "climate.lounge")
    async_expose_entity(hass, "conversation", "climate.lounge", True)
    prompt = await _prompt(hass)
    assert "Ask first: before you change Lounge heater," in prompt
    assert ("A temperature-only request must leave an off thermostat off. Only switch it to heat if the user "
            "explicitly asks to start heating or confirms that's what they want.") in prompt
