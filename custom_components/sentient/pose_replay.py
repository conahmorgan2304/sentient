"""Read-only pose evidence for a retained recording: an overlay somebody asked for, or an automatic body check."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import math
import time
from urllib.parse import quote
from uuid import uuid4

from aiohttp import ClientError
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from . import pose_protocol as protocol, visual_search
from .cameras import is_duplicate_view
from .camsecurity import FRIGATE_ZONES
from .const import CONF_BODY_CAMERAS, CONF_BODY_CHECKS, CONF_HIDE_SUBSTREAMS, CONF_POSE_HIDDEN_ZONES
from .frigate_health import CONF_FRIGATE_HEALTH
from .incidents import configured_cameras
from .security_events import normal_event, safe_id

DISPLAY_SECONDS = 120
MAX_VIEWERS = 8  # a long clip being watched holds two: the piece on screen and the one after it
WAIT_SECONDS = 150  # Frigate reports to Home Assistant once a minute, so one dropped frame can count for that long
WAIT_STEP = 5
SLIVER = 1  # seconds of new footage worth another piece


class ProviderBusy(Exception):
    """The provider asked for the job to be sent again later."""


def enabled(rt):
    return rt.options.get(protocol.ENABLED) is True


def binding(hass, rt, user, entity):
    """A full frame can include a hidden zone even when the event never entered it. No user means Sentient's own check."""
    accepted = rt.options.get(CONF_POSE_HIDDEN_ZONES) or ()
    checked = (rt.options.get(CONF_BODY_CAMERAS) or ()) if user is None or rt.options.get(CONF_BODY_CHECKS) else ()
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


def pieces(start, end):
    """Every moment of a recording, in clips short enough for one check: (first, last, where its new footage begins).

    Up to MAX_PARTS clips they are the very clips an automatic check uses, so its landmarks can be shown again. Those can
    overlap. A longer visit is cut into equal lengths, back to back.
    """
    length = end - start
    if length <= protocol.MAX_PARTS * protocol.MAX_SECONDS:
        parts = protocol.visit_parts(start, end)
    else:
        count = math.ceil(length / protocol.MAX_SECONDS)
        cuts = [start + length * i / count for i in range(count)] + [end]
        parts = list(zip(cuts, cuts[1:]))
    return [(first, last, parts[i - 1][1] if i else first) for i, (first, last) in enumerate(parts)]


def recording(hass, camera, first, last, refresh_token_id):
    """A signed link to one stretch of a camera's recording, through Home Assistant."""
    return async_sign_path(hass, f"/api/frigate/recording/{quote(camera, safe='')}/start/{first}/end/{last}",
                           timedelta(minutes=10), refresh_token_id=refresh_token_id)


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


async def _request(hass, origin, token, job, picture=False):
    # Resolve Supervisor aliases to one allowed IP before sending the token.
    if protocol.supervisor_origin(origin, "pose"):
        origin = await protocol.resolve_supervisor_app(origin, "pose")
    async with async_get_clientsession(hass).post(
        origin + "/v1/pose", json=job, headers={"Authorization": f"Bearer {token}", **({protocol.PICTURE_HEADER: "1"} if picture else {})},
        allow_redirects=False, auto_decompress=False,
    ) as response:
        if response.status == 503 and response.headers.get(protocol.WAIT_HEADER) == "1":
            raise ProviderBusy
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
        piece = msg.get("piece")
        result = None if msg.get("fresh") else rt.body_checks.track(event, piece, msg["observed_at"])
        if not result:
            result = await self._ask(rt, entity, event, expected, source, allowed, send, piece)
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

    async def _ask(self, rt, entity, event, expected, source, allowed, send, piece):
        """Ask the provider, waiting while Frigate catches up: one camera dropping a frame is over in a moment."""
        until = time.monotonic() + WAIT_SECONDS
        while True:
            if self._working:
                result = {"status": "busy"}  # another viewer's recording
            else:
                self._working = True
                try:
                    async with self._worker:  # an automatic check in progress finishes its part first
                        result = await self._analyse(rt, entity, event, expected, source, allowed, send, piece)
                finally:
                    self._working = False
            if result["status"] != "busy" or not rt.options.get(CONF_FRIGATE_HEALTH) or time.monotonic() >= until or not await allowed():
                return result
            send({"status": "waiting"})
            await asyncio.sleep(WAIT_STEP)

    async def async_check(self, rt, entity, event, start, part, *, fps=None, watch=None):
        """One part of an event for the automatic body check, with a small picture of its clearest frame if the app can.
        The landmarks go back to the caller, and nowhere else.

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
                                         lambda _progress: None, part, fps, picture=not watch)
        return result if await allowed() else {"status": "unavailable", "revoked": True}

    @staticmethod
    def _visit(rt, entity, upstream, event, raw):
        """A finished person event with a recording that this camera may show, or None."""
        row = normal_event(raw)
        if (not row or row["id"] != event or row["camera"] != upstream or row["label"] != "person" or not row["has_clip"]
                or row["end"] is None or raw.get("false_positive") is True):
            return None
        row["camera"] = entity.removeprefix("camera.")
        return row if rt.security_events.in_scope(row) else None

    async def async_clip(self, rt, user, events, at, refresh_token_id):
        """Where to play the moment `at` seconds into these person events of one camera, and what else there is to play.

        Frigate often splits somebody hanging around into several events, some at the same time. They play in order, with
        nothing shown twice and the moments between them left out. Every piece still belongs to one event."""
        sources = {source[1]: (entity, source) for entity in {
            *configured_cameras(self.hass, rt.options), *(rt.options.get(CONF_POSE_HIDDEN_ZONES) or ()),
            *(rt.options.get(CONF_BODY_CAMERAS) or ())} if (source := binding(self.hass, rt, user, entity))}
        if not sources or not all(map(safe_id, events)):
            return None
        url = next(iter(sources.values()))[1][0]
        found = [raw for raw in await asyncio.gather(*(
            visual_search._get(self.hass, url, f"/api/events/{event}") for event in dict.fromkeys(events))) if isinstance(raw, dict)]
        entity, source = sources.get(found[0].get("camera") if found else None, (None, None))
        if not entity or binding(self.hass, rt, user, entity) != source:
            return None
        rows = [row for raw in found if (row := self._visit(rt, entity, source[1], raw.get("id"), raw))
                and row["end"] - row["start"] <= protocol.MAX_VISIT and row["id"] in events]
        cut, length, covered = [], 0, 0
        for row in sorted(rows, key=lambda r: (r["start"], -r["end"])):
            for number, (first, last, new) in enumerate(pieces(row["start"], row["end"])):
                new = max(new, covered)
                if cut and last - new < SLIVER:
                    continue
                cut.append((row, number, first, last, length, length + last - new))
                length, covered = cut[-1][5], last
        if not cut:
            return None
        index = max(i for i, piece in enumerate(cut) if not i or piece[4] <= at)
        row, number, first, last, begins, ends = cut[index]
        whole = len(pieces(row["start"], row["end"])) == 1
        return {"camera": entity, "event": row["id"], "observed_at": dt_util.utc_from_timestamp(row["start"]).isoformat(),
                "piece": number, "index": index, "pieces": len(cut), "from": begins, "to": ends, "length": length,
                "path": f"/api/frigate/notifications/{quote(row['id'], safe='')}/clip.mp4" if whole
                else recording(self.hass, source[1], first, last, refresh_token_id)}

    async def _analyse(self, rt, entity, event, expected, source, allowed, send, part=None, fps=None, picture=False):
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
        row = self._visit(rt, entity, upstream, event, raw)
        if not row or dt_util.utc_from_timestamp(row["start"]) != expected:
            return {"status": "unavailable"}
        length = row["end"] - row["start"]
        if isinstance(part, int) and length <= protocol.MAX_VISIT:  # somebody watching a recording piece by piece
            cut = pieces(row["start"], row["end"])
            if part >= len(cut):
                return {"status": "unavailable"}
            part = cut[part][:2]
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
        result = await self._work(origin, token, job, allowed, headroom, picture)
        if result is None:
            return {"status": "unavailable"}
        if "sha256" not in result:
            return result
        latest = await visual_search._get(self.hass, url, f"/api/events/{event}")
        confirmed = normal_event(latest)
        if confirmed and latest.get("false_positive") is not True:
            confirmed["camera"], actual = row["camera"], confirmed["camera"]
            if actual == upstream and confirmed == row and await allowed():
                return result
        return {"status": "unavailable"}

    async def _work(self, origin, token, job, allowed, headroom, picture=False):
        task = asyncio.create_task(_request(self.hass, origin, token, job, picture))
        try:
            async with asyncio.timeout(protocol.deadline(job["fps"])):
                while not task.done():
                    await asyncio.wait({task}, timeout=0.5)
                    if not await allowed():
                        return None
                    if not headroom():
                        return {"status": "busy"}
                return protocol.checked_result(task.result(), job)
        except ProviderBusy:
            return {"status": "busy"}
        except (TimeoutError, ValueError, OSError, ClientError):
            return None
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
