"""Explicitly reviewed, local timing examples for one configured entry route.

No incident labels, device actions, AI, camera requests or background collection.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
from hashlib import sha256
import json
from secrets import token_urlsafe
from statistics import median
from types import SimpleNamespace

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_IGNORE_CAMERAS
from .cognitive_coordinator import opening_precedes_detection
from .door_history import MAX_ROWS, TIMEOUT, active_recorder, transitions
from .entry_investigation import _admin, _permitted, configured as entry_pair
from .evidence import visible_for_monitoring
from .numeric import finite_float
from .request_evidence import privacy_stamp
from .scoped_history import camera_history_available
from .security_events import MAX_EVENTS
from .sessions import CONF_INCIDENTS
from .storage import async_flush_pending
from .voice_locale import clean

ENABLED = "cognitive_route_learning"
SECOND = "cognitive_route_second_contact"
WINDOW = timedelta(minutes=10)
REVIEW_TIME = timedelta(minutes=2)
KEEP = timedelta(days=7)
SKEW = timedelta(seconds=5)
MAX_EXAMPLES = 30  # per direction, including rejected examples
UNAVAILABLE = "Route sources or coverage are unavailable."
GAPS = "Contact or detector history is incomplete or inconsistent."
AMBIGUOUS = "There is no uniquely matched, completed observation set in this window."
COMPATIBLE = "The observation times are compatible. Timing cannot establish passage or identity."


def configured(options):
    pair, second = entry_pair(options), options.get(SECOND)
    if (options.get(ENABLED) and options.get(CONF_INCIDENTS) and options.get("security_event_evidence")
            and pair and isinstance(second, str) and second.startswith("binary_sensor.") and second != pair[0]
            and pair[1] not in (options.get(CONF_IGNORE_CAMERAS) or ())):
        return pair[0], pair[1], second
    return None


def _digest(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _scope(options):
    route = configured(options)
    if not route:
        return None
    hidden = sorted(zone for zone in options.get("security_event_hidden_zones") or ()
                    if isinstance(zone, str) and zone.startswith(route[1].removeprefix("camera.") + "/"))
    return _digest([route, options.get("security_event_zones", "zones"), hidden])


def _sources(hass, user, rt):
    """Resolve exact, independent contact sources and the camera's own coverage entities."""
    route = configured(rt.options)
    if not route or not _admin(user) or rt.speech.guest_mode:
        return None
    a, camera, b = route
    if not all(_permitted(hass, user, (contact, camera), clean(contact), rt.options) for contact in (a, b)):
        return None
    registry = er.async_get(hass)
    first, second = registry.async_get(a), registry.async_get(b)
    if first.device_id and first.device_id == second.device_id:
        return None
    events = rt.security_events
    if not camera_history_available(events, camera) or events.hidden_zones(camera.removeprefix("camera.")):
        return None
    view = hass.states.get(camera)
    if view.state in ("unknown", "unavailable") or view.attributes.get("restored"):
        return None
    if any(registry.async_get(entity).hidden_by for entity in route):
        return None
    owner, name = events._frigate_camera(camera)
    if owner is None:
        return None
    aux = tuple(registry.async_get_entity_id(domain, "frigate", f"{owner.entry_id}:{kind}:{name}_{suffix}")
                for domain, kind, suffix in (("sensor", "sensor_object_count", "person"), ("switch", "switch", "detect")))
    for entity in aux:
        state = hass.states.get(entity) if entity else None
        entry = registry.async_get(entity) if entity else None
        if (state is None or entry is None or entry.disabled_by or entry.hidden_by
                or entry.config_entry_id != owner.entry_id or not user.permissions.check_entity(entity, POLICY_READ)
                or not visible_for_monitoring(state, True)):
            return None
    binding = _digest([(entry.entity_id, entry.platform, entry.config_entry_id, entry.unique_id, entry.device_id)
                       for entity in (*route, *aux) if (entry := registry.async_get(entity))])
    return (*route, *aux, binding)


def _read_route_history(hass, entity, run, start, end):
    """An actual pre-window Recorder row and bounded updates in one read session.

    Recorder's history API rewrites the start-state timestamp to the query
    boundary. Use its mapped schema here to retain the real last_changed for
    the live-tail check, even if a detector has been steady for many days.
    """
    from sqlalchemy import select
    from homeassistant.components.recorder.db_schema import (
        SHARED_ATTR_OR_LEGACY_ATTRIBUTES, StateAttributes, States, StatesMeta,
    )
    from homeassistant.helpers.recorder import session_scope

    run_ts, start_ts, end_ts = run.timestamp(), start.timestamp(), end.timestamp()
    query = (select(States.state, States.last_changed_ts, States.last_updated_ts,
                    States.attributes_id, SHARED_ATTR_OR_LEGACY_ATTRIBUTES)
             .select_from(States)
             .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
             .outerjoin(StateAttributes, StateAttributes.attributes_id == States.attributes_id)
             .where(StatesMeta.entity_id == entity, States.last_updated_ts >= run_ts))
    with session_scope(hass=hass, read_only=True) as session:
        baseline = session.execute(query.where(States.last_updated_ts < start_ts)
                                   .order_by(States.last_updated_ts.desc(), States.state_id.desc()).limit(2)).all()
        if not baseline or (len(baseline) == 2 and baseline[0].last_updated_ts == baseline[1].last_updated_ts):
            return None
        updates = session.execute(query.where(States.last_updated_ts >= start_ts,
                                              States.last_updated_ts <= end_ts)
                                  .order_by(States.last_updated_ts, States.state_id).limit(MAX_ROWS)).all()
    # The baseline is part of the cap. A full updates result would exceed it,
    # whether exactly that many rows were present or further rows were clipped.
    if len(updates) >= MAX_ROWS:
        return None
    rows = []
    previous_update = None
    for row in [baseline[0], *updates]:
        updated = finite_float(row.last_updated_ts)
        changed = finite_float(row.last_changed_ts if row.last_changed_ts is not None else updated)
        if (updated is None or changed is None or not run_ts <= changed <= updated <= end_ts
                or previous_update is not None and updated <= previous_update
                or row.attributes_id is not None and row.attributes is None):
            return None
        attributes = json.loads(row.attributes) if row.attributes is not None else {}
        if not isinstance(attributes, dict) or attributes.get("restored") or attributes.get("assumed_state"):
            return None
        rows.append(SimpleNamespace(state=row.state or "", last_changed=dt_util.utc_from_timestamp(changed),
                                    attributes=attributes))
        previous_update = updated
    return rows


async def _recorder_rows(hass, entity, start, end):
    if (recorder := active_recorder(hass, entity)) is None:
        return None, None, None
    run = recorder.recorder_runs_manager.recording_start
    if run is None or run >= start:
        return recorder, run, None
    try:
        async with asyncio.timeout(TIMEOUT):
            rows = await recorder.async_add_executor_job(_read_route_history, hass, entity, run, start, end)
    except Exception:  # Recorder unavailable, schema unsupported, or read timed out.
        rows = None
    return recorder, run, rows


def _as_binary(row, state):
    return SimpleNamespace(state=state, last_changed=row.last_changed, attributes=row.attributes)


def _count_state(row):
    return _as_binary(row, {0: "off", 1: "on"}.get(finite_float(row.state), "unknown"))


def _camera_state(row):
    return _as_binary(row, "on" if row.state in ("idle", "streaming", "recording", "on") else "unknown")


def _camera_event(events, camera, start, end):
    """A single completed, admitted detector record; boundary overlap blocks it."""
    if len(events.items) >= MAX_EVENTS:  # the oldest records may have been clipped
        return None
    found = []
    for key, row in events.items.items():
        if row.get("camera") != camera.removeprefix("camera.") or row.get("label") != "person":
            continue
        began, stopped = finite_float(row.get("start")), finite_float(row.get("end"))
        if began is None:
            return None
        if began >= end.timestamp() or stopped is not None and stopped <= start.timestamp():
            continue
        if (began < start.timestamp() or stopped is None or not began < stopped < end.timestamp()
                or not events.in_scope(row) or row.get("parked") or row.get("feedback")
                or row.get("status", "observed") != "observed" or row.get("id") != key):
            return None
        found.append((key, dt_util.utc_from_timestamp(began), dt_util.utc_from_timestamp(stopped)))
        if len(found) > 1:
            return None
    return found[0] if found else None


def _candidate(sources, changes, event):
    _, _, _, _, _, binding = sources
    first, second, count, detect, _ = changes
    opened_a = [t for t, state in first if state == "on"]
    opened_b = [t for t, state in second if state == "on"]
    if len(opened_a) != 1 or len(opened_b) != 1:
        return None, "A unique opening of both contacts could not be established."
    if event is None:
        return None, AMBIGUOUS
    if detect or [state for _, state in count] != ["on", "off"]:
        return None, "Detector coverage or person-count history could not establish one completed detection."
    event_id, began, stopped = event
    if abs(count[0][0] - began) > SKEW or abs(count[1][0] - stopped) > SKEW:
        return None, "The camera and person-count times do not agree closely enough."
    direction = "forward" if opened_a[0] < opened_b[0] else "reverse"
    before, after = sorted((opened_a[0], opened_b[0]))
    if (began - before <= SKEW or after - began <= SKEW
            or not opening_precedes_detection(before, began) or not opening_precedes_detection(began, after)):
        return None, "The observation order or spacing is uncertain."
    times = [before.isoformat(), began.isoformat(), after.isoformat()]
    sample = {"direction": direction, "times": times, "event_id": event_id, "event_end": stopped.isoformat(),
              "count_times": [t.isoformat() for t, _ in count], "binding": binding,
              "seconds": [(began - before).total_seconds(), (after - began).total_seconds()]}
    sample["id"] = _digest([sources, sample])
    return sample, COMPATIBLE


def _public(sample):
    return {key: sample[key] for key in ("id", "direction", "times", "seconds", "event_end", "count_times")}


class RouteLearning:
    """One opt-in review lane in the existing Incidents store."""

    def __init__(self, incidents):
        self.incidents = incidents
        self.examples = []
        self.pending = None
        self.generation = 0
        self.lock = asyncio.Lock()

    def configure(self, options):
        scope = _scope(options)
        old = self.examples
        self.examples = [row for row in old if scope is not None and isinstance(row, dict) and row.get("scope") == scope]
        self.expire()
        self.invalidate()
        if self.examples != old:
            self.incidents._save()

    def expire(self):
        cutoff = (dt_util.utcnow() - KEEP).isoformat()
        self.examples = [row for row in self.examples if row["times"][0] >= cutoff]

    def invalidate(self):
        self.pending = None
        self.generation += 1

    def forget(self, since, until=None):
        old = self.examples
        def overlaps(row):
            start, end = [dt_util.parse_datetime(t) for t in row["window"]]
            return end >= since and (until is None or start.timestamp() <= until)
        self.examples = [row for row in old if not overlaps(row)]
        self.invalidate()
        return len(old) - len(self.examples)

    def remove_events(self, ids):
        old = self.examples
        self.examples = [row for row in old if row.get("event_id") not in ids]
        if self.pending and self.pending["sample"]["event_id"] in ids:
            self.invalidate()
        if self.examples != old:
            self.incidents._save()

    def prune(self, rt, sources):
        cutoff = (dt_util.utcnow() - KEEP).isoformat()
        scope = _scope(rt.options)
        old = self.examples
        def valid(row):
            if (scope is None or row.get("scope") != scope or row.get("binding") != sources[-1]
                    or row["times"][0] < cutoff):
                return False
            start, end = [dt_util.parse_datetime(t) for t in row["window"]]
            event = _camera_event(rt.security_events, sources[1], start, end)
            return event == (row["event_id"], dt_util.parse_datetime(row["times"][1]),
                             dt_util.parse_datetime(row["event_end"]))
        self.examples = [row for row in old if valid(row)]
        if self.examples != old:
            self.incidents._save()

    def summary(self):
        out = {}
        for direction in ("forward", "reverse"):
            rows = [row for row in self.examples if row["direction"] == direction]
            confirmed = [row["seconds"] for row in rows if row["accepted"]]
            out[direction] = {"count": len(confirmed),
                              "median_seconds": [median(hop) for hop in zip(*confirmed)] if confirmed else None,
                              "examples": [{**_public(row), "accepted": row["accepted"], "window": row["window"]} for row in rows]}
        return out

    async def _collect(self, hass, rt, user_id, end):
        user = await hass.auth.async_get_user(user_id)
        sources = _sources(hass, user, rt)
        if sources is None:
            return None, UNAVAILABLE, None
        events, stamp = rt.security_events, privacy_stamp(rt)
        event_stamp, generation, options = events.stamp(), self.generation, rt.options
        start, now = end - WINDOW, dt_util.utcnow()
        if end > now or now - end > REVIEW_TIME:
            return None, GAPS, None
        ids = (sources[0], sources[2], sources[3], sources[4], sources[1])
        histories = await asyncio.gather(*(_recorder_rows(hass, entity, start, now) for entity in ids))
        user = await hass.auth.async_get_user(user_id)
        if (rt.options is not options or privacy_stamp(rt) != stamp or self.generation != generation
                or rt.security_events is not events or events.stamp() != event_stamp
                or _sources(hass, user, rt) != sources):
            return None, UNAVAILABLE, None
        changes = []
        for index, (entity, (recorder, run, rows)) in enumerate(zip(ids, histories)):
            current = hass.states.get(entity)
            if (rows is None or current is None or current.attributes.get("assumed_state")
                    or active_recorder(hass, entity) is not recorder
                    or recorder.recorder_runs_manager.recording_start != run):
                return None, GAPS, sources
            if index in (2, 4):
                transform = _count_state if index == 2 else _camera_state
                rows, current = [transform(row) for row in rows], transform(current)
            found, gaps, usable = transitions(rows, start, now, current, outside_run=run > start)
            within = [(when, state) for when, state in found if start <= when < end]
            if gaps or not usable or index in (2, 3) and any(when >= end for when, _ in found):
                return None, GAPS, sources
            if (index == 2 and current.state != "off") or (index in (3, 4) and current.state != "on"):
                return None, GAPS, sources
            changes.append(within)
        event = _camera_event(events, sources[1], start, end)
        sample, reason = _candidate(sources, changes, event)
        return sample, reason, sources

    async def command(self, hass, rt, user_id, action, identifier=None):
        async with self.lock:
            user = await hass.auth.async_get_user(user_id)
            if not _admin(user) or rt.speech.guest_mode:
                self.invalidate()
                return {"error": UNAVAILABLE}
            if action == "clear":
                self.examples = []
                self.invalidate()
                return await self._commit()
            if action in ("undo", "correct"):
                row = next((r for r in self.examples if r["id"] == identifier), None)
                if row is None or _sources(hass, user, rt) is None:
                    return {"error": UNAVAILABLE}
                if action == "undo":
                    self.examples.remove(row)
                else:
                    row["accepted"] = False
                self.invalidate()
                return await self._commit()
            sources = _sources(hass, user, rt)
            if sources is None:
                return {"error": UNAVAILABLE}
            self.prune(rt, sources)
            if action == "scan":
                self.invalidate()
                end = dt_util.utcnow()
                sample, reason, sources = await self._collect(hass, rt, user_id, end)
                if sources is None:
                    return {"error": reason}
                if sample and not any(row["id"] == sample["id"] or row["event_id"] == sample["event_id"] for row in self.examples):
                    token = token_urlsafe(24)
                    self.pending = {"token": token, "user": user_id, "end": end, "sample": sample, "scope": _scope(rt.options), "privacy": privacy_stamp(rt), "events": rt.security_events.stamp()}
                    candidate = {**_public(sample), "token": token, "window": [(end - WINDOW).isoformat(), end.isoformat()]}
                else:
                    candidate = None
                    if sample:
                        reason = "This observation set has already been reviewed."
                return {"route": list(sources[:3]), "candidate": candidate, "reason": reason, "directions": self.summary()}
            pending = self.pending
            self.pending = None  # one deliberate review, even when the evidence has changed
            if (action not in ("confirm", "reject") or pending is None or pending["token"] != identifier
                    or pending["user"] != user_id or pending["scope"] != _scope(rt.options)
                    or pending["privacy"] != privacy_stamp(rt) or pending["events"] != rt.security_events.stamp()):
                return {"error": "Refresh the route observations before reviewing."}
            sample, _, sources = await self._collect(hass, rt, user_id, pending["end"])
            if sources is None or sample != pending["sample"] or any(row["event_id"] == sample["event_id"] for row in self.examples):
                return {"error": "The route observations changed or expired. Refresh before reviewing."}
            self.examples.append({**sample, "scope": pending["scope"], "accepted": action == "confirm",
                                  "window": [(pending["end"] - WINDOW).isoformat(), pending["end"].isoformat()]})
            direction = sample["direction"]
            rows = [row for row in self.examples if row["direction"] == direction]
            if len(rows) > MAX_EXAMPLES:
                self.examples.remove(rows[0])
            return await self._commit()

    async def _commit(self):
        self.incidents._save()
        try:
            await async_flush_pending([self.incidents._store])
        except Exception:
            return {"error": "Could not save the route review. Refresh to check its status."}
        return {"saved": True}
