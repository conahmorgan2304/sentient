"""Synthetic late/changed review receipts cannot masquerade as recent observations."""
from datetime import timedelta

from homeassistant.util import dt as dt_util

from custom_components.sentient.frigate_source import camera_source, origin
from tests.test_clipwatch import URL, WATCH, _setup, _ai


async def test_late_summary_does_not_replace_newest_clip(hass, aioclient_mock, tmp_path):
    aioclient_mock.get(f'{URL}/api/config', json={'cameras': {}})
    hass.states.async_set('camera.gate', 'idle', {'friendly_name': 'Gate'})
    entry = await _setup(hass, tmp_path, **WATCH, event_clips=True)
    rt = entry.runtime_data
    source = origin(camera_source(hass, 'camera.gate'))
    now = dt_util.utcnow()
    def row(minutes, name):
        return {'camera': 'gate', 'time': (now - timedelta(minutes=minutes)).isoformat(),
                'origin': source, 'summary': name, 'event_bound': False}
    # Frigate's earlier event receives its description later than the newer one.
    rt.clipwatch.items = [row(30, 'Earlier delivery.'), row(5, 'Latest visitor.'), row(-2, 'Future record.')]
    ai = _ai(hass, 'No additional vision should be requested')
    out = await rt.clips.async_what_happened('camera.gate', force=True)
    assert [r['what'] for r in out['already_watched']] == ['Latest visitor.', 'Earlier delivery.']
    assert not ai


async def test_saved_review_cannot_bind_to_another_event_or_hidden_zone(hass, aioclient_mock, tmp_path):
    aioclient_mock.get(f'{URL}/api/config', json={'cameras': {}})
    hass.states.async_set('camera.gate', 'idle', {'friendly_name': 'Gate'})
    entry = await _setup(hass, tmp_path, **WATCH, event_clips=True, security_event_evidence=True)
    rt = entry.runtime_data
    source = origin(camera_source(hass, 'camera.gate'))
    now = dt_util.utcnow()
    def row(minute, event, text):
        return {'camera': 'gate', 'time': (now - timedelta(minutes=minute)).isoformat(),
                'origin': source, 'summary': text, 'event_bound': True, 'event': event, 'whose': 'Alex'}
    def event(minute, event_id, zone):
        start = (now - timedelta(minutes=minute)).timestamp()
        return {'camera': 'gate', 'id': event_id, 'origin': source, 'start': start, 'end': start + 30,
                'zones': [zone], 'label': 'person', 'has_clip': True}
    rt.clipwatch.items = [row(30, 'reused', 'Old summary.'), row(10, 'hidden', 'Private spot.'),
                          row(5, 'valid', 'Visible visitor.')]
    rt.security_events.items = {'reused': event(1, 'reused', 'Visible'), 'hidden': event(10, 'hidden', 'Hidden'),
                                'valid': event(5, 'valid', 'Visible')}
    ai = _ai(hass, 'No additional vision should be requested')
    first = await rt.clips.async_what_happened('camera.gate', force=True)
    old = next(item for item in first['already_watched'] if item['what'] == 'Old summary.')
    assert old['event_id'] is None and 'probably' not in old
    rt.security_events.options = {**rt.security_events.options, 'security_event_hidden_zones': ['gate/Hidden']}
    out = await rt.clips.async_what_happened('camera.gate', force=True)
    assert [item['what'] for item in out['already_watched']] == ['Visible visitor.']
    assert out['already_watched'][0]['event_id'] == 'valid'
    rt.security_events.options['security_event_hidden_zones'].append('gate/Visible')
    unavailable = await rt.clips.async_what_happened('camera.gate', force=True)
    assert 'error' in unavailable and 'already_watched' not in unavailable
    assert not ai
