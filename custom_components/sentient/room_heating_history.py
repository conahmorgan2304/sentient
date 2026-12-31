"""On-demand, sampled Recorder evidence about one explicitly configured heating zone."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, time, timedelta
import json
import re

from homeassistant.helpers import area_registry, entity_registry, floor_registry
from homeassistant.util import dt as dt_util

from .const import CONF_HEATING_ENTITIES, CONF_OUTDOOR_AREAS, CONF_ROOM_HEATING_HISTORY
from .door_history import SIGNED_OUT, WRAPPERS, active_recorder, history_origin
from .evidence import visible_for_monitoring
from .heating import WARMING_STALE
from .llm_api import _entity_read_permission, _exposed
from .numeric import finite_float
from .presence import area_of
from .request_evidence import privacy_stamp
from .temperature import CELSIUS, FAHRENHEIT, display_unit, from_celsius, to_celsius
from .voice_id import private_history
from .voice_locale import clean

_QUERY = re.compile(r"why was (?:the )?([\w ']{1,64}?) (?:cold|too cold|chilly) (this morning|yesterday morning)")
_QUERY_ROOM_LAST = re.compile(r"why was it (?:so |too |very |really )?(?:cold|chilly) in (?:the )?([\w ']{1,64}?) "
                             r"(this morning|yesterday morning)")
_COMPARE_WINDOW = "this morning versus yesterday morning"
_COMPARE = re.compile(
    r"(?:why did (?:the )?([\w ']{1,64}?) heating come on (?:earlier|later) than yesterday"
    r"|compare (?:the )?([\w ']{1,64}?) heating (?:this morning (?:with|to|versus) yesterday morning|today (?:with|to|versus) yesterday))"
)
_MULTIPLE = re.compile(r"\b(?:and|or|then)\b")
_UNNAMED = {"here", "there", "it", "room", "this room", "that room", "house", "every room"}
MAX_ROWS = 2048  # per source, one bounded morning; never silently truncate observations
TIMEOUT = 1.5
PRIVATE = "Room heating history stays private in guest mode and private rooms."
ACCESS = "Choose one named room with a single configured thermostat you have permission to read."
_UNIT_NOTE = "The historical thermostat temperature unit is not verified, so I haven't stated absolute setpoints."
# These are observations of reports, not interpolated intervals or physical measurements of heat delivery.
LIMITATION = ("These are retained reports, not complete coverage or proof of why the room was cold. "
              "Heat mode and setpoints do not measure runtime. Contacts and past schedules were not checked.")


def requested(text):
    cleaned = clean(text)
    if match := _COMPARE.fullmatch(cleaned):
        name = (match[1] or match[2]).strip()
        if name != "the" and name not in _UNNAMED and not _MULTIPLE.search(name):
            return name, _COMPARE_WINDOW
    match = _QUERY.fullmatch(cleaned) or _QUERY_ROOM_LAST.fullmatch(cleaned)
    if match and match[1] not in _UNNAMED and not _MULTIPLE.search(match[1]):
        return match[1], match[2]
    return None


_UNNAMED_COMPARE = re.compile(r"why did (?:the )?heating come on (?:earlier|later) than yesterday")
_FEELING = re.compile(r"why(?: (?:was|is|were|has been|has)|'s) (?:the |my )?([\w ']{1,64}?) (?:been )?"
                      r"(?:so |too |really |very )?"
                      r"(?:cold|chilly|freezing)\b[\w ']{0,40}")
INCOMPLETE = ("I can check why one named room was cold this morning or yesterday morning. "
              "Ask, for example, “Why was the living room cold this morning?”")


def incomplete(hass, text):
    """A heating 'why' question the exact lookup can't take: no named room, or a different time.

    The voice model has no tool in this path and guessed a schedule from memory, so say what can be checked.
    Only phrasings about a room or the whole house qualify; "why is the oven hot?" is left to the voice."""
    if _UNNAMED_COMPARE.fullmatch(clean(text)):
        return True
    if requested(text) is not None or not (match := _FEELING.fullmatch(clean(text))):
        return False
    subject = match[1].removeprefix("the ")
    return subject in _UNNAMED or _named_area(hass, subject) is not None


def window_bounds(window, now):
    """Midnight to midday in HA's local zone, never beyond now."""
    local = dt_util.as_local(now)
    day = local.date() - timedelta(days=1 if window == "yesterday morning" else 0)
    start = dt_util.as_utc(datetime.combine(day, time.min, local.tzinfo))
    noon = dt_util.as_utc(datetime.combine(day, time(12), local.tzinfo))
    return start, min(noon, now)


def _paired_windows(now):
    today = window_bounds("this morning", now)
    # Use the same elapsed *local clock* portion of each morning, never the
    # whole of yesterday just because its data is available. If today's cutoff
    # falls in a repeated DST hour, don't include yesterday's later wall times.
    local_end = dt_util.as_local(today[1])
    yesterday = local_end.date() - timedelta(days=1)
    previous = tuple(dt_util.as_utc(datetime.combine(yesterday, at, local_end.tzinfo))
                     for at in (time.min, local_end.time()))
    return today, previous


def _first_reported_heating(read):
    return next((row.at for row in read.rows
                 if _usable(row) and row.state in ("heat", "heat_cool", "auto")
                 and row.attrs.get("hvac_action") == "heating"), None)


def _named_area(hass, name, *, label_key=None, temperature_subject=False):
    def matches(item):
        return any((label_key(label) if label_key else clean(label).removeprefix("the ")) == name
                   for label in (item.name, *item.aliases))
    if any(matches(floor) for floor in floor_registry.async_get(hass).async_list_floors()):
        return None
    rooms = [area for area in area_registry.async_get(hass).async_list_areas() if matches(area)]
    # History tools sometimes put the measurement in the subject. Only remove
    # the explicit suffix if the full label matches no area or floor at all;
    # a private, ambiguous or unavailable exact room is not a fallback.
    if not rooms and temperature_subject and name.endswith(" temperature"):
        return _named_area(hass, name.removesuffix(" temperature"), label_key=label_key)
    return rooms[0] if len(rooms) == 1 else None


def _private_area(rt, area):
    profiles = getattr(rt, "profiles", None)
    return bool(profiles is not None and (profiles.for_area(area) or {}).get("private"))


@dataclass(frozen=True, slots=True)
class Source:
    entity: str
    # Bind the read to the registry entry, not merely a reusable entity-id string.
    binding: tuple
    registered_at: datetime


def _source(hass, entity, domain, readable, *, sensor_class="temperature"):
    entry = entity_registry.async_get(hass).async_get(entity)
    state = hass.states.get(entity)
    if (entry is None or entry.disabled_by or entry.hidden_by or entry.platform in WRAPPERS
            or state is None or state.domain != domain
            or any(state.attributes.get(k) for k in ("entity_id", "group_members", "is_group", "assumed_state"))
            or (domain == "sensor" and state.attributes.get("device_class") != sensor_class)
            or not readable(entity) or not _exposed(hass, entity) or not visible_for_monitoring(state, True)):
        return None
    return Source(entity, (entry.id, entry.unique_id, entry.platform, entry.config_entry_id, entry.device_id),
                  entry.created_at)


@dataclass(frozen=True, slots=True)
class Room:
    area: str
    thermostat: Source
    temperature: Source | None
    # Set only when the room has no zone of its own: where the one central thermostat is, and the room's own heater.
    central: str | None = None
    heater: Source | None = None


def _central_room(hass, rt, name, readable):
    """A room without its own zone, in a house with one configured thermostat for all of it."""
    area = _named_area(hass, name)
    configured = rt.options.get(CONF_HEATING_ENTITIES)
    if (area is None or _private_area(rt, area.id) or area.id in (rt.options.get(CONF_OUTDOOR_AREAS) or ())
            or not isinstance(configured, (list, tuple)) or not all(isinstance(eid, str) for eid in configured)
            or len(set(configured)) != 1 or any(area_of(hass, eid) == area.id for eid in configured)):
        return None
    where = area_registry.async_get(hass).async_get_area(area_of(hass, configured[0]) or "")
    if where is None or _private_area(rt, where.id):
        return None
    thermostat = _source(hass, configured[0], "climate", readable)
    if thermostat is None:
        return None
    # Count before filtering permissions, so a hidden second heater doesn't make the other look like the only one.
    own = [entry.entity_id for entry in entity_registry.async_get(hass).entities.values()
           if entry.domain == "climate" and area_of(hass, entry.entity_id) == area.id]
    heater = _source(hass, own[0], "climate", readable) if len(own) == 1 else None
    return Room(area.id, thermostat, _room_temperature(hass, area, readable), where.name, heater)


def _room(hass, rt, name, readable):
    area = _named_area(hass, name)
    if area is None or _private_area(rt, area.id):
        return None
    # A configured heating zone is the explicit thermostat choice. Resolve
    # ambiguity before filtering permissions so a hidden second zone is not
    # silently dropped. Never fall back to all climate devices.
    configured = rt.options.get(CONF_HEATING_ENTITIES) or ()
    if not isinstance(configured, (list, tuple)) or not all(isinstance(eid, str) for eid in configured):
        return None
    candidates = {eid for eid in configured if area_of(hass, eid) == area.id}
    if len(candidates) != 1:
        return None
    thermostat = _source(hass, next(iter(candidates)), "climate", readable)
    if thermostat is None:
        return None
    return Room(area.id, thermostat, _room_temperature(hass, area, readable))


def _room_sensor(hass, area, readable, sensor_class):
    """The area's explicit, unambiguous sensor of this type, when HA provides one."""
    field = f"{sensor_class}_entity_id"
    chosen = getattr(area, field, None)
    if (chosen and area_of(hass, chosen) in (None, area.id)
            and not any(other.id != area.id and getattr(other, field, None) == chosen
                        for other in area_registry.async_get(hass).async_list_areas())):
        return _source(hass, chosen, "sensor", readable, sensor_class=sensor_class)
    return None


def _room_temperature(hass, area, readable):
    """Use the area's explicit, unambiguous temperature sensor when HA provides one."""
    return _room_sensor(hass, area, readable, "temperature")


@dataclass(frozen=True, slots=True)
class Report:
    at: datetime
    state: str
    attrs: dict


@dataclass(frozen=True, slots=True)
class Read:
    recorder: object | None
    run: datetime | None
    rows: tuple[Report, ...]
    issue: str | None


def _recorded_updates(hass, entity, start, end):
    """Actual in-window rows, including attribute-only changes, with a hard SQL cap.

    The contact state-changes API omits climate attribute-only updates;
    significant-states history has no row limit. Use the same read-only mapped
    Recorder schema as route_learning, without rewriting or injecting a baseline.
    """
    from sqlalchemy import select
    from homeassistant.components.recorder.db_schema import (
        SHARED_ATTR_OR_LEGACY_ATTRIBUTES, StateAttributes, States, StatesMeta,
    )
    from homeassistant.helpers.recorder import session_scope

    query = (select(States.state, States.last_updated_ts, SHARED_ATTR_OR_LEGACY_ATTRIBUTES)
             .select_from(States)
             .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
             .outerjoin(StateAttributes, StateAttributes.attributes_id == States.attributes_id)
             .where(StatesMeta.entity_id == entity,
                    States.last_updated_ts >= start.timestamp(), States.last_updated_ts < end.timestamp())
             .order_by(States.last_updated_ts, States.state_id).limit(MAX_ROWS + 1))
    with session_scope(hass=hass, read_only=True) as session:
        records = session.execute(query).all()
    if len(records) > MAX_ROWS:
        return (), "Too many records in the window to check safely."
    rows = []
    issue = None
    previous = None
    for raw_state, raw_at, raw_attrs in records:
        if finite_float(raw_at) is None:
            return (), "The retained records have invalid timestamps."
        at = dt_util.utc_from_timestamp(raw_at)
        if not start <= at < end or previous is not None and at <= previous:
            # Do not choose between contradictory or indistinguishably timed rows.
            return (), "The retained records have conflicting timestamps."
        previous = at
        try:
            attrs = json.loads(raw_attrs) if raw_attrs is not None else {}
        except (TypeError, ValueError):
            issue = "Some recorded attributes were unreadable."
            continue
        if not isinstance(attrs, dict):
            issue = "Some recorded attributes were unreadable."
            continue
        # Only the required fields leave this short-lived read.
        keys = ("current_temperature", "temperature", "hvac_action", "unit_of_measurement",
                "device_class", "restored", "assumed_state")
        rows.append(Report(at, raw_state, {key: attrs[key] for key in keys if key in attrs}))
    return tuple(rows), issue


async def _read(hass, source, start, end):
    recorder = active_recorder(hass, source.entity)
    if recorder is None:
        return Read(None, None, (), "Recorder is unavailable or this source is not recorded.")
    run = recorder.recorder_runs_manager.recording_start
    if run is None or run >= end:
        return Read(recorder, run, (), "The active Recorder run does not cover this window.")
    # A deleted and recreated entity ID may have old records for a different
    # device. Only admit records after the current registry entry existed.
    if source.registered_at >= end:
        return Read(recorder, run, (), "The current source wasn't registered in the requested window.")
    lower = max(start, run, source.registered_at)
    try:
        async with asyncio.timeout(TIMEOUT):
            rows, issue = await recorder.async_add_executor_job(_recorded_updates, hass, source.entity, lower, end)
    except Exception:  # busy, unavailable, or unsupported Recorder schema
        return Read(recorder, run, (), "I couldn't read this source's Recorder history.")
    if run > start:
        issue = " ".join(filter(None, [issue, "The active Recorder run starts partway through the window."]))
    if source.registered_at > start:
        issue = " ".join(filter(None, [issue, "The current source was registered partway through the window."]))
    return Read(recorder, run, rows, issue)


def _recheck(hass, entity, read):
    recorder = active_recorder(hass, entity)
    if recorder is not read.recorder or (recorder is not None and recorder.recorder_runs_manager.recording_start != read.run):
        return Read(None, None, (), "Recorder changed during the lookup.")
    return read


def _clock(at):
    return dt_util.as_local(at).strftime("%H:%M:%S %Z")


def _usable(row):
    return (row.state not in (None, "", "unknown", "unavailable") and not row.attrs.get("restored")
            and not row.attrs.get("assumed_state"))


def _coverage(read, points, start, end):
    notes = [read.issue] if read.issue else []
    if not points:
        notes.append("No usable observations for this source in the window.")
    elif (len(points) < 2 or any(b - a > WARMING_STALE
                                 for a, b in zip([start, *points], [*points, end]))):
        notes.append("There are sparse or stale records; I can't fill the gaps.")
    if len(points) < len(read.rows):
        notes.append("Some rows were missing, invalid, unavailable or conflicting.")
    return " ".join(notes)


def _temperatures(read, start, end, unit):
    points = []
    for row in read.rows:
        raw_unit = row.attrs.get("unit_of_measurement")
        value = finite_float(row.state)
        # Never infer a historic unit from current HA configuration.
        if (_usable(row) and value is not None and raw_unit in (CELSIUS, FAHRENHEIT)
                and row.attrs.get("device_class") == "temperature"):
            celsius = to_celsius(value, raw_unit)
            if finite_float(from_celsius(celsius, unit)) is not None:
                points.append((row.at, celsius))
    result = []
    if points:
        low = min(points, key=lambda point: point[1])
        high = max(points, key=lambda point: point[1])
        if low[1] == high[1]:
            result.append(f"The room sensor recorded {from_celsius(low[1], unit):.1f}{unit} at {_clock(low[0])}.")
        else:
            result.append(f"The room sensor's recorded samples ranged from {from_celsius(low[1], unit):.1f}{unit} "
                          f"at {_clock(low[0])} to {from_celsius(high[1], unit):.1f}{unit} at {_clock(high[0])}.")
    result.append(_coverage(read, [at for at, _ in points], start, end))
    return " ".join(filter(None, result))


def _number(value):
    return None if isinstance(value, bool) else finite_float(value)


def _thermostat(read, start, end):
    # HA climate temperatures and setpoints share a unit in the same row, but
    # the historical unit is not normally persisted. Never aggregate or label
    # those absolute numbers with today's unit. Compare only within a report.
    actions = {}
    latest_heat_mode = below = compared = target_seen = None
    usable = []
    conflict = False
    action_missing = False
    for row in read.rows:
        if not _usable(row):
            continue
        action = row.attrs.get("hvac_action")
        if action == "heating" and row.state not in ("heat", "heat_cool", "auto"):
            conflict = True
            continue
        if row.state == "heat":
            latest_heat_mode = row.at
        if action in ("heating", "idle", "off"):
            actions[action] = row.at
        else:
            action_missing = True
        target = _number(row.attrs.get("temperature"))
        current = _number(row.attrs.get("current_temperature"))
        if target is not None:
            target_seen = row.at
            if current is not None:
                compared = row.at
                if current < target:
                    below = row.at
        if action in ("heating", "idle", "off") or target is not None or row.state == "heat":
            usable.append(row.at)
    result = []
    if "heating" in actions:
        result.append(f"The thermostat reported heating action at {_clock(actions['heating'])}.")
    if idle := max((actions[key] for key in ("idle", "off") if key in actions), default=None):
        result.append(f"It also reported idle or off action at {_clock(idle)}." if "heating" in actions
                      else f"The thermostat reported idle or off action at {_clock(idle)}.")
    if "heating" not in actions:
        result.append("No explicit heating-action report was found; that doesn't establish that heating was off.")
    if action_missing:
        result.append("Some rows lack a usable heating action.")
    if latest_heat_mode and "heating" not in actions:
        result.append(f"Heat mode was recorded at {_clock(latest_heat_mode)}, not proof of heat delivery.")
    if below:
        result.append(f"The thermostat's reported temperature was below its setpoint at {_clock(below)}.")
    elif compared:
        result.append(f"I found a reading at or above its setpoint at {_clock(compared)}.")
    elif target_seen:
        result.append(f"A setpoint was recorded at {_clock(target_seen)}, but no comparable temperature reading.")
    if target_seen:
        result.append(_UNIT_NOTE)
    if conflict:
        result.append("I left out a contradictory heat-action and mode report.")
    result.append(_coverage(read, usable, start, end))
    return " ".join(filter(None, result))


async def lookup(hass, rt, incoming, query):
    name, window = query
    options, stamp = rt.options, privacy_stamp(rt)
    context = incoming.context
    user_id = getattr(context, "user_id", None)

    def private():
        return (rt.options is not options or not options.get(CONF_ROOM_HEATING_HISTORY)
                or privacy_stamp(rt) != stamp
                or private_history(rt, incoming.device_id, satellite_id=incoming.satellite_id))

    if private():
        return PRIVATE
    def origin_allowed():
        return (getattr(context, "user_id", None) == user_id
                and history_origin(options, context, incoming.device_id, incoming.satellite_id, hass=hass))

    if not origin_allowed():
        return SIGNED_OUT
    readable = await _entity_read_permission(hass, context)

    def find():
        return _room(hass, rt, name, readable) or _central_room(hass, rt, name, readable)

    room = find()
    if private():
        return PRIVATE
    if not origin_allowed():
        return SIGNED_OUT
    if room is None:
        return ACCESS
    now = dt_util.utcnow()
    paired = window == _COMPARE_WINDOW
    windows = _paired_windows(now) if paired else (window_bounds(window, now),)
    if any(start >= end for start, end in windows):
        return "There is no elapsed time in that morning window yet."
    # At most six bounded local reads (two mornings of up to three entities), under
    # one privacy check and final revalidation. No polling or device calls.
    sources = [room.thermostat]
    sources.extend(source for source in (room.temperature, room.heater) if source)
    jobs = [(source, start, end) for start, end in windows for source in sources]
    reads = await asyncio.gather(*(_read(hass, source, start, end) for source, start, end in jobs))
    readable = await _entity_read_permission(hass, context)
    if private():
        return PRIVATE
    if not origin_allowed():
        return SIGNED_OUT
    if find() != room:
        return ACCESS
    reads = [_recheck(hass, source.entity, read) for (source, _, _), read in zip(jobs, reads)]
    summary = []
    first = []
    for i, (start, end) in enumerate(windows):
        offset = i * len(sources)
        thermostat = reads[offset]
        label = ("This morning: " if i == 0 else "Yesterday morning: ") if paired else ""
        whose = "the central heating and the room's" if room.central else "the room's"
        summary.append(f"{label}For {whose} currently assigned sources, from {_clock(start)} to {_clock(end)} "
                       f"on {dt_util.as_local(start):%d %B}.")
        if room.temperature:
            summary.append("Room temperature: " + _temperatures(
                reads[offset + 1], start, end, display_unit(hass, options)))
        else:
            summary.append("No single configured, authorised room temperature sensor for this lookup.")
        heading = f"Central heating (thermostat in the {room.central}): " if room.central else "Thermostat: "
        summary.append(heading + _thermostat(thermostat, start, end))
        if room.heater:
            heater = _thermostat(reads[offset + len(sources) - 1], start, end)
            summary.append("The room's own heater: " + heater.replace(_UNIT_NOTE, "" if _UNIT_NOTE in summary[-1]
                                                                  else _UNIT_NOTE))
        if paired:
            first.append(_first_reported_heating(thermostat))
    if paired:
        if all(first):
            summary.append(f"The first retained heating reports were at {_clock(first[0])} today and "
                           f"{_clock(first[1])} yesterday. These aren't verified start times.")
        else:
            summary.append("I couldn't compare the first recorded heating times for both mornings.")
        summary.append("These reports don't establish why heating started or what switched it on.")
    return " ".join([*summary, LIMITATION])
