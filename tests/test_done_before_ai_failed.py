"""Post-action provider failure through the registered Sentient and Assist agents."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import conversation
from homeassistant.components.conversation import chat_log
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import chat_session, entity_registry, intent, llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.conversation import BackedUpAgent
from tests.test_phase3 import _setup

LAMP = 'light.test_lamp'
OTHER = 'light.other'
ERROR = 'content parts are required'
GOOGLE_ERROR = 'Sorry, I had a problem getting a response from Google Generative AI.'
UNCERTAIN_PL = 'Nie mogę potwierdzić wykonania całego polecenia.'


@pytest.mark.parametrize(('case', 'asked', 'language', 'expected'), [
    ('complete', 'Turn on the Test Lamp', 'en', 'Done: Test Lamp.'),
    ('quiet_success', 'Turn on the Test Lamp', 'en', ''),
    ('quiet_success', 'Włącz swiatlo przy biurku', 'pl', ''),
    ('quiet_warning', 'Turn on the Test Lamp', 'en', 'Done. The device may still be unavailable.'),
    ('quiet_error', 'Turn on the Test Lamp', 'en', 'Done: Test Lamp.'),
    ('complete', 'Włącz swiatlo przy biurku', 'pl', 'Zrobione: Światło przy biurku.'),
    ('complete', 'wlacz swiatlo przy biurku', 'pl', 'Zrobione: Światło przy biurku.'),
    ('complete', 'zgaś swiatlo przy biurku', 'pl', 'Zrobione: Światło przy biurku.'),
    ('complete', 'zgas światło przy biurku', 'pl', 'Zrobione: Światło przy biurku.'),
    ('wrong_state', 'zgaś swiatlo przy biurku', 'pl', UNCERTAIN_PL),
    ('unlinked', 'zgaś swiatlo przy biurku', 'pl', UNCERTAIN_PL),
    ('ordered', 'zgaś swiatlo przy biurku i sprawdź temperaturę', 'pl', UNCERTAIN_PL),
    ('namespaced_location', 'wlacz swiatlo za biurkiem', 'pl',
     'Home Assistant zgłasza, że urządzenie Pasek LED za biurkiem jest włączone.'),
    ('namespaced_unlinked', 'wlacz swiatlo za biurkiem', 'pl', UNCERTAIN_PL),
    ('namespaced_child_context', 'wlacz swiatlo za biurkiem', 'pl', UNCERTAIN_PL),
    ('namespaced_location', 'wlacz swiatlo za fotelem', 'pl', UNCERTAIN_PL),
    ('namespaced_location', 'wlacz swiatlo za biurkiem a potem je wylacz', 'pl', UNCERTAIN_PL),
    ('namespaced_location', 'wlacz swiatlo za biurkiem jutro', 'pl', UNCERTAIN_PL),
    ('partial', 'Turn on the Test Lamp and the other lamp', 'en', "I couldn't confirm the whole request."),
    ('ordered', 'Turn on the Test Lamp, then turn it off', 'en', "I couldn't confirm the whole request."),
    ('extra_call', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('group', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('wrong_target', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('wrong_state', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('unlinked', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('wrong_state', 'Włącz swiatlo przy biurku', 'pl', 'Nie mogę potwierdzić wykonania całego polecenia.'),
    ('failed', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('timeout', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('unrelated', 'Turn on the Test Lamp', 'en', "I couldn't confirm the whole request."),
    ('future', 'Turn on the Test Lamp tomorrow', 'en', "I couldn't confirm the whole request."),
])
async def test_assist_reply_when_provider_fails(hass, caplog, case, asked, language, expected):
    """Use a synthetic provider with the real Assist intent, services and chat log."""
    assert await async_setup_component(hass, 'homeassistant', {})
    assert await async_setup_component(hass, 'conversation', {})
    hass.config.language = language
    name = 'Światło przy biurku' if language == 'pl' else 'Test Lamp'
    namespaced = case.startswith('namespaced_')
    if namespaced:
        name = 'Pasek LED za biurkiem'
    case_turns_off = asked.startswith(('zgaś ', 'zgas '))
    state_after = 'off' if case_turns_off else 'on'
    other = 'input_boolean.other' if case == 'partial' else OTHER
    for eid, label in ((LAMP, name), (other, 'Other Lamp')):
        attrs = {'friendly_name': label}
        if case == 'group' and eid == LAMP:
            attrs['entity_id'] = [other, 'light.missing']
        hass.states.async_set(eid, 'on' if case_turns_off else 'off', attrs)
        async_expose_entity(hass, 'conversation', eid, True)

    dispatched = []

    async def change_power(call):
        eid, = call.data['entity_id']
        dispatched.append(eid)
        if case == 'timeout':
            await asyncio.Event().wait()
        if case != 'wrong_state':
            context = call.context
            if case in ('unlinked', 'namespaced_unlinked'):
                context = None
            elif case == 'namespaced_child_context':
                context = Context(parent_id=call.context.id)
            hass.states.async_set(eid, state_after, hass.states.get(eid).attributes, context=context)

    if case != 'failed':
        hass.services.async_register('light', 'turn_off' if case_turns_off else 'turn_on', change_power)
    provider = MockConfigEntry(domain='openai_conversation', options={'llm_hass_api': ['assist']})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create('conversation', provider.domain, 'test', config_entry=provider).entity_id
    entry = await _setup(hass, voice_agent=provider_id, voice_language=language, automatic_language=case != 'quiet_warning',
                         speak_house_language=True, backup_agent='conversation.backup', conversation_sessions=True,
                         quiet_verified_power=case.startswith('quiet_'),
                         local_commands=False)  # these cases are about the AI's own device call
    agent_id = registry.async_get_entity_id('conversation', entry.domain, f'{entry.entry_id}_voice')
    assert agent_id
    tool_results = []

    async def model(self, agent, user_input):
        assert agent == provider_id
        with chat_session.async_get_chat_session(hass, user_input.conversation_id) as session, \
                chat_log.async_get_chat_log(hass, session, user_input) as log:
            ctx = llm.LLMContext(platform=provider.domain, context=user_input.context, language=user_input.language,
                                 assistant='conversation', device_id=user_input.device_id)
            log.llm_api = await llm.async_get_api(hass, 'assist', ctx)
            tool_name = 'HassTurnOff' if case_turns_off else 'HassTurnOn'
            if namespaced:
                tool = next(item for item in log.llm_api.tools if item.name == tool_name)
                wrapped = llm.NamespacedTool('homecontrol', llm.NamespacedTool('intent', tool))
                log.llm_api.tools = [wrapped]
                tool_name = wrapped.name
                assert tool_name == 'homecontrol__intent__HassTurnOn'

            async def use_tool(args):
                try:
                    payload = await log.llm_api.async_call_tool(llm.ToolInput(tool_name, args))
                except HomeAssistantError:
                    payload = {'error': 'Synthetic service failure'}
                data = getattr(payload, 'data', payload)
                tool_results.append(data)
                log.async_add_assistant_content_without_tools(chat_log.ToolResultContent(
                    agent_id=agent, tool_name=tool_name, tool_call_id=str(len(tool_results)), tool_result=data))

            if case == 'unrelated':
                hass.states.async_set(OTHER, 'on', hass.states.get(OTHER).attributes, context=user_input.context)
            elif case == 'partial':
                await use_tool({'domain': ['light', 'input_boolean'], 'name': 'all'})
            elif case != 'future':
                await use_tool({'name': 'Other Lamp' if case == 'wrong_target' else name})
                if case == 'extra_call':
                    await use_tool({'name': 'Other Lamp'})
            if case in ('quiet_success', 'quiet_warning'):
                speech = ('Gotowe.' if language == 'pl' else 'Done.') if case == 'quiet_success' else expected
                log.async_add_assistant_content_without_tools(chat_log.AssistantContent(agent_id=agent, content=speech))
                reply = intent.IntentResponse(language=language)
                reply.async_set_speech(speech)
                return conversation.ConversationResult(response=reply)
        if namespaced:
            reply = intent.IntentResponse(language=language)
            reply.async_set_error(intent.IntentResponseErrorCode.UNKNOWN, GOOGLE_ERROR)
            return conversation.ConversationResult(response=reply)
        raise ValueError(ERROR)

    with (patch.object(BackedUpAgent, '_converse', autospec=True, side_effect=model) as converse,
          patch('custom_components.sentient.conversation.MAIN_TIMEOUT', 0.1 if case == 'timeout' else 45),
          caplog.at_level('DEBUG', logger='custom_components.sentient.ai'),
          patch('custom_components.sentient.language.async_in_house_language', new_callable=AsyncMock) as translate):
        context = Context()
        if case.startswith('quiet_'):
            deltas = []
            with chat_session.async_get_chat_session(hass, None) as session:
                user_input = conversation.ConversationInput(
                    text=asked, language=language, agent_id=agent_id, device_id='test',
                    satellite_id='assist_satellite.test', conversation_id=session.conversation_id, context=context,
                )
                with chat_log.async_get_chat_log(hass, session, user_input,
                                                 chat_log_delta_listener=lambda *delta: deltas.append(delta)) as log:
                    result = await conversation.async_converse(
                        hass, asked, session.conversation_id, context, language=language, agent_id=agent_id,
                        device_id='test', satellite_id='assist_satellite.test',
                    )
                    if case == 'quiet_success':
                        assert log.content[-1].content in ('Done.', 'Gotowe.')
                    assert not deltas  # no partial provider speech reaches Assist
        else:
            result = await conversation.async_converse(hass, asked, None, context, language=language,
                                                       agent_id=agent_id, device_id='test')
    assert result.response.speech.get('plain', {}).get('speech', '') == expected
    assert result.response.response_type == (
        intent.IntentResponseType.ACTION_DONE if case in ('complete', 'quiet_success', 'quiet_warning', 'quiet_error')
        else intent.IntentResponseType.ERROR
    )
    assert not result.continue_conversation
    converse.assert_awaited_once()
    assert converse.await_args.args[1] == provider_id
    translate.assert_not_awaited()
    if case not in ('quiet_success', 'quiet_warning'):
        assert ('timed out' if case == 'timeout' else GOOGLE_ERROR if namespaced else ERROR) in caplog.text
    assert sorted(dispatched) == sorted({
        'extra_call': [LAMP, OTHER], 'wrong_target': [OTHER],
        'future': [], 'unrelated': [], 'failed': [],
    }.get(case, [LAMP]))
    if case == 'failed':
        assert tool_results[0].get('error')
    if case == 'partial':
        assert len(tool_results[0]['data']['success']) == len(tool_results[0]['data']['failed']) == 1
