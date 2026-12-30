"""Native battery questions and the read-only battery tool share authorised evidence."""
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, device_registry, entity_registry, llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.batteries import NO_REPORTS, UNVERIFIED
from tests.test_guarded_command_reply import assist  # noqa: F401

ENTITY="sensor.back_door_battery"
QUESTION="How much battery has the back door sensor got?"
TYPE="What type of battery does the back door sensor take?"
LOW="Any batteries running low?"


def battery(hass,eid=ENTITY,name="Back door Battery",value="5",*,hidden=False,device=None,exposed=False,**attrs):
    registry=entity_registry.async_get(hass)
    entry=registry.async_get_or_create("sensor","test",eid,suggested_object_id=eid.split(".")[1],
                                      original_device_class="battery",device_id=device)
    if hidden:
        registry.async_update_entity(entry.entity_id,hidden_by=entity_registry.RegistryEntryHider.USER)
    async_expose_entity(hass,"conversation",entry.entity_id,exposed)
    if value is not None:
        hass.states.async_set(entry.entity_id,value,{"device_class":"battery","unit_of_measurement":"%",
                                                   "friendly_name":name,**attrs})
    else:
        registry.async_update_entity(entry.entity_id,name=name)
    return entry


@pytest.fixture
async def setup_battery(hass,assist,hass_admin_user):
    turn,provider,actions,_,_,rt=assist
    rt.options.update(instant_answers=True,battery_threshold=20)
    ctx=Context(user_id=hass_admin_user.id)
    return SimpleNamespace(turn=turn,provider=provider,actions=actions,rt=rt,ctx=ctx)


async def tool(hass,ctx,name="back door"):
    api=await llm.async_get_api(hass,"sentient",llm.LLMContext(platform="test",context=ctx,language="en",assistant=None,device_id=None))
    return await api.async_call_tool(llm.ToolInput(tool_name="sentient_batteries",tool_args={"name":name}))


@pytest.mark.parametrize("problem",["private","private_device","hidden","disabled","denied","sensitive_alias"])
async def test_restricted_battery_not_revealed_in_native_or_tool(hass,setup_battery,problem):
    h=setup_battery
    area=area_registry.async_get(hass).async_get_or_create("Private room")
    if problem=="private_device":
        cfg=MockConfigEntry(domain="test")
        cfg.add_to_hass(hass)
        dr=device_registry.async_get(hass)
        device=dr.async_get_or_create(config_entry_id=cfg.entry_id,identifiers={("test","battery")},name="Door sensor")
        dr.async_update_device(device.id,area_id=area.id)
        battery(hass,device=device.id,battery_type="CR123")
        public=area_registry.async_get(hass).async_get_or_create("Hallway")
        entity_registry.async_get(hass).async_update_entity(ENTITY,area_id=public.id)
    else:
        battery(hass,hidden=problem=="hidden",battery_type="CR123")
    if problem in ("private","private_device"):
        if problem=="private":
            entity_registry.async_get(hass).async_update_entity(ENTITY,area_id=area.id)
        h.rt.profiles.for_area=lambda a: {"private":True} if a==area.id else None
    if problem=="disabled":
        entity_registry.async_get(hass).async_update_entity(ENTITY,disabled_by=entity_registry.RegistryEntryDisabler.USER)
        # Registry disable can remove a state's live value; the registered
        # source still resolves as known but unavailable.
    if problem=="sensitive_alias":
        entity_registry.async_get(hass).async_update_entity(ENTITY,aliases={"Access token"})
    from homeassistant.auth.permissions.const import POLICY_READ
    user=await hass.auth.async_get_user(h.ctx.user_id)
    denied=lambda _self,eid,policy:eid!=ENTITY if policy==POLICY_READ else True
    async def checks():
        for question in (QUESTION,TYPE):
            said,_,_=await h.turn(question,context=h.ctx)
            assert said==UNVERIFIED
        said,_,_=await h.turn(LOW,context=h.ctx)
        assert said==NO_REPORTS
        assert "error" in await tool(hass,h.ctx)
        h.provider.assert_not_awaited()
    if problem=="denied":
        with patch.object(type(user.permissions),"check_entity",autospec=True,side_effect=denied):
            await checks()
    else:
        await checks()


@pytest.mark.parametrize("flag",["assumed_state","restored"])
async def test_unverified_percentage_not_reported_as_current_or_low(hass,setup_battery,flag):
    h=setup_battery
    battery(hass,**{flag:True})
    said,_,_=await h.turn(QUESTION,context=h.ctx)
    assert said=="I don't have a usable battery reading for the Back door right now."
    said,_,_=await h.turn(LOW,context=h.ctx)
    assert said=="None of the battery reports I can read has a usable level right now."
    result=await tool(hass,h.ctx)
    assert result["batteries"]==[{"name":"Back door","level":"unavailable"}]
    h.provider.assert_not_awaited()


async def test_public_diagnostic_unchanged_and_hidden_missing_duplicate_refuses(hass,setup_battery):
    h=setup_battery
    battery(hass,value="75",exposed=False,battery_type="CR2450",battery_quantity=1)
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    samples=[]
    for q,expected in ((QUESTION,"The Back door last reported 75% battery."),
                       (TYPE,"Home Assistant lists one CR2450 battery for the Back door."),
                       (LOW,"No battery readings I can see are below 20%.")):
        before=perf_counter()
        said,listen,_=await h.turn(q,context=h.ctx)
        samples.append((perf_counter()-before)*1000)
        assert said==expected and not listen
    assert (await tool(hass,h.ctx))["batteries"][0]["level"]=="75%"
    other="sensor.other_back_door_battery"
    battery(hass,other,value=None,hidden=True)
    said,_,_=await h.turn(QUESTION,context=h.ctx)
    assert said==UNVERIFIED
    said,_,_=await h.turn(TYPE,context=h.ctx)
    assert said==UNVERIFIED
    h.provider.assert_not_awaited()
    # The tool call itself reads evidence; no service action initiated by voice.
    assert not calls and not h.actions
    stop()
    print(f"Battery actual mocked Assist median {median(samples):.1f}ms; zero model/service calls")
    await h.turn("What's the battery level on the unrecognised device?","Model answered.",context=h.ctx)
    h.provider.assert_awaited()
