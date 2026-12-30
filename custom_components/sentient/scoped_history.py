"""Small, typed history receipts for exact, explicitly timed evidence requests."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, time, timedelta
import re

from homeassistant.util import dt as dt_util

from .door_history import LOOKBACK, SIGNED_OUT, active_recorder, history_origin, contact_target, read_contact_history, transitions
from .evidence import visible_for_monitoring
from .llm_api import _entity_read_permission, _exposed
from .numeric import finite_float
from .request_evidence import privacy_stamp
from .rewind import named_frigate_camera
from .security_events import CONF_EVENT_EVIDENCE, NOT_PERSON
from .voice_id import private_history
from .voice_locale import clean

SETTING = "unified_evidence"
WINDOWS = {"in the last hour": "last_hour", "today": "today", "yesterday": "yesterday"}
SCOPES = ("door", "camera")
_QUERY = re.compile(r"what happened (with|on) (?:the )?([\w ']{1,64}?) (in the last hour|today|yesterday)")
_MULTIPLE = re.compile(r"\b(?:and|or|then)\b")
_DEVICE_WORD = {"with": re.compile(r"\b(?:door|gate|contact)\b"), "on": re.compile(r"\bcamera\b")}
_LIMIT = 4
_LEDGER_LIMIT = 80
_LEDGER_TIMEOUT = 1.2
PRIVATE = "That history stays private in guest mode and private rooms."
ACCESS = "Choose one exact, exposed device you have permission to read."
UNVERIFIED = "I couldn't verify what happened in the requested window."


def requested(text):
    if (match := _QUERY.fullmatch(clean(text))) and not _MULTIPLE.search(match[2]):
        place, name, window = match.groups()
        if _DEVICE_WORD[place].search(name):
            return ("door" if place == "with" else "camera"), name, WINDOWS[window]
    return None


def window_bounds(window, now):
    if window == "last_hour":
        return now - timedelta(hours=1), now
    local = dt_util.as_local(now)
    midnight = datetime.combine(local.date(), time.min, local.tzinfo)
    if window == "yesterday":
        return dt_util.as_utc(midnight - timedelta(days=1)), dt_util.as_utc(midnight)
    return dt_util.as_utc(midnight), now


def _target(hass, scope, name, contact_options):
    if scope == "door":
        return contact_target(hass, name, **contact_options)
    camera = named_frigate_camera(hass, name)
    if camera and _exposed(hass, camera.entity_id) and visible_for_monitoring(camera, True):
        return camera
    return None


def _timed(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else None


def _inside(stamp, start, end):
    return stamp is not None and start <= stamp < end


async def ledger_rows(ledger, entity, start, end):
    """Read retained rows without flushing the ledger or writing on a voice request."""
    if ledger is None or not ledger.enabled:
        return None
    try:
        async with asyncio.timeout(_LEDGER_TIMEOUT):
            rows = await ledger.db.call(lambda conn: ledger.db.changes(
                conn, entities=[entity], since=start, until=end, limit=_LEDGER_LIMIT + 1,
            ))
        # Recent rows may not be committed yet. The typed keys below coalesce the
        # two copies without comparing display text, actor names, or nearby times.
        recent = [row for row in ledger.recent_rows(start, entity) if row["ts"] < end]
        return [*rows, *recent[-_LEDGER_LIMIT:]]
    except Exception:  # a missing or busy ledger supplies no evidence
        return None


async def _recorder_rows(hass, entity, end, limit_from=None):
    if (recorder := active_recorder(hass, entity)) is None:
        return None, None, None
    run = recorder.recorder_runs_manager.recording_start
    begin = max(run, end - LOOKBACK, limit_from or end - LOOKBACK)
    if begin >= end:
        return recorder, run, None
    rows = await read_contact_history(hass, recorder, entity, begin, end, True)
    return recorder, run, rows


def _merge_door(rows, current, run, start, end, ledger, timeline, entity, check_tail):
    begin, finish = start.timestamp(), end.timestamp()
    known = defaultdict(set)
    if ledger is not None:
        for row in ledger:
            when = finite_float(row.get("ts"))
            old, new = row.get("old"), row.get("new")
            if (row.get("entity") == entity and when is not None and begin <= when < finish
                    and old in ("on", "off") and new in ("on", "off") and old != new):
                known[when].add(new)
    limitations: set[str] = set()
    if rows is None:
        changes, partial, usable = [], True, False
        limitations.add("recorder_unreadable")
    else:
        changes, partial, usable = transitions(
            rows, start, end, current if check_tail else None,
            outside_run=run > start, limitations=limitations,
        )
    # Two retained sources can disagree. Keep the conflict separate instead of
    # recasting it as two transitions or choosing the more convenient source.
    verified = []
    seen = set()
    conflict = False
    for when, state in changes:
        if not _inside(when, start, end):
            continue
        key = when.timestamp()
        if key in known and known[key] != {state}:
            conflict = True
            seen.add(key)
            continue
        verified.append({"at": when.isoformat(), "state": "opened" if state == "on" else "closed",
                         "ledger_agrees": key in known})
        seen.add(key)

    notes = set()
    if timeline is not None:
        for row in timeline.items:
            decision = row.get("decision")
            if (row.get("entity_id") != entity or row.get("kind") not in ("health", "noticed")
                    or not isinstance(decision, dict) or decision.get("kind") != "unexplained_change"):
                continue
            if _inside(when := _timed(row.get("time")), start, end):
                notes.add(when)
    if conflict or known.keys() - seen:
        limitations.add("retained_sources_disagree")
    if len(verified) > _LIMIT:
        limitations.add("display_limit")
    return {
        "recorder": {"status": ("unavailable" if rows is None else "unverified" if not usable or not verified else
                               "partial" if partial or conflict or len(verified) > _LIMIT else "records"),
                     "changes": verified[-_LIMIT:], "available": bool(verified),
                     "counts": {state: sum(row["state"] == state for row in verified) for state in ("opened", "closed")},
                     "coverage": {"basis": "recorder", "limitations": sorted(limitations),
                                  "quiet_in_records": usable and not limitations and not changes}},
        "ledger": {"status": "unavailable" if ledger is None else "records" if known else "unverified",
                   "unmatched": bool(known.keys() - seen), "available": any(row["ledger_agrees"] for row in verified)},
        "timeline": {"status": "unavailable" if timeline is None else "records" if notes else "unverified",
                     "notes": [when.isoformat() for when in sorted(notes)[-_LIMIT:]], "available": bool(notes)},
    }, conflict


def camera_history_available(events, entity):
    return events.on(CONF_EVENT_EVIDENCE) and entity.removeprefix("camera.") in events.cameras()


def retained_camera_rows(events, entity, start, end):
    """Admit only already retained, visible detections for this exact camera and time."""
    slug = entity.removeprefix("camera.")
    earliest = max(start.timestamp(), (end - LOOKBACK).timestamp())
    latest = end.timestamp()
    for row in events.items.values():
        stamp = finite_float(row.get("start"))
        if row.get("camera") != slug or stamp is None or not earliest <= stamp < latest:
            continue
        feedback = row.get("feedback") or {}
        if row.get("parked") or not events.in_scope(row) or (
            isinstance(feedback, dict) and feedback.get("value") in NOT_PERSON
        ):
            continue
        yield stamp, row


def _detections(events, entity, start, end):
    if not camera_history_available(events, entity):
        return {"status": "unavailable", "detections": [], "available": False}
    retained = {}
    for stamp, row in retained_camera_rows(events, entity, start, end):
        # Only a fixed, anonymous detector category. Saved descriptions, zone
        # names, snapshot URLs, identities and arbitrary labels never leave here.
        label = "person detection" if row.get("label") == "person" else "detection"
        retained[stamp] = "person detection" if retained.get(stamp) == "person detection" else label
    return {
        "status": "partial" if len(retained) > _LIMIT else "records" if retained else "unverified",
        "available": bool(retained),
        "detections": [{"at": dt_util.utc_from_timestamp(stamp).isoformat(), "kind": retained[stamp]}
                       for stamp in sorted(retained)[-_LIMIT:]],
    }


async def collect(hass, rt, context, device_id, scope, name, window, *, satellite_id=None, bounds=None,
                  contact_options=None):
    options, stamp = rt.options, privacy_stamp(rt)
    user_id = getattr(context, "user_id", None)
    contact_options = contact_options or {}
    label_key = contact_options.get("label_key")
    name = label_key(name) if label_key else clean(name).removeprefix("the ")
    if scope not in SCOPES or window not in WINDOWS.values() or not name or _MULTIPLE.search(name):
        return {"error": ACCESS}

    def private():
        return (rt.options is not options or not options.get(SETTING) or privacy_stamp(rt) != stamp
                or private_history(rt, device_id, satellite_id=satellite_id))

    if private():
        return {"error": PRIVATE}
    def origin_allowed():
        return (getattr(context, "user_id", None) == user_id
                and history_origin(options, context, device_id, satellite_id, hass=hass))

    if not origin_allowed():
        return {"error": SIGNED_OUT}
    readable = await _entity_read_permission(hass, context)
    if private():
        return {"error": PRIVATE}
    if not origin_allowed():
        return {"error": SIGNED_OUT}
    target = _target(hass, scope, name, contact_options)
    if target is None or not readable(target.entity_id):
        return {"error": ACCESS}
    entity = target.entity_id
    if entity in (options.get("ignore_cameras") or ()):
        return {"error": ACCESS}
    now = dt_util.utcnow()
    start, end = bounds if bounds else window_bounds(window, now)
    if bounds and not (now - LOOKBACK <= start < end <= now):
        return {"error": UNVERIFIED}
    camera = getattr(rt, "security_events", None)
    camera_stamp = camera.stamp() if scope == "camera" and camera is not None else None
    brain = getattr(rt, "brain", None)
    ledger = getattr(brain, "ledger", None) if scope == "door" else None
    if scope == "door":
        (recorder, run, rows), stored_ledger = await asyncio.gather(
            _recorder_rows(hass, entity, end, now - LOOKBACK if bounds else None),
            ledger_rows(ledger, entity, start.timestamp(), end.timestamp()),
        )
    readable = await _entity_read_permission(hass, context)
    if private():
        return {"error": PRIVATE}
    if not origin_allowed():
        return {"error": SIGNED_OUT}
    current = _target(hass, scope, name, contact_options)
    if current is None or current.entity_id != entity or not readable(entity):
        return {"error": ACCESS}
    if entity in (options.get("ignore_cameras") or ()):
        return {"error": ACCESS}
    if scope == "door":
        if (recorder is None or active_recorder(hass, entity) is not recorder
                or run != recorder.recorder_runs_manager.recording_start):
            rows = None
        if ledger is not None and (not ledger.enabled or getattr(getattr(rt, "brain", None), "ledger", None) is not ledger):
            stored_ledger = None
        sources, conflict = _merge_door(rows, current, run, start, end, stored_ledger,
                                        getattr(rt, "timeline", None), entity, end == now)
    else:
        camera_ok = camera is not None and rt.security_events is camera and camera.stamp() == camera_stamp
        sources = {"camera_activity": _detections(camera, entity, start, end) if camera_ok
                   else {"status": "unavailable", "detections": [], "available": False}}
        conflict = False
    return {"scope": scope, "from": start.isoformat(), "to": end.isoformat(), "sources": sources,
            "conflict": conflict, "coverage_verified": False,
            "note": "Retained records only. Missing records cannot establish that no event happened."}


def spoken(receipt):
    if error := receipt.get("error"):
        return error

    def clock(value):
        return dt_util.as_local(datetime.fromisoformat(value)).strftime("%H:%M:%S %Z")

    sources = receipt["sources"]
    parts = []
    if receipt["scope"] == "camera":
        for row in sources["camera_activity"]["detections"]:
            parts.append(f"The retained camera record shows a {row['kind']} at {clock(row['at'])}.")
    else:
        for row in sources["recorder"]["changes"]:
            source = "Recorder and the house ledger agree" if row["ledger_agrees"] else "Recorder reports"
            parts.append(f"{source} the contact {row['state']} at {clock(row['at'])}.")
        if sources["timeline"]["notes"]:
            parts.append(f"Sentient's Timeline noted a change for that contact at {clock(sources['timeline']['notes'][-1])}.")
        if receipt["conflict"]:
            parts.append("Recorder and the house ledger disagree about a change, so I left it out.")
        if sources["ledger"]["unmatched"]:
            parts.append("The house ledger has entries that Recorder couldn't verify.")
        coverage = sources["recorder"].get("coverage", {})
        limitations = set(coverage.get("limitations", ()))
        if coverage.get("quiet_in_records"):
            parts.append(f"Recorder shows no contact changes between {clock(receipt['from'])} and "
                         f"{clock(receipt['to'])}.")
        if limitations:
            if not parts:
                parts.append(UNVERIFIED)
            messages = (
                ({"recorder_unreadable"}, "I couldn't read the contact's Recorder history."),
                ({"recorder_run_started_late"}, "The current Recorder run started after the requested time began."),
                ({"no_start_state"}, "I couldn't establish the contact state at the start."),
                ({"unusable_contact_state", "unverified_transition"},
                 "Some reported contact states or transitions could not be verified."),
                ({"no_end_state", "current_state_mismatch"}, "The last retained state couldn't be verified."),
                ({"invalid_order", "read_limit"}, "The Recorder rows couldn't be checked in full."),
                ({"display_limit"}, "Only the latest verified changes are shown."),
            )
            parts.extend(message for keys, message in messages if keys & limitations)
    if not parts:
        return UNVERIFIED
    return " ".join([*parts, "These records don't establish complete coverage."])
