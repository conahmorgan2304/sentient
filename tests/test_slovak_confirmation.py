"""#632: a Slovak guarded action is asked, answered and reported in Slovak, and only exact answers count."""
from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components import conversation
from homeassistant.core import Context

from custom_components.sentient.sessions import current_session
from custom_components.sentient.voice_locale import answer, ending

from .test_voice_sessions_control import agent, request, response

SWITCH = 'switch.test'
NAME = 'Sentient skúšobný spínač'
QUESTION = f'Mám zapnúť {NAME}?'


@pytest.mark.parametrize(('said', 'want'), [
    ('Áno.', 'yes'), ('ano', 'yes'), ('Áno, prosím', 'yes'), ('potvrdzujem', 'yes'),
    ('Nie.', 'no'), ('nie, ďakujem', 'no'), ('zruš to', 'no'), ('nepotvrdzujem', 'no'),
    ('áno, ale zajtra', None), ('asi áno', None), ('nie je', None), ('yes', None), ('', None),
])
def test_only_exact_slovak_answers(said, want):
    assert answer(said, 'sk-SK') == want


def test_endings_are_whole_replies():
    assert ending('To je všetko.', 'sk') and not ending('to je všetko zapnuté', 'sk')


def said(text, **kw):
    return replace(request(text, **kw), language='sk')


def speech(result):
    return result.response.speech['plain']['speech']


@pytest.fixture
def house(hass):
    obj, rt = agent(hass, {'guarded_control': True, 'voice_agent': 'conversation.ai', 'speak_house_language': True,
                           'ask_first_label': ''})
    hass.states.async_set(SWITCH, 'off', {'friendly_name': NAME})
    calls = []

    async def turn_on(call):
        calls.append(call)
        hass.states.async_set(SWITCH, 'on', {'friendly_name': NAME})

    hass.services.async_register('switch', 'turn_on', turn_on)

    async def main(_agent, _user_input):
        await rt.control.propose(current_session.get(), [{'entity_id': SWITCH, 'action': 'turn_on'}], Context())
        return response('Done!')  # the model's claim must be overridden

    with (patch.object(obj, '_guarded_configuration', return_value=True),
          patch.object(obj, '_converse', side_effect=main) as model,
          patch.object(rt.control, 'needs_confirmation', return_value=True),
          patch('custom_components.sentient.control.async_should_expose', return_value=True)):
        yield obj, calls, model


async def test_question_and_receipt_are_slovak(house):
    obj, calls, model = house
    result = await obj.async_process(said('Zapni Sentient skúšobný spínač.'))
    assert speech(result) == QUESTION and result.continue_conversation and not calls
    result = await obj.async_process(said('Áno.'))
    assert len(calls) == 1 and model.await_count == 1
    assert speech(result).startswith(f'{NAME}: zariadenie hlási požadovaný stav.')


async def test_no_cancels_in_slovak(house):
    obj, calls, _ = house
    await obj.async_process(said('Zapni spínač.'))
    result = await obj.async_process(said('Nie.'))
    assert not calls and speech(result).startswith('Zrušené. Nič sa nevykonalo.')


async def test_late_yes_does_nothing(house, freezer):
    obj, calls, _ = house
    await obj.async_process(said('Zapni spínač.'))
    freezer.tick(timedelta(seconds=61))
    await obj.async_process(said('Áno.'))
    assert not calls


async def test_yes_from_another_speaker_does_nothing(house):
    obj, calls, _ = house
    await obj.async_process(said('Zapni spínač.'))
    await obj.async_process(said('Áno.', cid='two', device='bedroom'))
    assert not calls
