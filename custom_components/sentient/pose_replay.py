"""Read-only pose evidence for a retained recording: an overlay somebody asked for, or an automatic body check."""
from __future__ import annotations

import asyncio
import json
import time
from uuid import uuid4

from aiohttp import ClientError
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from . import pose_protocol as protocol, visual_search
from .cameras import is_duplicate_view
from .camsecurity import FRIGATE_ZONES
from .const import CONF_BODY_CAMERAS, CONF_HIDE_SUBSTREAMS, CONF_POSE_HIDDEN_ZONES
from .frigate_health import CONF_FRIGATE_HEALTH
from .incidents import configured_cameras
from .security_events import normal_event, safe_id

DISPLAY_SECONDS = 120
MAX_VIEWERS = 4


def enabled(rt):
    return rt.options.get(protocol.ENABLED) is True


def binding(hass, rt, user, entity):
    """A full frame can include a hidden zone even when the event never entered it. No user means Sentient's own check."""
    accepted = rt.options.get(CONF_POSE_HIDDEN_ZONES) or ()
    checked = (rt.options.get(CONF_BODY_CAMERAS) or ()) if user is None else ()
    # a camera named for the overlay or the checks needn't be a security camera too
    if (not enabled(rt) or rt.speech.guest_mode or (user is not None and not (user.is_admin and user.is_active))
            or len(hass.config_entries.async_entries("frigate")) != 1
            or (entity not in accepted and entity not in checked and entity not in configured_cameras(hass, rt.options))
            or (rt.options.get(CONF_HIDE_SUBSTREAMS, True) and is_duplicate_view(hass, entity))
            or not (source := visual_search._camera(hass, rt, user, entity))):
        return None
    url, upstream, entry_id = source
    registered = entity_registry.async_get(hass).async_get(entity)
    if entity in accepted:
        return url, upstream, entry_id, registered.id  # an administrator accepted the whole picture for this camera
    local = entity.removeprefix("camera.").casefold()
    names = {local, upstream.casefold()}
    zones = hass.data.get(FRIGATE_ZONES, {}).get(entry_id, {})
    private = {
        (camera.casefold(), zone.casefold())
        for value in rt.options.get("security_event_hidden_zones") or ()
        if isinstance(value, str) and "/" in value
        for camera, zone in [value.split("/", 1)]
    }
    if private and entry_id not in hass.data.get(FRIGATE_ZONES, {}):
        return None  # without the zone ownership map, cannot rule out a private zone
    if any(camera in names or any(zone == key.casefold() and upstream in cameras for key, cameras in zones.items())
           for camera, zone in private):
        return None
    return url, upstream, entry_id, registered.id


def cameras(hass, rt, user, rows):
    return [row["id"] for row in rows if binding(hass, rt, user, row["id"])]


def _settings(options, *, supervised=False):
    address = options.get(protocol.ORIGIN)
    origin = protocol.local_origin(address) or (supervised and protocol.supervisor_origin(address, "pose"))
    token = options.get(protocol.TOKEN)
    if not origin or not protocol.valid_token(token):
        return None
    try:
        fps = protocol.number(options.get(protocol.FPS, 1), 1, protocol.MAX_FPS)
        guard = {
            "min_process": protocol.number(options.get(protocol.MIN_PROCESS, 4), 4, 30),
            "max_skip": protocol.number(options.get(protocol.MAX_SKIP, 0.2), 0, 0.2),
            "max_load": protocol.number(options.get(protocol.MAX_LOAD, 65), 20, 80),
        }
    except ValueError:
        return None
    if fps > 1:
        fast = protocol.FAST_GUARD
        guard = {"min_process": max(guard["min_process"], fast["min_process"]), "max_skip": min(guard["max_skip"], fast["max_skip"]),
                 "max_load": min(guard["max_load"], fast["max_load"])}
    return (origin, token, int(fps), guard) if fps == int(fps) else None


async def _request(hass, origin, token, job):
    # Resolve Supervisor aliases to one allowed IP before sending the token.
    if protocol.supervisor_origin(origin, "pose"):
        origin = await protocol.resolve_supervisor_app(origin, "pose")
    async with async_get_clientsession(hass).post(
        origin + "/v1/pose", json=job, headers={"Authorization": f"Bearer {token}"},
        allow_redirects=False, auto_decompress=False,
    ) as response:
        if response.status != 200 or (response.content_length or 0) > protocol.MAX_RESULT_BYTES:
            return None
        body = bytearray()
        async for chunk in response.content.iter_chunked(16384):
            body.extend(chunk)
            if len(body) > protocol.MAX_RESULT_BYTES:
                return None
        return json.loads(body)


class PoseReplay:
    def __init__(self, hass):
        self.hass = hass
        self._sessions = {}
        self._working = False
        self._worker = asyncio.Lock()  # the provider takes one job at a time, whoever asked

    @callback
    def stop(self, _event=None):
        for task, send in tuple(self._sessions.items()):
            send({"status": "unavailable", "revoked": True})
            task.cancel()
        self._sessions.clear()

    def subscribe(self, rt, user, msg, current, send):
        if len(self._sessions) >= MAX_VIEWERS:
            return None
        task = self.hass.async_create_background_task(
            self._session(rt, user, msg, current, send), "sentient pose replay", eager_start=False,
        )
        self._sessions[task] = send
        task.add_done_callback(lambda finished: self._sessions.pop(finished, None))
        return task.cancel

    async def _session(self, rt, user, msg, current, send):
        entity, event = msg["camera"], msg["event"]
        expected = dt_util.parse_datetime(msg["observed_at"])
        source = binding(self.hass, rt, user, entity)
        stamp = rt.security_events.stamp()

        async def allowed():
            requester = await self.hass.auth.async_get_user(user.id)
            return (current() and requester is user and rt.security_events.stamp() == stamp
                    and binding(self.hass, rt, user, entity) == source)

        if not source or not safe_id(event) or expected is None or expected.tzinfo is None or not await allowed():
            send({"status": "unavailable", "revoked": True})
            return
        if self._working:
            send({"status": "unavailable"})
            return
        self._working = True
        try:
            async with self._worker:  # an automatic check in progress finishes its part first
                result = await self._analyse(rt, entity, event, expected, source, allowed, send)
        finally:
            self._working = False
        if not await allowed():
            send({"status": "unavailable", "revoked": True})
            return
        if "sha256" not in result:
            send(result)
            return
        send({**result, "camera": entity, "event": event, "observed_at": msg["observed_at"],
              "expires_in": DISPLAY_SECONDS})
        # Only a browser that still holds evidence has a scope check. No worker
        # or model is contacted after the request completes.
        expires = time.monotonic() + DISPLAY_SECONDS
        while await allowed():
            if time.monotonic() >= expires:
                send({"status": "unavailable", "revoked": True, "expired": True})
                return
            await asyncio.sleep(1)
        send({"status": "unavailable", "revoked": True})

    async def async_check(self, rt, entity, event, start, part, *, fps=None, watch=None):
        """One part of an event for the automatic body check. The landmarks go back to the caller, and nowhere else.

        The speed test names its own rate, waits its turn, and is told each time the check looks at Frigate's figures."""
        source, stamp = binding(self.hass, rt, None, entity), rt.security_events.stamp()

        async def allowed():
            if watch:
                watch()
            return rt.security_events.stamp() == stamp and binding(self.hass, rt, None, entity) == source

        if not source or not safe_id(event):
            return {"status": "unavailable", "revoked": True}
        if not watch and (self._working or self._worker.locked()):
            return {"status": "busy"}
        async with self._worker:
            result = await self._analyse(rt, entity, event, dt_util.utc_from_timestamp(start), source, allowed,
                                         lambda _progress: None, part, fps)
        return result if await allowed() else {"status": "unavailable", "revoked": True}

    async def _analyse(self, rt, entity, event, expected, source, allowed, send, part=None, fps=None):
        settings = _settings({**rt.options, **({protocol.FPS: fps} if fps else {})}, supervised="hassio" in self.hass.config.components)
        if not settings:
            return {"status": "missing"}
        url, upstream, _entry, _registry = source
        now = time.time()
        if not now - protocol.MAX_EVENT_AGE <= expected.timestamp() <= now:
            return {"status": "unavailable"}
        origin, token, fps, guard = settings

        def headroom():
            return (rt.options.get(CONF_FRIGATE_HEALTH)
                    and rt.frigate_health.pose_headroom(upstream, guard))

        if not headroom():
            return {"status": "busy"}
        raw = await visual_search._get(self.hass, url, f"/api/events/{event}")
        if not await allowed():
            return {"status": "unavailable"}
        if not headroom():
            return {"status": "busy"}
        row = normal_event(raw)
        if (not row or row["id"] != event or row["camera"] != upstream or dt_util.utc_from_timestamp(row["start"]) != expected
                or row["label"] != "person" or not row["has_clip"] or row["end"] is None
                or raw.get("false_positive") is True):
            return {"status": "unavailable"}
        row["camera"] = entity.removeprefix("camera.")
        if not rt.security_events.in_scope(row):
            return {"status": "unavailable"}
        length = row["end"] - row["start"]
        if length > (protocol.MAX_VISIT if part else protocol.MAX_SECONDS):
            return {"status": "too_long"}
        now = time.time()
        job = {"protocol": protocol.PROTOCOL, "id": uuid4().hex, "event": event, "camera": upstream,
               "start": row["start"], "end": row["end"], "issued": now, "deadline": now + protocol.deadline(fps),
               "fps": fps, "guard": guard}
        if part and length > protocol.MAX_SECONDS:
            job["window"] = list(part)
        try:
            protocol.checked_job(job, now)
        except ValueError:
            return {"status": "unavailable"}
        send({"status": "working"})
        result = await self._work(origin, token, job, allowed, headroom)
        if result is None:
            return {"status": "unavailable"}
        latest = await visual_search._get(self.hass, url, f"/api/events/{event}")
        confirmed = normal_event(latest)
        if confirmed and latest.get("false_positive") is not True:
            confirmed["camera"], actual = row["camera"], confirmed["camera"]
            if actual == upstream and confirmed == row and await allowed():
                return result
        return {"status": "unavailable"}

    async def _work(self, origin, token, job, allowed, headroom):
        task = asyncio.create_task(_request(self.hass, origin, token, job))
        try:
            async with asyncio.timeout(protocol.deadline(job["fps"])):
                while not task.done():
                    await asyncio.wait({task}, timeout=0.5)
                    if not await allowed() or not headroom():
                        return None
                return protocol.checked_result(task.result(), job)
        except (TimeoutError, ValueError, OSError, ClientError):
            return None
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
