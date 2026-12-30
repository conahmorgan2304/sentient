"""Local, read-only investigation plans for explicitly scoped household questions."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
import json
import math
import re
from statistics import median

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.recorder import get_instance
from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from . import automation_receipt, energy, meter_stats, room_heating_history as heating, scoped_history
from .const import CONF_EVIDENCE_INVESTIGATION
from .door_history import SIGNED_OUT, WRAPPERS, active_recorder, contact_target, history_origin
from .entity_names import text_aliases
from .evidence import visible_for_monitoring
from .llm_api import _entity_read_permission, _exposed, _runtime
from .presence import area_of
from .request_evidence import privacy_stamp
from .temperature import display_unit
from .voice_id import private_history
from .voice_locale import clean

PRIVATE = "Household investigations stay private for this request."
_CONTACT_COUNT = re.compile(
    r"how many times (?:did|has) (?:the )?([\w .'-]{1,64}?) (open(?:ed)?|close[ds]?|open and close) "
    r"(today|yesterday|in the last hour)"
)
_ELECTRICITY = re.compile(
    r"why (?:is|was) (?:our |the )?(?:electricity|energy|power) (?:use|usage) "
    r"(?:unusually high|so high|higher than usual) today"
)
_UNAVAILABLE = re.compile(r"why (?:is|was) (?:the )?([\w .'-]{1,64}?) unavailable(?: in the last hour)?")
_AUTOMATION = re.compile(
    r"why (?:didn't|did not) (?:the )?([\w ']{1,96}?) (?:automation )?run "
    r"(today|yesterday|in the last hour)"
)
_AUTOMATION_ACCESS = "Automation diagnosis requires a signed-in administrator, the review setting and an accessible automation."
_DIAGNOSTIC_DOMAINS = {"binary_sensor", "climate", "fan", "light", "sensor", "switch"}
_MAX_CONTACTS = 4
_MAX_METERS = 12


@dataclass(frozen=True, slots=True)
class Plan:
    kind: str
    subject: str
    window: str
    sources: tuple[str, ...]
    follow_up: tuple[str, ...] = ()
    transition: str = ""


def requested(text):
    question = clean(text)
    if (match := _AUTOMATION.fullmatch(question)):
        subject, window = match.groups()
        # An explicit automation qualifier (or entity ID) avoids capturing
        # ordinary questions such as why a washing machine did not run.
        if (subject.startswith("automation ") or f"{subject} automation run" in question) and not re.search(
                r"\b(?:and|or|then)\b", subject):
            return Plan("automation_diagnosis", subject, scoped_history.WINDOWS[window],
                        ("Current Home Assistant state", "Retained automation traces"))
    if match := _CONTACT_COUNT.fullmatch(question):
        name, action, window = match.groups()
        if not re.search(r"\b(?:and|or|then)\b", name):
            transition = "both" if action == "open and close" else "closed" if action.startswith("close") else "opened"
            return Plan("contact_count", name, scoped_history.WINDOWS[window],
                        ("Recorder contact", "Sentient ledger", "Sentient Timeline"), transition=transition)
    if (match := _UNAVAILABLE.fullmatch(question)) and not re.search(r"\b(?:and|or|then)\b", match[1]):
        return Plan("availability", match[1], "last_hour", ("Current Home Assistant state", "Recorder availability"))
    if _ELECTRICITY.fullmatch(question):
        return Plan("electricity", "electricity use", "today", ("Energy dashboard grid import",),
                    ("Energy dashboard device meters",))
    if (query := heating.requested(text)) and query[1] in ("this morning", "yesterday morning"):
        return Plan("cold_room", *query, ("Recorder room temperature", "Recorder thermostat"),
                    ("Recorder window contacts",))
    return None


@dataclass(frozen=True, slots=True)
class Source:
    name: str
    status: str
    detail: str


@dataclass(frozen=True, slots=True)
class Finding:
    report: str
    coverage: tuple[Source, ...]
    comparisons: tuple[str, ...]
    unknown: str

    def spoken(self):
        coverage = (f"{source.name}, {source.status}. {source.detail}" for source in self.coverage)
        return " ".join((self.report, *coverage, *self.comparisons, self.unknown))


def _permission(hass, rt, incoming, *, feature=CONF_EVIDENCE_INVESTIGATION, admin=False):
    """Recheck before delivering; none of these local summaries go to an LLM."""
    options, stamp = rt.options, privacy_stamp(rt)
    context = incoming.context
    user_id = context.user_id

    def private():
        return (_runtime(hass) is not rt or rt.options is not options or privacy_stamp(rt) != stamp
                or not options.get(feature) or not options.get("unified_evidence")
                or admin and not options.get("automation_review")
                or private_history(rt, incoming.device_id, satellite_id=incoming.satellite_id))

    async def check():
        if private():
            return None, PRIVATE
        user = await hass.auth.async_get_user(user_id) if user_id else None
        if private():
            return None, PRIVATE
        if context.user_id != user_id or user_id and not (user and user.is_active):
            return None, SIGNED_OUT
        if admin and not (user and user.is_active and user.is_admin):
            return None, _AUTOMATION_ACCESS
        if not user_id and not history_origin(options, context, incoming.device_id, incoming.satellite_id, hass=hass):
            return None, SIGNED_OUT  # a speaker the household hasn't allowed (history_from_speakers)
        # Use the same freshly fetched administrator for both checks; a
        # second await between these checks could lose an admin revocation.
        if admin:
            return lambda entity_id: bool(user.is_active and user.is_admin and user.permissions.check_entity(entity_id, POLICY_READ)), None
        readable = await _entity_read_permission(hass, context)
        return (None, PRIVATE) if private() or context.user_id != user_id else (readable, None)

    return check


async def async_investigate(hass, rt, incoming, plan, *, energy_bounds=None):
    permit = _permission(hass, rt, incoming, admin=plan.kind == "automation_diagnosis")
    readable, error = await permit()
    if error:
        return error
    if plan.kind == "automation_diagnosis":
        return await _automation_diagnosis(hass, rt, plan, permit, readable)
    if plan.kind == "contact_count":
        def visible_target():
            target = contact_target(hass, plan.subject)
            if target is not None and not heating._private_area(rt, area_of(hass, target.entity_id)):
                return target.entity_id

        target = visible_target()
        if target is None or not readable(target):
            return scoped_history.ACCESS
        receipt = await scoped_history.collect(hass, rt, incoming.context, incoming.device_id,
                                               "door", plan.subject, plan.window, satellite_id=incoming.satellite_id)
        fresh, error = await permit()
        if error:
            return error
        if visible_target() != target or not fresh(target):
            return scoped_history.ACCESS
        return receipt.get("error") or _count(plan, receipt)
    if plan.kind == "cold_room":
        return await _cold_room(hass, rt, plan, permit, readable)
    if plan.kind == "availability":
        return await _availability(hass, rt, plan, permit, readable)
    return await _electricity(hass, plan, permit, readable, bounds=energy_bounds)


def _automation_source(hass, rt, subject, readable):
    # Resolve before filtering: an inaccessible duplicate is still ambiguous.
    matches = [state for state in hass.states.async_all("automation")
               if subject in (clean(state.name).removeprefix("the "),
                              clean(state.entity_id),
                              clean(state.name).removeprefix("the ").removesuffix(" automation"))]
    if len(matches) != 1:
        return None
    state = matches[0]
    entry = entity_registry.async_get(hass).async_get(state.entity_id)
    if (entry is None or entry.disabled_by or entry.hidden_by or not readable(state.entity_id)
            or not _exposed(hass, state.entity_id) or not visible_for_monitoring(state, True)
            or heating._private_area(rt, area_of(hass, state.entity_id))):
        return None
    return state, entry.id


async def _automation_diagnosis(hass, rt, plan, permit, readable):
    found = _automation_source(hass, rt, plan.subject, readable)
    if found is None:
        return _AUTOMATION_ACCESS
    state, _ = found
    now = dt_util.utcnow()
    start, end = scoped_history.window_bounds(plan.window, now)
    item_id = state.attributes.get("id")
    unique = automation_receipt.unique_loaded(hass, item_id)
    # In-memory short metadata only. No config, conditions, action payloads,
    # raw errors or templates are read or handed to a model.
    trace = automation_receipt.sample(hass, item_id, start, end) if unique else None
    fresh, error = await permit()
    if error:
        return error
    if (_automation_source(hass, rt, plan.subject, fresh) != found
            or unique != automation_receipt.unique_loaded(hass, item_id)):
        return _AUTOMATION_ACCESS
    status = {"on": "enabled", "off": "disabled"}.get(state.state) if not state.attributes.get("restored") else None
    state_text = f"Home Assistant reports this automation is currently {status}." if status else (
        "Home Assistant cannot verify whether this automation is currently enabled.")
    # last_triggered is a latest observation, not the complete trigger history.
    last = automation_receipt._time(state.attributes.get("last_triggered")) if unique and status else None
    if last is None or last > now:
        trigger = "The latest trigger time is not verified."
    elif start <= last < end:
        trigger = f"Home Assistant records its latest trigger at {dt_util.as_local(last):%H:%M %Z}, within that window."
    else:
        trigger = "The latest recorded trigger time is outside that window."
    if trace and trace.get("status") == "observed":
        count = trace["terminal"]
        traces = f"The retained traces include {count} stopped runs: {trace['finished']} marked finished, {trace['errors']} with errors, and {trace['other']} other stopped outcomes."
        if trace.get("conditions_blocked"):
            blocked = trace["conditions_blocked"]
            traces += f" Home Assistant marks {blocked} run{'s' if blocked != 1 else ''} as blocked by conditions."
        if trace["unverified"]:
            traces += f" Trace metadata or outcomes not verified: {trace['unverified']}."
    else:
        traces = "No reliable stopped run trace is available for that window."
    window = f"From {dt_util.as_local(start):%d %B %H:%M %Z} to {dt_util.as_local(end):%d %B %H:%M %Z}."
    return Finding(f"{state_text} {window}", (), (trigger, traces),
                   "The current setting does not establish the historical setting. Retained traces can be incomplete; they do not establish missed triggers, why conditions failed or whether a device action succeeded.")


def _count(plan, receipt):
    sources = receipt["sources"]
    recorder = sources["recorder"]
    counts = recorder["counts"]
    labels = {"opened": "openings", "closed": "closings"}
    selected = labels if plan.transition == "both" else (plan.transition,)
    start, end = (scoped_history._timed(receipt[key]) for key in ("from", "to"))
    status = recorder["status"]
    limitations = recorder["coverage"]["limitations"]
    # Only the short event list is truncated. Totals use the whole bounded read.
    if set(limitations) <= {"display_limit"} and (recorder["available"] or recorder["coverage"]["quiet_in_records"]):
        status = "available"
    elif status not in ("unavailable", "unverified"):
        status = "partial"
    window = f"from {dt_util.as_local(start):%d %B %H:%M %Z} to {heating._clock(end)}."
    if status == "available" or any(counts[key] for key in selected):
        observed = " and ".join(f"{counts[key]} {labels[key]}" for key in selected)
        report = f"Recorder verified {observed} {window}"
    else:
        report = f"Recorder couldn't verify a count {window}"
    return Finding(report, (
        Source(plan.sources[0], status, "Restored and unavailable readings break the transition chain."),
        Source(plan.sources[1], sources["ledger"]["status"], "Ledger duplicates aren't counted again."),
        Source(plan.sources[2], sources["timeline"]["status"], "Timeline notes aren't verified transitions."),
    ), (), "Gaps or conflicting records can leave other transitions unverified." if status != "available" else "")


def availability_source(hass, rt, subject, readable):
    """Resolve all exact matches before applying visibility and permissions."""
    registry = entity_registry.async_get(hass)
    candidates = []
    for state in hass.states.async_all():
        entry = registry.async_get(state.entity_id)
        if any(subject == clean(label).removeprefix("the ")
               for label in (state.name, state.entity_id, *text_aliases(hass, entry))):
            candidates.append((state, entry))
    if len(candidates) != 1:
        return None
    state, entry = candidates[0]
    entity = state.entity_id
    if (state.domain not in _DIAGNOSTIC_DOMAINS or entry is None or entry.disabled_by or entry.hidden_by
            or entry.platform in WRAPPERS or not readable(entity) or not _exposed(hass, entity)
            or not visible_for_monitoring(state, True) or heating._private_area(rt, area_of(hass, entity))
            or any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group", "assumed_state"))):
        return None
    return heating.Source(entity, (entry.id, entry.unique_id, entry.platform, entry.config_entry_id, entry.device_id),
                          entry.created_at)


def availability_records(read, start, end):
    usable = [row for row in read.rows if start <= row.at < end and
              not (row.attrs.get("restored") or row.attrs.get("assumed_state"))]
    return {
        "unavailable": [row.at for row in usable if row.state == "unavailable"],
        "observed": [row.at for row in usable if heating._usable(row)],
    }


def unconfirmed_requests(entity, start, end, timeline):
    """Only typed unconfirmed requests for this exact device and half-open window."""
    for row in timeline.items if timeline is not None else ():
        if (row.get("entity_id") != entity or row.get("kind") != "health"
                or not isinstance(decision := row.get("decision"), dict)
                or decision.get("kind") != "request_evidence"):
            continue
        when = scoped_history._timed(row.get("time"))
        if when and start <= when < end:
            yield when, row


def request_anchor(row):
    # Store a digest rather than duplicating the private request text/metadata in
    # another store. A replacement row at the same timestamp cannot be used.
    value = {key: row.get(key) for key in ("time", "kind", "entity_id", "text", "detail", "decision")}
    return {"time": row["time"], "digest": sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()}


def availability_context(entity, start, end, records, timeline, offline=()):
    """Independent signals for the exact device only; no actor or raw action detail."""
    from .numeric import finite_float

    # Ledger rows can arrive from memory and storage, so de-duplicate exact
    # timestamps. They are attributed state changes, not proven service calls.
    attributed = set()
    for row in records or ():
        stamp = finite_float(row.get("ts"))
        if (row.get("entity") == entity and stamp is not None
                and start.timestamp() <= stamp < end.timestamp()
                and row.get("cause") in ("sentient", "automation", "script", "person", "home_assistant")
                and row.get("old") != row.get("new")):
            attributed.add(stamp)
    if records is None:
        text = " House ledger was unavailable."
    else:
        text = f" House ledger retained {len(attributed)} attributed change timestamps."
    requests = list(unconfirmed_requests(entity, start, end, timeline))
    failed = {when for when, _ in requests}
    anchor = None
    if failed:
        newest = max(failed)
        latest = [row for when, row in requests if when == newest]
        if len(latest) == 1:  # a timestamp shared by several requests is not an exact anchor
            anchor = request_anchor(latest[0])
    if timeline is None:
        text += " Sentient Timeline was unavailable."
    else:
        text += f" Sentient Timeline retained {len(failed)} unconfirmed request timestamps."
        if failed:
            text += f" Latest at {heating._clock(max(failed))}."
    if offline:
        near = sum(any(abs((when - gap).total_seconds()) <= 300 for gap in offline) for when in failed)
        text += f" {near} unconfirmed request timestamps were within five minutes of an unavailable report."
    return text + " Missing records do not prove no requests were made, and timing cannot establish the cause of an outage.", anchor


async def _availability(hass, rt, plan, permit, readable):
    source = availability_source(hass, rt, plan.subject, readable)
    if source is None:
        return scoped_history.ACCESS
    start, end = scoped_history.window_bounds(plan.window, dt_util.utcnow())
    read = await heating._read(hass, source, start, end)
    readable, error = await permit()
    if error:
        return error
    if availability_source(hass, rt, plan.subject, readable) != source:
        return scoped_history.ACCESS
    state = hass.states.get(source.entity)
    read = heating._recheck(hass, source.entity, read)
    records = availability_records(read, start, end)
    if state.state == "unavailable":
        current = "Home Assistant currently reports the device as unavailable."
    elif state.state == "unknown" or state.attributes.get("restored"):
        current = "Home Assistant can't establish the device's current availability."
    else:
        current = "Home Assistant currently has a usable device state."
    detail = "No usable availability records were found in the last hour."
    if offline := records["unavailable"]:
        detail = f"The latest unavailable report in that hour was at {heating._clock(offline[-1])}."
    if online := records["observed"]:
        detail += f" The latest usable reading in that hour was at {heating._clock(online[-1])}."
    return Finding(
        f"I checked the last hour through {heating._clock(end)}.",
        (Source(plan.sources[0], "available", current),
         Source(plan.sources[1], "partial" if offline or online else "unavailable", detail)),
        ("A device disconnect and a problem in the integration could both produce an unavailable report.",),
        "Recorder alone cannot distinguish those explanations or establish continuous availability.",
    )


def _window_contacts(hass, room, readable):
    """Only current room assignments, with bounded distinct physical contacts."""
    registry = entity_registry.async_get(hass)
    found = []
    for state in hass.states.async_all("binary_sensor"):
        if state.attributes.get("device_class") not in {"window", "opening"} or area_of(hass, state.entity_id) != room.area:
            continue
        entry = registry.async_get(state.entity_id)
        if (entry is None or entry.disabled_by or entry.hidden_by or entry.platform in WRAPPERS
                or not readable(state.entity_id) or not _exposed(hass, state.entity_id)
                or not visible_for_monitoring(state, True)
                or any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group", "assumed_state"))):
            return ()
        found.append(heating.Source(state.entity_id, (entry.id, entry.unique_id, entry.platform,
                                                    entry.config_entry_id, entry.device_id), entry.created_at))
        if len(found) > _MAX_CONTACTS:
            return ()
    return tuple(found)


async def _cold_room(hass, rt, plan, permit, readable):
    room = heating._room(hass, rt, plan.subject, readable)
    if room is None:
        return heating.ACCESS
    start, end = heating.window_bounds(plan.window, dt_util.utcnow())
    if start >= end:
        return "There is no elapsed time in that morning window yet."
    targets = (room.thermostat, room.temperature) if room.temperature else (room.thermostat,)
    reads = await asyncio.gather(*(heating._read(hass, target, start, end) for target in targets))
    readable, error = await permit()
    if error:
        return error
    if heating._room(hass, rt, plan.subject, readable) != room:
        return heating.ACCESS

    # HVAC reports alone cannot distinguish heat delivery from a competing
    # explanation such as extra heat loss. Follow up only if we found usable
    # reports to compare and the cause is still open.
    contacts = _window_contacts(hass, room, readable) if any(
        heating._usable(row) for result in reads for row in result.rows
    ) else ()
    contact_reads = await asyncio.gather(*(heating._read(hass, source, start, end) for source in contacts))
    readable, error = await permit()
    if error:
        return error
    if heating._room(hass, rt, plan.subject, readable) != room:
        return heating.ACCESS
    if contacts and _window_contacts(hass, room, readable) != contacts:
        contact_reads = ()
    thermostat, *temperature = [heating._recheck(hass, target.entity, result)
                                 for target, result in zip(targets, reads)]
    heat_detail = heating._thermostat(thermostat, start, end)
    temp_detail = (heating._temperatures(temperature[0], start, end, display_unit(hass, rt.options))
                   if temperature else "Choose a Home Assistant area temperature sensor to check room readings.")
    window_reads = [heating._recheck(hass, source.entity, result) for source, result in zip(contacts, contact_reads)]
    window_rows = [row for result in window_reads for row in result.rows if heating._usable(row)
                   and row.attrs.get("device_class") in {"window", "opening"} and row.state in {"on", "off"}]
    openings = [row.at for row in window_rows if row.state == "on"]
    if openings:
        contact_evidence = Source(plan.follow_up[0], "partial",
                                  f"A currently assigned contact reported open at {heating._clock(max(openings))}. "
                                  "An open report cannot establish how long it was open.")
    else:
        contact_evidence = Source(plan.follow_up[0], "partial" if window_rows else "unavailable",
                                  "No usable open report was found. Closed samples cannot rule out an opening between reports.")
    def status(detail, read):
        if read is None or not read.rows:
            return "unavailable"
        if "sparse or stale" in detail:
            return "stale or sparse"
        if read.issue or "Some rows" in detail or "No usable observations" in detail:
            return "partial"
        return "available"

    return Finding(
        f"I checked {plan.window} from {heating._clock(start)} to {heating._clock(end)}.",
        (Source(plan.sources[0], status(temp_detail, temperature[0] if temperature else None), temp_detail),
         Source(plan.sources[1], status(heat_detail, thermostat), heat_detail), contact_evidence),
        ("Heating being off or not delivering enough heat and extra heat loss are possible explanations. "
         "The thermostat reports its mode and action, while the contact reports its own state.",),
        "I can't establish the cause or a past schedule from those reports.",
    )


def _buckets(rows, bounds):
    """Require each expected hourly bucket, with no duplicate or negative changes."""
    expected = set(bounds)
    values = {}
    invalid = set()
    for row in rows:
        at = meter_stats.row_start(row)
        at = dt_util.as_utc(at) if at else None
        if at not in expected:
            continue
        change = meter_stats.row_change(row)
        if at in values or change is None or change < 0:
            invalid.add(at)
        else:
            values[at] = change
    for at in invalid:
        values.pop(at, None)
    return values


def _energy_windows(now):
    local = dt_util.as_local(now)
    hour = timedelta(hours=1)
    def ceil_hour(stamp):
        return dt_util.utc_from_timestamp(math.ceil(stamp.timestamp() / 3600) * 3600)

    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    end = dt_util.utc_from_timestamp(math.floor(now.timestamp() / 3600) * 3600)
    count = int((end - ceil_hour(midnight)) / hour)
    # Statistics buckets are absolute hours. Compare equal elapsed windows,
    # omitting partial buckets and never borrowing hours from another day.
    windows = []
    for days in range(energy.DAYS + 1):
        day = midnight - timedelta(days=days)
        start = ceil_hour(day)
        following = dt_util.as_utc(day + timedelta(days=1))
        windows.append(tuple(start + n * hour for n in range(count) if start + (n + 1) * hour <= following))
    return windows, end


def _compare_energy(rows, meters, windows):
    expected = [at for window in windows for at in window]
    buckets = [_buckets(rows.get(meter, []), expected) for meter in sorted(meters)]
    totals = [sum(series[at] for at in window for series in buckets)
              if len(window) == len(windows[0]) and all(at in series for at in window for series in buckets)
              else None for window in windows]
    baseline = [total for total in totals[1:] if total is not None]
    return totals[0], median(baseline) if len(baseline) >= 3 else None, len(baseline)


async def _energy_rows(hass, meters, start, end):
    from homeassistant.components.recorder.statistics import get_metadata, statistics_during_period

    def fetch():
        metadata = get_metadata(hass, statistic_ids=meters)
        valid = {meter for meter, (_, meta) in metadata.items() if meta.get("has_sum")
                 and (meta.get("unit_of_measurement") == "kWh" or meta.get("unit_class") == "energy")}
        return (statistics_during_period(hass, start, end, valid, "hour", {"energy": "kWh"}, {"change"})
                if valid else {})

    try:
        async with asyncio.timeout(2):
            return await get_instance(hass).async_add_executor_job(fetch)
    except Exception:  # Recorder may be absent or shutting down
        return {}


def _meters_allowed(hass, meters, readable):
    return {meter for meter in meters if active_recorder(hass, meter) is not None and readable(meter)
            and _exposed(hass, meter) and (state := hass.states.get(meter)) is not None
            and visible_for_monitoring(state, True)}


async def _electricity(hass, plan, permit, readable, *, bounds=None):
    try:
        async with asyncio.timeout(2):
            prefs = await energy._prefs(hass)
    except TimeoutError:
        prefs = {}
    grid = energy._grid(prefs)
    if bounds is None:
        windows, end = _energy_windows(dt_util.utcnow())
        interval = "today"
        reference = "comparable days"
    else:
        begin, end = bounds
        hour = timedelta(hours=1)
        count = (end - begin) // hour
        if not (0 < count <= 12 and begin.replace(minute=0, second=0, microsecond=0) == begin
                and begin + count * hour == end <= dt_util.utcnow()):
            return Finding("I couldn't verify a grid-import comparison for that interval.",
                           (Source(plan.sources[0], "unavailable", "It needs a completed whole-hour window."),), (), "")
        windows = [tuple(begin + offset * hour - timedelta(days=day) for offset in range(count))
                   for day in range(energy.DAYS + 1)]
        interval = f"from {dt_util.as_local(begin):%d %B %H:%M %Z} to {dt_util.as_local(end):%d %B %H:%M %Z}"
        reference = "earlier windows covering the same UTC hours"
    unknown = "Electricity imports alone cannot distinguish higher demand from lower local generation or battery changes."
    if (not energy.enabled(hass) or not grid or len(grid) > _MAX_METERS
            or _meters_allowed(hass, grid, readable) != grid or not windows[0]):
        return Finding(f"I couldn't verify a grid-import comparison {interval}.",
                       (Source(plan.sources[0], "unavailable", "It needs a completed hour and authorised, recorded grid meters."),),
                       (), unknown)
    start = min(window[0] for window in windows if window)
    rows = await _energy_rows(hass, grid, start, end)
    readable, error = await permit()
    if error:
        return error
    if _meters_allowed(hass, grid, readable) != grid:
        return PRIVATE
    imported, baseline, days = _compare_energy(rows, grid, windows)
    if imported is None or baseline is None:
        detail = (f"I found {days} complete comparison days. This needs complete readings today and at least three comparable days."
                  if bounds is None else
                  f"I found {days} complete {reference}. The requested window and at least three earlier windows need complete readings.")
        return Finding(f"I couldn't verify whether imports were unusual {interval}.",
                       (Source(plan.sources[0], "partial" if rows else "unavailable", detail),), (), unknown)
    unusual = imported >= energy.MIN_KWH and imported >= energy.UNUSUAL * max(baseline, 0.05)
    observed = f"by {heating._clock(end)}" if bounds is None else interval
    sources = [Source(plan.sources[0], "available",
                      f"The meter recorded {imported:.2f} kWh {observed} versus a median of {baseline:.2f} kWh "
                      f"over {days} {reference}.")]
    comparisons = []
    if unusual and bounds is None:
        devices = energy._devices(prefs, hass)
        eligible = _meters_allowed(hass, devices.keys() - grid, readable)
        chosen = sorted(eligible)[:_MAX_METERS - len(grid)]
        device_rows = await _energy_rows(hass, set(chosen), start, end) if chosen else {}
        readable, error = await permit()
        if error:
            return error
        if _meters_allowed(hass, grid, readable) != grid:
            return PRIVATE
        complete = 0
        excess = []
        for meter in _meters_allowed(hass, chosen, readable):
            amount, usual, compared = _compare_energy(device_rows, {meter}, windows)
            if amount is not None and usual is not None:
                complete += 1
                if amount - usual >= energy.MIN_KWH:
                    excess.append((amount - usual, meter, compared))
        sources.append(Source(plan.follow_up[0], "partial" if complete else "unavailable",
                              f"{complete} of {len(devices.keys() - grid)} configured device meters had a usable comparison."))
        for extra, meter, compared in sorted(excess, reverse=True)[:2]:
            comparisons.append(f"{devices[meter]} recorded {extra:.2f} kWh above its median over {compared} comparable days. "
                               "It may contribute to the change. Device meters can overlap.")
    report = ("Today's grid imports" if bounds is None else "Grid imports in the requested window")
    report += " were unusually high." if unusual else " didn't meet the unusual-use threshold."
    return Finding(report, tuple(sources), tuple(comparisons), unknown)
