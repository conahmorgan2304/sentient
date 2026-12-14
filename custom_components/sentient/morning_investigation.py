"""Bounded local evidence for the next three full heating mornings."""
from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta
import hashlib

from homeassistant.core import Context
from homeassistant.util import dt as dt_util

from . import room_heating_history as history
from .const import CONF_ROOM_HEATING_HISTORY
from .request_evidence import privacy_stamp
from .voice_locale import clean

MORNINGS = 3
MAX_NAME = 64
MAX_SUMMARY = 8000


def room_for(hass, rt, name, readable):
    if not rt.options.get(CONF_ROOM_HEATING_HISTORY) or rt.speech.guest_mode:
        return None
    return history._room(hass, rt, name, readable)


def fingerprint(room):
    return hashlib.sha256(repr(room).encode()).hexdigest()


def windows(now):
    local = dt_util.as_local(now)
    return tuple(
        tuple(dt_util.as_utc(datetime.combine(local.date() + timedelta(days=index), edge, local.tzinfo))
              for edge in (time.min, time(12)))
        for index in range(1, MORNINGS + 1)
    )


async def collect(hass, rt, owner, name, binding, periods, current):
    context = Context(user_id=owner)
    options, stamp = rt.options, privacy_stamp(rt)

    async def resolve():
        user = await hass.auth.async_get_user(owner)
        if not (user and user.is_active and user.is_admin and not user.system_generated):
            return None
        readable = await history._entity_read_permission(hass, context)
        if not current() or rt.options is not options or privacy_stamp(rt) != stamp:
            return None
        room = room_for(hass, rt, name, readable)
        return room if room is not None and fingerprint(room) == binding else None

    room = await resolve()
    if room is None:
        return None
    result = []
    observed = False
    for start, end in periods:
        sources = (room.thermostat, room.temperature) if room.temperature else (room.thermostat,)
        reads = await asyncio.gather(*(history._read(hass, source, start, end) for source in sources))
        if await resolve() != room:
            return None
        reads = [history._recheck(hass, source.entity, read) for source, read in zip(sources, reads)]
        observed |= any(history._usable(row) for read in reads for row in read.rows)
        summary = [f"{dt_util.as_local(start):%d %B}:",
                   history._thermostat(reads[0], start, end)]
        if room.temperature:
            summary.append(history._temperatures(reads[1], start, end, history.display_unit(hass, options)))
        else:
            summary.append("No configured, authorised room temperature sensor.")
        result.append(" ".join(summary))
    if not observed:
        return None
    return "\n".join([*result, history.LIMITATION])[:MAX_SUMMARY]


def name_for(value):
    return clean(value).removeprefix("the ") if isinstance(value, str) and 0 < len(value) <= MAX_NAME else ""
