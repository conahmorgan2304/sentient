"""Room-relative light requests through the real Assist pipeline."""
import pytest
from homeassistant.core import Context
from homeassistant.helpers import area_registry, device_registry, entity_registry, llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.test_guarded_command_reply import assist  # noqa: F401

QUESTION = "Which device do you mean? Please repeat the full request with its name."


def room(hass, expose, name, lights=1):
    registry = area_registry.async_get(hass)
    area = registry.async_get_area_by_name(name) or registry.async_create(name)
    config = MockConfigEntry(domain="esphome")
    config.add_to_hass(hass)
    devices = device_registry.async_get(hass)
    speaker = devices.async_get_or_create(config_entry_id=config.entry_id,
                                          identifiers={("esphome", name)})
    devices.async_update_device(speaker.id, area_id=area.id)
    entities = entity_registry.async_get(hass)
    ids = []
    for i in range(lights):
        entity = entities.async_get_or_create("light", "esphome", f"{name}_light_{i}",
                                              suggested_object_id=f"{name.lower().replace(' ', '_')}_{i}")
        entities.async_update_entity(entity.entity_id, area_id=area.id)
        expose(entity.entity_id, f"{name} light {i + 1}")
        hass.states.async_set(entity.entity_id, "on", {"friendly_name": f"{name} light {i + 1}"})
        ids.append(entity.entity_id)
    return speaker.id, ids


async def test_misheard_scope_never_guesses_then_here_is_grounded(hass, hass_admin_user, assist):
    turn, rounds, calls, _, expose, rt = assist
    rt.options["specific_clarification"] = True
    device, living = room(hass, expose, "Living room")
    _, hallway = room(hass, expose, "Hallway")
    _, kitchen = room(hass, expose, "Kitchen")
    context = Context(user_id=hass_admin_user.id)
    speech, listen, cid = await turn("Can you kill the light in the air please?", context=context, device=device)
    assert speech == QUESTION and not listen
    rounds.assert_not_awaited()
    assert not calls
    speech, listen, _ = await turn("Kill the lights in here please.", cid=cid, context=context, device=device)
    rounds.assert_not_awaited()
    assert not listen and len(calls) == 1 and calls[0].data["entity_id"] == living[0]
    assert hass.states.get(living[0]).state == "off"
    assert all(hass.states.get(eid).state == "on" for eid in hallway+kitchen)


async def test_explicit_here_supersedes_old_wrong_choices(hass, assist):
    turn, rounds, calls, _, expose, rt = assist
    rt.options["specific_clarification"] = True
    device, living = room(hass, expose, "Living room")
    _, hallway = room(hass, expose, "Hallway")
    _, kitchen = room(hass, expose, "Kitchen")
    clarify = llm.ToolInput("sentient_clarify", {"candidates": hallway + kitchen})
    speech, listen, cid = await turn("Turn off the light over there", [clarify], "Which device?", device=device)
    assert listen and "Hallway" in speech and "Kitchen" in speech
    assert not calls
    speech, listen, _ = await turn("Kill the lights in here please.", cid=cid, device=device)
    rounds.assert_not_awaited()
    assert not listen and len(calls) == 1 and calls[0].data["entity_id"] == living[0]


@pytest.mark.parametrize("count,device_known", [(0, True), (2, True), (1, False)])
async def test_unresolved_here_never_expands_to_other_rooms(hass, assist, count, device_known):
    turn, rounds, calls, _, expose, rt = assist
    rt.options["specific_clarification"] = True
    device, _ = room(hass, expose, "Living room", count)
    room(hass, expose, "Hallway")
    speech, listen, _ = await turn("Kill the light in here", device=device if device_known else "unknown")
    assert speech == QUESTION and not listen
    rounds.assert_not_awaited()
    assert not calls
