"""On-demand entry investigation from an explicitly paired contact and camera."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import re

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from .cognitive_coordinator import ENTRY_FIRST_SECONDS, opening_precedes_detection
from .const import CONF_ENTRY_INVESTIGATION_CAMERA, CONF_ENTRY_INVESTIGATION_CONTACT, CONF_IGNORE_CAMERAS, CONF_UNIFIED_EVIDENCE
from .door_history import LOOKBACK, MAX_ROWS, active_recorder, contact_target, read_contact_history, transitions
from .evidence import visible_for_monitoring
from .llm_api import _exposed
from .numeric import finite_float
from .request_evidence import privacy_stamp
from .rewind import named_frigate_camera
from .scoped_history import WINDOWS, camera_history_available, ledger_rows, retained_camera_rows, window_bounds
from .voice_id import private_history
from .voice_locale import clean

_QUERY = re.compile(
    r"did (?:someone|anyone) (?:come in|enter) through (?:the )?([\w ']{1,64}?) (today|yesterday|in the last hour)"
)
_MULTIPLE = re.compile(r"\b(?:and|or|then)\b")
_MAX_SIGNALS = 80
_NEARBY = timedelta(seconds=ENTRY_FIRST_SECONDS)
DENIED = "I can only check the configured entry for a signed-in administrator with access to both sources."
PRIVATE = "Entry investigations stay private in guest mode and private rooms."
UNVERIFIED = "The available evidence doesn't establish whether anyone came through the entry."


@dataclass(frozen=True, slots=True)
class Detection:
    start: datetime
    end: datetime | None


def requested(text):
    if (match := _QUERY.fullmatch(clean(text))) and not _MULTIPLE.search(match[1]):
        return match[1], WINDOWS[match[2]]
    return None


def configured(options):
    contact = options.get(CONF_ENTRY_INVESTIGATION_CONTACT)
    camera = options.get(CONF_ENTRY_INVESTIGATION_CAMERA)
    if (options.get(CONF_UNIFIED_EVIDENCE) and isinstance(contact, str) and contact.startswith("binary_sensor.")
            and isinstance(camera, str) and camera.startswith("camera.")):
        return contact, camera
    return None


def timing(openings, detections, overlapping=()):
    """Compare time order without assigning a route, direction, or person to an observation."""
    possible = [(opened, index) for opened in openings for index, seen in enumerate(detections)
                if opened < seen.start and opening_precedes_detection(opened, seen.start)]
    if len(possible) > 1:
        return "ambiguous", None, None
    if possible:
        opened, selected = possible[0]
        seen = detections[selected]
        # Keep distinct detector records distinct, even at the same instant.
        # An earlier detection spanning the opening may be a separate presence.
        competing_camera = any(
            i != selected and other.start <= opened + _NEARBY
            and (other.end or opened) >= opened - _NEARBY
            for i, other in enumerate(detections)
        )
        competing_contact = any(other != opened and abs(other - seen.start) <= _NEARBY for other in openings)
        if competing_camera or competing_contact:
            return "ambiguous", None, None
        if any((other.end or opened) >= opened - _NEARBY for other in overlapping):
            return "boundary_overlap", None, None
        return "compatible", opened, seen.start
    reversed_pairs = [(opened, seen.start) for opened in openings for seen in detections
                      if seen.start <= opened <= seen.start + _NEARBY]
    if reversed_pairs:
        opened, seen = max(reversed_pairs)
        return "reverse", opened, seen
    return "insufficient", None, None


def _permitted(hass, user, source, name, options):
    contact, camera = source
    target = contact_target(hass, name)
    if target is None or target.entity_id != contact:
        return None
    view = named_frigate_camera(hass, clean(camera))
    if (view is None or view.entity_id != camera or camera in (options.get(CONF_IGNORE_CAMERAS) or ())
            or not _exposed(hass, camera) or not visible_for_monitoring(view, True)
            or not all(user.permissions.check_entity(entity, POLICY_READ) for entity in source)):
        return None
    registry = entity_registry.async_get(hass)
    sensor, camera_entry = registry.async_get(contact), registry.async_get(camera)
    # A camera-derived contact would count a camera observation twice.
    if (sensor is None or camera_entry is None or sensor.platform == camera_entry.platform
            or (sensor.device_id is not None and sensor.device_id == camera_entry.device_id)):
        return None
    return target


def _admin(user):
    return user is not None and user.is_active and user.is_admin and not user.system_generated


def _alternate(rows, contact, start, end):
    """The ledger describes the same physical contact and cannot corroborate it independently."""
    stamps = {}
    for row in rows or ():
        if row.get("entity") != contact or (stamp := finite_float(row.get("ts"))) is None:
            continue
        if start.timestamp() <= stamp < end.timestamp():
            stamps.setdefault(stamp, set()).add((row.get("old"), row.get("new")))
    return dt_util.utc_from_timestamp(max(found)) if (
        found := [stamp for stamp, changes in stamps.items() if changes == {("off", "on")}]
    ) else None


def _person_records(events, camera, start, end):
    detections, overlapping = [], []
    boundary = start.timestamp()
    # Inspect one nearby interval before the requested window for competing
    # activity only. Those starts never become observations or candidate pairs.
    for stamp, row in retained_camera_rows(events, camera, start - _NEARBY, end):
        if row.get("label") != "person":
            continue
        stopped = finite_float(row.get("end"))
        finish = dt_util.utc_from_timestamp(stopped) if stopped is not None and stamp <= stopped <= end.timestamp() else None
        person = Detection(dt_util.utc_from_timestamp(stamp), finish)
        if stamp >= boundary:
            detections.append(person)
        elif finish is None or finish > start:
            overlapping.append(person)
        if len(detections) + len(overlapping) > _MAX_SIGNALS:
            break
    return detections, overlapping


async def lookup(hass, rt, incoming, request):
    options, stamp = rt.options, privacy_stamp(rt)
    pair = configured(options)
    user_id = incoming.context.user_id
    name, window = request

    def private():
        return (rt.options is not options or configured(rt.options) != pair
                or privacy_stamp(rt) != stamp or private_history(rt, incoming.device_id))

    if private():
        return PRIVATE
    if not user_id or pair is None:
        return DENIED
    user = await hass.auth.async_get_user(user_id)
    if not _admin(user) or private() or _permitted(hass, user, pair, name, options) is None:
        return PRIVATE if private() else DENIED

    contact, camera = pair
    events = rt.security_events
    event_stamp = events.stamp()
    now = dt_util.utcnow()
    start, end = window_bounds(window, now)
    recorder = active_recorder(hass, contact)
    rows = None
    run = None
    if recorder is not None:
        run = recorder.recorder_runs_manager.recording_start
        begin = max(run, end - LOOKBACK)
        if begin < end:
            rows = await read_contact_history(hass, recorder, contact, begin, end, True)
    if private():
        return PRIVATE
    user = await hass.auth.async_get_user(user_id)
    current = _permitted(hass, user, pair, name, options) if _admin(user) else None
    if private() or current is None:
        return PRIVATE if private() else DENIED
    if (rows is not None and (active_recorder(hass, contact) is not recorder
                             or recorder.recorder_runs_manager.recording_start != run)):
        rows = None
    openings = []
    contact_gaps = True
    if rows is not None:
        changes, contact_gaps, _ = transitions(
            rows, start, end, current if end == now else None, outside_run=run > start,
        )
        openings = [when for when, state in changes if state == "on" and start <= when < end]

    alternate = None
    if not openings:
        ledger = getattr(getattr(rt, "brain", None), "ledger", None)
        if ledger is not None and ledger.enabled:
            stored = await ledger_rows(ledger, contact, start.timestamp(), end.timestamp())
            user = await hass.auth.async_get_user(user_id)
            if private():
                return PRIVATE
            if not _admin(user) or _permitted(hass, user, pair, name, options) is None:
                return DENIED
            if ledger.enabled and getattr(getattr(rt, "brain", None), "ledger", None) is ledger:
                alternate = _alternate(stored, contact, start, end)

    records, overlapping = [], []
    if rt.security_events is events and events.stamp() == event_stamp and camera_history_available(events, camera):
        records, overlapping = _person_records(events, camera, start, end)
    clipped = (len(openings) > _MAX_SIGNALS or len(records) + len(overlapping) > _MAX_SIGNALS
               or rows is not None and len(rows) > MAX_ROWS)
    return _spoken(openings, records, alternate, clipped, contact_gaps, overlapping)


def _spoken(openings, detections, alternate, clipped, contact_gaps, overlapping):
    def clock(when):
        return dt_util.as_local(when).strftime("%H:%M:%S %Z")

    assessment, opened, seen = ("insufficient", None, None) if clipped else timing(openings, detections, overlapping)
    if contact_gaps and assessment == "compatible":
        assessment, opened, seen = "insufficient", None, None
    parts = []
    if openings:
        parts.append(f"Recorder shows the contact opened at {clock(opened or max(openings))}.")
    elif alternate is not None:
        parts.append(f"The house ledger noted a possible opening at {clock(alternate)}, without Recorder verification.")
    else:
        parts.append("I couldn't verify a contact opening in the available history.")
    if detections:
        parts.append(f"The retained camera record shows a person detection at {clock(seen or max(r.start for r in detections))}.")
    else:
        parts.append("I couldn't verify a person detection in the available camera record.")
    if contact_gaps:
        parts.append("Recorder's contact history is incomplete for this window.")
    if assessment == "compatible":
        parts.append("That order could fit an entry, but timing can't establish passage, direction or identity.")
    elif assessment == "ambiguous":
        parts.append("Several nearby observations could fit different sequences. I can't link them to an entry.")
    elif assessment == "boundary_overlap":
        parts.append("An earlier camera detection may overlap the requested window, so I can't link these observations.")
    elif assessment == "reverse":
        parts.append("A detection preceded or coincided with an opening. That timing doesn't support an entry sequence.")
    elif clipped:
        parts.append("I couldn't compare the whole window within the lookup limit.")
    parts.append(UNVERIFIED)
    return " ".join(parts)
