"""Exact counts of Frigate person *event records*, never distinct people or visits."""
from __future__ import annotations

import re

from homeassistant.helpers import device_registry, entity_registry
from homeassistant.util import dt as dt_util

from .presence import area_of
from .room_heating_history import _private_area
from .security_voice import (
    HISTORY_UNVERIFIED, SPOT_HISTORY_UNVERIFIED, _HOUR_WORDS, _camera_matches,
    _camera_display_name, _camera_readable, _history_camera_source, _history_receipt,
    _runtime, named_history_spots, stated_history_hours,
)

_PERIOD = rf" in the (?:last|past) (?:(?:\d{{1,3}}|{'|'.join(_HOUR_WORDS)}) hours?|hour)[?.!]*"
_TARGET = r"(?:the )?([\w .'-]{1,96}?)"
_PATTERNS = (
    re.compile(r"how many person detection(?:s)? did " + _TARGET + r" record" + _PERIOD, re.I),
    re.compile(r"how many person detection(?:s)? (?:were|have been) recorded on " + _TARGET + _PERIOD, re.I),
)
_UNSAFE = re.compile(r"\b(?:and|or|then|not|never|without|except|yesterday|today|before|after|"
                     r"excluding|including|only|while|if|when|where|who|which)\b", re.I)


def requested(text):
    question = " ".join(text.split())
    for pattern in _PATTERNS:
        if (match := pattern.fullmatch(question)) is not None:
            target, hours = match[1].strip(), stated_history_hours(question)
            if hours and 1 <= hours <= 168 and not _UNSAFE.search(target):
                return target, hours
    return None


def _private_camera(hass, rt, camera):
    entry = entity_registry.async_get(hass).async_get(camera)
    device = device_registry.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    return bool((entry and (entry.hidden_by or entry.disabled_by)) or _private_area(rt, area_of(hass, camera))
                or (device and _private_area(rt, device.area_id)))


async def reply(hass, rt, incoming, current):
    from .door_history import history_origin
    from .voice_id import private_history

    target, hours = requested(incoming.text)
    events, context = rt.security_events, incoming.context
    stamp = events.stamp()

    def allowed_origin():
        return (_runtime(hass) is rt and current() and events.stamp() == stamp and events.tracking
                and history_origin(rt.options, context, incoming.device_id, incoming.satellite_id, hass=hass)
                and not private_history(rt, incoming.device_id, satellite_id=incoming.satellite_id))

    if not allowed_origin():
        return HISTORY_UNVERIFIED
    camera_ids = _camera_matches(hass, target, exact_only=True)
    if len(camera_ids) != 1:
        return HISTORY_UNVERIFIED
    camera = camera_ids[0]
    # Named spot/camera collisions must not broaden the request to the full view.
    if named_history_spots(hass, rt.spots, incoming.text):
        from .spots import _key

        target_key = _key(target)
        if any(target_key in rt.spots._names(key, spot) for key, spot in rt.spots.spots.items()):
            return SPOT_HISTORY_UNVERIFIED

    def authorised():
        return (allowed_origin() and _camera_matches(hass, target, exact_only=True) == [camera]
                and not _private_camera(hass, rt, camera)
                and _history_camera_source(hass, events, camera, camera))

    if not authorised() or not await _camera_readable(hass, context, camera) or not authorised():
        return HISTORY_UNVERIFIED
    before = dt_util.utcnow().timestamp()
    result = await events.async_activity_count(camera, before - hours * 3600, "person", before=before)
    if not authorised() or not await _camera_readable(hass, context, camera) or not authorised() or result is None:
        return HISTORY_UNVERIFIED
    count, complete = result
    state = hass.states.get(camera)
    if state is None or type(count) is not int or count < 0 or type(complete) is not bool or (not count and not complete):
        return HISTORY_UNVERIFIED
    name = _camera_display_name(state, camera)
    period = "in the last hour" if hours == 1 else f"in the last {hours} hours"
    if complete:
        sentence = f"Frigate returned {count} person detection{'s' if count != 1 else ''} for {name} {period}."
    else:
        sentence = (f"Frigate returned at least {count} person detection{'s' if count != 1 else ''} for {name} {period}. "
                    "I couldn't verify the full count.")
    sentence += " That's detection records, not a count of different people."
    _history_receipt(rt, incoming, sentence, (camera,))
    return sentence
