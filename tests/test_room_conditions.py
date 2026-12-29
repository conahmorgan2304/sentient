"""Current room comfort readings via the real Assist intent stage, without a model."""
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

HUM = "sensor.kitchen_humidity"
TEMP = "sensor.kitchen_temperature"
ASK = "What's the humidity in the kitchen?"
BOTH = "What are the temperature and humidity in the kitchen?"
UNKNOWN = "I don't have a usable humidity reading for that room right now."


def report(hass, entity, value, kind="humidity", unit="%", **attrs):
    hass.states.async_set(entity, str(value), {"device_class": kind, "unit_of_measurement": unit, **attrs})


def sensor(hass, area, entity, *, expose=True):
    registry = entity_registry.async_get(hass)
    entry = registry.async_get_or_create("sensor", "test", entity, suggested_object_id=entity.split(".")[1])
    registry.async_update_entity(entry.entity_id, area_id=area.id)
    async_expose_entity(hass, "conversation", entry.entity_id, expose)


@pytest.fixture
async def conditions(hass, assist, hass_admin_user):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(household_facts=True, instant_answers=True, history_from_speakers=True)
    kitchen = area_registry.async_get(hass).async_get_or_create("Kitchen")
    sensor(hass, kitchen, HUM)
    sensor(hass, kitchen, TEMP)
    report(hass, HUM, 43.5)
    report(hass, TEMP, 21.2, "temperature", "°C")
    return SimpleNamespace(turn=turn, provider=provider, actions=actions, rt=rt, area=kitchen,
                           context=Context(user_id=hass_admin_user.id))


@pytest.mark.parametrize(("question", "kind"), [
    ("What's the humidity in the kitchen?", "humidity"),
    ("What is the current relative humidity in the kitchen now?", "humidity"),
    ("How humid is it in the kitchen at the moment?", "humidity"),
    ("What are the temperature and humidity in the kitchen?", "both"),
    ("What is the humidity and temperature in the kitchen?", "both"),
])
def test_exact_room_condition_grammar(question, kind):
    query = facts.requested(question)
    assert query and query.kind == "room_conditions" and query.subject == "kitchen" and query.change == kind
    assert facts.follow_up("And yesterday?", query) is None
    assert facts.follow_up("And the bedroom yesterday?", query) is None


def test_explicit_room_condition_takes_precedence_over_earlier_history_question():
    earlier = facts.requested("How many times did the back door open today?")
    question = "And how humid is kitchen?"
    assert earlier and earlier.kind == "count"
    assert facts.requested(question).kind == "room_conditions"
    assert facts.follow_up(question, earlier) is None


@pytest.mark.parametrize("question", [
    "Don't tell me the humidity in the kitchen",
    "What's the humidity in the kitchen and turn the heater on?",
    "What's the humidity in the kitchen or the bedroom?",
    "What's the humidity everywhere?",
    "What's the humidity in this room?",
    "What's the humidity in the kitchen today?",
    "What's the humidity in the kitchen tomorrow?",
    "What's the humidity in the kitchen after dinner?",
    "What was the humidity in the kitchen yesterday?",
    "Will the humidity in the kitchen be high tomorrow?",
    "Is the air quality in the kitchen safe?",
    "Is the kitchen too humid?",
    "It's too humid in the kitchen",
])
def test_room_condition_parser_never_intercepts_negation_history_actions_or_ambiguous_queries(question):
    assert facts.requested(question) is None


async def test_current_room_conditions_use_assist_without_provider_or_actions(hass, conditions, registered_speaker):
    turn, provider, context = conditions.turn, conditions.provider, conditions.context
    device, satellite, _ = registered_speaker
    call_events = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, call_events.append)
    samples = []
    for q, expected in (
        (ASK, "The last reported relative humidity in the kitchen was 43.5%."),
        (BOTH, "In the kitchen, the last reported temperature was 21.2°C and relative humidity was 43.5%."),
        ("How humid is the kitchen?", "The last reported relative humidity in the kitchen was 43.5%."),
    ):
        start = perf_counter()
        reply, listen, _ = await turn(q, context=context)
        samples.append((perf_counter() - start) * 1000)
        assert reply == expected and not listen
        provider.assert_not_awaited()
    reply, _, _ = await turn(ASK, context=Context(), device=device, satellite=satellite)
    assert reply == "The last reported relative humidity in the kitchen was 43.5%."
    provider.assert_not_awaited()
    assert not conditions.actions and not call_events
    unsubscribe()
    # Benchmark the actual mocked Assist entry point, not a bare regex. This
    # is informative, not a brittle wall-clock assertion in shared CI.
    print(f"Local conditions mocked Assist median: {median(samples):.1f} ms; provider calls: 0.")
    conditions.rt.options["household_facts"] = False
    await turn(ASK, "The model was asked.", context=context)
    provider.assert_awaited()


async def test_current_room_conditions_use_partial_evidence_and_refuse_bad_values(hass, conditions, freezer):
    for value, unit, attrs in (
        ("unknown", "%", {}), ("nan", "%", {}), (101, "%", {}), (-1, "%", {}),
        (40, None, {}), (0.4, "ppm", {}), (44, "%", {"restored": True}),
        (44, "%", {"assumed_state": True}),
    ):
        report(hass, HUM, value, unit=unit, **attrs)
        reply, _, _ = await conditions.turn(ASK, context=conditions.context)
        assert reply == UNKNOWN
        conditions.provider.assert_not_awaited()
    reply, _, _ = await conditions.turn(BOTH, context=conditions.context)
    assert reply == "The last reported temperature in the kitchen was 21.2°C. I don't have a usable humidity reading right now."
    conditions.provider.assert_not_awaited()
    report(hass, HUM, 38, unit="%")
    report(hass, TEMP, "unavailable", "temperature", "°C")
    reply, _, _ = await conditions.turn(BOTH, context=conditions.context)
    assert reply == "The last reported relative humidity in the kitchen was 38%. I don't have a usable temperature reading right now."
    conditions.provider.assert_not_awaited()
    freezer.tick(timedelta(minutes=31))
    reply, _, _ = await conditions.turn(BOTH, context=conditions.context)
    assert reply == "I don't have usable temperature or humidity readings for that room right now."
    conditions.provider.assert_not_awaited()


async def test_current_room_conditions_never_choose_hidden_duplicate_or_fall_back_from_explicit_selection(hass, conditions):
    areas = area_registry.async_get(hass)
    duplicate = "sensor.kitchen_hidden_humidity"
    sensor(hass, conditions.area, duplicate, expose=False)
    report(hass, duplicate, 99)
    reply, _, _ = await conditions.turn(ASK, context=conditions.context)
    assert reply == UNKNOWN and "99" not in reply and "43.5" not in reply
    conditions.provider.assert_not_awaited()
    areas.async_update(conditions.area.id, humidity_entity_id=HUM)
    reply, _, _ = await conditions.turn(ASK, context=conditions.context)
    assert "43.5%" in reply
    conditions.provider.assert_not_awaited()
    areas.async_update(conditions.area.id, humidity_entity_id=duplicate)
    reply, _, _ = await conditions.turn(ASK, context=conditions.context)
    assert reply == UNKNOWN
    conditions.provider.assert_not_awaited()
    # An explicitly selected sensor shared by two rooms cannot prove either.
    async_expose_entity(hass, "conversation", duplicate, True)
    loft = areas.async_get_or_create("Loft")
    areas.async_update(loft.id, humidity_entity_id=duplicate)
    reply, _, _ = await conditions.turn(ASK, context=conditions.context)
    assert reply == UNKNOWN
    conditions.provider.assert_not_awaited()


async def test_current_room_conditions_respect_account_permission_and_private_areas(hass, conditions):
    from homeassistant.auth.permissions.const import POLICY_READ

    user = await hass.auth.async_get_user(conditions.context.user_id)
    with patch.object(type(user.permissions), "check_entity", autospec=True,
                      side_effect=lambda _self, eid, policy: eid != HUM if policy == POLICY_READ else True):
        reply, _, _ = await conditions.turn(BOTH, context=conditions.context)
        assert "21.2°C" in reply and "43.5%" not in reply and "usable humidity" in reply
        conditions.provider.assert_not_awaited()
    conditions.rt.profiles.for_area = lambda area_id: {"private": True} if area_id == conditions.area.id else None
    reply, _, _ = await conditions.turn(BOTH, context=conditions.context)
    assert reply == "I don't have usable temperature or humidity readings for that room right now."
    conditions.provider.assert_not_awaited()
    # The general private/guest request gate remains authoritative.
    conditions.rt.speech.guest_mode = True
    assert await facts.async_answer(hass, conditions.rt, facts.requested(ASK), conditions.context) is None


async def test_current_room_conditions_do_not_bind_ambiguous_area_aliases(hass, conditions):
    areas = area_registry.async_get(hass)
    alias = "Lower room"
    areas.async_update(conditions.area.id, aliases={alias})
    assert "43.5%" in (await conditions.turn("What's the humidity in the lower room?", context=conditions.context))[0]
    conditions.provider.assert_not_awaited()
    other = areas.async_get_or_create("Workshop")
    areas.async_update(other.id, aliases={alias})
    report_id = "sensor.workshop_humidity"
    sensor(hass, other, report_id)
    report(hass, report_id, 80)
    reply, _, _ = await conditions.turn("What's the humidity in the lower room?", "Which room do you mean?",
                                        context=conditions.context)
    conditions.provider.assert_awaited()
    assert "43.5%" not in reply and "80%" not in reply


async def test_too_humid_is_not_an_implicit_heating_or_device_command(hass, conditions):
    from custom_components.sentient import local_commands

    heater = "climate.kitchen_heater"
    entry = entity_registry.async_get(hass).async_get_or_create("climate", "test", heater, suggested_object_id="kitchen_heater")
    entity_registry.async_get(hass).async_update_entity(entry.entity_id, area_id=conditions.area.id)
    hass.states.async_set(heater, "heat", {"temperature": 20, "current_temperature": 21.2,
                                           "hvac_action": "idle", "friendly_name": "Kitchen heater"})
    async_expose_entity(hass, "conversation", heater, True)
    conditions.rt.options.update(local_commands=True, instant_command_kinds=["heating"], heating_entities=[heater])
    for q in ("Is the kitchen too humid?", "It's too humid in the kitchen"):
        assert facts.requested(q) is None
        assert local_commands.jobs(hass, q, conditions.rt.options) is None
        events = []
        stop = hass.bus.async_listen(EVENT_CALL_SERVICE, events.append)
        await conditions.turn(q, "I can check the reported humidity first.", context=conditions.context)
        conditions.provider.assert_awaited()
        assert not conditions.actions and not events
        assert hass.states.get(heater).attributes["temperature"] == 20
        stop()
