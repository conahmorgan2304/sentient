"""Exact completion estimates through actual Assist with observed-source evidence."""
from datetime import timedelta
from statistics import median

import pytest
from freezegun import api as frozen_time
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.util import dt as dt_util

from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_appliance_voice import ENTITY, setup_washer, register, report  # noqa: F401

ASK="When will the washing machine finish?"
LEFT="How long until the washing machine finishes?"
NO_ETA="I don't have a reliable completion estimate for that appliance."


def seed_observed(h):
    app=h.rt.appliances
    # Fixture represents three prior uninterrupted, same-source durations.
    # The current run is genuinely observed by setup_washer through HA states.
    assert app.history_sources[ENTITY]==app._source(ENTITY)
    app.runs[ENTITY]=[30.0,40.0,50.0]
    app.history_legacy[ENTITY]={"runs":0,"errors":0}
    assert app.duration_samples(ENTITY)==[30,40,50]
    return app


@pytest.mark.parametrize("asked",[ASK,LEFT])
async def test_known_current_completion_estimate_needs_no_cloud(setup_washer,asked):
    h=setup_washer
    seed_observed(h)
    said,listen,_=await h.turn(asked,"The model guessed 90 minutes.",context=h.context)
    assert "3 comparable verified runs" in said and "40 minutes" in said and not listen
    h.provider.assert_not_awaited()


async def test_expected_completion_uses_same_observed_forecast_without_learning_or_actions(setup_washer,hass,freezer):
    h=setup_washer
    app=seed_observed(h)
    start=dt_util.parse_datetime(app.running[ENTITY])
    finish=dt_util.as_local(start+timedelta(minutes=40))
    before=[*app.runs[ENTITY]]
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    times=[]
    for question in (ASK,LEFT,"How long has the washing machine got left?",
                     "How much time does the washing machine have left?",
                     "How much longer will the washing machine take?"):
        t=frozen_time.real_perf_counter()
        said,listen,_=await h.turn(question,context=h.context)
        times.append((frozen_time.real_perf_counter()-t)*1000)
        assert "3 comparable verified runs" in said and "40 minutes" in said
        assert f"at {finish:%H:%M}" in said and not listen
    assert app.runs[ENTITY]==before
    assert not calls and not h.actions
    h.provider.assert_not_awaited()
    stop()
    print(f"Appliance ETA actual Assist median {median(times):.1f} ms; no model/service calls")


@pytest.mark.parametrize("problem",["learning","legacy","uncertain","stale","unavailable","low_power",
                                     "restored","wrong_units","rebound","invalid_start","overrun"])
async def test_no_estimate_without_fresh_continuous_verified_comparable_runs(hass,setup_washer,freezer,problem):
    h=setup_washer
    app=seed_observed(h)
    if problem=="learning":
        app.runs[ENTITY]=[30,40]
    elif problem=="legacy":
        app.history_legacy[ENTITY]["runs"]=3
    elif problem=="uncertain":
        app._uncertain_run.add(ENTITY)
    elif problem=="stale":
        freezer.tick(timedelta(minutes=16))
    elif problem=="unavailable":
        await report(hass,"unavailable")
    elif problem=="low_power":
        freezer.tick(timedelta(minutes=5))
        await report(hass,0)
    elif problem=="restored":
        await report(hass,150,restored=True)
    elif problem=="wrong_units":
        await report(hass,150,unit="kWh")
    elif problem=="rebound":
        app.history_sources[ENTITY]="0"*64
    elif problem=="invalid_start":
        app.running[ENTITY]="not a timestamp"
    elif problem=="overrun":
        # Keep genuine current reports fresh, but only two of the recorded
        # samples remain longer than this 35-minute current run.
        for _ in range(7):
            freezer.tick(timedelta(minutes=5))
            await report(hass,150)
        assert app.voice_evidence(ENTITY)["start_verified"]
    said,_,_=await h.turn(ASK,context=h.context)
    assert said==NO_ETA
    h.provider.assert_not_awaited()


async def test_estimate_scope_never_substitutes_missing_or_hidden_configured_source(hass,setup_washer):
    h=setup_washer
    seed_observed(h)
    other="sensor.other_washing_machine_power"
    register(hass,other,exposed=False)
    # Registry label persists even if a configured appliance has no state.
    from homeassistant.helpers import entity_registry
    entity_registry.async_get(hass).async_update_entity(other,name="Washing machine")
    h.rt.options["appliances"]=[ENTITY,other]
    said,_,_=await h.turn(ASK,context=h.context)
    assert said=="I can't identify one authorised appliance for that request."
    h.rt.options["appliances"]=[ENTITY]
    async_expose_entity(hass,"conversation",ENTITY,False)
    said,_,_=await h.turn(ASK,context=h.context)
    assert said=="I can't identify one authorised appliance for that request."
    async_expose_entity(hass,"conversation",ENTITY,True)
    h.rt.options["appliances"]=[other]
    said,_,_=await h.turn(ASK,context=h.context)
    assert said=="I can't identify one authorised appliance for that request."
    h.provider.assert_not_awaited()


async def test_overnight_estimate_labels_day_without_promising_exact_completion(setup_washer):
    h=setup_washer
    app=seed_observed(h)
    start=dt_util.as_local(dt_util.parse_datetime(app.running[ENTITY]))
    # Select durations that cross local midnight, independent of fixture clock.
    mins=(24*60-start.hour*60-start.minute)+30
    app.runs[ENTITY]=[mins-10,mins,mins+10]
    said,_,_=await h.turn(ASK,context=h.context)
    assert "estimate" in said and "tomorrow" in said and "3 comparable verified runs" in said
    h.provider.assert_not_awaited()


@pytest.mark.parametrize("asked",[
    "When will the film finish?", "When will it finish?",
    "How long until the washing machine and dishwasher finish?",
    "When will the washing machine not finish?", "Remind me when the washing machine finishes",
    "What time will the washing machine finish tomorrow?",
])
async def test_other_questions_and_commands_keep_existing_route(setup_washer,asked):
    h=setup_washer
    seed_observed(h)
    said,_,_=await h.turn(asked,"Existing provider response.",context=h.context)
    assert said=="Existing provider response."
    h.provider.assert_awaited_once()


async def test_three_actually_observed_cycles_supply_native_eta(hass,setup_washer,freezer):
    h=setup_washer
    app=h.rt.appliances
    # Drive real HA state changes through the normal lifecycle; no injected
    # history samples. Each completed run establishes its own duration.
    for length in (3,4,5):
        freezer.tick(timedelta(minutes=length))
        await report(hass,0)
        freezer.tick(timedelta(seconds=31))
        app._tick(dt_util.utcnow())
        await hass.async_block_till_done()
        assert ENTITY not in app.running
        freezer.tick(timedelta(seconds=5))
        await report(hass,150)
    assert app.duration_samples(ENTITY)==[3,4,5]
    said,listen,_=await h.turn(ASK,context=h.context)
    assert "3 comparable verified runs" in said and "4 minutes" in said and not listen
    h.provider.assert_not_awaited()


async def test_eta_area_and_account_permissions_are_checked_before_estimate(hass,setup_washer,hass_read_only_user,monkeypatch):
    from homeassistant.helpers import area_registry, entity_registry

    h=setup_washer
    app=seed_observed(h)
    area=area_registry.async_get(hass).async_get_or_create("Private utility room")
    entity_registry.async_get(hass).async_update_entity(ENTITY,area_id=area.id)
    h.rt.profiles.for_area=lambda a:{"private":True} if a==area.id else None
    said,_,_=await h.turn(ASK,context=h.context)
    assert said=="I can't identify one authorised appliance for that request."
    h.rt.profiles.for_area=lambda _:None
    permission=type(hass_read_only_user.permissions)
    original=permission.check_entity
    monkeypatch.setattr(permission,"check_entity",lambda self,entity,policy:False if entity==ENTITY else original(self,entity,policy))
    said,_,_=await h.turn(ASK,context=Context(user_id=hass_read_only_user.id))
    assert said=="I can't identify one authorised appliance for that request."
    h.provider.assert_not_awaited()
    assert app.runs[ENTITY]==[30,40,50]
