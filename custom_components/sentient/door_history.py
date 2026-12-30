"""Bounded, on-demand Recorder evidence for one named door contact."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from functools import partial
import json
import re
from types import SimpleNamespace

from homeassistant.helpers import area_registry, device_registry, entity_registry, floor_registry
from homeassistant.util import dt as dt_util

from .entity_names import text_aliases
from .evidence import visible_for_monitoring
from .llm_api import _entity_read_permission, _exposed
from .numeric import finite_float
from .request_evidence import privacy_stamp
from .voice_id import private_history
from .voice_locale import clean

COUNT = re.compile(r"how many times (?:did|has) (?:the )?([\w .'-]{1,64}?) open(?:ed)? today")
LAST = re.compile(r"when did (?:the )?([\w ']{1,64}?) (?:last open|open(?: last)?)")
MULTIPLE = re.compile(r"\b(?:and|or|then)\b")
CONTACT_CLASSES = {"door", "garage_door", "opening"}
WRAPPERS = {"group", "template", "universal", "switch_as_x"}
VALID = {"off", "on"}
LOOKBACK = timedelta(days=7)
MAX_ROWS = 4096
TIMEOUT = 1.5
NO_ACCESS = "I can only share door history for one exposed contact you have permission to read."
PRIVATE = "Door history stays private in guest mode and private rooms."
SIGNED_OUT = "Please sign in to Home Assistant to look up that history."


def history_origin(options, context, device_id=None, satellite_id=None, *, hass=None) -> bool:
    """Allow an account or explicitly opted-in, registered Assist hardware.

    Registry membership checks the route, not who's speaking. Never use it to
    grant control, and have each caller enforce private-room and guest policy.
    """
    if getattr(context, "user_id", None):
        return True
    if hass is None or not options.get("history_from_speakers") or not (device_id or satellite_id):
        return False
    entities = entity_registry.async_get(hass)
    devices = device_registry.async_get(hass)
    if satellite_id:
        entries = (entities.async_get(satellite_id),)
    else:
        entries = entity_registry.async_entries_for_device(entities, device_id)
    return any(entry is not None and entry.domain == "assist_satellite" and not entry.disabled_by
               and entry.device_id and devices.async_get(entry.device_id) is not None
               and (not device_id or entry.device_id == device_id)
               for entry in entries)


NO_SOURCE = "I couldn't verify that door's history from Home Assistant Recorder."
GAPS = "Part of the history is missing or unverified."


def requested(text: str) -> tuple[bool, str] | None:
    text = clean(text)
    for is_count, pattern in ((True, COUNT), (False, LAST)):
        if (match := pattern.fullmatch(text)) and not MULTIPLE.search(match[1]):
            return is_count, match[1]
    return None


def _label(value: str) -> str:
    return clean(value).removeprefix("the ")


def contact_target(hass, name: str, *, classes=CONTACT_CLASSES, label_key=_label):
    # Resolve collisions before filtering on permissions. A hidden duplicate
    # must never silently select another door, or expose the duplicate's name.
    if any(name == label_key(label)
           for item in (*area_registry.async_get(hass).async_list_areas(),
                        *floor_registry.async_get(hass).async_list_floors())
           for label in (item.name, *item.aliases)):
        return None
    registry = entity_registry.async_get(hass)
    found = None
    for state in hass.states.async_all():
        entry = registry.async_get(state.entity_id)
        aliases = text_aliases(hass, entry)
        if not any(name == label_key(label) for label in (state.name, state.entity_id, *aliases)):
            continue
        if found is not None:
            return None
        found = state, entry
    if found is None:
        return None
    state, entry = found
    if (state.domain != "binary_sensor" or state.attributes.get("device_class") not in classes
            or entry and (entry.disabled_by or entry.platform in WRAPPERS)
            or any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group", "assumed_state"))
            or not _exposed(hass, state.entity_id) or not visible_for_monitoring(state, True)):
        return None
    return state


@dataclass(frozen=True, slots=True)
class Observation:
    count: int
    latest: datetime | None
    gaps: bool
    usable: bool


def transitions(rows, start: datetime, through: datetime, current=None, *, outside_run: bool = False, limitations: set[str] | None = None):
    """Count adjacent usable closed→open changes only. The first row is a baseline."""
    previous = None
    before_window = False
    reasons = limitations if limitations is not None else set()
    if outside_run:
        reasons.add("recorder_run_started_late")
    if len(rows) > MAX_ROWS:
        reasons.add("read_limit")
    changes = []
    usable = False
    last_time = None
    for row in rows[:MAX_ROWS]:
        when = row.last_changed
        # Raw Recorder rows carry an actual observation time and distinguish a
        # change from an attribute-only record; older callers keep their existing
        # state-change semantics. Neither a lookback boundary nor a later
        # attribute update is an opening time.
        actual = getattr(row, "transition_evidence", None)
        seen = row.last_updated if actual is not None else when
        if (when.tzinfo is None or seen.tzinfo is None or seen > through or when > seen
                or (last_time is not None and seen < last_time)):
            previous = None
            reasons.add("invalid_order")
            continue
        last_time = seen
        # Recorder can return repeated/attribute-only rows. A restored or
        # unavailable state breaks the chain, including unknown→open recovery.
        good = (row.state in VALID and not row.attributes.get("restored")
                and not row.attributes.get("assumed_state"))
        if seen < start:
            before_window = good
        else:
            if not good:
                reasons.add("unusable_contact_state")
            elif previous is None:
                reasons.add("unverified_transition")
            if previous is not None and good and previous.state != row.state:
                if actual is False or when < start or when <= previous.last_changed:
                    reasons.add("unverified_transition")
                else:
                    changes.append((when, row.state))
        usable |= good
        previous = row if good else None
    if not before_window:
        reasons.add("no_start_state")
    if previous is None:
        reasons.add("no_end_state")
    elif current is not None and (current.state != previous.state
                                  or current.last_changed != previous.last_changed
                                  or current.attributes.get("restored")):
        reasons.add("current_state_mismatch")
    return changes, bool(reasons), usable


def observed(rows, start: datetime, through: datetime, current, *, outside_run: bool) -> Observation:
    changes, gaps, usable = transitions(rows, start, through, current, outside_run=outside_run)
    openings = [when for when, state in changes if state == "on"]
    return Observation(len(openings), openings[-1] if openings else None, gaps, usable)


def active_recorder(hass, entity):
    if "recorder" not in hass.config.components:
        return None
    from homeassistant.components.recorder import get_instance, is_entity_recorded

    try:
        recorder = get_instance(hass)
        if recorder.recording and recorder.enabled and is_entity_recorded(hass, entity):
            return recorder
    except (KeyError, RuntimeError):
        pass
    return None


def recorded_state_query(entity, run):
    """Mapped Recorder state/attribute query shared with strict route learning."""
    from sqlalchemy import select
    from homeassistant.components.recorder.db_schema import (
        SHARED_ATTR_OR_LEGACY_ATTRIBUTES, StateAttributes, States, StatesMeta,
    )

    return (select(States.state, States.last_changed_ts, States.last_updated_ts,
                   States.attributes_id, SHARED_ATTR_OR_LEGACY_ATTRIBUTES)
            .select_from(States)
            .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
            .outerjoin(StateAttributes, StateAttributes.attributes_id == States.attributes_id)
            .where(StatesMeta.entity_id == entity, States.last_updated_ts >= run.timestamp()))


def _read_actual_contacts(hass, entity, run, start, end):
    """Read a genuine prior observation and bounded updates in one read session.

    The HA history API rewrites a synthetic start state's timestamp. Instead
    retain the real last_changed/last_updated and never use attribute updates
    or ambiguous timestamps as a physical transition. Missing starts are
    partial evidence, not a reason to discard later provable crossings.
    """
    from homeassistant.components.recorder.db_schema import States
    from homeassistant.helpers.recorder import session_scope

    run_ts, start_ts, end_ts = run.timestamp(), start.timestamp(), end.timestamp()
    query = recorded_state_query(entity, run)
    with session_scope(hass=hass, read_only=True) as session:
        baseline = session.execute(query.where(States.last_updated_ts < start_ts)
                                   .order_by(States.last_updated_ts.desc(), States.state_id.desc()).limit(2)).all()
        updates = session.execute(query.where(States.last_updated_ts >= start_ts, States.last_updated_ts <= end_ts)
                                  .order_by(States.last_updated_ts, States.state_id).limit(MAX_ROWS + 1)).all()
    prior = baseline[:1] if baseline and (len(baseline) == 1
                                         or baseline[0].last_updated_ts != baseline[1].last_updated_ts) else []
    records = [*prior, *updates]
    counts = {}
    for row in records:
        counts[row.last_updated_ts] = counts.get(row.last_updated_ts, 0) + 1
    rows = []
    for row in records:
        updated = finite_float(row.last_updated_ts)
        changed = finite_float(row.last_changed_ts if row.last_changed_ts is not None else updated)
        if updated is None or changed is None or not run_ts <= updated <= end_ts:
            return None
        # A state first recorded after a Recorder reset but carrying an older
        # last_changed is not a trustworthy start or crossing in this run.
        attributed = json.loads(row.attributes) if row.attributes is not None else {}
        if not isinstance(attributed, dict):
            attributed = {}
        good = (run_ts <= changed <= updated and counts[row.last_updated_ts] == 1
                and (row.attributes_id is None or row.attributes is not None)
                and attributed.get("device_class") in CONTACT_CLASSES
                and not attributed.get("restored") and not attributed.get("assumed_state"))
        # Invalid evidence breaks adjacency without creating a new transition.
        # The timestamp remains an actual Recorder observation, never a query
        # boundary or an invented event.
        rows.append(SimpleNamespace(state=(row.state or "") if good else "unknown",
                                    last_changed=dt_util.utc_from_timestamp(changed if good else updated),
                                    last_updated=dt_util.utc_from_timestamp(updated),
                                    attributes=attributed if good else {},
                                    transition_evidence=bool(good and changed == updated)))
    return rows


async def read_contact_history(hass, recorder, entity, start, end, actual_prior=False):
    """Read one bounded slice; exact contact transitions can use a real prior row."""
    from homeassistant.components.recorder import history

    if actual_prior:
        run = recorder.recorder_runs_manager.recording_start
        if run is None:
            return None
        registry = entity_registry.async_get(hass)

        def current_binding():
            entry = registry.async_get(entity)
            return (entry.id, entry.unique_id, entry.platform, entry.config_entry_id,
                    entry.device_id, entry.created_at) if entry is not None else None

        binding = current_binding()
        # A known re-registration cannot borrow a previous entity's baseline,
        # even when its identifier and device class happen to be unchanged.
        if binding is not None:
            run = max(run, binding[-1])
        query = partial(_read_actual_contacts, hass, entity, run, start, end)
    else:
        # Retain the established semantics of motion and historical camera
        # sensor evidence, which use different source/registration windows.
        query = partial(history.state_changes_during_period, hass, start, end, entity,
                        limit=MAX_ROWS + 1, include_start_time_state=False)
    try:
        async with asyncio.timeout(TIMEOUT):
            result = await recorder.async_add_executor_job(query)
        if actual_prior:
            return result if current_binding() == binding else None
        return result.get(entity, ())
    except Exception:  # Recorder may be starting, disconnected or busy.
        return None


async def lookup(hass, rt, incoming, request: tuple[bool, str]) -> str:
    is_count, name = request
    options, stamp = rt.options, privacy_stamp(rt)
    context = incoming.context
    user_id = getattr(context, "user_id", None)

    def private():
        return (rt.options is not options or not options.get("instant_answers")
                or privacy_stamp(rt) != stamp
                or private_history(rt, incoming.device_id, satellite_id=getattr(incoming, "satellite_id", None)))

    if private():
        return PRIVATE
    def origin_allowed():
        return (getattr(context, "user_id", None) == user_id
                and history_origin(options, context, incoming.device_id, getattr(incoming, "satellite_id", None), hass=hass))

    if not origin_allowed():
        return SIGNED_OUT
    readable = await _entity_read_permission(hass, context)
    target = contact_target(hass, name)
    if private():
        return PRIVATE
    if not origin_allowed():
        return SIGNED_OUT
    if target is None or not readable(target.entity_id):
        return NO_ACCESS
    entity = target.entity_id
    if (recorder := active_recorder(hass, entity)) is None:
        return NO_SOURCE
    now = dt_util.utcnow()
    here = dt_util.as_local(now)
    day = dt_util.as_utc(datetime.combine(here.date(), time.min, tzinfo=here.tzinfo))
    run = recorder.recorder_runs_manager.recording_start
    lower = max(now - LOOKBACK, run)
    start = day if is_count else lower
    rows = await read_contact_history(hass, recorder, entity, lower, now, True)
    # A permission, target, or privacy change during a read invalidates it.
    readable = await _entity_read_permission(hass, context)
    current = contact_target(hass, name)
    if private():
        return PRIVATE
    if not origin_allowed():
        return SIGNED_OUT
    if current is None or current.entity_id != entity or not readable(entity):
        return NO_ACCESS
    if (rows is None or active_recorder(hass, entity) is not recorder
            or run != recorder.recorder_runs_manager.recording_start):
        return NO_SOURCE
    proof = observed(rows, start, now, current, outside_run=run >= day)
    if not proof.usable:
        return NO_SOURCE
    if is_count:
        if proof.count:
            unit = "opening" if proof.count == 1 else "openings"
            answer = f"Home Assistant recorded {proof.count} verified {unit} today."
        else:
            answer = "I couldn't verify any openings in today's Recorder history."
        return f"{answer} {GAPS}" if proof.gaps else f"{answer} That covers the records I could check."
    if proof.latest:
        local = dt_util.as_local(proof.latest)
        when = "today" if local.date() == here.date() else local.strftime("on %d %B")
        zone = local.strftime("%Z")
        answer = f"The latest opening I could verify was {when} at {local:%H:%M:%S} {zone}."
        return f"{answer} {GAPS}" if proof.gaps else answer
    return "I couldn't verify a last opening in the available Recorder history."
