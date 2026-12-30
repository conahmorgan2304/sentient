"""Exact local guarded lights: actual Assist entry, one dispatch, existing undo receipt."""
from unittest.mock import patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry, entity_registry

from custom_components.sentient.local_commands import guarded_light_request
from tests.test_guarded_command_reply import LAMP, NAME, assist, power  # noqa: F401


@pytest.fixture
async def local_light(hass, assist):
    turn, provider, calls, behaviour, expose, rt = assist
    rt.options.update(local_commands=True, voice_undo=True, guarded_control=True)
    hass.states.async_remove(LAMP)
    entry = entity_registry.async_get(hass).async_get_or_create('light', 'test', 'physical-lamp', suggested_object_id='desk_lamp')
    assert entry.entity_id == LAMP
    expose(LAMP, NAME)
    hass.states.async_set(LAMP, 'on', {'friendly_name': NAME})
    return assist


async def test_plain_named_light_uses_no_provider_retains_context_and_undo(hass, local_light):
    turn, rounds, calls, _, _, rt = local_light
    rt.options['voice_timing_diagnostics'] = True
    speech, listen, cid = await turn('Turn off the Desk Lamp, please')
    assert speech == 'Desk Lamp is off.' and not listen
    rounds.assert_not_awaited()
    assert len(calls) == 1 and hass.states.get(LAMP).state == 'off'
    dispatch = rt.conversation_quality.turns[-1]['dispatch']
    assert dispatch['main'] == dispatch['backup'] == dispatch['ai_task'] == 0
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert session.task_state == 'completed' and session.entities == [LAMP]
    assert len(session.undo) == 1 and session.undo[0]['entity_id'] == LAMP and session.undo[0]['source'] is not None
    assert session.undo[0]['after_state'] is hass.states.get(LAMP)
    # The local statement is in the exact conversation used by the next model turn.
    reply, listen, _ = await turn('How should we plan the lighting?', 'Which room comes first?', cid=cid)
    assert reply == 'Which room comes first?' and listen
    rounds.assert_awaited_once()
    assert any(message.role == 'assistant' and message.content == speech for message in rounds.call_args.kwargs['messages'])
    assert len(calls) == 1
    await turn('Undo that', cid=cid)
    rounds.assert_not_awaited()
    assert [call.service for call in calls] == ['turn_off', 'turn_on'] and hass.states.get(LAMP).state == 'on'


async def test_same_exact_command_with_local_disabled_still_uses_provider(hass, local_light):
    turn, rounds, calls, _, _, rt = local_light
    rt.options['local_commands'] = False
    speech, listen, _ = await turn('Turn off the Desk Lamp', [power(LAMP, 'turn_off')])
    assert not listen and 'off' in speech
    rounds.assert_awaited_once()
    assert len(calls) == 1


async def test_turn_on_and_exact_alias_also_keep_existing_undo(hass, local_light):
    turn, rounds, calls, _, _, _ = local_light
    hass.states.async_set(LAMP, 'off', {'friendly_name': NAME})
    entity_registry.async_get(hass).async_update_entity(LAMP, aliases={'Reading light'})
    speech, listen, cid = await turn('Switch the Reading light on')
    assert speech == 'Desk Lamp is on.' and not listen and len(calls) == 1
    rounds.assert_not_awaited()
    await turn('Undo that', cid=cid)
    rounds.assert_not_awaited()
    assert [call.service for call in calls] == ['turn_on', 'turn_off'] and hass.states.get(LAMP).state == 'off'


@pytest.mark.parametrize('words', [
    'Turn all lights off', 'Turn it off', 'Turn off the light', 'Do not switch the Desk Lamp off',
    'Turn off the Desk Lamp and the TV', 'Turn off the Desk Lamp in five minutes',
    'Turn off the Desk Lamp. Turn the TV on.', 'Kill the light in here',
])
async def test_nonstandalone_words_do_not_become_new_local_authority(hass, local_light, words):
    *_, rt = local_light
    assert guarded_light_request(hass, rt, words) is None


@pytest.mark.parametrize('case', ['missing_collision', 'hidden_collision', 'group', 'private', 'unregistered'])
async def test_unusable_or_ambiguous_target_never_takes_local_guarded_route(hass, local_light, case):
    turn, rounds, calls, _, expose, rt = local_light
    registry = entity_registry.async_get(hass)
    if case in ('missing_collision', 'hidden_collision'):
        other = registry.async_get_or_create('light', 'test', 'other-lamp', suggested_object_id='other_lamp', original_name=NAME)
        registry.async_update_entity(other.entity_id, aliases={NAME})
        if case == 'hidden_collision':
            expose(other.entity_id, NAME)
            async_expose_entity(hass, 'conversation', other.entity_id, False)
            registry.async_update_entity(other.entity_id, hidden_by=entity_registry.RegistryEntryHider.USER)
    elif case == 'group':
        hass.states.async_set(LAMP, 'on', {'friendly_name': NAME, 'entity_id': ['light.other']})
    elif case == 'private':
        room = area_registry.async_get(hass).async_create('Private room')
        registry.async_update_entity(LAMP, area_id=room.id)
        rt.profiles.for_area = lambda area_id: {'private': True} if area_id == room.id else None
    else:
        registry.async_remove(LAMP)
        expose(LAMP, NAME)
    assert guarded_light_request(hass, rt, 'Turn off the Desk Lamp') is None
    await turn('Turn off the Desk Lamp', 'Which light do you mean?')
    rounds.assert_awaited_once()
    assert not calls


async def test_ask_first_remains_normal_guarded_confirmation(hass, local_light):
    turn, rounds, calls, _, _, rt = local_light
    with patch.object(type(rt.control), 'needs_confirmation', return_value=True):
        speech, listen, cid = await turn('Turn off the Desk Lamp', [power(LAMP, 'turn_off')], 'Done.')
        assert listen and 'Shall I turn off Desk Lamp' in speech and not calls
        assert rounds.await_count == 2
        await turn('Yes', cid=cid)
    rounds.assert_not_awaited()
    assert len(calls) == 1 and hass.states.get(LAMP).state == 'off'


async def test_revoke_exposure_during_control_validation_does_not_dispatch_or_fall_back(hass, local_light):
    turn, rounds, calls, _, _, rt = local_light
    original = rt.control.validate

    async def revoked(actions, context):
        await original(actions, context)
        async_expose_entity(hass, 'conversation', LAMP, False)

    with patch.object(rt.control, 'validate', side_effect=revoked):
        speech, listen, _ = await turn('Turn off the Desk Lamp')
    assert "can't safely change that light" in speech and not listen
    assert not calls and hass.states.get(LAMP).state == 'on'
    rounds.assert_not_awaited()


async def test_unverified_light_change_never_replayed_or_undone(hass, local_light):
    turn, rounds, calls, behaviour, _, _ = local_light
    behaviour['default'] = 'silent'
    speech, listen, cid = await turn('Turn off the Desk Lamp')
    assert "couldn't verify" in speech and "haven't repeated" in speech and not listen
    rounds.assert_not_awaited()
    assert len(calls) == 1 and hass.states.get(LAMP).state == 'on'
    speech, _, _ = await turn('Undo that', cid=cid)
    assert 'nothing I changed recently' in speech and len(calls) == 1
    rounds.assert_not_awaited()


async def test_intervening_change_does_not_make_local_undo_authorised(hass, local_light):
    turn, rounds, calls, _, _, _ = local_light
    _, _, cid = await turn('Turn off the Desk Lamp')
    hass.states.async_set(LAMP, 'on', {'friendly_name': NAME, 'brightness': 10})
    hass.states.async_set(LAMP, 'off', {'friendly_name': NAME})
    await turn('Undo that', cid=cid)
    assert len(calls) == 1 and hass.states.get(LAMP).state == 'off'
    rounds.assert_not_awaited()


async def test_read_permission_denied_does_not_route_or_dispatch(hass, local_light, hass_admin_user):
    from homeassistant.auth.permissions.const import POLICY_READ
    from homeassistant.core import Context

    turn, rounds, calls, _, _, _ = local_light
    with patch.object(type(hass_admin_user.permissions), 'check_entity', autospec=True,
                      side_effect=lambda _self, eid, policy: not (eid == LAMP and policy == POLICY_READ)):
        speech, listen, _ = await turn('Turn off the Desk Lamp', context=Context(user_id=hass_admin_user.id))
    assert "can't safely change that light" in speech and not listen and not calls
    rounds.assert_not_awaited()


async def test_guest_never_uses_new_local_guarded_admission(local_light):
    turn, _, calls, _, _, rt = local_light
    rt.speech.guest_mode = True
    await turn('Turn off the Desk Lamp', 'I cannot change that light.')
    assert not calls
    assert not any(session.undo for session in rt.sessions.items.values())


async def test_never_touch_stays_a_refusal_without_an_ai_attempt(hass, local_light):
    turn, rounds, calls, _, _, _ = local_light
    with patch('custom_components.sentient.never.blocked', side_effect=lambda _hass, entity: entity == LAMP):
        speech, listen, _ = await turn('Turn off the Desk Lamp')
    assert "can't safely change that light" in speech and not listen and not calls
    rounds.assert_not_awaited()


async def test_access_revoked_while_light_reports_does_not_retain_undo(hass, local_light):
    turn, rounds, calls, _, _, rt = local_light

    async def change(call):
        calls.append(call)
        hass.states.async_set(LAMP, 'off', {'friendly_name': NAME}, context=call.context)
        async_expose_entity(hass, 'conversation', LAMP, False)

    hass.services.async_register('light', 'turn_off', change)
    speech, listen, _ = await turn('Turn off the Desk Lamp')
    assert "couldn't verify" in speech and not listen and len(calls) == 1
    assert hass.states.get(LAMP).state == 'off' and not any(session.undo for session in rt.sessions.items.values())
    rounds.assert_not_awaited()


async def test_opt_in_quiet_power_keeps_verified_undo_but_no_spoken_success(hass, local_light):
    turn, rounds, calls, _, _, rt = local_light
    rt.options['quiet_verified_power'] = True
    speech, listen, cid = await turn('Turn off the Desk Lamp', satellite='assist_satellite.desk')
    assert speech == '' and not listen and len(calls) == 1 and hass.states.get(LAMP).state == 'off'
    rounds.assert_not_awaited()
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert len(session.undo) == 1
