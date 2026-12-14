"""Find already watched clips by camera and day, without loading any media."""
from __future__ import annotations

from datetime import timedelta
import re

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_CLIP_DAYS, CONF_IGNORE_CAMERAS, CONF_PAGE_ADMIN_ONLY, CONF_REWIND_VOICE
from .entity_names import text_aliases
from .llm_api import _exposed
from .numeric import finite_float
from .request_evidence import privacy_stamp
from .voice_id import private_history
from .voice_locale import clean

_REQUEST = re.compile(r"find (?:the |a )?recorded clip from (?:the )?(.{2,65}) (today|yesterday)")
_UNAVAILABLE = "I couldn't check the retained clips for this request."
_NO_RECORD = "I found no matching retained clip record for that camera and day."


def requested(text):
    return _REQUEST.fullmatch(clean(text))


def named_frigate_camera(hass, name):
    registry = er.async_get(hass)
    cameras = []
    for state in hass.states.async_all("camera"):
        entry = registry.async_get(state.entity_id)
        if entry and entry.disabled_by:
            continue
        labels = (state.name, state.entity_id, *text_aliases(hass, entry))
        if any(name == clean(label).removeprefix("the ") for label in labels):
            cameras.append((state, entry))
    if len(cameras) != 1:
        return None
    state, entry = cameras[0]
    # The retained record only identifies a Frigate camera by name. A second
    # Frigate instance can reuse that name, so there must be a single source.
    sources = hass.config_entries.async_entries("frigate")
    if len(sources) == 1 and entry and entry.platform == "frigate" and entry.config_entry_id == sources[0].entry_id:
        return state
    return None


async def lookup(hass, rt, incoming, match):
    options, stamp = rt.options, privacy_stamp(rt)
    cw = rt.clipwatch
    user_id = incoming.context.user_id
    if not user_id or private_history(rt, incoming.device_id) or not cw.enabled or cw._stopped:
        return _UNAVAILABLE
    user = await hass.auth.async_get_user(user_id)
    if (not user or not user.is_active or user.system_generated
            or options.get(CONF_PAGE_ADMIN_ONLY) and not user.is_admin
            or options is not rt.options or not options.get(CONF_REWIND_VOICE)
            or privacy_stamp(rt) != stamp or private_history(rt, incoming.device_id)
            or rt.clipwatch is not cw or not cw.enabled or cw._stopped):
        return _UNAVAILABLE

    name, day = match.groups()
    camera = named_frigate_camera(hass, name)
    if (camera is None or camera.entity_id in (options.get(CONF_IGNORE_CAMERAS) or ())
            or not _exposed(hass, camera.entity_id)
            or not user.permissions.check_entity(camera.entity_id, POLICY_READ)):
        return "Choose one exact, exposed Frigate camera you have permission to read."
    slug = camera.entity_id.removeprefix("camera.")
    if slug not in cw.cameras():
        return _UNAVAILABLE

    now = dt_util.utcnow()
    wanted_day = dt_util.as_local(now).date() - timedelta(days=day == "yesterday")
    retention = timedelta(days=min(3, finite_float(options.get(CONF_CLIP_DAYS)) or 7))
    matches = {}
    for row in cw.items:
        if row.get("camera") != slug or row.get("event_bound") is not True:
            continue
        event, when = row.get("event"), dt_util.parse_datetime(str(row.get("time") or ""))
        if not isinstance(event, str) or not event or when is None or when.tzinfo is None:
            continue
        local = dt_util.as_local(when)
        if timedelta(0) <= now - when <= retention and local.date() == wanted_day:
            matches[event] = local
    if not matches:
        return _NO_RECORD
    if len(matches) != 1:
        return "I found more than one retained clip record for that camera and day. Choose a clip in Frigate Review."
    when = next(iter(matches.values()))
    return (f"I found a clip record for {camera.name} {day} at {when:%H:%M}. "
            "Look for that time in Frigate Review or in Clips Watched on Sentient's Security tab.")
