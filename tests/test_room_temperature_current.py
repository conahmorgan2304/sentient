"""Exact current room temperature uses the same authorised comfort source."""
from datetime import timedelta
from statistics import median
from time import perf_counter
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry

from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_room_conditions import conditions, sensor, report, TEMP, BOTH  # noqa: F401

QUESTION="What's the temperature in the kitchen?"
UNAVAILABLE="I don't have a recent usable temperature reading for that room."
GOOD="It's 21.2°C in the Kitchen."


@pytest.mark.parametrize("problem", [
    "unexposed_duplicate", "unavailable_duplicate", "hidden_duplicate", "missing_duplicate",
    "private_room", "restored", "assumed", "stale", "missing_unit", "other_area_chosen",
    "wrong_unit", "floor_collision", "private_device",
])
async def test_refuse_unverified_room_temperature(hass,conditions,freezer,problem):
    h=conditions
    if problem in ("unexposed_duplicate","unavailable_duplicate","hidden_duplicate","missing_duplicate"):
        other="sensor.kitchen_another_temp"
        if problem=="missing_duplicate":
            reg=entity_registry.async_get(hass)
            entry=reg.async_get_or_create("sensor","test",other,suggested_object_id=other.split(".")[1],
                                          original_device_class="temperature")
            reg.async_update_entity(entry.entity_id,area_id=h.area.id)
        else:
            sensor(hass,h.area,other,expose=problem!="unexposed_duplicate")
            report(hass,other,"unavailable" if problem=="unavailable_duplicate" else 30,"temperature","°C")
        if problem=="hidden_duplicate":
            reg=entity_registry.async_get(hass)
            reg.async_update_entity(other,hidden_by=entity_registry.RegistryEntryHider.USER)
            async_expose_entity(hass,"conversation",other,False)
    elif problem=="private_room":
        h.rt.profiles.for_area=lambda a: {"private":True} if a==h.area.id else None
    elif problem=="restored":
        report(hass,TEMP,21.2,"temperature","°C",restored=True)
    elif problem=="assumed":
        report(hass,TEMP,21.2,"temperature","°C",assumed_state=True)
    elif problem in ("missing_unit","wrong_unit"):
        report(hass,TEMP,21.2,"temperature",None if problem=="missing_unit" else "K")
    elif problem=="stale":
        freezer.tick(timedelta(minutes=31))
    elif problem=="other_area_chosen":
        other_area=area_registry.async_get(hass).async_get_or_create("Garden")
        other="sensor.garden_temp"
        sensor(hass,other_area,other)
        report(hass,other,5,"temperature","°C")
        area_registry.async_get(hass).async_update(h.area.id,temperature_entity_id=other)
    elif problem=="floor_collision":
        floor_registry.async_get(hass).async_create("Kitchen")
    elif problem=="private_device":
        other_area=area_registry.async_get(hass).async_get_or_create("Private room")
        entry=MockConfigEntry(domain="test")
        entry.add_to_hass(hass)
        dr=device_registry.async_get(hass)
        device=dr.async_get_or_create(config_entry_id=entry.entry_id,identifiers={("test","temp")},name="Sensor")
        dr.async_update_device(device.id,area_id=other_area.id)
        reg=entity_registry.async_get(hass)
        reg.async_update_entity(TEMP,device_id=device.id)
        h.rt.profiles.for_area=lambda a: {"private":True} if a==other_area.id else None
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==UNAVAILABLE
    h.provider.assert_not_awaited()


async def test_room_temperature_preserves_explicit_choice_alias_unit_and_chip_exclusion(hass,conditions):
    h=conditions
    area_registry.async_get(hass).async_update(h.area.id,aliases={"Cookroom"})
    chip="sensor.kitchen_cpu_temperature"
    sensor(hass,h.area,chip)
    report(hass,chip,78,"temperature","°C")
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    samples=[]
    for question in (QUESTION,"How warm is it in the cookroom?","How cold is it in the kitchen right now?"):
        start=perf_counter()
        said,listen,_=await h.turn(question,context=h.context)
        samples.append((perf_counter()-start)*1000)
        assert said==GOOD and not listen
    other="sensor.kitchen_another_temperature"
    sensor(hass,h.area,other,expose=False)
    report(hass,other,30,"temperature","°C")
    # Explicit HA selection is authoritative despite a second sensor.
    area_registry.async_get(hass).async_update(h.area.id,temperature_entity_id=TEMP)
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==GOOD
    h.rt.options["temperature_unit"]="fahrenheit"
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said=="It's 70.2°F in the Kitchen."
    area_registry.async_get(hass).async_update(h.area.id,temperature_entity_id=other)
    said,_,_=await h.turn(QUESTION,context=h.context)
    assert said==UNAVAILABLE  # not exposed; do not substitute TEMP
    assert not calls and not h.actions
    h.provider.assert_not_awaited()
    print(f"Current temperature mocked actual Assist median {median(samples):.1f}ms; 0 provider/service calls")
    stop()
    await h.turn("What's the temperature in the unknown room?","Model answered.",context=h.context)
    h.provider.assert_awaited()


async def test_current_temperature_source_permission_and_switch(hass,conditions):
    h=conditions
    from homeassistant.auth.permissions.const import POLICY_READ
    user=await hass.auth.async_get_user(h.context.user_id)
    with patch.object(type(user.permissions),"check_entity",autospec=True,
                      side_effect=lambda _self,eid,policy:eid!=TEMP if policy==POLICY_READ else True):
        said,_,_=await h.turn(QUESTION,context=h.context)
        assert said==UNAVAILABLE
    h.provider.assert_not_awaited()
    h.rt.options["instant_answers"]=False
    await h.turn(QUESTION,"Model answered.",context=h.context)
    h.provider.assert_awaited()
