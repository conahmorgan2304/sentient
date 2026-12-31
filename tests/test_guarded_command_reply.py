"""Run the Assist intent stage with a scripted provider and real guarded tools."""
from types import MappingProxyType
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.assist_pipeline.pipeline import (
    Pipeline, PipelineEventType, PipelineInput, PipelineRun, PipelineStage,
)
from homeassistant.components.conversation.chat_log import (
    DATA_CHAT_LOGS, AssistantContent, ToolResultContent, current_chat_log,
)
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.components.media_player.intent import async_setup_intents
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import Context, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry, chat_session, entity_registry, intent, llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.sessions import GUARDED_API
from custom_components.sentient.voice_actions import (
    GuardedPowerReply, light_requests, playback_request, quiet_candidate, run_request, track_request,
)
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
async def assist(hass, request):
    api = getattr(request, 'param', GUARDED_API)
    assert await async_setup_component(hass, 'homeassistant', {})
    assert await async_setup_component(hass, 'assist_pipeline', {})
    subentry = ConfigSubentry(data=MappingProxyType({'model': 'synthetic', 'llm_hass_api': [api]}),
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
    sentient = await _setup(hass, guarded_control=api == GUARDED_API, voice_agent=provider_id, voice_undo=True,
                            conversation_sessions=True, conversation_style='natural', focused_tools=True,
                            local_commands=False)  # the guarded AI route itself; test_local_commands covers the other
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
        if report in ('report', 'apply'):
            entity = hass.states.get(call.data['entity_id'])
            attributes = dict(entity.attributes)
            if report == 'apply' and 'brightness_pct' in call.data:
                attributes['brightness'] = round(255 * call.data['brightness_pct'] / 100)
            if report == 'apply' and 'rgb_color' in call.data:
                attributes['rgb_color'] = tuple(call.data['rgb_color'])
            hass.states.async_set(entity.entity_id, 'on' if call.service == 'turn_on' else 'off',
                                  attributes, context=call.context)

    hass.services.async_register('light', 'turn_on', change)
    hass.services.async_register('light', 'turn_off', change)
    expose(SWITCH, SWITCH_NAME)
    hass.services.async_register('switch', 'turn_on', change)
    hass.services.async_register('switch', 'turn_off', change)

    async def turn(text, *replies, cid=None, language='en', context=None, satellite=None, tts=None, device='test_speaker'):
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
            request = PipelineInput(run=run, session=session, intent_input=text, device_id=device,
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
    if asked == 'Is the Desk Lamp on?':  # instant answers are always on: a plain state question needs no AI round
        assert speech == 'No, the Desk Lamp is off.' and not rounds.await_count and not calls
        return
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
    assert "nothing I changed recently" in speech and len(calls) == 1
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
        assert "nothing I changed recently" in speech and hass.states.get(SWITCH).state == 'off'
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


# --- brightness, colour and next/previous track -------------------------------------------------------

SPEAKER = 'media_player.kitchen_speaker'
SPEAKER_NAME = 'Kitchen Speaker'
SKIP = 48  # NEXT_TRACK | PREVIOUS_TRACK


@pytest.fixture
def speaker(hass, assist):
    """A playing speaker whose next and previous track services follow `behaviour['speaker']`."""
    _, _, calls, behaviour, expose, _ = assist
    expose(SPEAKER, SPEAKER_NAME)
    set_speaker(hass, 'playing')
    behaviour['speaker'] = 'apply'

    async def change(call):
        calls.append(call)
        how = behaviour['speaker']
        if how == 'failed':
            raise HomeAssistantError('Synthetic dispatch error')
        entity = hass.states.get(call.data['entity_id'])
        if how in ('apply', 'untagged'):
            attributes = {**entity.attributes, 'media_title': f'Track {len(calls)}', 'media_content_id': f'track-{len(calls)}'}
            hass.states.async_set(entity.entity_id, entity.state, attributes,
                                  context=call.context if how == 'apply' else None)

    hass.services.async_register('media_player', 'media_next_track', change)
    hass.services.async_register('media_player', 'media_previous_track', change)
    return SPEAKER


def set_speaker(hass, state, features=SKIP, entity_id=SPEAKER, name=SPEAKER_NAME):
    hass.states.async_set(entity_id, state, {'friendly_name': name, 'supported_features': features,
                                             'media_title': 'First track', 'media_content_id': 'first'})


@pytest.fixture
async def native_skip(hass, assist, speaker):
    """Run HA's actual media intent and chat tool loop with a scripted Google-shaped provider."""
    await async_setup_intents(hass)
    turn, _, _, behaviour, _, rt = assist
    rt.options.update(guarded_control=False, quiet_verified_power=True)
    behaviour['speaker'] = 'silent'

    async def run(asked, intent_type='HassMediaNext', args=None, *, alter=None, lookalike=False,
                  twice=False, after_tool=None, **kwargs):
        full_name = f'homecontrol__media_player__{intent_type}'
        receipts = []

        def serialise(result):
            content = original_as_dict(result)
            # The pinned HA harness predates the result envelope in the Google trace.
            if 'result' not in content:
                payload = content['tool_result']
                data = payload.get('data', {})
                if data.get('targets') == []:
                    payload = {**payload, 'data': {key: value for key, value in data.items() if key != 'targets'}}
                content.update(tool_result=payload, result={'data': payload, 'error': bool(payload.get('error'))})
            if alter:
                content = alter(content)
            receipts.append(content)
            return content

        async def provider(agent, request):
            log = current_chat_log.get()
            context = request.as_llm_context('google_generative_ai_conversation')
            api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, context)
            handler = next(handler for handler in intent.async_get(hass) if handler.intent_type == intent_type)
            tool = llm.NamespacedTool('homecontrol__media_player', llm.IntentTool(intent_type, handler))
            if lookalike:
                tool = Mock(spec=llm.Tool, async_call=AsyncMock(side_effect=tool.async_call))
                tool.name = full_name
            api.tools = [tool]
            log.llm_api = api
            tool_args = {'domain': ['media_player']} if args is None else args
            calls = [llm.ToolInput(full_name, tool_args) for _ in range(2 if twice else 1)]
            async for _ in log.async_add_assistant_content(AssistantContent(agent_id=agent, tool_calls=calls)):
                pass
            if after_tool:
                await after_tool(request)
            raise HomeAssistantError('Google failed after the native tool result')

        original_as_dict = ToolResultContent.as_dict
        with (
            patch.object(BackedUpAgent, '_local_track_skip', new_callable=AsyncMock, return_value=None),
            patch.object(ToolResultContent, 'as_dict', serialise),
            patch.object(BackedUpAgent, '_converse', side_effect=provider) as converse,
        ):
            reply = await turn(asked, **kwargs)
        converse.assert_awaited_once()
        return reply, [content for content in receipts if content['tool_name'] == full_name]

    return run


@pytest.mark.parametrize(('asked', 'language', 'intent_type', 'service', 'expected'), [
    ('następna piosenka', 'pl-PL', 'HassMediaNext', 'media_next_track',
     'Home Assistant wysłał polecenie następnego utworu do urządzenia Kitchen Speaker. '
     'Nie udało mi się potwierdzić odtwarzania.'),
    ('poprzednia piosenka', 'pl-PL', 'HassMediaPrevious', 'media_previous_track',
     'Home Assistant wysłał polecenie poprzedniego utworu do urządzenia Kitchen Speaker. '
     'Nie udało mi się potwierdzić odtwarzania.'),
    ('Next song', 'en', 'HassMediaNext', 'media_next_track',
     "Home Assistant sent the next-track command to Kitchen Speaker. I couldn't verify playback."),
])
@pytest.mark.parametrize(('quiet', 'satellite'), [(True, 'assist_satellite.desk'), (False, 'assist_satellite.desk'), (True, None)])
async def test_native_skip_receipt_recovers_assist_reply(
    assist, native_skip, asked, language, intent_type, service, expected, quiet, satellite,
):
    _, _, calls, _, _, rt = assist
    rt.options['quiet_verified_power'] = quiet
    tts = Mock(supports_streaming_input=True)
    (speech, listen, _), receipts = await native_skip(
        asked, intent_type, language=language, satellite=satellite, tts=tts,
    )
    assert receipts and receipts[0]['result'] == {
        'data': {'speech': {}, 'response_type': 'action_done', 'data': {
            'success': [{'name': SPEAKER_NAME, 'type': 'entity', 'id': SPEAKER}], 'failed': [],
        }},
        'error': False,
    }
    assert [(call.service, call.data['entity_id']) for call in calls] == [(service, SPEAKER)]
    assert not listen
    if quiet and satellite:
        assert speech == ''
        tts.async_set_message.assert_not_called()
    else:
        assert speech == expected
        tts.async_set_message.assert_called_once_with(expected)


@pytest.mark.parametrize('evidence', ['untagged', 'late', 'two_active', 'superseded', 'verified'])
async def test_native_skip_distinguishes_acceptance_from_verified_playback(hass, assist, native_skip, evidence):
    _, _, calls, behaviour, expose, rt = assist
    rt.options['quiet_verified_power'] = False
    if evidence in ('verified', 'superseded'):
        behaviour['speaker'] = 'apply'
    elif evidence == 'untagged':
        behaviour['speaker'] = 'untagged'
    if evidence == 'two_active':
        other = 'media_player.bedroom'
        expose(other, 'Bedroom')
        set_speaker(hass, 'playing', entity_id=other, name='Bedroom')

    def report():
        before = hass.states.get(SPEAKER)
        hass.states.async_set(SPEAKER, before.state, {**before.attributes, 'media_title': 'Later track'},
                              context=calls[0].context)

    async def supersede(_request):
        if evidence == 'superseded':
            set_speaker(hass, 'playing')

    tts = Mock(supports_streaming_input=True)
    (speech, listen, _), _ = await native_skip(
        'Next song', args={'name': SPEAKER_NAME}, after_tool=supersede,
        satellite='assist_satellite.desk', tts=tts,
    )
    if evidence == 'late':
        report()
    assert len(calls) == 1 and not listen
    confirmed = 'Home Assistant sent the next-track command to Kitchen Speaker.'
    assert speech == (confirmed if evidence == 'verified' else confirmed + " I couldn't verify playback.")
    tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize('case', [
    'empty', 'malformed', 'failed', 'partial', 'multiple_targets', 'wrong_result_target', 'wrong_named_target',
    'wrong_direction', 'unknown_tool', 'unmatched_call', 'twice', 'mixed', 'non_skip', 'legacy_response',
])
async def test_native_skip_requires_one_matching_intent_receipt_and_dispatch(hass, assist, native_skip, case):
    _, _, calls, behaviour, expose, _ = assist
    behaviour['speaker'] = 'apply' if case != 'legacy_response' else 'silent'
    other = 'media_player.bedroom'
    if case == 'wrong_named_target':
        expose(other, 'Bedroom')
        set_speaker(hass, 'playing', entity_id=other, name='Bedroom')

    def alter(content):
        if case == 'unmatched_call':
            return {**content, 'tool_call_id': 'not-the-executed-call'}
        if case == 'legacy_response':
            return {key: value for key, value in content.items() if key != 'result'}
        result = content['result']
        payload = result['data']
        details = payload['data']
        wrong = {'type': 'entity', 'id': other, 'name': 'Bedroom'}
        if case == 'malformed':
            return {**content, 'result': {'data': [], 'error': False}}
        if case == 'failed':
            return {**content, 'result': {**result, 'error': True}}
        if case == 'empty':
            details = {**details, 'success': []}
        if case == 'partial':
            details = {**details, 'failed': [wrong]}
        if case == 'multiple_targets':
            details = {**details, 'success': [*details['success'], wrong]}
        if case == 'wrong_result_target':
            details = {**details, 'success': [wrong]}
        return {**content, 'result': {**result, 'data': {**payload, 'data': details}}}

    async def mixed(request):
        if case == 'mixed':
            await hass.services.async_call('light', 'turn_on', {'entity_id': LAMP},
                                           blocking=True, context=request.context)

    asked = {'wrong_named_target': 'Next track on the Bedroom', 'non_skip': 'Pause music'}.get(case, 'Next song')
    intent_type = 'HassMediaPrevious' if case == 'wrong_direction' else 'HassMediaNext'
    (speech, listen, _), _ = await native_skip(
        asked, intent_type, {'name': SPEAKER_NAME}, alter=alter, lookalike=case == 'unknown_tool',
        twice=case == 'twice', after_tool=mixed,
    )
    assert len(calls) == (2 if case in ('twice', 'mixed') else 1) and not listen
    if case == 'legacy_response':
        assert speech == "Home Assistant sent the next-track command to Kitchen Speaker. I couldn't verify playback."
    else:
        assert speech == "I couldn't confirm the whole request."


async def test_quiet_assist_still_speaks_when_the_skip_reports_failure(assist, native_skip):
    _, _, calls, _, _, _ = assist

    def failed_receipt(content):
        return {**content, 'result': {'data': {}, 'error': True}}

    tts = Mock(supports_streaming_input=True)
    (speech, listen, _), _ = await native_skip(
        'Next song', satellite='assist_satellite.desk', tts=tts, alter=failed_receipt,
    )
    assert len(calls) == 1 and not listen
    assert speech == "I couldn't confirm the whole request."
    tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize('restriction', ['unexposed', 'never_touch', 'guest', 'read_only'])
async def test_native_skip_rechecks_access_before_acknowledging(hass, hass_read_only_user, assist, native_skip, restriction):
    _, _, calls, _, _, rt = assist

    async def restrict(_request):
        if restriction == 'unexposed':
            async_expose_entity(hass, 'conversation', SPEAKER, False)
        elif restriction == 'never_touch':
            rt.options['never_entities'] = [SPEAKER]
        elif restriction == 'guest':
            rt.speech.guest_mode = True

    context = Context(user_id=hass_read_only_user.id if restriction == 'read_only' else None)
    (speech, listen, _), _ = await native_skip('Next song', after_tool=restrict, context=context)
    assert len(calls) <= 1 and not listen
    assert speech == "I couldn't confirm the whole request."


@pytest.mark.parametrize(('asked', 'language', 'settings', 'expected', 'spoken'), [
    ('Set the Desk Lamp to 40%', 'en', {'brightness_pct': 40}, 'Home Assistant reports that Desk Lamp is at 40%.', None),
    ('Dim the Desk Lamp to 40 percent', 'en', {'brightness_pct': 40}, 'Home Assistant reports that Desk Lamp is at 40%.', None),
    ('Set the brightness of the Desk Lamp to 40%', 'en', {'brightness_pct': 40},
     'Home Assistant reports that Desk Lamp is at 40%.', None),
    # the history keeps the plain figure; the speaker says it in words, as it does for every localised reply
    ('Ustaw Desk Lamp na 40%', 'pl-PL', {'brightness_pct': 40},
     'Home Assistant zgłasza, że urządzenie Desk Lamp jest ustawione na 40%.',
     'Home Assistant zgłasza, że urządzenie Desk Lamp jest ustawione na czterdzieści procent.'),
    ('Make the Desk Lamp red', 'en', {'rgb_color': [255, 0, 0]}, 'Home Assistant reports that Desk Lamp has changed colour.', None),
    ('Turn the Desk Lamp blue', 'en', {'rgb_color': [0, 0, 255]}, 'Home Assistant reports that Desk Lamp has changed colour.', None),
])
async def test_verified_brightness_and_colour_reply_uses_one_provider_round(
    hass, assist, asked, language, settings, expected, spoken,
):
    turn, rounds, calls, behaviour, _, rt = assist
    behaviour['default'] = 'apply'
    speech, listen, cid = await turn(asked, [power(**settings)], language=language)
    rounds.assert_awaited_once()
    first_prompt = rounds.call_args.kwargs['messages'][0].content
    assert f'Exact device named in this request: {LAMP}' in first_prompt
    assert all(str(value).replace(' ', '') in first_prompt.replace(' ', '') for value in settings.values())
    assert len(calls) == 1 and calls[0].service == 'turn_on' and calls[0].data['entity_id'] == LAMP
    assert speech == (spoken or expected) and not listen
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert [message.role for message in log.content[-4:]] == ['user', 'assistant', 'tool_result', 'assistant']
    assert log.content[-1].content == expected and not log.unresponded_tool_results
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert session.task_state == 'completed' and session.entities == [LAMP] and session.undo


@pytest.mark.parametrize(('asked', 'sent'), [
    ('Set the Desk Lamp to 40%', {'brightness_pct': 50}),  # not what was asked
    ('Set the Desk Lamp to 40%', {}),  # no setting at all
    ('Set the Desk Lamp to 40%', {'rgb_color': [255, 0, 0]}),
    ('Make the Desk Lamp red', {'rgb_color': [255, 10, 0]}),  # not the colour that was asked for
    ('Make the Desk Lamp red', {'brightness_pct': 40}),
    ('Set the Desk Lamp to 40%', {'brightness_pct': 40, 'rgb_color': [255, 0, 0]}),
])
async def test_light_settings_other_than_the_request_keep_the_provider_reply_round(assist, asked, sent):
    turn, rounds, calls, behaviour, _, _ = assist
    behaviour['default'] = 'apply'
    speech, _, _ = await turn(asked, [power(**sent)], 'The lamp is set.')
    assert rounds.await_count == 2 and len(calls) == 1
    assert 'Home Assistant reports that' not in speech


@pytest.mark.parametrize(('asked', 'sent', 'state', 'expected'), [
    ('Set the Desk Lamp to 40%', {'brightness_pct': 40}, 'report', 'result not yet confirmed'),  # level not reported back
    ('Set the Desk Lamp to 40%', {'brightness_pct': 40}, 'silent', 'result not yet confirmed'),
    ('Set the Desk Lamp to 40%', {'brightness_pct': 40}, 'failed', 'request failed'),
    ('Make the Desk Lamp red', {'rgb_color': [255, 0, 0]}, 'report', 'result not yet confirmed'),
    ('Make the Desk Lamp red', {'rgb_color': [255, 0, 0]}, 'failed', 'request failed'),
])
async def test_unverified_light_settings_stay_audible(assist, asked, sent, state, expected):
    turn, rounds, calls, behaviour, _, _ = assist
    behaviour['default'] = state
    speech, _, _ = await turn(asked, [power(**sent)], 'The action is complete.')
    assert rounds.await_count == 2 and len(calls) == 1
    assert expected in speech and 'Home Assistant reports that' not in speech


@pytest.mark.parametrize('asked', [
    'Set the Desk Lamp to 40% and the Reading Lamp to 20%',
    'Set the Desk Lamp to 40% tomorrow',
    'Set the Desk Lamp to 0%',
    'Set the Desk Lamp to 101%',
    'Make the Desk Lamp red and then blue',
    'Set it to 40%',
    'Set the living room to 40%',
])
async def test_light_settings_need_one_plain_request(hass, assist, asked):
    turn, rounds, calls, behaviour, expose, _ = assist
    behaviour['default'] = 'apply'
    expose('light.living_room', 'Living Room')
    area_registry.async_get(hass).async_create('Living Room')  # a request for a whole area is not one named light
    speech, _, _ = await turn(asked, [power(brightness_pct=40)], 'Done.')
    if asked == 'Set it to 40%':  # follow-up context is part of conversation sessions: asked locally, no AI round
        assert speech == 'Which device or subject do you mean?' and not rounds.await_count and not calls
        return
    assert 'Exact device named in this request' not in rounds.call_args_list[0].kwargs['messages'][0].content
    assert rounds.await_count == 2 and 'Home Assistant reports that' not in speech


@pytest.mark.parametrize(('asked', 'language', 'action', 'expected'), [
    ('Skip to the next track on the Kitchen Speaker', 'en', 'media_next_track',
     'Home Assistant sent the next-track command to Kitchen Speaker.'),
    ('Next song on the Kitchen Speaker', 'en', 'media_next_track',
     'Home Assistant sent the next-track command to Kitchen Speaker.'),
    ('Next song', 'en', 'media_next_track', 'Home Assistant sent the next-track command to Kitchen Speaker.'),
    ('Skip this song', 'en', 'media_next_track', 'Home Assistant sent the next-track command to Kitchen Speaker.'),
    ('Previous track', 'en', 'media_previous_track',
     'Home Assistant sent the previous-track command to Kitchen Speaker.'),
    ('Go back a song on the Kitchen Speaker', 'en', 'media_previous_track',
     'Home Assistant sent the previous-track command to Kitchen Speaker.'),
    ('Następny utwór', 'pl-PL', 'media_next_track',
     'Home Assistant wysłał polecenie następnego utworu do urządzenia Kitchen Speaker.'),
    ('Poprzedni utwór', 'pl-PL', 'media_previous_track',
     'Home Assistant wysłał polecenie poprzedniego utworu do urządzenia Kitchen Speaker.'),
    ('następna piosenka', 'pl-PL', 'media_next_track',
     'Home Assistant wysłał polecenie następnego utworu do urządzenia Kitchen Speaker.'),
    ('poprzednia piosenka', 'pl-PL', 'media_previous_track',
     'Home Assistant wysłał polecenie poprzedniego utworu do urządzenia Kitchen Speaker.'),
])
async def test_verified_track_change_reply_uses_one_provider_round(hass, assist, speaker, asked, language, action, expected):
    turn, rounds, calls, _, _, rt = assist
    speech, listen, cid = await turn(asked, [power(SPEAKER, action)], language=language)
    rounds.assert_awaited_once()
    assert f'Exact device named in this request: {SPEAKER}' in rounds.call_args.kwargs['messages'][0].content
    assert len(calls) == 1 and calls[0].service == action and calls[0].data['entity_id'] == SPEAKER
    assert speech == expected and not listen
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert [message.role for message in log.content[-4:]] == ['user', 'assistant', 'tool_result', 'assistant']
    assert log.content[-1].content == expected and not log.unresponded_tool_results
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert session.task_state == 'completed' and session.entities == [SPEAKER] and not session.undo


@pytest.mark.parametrize(('asked', 'operation', 'label'), [
    ('następna piosenka', 'media_next_track', 'następnego'),
    ('następna ścieżka', 'media_next_track', 'następnego'),
    ('poprzednia ścieżka', 'media_previous_track', 'poprzedniego'),
])
@pytest.mark.parametrize(('quiet', 'satellite'), [(False, None), (True, None), (True, 'assist_satellite.desk')])
async def test_recovers_verified_polish_skip_after_provider_failure(
    hass, assist, speaker, asked, operation, label, quiet, satellite,
):
    turn, _, calls, _, _, rt = assist
    rt.options.update(guarded_control=False, quiet_verified_power=quiet)

    async def dispatch_then_fail(_agent, request):
        await hass.services.async_call('media_player', operation, {'entity_id': SPEAKER},
                                       blocking=True, context=request.context)
        raise HomeAssistantError('Provider failed after dispatch')

    tts = Mock(supports_streaming_input=True)
    with (
        patch.object(BackedUpAgent, '_local_track_skip', new_callable=AsyncMock, return_value=None),
        patch.object(BackedUpAgent, '_converse', side_effect=dispatch_then_fail) as converse,
    ):
        speech, listen, _ = await turn(asked, language='pl-PL', satellite=satellite, tts=tts)
    converse.assert_awaited_once()
    assert [call.service for call in calls] == [operation]
    assert not listen
    if quiet and satellite:
        assert not speech
        tts.async_set_message.assert_not_called()
    else:
        assert speech == f'Home Assistant wysłał polecenie {label} utworu do urządzenia Kitchen Speaker.'


@pytest.mark.parametrize('evidence', [
    'unlinked', 'wrong_action', 'position', 'missing', 'no_dispatch', 'ambiguous', 'mixed', 'double_skip',
])
async def test_uncertain_track_skip_keeps_warning_and_never_replays(hass, assist, speaker, evidence):
    turn, _, calls, behaviour, expose, rt = assist
    rt.options.update(guarded_control=False, quiet_verified_power=True)
    if evidence in ('position', 'unlinked', 'missing'):
        behaviour['speaker'] = 'silent'
    if evidence == 'ambiguous':
        other = 'media_player.bedroom'
        expose(other, 'Bedroom')
        set_speaker(hass, 'playing', entity_id=other, name='Bedroom')

    async def partial(_agent, request):
        if evidence != 'no_dispatch':
            await hass.services.async_call(
                'media_player', 'media_previous_track' if evidence == 'wrong_action' else 'media_next_track',
                {'entity_id': SPEAKER}, blocking=True, context=request.context,
            )
        if evidence == 'mixed':
            await hass.services.async_call('light', 'turn_on', {'entity_id': LAMP},
                                           blocking=True, context=request.context)
        if evidence == 'double_skip':
            await hass.services.async_call('media_player', 'media_next_track', {'entity_id': SPEAKER},
                                           blocking=True, context=request.context)
        if evidence in ('position', 'unlinked', 'missing', 'no_dispatch'):
            before = hass.states.get(SPEAKER)
            attrs = dict(before.attributes)
            if evidence == 'position':
                attrs['media_position'] = 12
            elif evidence == 'missing':
                attrs.pop('media_content_id')
                attrs.pop('media_title')
            else:
                attrs.update(media_content_id='new', media_title='New track')
            hass.states.async_set(SPEAKER, before.state, attrs,
                                  context=Context() if evidence == 'unlinked' else request.context)
        raise HomeAssistantError('Provider failed')

    with (
        patch.object(BackedUpAgent, '_local_track_skip', new_callable=AsyncMock, return_value=None),
        patch.object(BackedUpAgent, '_converse', side_effect=partial) as converse,
    ):
        speech, listen, _ = await turn('następna piosenka', language='pl-PL', satellite='assist_satellite.desk')
    converse.assert_awaited_once()
    assert len(calls) == (0 if evidence == 'no_dispatch' else 2 if evidence in ('mixed', 'double_skip') else 1)
    assert speech == 'Nie mogę potwierdzić wykonania całego polecenia.'
    assert not listen


@pytest.mark.parametrize(('behave', 'expected'), [
    ('silent', 'result not yet confirmed'),  # the player never reported a different track
    ('failed', 'request failed'),
])
async def test_unverified_track_change_stays_audible(assist, speaker, behave, expected):
    turn, rounds, calls, behaviour, _, _ = assist
    behaviour['speaker'] = behave
    speech, _, _ = await turn('Next song', [power(SPEAKER, 'media_next_track')], 'The action is complete.')
    assert rounds.await_count == 2 and len(calls) == 1
    assert expected in speech and 'Home Assistant sent' not in speech


@pytest.mark.parametrize(('asked', 'sent_action'), [
    ('Next song', 'media_previous_track'),  # the other direction
    ('Previous track', 'media_next_track'),
    ('Next song and then pause it', 'media_next_track'),
    ('Next song tomorrow', 'media_next_track'),
])
async def test_track_commands_must_match_the_request(assist, speaker, asked, sent_action):
    turn, rounds, calls, _, _, _ = assist
    speech, _, _ = await turn(asked, [power(SPEAKER, sent_action)], 'Done.')
    assert rounds.await_count == 2 and 'Home Assistant sent' not in speech


async def test_unnamed_track_command_needs_exactly_one_active_player(hass, assist, speaker):
    turn, rounds, calls, _, expose, _ = assist
    expose('media_player.bedroom_speaker', 'Bedroom Speaker')
    set_speaker(hass, 'paused', entity_id='media_player.bedroom_speaker', name='Bedroom Speaker')
    speech, _, _ = await turn('Next song', [llm.ToolInput('sentient_devices', {'query': 'speaker'})],
                              [power(SPEAKER, 'media_next_track')], 'Done.')
    assert 'Exact device named in this request' not in rounds.call_args_list[0].kwargs['messages'][0].content
    assert rounds.await_count == 3 and 'Home Assistant sent' not in speech
    hass.states.async_set('media_player.bedroom_speaker', 'off', {'friendly_name': 'Bedroom Speaker', 'supported_features': SKIP})
    speech, _, _ = await turn('Next song', [power(SPEAKER, 'media_next_track')])
    rounds.assert_awaited_once()
    assert speech == 'Home Assistant sent the next-track command to Kitchen Speaker.'


@pytest.mark.parametrize(('state', 'features'), [('off', SKIP), ('idle', SKIP), ('playing', 0), ('playing', 16)])
async def test_players_that_cannot_change_track_are_not_commanded(hass, assist, speaker, state, features):
    turn, rounds, calls, _, _, _ = assist
    set_speaker(hass, state, features)
    speech, _, _ = await turn('Skip to the next track on the Kitchen Speaker', [power(SPEAKER, 'media_next_track')],
                              'I could not skip.')
    assert not calls and 'Home Assistant sent' not in speech
    assert rounds.await_count == 2


@pytest.mark.parametrize('restriction', ['never_touch', 'read_only', 'unexposed'])
async def test_the_original_guards_still_decide_track_control(hass, hass_read_only_user, assist, speaker, restriction):
    turn, rounds, calls, _, _, rt = assist
    if restriction == 'never_touch':
        rt.options['never_entities'] = [SPEAKER]
    if restriction == 'unexposed':
        async_expose_entity(hass, 'conversation', SPEAKER, False)
    context = Context(user_id=hass_read_only_user.id if restriction == 'read_only' else None)
    speech, _, _ = await turn('Skip to the next track on the Kitchen Speaker', [power(SPEAKER, 'media_next_track')],
                              'The device could not be controlled.', context=context)
    assert rounds.await_count == 2 and not calls
    assert speech == 'The device could not be controlled.'


@pytest.mark.parametrize(('asked', 'make_reply', 'silent'), [
    ('Set the Desk Lamp to 40%', lambda: [power(brightness_pct=40)], True),
    ('Make the Desk Lamp red', lambda: [power(rgb_color=[255, 0, 0])], True),
    ('Next song', lambda: [power(SPEAKER, 'media_next_track')], True),
    ('Previous track', lambda: [power(SPEAKER, 'media_previous_track')], True),
])
@pytest.mark.parametrize(('enabled', 'satellite'), [(True, 'assist_satellite.desk'), (False, 'assist_satellite.desk'), (True, None)])
async def test_skip_spoken_confirmations_covers_settings_and_tracks(
    hass, assist, speaker, asked, make_reply, silent, enabled, satellite,
):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options['quiet_verified_power'] = enabled
    behaviour['default'] = 'apply'
    tts = Mock(supports_streaming_input=True)
    speech, listen, cid = await turn(asked, make_reply(), 'Done.', satellite=satellite, tts=tts)
    assert len(calls) == 1 and not listen
    if enabled and satellite and track_request(asked):
        rounds.assert_not_awaited()
    else:
        rounds.assert_awaited_once()
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert log.content[-1].content.startswith('Home Assistant ')  # history keeps the plain confirmation
    if enabled and satellite:
        assert speech == ''
        tts.async_set_message.assert_not_called()
    else:
        assert speech == log.content[-1].content
        tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize(('asked', 'make_reply', 'state'), [
    ('Set the Desk Lamp to 40%', lambda: [power(brightness_pct=40)], 'report'),
    ('Set the Desk Lamp to 40%', lambda: [power(brightness_pct=40)], 'failed'),
    ('Make the Desk Lamp red', lambda: [power(rgb_color=[255, 0, 0])], 'silent'),
    ('Next song', lambda: [power(SPEAKER, 'media_next_track')], 'silent'),
    ('Next song', lambda: [power(SPEAKER, 'media_next_track')], 'failed'),
])
async def test_skip_spoken_confirmations_never_hides_warnings_or_failures(assist, speaker, asked, make_reply, state):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options['quiet_verified_power'] = True
    behaviour['default'] = state
    behaviour['speaker'] = state if state != 'report' else 'apply'
    tts = Mock(supports_streaming_input=True)
    # Exercise the old guarded fallback for cases that cannot take the local shortcut.
    with patch.object(BackedUpAgent, '_local_track_skip', new_callable=AsyncMock, return_value=None):
        speech, _, _ = await turn(asked, make_reply(), 'The action is complete.', satellite='assist_satellite.desk', tts=tts)
    assert speech
    tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize(('asked', 'settings'), [
    ('Set the Desk Lamp to 40%', [{'brightness_pct': 40}]),
    ('set the desk lamp to 40 per cent.', [{'brightness_pct': 40}]),
    ('Set the Desk Lamp brightness to 40%', [{'brightness_pct': 40}, {'brightness_pct': 40}]),  # also read with the word in the name
    ('Make the Desk Lamp orange', [{'rgb_color': [255, 165, 0]}]),
    ('Ustaw jasność Desk Lamp na 40 procent', [{'brightness_pct': 40}, {'brightness_pct': 40}]),  # both Polish forms read it
    ('Set the Desk Lamp to 100%', [{'brightness_pct': 100}]),
    ('Set the Desk Lamp to 0%', []),
    ('Set the Desk Lamp to 101%', []),
    ('Set the Desk Lamp to forty percent', []),
    ('Set the Desk Lamp to 40% and the Hall Lamp to 20%', []),
    ('Set the Desk Lamp to 40% in 10 minutes', []),
    ('Make the Desk Lamp a bit redder', []),
    ('Dim the Desk Lamp', []),
])
def test_light_requests_read_only_plain_requests(asked, settings):
    assert [found for _, found in light_requests(asked)] == settings


@pytest.mark.parametrize(('asked', 'action', 'target'), [
    ('Next song', 'media_next_track', None),
    ('Play the next track on the Kitchen Speaker', 'media_next_track', 'kitchen speaker'),
    ('Skip the current song in the Kitchen Speaker', 'media_next_track', 'kitchen speaker'),
    ('Previous track.', 'media_previous_track', None),
    ('Go back one song', 'media_previous_track', None),
    ('Poprzedni utwór na Kitchen Speaker', 'media_previous_track', 'kitchen speaker'),
    ('Puść następną piosenkę', 'media_next_track', None),
    ('Pusc poprzednia piosenke', 'media_previous_track', None),
    ('Poprzednia piosenka na Kitchen Speaker', 'media_previous_track', 'kitchen speaker'),
])
def test_track_requests_read_plain_requests(asked, action, target):
    found, match = track_request(asked)
    assert found == action and match['target'] == target


@pytest.mark.parametrize('asked', [
    'Next song and then pause it', 'Next song tomorrow', 'Skip it', 'What was the previous track?',
    'Play the last song', 'Next song on the Kitchen Speaker and the Bedroom Speaker', 'Skip the song at 8pm',
    'Następna piosenka i zatrzymaj muzykę', 'Poprzednia piosenka jutro',
    'Następna piosenka na Kitchen Speaker i Bedroom Speaker',
])
def test_track_requests_ignore_everything_else(asked):
    assert track_request(asked) is None


def test_quiet_turns_cover_power_and_track_recovery_in_either_mode():
    assert quiet_candidate('Turn on the Desk Lamp') and quiet_candidate('Turn on the Desk Lamp', guarded=True)
    assert quiet_candidate('Next song') and quiet_candidate('Next song', guarded=True)
    for asked in ('Set the Desk Lamp to 40%', 'Make the Desk Lamp red'):
        assert not quiet_candidate(asked) and quiet_candidate(asked, guarded=True)
    assert not quiet_candidate('How bright is the Desk Lamp?', guarded=True)


def test_a_reply_fits_the_state_the_device_reports():
    light = GuardedPowerReply(LAMP, 'on', 'x', action='turn_on', settings={'brightness_pct': 40})
    track = GuardedPowerReply(SPEAKER, '', 'x', action='media_next_track')
    assert light.state_ok(State(LAMP, 'on')) and not light.state_ok(State(LAMP, 'off')) and not light.state_ok(None)
    assert all(track.state_ok(State(SPEAKER, value)) for value in ('playing', 'paused', 'buffering'))
    assert not any(track.state_ok(State(SPEAKER, value)) for value in ('off', 'idle', 'unavailable'))
    assert not track.state_ok(None)
    assert light.expected == {'actions': [{'entity_id': LAMP, 'action': 'turn_on', 'brightness_pct': 40}]}
    assert track.expected == {'actions': [{'entity_id': SPEAKER, 'action': 'media_next_track'}]}
    assert GuardedPowerReply(LAMP, 'off', 'x').expected == {'actions': [{'entity_id': LAMP, 'action': 'turn_off'}]}


PLAYBACK = SKIP | 1 | 4096 | 16384  # plus PAUSE, STOP and PLAY
AFTER = {'media_pause': 'paused', 'media_play': 'playing', 'media_stop': 'idle'}


@pytest.fixture
def player(hass, assist, speaker):
    """A playing speaker that can pause, resume and stop; its services follow `behaviour['speaker']`."""
    _, _, calls, behaviour, _, _ = assist
    set_speaker(hass, 'playing', PLAYBACK)

    async def change(call):
        calls.append(call)
        how = behaviour['speaker']
        if how == 'failed':
            raise HomeAssistantError('Synthetic dispatch error')
        entity = hass.states.get(call.data['entity_id'])
        if how == 'apply':
            hass.states.async_set(entity.entity_id, AFTER[call.service], dict(entity.attributes), context=call.context)

    for service in AFTER:
        hass.services.async_register('media_player', service, change)
    return SPEAKER


@pytest.mark.parametrize(('asked', 'language', 'start', 'action', 'expected'), [
    ('Pause the music on the Kitchen Speaker', 'en', 'playing', 'media_pause',
     'Home Assistant reports that Kitchen Speaker is paused.'),
    ('Pause the music', 'en', 'playing', 'media_pause', 'Home Assistant reports that Kitchen Speaker is paused.'),
    ('Pause the song in the Kitchen Speaker', 'en', 'playing', 'media_pause',
     'Home Assistant reports that Kitchen Speaker is paused.'),
    ('Resume the music', 'en', 'paused', 'media_play', 'Home Assistant reports that Kitchen Speaker is playing.'),
    ('Resume playback on the Kitchen Speaker', 'en', 'paused', 'media_play',
     'Home Assistant reports that Kitchen Speaker is playing.'),
    ('Stop the music', 'en', 'playing', 'media_stop', 'Home Assistant reports that Kitchen Speaker has stopped.'),
    ('Stop the music', 'en', 'paused', 'media_stop', 'Home Assistant reports that Kitchen Speaker has stopped.'),
    ('Wstrzymaj muzykę', 'pl-PL', 'playing', 'media_pause',
     'Home Assistant zgłasza, że urządzenie Kitchen Speaker jest wstrzymane.'),
    ('Wznów muzykę', 'pl-PL', 'paused', 'media_play',
     'Home Assistant zgłasza, że urządzenie Kitchen Speaker odtwarza muzykę.'),
    ('Zatrzymaj muzykę', 'pl-PL', 'playing', 'media_stop',
     'Home Assistant zgłasza, że urządzenie Kitchen Speaker zatrzymało odtwarzanie.'),
])
async def test_verified_playback_change_reply_uses_one_provider_round(hass, assist, player, asked, language, start, action, expected):
    turn, rounds, calls, _, _, rt = assist
    set_speaker(hass, start, PLAYBACK)
    speech, listen, cid = await turn(asked, [power(SPEAKER, action)], language=language)
    rounds.assert_awaited_once()
    assert f'Exact device named in this request: {SPEAKER}' in rounds.call_args.kwargs['messages'][0].content
    assert len(calls) == 1 and calls[0].service == action and calls[0].data['entity_id'] == SPEAKER
    assert speech == expected and not listen
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert [message.role for message in log.content[-4:]] == ['user', 'assistant', 'tool_result', 'assistant']
    assert log.content[-1].content == expected and not log.unresponded_tool_results
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert session.task_state == 'completed' and session.entities == [SPEAKER] and not session.undo


@pytest.mark.parametrize(('behave', 'expected'), [
    ('silent', 'result not yet confirmed'),  # the player never reported the new state
    ('failed', 'request failed'),
])
@pytest.mark.parametrize(('asked', 'start', 'action'), [
    ('Pause the music', 'playing', 'media_pause'),
    ('Resume the music', 'paused', 'media_play'),
    ('Stop the music', 'playing', 'media_stop'),
])
async def test_unverified_playback_change_stays_audible(hass, assist, player, asked, start, action, behave, expected):
    turn, rounds, calls, behaviour, _, _ = assist
    set_speaker(hass, start, PLAYBACK)
    behaviour['speaker'] = behave
    speech, _, _ = await turn(asked, [power(SPEAKER, action)], 'The action is complete.')
    assert rounds.await_count == 2 and len(calls) == 1
    assert expected in speech and 'Home Assistant reports' not in speech


@pytest.mark.parametrize(('asked', 'sent_action'), [
    ('Pause the music', 'media_stop'),  # a different change from the one asked for
    ('Pause the music', 'media_play'),
    ('Stop the music', 'media_pause'),
    ('Resume the music', 'media_pause'),
    ('Pause the music and then play it', 'media_pause'),
    ('Pause the music in 10 minutes', 'media_pause'),
    ('Pause the music tomorrow', 'media_pause'),
])
async def test_playback_commands_must_match_the_request(hass, assist, player, asked, sent_action):
    turn, rounds, calls, _, _, _ = assist
    set_speaker(hass, 'paused' if asked.startswith('Resume') else 'playing', PLAYBACK)
    speech, _, _ = await turn(asked, [power(SPEAKER, sent_action)], 'Done.')
    assert rounds.await_count == 2 and 'Home Assistant reports' not in speech


@pytest.mark.parametrize(('asked', 'action', 'state', 'features'), [
    ('Pause the music on the Kitchen Speaker', 'media_pause', 'paused', PLAYBACK),  # already paused
    ('Pause the music on the Kitchen Speaker', 'media_pause', 'idle', PLAYBACK),
    ('Pause the music on the Kitchen Speaker', 'media_pause', 'off', PLAYBACK),
    ('Pause the music on the Kitchen Speaker', 'media_pause', 'playing', SKIP),  # cannot pause
    ('Resume the music on the Kitchen Speaker', 'media_play', 'playing', PLAYBACK),  # already playing
    ('Resume the music on the Kitchen Speaker', 'media_play', 'idle', PLAYBACK),
    ('Resume the music on the Kitchen Speaker', 'media_play', 'paused', SKIP),  # cannot resume
    ('Stop the music on the Kitchen Speaker', 'media_stop', 'idle', PLAYBACK),  # nothing to stop
    ('Stop the music on the Kitchen Speaker', 'media_stop', 'playing', SKIP),  # cannot stop
])
async def test_players_that_cannot_make_the_change_are_not_commanded(hass, assist, player, asked, action, state, features):
    turn, rounds, calls, _, _, _ = assist
    set_speaker(hass, state, features)
    speech, _, _ = await turn(asked, [power(SPEAKER, action)], 'That is not possible.')
    assert not calls and 'Home Assistant reports' not in speech
    assert rounds.await_count == 2


async def test_unnamed_playback_command_needs_exactly_one_suitable_player(hass, assist, player):
    turn, rounds, calls, _, expose, _ = assist
    expose('media_player.bedroom_speaker', 'Bedroom Speaker')
    set_speaker(hass, 'playing', PLAYBACK, entity_id='media_player.bedroom_speaker', name='Bedroom Speaker')
    speech, _, _ = await turn('Pause the music', [llm.ToolInput('sentient_devices', {'query': 'speaker'})],
                              [power(SPEAKER, 'media_pause')], 'Done.')
    assert 'Exact device named in this request' not in rounds.call_args_list[0].kwargs['messages'][0].content
    assert rounds.await_count == 3 and 'Home Assistant reports' not in speech
    # A paused player is not a candidate for pause, so the one that is playing is the only suitable one.
    set_speaker(hass, 'playing', PLAYBACK)  # the first turn paused it
    set_speaker(hass, 'paused', PLAYBACK, entity_id='media_player.bedroom_speaker', name='Bedroom Speaker')
    speech, _, _ = await turn('Pause the music', [power(SPEAKER, 'media_pause')])
    rounds.assert_awaited_once()
    assert speech == 'Home Assistant reports that Kitchen Speaker is paused.'


@pytest.mark.parametrize('restriction', ['never_touch', 'read_only', 'unexposed'])
async def test_the_original_guards_still_decide_playback_control(hass, hass_read_only_user, assist, player, restriction):
    turn, rounds, calls, _, _, rt = assist
    if restriction == 'never_touch':
        rt.options['never_entities'] = [SPEAKER]
    if restriction == 'unexposed':
        async_expose_entity(hass, 'conversation', SPEAKER, False)
    context = Context(user_id=hass_read_only_user.id if restriction == 'read_only' else None)
    speech, _, _ = await turn('Pause the music on the Kitchen Speaker', [power(SPEAKER, 'media_pause')],
                              'The device could not be controlled.', context=context)
    assert rounds.await_count == 2 and not calls
    assert speech == 'The device could not be controlled.'


@pytest.mark.parametrize(('asked', 'start', 'action'), [
    ('Pause the music', 'playing', 'media_pause'),
    ('Resume the music', 'paused', 'media_play'),
    ('Stop the music', 'playing', 'media_stop'),
])
@pytest.mark.parametrize(('enabled', 'satellite'), [(True, 'assist_satellite.desk'), (False, 'assist_satellite.desk'), (True, None)])
async def test_skip_spoken_confirmations_covers_playback(hass, assist, player, asked, start, action, enabled, satellite):
    turn, rounds, calls, _, _, rt = assist
    rt.options['quiet_verified_power'] = enabled
    set_speaker(hass, start, PLAYBACK)
    tts = Mock(supports_streaming_input=True)
    speech, listen, cid = await turn(asked, [power(SPEAKER, action)], 'Done.', satellite=satellite, tts=tts)
    assert len(calls) == 1 and not listen
    rounds.assert_awaited_once()
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert log.content[-1].content.startswith('Home Assistant ')
    if enabled and satellite:
        assert speech == ''
        tts.async_set_message.assert_not_called()
    else:
        assert speech == log.content[-1].content
        tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize(('behave', 'asked', 'start', 'action'), [
    ('silent', 'Pause the music', 'playing', 'media_pause'),
    ('failed', 'Resume the music', 'paused', 'media_play'),
    ('silent', 'Stop the music', 'playing', 'media_stop'),
])
async def test_skip_spoken_confirmations_never_hides_playback_failures(hass, assist, player, behave, asked, start, action):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options['quiet_verified_power'] = True
    set_speaker(hass, start, PLAYBACK)
    behaviour['speaker'] = behave
    tts = Mock(supports_streaming_input=True)
    speech, _, _ = await turn(asked, [power(SPEAKER, action)], 'The action is complete.', satellite='assist_satellite.desk', tts=tts)
    assert speech
    tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize(('asked', 'action', 'target'), [
    ('Pause the music', 'media_pause', None),
    ('Pause the music on the Kitchen Speaker', 'media_pause', 'kitchen speaker'),
    ('Pause the song.', 'media_pause', None),
    ('Pause playback in the Kitchen Speaker', 'media_pause', 'kitchen speaker'),
    ('Resume the music', 'media_play', None),
    ('Resume playback', 'media_play', None),
    ('Unpause the track on the Kitchen Speaker', 'media_play', 'kitchen speaker'),
    ('Stop the music', 'media_stop', None),
    ('Stop playback on the Kitchen Speaker', 'media_stop', 'kitchen speaker'),
    ('Wstrzymaj muzykę', 'media_pause', None),
    ('Wznów muzykę na Kitchen Speaker', 'media_play', 'kitchen speaker'),
    ('Zatrzymaj muzykę', 'media_stop', None),
])
def test_playback_requests_read_plain_requests(asked, action, target):
    found, match = playback_request(asked)
    assert found == action and match['target'] == target


@pytest.mark.parametrize('asked', [
    'Pause it', 'Pause', 'Stop', 'Stop the music and then turn off the lights', 'Pause the music tomorrow',
    'Pause the music in 10 minutes', 'Pause the music on the Kitchen Speaker and the Bedroom Speaker',
    'Is the music paused?', 'Stop the vacuum', 'Stop the alarm', 'Pause the film', 'Resume the timer',
])
def test_playback_requests_ignore_everything_else(asked):
    assert playback_request(asked) is None


def test_quiet_turns_cover_playback_only_for_guarded_control():
    for asked in ('Pause the music', 'Resume the music', 'Stop the music'):
        assert not quiet_candidate(asked) and quiet_candidate(asked, guarded=True)


def test_a_playback_reply_fits_the_state_the_player_reports():
    pause = GuardedPowerReply(SPEAKER, '', 'x', action='media_pause')
    resume = GuardedPowerReply(SPEAKER, '', 'x', action='media_play')
    stop = GuardedPowerReply(SPEAKER, '', 'x', action='media_stop')
    assert pause.state_ok(State(SPEAKER, 'paused')) and not any(pause.state_ok(State(SPEAKER, v)) for v in ('playing', 'idle', 'off'))
    assert resume.state_ok(State(SPEAKER, 'playing')) and resume.state_ok(State(SPEAKER, 'buffering'))
    assert not any(resume.state_ok(State(SPEAKER, v)) for v in ('paused', 'idle', 'off'))
    assert all(stop.state_ok(State(SPEAKER, v)) for v in ('idle', 'off', 'standby'))
    assert not any(stop.state_ok(State(SPEAKER, v)) for v in ('playing', 'paused', 'unavailable'))
    assert not any(reply.state_ok(None) for reply in (pause, resume, stop))
    assert pause.expected == {'actions': [{'entity_id': SPEAKER, 'action': 'media_pause'}]}


BEDTIME = 'script.bedtime'
PORCH = 'automation.porch_lights'


@pytest.fixture
def runnable(hass, assist):
    """An exposed script and an enabled automation whose services follow `behaviour['runs']`."""
    _, _, calls, behaviour, expose, rt = assist
    rt.options['voice_scripts'] = True
    expose(BEDTIME, 'Bedtime')
    expose(PORCH, 'Porch Lights')
    hass.states.async_set(BEDTIME, 'off', {'friendly_name': 'Bedtime', 'last_triggered': None})
    hass.states.async_set(PORCH, 'on', {'friendly_name': 'Porch Lights', 'last_triggered': None})
    behaviour['runs'] = 'apply'

    async def run(call):
        calls.append(call)
        if behaviour['runs'] == 'apply':
            entity = hass.states.get(call.data['entity_id'])
            hass.states.async_set(entity.entity_id, entity.state,
                                  {**entity.attributes, 'last_triggered': f'2026-12-04T12:00:0{len(calls)}+00:00'},
                                  context=call.context)

    hass.services.async_register('script', 'turn_on', run)
    hass.services.async_register('automation', 'trigger', run)
    return BEDTIME


@pytest.mark.parametrize(('asked', 'language', 'entity_id', 'action', 'expected'), [
    ('Run the Bedtime script', 'en', BEDTIME, 'turn_on', 'Home Assistant started Bedtime.'),
    ('Start the bedtime script', 'en', BEDTIME, 'turn_on', 'Home Assistant started Bedtime.'),
    ('Run script Bedtime', 'en', BEDTIME, 'turn_on', 'Home Assistant started Bedtime.'),
    ('Run bedtime', 'en', BEDTIME, 'turn_on', 'Home Assistant started Bedtime.'),
    ('Trigger the Porch Lights automation', 'en', PORCH, 'trigger', 'Home Assistant started Porch Lights.'),
    ('Run the porch lights automation.', 'en', PORCH, 'trigger', 'Home Assistant started Porch Lights.'),
    ('Uruchom Bedtime', 'pl-PL', BEDTIME, 'turn_on', 'Home Assistant uruchomił Bedtime.'),
])
async def test_verified_script_or_automation_reply_uses_one_provider_round(
    hass, assist, runnable, asked, language, entity_id, action, expected,
):
    turn, rounds, calls, _, _, rt = assist
    speech, listen, cid = await turn(asked, [power(entity_id, action)], language=language)
    rounds.assert_awaited_once()
    assert f'Exact device named in this request: {entity_id}' in rounds.call_args.kwargs['messages'][0].content
    assert len(calls) == 1 and calls[0].data['entity_id'] == entity_id
    assert calls[0].domain == entity_id.partition('.')[0] and calls[0].service == action
    assert speech == expected and not listen
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert [message.role for message in log.content[-4:]] == ['user', 'assistant', 'tool_result', 'assistant']
    assert log.content[-1].content == expected and not log.unresponded_tool_results
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert session.task_state == 'completed' and session.entities == [entity_id] and not session.undo


@pytest.mark.parametrize('behave', ['silent', 'failed'])
async def test_unverified_run_stays_audible(assist, runnable, behave):
    turn, rounds, calls, behaviour, _, _ = assist
    behaviour['runs'] = behave
    speech, _, _ = await turn('Run the Bedtime script', [power(BEDTIME, 'turn_on')], 'The action is complete.')
    assert rounds.await_count == 2 and len(calls) == 1
    assert 'result not yet confirmed' in speech and 'Home Assistant started' not in speech


async def test_run_is_off_until_the_setting_is_on(assist, runnable):
    turn, rounds, calls, _, _, rt = assist
    rt.options['voice_scripts'] = False
    speech, _, _ = await turn('Run the Bedtime script', [power(BEDTIME, 'turn_on')], 'I cannot run that.')
    assert 'Exact device named in this request' not in rounds.call_args_list[0].kwargs['messages'][0].content
    assert not calls and rounds.await_count == 2 and speech == 'I cannot run that.'


@pytest.mark.parametrize(('asked', 'sent'), [
    ('Run the Bedtime script', (PORCH, 'trigger')),  # not the one asked for
    ('Run the Porch Lights automation', (BEDTIME, 'turn_on')),
    ('Run the Bedtime script', (BEDTIME, 'trigger')),  # wrong action for the domain
    ('Turn on the lights', (BEDTIME, 'turn_on')),  # the user never asked for a script
    ('Good night', (BEDTIME, 'turn_on')),
    ('Run the Bedtime script and then the Porch Lights automation', (BEDTIME, 'turn_on')),
    ('Run the Bedtime script tomorrow', (BEDTIME, 'turn_on')),
    ('Run the Bedtime script in 10 minutes', (BEDTIME, 'turn_on')),
])
async def test_a_run_must_be_what_was_plainly_asked_for(assist, runnable, asked, sent):
    turn, rounds, calls, _, _, _ = assist
    speech, _, _ = await turn(asked, [power(*sent)], 'I could not do that.')
    assert not calls and rounds.await_count == 2 and 'Home Assistant started' not in speech


async def test_a_name_shared_with_another_device_is_not_run_by_a_bare_request(hass, assist, runnable):
    turn, rounds, calls, _, expose, _ = assist
    expose('light.bedtime', 'Bedtime')
    speech, _, _ = await turn('Run bedtime', [power(BEDTIME, 'turn_on')], 'Which one do you mean?')
    assert 'Exact device named in this request' not in rounds.call_args_list[0].kwargs['messages'][0].content
    assert not calls and 'Home Assistant started' not in speech
    speech, _, _ = await turn('Run the Bedtime script', [power(BEDTIME, 'turn_on')])
    assert len(calls) == 1 and speech == 'Home Assistant started Bedtime.'  # naming the kind settles it


async def test_a_disabled_automation_is_not_triggered(hass, assist, runnable):
    turn, rounds, calls, _, _, _ = assist
    hass.states.async_set(PORCH, 'off', {'friendly_name': 'Porch Lights', 'last_triggered': None})
    speech, _, _ = await turn('Trigger the Porch Lights automation', [power(PORCH, 'trigger')], 'It is switched off.')
    assert not calls and rounds.await_count == 2 and 'Home Assistant started' not in speech


@pytest.mark.parametrize('restriction', ['never_touch', 'read_only', 'unexposed'])
@pytest.mark.parametrize(('entity_id', 'action', 'asked'), [
    (BEDTIME, 'turn_on', 'Run the Bedtime script'), (PORCH, 'trigger', 'Run the Porch Lights automation'),
])
async def test_the_original_guards_still_decide_runs(
    hass, hass_read_only_user, assist, runnable, restriction, entity_id, action, asked,
):
    turn, rounds, calls, _, _, rt = assist
    if restriction == 'never_touch':
        rt.options['never_entities'] = [entity_id]
    if restriction == 'unexposed':
        async_expose_entity(hass, 'conversation', entity_id, False)
    context = Context(user_id=hass_read_only_user.id if restriction == 'read_only' else None)
    speech, _, _ = await turn(asked, [power(entity_id, action)], 'The device could not be controlled.', context=context)
    assert rounds.await_count == 2 and not calls
    assert speech == 'The device could not be controlled.'


@pytest.mark.parametrize(('enabled', 'satellite'), [(True, 'assist_satellite.desk'), (False, 'assist_satellite.desk'), (True, None)])
async def test_skip_spoken_confirmations_covers_runs(hass, assist, runnable, enabled, satellite):
    turn, rounds, calls, _, _, rt = assist
    rt.options['quiet_verified_power'] = enabled
    tts = Mock(supports_streaming_input=True)
    speech, listen, cid = await turn('Run the Bedtime script', [power(BEDTIME, 'turn_on')], 'Done.',
                                     satellite=satellite, tts=tts)
    assert len(calls) == 1 and not listen
    rounds.assert_awaited_once()
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert log.content[-1].content == 'Home Assistant started Bedtime.'
    if enabled and satellite:
        assert speech == ''
        tts.async_set_message.assert_not_called()
    else:
        assert speech == log.content[-1].content
        tts.async_set_message.assert_called_once_with(speech)


async def test_skip_spoken_confirmations_never_hides_an_unconfirmed_run(assist, runnable):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options['quiet_verified_power'] = True
    behaviour['runs'] = 'silent'
    tts = Mock(supports_streaming_input=True)
    speech, _, _ = await turn('Run the Bedtime script', [power(BEDTIME, 'turn_on')], 'The action is complete.',
                              satellite='assist_satellite.desk', tts=tts)
    assert speech
    tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize(('asked', 'kind', 'target'), [
    ('Run the Bedtime script', 'script', 'bedtime'),
    ('Run script Bedtime', 'script', 'bedtime'),
    ('Start the bedtime script.', 'script', 'bedtime'),
    ('Trigger the Porch Lights automation', 'automation', 'porch lights'),
    ('Run automation Porch Lights', 'automation', 'porch lights'),
    ('Run Bedtime', None, 'bedtime'),
    ('Execute the bedtime', None, 'bedtime'),
    ('Uruchom Bedtime', None, 'bedtime'),
    ('Uruchom skrypt Bedtime', 'skrypt', 'bedtime'),
    ('Uruchom automatyzację Porch Lights', 'automatyzację', 'porch lights'),
])
def test_run_requests_read_plain_requests(asked, kind, target):
    match = run_request(asked)
    assert match is not None and match['target'].casefold() == target and match.groupdict().get('kind') == kind


@pytest.mark.parametrize('asked', [
    'Run', 'Run it', 'Run the Bedtime script and the Night script', 'Run the Bedtime script then the Porch Lights automation',
    'Run the Bedtime script tomorrow', 'Run the Bedtime script in 10 minutes', 'Run the Bedtime script at 8pm',
    'Did the Bedtime script run?', 'Turn on the Bedtime script', 'Run all the scripts', 'Run both automations',
])
def test_run_requests_ignore_everything_else(asked):
    assert run_request(asked) is None


def test_quiet_turns_cover_runs_only_for_guarded_control():
    assert not quiet_candidate('Run the Bedtime script') and quiet_candidate('Run the Bedtime script', guarded=True)


def test_a_run_reply_fits_the_state_the_entity_reports():
    script = GuardedPowerReply(BEDTIME, '', 'x', action='turn_on')
    automation = GuardedPowerReply(PORCH, '', 'x', action='trigger')
    assert all(script.state_ok(State(BEDTIME, value)) for value in ('on', 'off'))
    assert automation.state_ok(State(PORCH, 'on')) and not automation.state_ok(State(PORCH, 'off'))
    assert not any(reply.state_ok(State(reply.entity_id, 'unavailable')) for reply in (script, automation))
    assert not script.state_ok(None) and not automation.state_ok(None)
    assert automation.expected == {'actions': [{'entity_id': PORCH, 'action': 'trigger'}]}

@pytest.mark.parametrize(('asked', 'language', 'operation'), [
    (' Poprzednia piosenka.', 'pl', 'media_previous_track'),
    ('Next song on the Kitchen Speaker', 'en', 'media_next_track'),
])
@pytest.mark.parametrize('guarded', [True, False])
async def test_quiet_local_skip_needs_no_ai(assist, speaker, asked, language, operation, guarded):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options.update(guarded_control=guarded, quiet_verified_power=True)
    behaviour['speaker'] = 'silent'  # no playback update; only the service accepted the request
    tts = Mock(supports_streaming_input=True)
    speech, listen, _ = await turn(asked, language=language, satellite='assist_satellite.desk', tts=tts)
    rounds.assert_not_awaited()
    tts.async_set_message.assert_not_called()
    assert speech == '' and not listen
    assert [(call.service, call.data['entity_id']) for call in calls] == [(operation, SPEAKER)]


async def test_very_chatty_at_its_limit_keeps_requested_answer_and_quiet_skip(assist, speaker):
    from homeassistant.util import dt as dt_util

    turn, rounds, calls, behaviour, _, rt = assist
    rt.options.update(chattiness="very_chatty", guarded_control=True, quiet_verified_power=True)
    rt.noticer._remarks.extend([dt_util.utcnow()] * 12)
    assert rt.noticer._free_rules() == "hourly_limit"
    speech, _, _ = await turn("Tell me a short joke", "Why did the cat sit on the computer? It wanted to keep an eye on the mouse.")
    assert speech and "mouse" in speech
    rounds.assert_awaited_once()
    behaviour["speaker"] = "silent"
    tts = Mock(supports_streaming_input=True)
    speech, listen, _ = await turn("Next song on the Kitchen Speaker", satellite="assist_satellite.desk", tts=tts)
    assert speech == "" and not listen
    rounds.assert_not_awaited()
    tts.async_set_message.assert_not_called()
    assert [(call.service, call.data["entity_id"]) for call in calls] == [("media_next_track", SPEAKER)]


@pytest.mark.parametrize('error', [HomeAssistantError('synthetic failure'), TimeoutError()])
async def test_quiet_local_skip_failure_speaks_without_retry(hass, assist, speaker, error):
    turn, rounds, calls, _, _, rt = assist
    rt.options.update(guarded_control=False, quiet_verified_power=True)

    async def failed(call):
        calls.append(call)
        raise error

    hass.services.async_register('media_player', 'media_previous_track', failed)
    tts = Mock(supports_streaming_input=True)
    speech, listen, _ = await turn(' Poprzednia piosenka.', language='pl', satellite='assist_satellite.desk', tts=tts)
    rounds.assert_not_awaited()
    assert len(calls) == 1 and not listen and speech
    tts.async_set_message.assert_called_once_with(speech)


@pytest.mark.parametrize('case', ['group', 'two_players', 'quiet_off', 'text', 'ask_first'])
async def test_local_skip_does_not_shortcut_other_routes(hass, assist, speaker, case):
    turn, _, calls, _, expose, rt = assist
    rt.options.update(guarded_control=False, quiet_verified_power=case != 'quiet_off')
    if case == 'group':
        st = hass.states.get(SPEAKER)
        hass.states.async_set(SPEAKER, st.state, {**st.attributes, 'group_members': ['media_player.other']})
    if case == 'two_players':
        expose('media_player.other', 'Other speaker')
        set_speaker(hass, 'playing', entity_id='media_player.other', name='Other speaker')
    with (
        patch.object(type(rt.control), 'needs_confirmation', return_value=case == 'ask_first'),
        patch.object(BackedUpAgent, '_converse', new_callable=AsyncMock,
                     side_effect=HomeAssistantError('synthetic provider failure')) as provider,
    ):
        await turn('Next song', satellite=None if case == 'text' else 'assist_satellite.desk')
    provider.assert_awaited_once()
    assert not calls


@pytest.mark.parametrize("asked,entity,reply", [
    ("Turn on the Desk Lamp", LAMP, "Home Assistant reports that Desk Lamp is on."),
    ("Run the Bedtime script", BEDTIME, "Home Assistant started Bedtime."),
])
async def test_non_text_name_on_unrelated_entity_does_not_break_guarded_action(
    hass, assist, runnable, asked, entity, reply,
):
    turn, provider, calls, _, _, _ = assist
    hass.states.async_set("sensor.unrelated", "unknown", {"friendly_name": object()})
    said, listen, _ = await turn(asked, [power(entity)])
    assert said == reply and not listen
    assert [call.data["entity_id"] for call in calls] == [entity]
    provider.assert_awaited_once()


@pytest.mark.parametrize('case', ['manual_target', 'manual_then_owned', 'owned_then_manual', 'restored', 'assumed_state', 'contextless'])
async def test_guarded_undo_does_not_capture_an_independent_manual_write(hass, assist, case):
    turn, rounds, calls, _, _, rt = assist

    async def change(call):
        calls.append(call)
        attrs = {'friendly_name': NAME, 'brightness': 190}
        manual = Context(user_id='person')
        if case == 'manual_then_owned':
            # A manual update changed the baseline before this dispatch reported its target.
            hass.states.async_set(LAMP, 'off', {'friendly_name': NAME, 'brightness': 80}, context=manual)
        elif case == 'owned_then_manual':
            hass.states.async_set(LAMP, 'on', {'friendly_name': NAME, 'brightness': 100}, context=call.context)
        elif case in ('restored', 'assumed_state'):
            attrs[case] = True
        context = manual if case in ('manual_target', 'owned_then_manual') else Context() if case == 'contextless' else call.context
        hass.states.async_set(LAMP, 'on', attrs, context=context)

    hass.services.async_register('light', 'turn_on', change)
    said, _, cid = await turn('Turn on the Desk Lamp', [power()])
    assert said == 'Home Assistant reports that Desk Lamp is on.'
    assert len(calls) == 1
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert not session.undo
    await turn('Undo that', cid=cid)
    assert len(calls) == 1 and hass.states.get(LAMP).state == 'on'


async def test_asking_to_repeat_pending_guarded_question_keeps_listening_without_provider(hass, assist):
    turn, rounds, calls, _, _, rt = assist
    rt.options.update(instant_answers=True)
    question, listen, cid = await turn('Turn on the Test Switch', [power(SWITCH)], 'Done.')
    assert question.startswith('Shall I turn on Test Switch') and listen and not calls
    session = next(s for s in rt.sessions.items.values() if s.id == cid)
    assert hass.data[DATA_CHAT_LOGS][cid].content[-1].content == question
    pending = session.pending
    expires = pending['expires']
    repeated, listen, same_cid = await turn('What did you say?', 'The model was asked.', cid=cid)
    assert repeated == question and listen and same_cid == cid
    rounds.assert_not_awaited()
    assert session.pending is pending and pending['expires'] == expires
    assert not calls and hass.states.get(SWITCH).state == 'off'
    said, listen, _ = await turn('Yes', cid=cid)
    assert not listen and len(calls) == 1 and 'reported' in said
    rounds.assert_not_awaited()


@pytest.mark.parametrize('blocked', ['expired_session', 'expired_pending', 'unexposed'])
async def test_repeat_pending_guarded_question_does_not_revive_stale_consent(hass, assist, freezer, blocked):
    from datetime import timedelta

    turn, provider, calls, _, _, rt = assist
    rt.options.update(instant_answers=True, session_seconds=180 if blocked == 'expired_pending' else 60)
    question, listen, cid = await turn('Turn on the Test Switch', [power(SWITCH)], 'Done.')
    assert question.startswith('Shall I turn on Test Switch') and listen and not calls
    if blocked.startswith('expired'):
        freezer.tick(timedelta(seconds=61))
    else:
        async_expose_entity(hass, 'conversation', SWITCH, False)
    repeated, listen, _ = await turn('What did you say?', 'The model was asked.', cid=cid)
    assert not listen
    if blocked == 'expired_session':
        # The session may already have been pruned. Historical quotation is
        # safe, but it must never repeat the model's unspoken completion draft.
        assert repeated in ('That question is no longer open.', 'I said: ' + question)
    else:
        assert repeated == 'That question is no longer open.'
    provider.assert_not_awaited()
    said, listen, _ = await turn('Yes', cid=cid)
    assert 'no prepared action' in said and not listen
    assert not calls and hass.states.get(SWITCH).state == 'off'
    provider.assert_not_awaited()
