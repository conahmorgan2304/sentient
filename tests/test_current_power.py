"""Current measured electrical power through Assist, not an AI energy estimate."""
from datetime import timedelta
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, device_registry, entity_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import household_facts as facts
from custom_components.sentient import power_facts
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

POWER = "sensor.kettle_power"
QUESTION = "How many watts is the kettle using?"
DRAW = "How much power is the kitchen kettle drawing right now?"
DIRECT = "What's the power reading of the kettle power?"
ANSWER = "The last reported power was 1,250 watts."


def report(hass, entity=POWER, value=1250, unit="W", kind="power", name="Kettle power", **attrs):
    hass.states.async_set(entity, str(value), {"friendly_name":name, "unit_of_measurement":unit,
                                               "device_class":kind, **attrs})


def sensor(hass, room, device, entity=POWER, name="Kettle power", *, expose=True, hidden=False, device_class="power"):
    registry = entity_registry.async_get(hass)
    entry = registry.async_get_or_create("sensor", "test", entity, suggested_object_id=entity.split(".")[1],
                                         device_id=device.id, original_name=name, original_device_class=device_class)
    registry.async_update_entity(entry.entity_id, area_id=room.id)
    if hidden:
        registry.async_update_entity(entry.entity_id, hidden_by=entity_registry.RegistryEntryHider.USER)
    async_expose_entity(hass, "conversation", entry.entity_id, expose)
    return entry


@pytest.fixture
async def setup_power(hass, assist, hass_admin_user):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(household_facts=True, instant_answers=True, history_from_speakers=True)
    room = area_registry.async_get(hass).async_get_or_create("Kitchen")
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    devices = device_registry.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test","kettle")}, name="Kettle")
    devices.async_update_device(device.id, area_id=room.id)
    sensor(hass, room, device)
    report(hass)
    return SimpleNamespace(turn=turn, provider=provider, actions=actions, rt=rt, area=room,
                           device=device, entry=entry, context=Context(user_id=hass_admin_user.id))


@pytest.mark.parametrize("question", [
    QUESTION, DRAW, DIRECT, "What's the current power usage of the kettle?",
    "What's the kettle's power consumption now?", "How much power is my kettle using?",
])
def test_exact_present_power_question_and_no_followup(question):
    query = facts.requested(question)
    assert query and query.kind == "current_power" and query.current
    assert facts.follow_up("And yesterday?", query) is None
    prior = facts.requested("How many times did the kettle turn on yesterday?")
    assert facts.follow_up(question, prior) is None


@pytest.mark.parametrize("question", [
    "How much energy has the kettle used today?", "How much power was the kettle using yesterday?",
    "How many watts does a kettle use?", "How much will the kettle cost to run?",
    "How much power is the kettle using tomorrow?", "What is the average power reading of the kettle?",
    "Don't tell me how much power the kettle is drawing", "How much power is the kettle using and turn it off?",
    "What is the power reading of the kettle or the microwave?", "What is the power reading of the house?",
    "How much power is it drawing?", "How much power is the washing machine using after dinner?",
])
def test_power_parser_does_not_intercept_history_estimates_commands_or_ambiguous_scope(question):
    assert facts.requested(question) is None


async def test_current_power_uses_actual_assist_no_ai_no_actions(hass, setup_power, registered_speaker):
    h = setup_power
    events = []
    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, events.append)
    samples = []
    for q in (QUESTION, DRAW, DIRECT):
        start = perf_counter()
        reply, listen, _ = await h.turn(q, context=h.context)
        samples.append((perf_counter() - start)*1000)
        assert reply == ANSWER and not listen
    dev, sat, _ = registered_speaker
    reply, _, _ = await h.turn(QUESTION, context=Context(), device=dev, satellite=sat)
    assert reply == ANSWER
    for value, unit, expected in (
        (1.25, "kW", ANSWER), (0, "W", "The last reported power was 0 watts."),
        (1000, "mW", "The last reported power was 1 watt."),
        (0.01, "W", "The last reported power was 0.01 watts."),
    ):
        report(hass, value=value, unit=unit)
        reply, _, _ = await h.turn(QUESTION, context=h.context)
        assert reply == expected
    assert not events and not h.actions
    h.provider.assert_not_awaited()
    print(f"Current power actual mocked Assist median: {median(samples):.1f}ms; model calls 0")
    unsub()
    # Area-only questions cannot be grounded to a single power meter or
    # silently counted as the whole room's consumption.
    await h.turn("How many watts is the kitchen using?", "Model answered.", context=h.context)
    h.provider.assert_awaited()
    h.provider.reset_mock()
    await h.turn("How many watts is the imaginary spaceship using?", "Model answered.", context=h.context)
    h.provider.assert_awaited()
    h.provider.reset_mock()
    h.rt.options["household_facts"] = False
    await h.turn(QUESTION, "Model answered.", context=h.context)
    h.provider.assert_awaited()


async def test_power_refuses_stale_bad_and_negative_reports(hass, setup_power, freezer):
    h = setup_power
    for value, unit, attrs in (
        ("unavailable","W",{}), ("nan","W",{}), ("inf","W",{}), (1250,"kWh",{}), (1250,None,{}),
        (1250,"VA",{}), (1250,"W",{"restored":True}),
        (1250,"W",{"assumed_state":True}), (1e308,"kW",{}),
    ):
        report(hass,value=value,unit=unit,**attrs)
        reply, _, _ = await h.turn(QUESTION, context=h.context)
        assert "can't identify one authorised" in reply or reply == power_facts._NO_READING
        h.provider.assert_not_awaited()
    report(hass,value=-1250)
    reply, _, _ = await h.turn(QUESTION, context=h.context)
    assert "negative reading" in reply and "consumed" in reply
    report(hass)
    freezer.tick(timedelta(minutes=6))
    reply, _, _ = await h.turn(QUESTION, context=h.context)
    assert reply == power_facts._NO_READING
    h.provider.assert_not_awaited()


async def test_power_source_is_ambiguous_before_visibility_but_exact_sensor_can_resolve(hass, setup_power):
    h = setup_power
    duplicate = "sensor.kettle_second_power"
    sensor(hass,h.area,h.device,duplicate,"Kettle second power",expose=False,hidden=True)
    # A registered second power sensor with no live state is still ambiguous.
    reply, _, _ = await h.turn(QUESTION,context=h.context)
    assert reply == power_facts._NO_SOURCE
    reply, _, _ = await h.turn(DIRECT,context=h.context)
    assert reply == ANSWER
    report(hass,entity=duplicate,value=900,name="Kettle power")
    reply, _, _ = await h.turn(DIRECT,context=h.context)
    assert reply == power_facts._NO_SOURCE  # duplicate identical display label
    assert h.provider.await_count == 0


async def test_power_respects_exposure_permission_private_area_and_missing_sensor(hass, setup_power):
    h = setup_power
    from homeassistant.auth.permissions.const import POLICY_READ
    user = await hass.auth.async_get_user(h.context.user_id)
    with patch.object(type(user.permissions),"check_entity",autospec=True,
                      side_effect=lambda _self,eid,policy: eid != POWER if policy==POLICY_READ else True):
        reply, _, _ = await h.turn(QUESTION,context=h.context)
        assert reply == power_facts._NO_SOURCE
    async_expose_entity(hass,"conversation",POWER,False)
    reply, _, _ = await h.turn(QUESTION,context=h.context)
    assert reply == power_facts._NO_SOURCE
    async_expose_entity(hass,"conversation",POWER,True)
    registry = entity_registry.async_get(hass)
    registry.async_update_entity(POWER, hidden_by=entity_registry.RegistryEntryHider.USER)
    reply, _, _ = await h.turn(QUESTION,context=h.context)
    assert reply == power_facts._NO_SOURCE
    registry.async_update_entity(POWER, hidden_by=None)
    h.rt.profiles.for_area = lambda area_id: {"private": True} if area_id==h.area.id else None
    reply, _, _ = await h.turn(QUESTION,context=h.context)
    assert reply == power_facts._NO_SOURCE
    h.rt.profiles.for_area = lambda _: None
    hass.states.async_remove(POWER)
    reply, _, _ = await h.turn(QUESTION,context=h.context)
    assert reply == power_facts._NO_SOURCE
    h.provider.assert_not_awaited()
