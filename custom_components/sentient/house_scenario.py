"""Apply hypothetical changes to the learned household model without dispatching anything.

Only explicitly saved *baseline* forecasts (what happens if the existing schedule
continues) are checked against actual observations. The alternative trajectory is
never treated as an action taken. A saved forecast is checked during the existing
nightly house learning cycle or on request, with at most four bound sensor sources
per room and ten retained forecasts. No additional polling or model calls.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from math import ceil
from statistics import mean

from homeassistant.helpers import area_registry
from homeassistant.util import dt as dt_util

from . import thermal, what_if
from .numeric import finite_float
from .presence import area_of
from .room_heating_history import _private_area

MAX_HOURS = 8
MAX_ROOMS = 32
MAX_ZONES = 8
MAX_FORECAST_SOURCES = 4
OBSERVATION_WINDOW = timedelta(minutes=10)
FRESH_FOR = timedelta(hours=3)


def _fresh(state, now):
    return (state is not None and state.state not in ("unknown", "unavailable")
            and not state.attributes.get("restored") and not state.attributes.get("assumed_state")
            and timedelta(0) <= now - getattr(state, "last_reported", state.last_updated) <= FRESH_FOR)


def _as_number(state, now, attr=None):
    if not _fresh(state, now):
        return None
    return finite_float(state.attributes.get(attr) if attr else state.state)


def available(hass, rt):
    model = rt.house_model
    areas = {area.id: area.name for area in area_registry.async_get(hass).async_list_areas()
             if not _private_area(rt, area.id)}
    rooms = [{"id": area, "name": areas[area]} for area in model.room_sensors() if area in areas][:MAX_ROOMS]
    loads = [{"id": key, "name": item["name"]} for key, item in model.devices.items()
             if (finite_float(item.get("watts")) or 0) > 0 and not _private_area(rt, area_of(hass, key))][:32]
    return {"rooms": rooms, "loads": loads}


def _rooms(hass, rt, now):
    model = rt.house_model
    unit = hass.config.units.temperature_unit
    names = {area.id: area.name for area in area_registry.async_get(hass).async_list_areas()}
    usable = {}
    missing = []
    for area, sensors in list(model.room_sensors().items())[:MAX_ROOMS]:
        if _private_area(rt, area):
            continue
        values = []
        for entity in sensors:
            state = hass.states.get(entity)
            if (not _private_area(rt, area_of(hass, entity)) and (value := _as_number(state, now)) is not None
                    and state.attributes.get("unit_of_measurement") == unit):
                values.append(value)
        fit = model.room(area)
        if values and len(values) == len(sensors) and fit:
            usable[area] = (names.get(area, area), mean(values), fit)
        else:
            missing.append(names.get(area, area))
    return usable, missing


def _zone_forecasts(hass, rt, model, now, hours, mode, delay, outside):
    original, changed = [], []
    zones = model.main_heating()
    if not zones or len(zones) > MAX_ZONES:
        return original, changed
    for zone in zones:
        here = _as_number(hass.states.get(zone), now, "current_temperature")
        fit = model.zone(zone)
        if here is None or fit is None or _private_area(rt, area_of(hass, zone)):
            return [], []
        target = what_if.as_set(hass, rt, zone, hours)
        original.append(thermal.look_ahead(fit, {}, {}, here, outside, target, hours))

        def proposed(hour, target=target):
            return None if mode == "heating_off" or hour < delay else target(hour)

        changed.append(thermal.look_ahead(fit, {}, {}, here, outside, proposed, hours))
    return original, changed


def _advance(fit, current, outdoor, on, start_hour):
    for index, share in enumerate(on):
        current += thermal.STEP * fit.change(current, outdoor, share, hour=start_hour + index * thermal.STEP)
    return current


def _preflight(rt, baseline, scenario, hours, now):
    """Compare a ready deadline or the full overlap with an active goal's hours."""
    from .goal_plans import in_hours

    engine = getattr(rt, "goal_plans", None)
    if not engine or not engine.enabled:
        return []
    rows = []
    step = timedelta(hours=thermal.STEP)
    points = tuple(now + index * step for index in range(len(scenario[0]["zone"])))

    def coolest(tracks, checks):
        return min((track["zone"][index], points[index]) for track in tracks for index in checks)

    for goal in engine.goals[:12]:
        target = finite_float(goal.get("warm"))
        if target is None:
            continue
        if goal["kind"] == "ready":
            by = dt_util.parse_datetime(goal.get("by") or "")
            if not by or not now <= by <= now + timedelta(hours=hours):
                continue
            checks = [min(round((by - now) / step), len(points) - 1)]
        else:
            local_points = [dt_util.as_local(point) for point in points]
            checks = [index for index, point in enumerate(local_points)
                      if in_hours(goal["start"], goal["end"], point.hour * 60 + point.minute)]
        if not checks:
            continue
        as_set, _ = coolest(baseline, checks)
        changed, when = coolest(scenario, checks)
        if changed < target:
            rows.append({"kind": goal["kind"], "target": target, "at": when.isoformat(),
                         "baseline": round(as_set, 1), "scenario": round(changed, 1),
                         "note": "The simulated thermostat may be below this goal's target. Check before changing the schedule."})
    return rows

def _loads(hass, rt, load_ids, run_hours):
    model = rt.house_model
    if len(load_ids) != 2 or load_ids[0] == load_ids[1]:
        return {"error": "Choose two different metered devices."}
    loads = [model.device(key) if key in model.devices and not _private_area(rt, area_of(hass, key)) else None
             for key in load_ids]
    watts = [finite_float(item["watts"]) if item else None for item in loads]
    if any(value is None or value <= 0 for value in watts):
        return {"error": "One or both devices lack a running-power estimate from the Energy dashboard."}
    return {
        "loads": [{"name": item["name"], "historical_days": item["days"], "estimated_watts": watts[index]}
                  for index, item in enumerate(loads)],
        "overlap_watts": round(sum(watts)), "separate_watts": round(max(watts)),
        "energy_kwh": round(sum(watts) * run_hours / 1000, 2),
        "currency_cost": None,
        "coverage": "Measured device coverage only. These meters may overlap or share a parent meter.",
        "assumptions": "Both loads are assumed to draw their learned running power throughout each run. Other household loads, cycling and any tariff are outside this comparison.",
        "alternative": "Staggering the two runs would lower the estimated combined peak if their meters cover distinct loads.",
    }


def simulate(hass, rt, request):
    """Compare the present schedule with one bounded, hypothetical change."""
    model = rt.house_model
    mode, hours = request["scenario"], request["hours"]
    if mode == "appliance_overlap":
        return _loads(hass, rt, request.get("loads", []), hours)
    now = dt_util.utcnow()
    outdoor_sensor = model.outside_sensor()
    outdoor_id = outdoor_sensor or model.weather()
    outdoor_state = hass.states.get(outdoor_id) if outdoor_id and not _private_area(rt, area_of(hass, outdoor_id)) else None
    outdoor = _as_number(outdoor_state, now, None if outdoor_sensor else "temperature")
    if outdoor_sensor and outdoor_state is not None and outdoor_state.attributes.get("unit_of_measurement") != hass.config.units.temperature_unit:
        outdoor = None
    if outdoor is None:
        return {"error": "There is no fresh outside reading for this forecast."}
    rooms, missing = _rooms(hass, rt, now)
    if not rooms:
        return {"error": "There are no learned rooms with fresh temperature readings.", "missing_rooms": missing}
    chosen = request.get("room")
    if mode == "open_window" and chosen not in rooms:
        return {"error": "Choose one learned room with a fresh temperature reading."}
    factor = request.get("loss_increase", 50) / 100
    requested_delay = request.get("delay_minutes", 0) if mode == "delay_heating" else 0
    delay = ceil(requested_delay / (60 * thermal.STEP)) * thermal.STEP
    baseline, scenario = _zone_forecasts(hass, rt, model, now, hours, mode, delay, lambda _: outdoor)
    if not baseline:
        return {"error": "At least one configured thermostat has no fresh reading or trained model."}
    # HouseModel learns the rooms against the union of the configured main
    # thermostats calling for heat. Preserve that definition in forecasts.
    as_set = [max(shares) for shares in zip(*(track["on"] for track in baseline))]
    changed = [max(shares) for shares in zip(*(track["on"] for track in scenario))]
    results = []
    start_hour = now.timestamp() / 3600
    for area, (name, current, fit) in rooms.items():
        assumption = replace(fit, loss=min(1, fit.loss * (1 + factor))) if mode == "open_window" and chosen == area else fit
        results.append({
            "area": area, "room": name, "current": round(current, 1), "baseline": round(_advance(fit, current, outdoor, as_set, start_hour), 1),
            "scenario": round(_advance(assumption, current, outdoor, changed, start_hour), 1),
            "historical_3h_mean_error": round(fit.error, 1), "validation_checks": fit.checks,
        })
    return {"rooms": results, "missing_rooms": missing, "unit": str(hass.config.units.temperature_unit),
            "from": now.isoformat(), "through": (now + timedelta(hours=hours)).isoformat(),
            "heating_hours_baseline": round(sum(as_set) * thermal.STEP, 2),
            "heating_hours_scenario": round(sum(changed) * thermal.STEP, 2),
            "preflight": _preflight(rt, baseline, scenario, hours, now),
            "assumptions": "Outside temperature is held constant. Room heaters and outside influences can change the result. Historical mean error is a three-hour benchmark, with no guaranteed range.",
            "delay_note": ("Heating pauses for the modelled delay, rounded up to a quarter hour, then follows the existing schedule."
                           if mode == "delay_heating" else None),
            "extra_heat_loss_percent": factor * 100 if mode == "open_window" else None,
            "modelled_delay_minutes": round(delay * 60) if mode == "delay_heating" else None,
            "alternative": "Compare a shorter window or less delay to see how the rooms and goals respond.",
            "currency_cost": None}


def _sources(row):
    """Read legacy single-source rows and current multi-source rows without widening their scope."""
    entries = row.get("sources")
    legacy = entries is None
    if legacy:
        entries = [{"entity": row.get("entity"), "registry_id": row.get("registry_id")}]
    if not isinstance(entries, list) or not 0 < len(entries) <= MAX_FORECAST_SOURCES:
        return ()
    pairs = []
    for entry in entries:
        if not isinstance(entry, dict):
            return ()
        entity, registry_id = entry.get("entity"), entry.get("registry_id")
        if (not isinstance(entity, str) or not entity.startswith("sensor.")
                or not isinstance(registry_id, str) or not registry_id
                or any(entity == other for other, *_ in pairs)):
            return ()
        signature, registered_at = None, None
        if not legacy:
            signature, registered_at = entry.get("binding"), entry.get("registered_at")
            if (not isinstance(signature, list) or len(signature) != 5 or signature[0] != registry_id
                    or any(val is not None and not isinstance(val, str) for val in signature)
                    or not isinstance(registered_at, str) or _target({"through": registered_at}) is None):
                return ()
            signature = tuple(signature)
        pairs.append((entity, registry_id, signature, registered_at))
    return tuple(sorted(pairs))


def valid_saved_prediction(row):
    """Reject malformed records before they can drive a Recorder history lookup."""
    return (isinstance(row, dict) and {"id", "area", "room", "expected", "unit", "through", "status"} <= row.keys()
            and all(isinstance(row[key], str) for key in ("id", "area", "room", "unit", "through"))
            and len(row["id"]) == 32 and row["unit"] in ("°C", "°F")
            and row["status"] in ("pending", "observed", "unverified")
            and _target(row) is not None and finite_float(row["expected"]) is not None and bool(_sources(row)))


def _target(row):
    try:
        at = dt_util.parse_datetime(row.get("through") or "")
    except (TypeError, ValueError, OverflowError):
        return None
    return at if at is not None and at.tzinfo is not None else None


def _visible(rt, row):
    """A saved room or any of its original sensors may have since become private."""
    sources = _sources(row)
    return (bool(sources) and not _private_area(rt, row["area"]) and
            not any(_private_area(rt, area_of(rt.house_model.hass, entity)) for entity, *_ in sources))


def predictions(rt):
    """Public fields only; source IDs are never returned to the panel."""
    fields = {"id", "room", "expected", "unit", "from", "through", "status", "observed",
              "observed_at", "difference", "sensor_count", "observed_sensors", "observed_from",
              "observed_through", "reason"}
    return [{key: value for key, value in row.items() if key in fields}
            for row in reversed(rt.house_model.predictions) if valid_saved_prediction(row) and _visible(rt, row)]


def _bindings(hass, rt, area, pairs):
    """Every originally used sensor must still be the same physical registry source."""
    from homeassistant.helpers import entity_registry
    from . import room_heating_history as history

    rooms = rt.house_model.room_sensors()
    entities = {entity for entity, *_ in pairs}
    if (not pairs or _private_area(rt, area) or sorted(rooms.get(area, ())) != sorted(entities)
            or any(entities.intersection(sensors) for other, sensors in rooms.items() if other != area)):
        return None
    registry = entity_registry.async_get(hass)
    found = []
    for entity, registry_id, signature, registered_at in pairs:
        entry = registry.async_get(entity)
        state = hass.states.get(entity)
        source_area = area_of(hass, entity)
        if (entry is None or entry.id != registry_id or entry.hidden_by or entry.disabled_by
                or entry.platform in history.WRAPPERS or source_area not in (None, area) or _private_area(rt, source_area)
                or state is None or state.domain != "sensor" or state.attributes.get("device_class") != "temperature"
                or any(state.attributes.get(k) for k in ("entity_id", "group_members", "is_group", "assumed_state"))):
            return None
        current = history.Source(entity, (entry.id, entry.unique_id, entry.platform, entry.config_entry_id,
                                          entry.device_id), entry.created_at)
        if signature is not None and (current.binding != signature or current.registered_at.isoformat() != registered_at):
            return None
        found.append(current)
    return tuple(found)


def record(hass, rt, result, room):
    """Store only the unchanged-schedule baseline, never the hypothetical trajectory."""
    from homeassistant.helpers import entity_registry
    from uuid import uuid4

    model = rt.house_model
    sensors = sorted(model.room_sensors().get(room, ()))
    names = {item["id"]: item["name"] for item in available(hass, rt)["rooms"]}
    match = next((row for row in result.get("rooms", ()) if row["area"] == room), None)
    if match is None or room not in names or not 0 < len(sensors) <= MAX_FORECAST_SOURCES:
        return False
    registry = entity_registry.async_get(hass)
    pairs = tuple((entity, entry.id, None, None) for entity in sensors if (entry := registry.async_get(entity)) is not None)
    if len(pairs) != len(sensors) or (bindings := _bindings(hass, rt, room, pairs)) is None:
        return False
    row = {"id": uuid4().hex, "room": names[room], "area": room,
           "sources": [{"entity": source.entity, "registry_id": source.binding[0],
                        "binding": list(source.binding), "registered_at": source.registered_at.isoformat()}
                       for source in bindings],
           "expected": match["baseline"], "unit": result["unit"],
           "from": result["from"], "through": result["through"], "status": "pending",
           "sensor_count": len(pairs)}
    if not valid_saved_prediction(row):
        return False
    model.predictions = [*model.predictions[-9:], row]
    model.save_predictions()
    return True


def _closest(read, at, unit):
    """Never discard a nearer unavailable or contradictory observation to obtain a good score."""
    from . import room_heating_history as history

    if read.issue or not read.rows:
        return None
    nearest = min(abs(sample.at - at) for sample in read.rows)
    rows = [sample for sample in read.rows if abs(sample.at - at) == nearest]
    if (nearest > OBSERVATION_WINDOW or any(not history._usable(sample)
            or sample.attrs.get("device_class") != "temperature" or sample.attrs.get("unit_of_measurement") != unit
            or finite_float(sample.state) is None for sample in rows)):
        return None
    if len({finite_float(sample.state) for sample in rows}) != 1:
        return None
    return rows[0]


def _settle(model, row, update):
    model.predictions = [{**item, **update} if item is row else item for item in model.predictions]
    model.save_predictions()


async def observe(hass, rt, key, current):
    """Score against actual retained, near-horizon evidence from all original sensors, or leave it unverified."""
    from . import room_heating_history as history

    model = rt.house_model
    row = next((row for row in model.predictions if valid_saved_prediction(row)
                and row["id"] == key and row["status"] == "pending"), None)
    if row is None:
        return "This forecast is no longer waiting for a reading."
    at = _target(row)
    if dt_util.utcnow() < at + OBSERVATION_WINDOW:
        return "The forecast window is still in progress."
    if not current() or not _visible(rt, row):
        return "This forecast is no longer available."
    pairs = _sources(row)
    bindings = _bindings(hass, rt, row["area"], pairs)
    if bindings is None:
        _settle(model, row, {"status": "unverified", "reason": "source_changed",
                            "sensor_count": len(pairs), "observed_sensors": 0})
        return "The forecast source has changed."

    def unchanged():
        return (current() and any(item is row for item in model.predictions) and _visible(rt, row)
                and _bindings(hass, rt, row["area"], pairs) == bindings)

    reads = []
    for source in bindings:
        if not unchanged():
            return "This forecast is no longer available."
        reads.append((source, await history._read(hass, source, at - OBSERVATION_WINDOW, at + OBSERVATION_WINDOW)))
    if not unchanged():
        return "This forecast is no longer available."
    # Recheck all read sessions after the last await; a Recorder restart invalidates earlier reads.
    reads = [history._recheck(hass, source.entity, read) for source, read in reads]
    matching = [sample for read in reads if (sample := _closest(read, at, row["unit"])) is not None]
    update = {"status": "unverified", "reason": "recorder_issue" if any(read.issue for read in reads) else "reading_missing",
              "sensor_count": len(pairs), "observed_sensors": len(matching)}
    if len(matching) == len(pairs):
        first = min(sample.at for sample in matching)
        last = max(sample.at for sample in matching)
        if last - first <= OBSERVATION_WINDOW:
            actual = mean(finite_float(sample.state) for sample in matching)
            update = {"status": "observed", "observed": round(actual, 1),
                      "difference": round(actual - finite_float(row["expected"]), 1),
                      "sensor_count": len(pairs), "observed_sensors": len(matching),
                      "observed_from": first.isoformat(), "observed_through": last.isoformat()}
            if first == last:
                update["observed_at"] = first.isoformat()  # retained for older single-source consumers
        else:
            update["reason"] = "readings_too_far_apart"
    _settle(model, row, update)
    return None


async def reconcile(hass, rt, current):
    """Nightly follow-up for explicitly saved, due baselines; no new forecast or scheduler."""
    now = dt_util.utcnow()
    for row in list(rt.house_model.predictions[-10:]):
        if not current():
            return
        if (valid_saved_prediction(row) and row["status"] == "pending" and _visible(rt, row)
                and now >= _target(row) + OBSERVATION_WINDOW):
            await observe(hass, rt, row["id"], current)
