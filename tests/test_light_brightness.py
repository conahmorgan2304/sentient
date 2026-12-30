"""Current HA light brightness setting: read-only, exact named evidence."""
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

LIGHT = "light.kitchen_lamp"
ASK = "What's the brightness of the kitchen lamp?"
ANSWER = "The light last reported a brightness setting of about 50.2 per cent."
NO_SOURCE = "I can't identify one authorised light for that request."
NO_READING = "I don't have a recent usable brightness report for that light."
OFF = "The light last reported being off. I can't confirm a current brightness setting."


def light(hass, entity=LIGHT, name="Kitchen lamp", *, exposed=True):
    registry = entity_registry.async_get(hass)
    room = area_registry.async_get(hass).async_get_or_create("Kitchen")
    entry = registry.async_get_or_create("light", "test", entity, suggested_object_id=entity.split(".")[1], original_name=name)
    registry.async_update_entity(entry.entity_id, area_id=room.id)
    async_expose_entity(hass, "conversation", entry.entity_id, exposed)
    return entry


def report(hass, *, mode="on", brightness=128, **attrs):
    hass.states.async_set(LIGHT, mode, {"friendly_name": "Kitchen lamp", "brightness": brightness,
                                      "supported_color_modes": ["brightness"], "color_mode": "brightness", **attrs})


@pytest.fixture
async def setup_light(hass, assist, hass_admin_user):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(household_facts=True, instant_answers=True, history_from_speakers=True)
    light(hass)
    report(hass)
    return SimpleNamespace(turn=turn, provider=provider, actions=actions, rt=rt, context=Context(user_id=hass_admin_user.id))


async def test_actual_named_brightness_read_avoids_provider(hass, setup_light):
    t=setup_light
    said, listen, _ = await t.turn(ASK, "The provider guessed 90 per cent.", context=t.context)
    assert said==ANSWER and not listen
    t.provider.assert_not_awaited()


@pytest.mark.parametrize("question", [
    ASK, "What's the kitchen lamp's brightness?", "What brightness is the kitchen lamp set to?",
    "What percentage brightness is the kitchen lamp at now?", "How bright is the kitchen lamp right now?",
])
def test_exact_current_query(question):
    parsed=facts.requested(question)
    assert parsed and parsed.kind=="light_brightness" and parsed.current and parsed.subject=="kitchen lamp"
    assert facts.follow_up("And yesterday?",parsed) is None
    assert facts.follow_up("And the hallway?",parsed) is None
    assert facts.follow_up(question,facts.requested("How long was the heating on yesterday?")) is None


@pytest.mark.parametrize("question", [
    "Set the kitchen lamp brightness to 50", "Is the kitchen lamp on?",
    "What was the brightness of the kitchen lamp yesterday?", "What brightness is the lamp set to tomorrow?",
    "What brightness should I set the kitchen lamp to?", "What is the brightness of it?",
    "What is the brightness of the kitchen lamp and turn it off?",
    "Do not tell me the brightness of the kitchen lamp", "How bright is the kitchen lamp or hallway lamp?",
])
def test_commands_negation_and_broader_requests_not_captured(question):
    assert facts.requested(question) is None


async def test_measured_reading_and_aliases_through_actual_assist(hass,setup_light,registered_speaker):
    t=setup_light
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    reg=entity_registry.async_get(hass)
    reg.async_update_entity(LIGHT, aliases={"Pendant"})
    times=[]
    for text in (ASK, "How bright is the kitchen pendant?", "What brightness is the pendant set to?"):
        before=perf_counter()
        said,listen,_=await t.turn(text,context=t.context)
        times.append((perf_counter()-before)*1000)
        assert said==ANSWER and not listen
    dev,satellite,_=registered_speaker
    said,_,_=await t.turn(ASK,context=Context(),device=dev,satellite=satellite)
    assert said==ANSWER
    assert not calls and not t.actions
    t.provider.assert_not_awaited()
    print(f"Brightness actual Assist median {median(times):.1f} ms; no model or service calls")
    stop()


@pytest.mark.parametrize(("mode","value","attrs","expected"), [
    ("on",1,{},"The light last reported a brightness setting of about 0.4 per cent."),
    ("on",255,{},"The light last reported a brightness setting of about 100 per cent."),
    ("off",128,{},OFF), ("off",None,{},OFF),
    ("on",None,{},NO_READING), ("on",0,{},NO_READING), ("on",256,{},NO_READING),
    ("on",True,{},NO_READING), ("on","128",{},NO_READING), ("on",128.1,{},NO_READING),
    ("on",128,{"supported_color_modes":["onoff"],"color_mode":"onoff"},NO_READING),
    ("on",128,{"supported_color_modes":["brightness","onoff"]},NO_READING),
    ("on",128,{"supported_color_modes":None},NO_READING),
    ("on",128,{"color_mode":"unknown"},NO_READING),
    ("unknown",128,{},NO_READING),("unavailable",128,{},NO_READING),
    ("on",128,{"restored":True},NO_READING),("on",128,{"assumed_state":True},NO_SOURCE),
])
async def test_reported_brightness_not_guessed(hass,setup_light,mode,value,attrs,expected):
    report(hass,mode=mode,brightness=value,**attrs)
    said,_,_=await setup_light.turn(ASK,context=setup_light.context)
    assert said==expected
    setup_light.provider.assert_not_awaited()


async def test_stale_and_private_or_ambiguous_scope_remain_local(hass,setup_light,freezer,hass_read_only_user,monkeypatch):
    t=setup_light
    report(hass)
    freezer.tick(timedelta(minutes=31))
    said,_,_=await t.turn(ASK,context=t.context)
    assert said==NO_READING
    report(hass)
    async_expose_entity(hass,"conversation",LIGHT,False)
    said,_,_=await t.turn(ASK,context=t.context)
    assert said==NO_SOURCE
    async_expose_entity(hass,"conversation",LIGHT,True)
    light(hass,"light.hidden_lamp",exposed=False)
    said,_,_=await t.turn(ASK,context=t.context)
    assert said==NO_SOURCE
    reg=entity_registry.async_get(hass)
    reg.async_remove("light.hidden_lamp")
    t.rt.profiles.for_area=lambda _:{"private":True}
    said,_,_=await t.turn(ASK,context=t.context)
    assert said==NO_SOURCE
    t.rt.profiles.for_area=lambda _:None
    permission=type(hass_read_only_user.permissions)
    original=permission.check_entity
    monkeypatch.setattr(permission,"check_entity",lambda self,entity,policy: False if entity==LIGHT else original(self,entity,policy))
    said,_,_=await t.turn(ASK,context=Context(user_id=hass_read_only_user.id))
    assert said==NO_SOURCE
    t.rt.speech.guest_mode=True
    said,_,_=await t.turn(ASK,context=t.context)
    assert said=="I can't share that brightness reading here."
    t.rt.speech.guest_mode=False
    said,_,_=await t.turn(ASK,context=Context())
    assert said=="Please sign in to Home Assistant to check that brightness."
    t.provider.assert_not_awaited()


async def test_unknown_and_disabled_fact_keep_existing_provider_route(hass,setup_light):
    t=setup_light
    said,_,_=await t.turn("What's the brightness of the television?", "Existing provider response.", context=t.context)
    assert said=="Existing provider response."
    t.provider.assert_awaited_once()
    t.rt.options["household_facts"]=False
    said,_,_=await t.turn(ASK,"Existing provider response.",context=t.context)
    assert said=="Existing provider response."
    t.provider.assert_awaited_once()
