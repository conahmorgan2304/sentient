"""Read recorded motion through real Assist and Recorder, without a model."""
from datetime import timedelta
from freezegun import api as frozen_time
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import household_facts as facts, motion_history as motion
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_history_origin import registered_speaker  # noqa: F401

QUESTION = "When was motion last detected in the kitchen?"
SENSOR = "When did the kitchen motion sensor last detect motion?"
ENTITY = "binary_sensor.kitchen_motion"


def sensor(hass, name="Kitchen Motion Sensor", entity=ENTITY, expose=True, hidden=False):
    room = area_registry.async_get(hass).async_get_or_create("Kitchen")
    registry = entity_registry.async_get(hass)
    entry = registry.async_get_or_create("binary_sensor", "test", entity,
                                         suggested_object_id=entity.split(".")[1], original_name=name,
                                         original_device_class="motion")
    registry.async_update_entity(entry.entity_id, area_id=room.id)
    if hidden:
        registry.async_update_entity(entry.entity_id, hidden_by=entity_registry.RegistryEntryHider.USER)
    async_expose_entity(hass, "conversation", entry.entity_id, expose)
    return room


def report(hass, value, **attrs):
    hass.states.async_set(ENTITY, value, {"friendly_name":"Kitchen Motion Sensor", "device_class":"motion", **attrs})


@pytest.mark.parametrize(("question", "scope", "name"), [
    (QUESTION, "room", "kitchen"),
    ("What time was the last motion detected in the kitchen?", "room", "kitchen"),
    ("When was the last motion detection in the kitchen?", "room", "kitchen"),
    (SENSOR, "sensor", "kitchen motion sensor"),
])
def test_exact_last_motion(question, scope, name):
    q = facts.requested(question)
    assert q and q.kind == "motion_last" and q.change == scope and q.subject == name
    assert facts.follow_up("And yesterday?", q) is None
    prior = facts.requested("How many times did the back door open yesterday?")
    assert facts.follow_up(question, prior) is None


@pytest.mark.parametrize("question", [
    "Who was last in the kitchen?", "Is anyone in the kitchen?", "When will motion be detected in the kitchen?",
    "When was motion last detected in the kitchen yesterday?", "When was motion last detected in the kitchen or hall?",
    "Don't tell me when motion was last detected in the kitchen", "When was motion last detected in the kitchen and switch it off",
    "When was motion last detected here?", "When was motion last detected in the kitchen tomorrow?",
])
def test_not_an_exact_motion_history_query(question):
    assert facts.requested(question) is None


async def test_real_assist_recorder_last_motion_not_an_availability_recovery(
    hass, assist, recorder_mock, hass_admin_user, freezer, registered_speaker,
):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(household_facts=True, history_from_speakers=True)
    sensor(hass)
    now = dt_util.utcnow()
    for offset, value, attrs in [
        (1,"on",{"restored":True}), (2,"off",{}), (3,"on",{}),
        (4,"on",{"battery":78}), (5,"off",{}), (6,"on",{}),
        (7,"unavailable",{}), (8,"on",{}), (9,"off",{}), (10,"unknown",{}), (11,"on",{}),
    ]:
        freezer.move_to(now+timedelta(seconds=offset))
        report(hass,value,**attrs)
    await async_wait_recording_done(hass)
    freezer.move_to(now+timedelta(seconds=30))
    calls=[]
    stop=hass.bus.async_listen(EVENT_CALL_SERVICE,calls.append)
    context=Context(user_id=hass_admin_user.id)
    expected=dt_util.as_local(now+timedelta(seconds=6))
    start=frozen_time.real_perf_counter()
    for question in (QUESTION,SENSOR):
        said, listen, _=await turn(question,context=context)
        assert said==f"The latest recorded change to motion detected was today at {expected:%H:%M:%S} {expected:%Z}. The available record is incomplete."
        assert not listen
    print(f"Real test Recorder/Assist mean {(frozen_time.real_perf_counter()-start)*500:.1f}ms; model and service calls 0")
    device,sat,_=registered_speaker
    said, _, _ = await turn(QUESTION,context=Context(),device=device,satellite=sat)
    assert f"{expected:%H:%M:%S}" in said
    provider.assert_not_awaited()
    assert not calls and not actions
    stop()


async def test_no_transition_no_guess(hass, assist, recorder_mock, hass_admin_user, freezer):
    turn,provider,_,_,_,rt=assist
    rt.options["household_facts"]=True
    sensor(hass)
    now=dt_util.utcnow()
    for offset,value,attrs in [(1,"on",{}),(2,"unknown",{}),(3,"on",{}),(4,"unavailable",{}),(5,"on",{})]:
        freezer.move_to(now+timedelta(seconds=offset))
        report(hass,value,**attrs)
    await async_wait_recording_done(hass)
    freezer.move_to(now+timedelta(seconds=30))
    said,_,_=await turn(QUESTION,context=Context(user_id=hass_admin_user.id))
    assert said==motion.NO_RECORD
    provider.assert_not_awaited()


@pytest.mark.parametrize("problem",["duplicate","hidden","denied","private","guest","anonymous","no_recorder"])
async def test_no_read_if_ambiguous_or_private(hass, assist, hass_admin_user, problem):
    turn,provider,_,_,_,rt=assist
    rt.options["household_facts"]=True
    room=sensor(hass,expose=problem!="denied",hidden=problem=="hidden")
    report(hass,"off")
    expected=motion.ACCESS
    context=Context(user_id=hass_admin_user.id)
    if problem=="duplicate":
        sensor(hass,name="Another motion sensor",entity="binary_sensor.another",expose=False,hidden=True)
    elif problem=="private":
        rt.profiles.for_area=lambda area: {"private": True} if area==room.id else None
    elif problem=="guest":
        rt.speech.guest_mode=True
        expected=motion.PRIVATE
    elif problem=="anonymous":
        context=Context()
        expected="Please sign in to Home Assistant to look up motion history."
    elif problem=="no_recorder":
        expected=motion.NO_RECORD
    with patch.object(motion.history,"read_contact_history") as read:
        said,_,_=await turn(QUESTION,context=context)
        assert said==expected
        read.assert_not_awaited()
    provider.assert_not_awaited()


async def test_permission_revoked_during_read_does_not_reveal_record(hass, assist, recorder_mock, hass_admin_user, freezer):
    turn,provider,_,_,_,rt=assist
    rt.options["household_facts"]=True
    sensor(hass)
    now=dt_util.utcnow()
    for offset,value in [(1,"off"),(2,"on"),(3,"off")]:
        freezer.move_to(now+timedelta(seconds=offset))
        report(hass,value)
    await async_wait_recording_done(hass)
    freezer.move_to(now+timedelta(seconds=30))
    original=motion.history.read_contact_history

    async def revoked(*args):
        result=await original(*args)
        async_expose_entity(hass,"conversation",ENTITY,False)
        return result

    with patch.object(motion.history,"read_contact_history",side_effect=revoked):
        said,_,_=await turn(QUESTION,context=Context(user_id=hass_admin_user.id))
    assert said==motion.ACCESS
    provider.assert_not_awaited()


async def test_account_permission_and_disabled_setting(hass,assist,hass_admin_user):
    from homeassistant.auth.permissions.const import POLICY_READ
    turn,provider,_,_,_,rt=assist
    rt.options["household_facts"]=True
    sensor(hass)
    report(hass,"off")
    context=Context(user_id=hass_admin_user.id)
    user=await hass.auth.async_get_user(context.user_id)
    with patch.object(type(user.permissions),"check_entity",autospec=True,
                      side_effect=lambda _self,eid,policy: eid!=ENTITY if policy==POLICY_READ else True):
        said,_,_=await turn(QUESTION,context=context)
    assert said==motion.ACCESS
    provider.assert_not_awaited()
    rt.options["household_facts"]=False
    await turn(QUESTION,"Model answered.",context=context)
    provider.assert_awaited()
