"""Exact thermostat target evidence through Assist, no AI/tools or guessed activity."""
from datetime import timedelta
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry

from custom_components.sentient import household_facts as facts
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

THERMOSTAT = "climate.kitchen_heater"
QUESTION = "What's the heating set to?"
ROOM = "What temperature is the heating in the kitchen set to?"
NAMED = "What is the kitchen heater set to?"
ANSWER = "The thermostat last reported a target of 21°C."
NO_READING = "I don't have a recent usable target temperature reading for that thermostat."
NO_TARGET = "I can't identify one authorised thermostat for that request."


def thermostat(hass, entity, room, name, *, exposed=True, hidden=False):
    reg = entity_registry.async_get(hass)
    entry = reg.async_get_or_create("climate", "test", entity, suggested_object_id=entity.split(".")[1], original_name=name)
    reg.async_update_entity(entry.entity_id, area_id=room.id)
    if hidden:
        reg.async_update_entity(entry.entity_id, hidden_by=entity_registry.RegistryEntryHider.USER)
    async_expose_entity(hass, "conversation", entry.entity_id, exposed)
    return entry


def report(hass, entity=THERMOSTAT, *, mode="heat", target=21, **attrs):
    hass.states.async_set(entity, mode, {"friendly_name": "Kitchen heater", "temperature": target,
                                        "current_temperature": 18.7, "min_temp": 5, "max_temp": 35, **attrs})


@pytest.fixture
async def setup_target(hass, assist, hass_admin_user):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(household_facts=True, instant_answers=True, history_from_speakers=True, heating_entities=[THERMOSTAT])
    kitchen = area_registry.async_get(hass).async_get_or_create("Kitchen")
    thermostat(hass, THERMOSTAT, kitchen, "Kitchen heater")
    report(hass)
    return SimpleNamespace(turn=turn, provider=provider, actions=actions, rt=rt, area=kitchen,
                           context=Context(user_id=hass_admin_user.id))


@pytest.mark.parametrize("question", [
    QUESTION, ROOM, NAMED, "What temperature is my thermostat set to now?",
    "What's the target temperature of the kitchen heater?",
    "How high is the heating set at right now?",
])
def test_explicit_thermostat_target_parser(question):
    result = facts.requested(question)
    assert result and result.kind == "thermostat_target" and result.current
    assert facts.follow_up("And yesterday?", result) is None
    assert facts.follow_up("And the bedroom?", result) is None
    earlier = facts.requested("How long was the heating on yesterday?")
    assert facts.follow_up(question, earlier) is None


@pytest.mark.parametrize("question", [
    "What is the TV set to?", "What is the heating schedule set to?", "Do not tell me what the heating is set to",
    "Set the heating to 21", "What was the heating set to yesterday?", "What is the heating set to tomorrow?",
    "What will the heating be set to tomorrow?", "What should the heating be set to?",
    "What is it set to?", "What is the heating or the kitchen heater set to?",
    "What is the heating set to and turn the heating off?", "What is the heating set to before dinner?",
])
def test_ignores_non_thermostat_setting_command_negation_ambiguous_and_historical(question):
    assert facts.requested(question) is None


async def test_current_target_answers_through_assist_without_model_or_side_effects(hass, setup_target, registered_speaker):
    t = setup_target
    events = []
    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, events.append)
    samples = []
    for question in (QUESTION, ROOM, NAMED):
        before = perf_counter()
        reply, listen, _ = await t.turn(question, context=t.context)
        samples.append((perf_counter() - before)*1000)
        assert reply == ANSWER and not listen
    dev, satellite, _ = registered_speaker
    reply, _, _ = await t.turn(QUESTION, context=Context(), device=dev, satellite=satellite)
    assert reply == ANSWER
    report(hass, mode="off")
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == ANSWER + " Its mode is off."
    report(hass, mode="heat_cool", target=None, target_temp_low=18, target_temp_high=22)
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == "The thermostat last reported a target range of 18°C to 22°C."
    t.rt.options["temperature_unit"] = "fahrenheit"
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert "64.4°F to 71.6°F" in reply
    assert not events and not t.actions
    t.provider.assert_not_awaited()
    print(f"Thermostat target mocked actual Assist median: {median(samples):.1f}ms; model calls 0")
    unsub()
    await t.turn("What temperature is the oven set to?", "Model answered.", context=t.context)
    t.provider.assert_awaited()
    t.provider.reset_mock()
    t.rt.options["household_facts"] = False
    await t.turn(QUESTION, "Model answered.", context=t.context)
    t.provider.assert_awaited()


async def test_bad_targets_are_not_invented_and_no_cloud_fallback(hass, setup_target, freezer):
    t = setup_target
    for mode, target, attrs in (
        ("unavailable", 21, {}), ("heat", "nan", {}), ("heat", 1000, {}), ("heat", True, {}),
        ("heat", 40, {}), ("heat", None, {}), ("heat", 21, {"restored":True}),
        ("heat_cool", None, {"target_temp_low":22, "target_temp_high":18}),
        ("heat_cool", 21, {"target_temp_low":None, "target_temp_high":22}),
    ):
        report(hass, mode=mode, target=target, **attrs)
        reply, _, _ = await t.turn(QUESTION, context=t.context)
        assert reply == NO_READING
        t.provider.assert_not_awaited()
    report(hass, target=21)
    freezer.tick(timedelta(minutes=31))
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == NO_READING
    t.provider.assert_not_awaited()


async def test_heat_cool_scalar_only_target_matches_live_integration_shape(hass, setup_target):
    t = setup_target
    # Live 30 Dec: central thermostat uses heat_cool but explicitly supports
    # TARGET_TEMPERATURE, not TARGET_TEMPERATURE_RANGE; no range attributes.
    report(hass, mode="heat_cool", target=15, supported_features=405)
    reply, _, _ = await t.turn("What is the heating set to?", context=t.context)
    assert reply == "The thermostat last reported a target of 15°C."
    t.provider.assert_not_awaited()
    # Neither missing capability evidence nor an advertised/contradictory
    # range can be replaced by a scalar just because one happens to be present.
    for attrs in (
        {}, {"supported_features": 0}, {"supported_features": True},
        {"supported_features": "405"}, {"supported_features": 407},
        {"supported_features": 405, "target_temp_low": 12},
        {"supported_features": 405, "target_temp_low": 18, "target_temp_high": 12},
        {"supported_features": 405, "target_temp_low": 12, "target_temp_high": 20},
        {"supported_features": 407, "target_temp_low": 18, "target_temp_high": 12},
    ):
        report(hass, mode="heat_cool", target=15, **attrs)
        reply, _, _ = await t.turn(QUESTION, context=t.context)
        assert reply == NO_READING
        t.provider.assert_not_awaited()
    report(hass, mode="heat_cool", target=15, supported_features=407, target_temp_low=12, target_temp_high=20)
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == "The thermostat last reported a target range of 12°C to 20°C."
    t.provider.assert_not_awaited()
    assert not t.actions


async def test_current_target_respects_hidden_duplicates_configured_scope_and_account_permission(hass, setup_target):
    t = setup_target
    registry = entity_registry.async_get(hass)
    duplicate = "climate.kitchen_heater_other"
    thermostat(hass, duplicate, t.area, "Kitchen heater", exposed=False, hidden=True)
    # Registered without a live state: the name remains ambiguous.
    reply, _, _ = await t.turn(NAMED, context=t.context)
    assert reply == NO_TARGET
    t.rt.options["heating_entities"] = [THERMOSTAT, duplicate]
    for question in (QUESTION, ROOM):
        reply, _, _ = await t.turn(question, context=t.context)
        assert reply == NO_TARGET
    t.rt.options["heating_entities"] = [THERMOSTAT]
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == ANSWER  # explicit setting is authoritative, not visible-device guess
    t.rt.options["heating_entities"] = []
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == NO_TARGET
    t.rt.options["heating_entities"] = [THERMOSTAT]
    from homeassistant.auth.permissions.const import POLICY_READ
    user = await hass.auth.async_get_user(t.context.user_id)
    with patch.object(type(user.permissions), "check_entity", autospec=True,
                      side_effect=lambda _self, eid, policy: eid != THERMOSTAT if policy == POLICY_READ else True):
        reply, _, _ = await t.turn(QUESTION, context=t.context)
        assert reply == NO_TARGET
    registry.async_update_entity(THERMOSTAT, hidden_by=entity_registry.RegistryEntryHider.USER)
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == NO_TARGET
    registry.async_update_entity(THERMOSTAT, hidden_by=None)
    async_expose_entity(hass, "conversation", THERMOSTAT, False)
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == NO_TARGET
    async_expose_entity(hass, "conversation", THERMOSTAT, True)
    t.rt.profiles.for_area = lambda area_id: {"private": True} if area_id == t.area.id else None
    reply, _, _ = await t.turn(QUESTION, context=t.context)
    assert reply == NO_TARGET
    t.provider.assert_not_awaited()
