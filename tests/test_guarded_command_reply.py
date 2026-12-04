"""Run the Assist intent stage with a scripted provider and real guarded tools."""
from types import MappingProxyType
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.assist_pipeline.pipeline import (
    Pipeline, PipelineEventType, PipelineInput, PipelineRun, PipelineStage,
)
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import chat_session, entity_registry, llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.sessions import GUARDED_API
from tests.test_phase3 import _setup

LAMP = 'light.desk_lamp'
NAME = 'Desk Lamp'
SWITCH = 'switch.test_switch'
SWITCH_NAME = 'Test Switch'


def power(entity_id=LAMP, action='turn_on', **settings):
    return llm.ToolInput('sentient_control', {'actions': [dict(entity_id=entity_id, action=action, **settings)]})


async def completion(reply):
    message = {'role': 'assistant'}
    if isinstance(reply, str):
        message['content'] = reply
    else:
        message['tool_calls'] = [{'function': {'name': tool.tool_name, 'arguments': tool.tool_args}} for tool in reply]
    yield {'message': message, 'done': True}


@pytest.fixture
async def assist(hass):
    assert await async_setup_component(hass, 'homeassistant', {})
    assert await async_setup_component(hass, 'assist_pipeline', {})
    subentry = ConfigSubentry(data=MappingProxyType({'model': 'synthetic', 'llm_hass_api': [GUARDED_API]}),
                              subentry_type='conversation', title='Synthetic provider', unique_id=None)
    provider = MockConfigEntry(domain='ollama', version=3, minor_version=3, data={'url': 'http://example.invalid'})
    provider.add_to_hass(hass)
    hass.config_entries.async_add_subentry(provider, subentry)
    client = AsyncMock()
    with patch('homeassistant.components.ollama.ollama.AsyncClient', return_value=client):
        assert await hass.config_entries.async_setup(provider.entry_id)
        await hass.async_block_till_done()
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_entity_id('conversation', provider.domain, subentry.subentry_id)
    assert provider_id
    rounds = client.chat
    sentient = await _setup(hass, guarded_control=True, voice_agent=provider_id, voice_undo=True,
                            conversation_sessions=True, conversation_style='natural', focused_tools=True)
    agent_id = registry.async_get_entity_id('conversation', sentient.domain, f'{sentient.entry_id}_voice')
    assert agent_id

    def expose(entity_id, name):
        hass.states.async_set(entity_id, 'off', {'friendly_name': name})
        async_expose_entity(hass, 'conversation', entity_id, True)

    expose(LAMP, NAME)
    calls = []
    behaviour = {'default': 'report'}

    async def change(call):
        calls.append(call)
        report = behaviour.get(call.data['entity_id'], behaviour['default'])
        if report == 'failed':
            raise HomeAssistantError('Synthetic dispatch error')
        if report == 'report':
            entity = hass.states.get(call.data['entity_id'])
            hass.states.async_set(entity.entity_id, 'on' if call.service == 'turn_on' else 'off',
                                  entity.attributes, context=call.context)

    hass.services.async_register('light', 'turn_on', change)
    hass.services.async_register('light', 'turn_off', change)
    expose(SWITCH, SWITCH_NAME)
    hass.services.async_register('switch', 'turn_on', change)
    hass.services.async_register('switch', 'turn_off', change)

    async def turn(text, *replies, cid=None, language='en', context=None, satellite=None, tts=None):
        rounds.reset_mock()
        rounds.side_effect = [completion(reply) for reply in replies]
        events = []
        pipeline = Pipeline(conversation_engine=agent_id, conversation_language=language, language=language,
                            name='Synthetic Assist', stt_engine=None, stt_language=None,
                            tts_engine='tts.synthetic' if tts else None,
                            tts_language=None, tts_voice=None, wake_word_entity=None, wake_word_id=None)
        run = PipelineRun(hass, context or Context(), pipeline, PipelineStage.INTENT,
                          PipelineStage.TTS if tts else PipelineStage.INTENT, events.append)
        if tts:
            run.tts_stream = tts
        with chat_session.async_get_chat_session(hass, cid) as session:
            request = PipelineInput(run=run, session=session, intent_input=text, device_id='test_speaker',
                                    satellite_id=satellite)
            if tts:
                with patch.object(PipelineRun, 'prepare_text_to_speech', new_callable=AsyncMock):
                    await request.validate()
            else:
                await request.validate()
            await request.execute()
        assert not [event.data for event in events if event.type == PipelineEventType.ERROR]
        result, = [event.data['intent_output'] for event in events if event.type == PipelineEventType.INTENT_END]
        speech = result['response']['speech'].get('plain', {}).get('speech', '')
        return speech, result['continue_conversation'], result['conversation_id']

    return turn, rounds, calls, behaviour, expose, sentient.runtime_data


@pytest.mark.parametrize(('entity_id', 'name', 'asked', 'language', 'action', 'expected'), [
    (LAMP, NAME, 'Turn on the Desk Lamp', 'en', 'turn_on', 'Home Assistant reports that Desk Lamp is on.'),
    (LAMP, NAME, 'Wyłącz Desk Lamp', 'pl-PL', 'turn_off', 'Home Assistant zgłasza, że urządzenie Desk Lamp jest wyłączone.'),
    (SWITCH, SWITCH_NAME, 'Turn the Test Switch off', 'en', 'turn_off', 'Home Assistant reports that Test Switch is off.'),
    (SWITCH, SWITCH_NAME, 'Wyłącz Test Switch', 'pl-PL', 'turn_off', 'Home Assistant zgłasza, że urządzenie Test Switch jest wyłączone.'),
])
async def test_verified_power_reply_uses_one_provider_round_and_keeps_history(
    hass, assist, entity_id, name, asked, language, action, expected,
):
    turn, rounds, calls, _, _, rt = assist
    if action == 'turn_off':
        hass.states.async_set(entity_id, 'on', {'friendly_name': name})
    speech, listen, cid = await turn(asked, [power(entity_id, action)], language=language)
    rounds.assert_awaited_once()
    first_prompt = rounds.call_args.kwargs['messages'][0].content
    assert f'Exact device named in this request: {entity_id}' in first_prompt
    assert len(calls) == 1 and calls[0].service == action and calls[0].data['entity_id'] == entity_id
    assert speech == expected and not listen
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert [message.role for message in log.content[-4:]] == ['user', 'assistant', 'tool_result', 'assistant']
    assert log.content[-1].content == expected and not log.unresponded_tool_results
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert session.task_state == 'completed' and session.entities == [entity_id]
    assert bool(session.undo) == (entity_id == LAMP)

    # A normal follow-up sees the local reply in the same provider history.
    reply, listen, followup_cid = await turn('How should we plan the lighting?', 'Which room comes first?', cid=cid)
    rounds.assert_awaited_once()
    assert any(message.role == 'assistant' and message.content == expected for message in rounds.call_args.kwargs['messages'])
    assert reply == 'Which room comes first?' and listen and followup_cid == cid
    assert len(calls) == 1


@pytest.mark.parametrize(('asked', 'first_reply', 'state', 'expected'), [
    ('Turn on the Desk Lamp', [power()], 'silent', 'result not yet confirmed'),
    ('Turn on the Desk Lamp', [power()], 'failed', 'request failed'),
    ('Turn on the Desk Lamp and then dim it', [power()], 'report', 'reported the requested state'),
    ('Turn on the Desk Lamp and check the temperature', [power()], 'report', 'reported the requested state'),
    ('wlacz Desk Lamp', [power()], 'report', 'reported the requested state'),
    ('Is the Desk Lamp on?', [llm.ToolInput('sentient_devices', {'mode': 'status', 'query': LAMP})],
     'report', 'The lamp is off.'),
    ('Turn on the Desk Lamp', [power(brightness_pct=50)], 'report', 'result not yet confirmed'),
    ('Run the bedtime script', [power('script.bedtime')], 'report', 'The script requires its usual route.'),
    ('Turn off the Test Switch', [power(SWITCH, 'turn_off')], 'silent', 'result not yet confirmed'),
    ('Turn off the Test Switch', [power(SWITCH, 'turn_off')], 'failed', 'request failed'),
    ('Turn off the Test Switch and check the temperature', [power(SWITCH, 'turn_off')], 'report',
     'reported the requested state'),
])
async def test_out_of_scope_and_unverified_results_keep_the_provider_reply_round(
    hass, assist, asked, first_reply, state, expected,
):
    turn, rounds, calls, behaviour, expose, _ = assist
    behaviour['default'] = state
    expose('script.bedtime', 'Bedtime')
    hass.states.async_set(SWITCH, 'on', {'friendly_name': SWITCH_NAME})
    device_called = first_reply[0].tool_name == 'sentient_control' and 'script' not in asked
    second_reply = 'The action is complete.' if device_called else expected
    speech, _, _ = await turn(asked, first_reply, second_reply)
    assert rounds.await_count == 2
    assert len(calls) == device_called
    assert expected in speech and 'Synthetic dispatch error' not in speech


@pytest.mark.parametrize(('name', 'asked'), [(NAME, 'Turn on the Desk Lamp'), (SWITCH_NAME, 'Turn off the Test Switch')])
async def test_ambiguous_name_keeps_clarification_instead_of_fast_reply(assist, name, asked):
    turn, rounds, calls, _, expose, _ = assist
    expose('light.other_lamp', name)
    speech, listen, _ = await turn(asked, [llm.ToolInput('sentient_devices', {'query': name})], 'Which room is it in?')
    assert rounds.await_count == 2
    assert 'Exact device named in this request' not in rounds.call_args_list[0].kwargs['messages'][0].content
    assert speech == 'Which room is it in?' and listen and not calls


async def test_switch_on_requires_confirmation_and_cannot_be_replayed_or_undone(hass, assist):
    turn, rounds, calls, _, _, _ = assist
    speech, listen, cid = await turn('Turn on the Test Switch', [power(SWITCH)], 'Done.')
    assert rounds.await_count == 2
    assert 'Exact device named in this request' not in rounds.call_args_list[0].kwargs['messages'][0].content
    assert speech.startswith('Shall I turn on Test Switch') and listen and not calls
    assert hass.states.get(SWITCH).state == 'off'
    speech, listen, confirm_cid = await turn('Yes', cid=cid)
    assert not listen and confirm_cid == cid
    rounds.assert_not_awaited()
    assert len(calls) == 1 and calls[0].service == 'turn_on' and 'reported' in speech
    assert hass.states.get(SWITCH).state == 'on'
    speech, _, _ = await turn('Yes', cid=cid)
    assert 'no prepared action' in speech and len(calls) == 1
    rounds.assert_not_awaited()
    speech, _, _ = await turn('Undo that', cid=cid)
    assert 'no recent verified light action to undo' in speech and len(calls) == 1
    rounds.assert_not_awaited()


@pytest.mark.parametrize(('entity_id', 'name'), [(LAMP, NAME), (SWITCH, SWITCH_NAME)])
async def test_undo_after_a_local_power_reply(hass, assist, entity_id, name):
    turn, rounds, calls, _, _, _ = assist
    hass.states.async_set(entity_id, 'on', {'friendly_name': name})
    _, _, cid = await turn(f'Turn off the {name}', [power(entity_id, 'turn_off')])
    rounds.assert_awaited_once()
    assert len(calls) == 1 and hass.states.get(entity_id).state == 'off'

    speech, _, _ = await turn('Undo that', cid=cid)
    rounds.assert_not_awaited()
    if entity_id == LAMP:
        assert 'sent the request' in speech and hass.states.get(LAMP).state == 'on'
        assert [call.service for call in calls] == ['turn_off', 'turn_on']
    else:
        assert 'no recent verified light action to undo' in speech and hass.states.get(SWITCH).state == 'off'
        assert len(calls) == 1


async def test_late_tool_round_cannot_take_the_fast_path(assist):
    turn, rounds, calls, _, _, _ = assist
    speech, listen, _ = await turn('Turn on the Desk Lamp', [llm.ToolInput('sentient_devices', {'query': NAME})],
                                  [power()], 'Done.')
    assert rounds.await_count == 3 and len(calls) == 1
    assert 'reported the requested state' in speech and not listen


async def test_partial_batch_keeps_both_outcomes(assist):
    turn, rounds, calls, behaviour, expose, _ = assist
    other = 'light.reading_lamp'
    expose(other, 'Reading Lamp')
    behaviour[other] = 'silent'
    batch = llm.ToolInput('sentient_control', {'actions': [power().tool_args['actions'][0],
                                                           power(other).tool_args['actions'][0]]})
    speech, _, _ = await turn('Turn on both lamps', [batch], 'Both lights are on.')
    assert rounds.await_count == 2 and [call.data['entity_id'] for call in calls] == [LAMP, other]
    assert 'Desk Lamp: reported the requested state' in speech
    assert 'Reading Lamp: request sent; result not yet confirmed' in speech


async def test_another_tool_in_the_same_round_keeps_the_provider_reply(assist):
    turn, rounds, calls, _, _, _ = assist
    lookup = llm.ToolInput('sentient_devices', {'query': NAME})
    speech, _, _ = await turn('Turn on the Desk Lamp', [power(), lookup], 'Done.')
    assert rounds.await_count == 2 and len(calls) == 1
    assert 'reported the requested state' in speech


async def test_existing_discussion_is_not_short_circuited(assist):
    turn, rounds, calls, _, _, _ = assist
    _, listen, cid = await turn('How should we plan the lighting?', 'Which room comes first?')
    assert listen
    speech, listen, next_cid = await turn('Turn on the Desk Lamp', [power()], 'Done.', cid=cid)
    assert rounds.await_count == 2 and len(calls) == 1
    assert 'reported the requested state' in speech and not listen and next_cid == cid


@pytest.mark.parametrize('restriction', ['never_touch', 'read_only', 'unexposed'])
@pytest.mark.parametrize(('entity_id', 'name', 'action'), [(LAMP, NAME, 'on'), (SWITCH, SWITCH_NAME, 'off')])
async def test_the_original_guards_still_decide_control(hass, hass_read_only_user, assist, restriction, entity_id, name, action):
    turn, rounds, calls, _, _, rt = assist
    if restriction == 'never_touch':
        rt.options['never_entities'] = [entity_id]
    if restriction == 'unexposed':
        async_expose_entity(hass, 'conversation', entity_id, False)
    context = Context(user_id=hass_read_only_user.id if restriction == 'read_only' else None)
    speech, _, _ = await turn(f'Turn {action} the {name}', [power(entity_id, f'turn_{action}')],
                              'The device could not be controlled.', context=context)
    assert rounds.await_count == 2 and not calls
    assert speech == 'The device could not be controlled.'


@pytest.mark.parametrize(('enabled', 'satellite', 'report'), [
    (True, 'assist_satellite.desk', 'report'),
    (False, 'assist_satellite.desk', 'report'),
    (True, None, 'report'),
    (True, 'assist_satellite.desk', 'silent'),
    (True, 'assist_satellite.desk', 'failed'),
])
async def test_verified_power_option_skips_real_assist_tts(hass, assist, enabled, satellite, report):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options['quiet_verified_power'] = enabled
    behaviour['default'] = report
    tts = Mock(supports_streaming_input=True)
    speech, listen, cid = await turn('Turn on the Desk Lamp', [power()], 'Done.',
                                     satellite=satellite, tts=tts)
    assert len(calls) == 1 and not listen
    tts.async_set_message_stream.assert_not_called()
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert all(item.content for item in log.content if item.role == 'assistant' and not item.tool_calls)
    if enabled and satellite and report == 'report':
        assert speech == ''
        tts.async_set_message.assert_not_called()
        rounds.assert_awaited_once()
        assert log.content[-1].content == 'Home Assistant reports that Desk Lamp is on.'
    else:
        assert speech
        tts.async_set_message.assert_called_once_with(speech)
        if report != 'report':
            assert ('failed' if report == 'failed' else 'not yet confirmed') in speech


async def test_quiet_success_option_does_not_mute_confirmation(assist):
    turn, _, calls, _, _, rt = assist
    rt.options['quiet_verified_power'] = True
    tts = Mock(supports_streaming_input=True)
    speech, listen, _ = await turn('Turn on the Test Switch', [power(SWITCH)], 'Done.',
                                   satellite='assist_satellite.desk', tts=tts)
    assert speech.endswith('?') and listen and not calls
    tts.async_set_message.assert_called_once_with(speech)
