"""Guarded light outcomes when Home Assistant raises after dispatch."""

import logging
from datetime import timedelta
from unittest.mock import Mock, patch

import pytest
import voluptuous as vol
from homeassistant.components import conversation, light
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry, llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient.control import RECHECK_AFTER, Control
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.sessions import GUARDED_API
from tests.test_phase3 import _setup
from tests.test_voice_sessions_control import active, response

LAMP = 'light.test_lamp'
RAW_ERROR = 'Synthetic save-on-change error from 192.0.2.7'


@pytest.mark.parametrize(('report', 'status', 'speech'), [
    ('attributed', 'verified', 'reported the requested state'),
    ('unlinked', 'attempted', 'result not yet confirmed'),
    ('wrong_brightness', 'failed', 'request failed'),
])
async def test_assist_reports_guarded_light_service_error_from_evidence(hass, caplog, report, status, speech):
    """Use the registered Sentient conversation agent, guarded tool and HA light service."""
    calls = []
    tool_results = []

    class TestLamp(light.LightEntity):
        _attr_name = 'Test Lamp'
        _attr_supported_color_modes = {light.ColorMode.COLOR_TEMP}
        _attr_color_mode = light.ColorMode.COLOR_TEMP
        _attr_color_temp_kelvin = 4000
        _attr_brightness = 80
        _attr_is_on = True
        _attr_should_poll = False

        async def async_turn_on(self, **kwargs):
            calls.append(kwargs)
            self._attr_color_temp_kelvin = kwargs['color_temp_kelvin']
            self._attr_brightness = kwargs['brightness'] - (report == 'wrong_brightness')
            if report == 'unlinked':
                hass.states.async_set(self.entity_id, 'on', {
                    'brightness': self._attr_brightness,
                    'color_temp_kelvin': self._attr_color_temp_kelvin,
                })
            else:
                # Simulate a push after the handler raises, using the entity's service context.
                hass.loop.call_later(0.01, self.async_write_ha_state)
            raise HomeAssistantError(RAW_ERROR)

    assert await async_setup_component(hass, 'homeassistant', {})
    assert await async_setup_component(hass, 'conversation', {})
    assert await async_setup_component(hass, 'light', {})
    await hass.data[light.DATA_COMPONENT].async_add_entities([TestLamp()])
    async_expose_entity(hass, 'conversation', LAMP, True)
    provider = MockConfigEntry(domain='openai_conversation', options={'llm_hass_api': [GUARDED_API]})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create('conversation', provider.domain, 'test', config_entry=provider).entity_id
    entry = await _setup(hass, guarded_control=True, voice_agent=provider_id, voice_undo=True, focused_tools=True)
    agent_id = registry.async_get_entity_id('conversation', entry.domain, f'{entry.entry_id}_voice')
    assert agent_id

    async def run_model(self, agent, user_input):
        assert agent == provider_id
        context = llm.LLMContext(platform=provider.domain, context=user_input.context, language=user_input.language,
                                 assistant='conversation', device_id=user_input.device_id)
        api = await llm.async_get_api(hass, GUARDED_API, context)
        result = await api.async_call_tool(llm.ToolInput('sentient_control', {'actions': [
            {'entity_id': LAMP, 'action': 'turn_on', 'brightness_pct': 80, 'color_temp_kelvin': 2700},
        ]}))
        tool_results.append(getattr(result, 'data', result))
        return response('Everything is done!')

    with (patch.object(BackedUpAgent, '_converse', autospec=True, side_effect=run_model) as model,
          caplog.at_level(logging.DEBUG, logger=Control.__module__)):
        result = await conversation.async_converse(hass, 'Set the test lamp to 80 percent and 2700 kelvin', None,
                                                   Context(), language='en', agent_id=agent_id, device_id='test')
        model.assert_awaited_once()
    data, = tool_results
    assert RAW_ERROR not in str(data) and '192.0.2.7' not in str(data)
    assert data['actions'][0]['status'] == status
    assert data['assessment']['state'] == {
        'verified': 'reported_complete', 'attempted': 'unverified', 'failed': 'failed',
    }[status]
    assert data['assessment']['can_retry_automatically'] is False
    assert data['assessment']['physical_completion_confirmed'] is False
    spoken = result.response.speech['plain']['speech']
    assert speech in spoken
    assert 'Everything is done' not in spoken and '192.0.2.7' not in spoken and RAW_ERROR not in spoken
    assert RAW_ERROR in caplog.text
    assert len(calls) == 1


@pytest.mark.parametrize(('case', 'status'), [
    ('no_update', 'failed'),
    ('already_matched', 'attempted'),
    ('metadata_only', 'attempted'),
    ('metadata_after_manual_change', 'attempted'),
    ('other_entity', 'failed'),
    ('turn_context', 'attempted'),
    ('automation_context', 'attempted'),
    ('wrong_rgb', 'failed'),
    ('wrong_kelvin', 'failed'),
    ('wrong_effect', 'failed'),
    ('effect', 'verified'),
    ('turn_off', 'verified'),
    ('timeout', 'attempted'),
])
async def test_error_readback_requires_a_fresh_requested_change(hass, case, status):
    _, session = active()
    action = {'entity_id': LAMP, 'action': 'turn_on', 'brightness_pct': 80, 'rgb_color': [1, 2, 3]}
    attributes = {'brightness': 204, 'rgb_color': (1, 2, 3)}
    initial_state, initial_attrs, target = 'off', {}, 'on'
    if case in ('already_matched', 'metadata_only'):
        initial_state, initial_attrs = 'on', attributes
    if case == 'wrong_rgb':
        attributes['rgb_color'] = (1, 2, 4)
    if case == 'wrong_kelvin':
        action.pop('rgb_color')
        action['color_temp_kelvin'] = 2700
        attributes['color_temp_kelvin'] = 2701
    if case in ('effect', 'wrong_effect'):
        action = {'entity_id': LAMP, 'action': 'turn_on', 'effect': 'Shimmer'}
        initial_state, initial_attrs = 'on', {'effect': 'Steady', 'effect_list': ['Steady', 'Shimmer']}
        attributes = {**initial_attrs, 'effect': 'Shimmer' if case == 'effect' else 'Steady'}
    if case == 'turn_off':
        action = {'entity_id': LAMP, 'action': 'turn_off'}
        initial_state, target = 'on', 'off'
    hass.states.async_set(LAMP, initial_state, initial_attrs)
    turn_context = Context()
    contexts = []

    async def change(call):
        contexts.append(call.context)
        if case == 'metadata_after_manual_change':
            hass.states.async_set(LAMP, target, attributes)
        if case in ('metadata_only', 'metadata_after_manual_change'):
            hass.states.async_set(LAMP, target, {**attributes, 'friendly_name': 'New name'}, context=call.context)
        elif case not in ('no_update', 'already_matched'):
            context = call.context
            if case == 'turn_context':
                context = turn_context
            elif case == 'automation_context':
                context = Context(parent_id=call.context.id)
            hass.states.async_set('light.other' if case == 'other_entity' else LAMP, target, attributes, context=context)
        if case == 'timeout':
            raise TimeoutError(RAW_ERROR)
        raise HomeAssistantError(RAW_ERROR)

    hass.services.async_register('light', action['action'], change)
    control = Control(hass, {'voice_undo': True, 'recheck_unconfirmed': case != 'timeout'}, Mock())
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await control.propose(session, [action], turn_context)
    assert result['actions'][0]['status'] == status
    assert RAW_ERROR not in str(result)
    assert bool(session.undo) == (status == 'verified')
    if case == 'timeout':
        assert result['actions'][0]['accepted'] is False
    hass.states.async_set(LAMP, target, {**attributes, 'friendly_name': 'Late report'})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=RECHECK_AFTER + 1))
    await hass.async_block_till_done()
    assert result['actions'][0]['status'] == status
    assert len(contexts) == 1 and contexts[0].parent_id == turn_context.id and contexts[0].id != turn_context.id


async def test_light_schema_rejection_cannot_be_verified(hass):
    _, session = active()
    hass.states.async_set(LAMP, 'off')
    service = Mock()

    def reject(_data):
        hass.states.async_set(LAMP, 'on')
        raise vol.Invalid(RAW_ERROR)

    hass.services.async_register('light', 'turn_on', service, schema=reject)
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await Control(hass, {}, Mock()).propose(session, [{'entity_id': LAMP, 'action': 'turn_on'}], Context())
    service.assert_not_called()
    assert result['actions'][0]['status'] == 'failed'
    assert RAW_ERROR not in str(result)


@pytest.mark.parametrize(('fault_report', 'status'), [('on', 'verified'), ('off', 'failed')])
async def test_light_exception_stops_remaining_targets_even_with_a_report(hass, fault_report, status):
    _, session = active()
    entities = ['light.first', LAMP, 'light.last']
    for eid in entities:
        hass.states.async_set(eid, 'off')
    calls = []

    async def turn_on(call):
        eid = call.data['entity_id']
        calls.append(call)
        hass.states.async_set(eid, fault_report if eid == LAMP else 'on', context=call.context)
        if eid == LAMP:
            raise HomeAssistantError(RAW_ERROR)

    hass.services.async_register('light', 'turn_on', turn_on)
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await Control(hass, {}, Mock()).propose(session, [
            {'entity_id': eid, 'action': 'turn_on'} for eid in entities
        ], Context())
    assert [call.data['entity_id'] for call in calls] == entities[:2]
    assert calls[0].context.id != calls[1].context.id
    assert [row['status'] for row in result['actions']] == ['verified', status, 'not_started']
    assert result['assessment']['state'] == 'partial'
    assert RAW_ERROR not in str(result)


async def test_guarded_undo_refuses_changed_registry_source_with_same_state(hass):
    from homeassistant.helpers import entity_registry as er

    _, session = active()
    registry = er.async_get(hass)
    entity = registry.async_get_or_create('light', 'test', 'original', suggested_object_id=LAMP.split('.')[1])
    assert entity.entity_id == LAMP
    hass.states.async_set(LAMP, 'off')
    async def turn_on(call):
        hass.states.async_set(LAMP, 'on', context=call.context)

    hass.services.async_register('light', 'turn_on', turn_on)
    off = async_mock_service(hass, 'light', 'turn_off')
    control = Control(hass, {'voice_undo': True}, Mock())
    with patch('custom_components.sentient.control.async_should_expose', return_value=True):
        result = await control.propose(session, [{'entity_id': LAMP, 'action': 'turn_on'}], Context())
        assert result['actions'][0]['status'] == 'verified' and session.undo
        observed = hass.states.get(LAMP)
        registry.async_update_entity(LAMP, new_unique_id='replacement')
        assert hass.states.get(LAMP) is observed  # no changed-state shortcut can justify the refusal
        out = await control.undo(session, Context())
    assert out['undo'][0]['status'] == 'skipped' and not off
