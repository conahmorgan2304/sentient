"""Describe reported state and its age without equating silence with a stale sensor."""
import re
from datetime import timedelta

from homeassistant.util import dt as dt_util
from homeassistant.core import callback


_PROTECTED_DOMAINS = {"calendar", "camera", "device_tracker", "image", "input_text", "notify", "person", "text", "todo"}
_SENSITIVE_READING = re.compile(r"\b(?:passwords?|passcodes?|tokens?|secrets?|api keys?|access codes?)\b", re.I)


def sensitive_reading(text: str) -> bool:
    return bool(_SENSITIVE_READING.search(text))


def visible_for_monitoring(state, exposed, *, private=False):
    """Allow ordinary readings beyond control exposure while protecting private sources."""
    label = state.entity_id.replace("_", " ") + " " + state.name
    return (not sensitive_reading(label)
            and (exposed or (not private and state.domain not in _PROTECTED_DOMAINS)))


def public_house_reading(hass, rt, state):
    """Target-side confidentiality applies even to exposed or selected entities."""
    if state is None:
        return False
    from homeassistant.helpers import entity_registry, device_registry
    from .entity_names import text_aliases
    from .room_heating_history import _private_area
    from .presence import area_of
    from .voice_locale import clean

    entry = entity_registry.async_get(hass).async_get(state.entity_id)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    area = area_of(hass, state.entity_id)
    labels = (state.entity_id, state.name, getattr(entry, "name", None), getattr(entry, "original_name", None),
              getattr(device, "name", None), getattr(device, "name_by_user", None),
              *(text_aliases(hass, entry) if entry is not None else ()))
    return (not (entry is not None and (entry.hidden_by or entry.disabled_by))
            and not (area is not None and _private_area(rt, area))
            and not (device is not None and device.area_id is not None and _private_area(rt, device.area_id))
            and not any(sensitive_reading(clean(label)) for label in labels if isinstance(label, str))
            and visible_for_monitoring(state, True))


CURRENT_REPORT_MAX_AGE = timedelta(minutes=30)
EVENT_CONTACT_CLASSES = frozenset({"door", "garage_door", "window", "opening"})


def current_report(state, now, *, max_age=CURRENT_REPORT_MAX_AGE) -> bool:
    """A usable current HA report, not independently verified physical state.

    An online event-driven contact/light need not report again while its
    state is unchanged. This never reads Recorder, reconstructs an offline
    reading, or establishes continuous coverage for a historical forecast.
    Other readings retain the existing freshness limit.
    """
    if (state is None or state.state in ("unknown", "unavailable")
            or any(state.attributes.get(key) for key in ("restored", "assumed_state"))):
        return False
    age = now - state.last_reported
    if age < timedelta(0):
        return False
    if (state.state in ("on", "off") and (state.domain == "light"
            or state.domain == "binary_sensor" and state.attributes.get("device_class") in EVENT_CONTACT_CLASSES)):
        return True
    return age <= max_age


def describe_state(hass, entity_id):
    state = hass.states.get(entity_id)
    if state is None:
        return {'entity_id': entity_id, 'status': 'unknown', 'reason': 'entity missing'}
    observed = getattr(state, 'last_reported', state.last_updated)
    age = max(0, int((dt_util.utcnow() - observed).total_seconds()))
    unavailable = state.state in ('unknown', 'unavailable')
    return {'entity_id': entity_id, 'name': state.name, 'state': state.state,
            'last_known': hass.data.get('sentient_last_evidence', {}).get(entity_id) if unavailable else None,
            'status': 'unknown' if unavailable else 'observed',
            'reported_at': observed.isoformat(), 'report_age_seconds': age,
            'changed_at': state.last_changed.isoformat(),
            'note': 'Unavailable readings cannot establish the current state.' if unavailable else
                    'This is the last reported state, not an independent physical verification. Age alone does not prove staleness.'}


# readings that normally report often: one not heard from in hours is probably stuck, not steady
REPORTS_OFTEN = {"temperature", "humidity", "illuminance", "pressure", "atmospheric_pressure", "carbon_dioxide",
                 "pm25", "pm10", "power", "voltage", "current"}
STALE_AFTER_HOURS = 6


def stale_readings(hass, allowed=None, hours=STALE_AFTER_HOURS):
    """Measurement sensors not heard from for *hours* — [(name, hours since)] oldest first.

    Uses last_reported (any report, changed or not), so a steady reading that keeps reporting isn't stale."""
    now = dt_util.utcnow()
    out = []
    for state in hass.states.async_all("sensor"):
        if state.attributes.get("device_class") not in REPORTS_OFTEN or state.state in ("unknown", "unavailable"):
            continue
        observed = getattr(state, "last_reported", state.last_updated)
        age = (now - observed).total_seconds() / 3600
        if age >= hours and (allowed is None or allowed(state.entity_id)):
            out.append((state.name, int(age)))
    return sorted(out, key=lambda r: -r[1])


class Evidence:
    """Remember the last usable security reading across temporary outages and restarts."""
    def __init__(self, hass, entry_id, options):
        from homeassistant.helpers.storage import Store
        self.hass, self.options = hass, options
        self._store = Store(hass, 1, f'sentient.{entry_id}.evidence')
        self.last = {}
        self._unsub = None

    async def async_start(self):
        self.last = (await self._store.async_load() or {}).get('last', {})
        self.hass.data['sentient_last_evidence'] = self.last
        for state in self.hass.states.async_all():
            self._remember(state)
        self._store.async_delay_save(lambda: {'last': self.last}, 10)
        self._unsub = self.hass.bus.async_listen('state_changed', self._changed)

    def async_stop(self):
        if self._unsub:
            self._unsub()
        if self.hass.data.get('sentient_last_evidence') is self.last:
            self.hass.data.pop('sentient_last_evidence', None)

    def _remember(self, state):
        if state is None or state.domain not in ('binary_sensor', 'cover', 'lock', 'alarm_control_panel') or state.state in ('unknown', 'unavailable'):
            return False
        if state.domain == 'binary_sensor' and state.attributes.get('device_class') not in ('door', 'window', 'garage_door', 'opening'):
            return False
        self.last[state.entity_id] = {'state': state.state, 'reported_at': getattr(state, 'last_reported', state.last_updated).isoformat()}
        while len(self.last) > 1000:
            self.last.pop(next(iter(self.last)))
        return True

    @callback
    def _changed(self, event):
        if self._remember(event.data.get('new_state')):
            self._store.async_delay_save(lambda: {'last': self.last}, 10)
