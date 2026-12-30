"""Exact named humidity sensor: no room substitution, no model or service call."""
from datetime import timedelta
from statistics import median
from time import perf_counter
from types import SimpleNamespace

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry

from custom_components.sentient import household_facts as facts
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

SENSOR="sensor.pantry_humidity"
QUESTION="What's the pantry humidity sensor reading?"
ANSWER="The named sensor last reported relative humidity of 53.4 per cent."
ACCESS="I can't identify one authorised humidity sensor for that request."
UNAVAILABLE="I don't have a recent usable humidity report for that sensor."


def sensor(hass, entity=SENSOR, name="Pantry humidity", *, expose=True, classification="humidity"):
    registry=entity_registry.async_get(hass)
    room=area_registry.async_get(hass).async_get_or_create("Kitchen")
    entry=registry.async_get_or_create("sensor","test",entity,suggested_object_id=entity.split(".")[1],
                                       original_name=name,original_device_class=classification)
    registry.async_update_entity(entry.entity_id,area_id=room.id)
    async_expose_entity(hass,"conversation",entry.entity_id,expose)
    return entry


def report(hass, value=53.4, *, entity=SENSOR, name="Pantry humidity", unit="%", classification="humidity", **attrs):
    hass.states.async_set(entity,str(value),{"friendly_name":name,"device_class":classification,"unit_of_measurement":unit,**attrs})


@pytest.fixture
async def setup_humidity(hass,assist,hass_admin_user):
    turn,provider,actions,_,_,rt=assist
    rt.options.update(instant_answers=True,household_facts=True,history_from_speakers=True)
    sensor(hass)
    report(hass)
    return SimpleNamespace(turn=turn,provider=provider,actions=actions,rt=rt,context=Context(user_id=hass_admin_user.id))


async def test_actual_named_sensor_query_needs_no_provider(hass,setup_humidity):
    t=setup_humidity
    said,listen,_=await t.turn(QUESTION,"The model guessed 80 per cent.",context=t.context)
    assert said==ANSWER and not listen
    t.provider.assert_not_awaited()


@pytest.mark.parametrize("asked",[
    QUESTION,"What's the current humidity reading from the pantry humidity sensor?",
    "What is the humidity of the pantry humidity sensor?", "What is the reading from the pantry humidity sensor?",
    "What humidity is the pantry humidity sensor reporting now?",
])
def test_exact_sensor_requests(asked):
    parsed=facts.requested(asked)
    assert parsed and parsed.kind=="named_humidity" and parsed.current and parsed.subject=="pantry humidity sensor"
    assert facts.follow_up("And yesterday?",parsed) is None
    assert facts.follow_up("And the bedroom?",parsed) is None
    assert facts.follow_up(asked,facts.requested("How long was the heating on yesterday?")) is None


@pytest.mark.parametrize("asked",[
    "What is the humidity in the kitchen?", "What is the humidity of the kitchen?",
    "What's the kitchen humidity reading?", "What was the pantry humidity sensor reading yesterday?",
    "What is the pantry humidity sensor reading tomorrow?", "What is the humidity reading from it?",
    "What is the humidity reading from the sensor?", "Turn the humidifier up",
    "What is the humidity reading from the pantry humidity sensor and bedroom sensor?",
    "Don't tell me what the pantry humidity sensor is reading",
])
def test_room_or_nonspecific_questions_and_commands_not_captured(asked):
    parsed=facts.requested(asked)
    assert parsed is None or parsed.kind!="named_humidity"


@pytest.mark.parametrize(("value","unit","attrs","expected"),[
    (0,"% ",{} ,UNAVAILABLE),(0,"%",{},"The named sensor last reported relative humidity of 0 per cent."),
    (100,"%",{},"The named sensor last reported relative humidity of 100 per cent."),
    (101,"%",{},UNAVAILABLE),(-1,"%",{},UNAVAILABLE),("nan","%",{},UNAVAILABLE),
    ("unavailable","%",{},UNAVAILABLE),("unknown","%",{},UNAVAILABLE), (53.4,"g/m³",{},UNAVAILABLE),
    (53.4,None,{},UNAVAILABLE),(53.4,"%",{"restored":True},UNAVAILABLE),
    (53.4,"%",{"assumed_state":True},ACCESS),
    (53.4,"%",{"classification":"temperature"},ACCESS),
])
async def test_measurement_unit_class_and_report_verified(hass,setup_humidity,value,unit,attrs,expected):
    t=setup_humidity
    report(hass,value,unit=unit,**attrs)
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==expected
    t.provider.assert_not_awaited()


async def test_room_selected_source_not_bypassed_and_sensor_is_explicit(hass,setup_humidity,registered_speaker):
    t=setup_humidity
    selected="sensor.kitchen_humidity"
    sensor(hass,selected,name="Kitchen humidity",expose=False)
    report(hass,80,entity=selected,name="Kitchen humidity")
    area=area_registry.async_get(hass).async_get_or_create("Kitchen")
    area_registry.async_get(hass).async_update(area.id,humidity_entity_id=selected)
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    said,_,_=await t.turn("What is the humidity in the kitchen?",context=t.context)
    assert said=="I don't have a usable humidity reading for that room right now."
    timings=[]
    for _ in range(3):
        before=perf_counter()
        said,listen,_=await t.turn(QUESTION,context=t.context)
        timings.append((perf_counter()-before)*1000)
        assert said==ANSWER and not listen
    said,_,_=await t.turn("What's the kitchen humidity sensor reading?",context=t.context)
    assert said==ACCESS
    dev,satellite,_=registered_speaker
    said,_,_=await t.turn(QUESTION,context=Context(),device=dev,satellite=satellite)
    assert said==ANSWER
    t.provider.assert_not_awaited()
    assert not calls and not t.actions
    stop()
    print(f"Named humidity actual Assist median {median(timings):.1f}ms, zero model/service calls")


async def test_sensor_freshness_and_scope_refusal_local(hass,setup_humidity,freezer,hass_read_only_user,monkeypatch):
    t=setup_humidity
    freezer.tick(timedelta(minutes=31))
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==UNAVAILABLE
    report(hass)
    async_expose_entity(hass,"conversation",SENSOR,False)
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==ACCESS
    async_expose_entity(hass,"conversation",SENSOR,True)
    # Hidden, missing state duplicate still collides after suffix normalisation.
    other="sensor.other_humidity"
    sensor(hass,other,name="Pantry humidity sensor",expose=False)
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
    assert said=="I can't share that humidity reading here."
    t.rt.speech.guest_mode=False
    said,_,_=await t.turn(QUESTION,context=Context())
    assert said=="Please sign in to Home Assistant to check that humidity sensor."
    t.provider.assert_not_awaited()


async def test_sensor_class_override_cannot_turn_other_percentage_into_humidity(hass,setup_humidity):
    t=setup_humidity
    # A conflicting registered original class cannot be overridden by a
    # plausible-looking live "%" report.
    reg=entity_registry.async_get(hass)
    reg.async_update_entity(SENSOR,device_class="battery")
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==UNAVAILABLE
    t.provider.assert_not_awaited()


async def test_unknown_and_disabled_fact_use_existing_route(setup_humidity):
    t=setup_humidity
    said,_,_=await t.turn("What's the unknown humidity sensor reading?","Existing provider response.",context=t.context)
    assert said=="Existing provider response."
    t.provider.assert_awaited_once()
    t.rt.options["household_facts"]=False
    said,_,_=await t.turn(QUESTION,"Existing provider response.",context=t.context)
    assert said=="Existing provider response."
    t.provider.assert_awaited_once()
