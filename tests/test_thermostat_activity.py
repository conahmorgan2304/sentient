"""Reported HVAC action through the real native Assist path, not its mode."""
from datetime import timedelta
from statistics import median
from time import perf_counter
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE

from custom_components.sentient import household_facts as facts
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401
from tests.test_thermostat_target import setup_target, thermostat, report, THERMOSTAT  # noqa: F401

QUESTION = "Is the heating actually heating right now?"
ROOM = "Is the heating in the kitchen currently heating?"
NAMED = "Is the kitchen heater actively heating?"
HEATING = "The thermostat last reported actively heating."
IDLE = "The thermostat last reported being idle, not actively heating."
UNAVAILABLE = "I don't have a recent usable heating activity report for that thermostat."
ACCESS = "I can't identify one authorised thermostat for that request."


@pytest.mark.parametrize("question", [
    QUESTION, ROOM, NAMED, "Is the boiler running?", "Is my thermostat heating now?",
    "Is the heating running at the moment?", "Is the heater really heating?",
])
def test_exact_activity_query(question):
    result=facts.requested(question)
    assert result and result.kind=="thermostat_activity" and result.current
    assert facts.follow_up("And yesterday?",result) is None
    assert facts.follow_up("And the bedroom?",result) is None
    prior=facts.requested("How long was the heating on yesterday?")
    assert facts.follow_up(question,prior) is None


@pytest.mark.parametrize("question", [
    "Is the heating on?", "Is the kitchen heater off?", "Is the washing machine running?",
    "Is the oven heating?", "Is the heating going to be running tomorrow?", "Is the heating running yesterday?",
    "Is the heating running and turn it off?", "Is the heating or the boiler running?",
    "Don't tell me if the heating is running", "Is the heating not running?", "Is it heating now?",
])
def test_leave_other_questions_for_existing_routes(question):
    assert facts.requested(question) is None


async def test_live_like_heat_cool_mode_and_reported_activity(hass, setup_target, registered_speaker):
    t=setup_target
    events=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,events.append)
    # Live climate uses heat_cool, a scalar target, and feature mask 405.
    report(hass,mode="heat_cool",target=15,supported_features=405,hvac_action="heating")
    times=[]
    for question in (QUESTION,ROOM,NAMED):
        start=perf_counter()
        said,listen,_=await t.turn(question,context=t.context)
        times.append((perf_counter()-start)*1000)
        assert said==HEATING and not listen
    device,satellite,_=registered_speaker
    said,_,_=await t.turn(QUESTION,context=Context(),device=device,satellite=satellite)
    assert said==HEATING
    report(hass,mode="heat_cool",target=15,supported_features=405,hvac_action="idle")
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==IDLE
    said,_,_=await t.turn("Is the kitchen heater on?",context=t.context)
    assert said=="Yes, the Kitchen heater is on."  # the mode question is unchanged
    said,_,_=await t.turn("What is the heating set to?",context=t.context)
    assert said=="The thermostat last reported a target of 15°C."
    assert not events and not t.actions
    t.provider.assert_not_awaited()
    print(f"Thermostat activity actual mocked Assist median {median(times):.1f}ms; 0 model/service calls")
    stop()
    t.rt.options["household_facts"]=False
    await t.turn(QUESTION,"Model answered.",context=t.context)
    t.provider.assert_awaited()


@pytest.mark.parametrize(("mode","action","expected"),[
    ("heat","heating",HEATING),("heat","idle",IDLE),("heat_cool","idle",IDLE),
    ("heat_cool","cooling","The thermostat last reported cooling, not heating."),
    ("auto","heating",HEATING),("heat","preheating","The thermostat last reported preheating. That doesn't confirm active heating."),
    ("off","off","The thermostat last reported its activity was off. Its mode is off."),
    ("heat_cool","off","The thermostat last reported its activity was off. Its mode is still enabled."),
    ("off","heating",UNAVAILABLE),("cool","heating",UNAVAILABLE),("heat","cooling",UNAVAILABLE),
    ("off","idle",UNAVAILABLE),("heat",None,UNAVAILABLE),("heat","unknown",UNAVAILABLE),
    ("heat","defrosting",UNAVAILABLE),("heat",["heating"],UNAVAILABLE),("unavailable","heating",UNAVAILABLE),
])
async def test_reported_mode_action_pairs(hass,setup_target,mode,action,expected):
    t=setup_target
    report(hass,mode=mode,hvac_action=action)
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==expected
    t.provider.assert_not_awaited()


async def test_no_inference_from_target_temperature_or_stale_restored_data(hass,setup_target,freezer):
    t=setup_target
    # Restored data is rejected as a reading. The shared source resolver
    # excludes assumed-state entities altogether, before any activity reading.
    for attrs,expected in (({"restored":True},UNAVAILABLE),({"assumed_state":True},ACCESS)):
        report(hass,mode="heat",target=25,hvac_action="heating",**attrs)
        said,_,_=await t.turn(QUESTION,context=t.context)
        assert said==expected
        t.provider.assert_not_awaited()
    report(hass,target=25)  # current temperature is below target, but no action
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==UNAVAILABLE
    report(hass,hvac_action="heating")
    freezer.tick(timedelta(minutes=31))
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==UNAVAILABLE
    t.provider.assert_not_awaited()


async def test_privacy_exposure_permission_and_ambiguity(hass,setup_target):
    t=setup_target
    report(hass,hvac_action="heating")
    async_expose_entity(hass,"conversation",THERMOSTAT,False)
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==ACCESS
    async_expose_entity(hass,"conversation",THERMOSTAT,True)
    from homeassistant.auth.permissions.const import POLICY_READ
    user=await hass.auth.async_get_user(t.context.user_id)
    with patch.object(type(user.permissions),"check_entity",autospec=True,
                      side_effect=lambda _self,eid,policy:eid!=THERMOSTAT if policy==POLICY_READ else True):
        said,_,_=await t.turn(QUESTION,context=t.context)
        assert said==ACCESS
    t.rt.profiles.for_area=lambda area: {"private":True} if area==t.area.id else None
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==ACCESS
    t.rt.profiles.for_area=lambda _:None
    other="climate.other_heater"
    thermostat(hass,other,t.area,"Kitchen heater",exposed=False,hidden=True)
    t.rt.options["heating_entities"]=[THERMOSTAT,other]
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said==ACCESS
    said,_,_=await t.turn(NAMED,context=t.context)
    assert said==ACCESS
    t.rt.options["heating_entities"]=[THERMOSTAT]
    t.rt.speech.guest_mode=True
    said,_,_=await t.turn(QUESTION,context=t.context)
    assert said=="I can't share that heating activity reading here."
    t.rt.speech.guest_mode=False
    said,_,_=await t.turn(QUESTION,context=Context())
    assert said=="Please sign in to Home Assistant to check that heating activity."
    t.provider.assert_not_awaited()
