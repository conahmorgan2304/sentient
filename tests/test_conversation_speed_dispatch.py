"""Observed dispatch and HA assembly measurements, not inferred provider billing."""
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.core import Context

from custom_components.sentient.conversation_quality import ConversationQuality, dispatch_meter, note_dispatch, TURN
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_camera_detection_count import house, ask, URL  # noqa: F401
from tests.test_voice_retry import BUSY, _error
from tests.test_voice_sessions_control import agent, request, response


async def test_actual_assist_local_and_provider_assembly_with_chat_history(hass, assist, hass_admin_user):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(voice_timing_diagnostics=True, instant_answers=True)
    context = Context(user_id=hass_admin_user.id)
    await turn('What time is it?', context=context)
    provider.assert_not_awaited()
    local = rt.conversation_quality.turns[-1]['dispatch']
    assert local == dispatch_meter()
    _, _, cid = await turn('Tell me a joke', 'A long answer about ducks in the garden.', context=context)
    provider.assert_awaited_once()
    first = rt.conversation_quality.turns[-1]['dispatch']
    assert first['main'] == 1 and first['backup'] == first['native'] == first['ai_task'] == 0
    assert first['samples'] == 1 and first['system_chars'] > 0 and first['schema_chars'] > 0
    assert first['chat_chars'] >= len('Tell me a joke')
    await turn('Tell me another joke', 'Another answer about ducks.', cid=cid, context=context)
    provider.assert_awaited_once()
    second = rt.conversation_quality.turns[-1]['dispatch']
    assert second['samples'] == second['main'] == 1
    assert second['chat_chars'] > first['chat_chars']
    assert not actions
    saved = repr(rt.conversation_quality._data())
    assert 'Tell me a joke' not in saved and 'ducks in the garden' not in saved and 'synthetic_provider' not in saved
    summary = rt.conversation_quality.summary()['speed']['dispatch']
    assert summary['turns'] == 3 and summary['without_ai_dispatch'] == 1 and summary['without_agent'] == 1
    assert summary['main_attempts'] == 2 and summary['input_samples'] == summary['input_possible'] == 2


@pytest.mark.parametrize('native', [True, False])
async def test_actual_wrapper_retry_and_backup_attempts(hass, native):
    options = {'voice_timing_diagnostics': True, 'voice_agent': 'conversation.primary', 'instant_answers': False}
    if not native:
        options['backup_agent'] = 'conversation.backup'
    obj, rt = agent(hass, options)
    rt.timeline = Mock()
    rt.speech = None
    replies = [_error(BUSY), _error(BUSY), response('Backup here.')]
    with patch('custom_components.sentient.conversation.conversation.async_converse',
               AsyncMock(side_effect=replies)) as calls, patch.object(obj, 'async_write_ha_state'), \
            patch('custom_components.sentient.conversation.RETRY_PAUSE', 0):
        result = await obj.async_process(request('Tell me a joke'))
    assert result.response.speech['plain']['speech'] == 'Backup here.'
    assert [call.kwargs['agent_id'] for call in calls.await_args_list] == [
        'conversation.primary', 'conversation.primary', obj.backup_agent]
    receipt = rt.conversation_quality.turns[-1]['dispatch']
    assert receipt['main'] == 2 and receipt['backup'] == 1 and receipt['native'] == int(native)
    assert receipt['samples'] == 0  # no pretend assembly from a mocked provider response
    assert rt.conversation_quality.summary()['speed']['dispatch']['input_possible'] == 3 - int(native)


async def test_real_voice_ai_task_attempt_is_counted_without_agent_claim(assist, hass):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(voice_timing_diagnostics=True, instant_answers=True, automatic_language=True)
    calls = []

    async def service(call):
        calls.append(call)
        return {'data': 'translation'}

    from homeassistant.core import SupportsResponse
    hass.services.async_register('ai_task', 'generate_data', service, supports_response=SupportsResponse.ONLY)

    async def translate(_hass, _options, text):
        # Exercise the real service-attempt boundary of the AI gate, not an invented count.
        await rt.ai._async_service({'task_name': 'Sentient: speech language', 'instructions': 'Translate it'})
        return text

    with patch('custom_components.sentient.language.async_in_house_language', side_effect=translate):
        await turn('What time is it?')
    provider.assert_not_awaited()
    assert len(calls) == 1 and not actions
    d = rt.conversation_quality.turns[-1]['dispatch']
    assert d['main'] == d['backup'] == 0 and d['ai_task'] == 1
    assert rt.conversation_quality.summary()['speed']['dispatch']['without_ai_dispatch'] == 0
    assert rt.conversation_quality.summary()['speed']['dispatch']['without_agent'] == 1


async def test_guest_and_selftest_do_not_add_dispatch_rows(assist):
    turn, _, _, _, _, rt = assist
    rt.options.update(voice_timing_diagnostics=True, instant_answers=True)
    await turn('What time is it?')
    before = len(rt.conversation_quality.turns)
    rt.speech.guest_mode = True
    await turn('What time is it?')
    assert len(rt.conversation_quality.turns) == before
    rt.speech.guest_mode = False
    from custom_components.sentient.selftest import ACTIVE
    token = ACTIVE.set(True)
    try:
        await turn('Tell me a joke', 'A test joke.')
    finally:
        ACTIVE.reset(token)
    assert len(rt.conversation_quality.turns) == before


def test_legacy_rows_not_inferred_and_native_subset_or_task_distinguished():
    q = ConversationQuality()
    def row(dispatch=None, ms=10, **kwargs):
        return q.record(text='a request', reply='a response', carried=False, asked_back=False, error=False,
                        ms=ms, dispatch=dispatch, **kwargs)
    row(ms=9999, instant=False, prompt_chars=1234)  # old unknown turn
    for _ in range(10):
        row(dispatch_meter(), ms=50)
        row({**dispatch_meter(), 'backup': 1, 'native': 1}, ms=60)
        row({**dispatch_meter(), 'main': 2, 'backup': 1, 'native': 1, 'samples': 2,
             'system_chars': 3000, 'chat_chars': 1000, 'schema_chars': 2000}, ms=2000)
        row({**dispatch_meter(), 'ai_task': 1}, ms=1000)
    d = q.summary()['speed']['dispatch']
    assert d == {'turns': 40, 'total_turns': 41, 'without_ai_dispatch': 20, 'without_agent': 20,
                 'main_attempts': 20, 'backup_attempts': 20, 'native_attempts': 20, 'ai_task_attempts': 10,
                 'without_ms': 55, 'with_ms': 1500, 'input_samples': 20, 'input_possible': 20,
                 'complete_input_turns': 10, 'system_chars': 3000, 'chat_chars': 1000, 'schema_chars': 2000}
    row({**dispatch_meter(), 'main': 1, 'samples': 2})  # malformed metrics cannot distort denominator
    assert q.summary()['speed']['dispatch']['turns'] == 40


def test_closed_or_disabled_turn_cannot_be_incremented_later():
    data = dispatch_meter()
    t = TURN.set({'meter_open': False, 'dispatch_meter': data})
    try:
        note_dispatch('main')
        note_dispatch('ai_task')
    finally:
        TURN.reset(t)
    assert data == dispatch_meter()


async def test_real_early_camera_count_without_instant_flag_is_correctly_no_dispatch(house, aioclient_mock):
    house.rt.options['voice_timing_diagnostics'] = True
    aioclient_mock.get(URL, json=[])
    reply = await ask(house)
    assert 'returned 0 person detections' in reply
    row = house.rt.conversation_quality.turns[-1]
    assert row['instant'] is True  # the new exact local count explicitly records its instant route
    assert row['dispatch'] == dispatch_meter()
    # The older presence-history route does not explicitly set the instant
    # marker. Actual dispatch evidence must still count it as local.
    await ask(house, "Has anyone been seen on the Front Door Doorbell camera in the last two hours?")
    row = house.rt.conversation_quality.turns[-1]
    assert row['instant'] is False
    assert row['dispatch'] == dispatch_meter()
    assert house.rt.conversation_quality.summary()['speed']['dispatch']['without_ai_dispatch'] == 2


async def test_native_third_attempt_after_selected_backup_is_still_backup(hass):
    obj, rt = agent(hass, {'voice_timing_diagnostics': True, 'voice_agent': 'conversation.primary',
                           'backup_agent': 'conversation.backup', 'instant_answers': False})
    rt.timeline = Mock()
    rt.speech = None
    offline = 'Connection refused: cannot connect to host'
    replies = [_error(offline), _error(offline), response('Native reply.')]
    with patch('custom_components.sentient.conversation.conversation.async_converse',
               AsyncMock(side_effect=replies)) as calls, patch.object(obj, 'async_write_ha_state'), \
            patch('custom_components.sentient.conversation.RETRY_PAUSE', 0):
        await obj.async_process(request('Turn off the desk lamp'))
    assert [call.kwargs['agent_id'] for call in calls.await_args_list] == [
        'conversation.primary', 'conversation.backup', 'conversation.home_assistant']
    d = rt.conversation_quality.turns[-1]['dispatch']
    assert d['main'] == 1 and d['backup'] == 2 and d['native'] == 1


def test_nested_synthetic_job_cannot_inflate_active_turn():
    from custom_components.sentient.selftest import ACTIVE
    data = dispatch_meter()
    t = TURN.set({'meter_open': True, 'dispatch_meter': data})
    active = ACTIVE.set(True)
    try:
        note_dispatch('ai_task')
        note_dispatch('backup', native=True)
    finally:
        ACTIVE.reset(active)
        TURN.reset(t)
    assert data == dispatch_meter()


@pytest.mark.parametrize('assist', ['sentient'], indirect=True)
async def test_compact_chat_does_not_send_unrelated_house_readings_or_routine(hass, assist, hass_admin_user):
    """Measure actual provider payload on two fresh, explicit simple chat turns."""
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.helpers import entity_registry
    from tests.test_mind import _kitchen

    turn, provider, actions, _, _, rt = assist
    rt.options.update(voice_timing_diagnostics=True, current_house_context=True)
    area, speaker = _kitchen(hass)
    for i in range(8):
        name = f'Kitchen thermometer {i}'
        registry = entity_registry.async_get(hass)
        dev = registry.async_get_or_create('sensor', 'test', f'thermometer{i}', suggested_object_id=f'kitchen_thermometer_{i}')
        registry.async_update_entity(dev.entity_id, area_id=area.id)
        hass.states.async_set(dev.entity_id, str(i + 15), {'friendly_name': name, 'device_class': 'temperature', 'unit_of_measurement': '°C'})
        async_expose_entity(hass, 'conversation', dev.entity_id, True)
    rt.shortcuts.upsert({'name': 'Water the plants'})
    context = Context(user_id=hass_admin_user.id)
    with patch.object(rt.house_context, 'snapshot', wraps=rt.house_context.snapshot) as snapshot:
        with patch('custom_components.sentient.focus.compact_chat_context', return_value=False):
            await turn('Tell me a joke', 'A joke.', context=context, device=speaker.id)
        provider.assert_awaited_once()
        snapshot.assert_awaited_once()
        baseline = rt.conversation_quality.turns[-1]['dispatch']
        snapshot.reset_mock()
        _, _, cid = await turn('Tell me a joke', 'A joke.', context=context, device=speaker.id)
        provider.assert_awaited_once()
        snapshot.assert_not_awaited()
        candidate = rt.conversation_quality.turns[-1]['dispatch']
    # Actual provider boundary, not a static tool-preview count.
    print(f'Actual provider system chars {baseline["system_chars"]}->{candidate["system_chars"]}; schema chars {baseline["schema_chars"]}->{candidate["schema_chars"]}')
    assert candidate['system_chars'] < baseline['system_chars'] - 600
    assert candidate['schema_chars'] < baseline['schema_chars']
    assert not actions
    assert candidate['samples'] == candidate['main'] == 1
    # The next complex request retains its complete ordinary evidence route.
    with patch.object(rt.house_context, 'snapshot', wraps=rt.house_context.snapshot) as snapshot:
        await turn('Why is the heating not working?', 'I need to check.', context=context, device=speaker.id, cid=cid)
        provider.assert_awaited_once()
        snapshot.assert_awaited_once()
    assert not actions
