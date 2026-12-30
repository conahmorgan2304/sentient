"""Explicit, bounded Frigate searches for non-identifying retained object classes."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import json
from secrets import token_urlsafe

from aiohttp import ClientError
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from .camsecurity import FRIGATE_ZONES
from .clipwatch import clip_link
from .const import CONF_IGNORE_CAMERAS
from .evidence import visible_for_monitoring
from .llm_api import _exposed
from .numeric import finite_float
from .frigate_source import origin
from .presence import area_of
from .request_evidence import privacy_stamp
from .room_heating_history import _private_area
from .security_events import CONF_EVENT_EVIDENCE, normal_event, safe_id

MAX_RESULTS = 8
RETENTION = timedelta(days=7)
MAX_BODY = 262144
PROOF_AGE = timedelta(minutes=10)
MAX_PROOFS = 128


def _camera(hass, rt, user, entity):
    """The camera's Frigate source. Without a user, for Sentient's own check: everything but that person's access."""
    if not rt.security_events.on(CONF_EVENT_EVIDENCE) or not rt.options.get("visual_evidence_search"):
        return None
    if (not entity.startswith("camera.") or entity in (rt.options.get(CONF_IGNORE_CAMERAS) or ())
            or (user is not None and not user.permissions.check_entity(entity, POLICY_READ)) or not _exposed(hass, entity)
            or _private_area(rt, area_of(hass, entity))):
        return None
    state = hass.states.get(entity)
    if not state or not visible_for_monitoring(state, True):
        return None
    registry = entity_registry.async_get(hass).async_get(entity)
    if not registry or registry.platform != "frigate" or registry.disabled_by or registry.hidden_by:
        return None
    entry, name = rt.security_events._frigate_camera(entity)
    if not entry or not safe_id(name) or not isinstance(entry.data.get("url"), str):
        return None
    url = entry.data["url"].rstrip("/")
    return (url, name, entry.entry_id) if url.startswith(("http://", "https://")) else None


def _hidden(rt, camera):
    return {name.casefold() for name in rt.security_events.hidden_zones(camera)}


def _scenes(hass, rt, entity, binding):
    _, upstream, entry_id = binding
    hidden = _hidden(rt, entity.removeprefix("camera."))
    zones = hass.data.get(FRIGATE_ZONES, {}).get(entry_id, {})
    names = {}
    for name, cameras in zones.items():
        if safe_id(name) and name.casefold() not in hidden and upstream in cameras:
            names.setdefault(name.casefold(), []).append(name)
    # Compare a canonical key, but send Frigate the exact spelling from its config.
    return dict(sorted((key, forms[0]) for key, forms in names.items() if len(forms) == 1)[:24])


def cameras(hass, rt, user):
    return [{"id": state.entity_id, "name": state.name, "scenes": list(_scenes(hass, rt, state.entity_id, binding).values())}
            for state in hass.states.async_all("camera")
            if (binding := _camera(hass, rt, user, state.entity_id))][:32]


async def _get(hass, url, path, params=None):
    try:
        async with asyncio.timeout(3):
            async with async_get_clientsession(hass).get(url + path, params=params, allow_redirects=False) as response:
                if response.status != 200 or (response.content_length or 0) > MAX_BODY:
                    return None
                body = bytearray()
                async for chunk in response.content.iter_chunked(16384):
                    body.extend(chunk)
                    if len(body) > MAX_BODY:
                        return None
                return json.loads(body)
    except (TimeoutError, ValueError, OSError, ClientError):
        return None


def _retained(rt, row, camera, label, start, end, scene):
    zones = {zone.casefold() for zone in row.get("zones") or () if isinstance(zone, str)}
    visible = zones - _hidden(rt, camera)
    if (zones and not visible) or (scene and scene.casefold() not in visible):
        return False
    return (row.get("label") == label and row.get("camera") == camera and safe_id(row.get("id"))
            and (when := finite_float(row.get("start"))) is not None and start <= when < end
            and row.get("end") is not None and not row.get("parked") and rt.security_events.in_scope(row))


def _result(row, scope, playback_route=True):
    return {"event": row["id"], "at": dt_util.utc_from_timestamp(row["start"]).isoformat(),
            "label": row["label"], "clip_reported": playback_route and row.get("has_clip") is True, "evidence": scope}


def _proofs(rt):
    """Prune a runtime-only store; never expose or persist source fingerprints."""
    proofs = rt.security_events._visual_search_proofs
    now = dt_util.utcnow()
    for token, (issued, _) in list(proofs.items()):
        if not timedelta(0) <= now - issued < PROOF_AGE:
            proofs.pop(token, None)
    return proofs


def _issue_proof(rt, scope):
    proofs = _proofs(rt)
    token = token_urlsafe(24)
    proofs[token] = (dt_util.utcnow(), scope)
    while len(proofs) > MAX_PROOFS:
        proofs.pop(next(iter(proofs)))
    return token


def _valid_proof(rt, token, scope):
    saved = _proofs(rt).get(token) if isinstance(token, str) else None
    return bool(saved and saved[1] == scope)


def _search_again():
    return {"error": "Search again to verify the recording.", "search_again": True}


async def async_read(hass, rt, user, msg, current):
    entity, label = msg["camera"], msg["object"]
    binding = _camera(hass, rt, user, entity)
    if not binding or rt.speech.guest_mode:
        return {"error": "Choose an authorised Frigate camera with retained evidence enabled."}
    selected = msg.get("scene")
    scene = _scenes(hass, rt, entity, binding).get(selected.casefold()) if selected else None
    if selected and scene is None:
        return {"error": "Choose an authorised Frigate camera with retained evidence enabled."}
    url, upstream, _entry_id = binding
    camera = entity.removeprefix("camera.")
    stamp = privacy_stamp(rt)
    event_stamp = rt.security_events.stamp()
    query_scope = (user.id, entity, origin((_entry_id, url, upstream)), label, scene, msg["hours"], stamp, event_stamp)
    end = dt_util.utcnow()
    start = max(end - RETENTION, end - timedelta(hours=msg["hours"]))

    async def allowed():
        requester = await hass.auth.async_get_user(user.id)
        return (current() and requester is user and user.is_active and user.is_admin and not rt.speech.guest_mode
                and stamp == privacy_stamp(rt) and event_stamp == rt.security_events.stamp()
                and _camera(hass, rt, user, entity) == binding
                and (not scene or scene == _scenes(hass, rt, entity, binding).get(scene.casefold())))

    # The existing HA notification path has no server selector. Only offer it
    # when the event's upstream server is unambiguous.
    unique_playback = len(hass.config_entries.async_entries("frigate")) == 1
    if event := msg.get("event"):
        if not msg["confirmed"]:
            return {"error": "Confirm the exact recording before opening it."}
        if not unique_playback or not safe_id(event):
            return _search_again()
        proof = msg.get("proof")
        proof_scope = (*query_scope, event, msg.get("observed_at"))
        # A successful search confirms only its original server and exact
        # query/result. A replacement server could legitimately have imported
        # the same event ID and timestamp; never substitute it for this result.
        if not _valid_proof(rt, proof, proof_scope):
            return _search_again()
        if not await allowed():
            return {"error": "The recording is no longer authorised."}
        if not _valid_proof(rt, proof, proof_scope) or len(hass.config_entries.async_entries("frigate")) != 1:
            return _search_again()
        expected = dt_util.parse_datetime(msg.get("observed_at") or "")
        data = normal_event(await _get(hass, url, f"/api/events/{event}"))
        if not _valid_proof(rt, proof, proof_scope):
            return _search_again()
        if (not await allowed() or not data or data["id"] != event or data["camera"] != upstream
                or expected is None or expected.tzinfo is None or dt_util.utc_from_timestamp(data["start"]) != expected):
            return {"error": "I couldn't verify the exact retained event."}
        data["camera"] = camera
        if not _retained(rt, data, camera, label, start.timestamp(), end.timestamp(), scene) or not data["has_clip"]:
            return {"error": "The verified event has no approved retained recording."}
        if not _valid_proof(rt, proof, proof_scope) or len(hass.config_entries.async_entries("frigate")) != 1:
            return _search_again()
        review = await _get(hass, url, f"/api/review/event/{event}")
        if not _valid_proof(rt, proof, proof_scope):
            return _search_again()
        if (not await allowed() or len(hass.config_entries.async_entries("frigate")) != 1
                or not _retained(rt, data, camera, label, start.timestamp(), end.timestamp(), scene)):
            return {"error": "The recording is no longer authorised."}
        if not _valid_proof(rt, proof, proof_scope):
            return _search_again()
        review_data = review.get("data") if isinstance(review, dict) and review.get("camera") == upstream else None
        detections = review_data.get("detections") if isinstance(review_data, dict) else None
        reviewed = isinstance(detections, list) and event in detections
        return {**_result(data, "exact_event_metadata"), "status": "accepted", "playback_verified": False,
                "review_verified": reviewed, "path": clip_link(event, upstream, "ios" if msg.get("ios") else None)}

    params = {"cameras": upstream, "labels": label, "after": str(int(start.timestamp())),
              "before": str(int(end.timestamp())), "limit": str(MAX_RESULTS)}
    if scene:
        params["zones"] = scene
    search = await _get(hass, url, "/api/events/search", {
        **params, "query": label, "search_type": "description", "include_thumbnails": "0",
    })
    if not await allowed():
        return {"error": "This visual search is private."}

    output = {}

    def add_events(payload, source):
        for raw in payload[:MAX_RESULTS] if isinstance(payload, list) else ():
            event = normal_event(raw)
            if not event or event["camera"] != upstream:
                continue
            event["camera"] = camera
            if _retained(rt, event, camera, label, start.timestamp(), end.timestamp(), scene):
                output.setdefault(event["id"], _result(event, source, unique_playback))

    add_events(search, "frigate_search_metadata")
    detector = None
    needs_detector = not output
    if needs_detector:
        # Older Frigate versions still provide exact detector records without description search.
        detector = await _get(hass, url, "/api/events", {**params, "include_thumbnails": "0"})
        if not await allowed():
            return {"error": "This visual search is private."}
        add_events(detector, "retained_detector_metadata")
    for event in rt.security_events.items.values():
        if (event.get("origin") == origin((_entry_id, url, upstream))
                and _retained(rt, event, camera, label, start.timestamp(), end.timestamp(), scene)):
            output.setdefault(event["id"], _result(event, "retained_detector_metadata", unique_playback))
    results = sorted(output.values(), key=lambda item: item["at"], reverse=True)[:MAX_RESULTS]
    unique_playback = len(hass.config_entries.async_entries("frigate")) == 1
    for row in results:
        if not unique_playback:
            row["clip_reported"] = False
        if row["clip_reported"]:
            row["proof"] = _issue_proof(rt, (*query_scope, row["event"], row["at"]))
    return {"events": results, "from": start.isoformat(), "to": end.isoformat(),
            "semantic_search": "available" if isinstance(search, list) else "unavailable",
            "detector_query": "available" if isinstance(detector, list) else "unavailable" if needs_detector else "not_needed",
            "coverage": "Retained detector and search metadata only. Missing results do not establish what was absent.",
            "image_verified": False}
