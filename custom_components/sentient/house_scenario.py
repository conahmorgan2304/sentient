"""Apply hypothetical changes to the learned household model without dispatching anything."""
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


def _advance(fit, current, outdoor, on):
    for share in on:
        current += thermal.STEP * fit.change(current, outdoor, share)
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
    for area, (name, current, fit) in rooms.items():
        assumption = replace(fit, loss=min(1, fit.loss * (1 + factor))) if mode == "open_window" and chosen == area else fit
        results.append({
            "area": area, "room": name, "current": round(current, 1), "baseline": round(_advance(fit, current, outdoor, as_set), 1),
            "scenario": round(_advance(assumption, current, outdoor, changed), 1),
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


def predictions(rt):
    """Public fields only; the saved source binding is used solely to verify a later observation."""
    return [{key: value for key, value in row.items() if key not in {"entity", "registry_id", "area"}}
            for row in reversed(rt.house_model.predictions) if not _private_area(rt, row["area"])]


def record(hass, rt, result, room):
    from homeassistant.helpers import entity_registry
    from uuid import uuid4

    model = rt.house_model
    sensors = model.room_sensors().get(room, ())
    names = {item["id"]: item["name"] for item in available(hass, rt)["rooms"]}
    match = next((row for row in result.get("rooms", ()) if row["area"] == room), None)
    if match is None or room not in names or len(sensors) != 1:
        return False
    entity = sensors[0]
    if (entry := entity_registry.async_get(hass).async_get(entity)) is None:
        return False
    model.predictions = [*model.predictions[-9:], {"id": uuid4().hex, "room": names[room],
        "entity": entity, "registry_id": entry.id, "area": room, "expected": match["baseline"],
        "unit": result["unit"], "from": result["from"], "through": result["through"], "status": "pending"}]
    model.save_predictions()
    return True


async def observe(hass, rt, key, current):
    """Compare a saved baseline only to a fresh observed reading at its target time."""
    from homeassistant.helpers import entity_registry

    from . import room_heating_history as history

    model = rt.house_model
    row = next((row for row in model.predictions if row["id"] == key and row["status"] == "pending"), None)
    if row is None:
        return "This forecast is no longer waiting for a reading."
    at = dt_util.parse_datetime(row["through"])
    now = dt_util.utcnow()
    if at is None or now < at + timedelta(minutes=10):
        return "The forecast window is still in progress."
    if _private_area(rt, row["area"]) or model.room_sensors().get(row["area"]) != [row["entity"]]:
        return "The forecast source has changed."

    def binding():
        entry = entity_registry.async_get(hass).async_get(row["entity"])
        if entry is None or entry.id != row["registry_id"] or entry.hidden_by or entry.disabled_by:
            return None
        return history.Source(entry.entity_id, (entry.id,), entry.created_at)

    if (source := binding()) is None:
        return "The forecast source has changed."
    read = await history._read(hass, source, at - timedelta(minutes=10), at + timedelta(minutes=10))
    if not current() or row not in model.predictions or binding() != source or _private_area(rt, row["area"]):
        return "This forecast is no longer available."
    read = history._recheck(hass, source.entity, read)
    matching = [(abs(sample.at - at), sample) for sample in read.rows if history._usable(sample)
                and sample.attrs.get("unit_of_measurement") == row["unit"] and finite_float(sample.state) is not None]
    update = {"status": "unverified"}
    if matching and not read.issue:
        sample = min(matching, key=lambda item: item[0])[1]
        actual = finite_float(sample.state)
        update = {"status": "observed", "observed_at": sample.at.isoformat(),
                  "observed": round(actual, 1), "difference": round(actual - row["expected"], 1)}
    model.predictions = [{**item, **update} if item is row else item for item in model.predictions]
    model.save_predictions()
    return None
