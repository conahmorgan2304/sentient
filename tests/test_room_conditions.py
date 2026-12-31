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


@pytest.mark.parametrize(("question", "change"), [
    ("Which room has the highest humidity?", "highest"),
    ("What room has the lowest relative humidity right now?", "lowest"),
    ("Which room is most humid now?", "highest"),
    ("Which room is the least humid?", "lowest"),
    ("What's the humidity difference between the kitchen and the bedroom?", "difference"),
])
def test_humidity_comparison_exact_grammar(question, change):
    query = facts.requested(question)
    assert query and query.kind == "humidity_compare" and query.change == change
    assert facts.follow_up("And yesterday?", query) is None


@pytest.mark.parametrize("question", [
    "Which room had the highest humidity yesterday?",
    "Which room has the highest humidity and turn on the fan?",
    "What's the humidity difference between the kitchen and bedroom tomorrow?",
    "Don't tell me which room is most humid",
])
def test_humidity_comparison_does_not_intercept_unrelated_requests(question):
    assert facts.requested(question) is None


async def test_local_humidity_extrema_and_delta(hass, conditions):
    areas = area_registry.async_get(hass)
    bedroom = areas.async_get_or_create("Bedroom")
    lounge = areas.async_get_or_create("Lounge")
    sensor(hass, bedroom, "sensor.bedroom_humidity")
    sensor(hass, lounge, "sensor.lounge_humidity")
    report(hass, "sensor.bedroom_humidity", 52.5)
    report(hass, "sensor.lounge_humidity", 52.5)
    for question, expected in [
        ("Which room is most humid?", "Bedroom and Lounge have the highest relative humidity, at 52.5%."),
        ("Which room has the lowest humidity?", "Kitchen has the lowest relative humidity, at 43.5%."),
        ("What's the humidity difference between kitchen and bedroom?", "Bedroom is 9 percentage points higher."),
        ("What's the humidity difference between bedroom and lounge?", "Both Bedroom and Lounge last reported 52.5% relative humidity."),
    ]:
        reply, _, _ = await conditions.turn(question, context=conditions.context)
        assert expected in reply
    conditions.provider.assert_not_awaited()


async def test_local_humidity_comparison_uses_only_verified_indoor_reports(hass, conditions):
    from custom_components.sentient.const import CONF_OUTDOOR_AREAS

    areas = area_registry.async_get(hass)
    bedroom = areas.async_get_or_create("Bedroom")
    outdoor = areas.async_get_or_create("Garden")
    sensor(hass, bedroom, "sensor.bedroom_humidity")
    sensor(hass, outdoor, "sensor.garden_humidity")
    report(hass, "sensor.bedroom_humidity", 96)
    report(hass, "sensor.garden_humidity", 99)
    conditions.rt.options[CONF_OUTDOOR_AREAS] = [outdoor.id]
    conditions.rt.profiles.for_area = lambda found: {"private": True} if found == bedroom.id else None
    reply, _, _ = await conditions.turn("Which room has the highest humidity?", context=conditions.context)
    assert "only have a usable humidity reading for Kitchen" in reply
    assert "Bedroom" not in reply and "Garden" not in reply and "96" not in reply and "99" not in reply
    reply, _, _ = await conditions.turn("What's the humidity difference between kitchen and bedroom?", context=conditions.context)
    assert "don't have usable humidity readings for both rooms" in reply and "96" not in reply
    conditions.rt.profiles.for_area = lambda found: None
    report(hass, "sensor.bedroom_humidity", 96, restored=True)
    reply, _, _ = await conditions.turn("What's the humidity difference between kitchen and bedroom?", context=conditions.context)
    assert "don't have usable humidity readings for both rooms" in reply and "96" not in reply
    report(hass, HUM, "unavailable")
    reply, _, _ = await conditions.turn("Which room is least humid?", context=conditions.context)
    assert "don't have any usable room humidity readings" in reply
    conditions.provider.assert_not_awaited()


async def test_humidity_comparison_does_not_guess_when_stale_or_ambiguous(hass, conditions, freezer):
    areas = area_registry.async_get(hass)
    bedroom = areas.async_get_or_create("Bedroom")
    sensor(hass, bedroom, "sensor.bedroom_humidity")
    report(hass, "sensor.bedroom_humidity", 55)
    freezer.tick(timedelta(minutes=31))
    report(hass, HUM, 44)
    reply, _, _ = await conditions.turn("Which room is most humid?", context=conditions.context)
    assert "only have a usable humidity reading for Kitchen" in reply and "55" not in reply
    sensor(hass, conditions.area, "sensor.hidden_humidity", expose=False)
    report(hass, "sensor.hidden_humidity", 98)
    reply, _, _ = await conditions.turn("Which room is most humid?", context=conditions.context)
    assert "don't have any usable room humidity readings" in reply and "98" not in reply
    conditions.provider.assert_not_awaited()


@pytest.mark.parametrize(("asked", "prior_question", "expected"), [
    ("And the bedroom?", "What's the humidity in the kitchen?", ("room_conditions", "bedroom", "humidity")),
    ("And what about the bedroom now?", "What are the temperature and humidity in the kitchen?", ("room_conditions", "bedroom", "both")),
    ("And the lowest?", "Which room has the highest humidity?", ("humidity_compare", "", "lowest")),
    ("What about the most humid room?", "Which room is least humid?", ("humidity_compare", "", "highest")),
    ("And the coldest?", "Which room is the warmest?", ("room", "", "coldest")),
])
def test_current_room_measurement_followup_grammar(asked, prior_question, expected):
    query = facts.follow_up(asked, facts.requested(prior_question))
    assert query and (query.kind, query.subject, query.change) == expected


@pytest.mark.parametrize(("asked", "prior_question"), [
    ("And bedroom yesterday?", "What's the humidity in the kitchen?"),
    ("And the bedroom tomorrow?", "What's the humidity in the kitchen?"),
    ("And turn the fan on?", "What's the humidity in the kitchen?"),
    ("And the bedroom or living room?", "What's the humidity in the kitchen?"),
    ("And the coldest?", "Which room is most humid?"),
    ("And the lowest?", "What's the humidity difference between kitchen and bedroom?"),
    ("And the highest yesterday?", "Which room is least humid?"),
])
def test_current_measurement_followup_never_infers_other_measure_past_or_action(asked, prior_question):
    assert facts.follow_up(asked, facts.requested(prior_question)) is None


async def test_local_room_measurement_followups_read_fresh_reports(hass, conditions):
    rooms = area_registry.async_get(hass)
    bedroom = rooms.async_get_or_create("Bedroom")
    sensor(hass, bedroom, "sensor.bedroom_humidity")
    sensor(hass, bedroom, "sensor.bedroom_temperature")
    report(hass, "sensor.bedroom_humidity", 52)
    report(hass, "sensor.bedroom_temperature", 19, "temperature", "°C")
    reply, _, cid = await conditions.turn(BOTH, context=conditions.context)
    assert "43.5%" in reply
    report(hass, "sensor.bedroom_humidity", 53)
    reply, _, cid = await conditions.turn("And the bedroom?", context=conditions.context, cid=cid)
    assert "53%" in reply and "19°C" in reply
    conditions.provider.assert_not_awaited()
    reply, _, cid = await conditions.turn("Which room is the most humid?", context=conditions.context)
    assert "Bedroom" in reply and "53%" in reply
    report(hass, HUM, 42)
    reply, _, cid = await conditions.turn("And the lowest?", context=conditions.context, cid=cid)
    assert "Kitchen" in reply and "42%" in reply
    conditions.provider.assert_not_awaited()
    reply, _, cid = await conditions.turn("Which room is warmest?", context=conditions.context)
    assert "Kitchen" in reply and "21.2°C" in reply
    report(hass, "sensor.bedroom_temperature", 17.5, "temperature", "°C")
    reply, _, cid = await conditions.turn("And the coldest?", context=conditions.context, cid=cid)
    assert "Bedroom" in reply and "17.5°C" in reply
    conditions.provider.assert_not_awaited()


async def test_local_humidity_followup_preserves_private_room(hass, conditions):
    bedroom = area_registry.async_get(hass).async_get_or_create("Bedroom")
    sensor(hass, bedroom, "sensor.bedroom_humidity")
    report(hass, "sensor.bedroom_humidity", 99)
    conditions.rt.profiles.for_area = lambda found: {"private": True} if found == bedroom.id else None
    _, _, cid = await conditions.turn(ASK, context=conditions.context)
    reply, _, _ = await conditions.turn("And the bedroom?", context=conditions.context, cid=cid)
    assert "don't have a usable humidity reading" in reply and "99" not in reply
    conditions.provider.assert_not_awaited()


async def test_local_room_followup_needs_same_recent_conversation(hass, conditions, freezer):
    bedroom = area_registry.async_get(hass).async_get_or_create("Bedroom")
    sensor(hass, bedroom, "sensor.bedroom_humidity")
    report(hass, "sensor.bedroom_humidity", 87)
    _, _, cid = await conditions.turn(ASK, context=conditions.context)
    reply, _, _ = await conditions.turn("And the bedroom?", "Please ask the complete question.",
                                         context=conditions.context, device="other_speaker")
    assert "87%" not in reply
    _, _, cid = await conditions.turn(ASK, context=conditions.context)
    freezer.tick(timedelta(minutes=3))
    report(hass, "sensor.bedroom_humidity", 87)
    reply, _, _ = await conditions.turn("And the bedroom?", "Please ask the complete question.",
                                         context=conditions.context, cid=cid)
    assert "87%" not in reply


async def test_repeat_fresh_room_conditions_use_same_room_not_room_named_now(hass, conditions):
    t = conditions
    _, _, cid = await t.turn(BOTH, context=t.context)
    report(hass, HUM, 47)
    reply, _, cid = await t.turn("And now?", "The model was asked.", context=t.context, cid=cid)
    assert reply == "In the kitchen, the last reported temperature was 21.2°C and relative humidity was 47%."
    t.provider.assert_not_awaited()
    report(hass, TEMP, "unknown", "temperature", "°C")
    reply, _, _ = await t.turn("What about now?", "The model was asked.", context=t.context, cid=cid)
    assert reply == "The last reported relative humidity in the kitchen was 47%. I don't have a usable temperature reading right now."
    t.provider.assert_not_awaited()
    assert not t.actions


@pytest.mark.parametrize('prior', [
    "How many times did the back door open today?",
    "What was the lowest temperature in the kitchen yesterday?",
    "When was motion last detected in the kitchen?",
    "How long has the heating been on?",
])
def test_refresh_now_does_not_reinterpret_history_or_elapsed_duration(prior):
    parsed = facts.requested(prior)
    assert parsed and facts.follow_up("And now?", parsed) is None


@pytest.mark.parametrize('asked', ["And now turn the heater on?", "And now or later?", "And what about yesterday?"])
def test_current_refresh_followup_does_not_accept_action_or_date(asked):
    assert facts.follow_up(asked, facts.requested(BOTH)) is None
