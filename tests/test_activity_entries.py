"""Home Assistant's own Activity names what Sentient switched by itself, and why (#656)."""

from homeassistant.core import Context, HomeAssistant
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.sentient.logbook import async_describe_events
from custom_components.sentient.own import own_context

from .test_own_actions import _setup

EVENT = "sentient_action"


async def _switch(hass: HomeAssistant, state: str, context: Context, **attributes) -> None:
    hass.states.async_set("light.porch", state, {"friendly_name": "Porch", **attributes}, context=context)
    await hass.async_block_till_done()


async def test_a_change_sentient_made_is_named_with_why(hass: HomeAssistant) -> None:
    await _setup(hass, activity_entries=True)
    seen = async_capture_events(hass, EVENT)
    await _switch(hass, "off", Context())
    context = own_context(hass, "motion lights")
    await _switch(hass, "on", context)
    assert [e.data for e in seen] == [
        {"entity_id": "light.porch", "name": "Porch", "reason": "motion lights", "context_id": context.id}]
    # a long-lived feature context passes its reason to what runs under it
    parent = own_context(hass, "auto-off", lasting=True)
    await _switch(hass, "off", Context(parent_id=parent.id))
    assert seen[-1].data["reason"] == "auto-off"


async def test_people_and_their_automations_are_never_named_as_sentient(hass: HomeAssistant) -> None:
    await _setup(hass, activity_entries=True)
    seen = async_capture_events(hass, EVENT)
    await _switch(hass, "off", Context())
    await _switch(hass, "on", Context(user_id="someone"))
    own_context(hass, "heating")  # asked for, but nothing changed: no entry claims it did
    await hass.async_block_till_done()
    assert not seen


async def test_a_light_show_is_not_one_entry_a_flash(hass: HomeAssistant, freezer) -> None:
    await _setup(hass, activity_entries=True)
    seen = async_capture_events(hass, EVENT)
    context = own_context(hass, "light show", lasting=True)
    await _switch(hass, "on", Context(), brightness=10)
    for brightness in (50, 90, 130):
        await _switch(hass, "on", context, brightness=brightness)
    assert len(seen) == 1
    await _switch(hass, "off", context)
    assert len(seen) == 2  # a different outcome is still said
    freezer.tick(61)
    await _switch(hass, "on", context)
    assert len(seen) == 3


async def test_it_says_nothing_until_it_is_switched_on(hass: HomeAssistant) -> None:
    await _setup(hass)
    seen = async_capture_events(hass, EVENT)
    await _switch(hass, "off", Context())
    await _switch(hass, "on", own_context(hass, "motion lights"))
    assert not seen


def test_the_activity_entry_reads_plainly(hass: HomeAssistant) -> None:
    described = {}
    async_describe_events(hass, lambda domain, event, describe: described.update({event: (domain, describe)}))
    domain, describe = described[EVENT]
    from homeassistant.core import Event

    assert domain == "sentient"
    assert describe(Event(EVENT, {"entity_id": "light.porch", "name": "Porch", "reason": "motion lights"})) == {
        "name": "Sentient", "message": "changed Porch: motion lights", "entity_id": "light.porch"}
    assert describe(Event(EVENT, {"entity_id": "light.porch", "name": "Porch", "reason": ""}))["message"] == "changed Porch"
