"""Guarded Assist must not act on a rejected device list."""
import pytest
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS, ToolResultContent
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import Context
from homeassistant.helpers import llm

from tests.test_guarded_command_reply import assist, power  # noqa: F401

HEATER = 'climate.bedroom'
OTHER = 'climate.other'
NAME = 'Bedroom heater'
OTHER_NAME = 'Other heater'
QUESTION = 'Which device do you mean? Please repeat the full request with its name.'


def choices(*ids):
    return llm.ToolInput('sentient_clarify', {'candidates': list(ids)})


def heating(hass, expose, calls):
    for eid, name in ((HEATER, NAME), (OTHER, OTHER_NAME)):
        expose(eid, name)
        hass.states.async_set(eid, 'heat', {'friendly_name': name, 'temperature': 18})

    async def change(call):
        calls.append(call)
        state = hass.states.get(call.data['entity_id'])
        hass.states.async_set(state.entity_id, state.state, dict(state.attributes) | {'temperature': call.data['temperature']},
                              context=call.context)

    hass.services.async_register('climate', 'set_temperature', change)


@pytest.mark.parametrize('bad', ['missing', 'unexposed', 'all_missing'])
async def test_rejected_choices_are_neutral_and_terminal(hass, hass_admin_user, assist, bad):
    turn, rounds, calls, _, expose, rt = assist
    rt.options['specific_clarification'] = True
    heating(hass, expose, calls)
    context = Context(user_id=hass_admin_user.id)
    ids = [HEATER, OTHER]
    if bad == 'missing':
        hass.states.async_remove(OTHER)
    elif bad == 'unexposed':
        async_expose_entity(hass, 'conversation', OTHER, False)
    else:
        ids = ['climate.missing_one', 'climate.missing_two']
    speech, listen, cid = await turn('Set the heating to 21', [choices(*ids)],
                                     [power(HEATER, 'set_temperature', temperature=21)],
                                     'Should I set the Bedroom heater?', context=context)
    assert speech == QUESTION and not listen
    assert not calls and rounds.await_count == 3
    log = hass.data[DATA_CHAT_LOGS][cid]
    assert log.content[-1].content == QUESTION
    results = [row for row in log.content if isinstance(row, ToolResultContent)]
    assert 'Some choices are no longer accessible' in str(results[-2].tool_result)
    assert 'Wait for the user' in str(results[-1].tool_result)
    assert all(name not in str(results[-2].tool_result) for name in (HEATER, OTHER, NAME, OTHER_NAME))
    session, = [value for key, value in rt.sessions.items.items() if key[0] == cid]
    assert not session.pending and not session.entities and not session.clarification_resolution
    assert session.clarification == {'kind': 'unresolved_device', 'question': QUESTION, 'turn': session.turn}
    assert not session.goal and not session.follow_up_context and not session.correction

    for short in ('yes', 'first', 'all', NAME):
        reply, listening, _ = await turn(short, cid=cid, context=context)
        assert reply and not listening and not calls
        rounds.assert_not_awaited()

    # A fresh explicit device request still requires normal heating confirmation.
    speech, listen, new_cid = await turn(f'Set the {NAME} to 23', [power(HEATER, 'set_temperature', temperature=23)],
                                        'Done.', context=context, cid=cid)
    assert speech.startswith('Shall I') and listen and not calls and new_cid != cid
    messages = rounds.call_args_list[0].kwargs['messages']
    assert not any(message.content and ('Set the heating to 21' in message.content or 'Other heater' in message.content)
                   for message in messages)
    speech, listen, _ = await turn('yes', cid=new_cid, context=context)
    assert not listen and len(calls) == 1 and calls[0].data['entity_id'] == HEATER
    assert hass.states.get(HEATER).attributes['temperature'] == 23


@pytest.mark.parametrize('restriction', ['read_denied', 'private', 'guest'])
async def test_rejected_list_does_not_expose_a_remaining_choice(hass, hass_admin_user, hass_read_only_user, assist,
                                                               monkeypatch, restriction):
    turn, rounds, calls, _, expose, rt = assist
    rt.options['specific_clarification'] = True
    heating(hass, expose, calls)
    context = Context(user_id=hass_read_only_user.id if restriction == 'read_denied' else hass_admin_user.id)
    if restriction == 'read_denied':
        permissions = hass_read_only_user.permissions
        original = permissions.check_entity
        monkeypatch.setattr(permissions, 'check_entity',
                            lambda eid, policy: False if eid == OTHER and policy == POLICY_READ else original(eid, policy))
    else:
        async_expose_entity(hass, 'conversation', OTHER, False)
        if restriction == 'private':
            monkeypatch.setattr(rt.profiles, 'for_device', lambda _: {'private': True})
        else:
            rt.speech.guest_mode = True
    # A low setpoint change would not independently require confirmation.
    speech, listen, _ = await turn('Set the heating to 20', [choices(HEATER, OTHER)],
                                   [power(HEATER, 'set_temperature', temperature=20)], 'Done.', context=context)
    assert speech == QUESTION and not listen and not calls
    assert rounds.await_count == 3


async def test_new_clarification_cannot_replace_rejected_choices(hass, hass_admin_user, assist):
    turn, rounds, calls, _, expose, rt = assist
    rt.options['specific_clarification'] = True
    heating(hass, expose, calls)
    context = Context(user_id=hass_admin_user.id)
    speech, listen, cid = await turn('Set the heating to 21', [choices(HEATER, 'climate.missing')],
                                     [choices(HEATER, OTHER)], [power(HEATER, 'set_temperature', temperature=21)],
                                     'Done.', context=context)
    assert speech == QUESTION and not listen and not calls
    results = [row.tool_result for row in hass.data[DATA_CHAT_LOGS][cid].content if isinstance(row, ToolResultContent)]
    assert 'device choices were not resolved' in str(results[-2])
    assert 'Wait for the user' in str(results[-1])


async def test_valid_device_and_temperature_choices_remain_separate_from_confirmation(hass, hass_admin_user, assist):
    turn, rounds, calls, _, expose, rt = assist
    rt.options['specific_clarification'] = True
    heating(hass, expose, calls)
    context = Context(user_id=hass_admin_user.id)
    speech, listen, cid = await turn('Set the heating', [choices(HEATER, OTHER)], 'Which one?', context=context)
    assert NAME in speech and OTHER_NAME in speech and listen and not calls
    speech, listen, _ = await turn('first', [llm.ToolInput('sentient_clarify', {'kind': 'temperature'})],
                                   'What temperature?', context=context, cid=cid)
    assert speech == 'What temperature would you like?' and listen and not calls
    speech, listen, _ = await turn('23 degrees', [power(HEATER, 'set_temperature', temperature=23)],
                                   'Done.', context=context, cid=cid)
    assert speech.startswith('Shall I') and listen and not calls
    speech, listen, _ = await turn('yes', context=context, cid=cid)
    assert len(calls) == 1 and calls[0].data['entity_id'] == HEATER and not listen


async def test_foreign_user_cannot_answer_rejected_question(hass, hass_admin_user, hass_read_only_user, assist):
    turn, rounds, calls, _, expose, rt = assist
    rt.options['specific_clarification'] = True
    heating(hass, expose, calls)
    speech, listen, cid = await turn('Set the heating to 21', [choices(HEATER, 'climate.missing')], 'Done.',
                                     context=Context(user_id=hass_admin_user.id))
    assert speech == QUESTION and not listen
    reply, listening, _ = await turn('yes', cid=cid, context=Context(user_id=hass_read_only_user.id))
    assert 'no prepared action' in reply.lower() and not listening and not calls
    rounds.assert_not_awaited()
    session, = [s for key, s in rt.sessions.items.items() if key[0] == cid]
    assert session.owner[2] == hass_admin_user.id and not session.pending
    assert session.clarification['kind'] == 'unresolved_device'
