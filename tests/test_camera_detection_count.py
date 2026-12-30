"""Metadata counts at the actual Assist entry, without a model or an image query."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.camera_detection_count import requested
from custom_components.sentient.frigate_source import camera_source, origin
from custom_components.sentient.security_voice import HISTORY_UNVERIFIED
from tests.test_guarded_command_reply import assist  # noqa: F401

CAMERA = 'camera.front_door_doorbell'
QUESTION = 'How many person detections did the front door doorbell record in the last two hours?'
URL = 'http://frigate:5000/api/events'


@pytest.fixture
async def house(hass, assist, hass_admin_user):
    turn, provider, actions, _, expose, rt = assist
    rt.options['instant_answers'] = True
    rt.security_events.options['security_event_evidence'] = True
    config = MockConfigEntry(domain='frigate', data={'url': 'http://frigate:5000'})
    config.add_to_hass(hass)
    reg = entity_registry.async_get(hass)
    entry = reg.async_get_or_create('camera', 'frigate', f'{config.entry_id}:camera:doorbell',
                                    config_entry=config, suggested_object_id='front_door_doorbell')
    assert entry.entity_id == CAMERA
    expose(CAMERA, 'Front Door Doorbell')
    return SimpleNamespace(turn=turn, provider=provider, actions=actions, rt=rt, config=config, entry=entry,
                           context=Context(user_id=hass_admin_user.id))


def event(event_id, seconds=30, **extra):
    return {'id': event_id, 'camera': 'doorbell', 'label': 'person',
            'start_time': dt_util.utcnow().timestamp() - seconds, 'end_time': None, **extra}


async def ask(house, question=QUESTION, **kw):
    reply, _, _ = await house.turn(question, context=kw.pop('context', house.context), **kw)
    house.provider.assert_not_awaited()
    assert not house.actions
    return reply


@pytest.mark.parametrize('question', [
    'How many different people did the front door doorbell record in the last two hours?',
    'How many person detections did the front door doorbell and gate record in the last two hours?',
    'Do not tell me how many person detections did the front door doorbell record in the last two hours?',
    'How many person detections did the front door doorbell record in the last two hours and show them?',
    'How many person detections did the front door doorbell record in the last few hours?',
    'How many person detections did the front door doorbell record in the last 999 hours?',
])
def test_parser_is_exact_not_unique_people_or_mixed_requests(question):
    assert requested(question) is None


async def test_exact_count_deduplicates_ids_and_excludes_same_source_corrections(hass, house, aioclient_mock):
    first, second = event('first'), event('second', 40)
    rejected, corrected = event('rejected', false_positive=True), event('corrected', 35)
    house.rt.security_events.items['corrected'] = {
        'id': 'corrected', 'camera': CAMERA.removeprefix('camera.'), 'label': 'person',
        'start': corrected['start_time'], 'end': None, 'zones': [],
        'origin': origin(camera_source(hass, CAMERA)), 'feedback': {'value': 'cat'},
    }
    # A retained positive event isn't a complete count. Always check the bounded Frigate feed.
    house.rt.security_events.items['first'] = {
        'id': 'first', 'camera': CAMERA.removeprefix('camera.'), 'label': 'person',
        'start': first['start_time'], 'end': None, 'zones': [], 'origin': origin(camera_source(hass, CAMERA)),
    }
    aioclient_mock.get(URL, json=[first, dict(first), second, rejected, corrected])
    reply = await ask(house)
    assert 'returned 2 person detections for Front Door Doorbell in the last 2 hours' in reply
    assert 'not a count of different people' in reply
    reads = aioclient_mock.mock_calls
    assert len(reads) == 1
    query = reads[0][1].query
    assert query['cameras'] == 'doorbell' and query['labels'] == 'person' and query['include_thumbnails'] == '0'
    assert int(query['before']) - int(query['after']) in (7201, 7202)


@pytest.mark.parametrize(('data', 'fragment'), [
    ('empty', 'returned 0 person detections'),
    ('capped', 'returned at least 100 person detections'),
    ('filtered', HISTORY_UNVERIFIED),
    ('wrong_camera', HISTORY_UNVERIFIED),
    ('bad_id', HISTORY_UNVERIFIED),
    ('conflicting_id', HISTORY_UNVERIFIED),
])
async def test_bounded_results_do_not_claim_exact_count_when_unverified(house, aioclient_mock, data, fragment):
    payload = {
        'empty': [], 'capped': [event(f'event-{n}') for n in range(100)],
        'filtered': [event('false', false_positive=True)], 'wrong_camera': [event('x', camera='gate')],
        'bad_id': [event('../x')], 'conflicting_id': [event('same', 30), event('same', 45)],
    }[data]
    aioclient_mock.get(URL, json=payload)
    reply = await ask(house)
    assert fragment in reply
    if data == 'capped':
        assert "couldn't verify the full count" in reply
    assert len(aioclient_mock.mock_calls) == 1


@pytest.mark.parametrize('case', ['guest', 'private_camera', 'unexposed', 'ambiguous', 'unsigned', 'ignored'])
async def test_inaccessible_camera_is_not_queried(hass, house, aioclient_mock, case):
    if case == 'guest':
        house.rt.speech.guest_mode = True
    elif case == 'private_camera':
        area = area_registry.async_get(hass).async_create('Private room')
        entity_registry.async_get(hass).async_update_entity(CAMERA, area_id=area.id)
        house.rt.profiles.for_area = lambda area_id: {'private': True} if area_id == area.id else None
    elif case == 'unexposed':
        async_expose_entity(hass, 'conversation', CAMERA, False)
    elif case == 'ambiguous':
        hass.states.async_set('camera.other', 'idle', {'friendly_name': 'Front Door Doorbell'})
    elif case == 'unsigned':
        house.context = Context()
    elif case == 'ignored':
        house.rt.security_events.options['ignore_cameras'] = [CAMERA]
    assert await ask(house) == HISTORY_UNVERIFIED
    assert not aioclient_mock.mock_calls


@pytest.mark.parametrize('change', ['source', 'exposure'])
async def test_in_flight_revocation_prevents_a_count(hass, house, change):
    async def received():
        if change == 'source':
            hass.config_entries.async_update_entry(house.config, data={'url': 'http://replacement.invalid'})
        else:
            async_expose_entity(hass, 'conversation', CAMERA, False)
        return [event('person')]

    response = SimpleNamespace(status=200, json=AsyncMock(side_effect=received))
    transport = AsyncMock()
    transport.__aenter__.return_value = response
    client = SimpleNamespace(get=Mock(return_value=transport))
    with patch('custom_components.sentient.security_events.async_get_clientsession', return_value=client):
        assert await ask(house) == HISTORY_UNVERIFIED
    client.get.assert_called_once()


async def test_duplicate_rejection_and_hidden_zone_are_not_counted(house, aioclient_mock):
    same = event('duplicate')
    visible = event('visible')
    hidden = event('hidden', entered_zones=['private_zone'])
    aioclient_mock.get(URL, json=[same, {**same, 'false_positive': True}, visible, hidden])
    with patch.object(house.rt.security_events, 'hidden_zones', return_value={'private_zone'}):
        reply = await ask(house)
    assert 'returned at least 1 person detection' in reply
    assert "couldn't verify the full count" in reply


def test_provider_history_guard_cannot_substitute_sighting_for_count():
    from custom_components.sentient.security_voice import checked_history_reply, HISTORY_UNVERIFIED

    query = "How many person detections did the front door doorbell record in the last two hours?"
    assert checked_history_reply("The camera saw someone.", [], asked=query) == HISTORY_UNVERIFIED
    assert checked_history_reply("Twenty people.", [], asked=query) == HISTORY_UNVERIFIED
