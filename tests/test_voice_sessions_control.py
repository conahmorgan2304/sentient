"""Session isolation, trusted confirmation turns, exact actions and cautious undo."""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components import conversation
from homeassistant.core import Context
from homeassistant.helpers import intent, llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.sessions import Sessions, current_session, GUARDED_API
from custom_components.sentient.control import Control
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.voice_api import GuardedAPI
from custom_components.sentient.const import DOMAIN


def request(text, cid='one', device='kitchen', user=None):
    return conversation.ConversationInput(text=text, context=Context(user_id=user), conversation_id=cid,
        device_id=device, satellite_id=None, language='en', agent_id='conversation.sentient')


def response(text='Done', listen=False):
    out = intent.IntentResponse(language='en')
    out.async_set_speech(text)
    return conversation.ConversationResult(response=out, continue_conversation=listen)


def active(options=None):
    sessions = Sessions(options or {})
    session = sessions.get(request('start'))
    sessions.begin(session, 'start')
    session.running = session.authorised = True
    return sessions, session


async def test_sessions_scope_and_expiry(freezer):
    sessions = Sessions({'conversation_sessions': True, 'session_seconds': 30})
    one = sessions.get(request('help me sort the heating'))
    sessions.begin(one, 'help me sort the heating')
    assert one.active
    assert sessions.get(request('upstairs?')) is one
    assert sessions.get(request('yes', device='bedroom')) is not one
    assert sessions.get(request('yes', user='someone')) is not one
    one.pending = {'summary': 'unlock'}
    freezer.tick(timedelta(seconds=31))
    assert sessions.get(request('yes')) is not one
    assert one.closed and one.pending is None


async def test_control_does_not_accept_model_confirmation(hass):
    _, session = active()
    hass.states.async_set('lock.front', 'locked')
    service = async_mock_service(hass, 'lock', 'unlock')
    control = Control(hass, {'voice_unlock': True}, Mock())
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await control.propose(session, [{'entity_id': 'lock.front', 'action': 'unlock', 'confirmed': True}], Context())
        assert result.get('error') and not service
        result = await control.propose(session, [{'entity_id': 'lock.front', 'action': 'unlock'}], Context())
        assert result['status'] == 'awaiting_confirmation' and not service
        assert (await control.confirm(session, Context())).get('error') and not service


@pytest.mark.parametrize('change', ['expired', 'device_changed', 'permission_removed'])
async def test_pending_action_is_revalidated(hass, freezer, change):
    _, session = active()
    hass.states.async_set('lock.front', 'locked')
    service = async_mock_service(hass, 'lock', 'unlock')
    control = Control(hass, {'voice_unlock': True}, Mock())
    with patch('custom_components.sentient.control.async_should_expose', return_value=True) as expose:
        await control.propose(session, [{'entity_id': 'lock.front', 'action': 'unlock'}], Context())
        session.turn += 1
        if change == 'expired':
            freezer.tick(timedelta(seconds=61))
        elif change == 'device_changed':
            hass.states.async_set('lock.front', 'unlocked')
        else:
            expose.return_value = False
        assert (await control.confirm(session, Context())).get('error')
    assert not service and session.pending is None


async def test_exact_pending_batch_executes_once(hass):
    _, session = active()
    hass.states.async_set('lock.front', 'locked')
    calls = []
    async def unlock(call):
        calls.append(call)
        hass.states.async_set('lock.front', 'unlocked')
    hass.services.async_register('lock', 'unlock', unlock)
    control = Control(hass, {'voice_unlock': True}, Mock())
    action = {'entity_id': 'lock.front', 'action': 'unlock'}
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        await control.propose(session, [action], Context())
        action['entity_id'] = 'lock.other'
        session.turn += 1
        result = await control.confirm(session, Context())
        assert result['actions'] == [{'entity_id': 'lock.front', 'status': 'verified'}]
        assert (await control.confirm(session, Context())).get('error')
    assert len(calls) == 1 and calls[0].data['entity_id'] == 'lock.front'


@pytest.mark.parametrize('entity,op', [('scene.movie', 'turn_on'), ('alarm_control_panel.home', 'alarm_disarm')])
async def test_unrestricted_actions_are_not_available(hass, entity, op):
    _, session = active()
    hass.states.async_set(entity, 'on')
    control = Control(hass, {'voice_unlock': True}, Mock())
    assert (await control.propose(session, [{'entity_id': entity, 'action': op}], Context())).get('error')


async def test_scripts_are_refused_unless_the_voice_scripts_setting_is_on(hass):
    _, session = active()
    hass.states.async_set('script.goodnight', 'off')
    control = Control(hass, {'voice_unlock': True}, Mock())
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await control.propose(session, [{'entity_id': 'script.goodnight', 'action': 'turn_on'}], Context())
    assert 'switched off in Sentient settings' in result.get('error', '')


async def test_undo_restores_light_settings_but_skips_external_changes(hass):
    _, session = active()
    control = Control(hass, {'voice_undo': True}, Mock())
    hass.states.async_set('light.lamp', 'on', {'brightness': 100, 'color_mode': 'rgb', 'rgb_color': [1, 2, 3]})
    calls = []
    async def light(call):
        calls.append(call)
        attrs = {'brightness': round(call.data.get('brightness_pct', 0) * 2.55) if 'brightness_pct' in call.data else call.data.get('brightness'),
                 'color_mode': 'rgb', 'rgb_color': call.data.get('rgb_color', [1, 2, 3])}
        hass.states.async_set('light.lamp', 'on', attrs, context=call.context)
    hass.services.async_register('light', 'turn_on', light)
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await control.propose(session, [{'entity_id': 'light.lamp', 'action': 'turn_on', 'brightness_pct': 80, 'rgb_color': [5, 6, 7]}], Context())
        assert result['actions'][0]['status'] == 'verified' and session.undo
        await control.undo(session, Context())
        assert calls[-1].data['brightness'] == 100 and calls[-1].data['rgb_color'] == [1, 2, 3]
        await control.propose(session, [{'entity_id': 'light.lamp', 'action': 'turn_on', 'brightness_pct': 70}], Context())
        hass.states.async_set('light.lamp', 'off')
        count = len(calls)
        result = await control.undo(session, Context())
        assert result['undo'][0]['status'] == 'skipped' and len(calls) == count


async def test_service_success_without_state_change_is_attempted(hass):
    _, session = active()
    hass.states.async_set('light.lamp', 'off')
    async_mock_service(hass, 'light', 'turn_on')
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await Control(hass, {'voice_undo': True}, Mock()).propose(session, [{'entity_id': 'light.lamp', 'action': 'turn_on'}], Context())
    assert result['actions'][0]['status'] == 'attempted' and not session.undo


def agent(hass, options):
    sessions = Sessions(options)
    rt = SimpleNamespace(options=options, sessions=sessions, control=Control(hass, options, Mock()), ai=Mock())
    entry = SimpleNamespace(entry_id='sentient', title='Sentient', runtime_data=rt)
    obj = BackedUpAgent(entry)
    obj.hass = hass
    obj.entity_id = 'conversation.sentient'
    return obj, rt


async def test_agent_conversation_mode_and_explicit_end(hass):
    obj, rt = agent(hass, {'conversation_sessions': True})
    with patch.object(obj, '_async_process_legacy', AsyncMock(return_value=response('Of course'))) as process:
        assert (await obj.async_process(request('help me sort the heating'))).continue_conversation
        assert (await obj.async_process(request('and upstairs?'))).continue_conversation
        assert 'Current Sentient session' in process.call_args.args[0].extra_system_prompt
        assert not (await obj.async_process(request("that's all"))).continue_conversation
        assert process.await_count == 2
    assert not rt.sessions.describe()


async def test_simple_commands_and_questions_preserve_behaviour(hass):
    obj, rt = agent(hass, {'conversation_sessions': True})
    with patch.object(obj, '_async_process_legacy', AsyncMock(side_effect=[response('Done'), response('Which room?', True)])):
        assert not (await obj.async_process(request('turn the light off'))).continue_conversation
        assert (await obj.async_process(request('make it warmer'))).continue_conversation
        assert rt.sessions.describe()[0]['state'] == 'listening'


async def test_agent_confirms_directly_without_second_model_call(hass):
    obj, rt = agent(hass, {'voice_unlock': True, 'guarded_control': True, 'voice_agent': 'conversation.ai'})
    hass.states.async_set('lock.front', 'locked')
    calls = []
    async def unlock(call):
        calls.append(call)
        hass.states.async_set('lock.front', 'unlocked')
    hass.services.async_register('lock', 'unlock', unlock)
    async def main(_agent, user_input):
        await rt.control.propose(current_session.get(), [{'entity_id': 'lock.front', 'action': 'unlock'}], user_input.context)
        current_session.get().question = 'Would you like something else?'
        return response('Unlocked!')  # unsafe model text must be overridden
    with patch.object(obj, '_guarded_configuration', return_value=True), patch.object(obj, '_converse', side_effect=main) as model, patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await obj.async_process(request('unlock the front door'))
        assert result.continue_conversation and result.response.speech['plain']['speech'].startswith('Shall I')
        assert 'unlock' in result.response.speech['plain']['speech']
        assert not calls
        result = await obj.async_process(request('yes'))
        assert len(calls) == 1 and model.await_count == 1
        assert 'reported' in result.response.speech['plain']['speech']


async def test_guarded_misconfiguration_and_failure_never_fall_back(hass):
    obj, rt = agent(hass, {'voice_unlock': True, 'guarded_control': True, 'voice_agent': 'conversation.ai'})
    with patch.object(obj, '_converse', AsyncMock(side_effect=RuntimeError('offline'))) as main, patch.object(obj, '_async_process_legacy', AsyncMock()) as backup:
        result = await obj.async_process(request('turn on the light'))
        assert 'only Sentient guarded' in result.response.speech['plain']['speech']
        main.assert_not_awaited()
        with patch.object(obj, '_guarded_configuration', return_value=True):
            result = await obj.async_process(request('turn on the light'))
        assert "haven't retried" in result.response.speech['plain']['speech']
        backup.assert_not_awaited()


async def test_supported_agent_requires_only_guarded_api(hass):
    from homeassistant.helpers import entity_registry as er
    entry = MockConfigEntry(domain='openai_conversation', options={'llm_hass_api': [GUARDED_API]})
    entry.add_to_hass(hass)
    registered = er.async_get(hass).async_get_or_create('conversation', 'openai_conversation', 'test', config_entry=entry)
    obj, _ = agent(hass, {'voice_unlock': True, 'guarded_control': True, 'voice_agent': registered.entity_id})
    assert obj._guarded_configuration()
    hass.config_entries.async_update_entry(entry, options={'llm_hass_api': [GUARDED_API, 'assist']})
    assert not obj._guarded_configuration()


async def test_guarded_api_excludes_bypasses_and_rejects_direct_use(hass):
    from tests.test_phase3 import _setup
    await _setup(hass, guarded_control=True, voice_unlock=True)
    ctx = llm.LLMContext(platform='test', context=Context(), language='en', assistant='conversation', device_id=None)
    api = await GuardedAPI(hass).async_get_api_instance(ctx)
    names = {t.name for t in api.tools}
    assert {'sentient_control', 'sentient_devices', 'sentient_session', 'sentient_incidents'} <= names
    assert not names & {'sentient_scene', 'sentient_run_routine', 'sentient_make_rule', 'sentient_party'}
    result = await api.async_call_tool(llm.ToolInput(tool_name='sentient_control', tool_args={'actions': [{'entity_id': 'lock.front', 'action': 'unlock'}]}))
    assert result.get('error')


async def test_undo_combines_light_changes_within_one_turn(hass):
    _, session = active()
    control = Control(hass, {'voice_undo': True}, Mock())
    for eid in ['light.one', 'light.two']:
        hass.states.async_set(eid, 'off')
    calls = []
    async def change(call):
        calls.append(call)
        hass.states.async_set(call.data['entity_id'], 'on' if call.service == 'turn_on' else 'off', context=call.context)
    hass.services.async_register('light', 'turn_on', change)
    hass.services.async_register('light', 'turn_off', change)
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        for eid in ['light.one', 'light.two']:
            await control.propose(session, [{'entity_id': eid, 'action': 'turn_on'}], Context())
        assert len(session.undo) == 2
        session.turn += 1
        await control.undo(session, Context())
    assert hass.states.get('light.one').state == hass.states.get('light.two').state == 'off'


async def test_correction_cancels_pending_action_and_other_speaker_cannot_confirm(hass):
    obj, rt = agent(hass, {'voice_unlock': True, 'guarded_control': True, 'voice_agent': 'conversation.ai'})
    hass.states.async_set('lock.front', 'locked')
    calls = async_mock_service(hass, 'lock', 'unlock')
    async def main(_agent, user_input):
        if 'unlock' in user_input.text:
            await rt.control.propose(current_session.get(), [{'entity_id': 'lock.front', 'action': 'unlock'}], user_input.context)
        return response('Please clarify')
    with patch.object(obj, '_guarded_configuration', return_value=True), patch.object(obj, '_converse', side_effect=main), patch('custom_components.sentient.control.async_should_expose', return_value=True):
        await obj.async_process(request('unlock the front door'))
        await obj.async_process(request('yes', device='bedroom'))
        assert not calls
        await obj.async_process(request('no'))
        await obj.async_process(request('yes'))
        assert not calls


async def test_user_permissions_are_checked_independently_of_exposure(hass):
    _, session = active()
    hass.states.async_set('light.lamp', 'off')
    calls = async_mock_service(hass, 'light', 'turn_on')
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.check_entity.return_value = False
    with patch('custom_components.sentient.control.async_should_expose', return_value=True), patch.object(hass.auth, 'async_get_user', AsyncMock(return_value=user)):
        result = await Control(hass, {}, Mock()).propose(session, [{'entity_id': 'light.lamp', 'action': 'turn_on'}], Context(user_id='limited'))
    assert result.get('error') and not calls


async def test_temperature_and_cover_confirmation(hass):
    control = Control(hass, {'voice_unlock': True}, Mock())
    hass.states.async_set('climate.lounge', 'heat', {'temperature': 19})
    hass.states.async_set('cover.gate', 'closed')
    assert not control.needs_confirmation([{'entity_id': 'climate.lounge', 'action': 'set_temperature', 'temperature': 20}])
    assert control.needs_confirmation([{'entity_id': 'climate.lounge', 'action': 'set_temperature', 'temperature': 23}])
    assert control.needs_confirmation([{'entity_id': 'cover.gate', 'action': 'open_cover'}])
    assert not control.needs_confirmation([{'entity_id': 'cover.gate', 'action': 'stop_cover'}])


async def test_model_cannot_end_an_active_discussion(hass):
    from tests.test_phase3 import _setup
    from custom_components.sentient.voice_api import SessionTool
    entry = await _setup(hass, conversation_sessions=True)
    session = entry.runtime_data.sessions.get(request('start'))
    session.running = True
    session.active = True
    token = current_session.set(session)
    ctx = llm.LLMContext(platform='test', context=Context(), language='en', assistant='conversation', device_id=None)
    try:
        result = await SessionTool().async_call(hass, llm.ToolInput(tool_name='sentient_session', tool_args={'active': False}), ctx)
    finally:
        current_session.reset(token)
    assert session.active and result['state'] == 'discussion_idle'


async def test_guarded_configuration_uses_selected_subentry(hass):
    from types import MappingProxyType
    from homeassistant.config_entries import ConfigSubentry
    from homeassistant.helpers import entity_registry as er

    entry = MockConfigEntry(domain='openai_conversation', options={'llm_hass_api': ['assist']})
    entry.add_to_hass(hass)
    sub = ConfigSubentry(data=MappingProxyType({'llm_hass_api': [GUARDED_API]}),
                         subentry_type='conversation', title='Guarded', unique_id=None)
    hass.config_entries.async_add_subentry(entry, sub)
    registered = er.async_get(hass).async_get_or_create(
        'conversation', 'openai_conversation', 'guarded-sub', config_entry=entry,
        config_subentry_id=sub.subentry_id)
    obj, _ = agent(hass, {'voice_unlock': True, 'guarded_control': True, 'voice_agent': registered.entity_id})
    assert obj._guarded_configuration()
    hass.config_entries.async_update_subentry(entry, sub, data={'llm_hass_api': [GUARDED_API, 'assist']})
    assert not obj._guarded_configuration()


async def test_undo_cancels_an_unrelated_pending_confirmation(hass):
    obj, rt = agent(hass, {'voice_unlock': True, 'guarded_control': True, 'voice_undo': True, 'voice_agent': 'conversation.ai'})
    session = rt.sessions.get(request('start'))
    session.pending = {'summary': 'unlock front', 'turn': 0,
                       'expires': dt_util.utcnow() + timedelta(seconds=60)}
    with patch.object(obj, '_guarded_configuration', return_value=True):
        await obj.async_process(request('undo that'))
    assert session.pending is None


async def test_feature_settings_apply_without_restart_and_clear_pending_actions(hass):
    from tests.test_phase3 import _setup
    from custom_components.sentient import _async_options_updated

    entry = await _setup(hass)
    rt = entry.runtime_data
    session = rt.sessions.get(request('start'))
    session.pending = {'summary': 'unlock'}
    hass.config_entries.async_update_entry(entry, options={
        **entry.options, 'conversation_sessions': True, 'voice_undo': True,
        'security_incidents': True, 'session_seconds': 120})
    await _async_options_updated(hass, entry)
    assert rt.sessions.seconds == 120
    assert rt.sessions.options['conversation_sessions']
    assert rt.control.options['voice_undo']
    assert rt.incidents.enabled
    assert session.closed and session.pending is None


@pytest.mark.parametrize("tool_name,args", [
    ("sentient_remind", {"message": "Check the washing.", "minutes": 10, "offer": True}),
    ("sentient_watch", {"what": "Window opening", "entity": "binary_sensor.window", "to_state": "on", "offer": True}),
    ("sentient_remind", {"minutes": 10, "then_do": [{"action": "light.turn_off", "target": "light.test"}]}),
])
async def test_real_offer_is_confirmed_once(hass, tool_name, args):
    from custom_components.sentient.llm_api import RemindTool, WatchTool
    from custom_components.sentient.speech import SpeechRouter
    from custom_components.sentient.watches import WatchManager

    options = {"conversation_sessions": True, "conversation_style": "natural",
               "voice_agent": "conversation.primary", "watch_actions": True}
    obj, rt = agent(hass, options)
    rt.speech = SpeechRouter(hass, options)
    rt.watches = WatchManager(hass, "offer-test", options, rt.speech)
    hass.states.async_set("binary_sensor.window", "off")
    hass.states.async_set("light.test", "on")
    llm_context = llm.LLMContext(platform=DOMAIN, context=Context(), language="en", assistant=None, device_id=None)
    tool = RemindTool() if tool_name == "sentient_remind" else WatchTool()

    async def model(_agent_id, _request):
        prepared = await tool.async_call(hass, llm.ToolInput(tool_name, args), llm_context)
        assert prepared["status"] == "awaiting_confirmation"
        return response("Shall I set that up?")

    with patch("custom_components.sentient.llm_api._runtime", return_value=rt), \
            patch("custom_components.sentient.acting.exposed", return_value=True), \
            patch.object(obj, "_converse", side_effect=model) as provider:
        offer = await obj.async_process(request("I should check on that later"))
        assert offer.continue_conversation and offer.response.speech["plain"]["speech"].startswith("Shall I ")
        assert not rt.watches._watches
        result = await obj.async_process(request("Yes"))
        assert result.response.speech["plain"]["speech"] == "Done."
        assert len(rt.watches._watches) == 1
        again = await obj.async_process(request("Yes"))
        assert "no prepared action" in again.response.speech["plain"]["speech"]
        assert provider.call_count == 1


@pytest.mark.parametrize("turns,replies", [
    (["Is it on?", "the kitchen one"], ["Which one?", "The light is on."]),
    (["The sun is out"], ["It is a bright day."]),
    (["Can you lock the door?"], ["There is no controllable lock. Shall I lock the door?"]),
])
async def test_bare_yes_does_not_reuse_an_offer_or_a_clarification(hass, turns, replies):
    options = {"conversation_sessions": True, "voice_agent": "conversation.primary"}
    obj, _ = agent(hass, options)
    with patch.object(obj, "_converse", AsyncMock(side_effect=[response(text) for text in replies])) as provider:
        for text in turns:
            result = await obj.async_process(request(text))
        assert "Shall I lock" not in result.response.speech["plain"]["speech"]
        yes = await obj.async_process(request("Yes"))
        assert "no prepared action" in yes.response.speech["plain"]["speech"]
        assert provider.await_count == len(turns)


async def test_bare_yes_still_answers_a_house_question(hass):
    obj, rt = agent(hass, {"conversation_sessions": True})
    rt.speech = SimpleNamespace(guest_mode=False, async_take_answer=AsyncMock(return_value="Thanks for letting me know."))
    user_input = replace(request("Yes"), satellite_id="assist_satellite.test")
    with patch.object(obj, "_converse", AsyncMock()) as provider:
        result = await obj.async_process(user_input)
    assert result.response.speech["plain"]["speech"] == "Thanks for letting me know."
    rt.speech.async_take_answer.assert_awaited_once_with(user_input.satellite_id, "Yes")
    provider.assert_not_awaited()


async def test_bare_yes_after_a_structured_device_choice_is_not_confirmation(hass):
    from custom_components.sentient.clarification import offer

    options = {"conversation_sessions": True, "specific_clarification": True,
               "conversation_style": "natural", "voice_agent": "conversation.primary"}
    obj, _ = agent(hass, options)
    hass.states.async_set("light.first", "on")
    hass.states.async_set("light.second", "off")

    async def model(_agent_id, user_input):
        session = current_session.get()
        if user_input.text == "Is it on?":
            await offer(hass, session, ["light.first", "light.second"], user_input.context)
            return response("Which light?")
        assert session.clarification_resolution["entities"] == ["light.second"]
        return response("The second light is off.")

    with patch("custom_components.sentient.clarification.async_should_expose", return_value=True), \
            patch.object(obj, "_converse", side_effect=model) as provider:
        assert "Which device" in (await obj.async_process(request("Is it on?"))).response.speech["plain"]["speech"]
        assert "is off" in (await obj.async_process(request("2"))).response.speech["plain"]["speech"]
        assert "no prepared action" in (await obj.async_process(request("Yes"))).response.speech["plain"]["speech"]
        assert provider.call_count == 2


async def test_bare_yes_without_sessions_needs_a_question_or_pending_action(hass):
    from homeassistant.components.conversation import chat_log
    from homeassistant.helpers import chat_session

    obj, _ = agent(hass, {"voice_agent": "conversation.primary"})
    with patch.object(obj, "_converse", AsyncMock(return_value=response("The last reading was 20 degrees."))) as provider:
        yes = request("Yes", cid=None)
        assert "no prepared action" in (await obj.async_process(yes)).response.speech["plain"]["speech"]
        provider.assert_not_awaited()
        with chat_session.async_get_chat_session(hass, None) as session, \
                chat_log.async_get_chat_log(hass, session, yes) as log:
            log.async_add_assistant_content_without_tools(conversation.AssistantContent(
                agent_id="conversation.primary", content="Did you mean the earlier reading?"))
            assert "last reading" in (await obj.async_process(replace(yes, conversation_id=session.conversation_id))
                                      ).response.speech["plain"]["speech"]
        provider.assert_awaited_once()


async def test_schedule_read_back_survives_the_hand_over_to_the_main_agent(hass):
    """Live 7 Dec (1.42.0): 'set the heating to 19 tomorrow at 7am' through the Sentient-with-backup agent. The main
    agent's sentient_alarm prepared the read-back inside its own chat log, but by the time Sentient checked the reply
    that chat log had closed, so the question was dropped and the voice said "I couldn't confirm…"."""
    from homeassistant.components.conversation import async_get_chat_log
    from homeassistant.helpers import chat_session

    from custom_components.sentient.alarm_confirmation import approved

    options = {"conversation_sessions": True, "conversation_style": "natural", "voice_agent": "conversation.primary"}
    obj, rt = agent(hass, options)
    rt.alarm_confirmations = {}
    schedule = {"name": "Heating 19", "time": "07:00", "days": [], "date": "2026-12-08", "description": "",
                "routine": None, "routine_details": None, "silent": True, "id": None, "user_id": None,
                "actions": [{"action": "climate.set_temperature", "target": {"entity_id": "climate.heating"},
                             "data": {"temperature": 19}}]}
    seen = {}

    async def model(_agent_id, user_input):
        # what the main agent does: its own chat session and chat log, with the tool called inside them
        with chat_session.async_get_chat_session(hass, user_input.conversation_id) as session, \
                async_get_chat_log(hass, session, user_input):
            llm_context = llm.LLMContext(platform=DOMAIN, context=user_input.context, language="en",
                                         assistant=None, device_id=user_input.device_id)
            assert approved(rt, llm_context, schedule, False) is False
            seen["cid"] = session.conversation_id
        out = response("Okay, I'll set the heating to 19 at 7.")
        out.conversation_id = seen["cid"]
        return out

    with patch.object(obj, "_converse", side_effect=model), \
            patch("custom_components.sentient.alarms.describe_schedule", return_value="At 7am tomorrow, set Heating to 19°C."):
        offer = await obj.async_process(request("Set the heating to 19 degrees tomorrow at 7am", cid=None))
    said = offer.response.speech["plain"]["speech"]
    assert said.endswith("Shall I set that up?"), said
    assert offer.continue_conversation
    assert len(rt.alarm_confirmations) == 1  # still waiting for the person's yes; nothing was set


async def test_another_turns_read_back_is_not_claimed(hass):
    """The context check: a read-back prepared for an earlier turn is never put in this turn's mouth."""
    obj, rt = agent(hass, {"conversation_sessions": True, "voice_agent": "conversation.primary"})
    from homeassistant.util import dt as dt_util

    rt.alarm_confirmations = {("one", "kitchen", None): {
        "schedule": {}, "turn": 1, "until": dt_util.utcnow() + timedelta(minutes=2), "context_id": "someone-else"}}
    with patch.object(obj, "_converse", AsyncMock(return_value=response("The heating is at 21."))):
        result = await obj.async_process(request("What's the heating at?"))
    assert "Shall I set that up?" not in result.response.speech["plain"]["speech"]


async def test_undo_without_guarded_control_goes_to_the_ai_not_a_raw_refusal(hass):
    obj, rt = agent(hass, {'conversation_sessions': True, 'voice_undo': True})
    with patch.object(obj, '_async_process_legacy', AsyncMock(return_value=response('I put the lamp back on.'))) as process:
        result = await obj.async_process(request('undo that'))
    assert process.called
    speech = result.response.speech['plain']['speech']
    assert 'guarded' not in speech.lower() and speech == 'I put the lamp back on.'


async def test_guarded_undo_with_nothing_to_undo_speaks_plainly(hass):
    obj, rt = agent(hass, {'voice_unlock': True, 'guarded_control': True, 'voice_undo': True, 'voice_agent': 'conversation.ai'})
    with patch.object(obj, '_guarded_configuration', return_value=True):
        result = await obj.async_process(request('undo that'))
    assert result.response.speech['plain']['speech'] == "There's nothing I changed recently that I can put back."
