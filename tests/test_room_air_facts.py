"""Current room air concentration facts through the actual Assist route."""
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

from custom_components.sentient import household_facts as facts, room_air_facts as air
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

CO2 = "sensor.hallway_co2"
PM = "sensor.hallway_pm25"
VOC = "sensor.hallway_tvoc"
QUESTION = "What's the CO₂ level in the hallway?"
PM_QUESTION = "What's the PM2.5 concentration in the hallway?"
BOTH = "What are the carbon dioxide and PM2.5 readings in the hallway?"
CO2_ANSWER = ("The sensor last reported carbon dioxide at 850 parts per million. "
              "I can't verify whether it measures carbon dioxide directly.")
PM_ANSWER = "The sensor last reported PM2.5 at 12.5 micrograms per cubic metre."


def sensor(hass, room, device, entity, kind, *, expose=True, name=None, hidden=False):
    reg = entity_registry.async_get(hass)
    entry = reg.async_get_or_create("sensor","test",entity,suggested_object_id=entity.split(".")[1],
                                   device_id=device.id,original_name=name,original_device_class=kind)
    reg.async_update_entity(entry.entity_id, area_id=room.id)
    if hidden:
        reg.async_update_entity(entry.entity_id,hidden_by=entity_registry.RegistryEntryHider.USER)
    async_expose_entity(hass,"conversation",entry.entity_id,expose)
    return entry


def report(hass, entity, kind, value, unit, **attrs):
    hass.states.async_set(entity,str(value),{"device_class":kind,"unit_of_measurement":unit,**attrs})


@pytest.fixture
async def setup_air(hass, assist, hass_admin_user):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(household_facts=True, instant_answers=True, history_from_speakers=True)
    room = area_registry.async_get(hass).async_get_or_create("Hallway")
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    dr = device_registry.async_get(hass)
    sensor_device = dr.async_get_or_create(config_entry_id=entry.entry_id,identifiers={("test","air")},name="Air sensor")
    dr.async_update_device(sensor_device.id,area_id=room.id)
    sensor(hass,room,sensor_device,CO2,"carbon_dioxide")
    sensor(hass,room,sensor_device,PM,"pm25")
    report(hass,CO2,"carbon_dioxide",850,"ppm")
    report(hass,PM,"pm25",12.5,"μg/m³")
    return SimpleNamespace(turn=turn,provider=provider,actions=actions,rt=rt,room=room,device=sensor_device,
                           context=Context(user_id=hass_admin_user.id))


@pytest.mark.parametrize(("question","measure"), [
    (QUESTION,"co2"), ("How much carbon dioxide is in the hallway now?","co2"),
    ("What's the current CO2 reading in the hallway?","co2"), (PM_QUESTION,"pm25"),
    ("What's the PM two point five level in the hallway?","pm25"),
    ("What's the PM 2 point 5 reading in the hallway?","pm25"),
    (BOTH,"both"), ("What are the PM2.5 and CO2 levels in the hallway?","both"),
])
def test_exact_air_reading_parser(question,measure):
    query = facts.requested(question)
    assert query and query.kind=="room_air" and query.subject=="hallway" and query.change==measure and query.current
    assert facts.follow_up("And yesterday?",query) is None
    prior = facts.requested("How many times did the back door open yesterday?")
    assert facts.follow_up(question,prior) is None


@pytest.mark.parametrize("question",[
    "Is the air quality good in the hallway?", "Is the CO2 in the hallway unsafe?",
    "What's the CO2 in the hallway yesterday?", "What will the PM2.5 in the hallway be tomorrow?",
    "Don't tell me how much CO2 is in the hallway", "What's the carbon dioxide in the hallway and switch on the purifier?",
    "What's the CO2 in the hallway or kitchen?", "What's the CO2 here?", "What's the CO2 outside?",
    "How much CO2 did the hallway have before dinner?", "What's the PM10 in the hallway?",
    "What's the CO2 in the hallway tomorrow?", "What's the average CO2 in the hallway?",
])
def test_parser_does_not_intercept_health_forecast_group_negation_or_commands(question):
    assert facts.requested(question) is None


async def test_local_air_readings_actual_assist_no_model_or_actions(hass, setup_air, registered_speaker):
    h=setup_air
    events=[]
    unsubscribe=hass.bus.async_listen(EVENT_CALL_SERVICE,events.append)
    samples=[]
    for question,expected in ((QUESTION,CO2_ANSWER),("How much carbon dioxide is in the hallway now?",CO2_ANSWER),
                              (PM_QUESTION,PM_ANSWER),(BOTH,CO2_ANSWER+" "+PM_ANSWER)):
        start=perf_counter()
        reply,listen,_=await h.turn(question,context=h.context)
        samples.append((perf_counter()-start)*1000)
        assert reply==expected and not listen
    device,sat,_=registered_speaker
    reply,_,_=await h.turn(BOTH,context=Context(),device=device,satellite=sat)
    assert reply==CO2_ANSWER+" "+PM_ANSWER
    assert not events and not h.actions
    h.provider.assert_not_awaited()
    print(f"Room air actual mocked Assist median: {median(samples):.1f}ms; model calls 0")
    unsubscribe()
    await h.turn("How much carbon dioxide is in the atmosphere?", "Model answered.",context=h.context)
    h.provider.assert_awaited()
    h.provider.reset_mock()
    h.rt.options["household_facts"]=False
    await h.turn(QUESTION,"Model answered.",context=h.context)
    h.provider.assert_awaited()


async def test_partial_readings_bad_units_and_stale_are_not_invented(hass,setup_air,freezer):
    h=setup_air
    for value,unit,attrs in (
        ("unknown","ppm",{}),("nan","ppm",{}),(-2,"ppm",{}),(850,"ppb",{}),
        (850,None,{}),(850,"ppm",{"restored":True}),(850,"ppm",{"assumed_state":True}),
        (1e9,"ppm",{}),
    ):
        report(hass,CO2,"carbon_dioxide",value,unit,**attrs)
        reply,_,_=await h.turn(BOTH,context=h.context)
        assert reply==air._UNAVAILABLE["co2"]+" "+PM_ANSWER
        h.provider.assert_not_awaited()
    report(hass,CO2,"carbon_dioxide",850,"ppm")
    for value,unit in ((12.5,"mg/m³"),("inf","μg/m³"),(-1,"μg/m³")):
        report(hass,PM,"pm25",value,unit)
        reply,_,_=await h.turn(BOTH,context=h.context)
        assert reply==CO2_ANSWER+" "+air._UNAVAILABLE["pm25"]
        h.provider.assert_not_awaited()
    report(hass,PM,"pm25",12.5,"µg/m³")
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==CO2_ANSWER+" "+PM_ANSWER
    freezer.tick(timedelta(minutes=11))
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==air._UNAVAILABLE["co2"]+" "+air._UNAVAILABLE["pm25"]


async def test_selected_scope_and_hidden_unavailable_duplicates(hass, setup_air):
    h=setup_air
    other="sensor.hallway_co2_other"
    sensor(hass,h.room,h.device,other,"carbon_dioxide",expose=False,hidden=True)
    # Registered duplicate even without a live value prevents selecting one.
    reply,_,_=await h.turn(QUESTION,context=h.context)
    assert reply==air._UNAVAILABLE["co2"]
    h.rt.options["air_sensors"]=[CO2,PM]
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==CO2_ANSWER+" "+PM_ANSWER
    h.rt.options["air_sensors"]=[other,PM]
    report(hass,other,"carbon_dioxide",1400,"ppm")
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==air._UNAVAILABLE["co2"]+" "+PM_ANSWER
    h.rt.options["air_sensors"]=[CO2,other,PM]
    reply,_,_=await h.turn(QUESTION,context=h.context)
    assert reply==air._UNAVAILABLE["co2"]
    h.rt.options["air_sensors"]=["sensor.removed",PM]
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==air._UNAVAILABLE["co2"]+" "+air._UNAVAILABLE["pm25"]
    h.provider.assert_not_awaited()


async def test_eco2_metadata_and_accessible_voc_proxy_do_not_claim_concentration(hass, setup_air):
    h=setup_air
    report(hass,CO2,"carbon_dioxide",850,"ppm",friendly_name="Hallway eCO2")
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==air._PROXY+" "+PM_ANSWER and "850" not in reply
    report(hass,CO2,"carbon_dioxide",850,"ppm",estimated=True)
    reply,_,_=await h.turn(QUESTION,context=h.context)
    assert reply==air._PROXY
    report(hass,CO2,"carbon_dioxide",850,"ppm")
    sensor(hass,h.room,h.device,VOC,"volatile_organic_compounds_parts",expose=False)
    report(hass,VOC,"volatile_organic_compounds_parts",450,"ppb")
    reply,_,_=await h.turn(QUESTION,context=h.context)
    assert reply==CO2_ANSWER  # no hidden VOC value or inferred proxy
    async_expose_entity(hass,"conversation",VOC,True)
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==air._PROXY+" "+PM_ANSWER and "850" not in reply and "450" not in reply
    report(hass,VOC,"volatile_organic_compounds_parts",450,"ppm")
    reply,_,_=await h.turn(QUESTION,context=h.context)
    assert reply==CO2_ANSWER  # no trusted numeric proxy from wrong units
    h.provider.assert_not_awaited()


async def test_air_facts_use_permissions_exposure_and_private_area(hass,setup_air):
    h=setup_air
    from homeassistant.auth.permissions.const import POLICY_READ
    user=await hass.auth.async_get_user(h.context.user_id)
    with patch.object(type(user.permissions),"check_entity",autospec=True,
                      side_effect=lambda _self,eid,policy: eid!=CO2 if policy==POLICY_READ else True):
        reply,_,_=await h.turn(BOTH,context=h.context)
        assert reply==air._UNAVAILABLE["co2"]+" "+PM_ANSWER
    async_expose_entity(hass,"conversation",PM,False)
    reply,_,_=await h.turn(PM_QUESTION,context=h.context)
    assert reply==air._UNAVAILABLE["pm25"]
    h.rt.profiles.for_area=lambda area: {"private":True} if area==h.room.id else None
    reply,_,_=await h.turn(BOTH,context=h.context)
    assert reply==air._AMBIGUOUS_ROOM
    h.rt.profiles.for_area=lambda _:None
    h.rt.speech.guest_mode=True
    query=facts.requested(BOTH)
    assert await facts.async_answer(hass,h.rt,query,h.context) is None
    h.provider.assert_not_awaited()
