"""Light effects through the guarded conversation agent and control service."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components import conversation, light
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import entity_registry, llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.control import Control
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.sessions import GUARDED_API
from tests.test_phase3 import _setup
from tests.test_voice_sessions_control import active, response

ENTITY = 'light.hall'
EFFECT = 'Aurora Glow'
PRIOR = 'Reading Glow'
ACTION = {'entity_id': ENTITY, 'action': 'turn_on', 'effect': EFFECT}


@pytest.mark.parametrize('reports_effect', [True, False])
async def test_assist_guarded_effect_readback(hass, reports_effect):
    """Stub the model while exercising Assist, both tools and HA's light service."""

    class HallLight(light.LightEntity):
        _attr_name = 'Hall'
        _attr_supported_features = light.LightEntityFeature.EFFECT
        _attr_supported_color_modes = {light.ColorMode.HS}
        _attr_is_on = True
        _attr_color_mode = light.ColorMode.HS
        _attr_hs_color = (0, 100)
        _attr_effect_list = [PRIOR, EFFECT]
        _attr_effect = PRIOR
        _attr_should_poll = False

        async def async_turn_on(self, **kwargs):
            calls.append(kwargs)
            if reports_effect:
                self._attr_effect = kwargs['effect']
                self.async_write_ha_state()

    calls = []
    assert await async_setup_component(hass, 'homeassistant', {})
    assert await async_setup_component(hass, 'conversation', {})
    assert await async_setup_component(hass, 'light', {})
    await hass.data[light.DATA_COMPONENT].async_add_entities([HallLight()])
    async_expose_entity(hass, 'conversation', ENTITY, True)
    provider = MockConfigEntry(domain='openai_conversation', options={'llm_hass_api': [GUARDED_API]})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create('conversation', provider.domain, 'test', config_entry=provider).entity_id
    entry = await _setup(hass, guarded_control=True, voice_agent=provider_id, voice_undo=True,
                         focused_tools=True, recheck_unconfirmed=False)
    agent_id = registry.async_get_entity_id('conversation', entry.domain, f'{entry.entry_id}_voice')
    assert agent_id

    async def run_model(self, agent, user_input):
        assert agent == provider_id
        context = llm.LLMContext(platform=provider.domain, context=user_input.context,
                                 language=user_input.language, assistant='conversation', device_id=user_input.device_id)
        api = await llm.async_get_api(hass, GUARDED_API, context)
        found = await api.async_call_tool(llm.ToolInput('sentient_devices', {'query': ENTITY}))
        row, = getattr(found, 'data', found)['devices']
        assert row['entity_id'] == ENTITY
        assert row['attributes']['effect_list'] == [PRIOR, EFFECT]
        assert row['attributes']['effect'] == PRIOR
        requested = {**ACTION, 'effect': row['attributes']['effect_list'][1]}
        changed = await api.async_call_tool(llm.ToolInput('sentient_control', {'actions': [requested]}))
        data = getattr(changed, 'data', changed)
        if user_input.text.endswith('tomorrow'):
            assert 'future time' in data['error']
            return response(data['error'])
        assert data['actions'][0]['status'] == ('verified' if reports_effect else 'attempted')
        return response('Done!')

    with patch.object(BackedUpAgent, '_converse', autospec=True, side_effect=run_model) as model:
        result = await conversation.async_converse(hass, 'Set the hall light to Aurora Glow', None, Context(),
                                                   language='en', agent_id=agent_id, device_id='kitchen')
        assert [call.get('effect') for call in calls] == [EFFECT]
        assert hass.states.get(ENTITY).attributes['effect'] == (EFFECT if reports_effect else PRIOR)
        speech = result.response.speech['plain']['speech']
        assert ('reported the requested state' if reports_effect else 'result not yet confirmed') in speech
        undo = await conversation.async_converse(hass, 'Undo that', result.conversation_id, Context(),
                                                 language='en', agent_id=agent_id, device_id='kitchen')
        assert model.await_count == 1
        future = await conversation.async_converse(hass, 'Set the hall light to Aurora Glow tomorrow',
                                                   None, Context(), language='en', agent_id=agent_id,
                                                   device_id='kitchen')
        assert 'future time' in future.response.speech['plain']['speech']
        assert model.await_count == 2
    if reports_effect:
        assert [call['effect'] for call in calls] == [EFFECT, PRIOR]
        assert hass.states.get(ENTITY).attributes['effect'] == PRIOR
        assert "haven't verified" in undo.response.speech['plain']['speech']
    else:
        assert len(calls) == 1
        assert 'nothing I changed recently' in undo.response.speech['plain']['speech']


@pytest.mark.parametrize(('overrides', 'attributes', 'error'), [
    ({'effect': 'Other Light Effect'}, {'effect_list': [EFFECT]}, 'exact effect name'),
    ({'effect': 'aurora glow'}, {'effect_list': [EFFECT]}, 'exact effect name'),
    ({'effect': ''}, {'effect_list': [EFFECT]}, 'exact effect name'),
    ({}, {}, 'no usable effect list'),
    ({}, {'effect_list': EFFECT}, 'no usable effect list'),
    ({}, {'effect_list': []}, 'no usable effect list'),
    ({'rgb_color': [5, 6, 7]}, {'effect_list': [EFFECT]}, 'on its own'),
    ({'color_temp_kelvin': 2700}, {'effect_list': [EFFECT]}, 'on its own'),
    ({'brightness_pct': 50}, {'effect_list': [EFFECT]}, 'on its own'),
    ({'action': 'turn_off'}, {'effect_list': [EFFECT]}, 'do not apply'),
])
async def test_ineligible_effect_is_rejected_before_any_service(hass, overrides, attributes, error):
    _, session = active()
    hass.states.async_set(ENTITY, 'on', attributes)
    hass.states.async_set('light.other', 'on', {'effect_list': ['Other Light Effect']})
    on = async_mock_service(hass, 'light', 'turn_on')
    off = async_mock_service(hass, 'light', 'turn_off')
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await Control(hass, {}, Mock()).propose(
            session, [{'entity_id': 'light.other', 'action': 'turn_off'}, {**ACTION, **overrides}], Context(),
        )
    assert error in result['error']
    assert not on and not off


@pytest.mark.parametrize('restriction', ['exposure', 'permission', 'never-touch'])
async def test_effect_respects_control_restrictions(hass, restriction):
    _, session = active()
    hass.states.async_set(ENTITY, 'on', {'effect_list': [EFFECT]})
    calls = async_mock_service(hass, 'light', 'turn_on')
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.check_entity.return_value = restriction != 'permission'
    with (
        patch.object(hass.auth, 'async_get_user', AsyncMock(return_value=user)),
        patch('custom_components.sentient.control.async_should_expose', return_value=restriction != 'exposure'),
        patch('custom_components.sentient.never.blocked', return_value=restriction == 'never-touch'),
    ):
        result = await Control(hass, {}, Mock()).propose(session, [ACTION], Context(user_id='limited'))
    assert {'exposure': 'not exposed', 'permission': 'No permission', 'never-touch': 'never-touch'}[restriction] in result['error']
    assert not calls


async def test_confirmed_batch_rechecks_the_live_effect_list(hass):
    _, session = active()
    hass.states.async_set(ENTITY, 'on', {'effect_list': [EFFECT]})
    hass.states.async_set('lock.front', 'unlocked')
    light_calls = async_mock_service(hass, 'light', 'turn_on')
    lock_calls = async_mock_service(hass, 'lock', 'lock')
    control = Control(hass, {}, Mock())
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await control.propose(session, [ACTION, {'entity_id': 'lock.front', 'action': 'lock'}], Context())
        assert result['status'] == 'awaiting_confirmation'
        assert EFFECT in result['question']
        assert not light_calls and not lock_calls
        hass.states.async_set(ENTITY, 'on', {'effect_list': [PRIOR]})
        session.turn += 1
        result = await control.confirm(session, Context())
    assert 'exact effect name' in result['error']
    assert not light_calls and not lock_calls


@pytest.mark.parametrize('case', ['previously_off', 'no_prior_effect', 'manual_change'])
async def test_effect_undo_skips_unsafe_restores(hass, case):
    _, session = active()
    attrs = {'effect_list': [PRIOR, EFFECT]}
    if case == 'manual_change':
        attrs['effect'] = PRIOR
    hass.states.async_set(ENTITY, 'off' if case == 'previously_off' else 'on', attrs)
    restore_on = []

    async def turn_on(call):
        restore_on.append(call.data)
        hass.states.async_set(ENTITY, 'on', {**attrs, 'effect': call.data['effect']}, context=call.context)

    hass.services.async_register('light', 'turn_on', turn_on)
    restore_off = async_mock_service(hass, 'light', 'turn_off')
    control = Control(hass, {'voice_undo': True}, Mock())
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await control.propose(session, [ACTION], Context())
        assert result['actions'][0]['status'] == 'verified'
        if case == 'manual_change':
            hass.states.async_set(ENTITY, 'on', {**attrs, 'effect': PRIOR})
        undone = await control.undo(session, Context())
    assert len(restore_on) == 1
    if case == 'previously_off':
        assert undone['undo'][0]['status'] == 'attempted'
        assert len(restore_off) == 1 and dict(restore_off[0].data) == {'entity_id': ENTITY}
    else:
        expected = 'no reported effect' if case == 'no_prior_effect' else 'changed since the action'
        assert expected in undone['undo'][0]['reason']
        assert not restore_off
