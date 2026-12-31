"""Exact named current sensor: no room substitution, no model or service call."""
from datetime import timedelta
from statistics import median
from types import SimpleNamespace

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry

from custom_components.sentient import household_facts as facts
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

SENSOR="sensor.kettle_current"
QUESTION="What's the kettle current sensor reading?"
ANSWER="The named sensor last reported electrical current of 2.64 amperes."
ACCESS="I can't identify one authorised current sensor for that request."
UNAVAILABLE="I don't have a recent usable current report for that sensor."


def sensor(hass, entity=SENSOR, name="Kettle current", *, expose=True, classification="current"):
    registry=entity_registry.async_get(hass)
    room=area_registry.async_get(hass).async_get_or_create("Kitchen")
    entry=registry.async_get_or_create("sensor","test",entity,suggested_object_id=entity.split(".")[1],
                                       original_name=name,original_device_class=classification)
    registry.async_update_entity(entry.entity_id,area_id=room.id)
    async_expose_entity(hass,"conversation",entry.entity_id,expose)
    return entry


def report(hass, value=2.64, *, entity=SENSOR, name="Kettle current", unit="A", classification="current", **attrs):
    hass.states.async_set(entity,str(value),{"friendly_name":name,"device_class":classification,"unit_of_measurement":unit,**attrs})


@pytest.fixture
async def setup_current(hass,assist,hass_admin_user):
    turn,provider,actions,_,_,rt=assist
    rt.options.update(instant_answers=True,household_facts=True,history_from_speakers=True)
    sensor(hass)
    report(hass)
    return SimpleNamespace(turn=turn,provider=provider,actions=actions,rt=rt,context=Context(user_id=hass_admin_user.id))


async def test_actual_named_sensor_query_needs_no_provider(hass,setup_current):
    t=setup_current
    said,listen,_=await t.turn(QUESTION,"The model guessed 8 amperes.",context=t.context)
    assert said==ANSWER and not listen
    t.provider.assert_not_awaited()


@pytest.mark.parametrize("asked", [
    QUESTION, "What is the electrical current reading from the kettle current sensor?",
    "How many amps is the kettle current sensor reporting now?",
    "What is the reading from the kettle current sensor?",
])
def test_exact_sensor_requests(asked):
    parsed=facts.requested(asked)
    assert parsed and parsed.kind=="named_current" and parsed.current
    assert parsed.subject=="kettle current sensor"
    assert facts.follow_up("And yesterday?",parsed) is None
    assert facts.follow_up(asked,facts.requested("How long was the heating on yesterday?")) is None


@pytest.mark.parametrize("asked", [
    "How many amps is the house using?", "What is the current sensor reading?",
    "What is the kettle current sensor reading tomorrow?", "What was the kettle current sensor reading yesterday?",
    "Set the kettle current sensor to five", "Don't tell me the kettle current sensor reading",
    "What is the reading from the kettle current sensor and another current sensor?",
    "How much power is the kettle drawing?", "What's the kettle power sensor reading?",
])
def test_unknown_general_and_action_questions_not_captured(asked):
    parsed=facts.requested(asked)
    assert parsed is None or parsed.kind!="named_current"


@pytest.mark.parametrize(("value","unit","attrs","expected"),[
    (2640,"mA",{},ANSWER),(0,"A",{},"The named sensor last reported electrical current of 0 amperes."),
    (-2.64,"A",{},"The named sensor last reported electrical current of -2.64 amperes."),
    (2.64,"W",{},UNAVAILABLE),(2.64,"kWh",{},UNAVAILABLE),(2.64,None,{},UNAVAILABLE),
    ("nan","A",{},UNAVAILABLE),("unavailable","A",{},UNAVAILABLE),("unknown","A",{},UNAVAILABLE),
    (2.64,"A",{"restored":True},UNAVAILABLE),(2.64,"A",{"assumed_state":True},ACCESS),
    (2.64,"A",{"classification":"power"},ACCESS),
])
async def test_measurement_unit_class_and_report_verified(hass,setup_current,value,unit,attrs,expected):
    t=setup_current
    report(hass,value,unit=unit,**attrs)
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==expected
    t.provider.assert_not_awaited()


async def test_permission_scope_staleness_and_ambiguity(hass,setup_current,freezer,hass_read_only_user,monkeypatch,registered_speaker):
    t=setup_current
    freezer.tick(timedelta(minutes=6))
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==UNAVAILABLE
    report(hass)
    async_expose_entity(hass,"conversation",SENSOR,False)
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==ACCESS
    async_expose_entity(hass,"conversation",SENSOR,True)
    other="sensor.other_current"
    sensor(hass,other,name="Kettle current sensor",expose=False)
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==ACCESS
    entity_registry.async_get(hass).async_remove(other)
    t.rt.profiles.for_area=lambda _:{"private":True}
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==ACCESS
    t.rt.profiles.for_area=lambda _:None
    permission=type(hass_read_only_user.permissions)
    original=permission.check_entity
    monkeypatch.setattr(permission,"check_entity",lambda self,entity,policy: False if entity==SENSOR else original(self,entity,policy))
    said,_,_=await t.turn(QUESTION,context=Context(user_id=hass_read_only_user.id))
    assert said==ACCESS
    t.rt.speech.guest_mode=True
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said=="I can't share that current reading here."
    t.rt.speech.guest_mode=False
    said,_,_=await t.turn(QUESTION,context=Context())
    assert said=="Please sign in to Home Assistant to check that current sensor."
    dev,satellite,_=registered_speaker
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    from freezegun import api as frozen_time
    timings=[]
    for _ in range(3):
        before=frozen_time.real_perf_counter()
        said,listen,_=await t.turn(QUESTION,context=Context(),device=dev,satellite=satellite)
        timings.append((frozen_time.real_perf_counter()-before)*1000)
        assert said==ANSWER and not listen
    t.provider.assert_not_awaited()
    assert not calls and not t.actions
    stop()
    print(f"Named electrical current actual Assist median {median(timings):.1f}ms, zero model/service calls")


async def test_conflicting_class_not_assumed(hass,setup_current):
    t=setup_current
    entity_registry.async_get(hass).async_update_entity(SENSOR,device_class="power")
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==UNAVAILABLE
    t.provider.assert_not_awaited()


async def test_unknown_and_disabled_fact_use_existing_route(setup_current):
    t=setup_current
    said,_,_=await t.turn("What's the unknown current sensor reading?","Existing provider response.",context=t.context)
    assert said=="Existing provider response."
    t.provider.assert_awaited_once()
    t.rt.options["household_facts"]=False
    said,_,_=await t.turn(QUESTION,"Existing provider response.",context=t.context)
    assert said=="Existing provider response."
    t.provider.assert_awaited_once()


async def test_current_reading_refresh_followup_reads_again_not_provider(hass, setup_current):
    t = setup_current
    said, _, cid = await t.turn(QUESTION, context=t.context)
    assert said == ANSWER
    report(hass, 1.25)
    said, _, cid = await t.turn("And now?", "The model was asked.", context=t.context, cid=cid)
    assert said == "The named sensor last reported electrical current of 1.25 amperes."
    t.provider.assert_not_awaited()
    report(hass, "unavailable")
    said, _, _ = await t.turn("What about now?", "The model was asked.", context=t.context, cid=cid)
    assert said == UNAVAILABLE
    t.provider.assert_not_awaited()
    assert not t.actions


@pytest.mark.parametrize("interruption", ["other_speaker", "expired", "new_question", "disclosed_no_longer"])
async def test_current_refresh_followup_keeps_existing_owner_recency_and_privacy(hass, setup_current, freezer, interruption):
    t = setup_current
    _, _, cid = await t.turn(QUESTION, context=t.context)
    report(hass, 9.87)
    device = "test_speaker"
    if interruption == "other_speaker":
        device = "other_speaker"
    elif interruption == "expired":
        freezer.tick(timedelta(minutes=3))
        report(hass, 9.87)
    elif interruption == "new_question":
        _, _, cid = await t.turn("Tell me a joke", "A joke.", context=t.context, cid=cid)
    elif interruption == "disclosed_no_longer":
        async_expose_entity(hass, "conversation", SENSOR, False)
    said, _, _ = await t.turn("And now?", "Please ask the complete question.", context=t.context, cid=cid, device=device)
    assert "9.87" not in said and not t.actions
    if interruption == "disclosed_no_longer":
        assert said == ACCESS
        t.provider.assert_not_awaited()
    else:
        # The ordinary route can ask for clarification locally or via the
        # provider; only the stale/foreign sensor evidence must not carry.
        assert said and "amperes" not in said
