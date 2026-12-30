"""Appliance voice reports use current registered source and observed finish evidence."""
from datetime import timedelta
from statistics import median
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from freezegun import api as frozen_time
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.util import dt as dt_util

from tests.test_guarded_command_reply import assist  # noqa: F401

ENTITY="sensor.washing_machine_power"
NAME="Washing machine"
QUESTION="Has the washing machine finished?"
WHEN="When did the washing machine last finish?"
UNVERIFIED="I don't have a recent usable activity report for that appliance."
ACCESS="I can't identify one authorised appliance for that request."
NO_FINISH="I don't have a verified recorded finish time for that appliance."


def register(hass,entity=ENTITY,name=NAME,exposed=True):
    reg=entity_registry.async_get(hass)
    entry=reg.async_get_or_create("sensor","test",entity,suggested_object_id=entity.split(".")[1],original_device_class="power")
    async_expose_entity(hass,"conversation",entry.entity_id,exposed)
    return entry

async def report(hass,watts,entity=ENTITY,name=NAME,unit="W",**attrs):
    hass.states.async_set(entity,str(watts),{"friendly_name":name+" power","device_class":"power","unit_of_measurement":unit,**attrs})
    await hass.async_block_till_done()


@pytest.fixture
async def setup_washer(hass,assist,hass_admin_user,freezer):
    turn,provider,actions,_,_,rt=assist
    rt.options.update(instant_answers=True,appliances=[ENTITY],appliance_announce=False)
    register(hass)
    await report(hass,0)
    freezer.tick(timedelta(seconds=5))
    await report(hass,150)
    assert ENTITY in rt.appliances.running
    return SimpleNamespace(turn=turn,provider=provider,actions=actions,rt=rt,context=Context(user_id=hass_admin_user.id))


async def test_real_assist_does_not_claim_unavailable_or_unexposed_running(hass,setup_washer,freezer):
    h=setup_washer
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    times=[]
    for q in (QUESTION,"Is the washing machine still running?","Is the washing machine done?"):
        start=frozen_time.real_perf_counter()
        said,listen,_=await h.turn(q,context=h.context)
        times.append((frozen_time.real_perf_counter()-start)*1000)
        assert said.startswith("The washing machine is still running") and not listen
    freezer.tick(timedelta(minutes=10))
    await report(hass,"unavailable")
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==UNVERIFIED and ENTITY in h.rt.appliances.running
    async_expose_entity(hass,"conversation",ENTITY,False)
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==ACCESS
    assert not calls and not h.actions
    h.provider.assert_not_awaited()
    stop()
    print(f"Appliance actual mocked Assist median {median(times):.1f}ms; zero model/service calls")


@pytest.mark.parametrize(("value","unit","attrs"),[
    ("unknown","W",{}),("nan","W",{}),(-1,"W",{}),(150,"kWh",{}),
    (150,"W",{"restored":True}),(150,"W",{"assumed_state":True}),
])
async def test_unusable_current_report(hass,setup_washer,value,unit,attrs):
    h=setup_washer
    await report(hass,value,unit=unit,**attrs)
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==UNVERIFIED
    h.provider.assert_not_awaited()


async def test_low_power_is_not_completed_run_and_history_remains_separate(hass,setup_washer,freezer):
    h=setup_washer
    freezer.tick(timedelta(minutes=8))
    await report(hass,0)
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said=="The washing machine last reported low power, but I can't confirm it's finished."
    said,_,_=await h.turn(WHEN,context=h.context)
    assert said==NO_FINISH
    ended=dt_util.as_local(dt_util.utcnow())
    freezer.tick(timedelta(seconds=31))
    h.rt.appliances._tick(dt_util.utcnow())
    await hass.async_block_till_done()
    assert ENTITY not in h.rt.appliances.running
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==f"The washing machine last reported low power. It last finished at {ended:%H:%M} today."
    said,_,_=await h.turn(WHEN,context=h.context)
    assert said==f"The washing machine last finished at {ended:%H:%M} today."
    freezer.tick(timedelta(minutes=3))
    await report(hass,150)
    said,_,_=await h.turn(WHEN,context=h.context)
    assert said==f"The washing machine last finished at {ended:%H:%M} today."  # previous verified run
    h.provider.assert_not_awaited()


async def test_lost_continuity_never_creates_verified_finish(hass,setup_washer,freezer):
    h=setup_washer
    freezer.tick(timedelta(minutes=8))
    await report(hass,"unavailable")
    freezer.tick(timedelta(minutes=2))
    await report(hass,0)
    freezer.tick(timedelta(seconds=31))
    h.rt.appliances._tick(dt_util.utcnow())
    await hass.async_block_till_done()
    said,_,_=await h.turn(WHEN,context=h.context)
    assert said==NO_FINISH
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said=="The washing machine last reported low power, but I can't confirm it's finished."
    h.provider.assert_not_awaited()


async def test_stale_ambiguous_private_and_permission_denied(hass,setup_washer,freezer):
    h=setup_washer
    freezer.tick(timedelta(minutes=16))
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==UNVERIFIED
    await report(hass,150)
    other="sensor.other_washing_machine_power"
    register(hass,other,exposed=False)
    await report(hass,50,other)
    h.rt.options["appliances"]=[ENTITY,other]
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==ACCESS
    h.rt.options["appliances"]=[ENTITY]
    area=area_registry.async_get(hass).async_get_or_create("Utility room")
    entity_registry.async_get(hass).async_update_entity(ENTITY,area_id=area.id)
    h.rt.profiles.for_area=lambda a: {"private":True} if a==area.id else None
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==ACCESS
    h.rt.profiles.for_area=lambda _:None
    from homeassistant.auth.permissions.const import POLICY_READ
    user=await hass.auth.async_get_user(h.context.user_id)
    with patch.object(type(user.permissions),"check_entity",autospec=True,
                      side_effect=lambda _self,eid,policy:eid!=ENTITY if policy==POLICY_READ else True):
        said,_,_=await h.turn(QUESTION,context=h.context)
        assert said==ACCESS
    h.provider.assert_not_awaited()
    await h.turn("Has the film finished?","Model answered.",context=h.context)
    h.provider.assert_awaited()


async def test_registered_source_change_and_uncertain_start_do_not_inherit_history(hass,setup_washer):
    h=setup_washer
    original=h.rt.appliances.history_sources[ENTITY]
    h.rt.appliances.history_sources[ENTITY]="0"*64
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==UNVERIFIED
    said,_,_=await h.turn(WHEN,context=h.context)
    assert said==NO_FINISH
    h.rt.appliances.history_sources[ENTITY]=original
    h.rt.appliances._uncertain_run.add(ENTITY)
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said=="The washing machine last reported activity, but I can't verify when this run started."
    h.provider.assert_not_awaited()


async def test_status_sensor_pause_or_unknown_is_not_guessed_as_running(hass,setup_washer,freezer):
    h=setup_washer
    entity="sensor.dishwasher_status"
    reg=entity_registry.async_get(hass)
    reg.async_get_or_create("sensor","test",entity,suggested_object_id="dishwasher_status")
    async_expose_entity(hass,"conversation",entity,True)
    h.rt.options["appliances"]=[entity]
    attrs={"friendly_name":"Dishwasher status"}
    hass.states.async_set(entity,"idle",attrs)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=5))
    hass.states.async_set(entity,"running",attrs)
    await hass.async_block_till_done()
    q="Has the dishwasher finished?"
    said,_,_=await h.turn(q,context=h.context)
    assert said.startswith("The dishwasher is still running")
    freezer.tick(timedelta(minutes=2))
    hass.states.async_set(entity,"paused",attrs)
    await hass.async_block_till_done()
    said,_,_=await h.turn(q,context=h.context)
    assert said=="The dishwasher last reported being paused. I can't confirm it's finished."
    hass.states.async_set(entity,"custom unknown action",attrs)
    await hass.async_block_till_done()
    said,_,_=await h.turn(q,context=h.context)
    assert said==UNVERIFIED
    h.provider.assert_not_awaited()
