"""Exact Assist contact and lock state queries distinguish the physical evidence."""
from datetime import timedelta
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry

from custom_components.sentient.contact_state import UNVERIFIED
from tests.test_guarded_command_reply import assist  # noqa: F401

CONTACT="binary_sensor.back_door"
LOCK="lock.back_door"
OPEN="Is the back door open?"
STILL_OPEN="Is the back door still open?"
SHUT="Is the back door shut?"
LOCKED="Is the back door locked?"
UNLOCKED="Is the back door unlocked?"


def entity(hass, eid, state="off", cls="door", *, expose=True, hidden=False, name="Back door", **attrs):
    reg=entity_registry.async_get(hass)
    domain,eid_name=eid.split(".")
    entry=reg.async_get_or_create(domain,"test",eid,suggested_object_id=eid_name,original_device_class=cls)
    if hidden:
        reg.async_update_entity(entry.entity_id,hidden_by=entity_registry.RegistryEntryHider.USER)
    async_expose_entity(hass,"conversation",entry.entity_id,expose)
    if state is not None:
        hass.states.async_set(entry.entity_id,state,{"friendly_name":name,"device_class":cls,**attrs})
    return entry


@pytest.fixture
async def opening(hass,assist,hass_admin_user):
    turn,provider,actions,_,_,rt=assist
    rt.options["instant_answers"]=True
    entity(hass,CONTACT)
    return SimpleNamespace(turn=turn,provider=provider,actions=actions,rt=rt,context=Context(user_id=hass_admin_user.id))


async def test_contact_does_not_answer_bolt_questions_and_fresh_aperture_unchanged(hass,opening):
    h=opening
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    samples=[]
    for question,expected in (
        (LOCKED,"I can't tell whether it's locked. The Back door last reported closed."),
        (UNLOCKED,"I can't tell whether it's unlocked. The Back door last reported closed."),
        (OPEN,"No, the Back door is closed."),
        (STILL_OPEN,"No, the Back door is closed."),
        (SHUT,"Yes, the Back door is closed."),
    ):
        before=perf_counter()
        said,listen,_=await h.turn(question,context=h.context)
        samples.append((perf_counter()-before)*1000)
        assert said==expected and not listen
    entity(hass,CONTACT,state="on")
    said,_,_=await h.turn(LOCKED,context=h.context)
    assert said=="I can't tell whether it's locked. The Back door last reported open."
    said,_,_=await h.turn(OPEN,context=h.context)
    assert said=="Yes, the Back door is open."
    assert not calls and not h.actions
    h.provider.assert_not_awaited()
    stop()
    print(f"Contact actual mocked Assist median {median(samples):.1f}ms; zero provider/service calls")


@pytest.mark.parametrize("problem", ["restored","assumed","unavailable","unknown","hidden_duplicate","unexposed_duplicate",
                                     "missing_duplicate","hidden","unexposed","private_guest","denied","conflicting_class"])
async def test_known_unverified_aperture_refuses_without_model(hass,opening,problem):
    h=opening
    if problem=="restored":
        entity(hass,CONTACT,restored=True)
    elif problem=="assumed":
        entity(hass,CONTACT,assumed_state=True)
    elif problem in ("unavailable","unknown"):
        entity(hass,CONTACT,state=problem)
    elif problem in ("hidden_duplicate","unexposed_duplicate","missing_duplicate"):
        entity(hass,"binary_sensor.duplicate",state=None if problem=="missing_duplicate" else "on",
               expose=False,hidden=problem=="hidden_duplicate",name="Back door")
        if problem=="missing_duplicate":
            reg=entity_registry.async_get(hass)
            reg.async_update_entity("binary_sensor.duplicate",name="Back door")
    elif problem=="hidden":
        entity(hass,CONTACT,hidden=True)
    elif problem=="unexposed":
        async_expose_entity(hass,"conversation",CONTACT,False)
    elif problem=="private_guest":
        area=area_registry.async_get(hass).async_get_or_create("Private room")
        entity_registry.async_get(hass).async_update_entity(CONTACT,area_id=area.id)
        h.rt.profiles.for_area=lambda a: {"private":True} if a==area.id else None
        h.rt.speech.guest_mode=True
    elif problem=="conflicting_class":
        hass.states.async_set(CONTACT,"off",{"friendly_name":"Back door","device_class":"lock"})
    if problem=="denied":
        from homeassistant.auth.permissions.const import POLICY_READ
        user=await hass.auth.async_get_user(h.context.user_id)
        with patch.object(type(user.permissions),"check_entity",autospec=True,
                          side_effect=lambda _self,eid,policy:eid!=CONTACT if policy==POLICY_READ else True):
            said,_,_=await h.turn(SHUT,context=h.context)
    else:
        said,_,_=await h.turn(SHUT,context=h.context)
    assert said==UNVERIFIED
    h.provider.assert_not_awaited()


async def test_actual_lock_and_contact_shared_name_distinct_meanings(hass,opening):
    h=opening
    entity(hass,LOCK,"locked",None)
    said,_,_=await h.turn(LOCKED,context=h.context)
    assert said=="Yes, the Back door is locked."
    said,_,_=await h.turn(OPEN,context=h.context)
    assert said=="No, the Back door is closed."
    entity(hass,LOCK,"unlocked",None)
    said,_,_=await h.turn(UNLOCKED,context=h.context)
    assert said=="Yes, the Back door is unlocked."
    async_expose_entity(hass,"conversation",LOCK,False)
    said,_,_=await h.turn(LOCKED,context=h.context)
    assert said=="I can't tell whether it's locked. The Back door last reported closed."
    async_expose_entity(hass,"conversation",CONTACT,False)
    said,_,_=await h.turn(LOCKED,context=h.context)
    assert said==UNVERIFIED
    h.provider.assert_not_awaited()


async def test_lock_only_binary_lock_and_cover_semantics(hass,opening):
    h=opening
    entity(hass,LOCK,"locked",None,name="Porch lock")
    said,_,_=await h.turn("Is the porch lock open?",context=h.context)
    assert said=="I can't tell whether it's open or shut. The Porch lock last reported locked."
    entity(hass,"binary_sensor.gate_bolt","off","lock",name="Gate bolt")
    said,_,_=await h.turn("Is the gate bolt locked?",context=h.context)
    assert said=="Yes, the Gate bolt is locked."
    said,_,_=await h.turn("Is the gate bolt shut?",context=h.context)
    assert said=="I can't tell whether it's open or shut. The Gate bolt last reported locked."
    entity(hass,"cover.garage","closed","garage",name="Garage")
    said,_,_=await h.turn("Is the garage locked?",context=h.context)
    assert said=="I can't tell whether it's locked. The Garage last reported closed."
    said,_,_=await h.turn("Is the garage shut?",context=h.context)
    assert said=="Yes, the Garage is closed."
    h.provider.assert_not_awaited()


async def test_older_event_driven_report_and_unknown_name(hass,opening,freezer):
    h=opening
    entity(hass,LOCK,"locked",None)
    freezer.tick(timedelta(minutes=31))
    said,_,_=await h.turn(SHUT,context=h.context)
    assert said=="Yes, the Back door is closed."
    said,_,_=await h.turn(STILL_OPEN,context=h.context)
    assert said=="No, the Back door is closed."
    # An unchanged current report refreshes the evidence without fabricating
    # a physical opening or closing event.
    before=hass.states.get(CONTACT).last_changed
    entity(hass,CONTACT)
    assert hass.states.get(CONTACT).last_changed==before
    said,_,_=await h.turn(STILL_OPEN,context=h.context)
    assert said=="No, the Back door is closed."
    said,_,_=await h.turn(LOCKED,context=h.context)
    assert said=="The Back door last reported locked. I can't confirm its current state."
    h.provider.assert_not_awaited()
    await h.turn("Is the unrecognised door open?","Model answered.",context=h.context)
    h.provider.assert_awaited()


async def test_duplicate_true_locks_not_silently_replaced_by_contact(hass,opening):
    h=opening
    entity(hass,LOCK,"locked",None)
    entity(hass,"lock.duplicate","unlocked",None,expose=False)
    said,_,_=await h.turn(LOCKED,context=h.context)
    assert said==UNVERIFIED
    h.provider.assert_not_awaited()


async def test_known_unclassified_sensor_and_invalid_cover_report_refuse(hass,opening):
    h=opening
    entity(hass,"binary_sensor.unclassified","off",None,name="Side door")
    said,_,_=await h.turn("Is the side door shut?",context=h.context)
    assert said==UNVERIFIED
    entity(hass,"cover.garage","closing","garage",name="Garage")
    said,_,_=await h.turn("Is the garage shut?",context=h.context)
    assert said==UNVERIFIED
    h.provider.assert_not_awaited()


@pytest.mark.parametrize(("domain", "cls", "value", "expected"), [
    ("binary_sensor", "opening", "on", True), ("binary_sensor", "window", "off", True),
    ("binary_sensor", "garage_door", "off", True), ("light", None, "off", True),
    ("sensor", "temperature", "20", False), ("sensor", "humidity", "40", False),
    ("binary_sensor", "lock", "off", False), ("binary_sensor", "motion", "on", False),
    ("lock", None, "locked", False), ("cover", "garage", "closed", False),
])
def test_current_report_only_waives_age_for_event_driven_contact_and_light(domain, cls, value, expected):
    from datetime import datetime, timezone
    from custom_components.sentient.evidence import current_report
    now = datetime(2026, 12, 30, 12, tzinfo=timezone.utc)
    state = SimpleNamespace(domain=domain, state=value, attributes={"device_class": cls},
                            last_reported=now-timedelta(hours=4))
    assert current_report(state, now) is expected
    state.last_reported = now + timedelta(seconds=1)
    assert not current_report(state, now)
    state.last_reported = now
    assert current_report(state, now)
    for key in ("restored", "assumed_state"):
        state.attributes[key] = True
        assert not current_report(state, now)
        del state.attributes[key]
    state.state = "unavailable"
    assert not current_report(state, now)
    state.state = "unknown"
    assert not current_report(state, now)


async def test_private_target_permission_read_rechecks_guest_change(hass, opening):
    from custom_components.sentient.instant import async_answer
    h = opening
    area = area_registry.async_get(hass).async_get_or_create("Private room")
    entity_registry.async_get(hass).async_update_entity(CONTACT, area_id=area.id)
    h.rt.profiles.for_area = lambda a: {"private": True} if a == area.id else None

    async def permission(_hass, _context):
        # A guest arrives while the permission lookup is pending.
        h.rt.speech.guest_mode = True
        return lambda entity_id: True

    with patch("custom_components.sentient.llm_api._entity_read_permission", side_effect=permission):
        assert await async_answer(hass, h.rt, SHUT, h.context, language="en") == UNVERIFIED


@pytest.mark.parametrize(("asked", "expected"), [
    ("Is the back door open or closed?", "The Back door is closed."),
    ("Is the back door closed or open?", "The Back door is closed."),
    ("Is the back door open or shut right now?", "The Back door is closed."),
    ("Is the back door shut or open?", "The Back door is closed."),
    ("Is the back door locked or unlocked?", "The Back door is locked."),
    ("Is the back door unlocked or locked?", "The Back door is locked."),
])
async def test_exact_complementary_contact_question_is_local(hass, opening, asked, expected):
    entity(hass, LOCK, "locked", None)
    said, listen, _ = await opening.turn(asked, "The model was asked.", context=opening.context)
    assert said == expected and not listen and not opening.actions
    opening.provider.assert_not_awaited()


async def test_complementary_contact_question_rechecks_and_does_not_infer_bolt(hass, opening):
    h = opening
    asked = "Is the back door open or shut?"
    said, _, _ = await h.turn(asked, context=h.context)
    assert said == "The Back door is closed."
    entity(hass, CONTACT, state="on")
    said, _, _ = await h.turn(asked, context=h.context)
    assert said == "The Back door is open."
    said, _, _ = await h.turn("Is the back door locked or unlocked?", context=h.context)
    assert said == "I can't tell whether it's locked. The Back door last reported open."
    entity(hass, CONTACT, state="unavailable")
    said, _, _ = await h.turn(asked, context=h.context)
    assert said == UNVERIFIED
    entity(hass, CONTACT, state="on")
    async_expose_entity(hass, "conversation", CONTACT, False)
    said, _, _ = await h.turn(asked, context=h.context)
    assert said == UNVERIFIED
    h.provider.assert_not_awaited()
    assert not h.actions


@pytest.mark.parametrize('asked', [
    "Is the back door open or locked?", "Is the back door closed or shut?",
    "Is the back door open or not?", "Is the back door open or closed tomorrow?",
    "Is the back door open or closed and lock it?", "Don't tell me whether the back door is open or closed",
    "Unlock the back door or close it", "Is the back door open or the front door closed?",
])
def test_contact_choice_rejects_mixed_meaning_or_actions(asked):
    from custom_components.sentient.instant import contact_choice
    assert contact_choice(asked) is None


async def test_complementary_contact_query_does_not_disclose_unreadable_or_ambiguous_source(hass, opening):
    from homeassistant.auth.permissions.const import POLICY_READ

    h = opening
    user = await hass.auth.async_get_user(h.context.user_id)
    asked = "Is the back door open or closed?"
    with patch.object(type(user.permissions), "check_entity", autospec=True,
                      side_effect=lambda _self, eid, policy: eid != CONTACT if policy == POLICY_READ else True):
        said, _, _ = await h.turn(asked, context=h.context)
    assert said == UNVERIFIED
    entity(hass, "binary_sensor.duplicate", state="on", expose=False, hidden=True, name="Back door")
    said, _, _ = await h.turn(asked, context=h.context)
    assert said == UNVERIFIED
    h.provider.assert_not_awaited()
    assert not h.actions
