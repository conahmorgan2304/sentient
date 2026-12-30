"""Utility meters: water, gas and heat. What the house used today against the same time over the past
week, and - for water - anything that looks like a leak or a burst pipe.

The meters come from Home Assistant's own Energy dashboard (its Water, Gas and Heat tabs) or from
sensors chosen in Sentient's settings. Plain statistics, no AI, and nothing in the house is ever
touched: the house only says what it sees.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from statistics import median
from typing import Any, Callable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import meter_stats
from .const import CONF_UTILITY, CONF_UTILITY_FLOWS, CONF_UTILITY_LEAK, CONF_UTILITY_METERS, DOMAIN
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

DAYS = 7
MEDIA = ("water", "gas", "heat")
CANONICAL = {"water": "L", "gas": "m³", "heat": "kWh"}
UNUSUAL = 2.0  # at least this many times the usual
MIN_TODAY = {"water": 50.0, "gas": 5.0, "heat": 5.0}  # litres, m³, kWh: below this it is too small to mention
LEAK_LITRES = 5.0  # litres an hour: a tap that drips, a toilet that runs
SUSTAINED_LITRES = 8.0  # litres an hour over hour after hour
EMPTY_LITRES = 3.0  # a household that normally uses nothing in that hour
NIGHT_LITRES = 5.0  # litres an hour between one and five in the morning
NIGHT_HOURS = frozenset({1, 2, 3, 4})
QUIET_HOURS = frozenset({2, 3, 4})  # the hours between two and five, when the house is asleep
BACKGROUND_LITRES = 0.5  # litres an hour, every night: water that goes missing quietly
BACKGROUND_NIGHTS = 3  # nights needed before a background loss can be believed
BURST = {"water": 200.0}  # litres at once
BURST_TIMES = 10.0  # or this many times the usual hour
MIN_BURST = 50.0  # litres: below this it is ordinary use, however unusual it looks
BURST_RATE = 5.0  # litres a minute: water running as fast as a tap
LEAK_DAYS = 3  # days of history before "usually nothing in this hour" can be believed
CHECK_MINUTES = 10
REPEAT_HOURS = 6.0
RECENT_HOURS = 3


# ----- the meters the house knows about -------------------------------------------------------
def enabled(hass: HomeAssistant) -> bool:
    """Whether utility meters are switched on."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return not entries or bool(entries[0].runtime_data.options.get(CONF_UTILITY, True))


def leaks_enabled(hass: HomeAssistant) -> bool:
    """Whether a leak is worth saying out loud."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return not entries or bool(entries[0].runtime_data.options.get(CONF_UTILITY_LEAK, True))


async def _prefs(hass: HomeAssistant) -> dict[str, Any]:
    """The Energy dashboard's own settings."""
    try:
        from homeassistant.components.energy.data import async_get_manager

        manager = await async_get_manager(hass)
        return manager.data or {}
    except Exception as err:  # noqa: BLE001 - energy not set up
        _LOGGER.debug("No energy prefs: %s", err)
        return {}


def _name_for(hass: HomeAssistant, stat: str) -> str:
    """A meter's name: the one the entity has, or a readable version of its id."""
    if (st := hass.states.get(stat)) is not None:
        return st.name or stat
    return stat.split(".", 1)[-1].replace("_", " ").capitalize()


def _manual(hass: HomeAssistant) -> list[str]:
    """Meters chosen in Sentient's own settings."""
    return _chosen(hass, CONF_UTILITY_METERS)


def _flow_sensors(hass: HomeAssistant) -> list[str]:
    """Flow sensors chosen in Sentient's own settings."""
    return _chosen(hass, CONF_UTILITY_FLOWS)


def _chosen(hass: HomeAssistant, key: str) -> list[str]:
    """The entities chosen for a setting."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    options = entries[0].runtime_data.options if entries else {}
    return [str(e) for e in (options.get(key) or [])]


def _flow_alerts(hass: HomeAssistant, now: datetime, stopped: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Water running fast right now: a burst, seen through a flow sensor."""
    out: list[dict[str, Any]] = []
    for entity_id in _flow_sensors(hass):
        state = hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            continue
        value = finite_float(state.state)
        unit = state.attributes.get("unit_of_measurement")
        if value is None or not unit:
            continue
        try:
            from homeassistant.util import unit_conversion

            per_minute = unit_conversion.VolumeFlowRateConverter.convert(value, unit, "L/min")
        except Exception as err:  # noqa: BLE001 - a unit we can't read is not a burst
            _LOGGER.debug("Cannot read the flow of %s: %s", entity_id, err)
            continue
        if (stopped is not None and per_minute == 0 and not state.attributes.get("restored")
                and timedelta(0) <= now - state.last_reported <= timedelta(minutes=CHECK_MINUTES)):
            stopped[f"flow:{entity_id}"] = state.last_reported.isoformat()
        if per_minute >= BURST_RATE:
            out.append({"id": f"flow:{entity_id}", "name": state.name or entity_id, "medium": "water",
                        "reason": "flow", "litres_per_hour": round(per_minute * 60, 1),
                        "since": now.isoformat()})
    return out


def _medium_of(state) -> str | None:
    """What a chosen sensor measures: water, gas, heat, or nothing we can say."""
    device_class = str(state.attributes.get("device_class") or "")
    if device_class == "water":
        return "water"
    if device_class == "gas":
        return "gas"
    if device_class == "energy":
        return "heat"  # a heat meter reports kWh, like electricity
    return None


async def _meters(hass: HomeAssistant) -> list[dict[str, Any]]:
    """The utility meters: the Energy dashboard's first, then any chosen in the settings."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    prefs = await _prefs(hass)
    for source in prefs.get("energy_sources", []) or []:
        medium = str(source.get("type") or "")
        stat = source.get("stat_energy_from")
        if medium not in MEDIA or not stat or stat in seen:
            continue
        seen.add(stat)
        out.append({"id": stat, "medium": medium, "name": source.get("name") or _name_for(hass, stat),
                    "unit": None, "kind": None, "state_class": None})
    for key, medium in (("device_consumption_water", "water"), ("device_consumption_gas", "gas")):
        for device in prefs.get(key, []) or []:
            stat = device.get("stat_consumption")
            if not stat or stat in seen:
                continue
            seen.add(stat)
            out.append({"id": stat, "medium": medium, "name": device.get("name") or _name_for(hass, stat),
                        "unit": None, "kind": None, "state_class": None})
    for entity_id in _manual(hass):
        if entity_id in seen:
            continue
        state = hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            continue
        seen.add(entity_id)
        out.append({"id": entity_id, "medium": _medium_of(state) or "other", "name": state.name or entity_id,
                    "unit": state.attributes.get("unit_of_measurement"),
                    "kind": state.attributes.get("state_class"),
                    "state_class": state.attributes.get("state_class")})
    for meter in out:
        state = hass.states.get(meter["id"])
        if state is None:
            continue
        meter["unit"] = meter.get("unit") or state.attributes.get("unit_of_measurement")
        meter["state_class"] = state.attributes.get("state_class")
    return out


# ----- reading the meters ----------------------------------------------------------------------
def _convert(value: float, unit: str | None, medium: str) -> float | None:
    """A reading in the meter's own unit, in the unit this medium is normally counted in."""
    target = CANONICAL.get(medium)
    if target is None or unit is None:
        return None
    if unit == target:
        return value
    try:
        from homeassistant.util import unit_conversion

        converter = unit_conversion.EnergyConverter if medium == "heat" else unit_conversion.VolumeConverter
        return converter.convert(value, unit, target)
    except Exception as err:  # noqa: BLE001 - a unit we can't convert is left out, not guessed
        _LOGGER.debug("Cannot convert %s to %s: %s", unit, target, err)
        return None


def _convert_series(hours: dict[datetime, float], unit: str | None, medium: str) -> dict[datetime, float] | None:
    """An hourly series in the medium's usual unit, or None when the unit can't be converted."""
    converted: dict[datetime, float] = {}
    for hour, change in hours.items():
        value = _convert(change, unit, medium)
        if value is None:
            return None
        converted[hour] = value
    return converted


def _convert_rows(rows: list[dict[str, Any]], unit: str | None, medium: str) -> list[dict[str, Any]]:
    """Statistics rows in the medium's usual unit, with readings that can't be converted left out."""
    out: list[dict[str, Any]] = []
    for row in rows:
        change = meter_stats.row_change(row)
        if change is None or change < 0:
            continue
        value = _convert(change, unit, medium)
        if value is None:
            continue
        out.append({"start": row.get("start"), "change": value})
    return out


def _read_rows(hass: HomeAssistant, stats: set[str], start: datetime, end: datetime,
               period: str, recorded_units: dict[str, str | None]) -> dict[str, list[dict[str, Any]]]:
    """Ask Recorder to keep its native units, rather than converting to current display units."""
    from homeassistant.components.recorder.statistics import statistics_during_period
    from homeassistant.util.unit_conversion import EnergyConverter, VolumeConverter

    groups: dict[str | None, set[str]] = {}
    for stat in stats:
        groups.setdefault(recorded_units.get(stat), set()).add(stat)
    result = {}
    for unit, ids in groups.items():
        # The API takes requested units by class. Grouping by native unit also
        # avoids applying an energy/volume conversion to a meter of another unit.
        units = {converter.UNIT_CLASS: unit for converter in (EnergyConverter, VolumeConverter)
                 if unit in converter.VALID_UNITS}
        result.update(statistics_during_period(hass, start, end, ids, period, units or None, {"change"}))
    return result


def _recorder_units(hass: HomeAssistant, stats: set[str]) -> dict[str, str | None]:
    """The unit each meter is recorded in, which is sometimes all there is (called in the executor)."""
    from homeassistant.components.recorder.statistics import get_metadata

    metadata = get_metadata(hass, statistic_ids=stats) if stats else {}
    out: dict[str, str | None] = {}
    for stat in stats:
        entry = metadata.get(stat)
        meta = entry[1] if entry else None
        out[stat] = (meta or {}).get("unit_of_measurement")
    return out


def _history_rows(hass: HomeAssistant, meter: dict[str, Any], start: datetime,
                  end: datetime) -> dict[datetime, float]:
    """Hourly changes from raw history, for a meter the recorder has no statistics for."""
    from homeassistant.components.recorder import history

    rows = history.get_significant_states(hass, start, end, [meter["id"]],
                                           include_start_time_state=True, significant_changes_only=False,
                                           minimal_response=False)
    return meter_stats.from_history(rows.get(meter["id"], []), meter.get("state_class"), meter.get("unit"))


def _usual(medians: dict[int, tuple[float, int]], hour: int) -> tuple[float, int]:
    """What that hour of the day usually takes, and how many days say so."""
    return medians.get(hour, (0.0, 0))


def _usually_empty(medians: dict[int, tuple[float, int]], hour: int, days_known: int) -> bool:
    """Whether the household normally uses nothing in that hour, and we know it.

    An hour with no readings at all counts as empty, but only once the meter has a few
    days of history: a meter that started yesterday has not shown what a day looks like.
    """
    if days_known < LEAK_DAYS:
        return False
    median, _days = _usual(medians, hour)
    return median < EMPTY_LITRES


def _consecutive(hours: dict[datetime, float], since: datetime, litres: float, count: int,
                 wanted_hours: frozenset[int] | None = None) -> list[datetime] | None:
    """`count` hours in a row with water running through them."""
    ordered = [hour for hour in sorted(hours)
               if hour >= since and hours[hour] >= litres
               and (wanted_hours is None or hour.hour in wanted_hours)]
    run: list[datetime] = []
    for hour in ordered:
        run = run + [hour] if run and hour - run[-1] == timedelta(hours=1) else [hour]
        if len(run) == count:
            return run
    return None


def _background(hours: dict[datetime, float]) -> tuple[float, int]:
    """The quietest hour of the night, night after night, and how many nights say so.

    Water that goes missing quietly runs in every hour of the night. A shower at two in
    the morning runs in one hour only, so the quietest hour of that night stays empty.
    """
    nights: dict[Any, dict[int, float]] = {}
    for hour, change in hours.items():
        if hour.hour in QUIET_HOURS:
            nights.setdefault(hour.date(), {})[hour.hour] = change
    floors: list[float] = []
    for night in sorted(nights, reverse=True):
        values = nights[night]
        if len(values) < len(QUIET_HOURS):
            continue  # a night the meter did not cover the whole of says nothing
        floors.append(min(values.values()))
    if not floors:
        return 0.0, 0
    return median(floors), len(floors)


def _background_loss(hours: dict[datetime, float]) -> dict[str, Any] | None:
    """Water that goes missing quietly, night after night: a slow, invisible loss."""
    floor, nights = _background(hours)
    if nights < BACKGROUND_NIGHTS or floor < BACKGROUND_LITRES:
        return None
    return {"litres_per_hour": round(floor, 2), "nights": nights}


def _leak(hours: dict[datetime, float], recent: list[dict[str, Any]], midnight: datetime,
          now: datetime, away: dict[str, Any] | None, days_known: int = 0) -> dict[str, Any] | None:
    """Whether the water looks like a leak, a burst, or use with nobody home.

    Ordinary use comes in bursts: a shower, a dishwasher, the laundry. What a leak looks
    like is water that keeps running through the night, or through hours the household
    normally leaves empty.
    """
    last = meter_stats.last_full_hour(hours, now)
    if last is None:
        return None
    hours = {hour: amount for hour, amount in hours.items() if hour <= last}
    medians = meter_stats.hour_of_day_median(hours, midnight)
    # a lot of water in one of the last hours: a burst pipe
    for hour in sorted(hours):
        if last - hour > timedelta(hours=2) or now - (hour + timedelta(hours=1)) > timedelta(hours=RECENT_HOURS):
            continue
        change = hours[hour]
        median, _days = _usual(medians, hour.hour)
        if change >= BURST["water"] or (median > 0 and change >= BURST_TIMES * median and change >= MIN_BURST):
            return {"reason": "burst", "litres": round(change, 1), "since": hour.isoformat()}
    half = meter_stats.since(recent, now - timedelta(minutes=30))
    if half >= BURST["water"]:
        return {"reason": "burst", "litres": round(half, 1), "since": (now - timedelta(minutes=30)).isoformat()}
    # A newly observed, sustained or away-period flow takes priority over
    # yesterday's night pattern or a multi-night background estimate. The
    # latest *complete* bucket must still be recent before calling it current.
    recent_hour = timedelta(0) <= now - (last + timedelta(hours=1)) <= timedelta(hours=RECENT_HOURS)
    if recent_hour:
        current = [last - timedelta(hours=i) for i in (2, 1, 0)]
        if all(hours.get(hour, 0.0) >= SUSTAINED_LITRES
               and _usually_empty(medians, hour.hour, days_known) for hour in current):
            return {"reason": "sustained", "litres_per_hour": round(hours[last], 1),
                    "since": current[0].isoformat()}
        if away and away.get("away") and away.get("since"):
            if dt_util.as_utc(away["since"]) <= dt_util.as_utc(last) and hours[last] >= SUSTAINED_LITRES:
                return {"reason": "away", "litres_per_hour": round(hours[last], 1), "since": last.isoformat()}
    # water through the night: nobody uses water then
    night = _consecutive(hours, now - timedelta(hours=24), NIGHT_LITRES, 2, NIGHT_HOURS)
    if night:
        usual, days = _usual(medians, night[0].hour)
        if not (days >= LEAK_DAYS and usual >= NIGHT_LITRES):
            return {"reason": "night", "litres": round(hours[night[0]] + hours[night[1]], 1),
                    "since": night[0].isoformat()}
    # water that goes missing quietly, night after night
    background = _background_loss(hours)
    if background:
        return {"reason": "background", **background}
    # water hour after hour in hours the household normally leaves empty
    if recent_hour:
        # A later zero or missing reading does not erase a recently observed
        # run. Check the newest eligible complete three-hour window first;
        # an older, stale or ordinary-use window must not hide a newer one.
        for offset in range(1, RECENT_HOURS + 1):
            end = last - timedelta(hours=offset)
            if now - (end + timedelta(hours=1)) > timedelta(hours=RECENT_HOURS):
                break
            sustained = [end - timedelta(hours=i) for i in (2, 1, 0)]
            if all(hours.get(hour, 0.0) >= SUSTAINED_LITRES
                   and _usually_empty(medians, hour.hour, days_known) for hour in sustained):
                return {"reason": "sustained", "litres_per_hour": round(hours[end], 1),
                        "since": sustained[0].isoformat()}
    return None


def _unusual(medium: str, today: float, usual: float) -> tuple[bool, float | None]:
    """Whether today is far above the usual, and by how much.

    Without a baseline there is nothing to compare with: a meter that has only just started
    is not "unusual", it is new.
    """
    floor = MIN_TODAY.get(medium)
    if floor is None or usual <= 0:
        return False, None
    if today < floor:
        return False, None
    if today < UNUSUAL * max(usual, floor):
        return False, None
    return True, round(today / usual, 1)


def _amount(value: Any) -> str:
    """A number without pointless decimals: 250 rather than 250.0."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    return str(int(number)) if number.is_integer() else str(round(number, 1))


def _text(alert: dict[str, Any]) -> str:
    """What the house says about a suspicious reading."""
    reason = alert.get("reason")
    litres = _amount(alert.get("litres") or alert.get("litres_per_hour") or 0)
    if reason == "burst":
        return (f"The water meter says {litres} litres have gone through in a short time. "
                "That looks like a burst pipe or something that will not stop running — worth checking now.")
    if reason == "flow":
        return (f"The water is running fast — about {litres} litres an hour. "
                "That looks like a burst pipe or something that will not stop running — worth checking now.")
    if reason == "sustained":
        return (f"Water has been running hour after hour, about {litres} litres an hour. "
                "That could be a tap or a toilet that will not stop.")
    if reason == "night":
        return (f"Water has been running through the night — about {litres} litres while everyone was asleep. "
                "That is worth checking for a leak.")
    if reason == "background":
        return (f"Water has been going missing quietly, about {litres} litres an hour, every night. "
                "That is often a toilet that will not stop or a pipe that leaks slowly — worth checking.")
    if reason == "away":
        return (f"Water is still running and everyone is out — about {litres} litres an hour. "
                "That is worth checking for a leak.")
    return "The water meter is showing something unusual."


async def async_report(hass: HomeAssistant, away: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the utility meters show today, against the same time over the past week."""
    if not enabled(hass):
        return {"enabled": False, "media": [], "alerts": [],
                "note": "Utility meters are switched off in Sentient's settings"}
    meters = await _meters(hass)
    now = dt_util.now()
    stopped: dict[str, str] = {}
    flow = _flow_alerts(hass, now, stopped) if leaks_enabled(hass) else []
    if not meters and not flow:
        return {"enabled": True, "media": [], "alerts": [],
                "note": "No water, gas or heat meter is set up"}
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    upto = now.replace(minute=0, second=0, microsecond=0)  # the last full hour
    hours_in = (upto - midnight).total_seconds() / 3600  # whole hours: today and the past days alike
    stats = {m["id"] for m in meters}
    rows: dict[str, list[dict[str, Any]]] = {}
    recent: dict[str, list[dict[str, Any]]] = {}
    recorded_units: dict[str, str | None] = {}
    instance = None
    if "recorder" in hass.config.components:
        from homeassistant.components.recorder import get_instance

        instance = get_instance(hass)
        start = dt_util.as_utc(midnight - timedelta(days=DAYS))
        recorded_units = await instance.async_add_executor_job(_recorder_units, hass, stats)
        rows = await instance.async_add_executor_job(
            _read_rows, hass, stats, start, dt_util.as_utc(upto), "hour", recorded_units)
        water = {m["id"] for m in meters if m["medium"] == "water"}
        if water:
            recent = await instance.async_add_executor_job(
                _read_rows, hass, water, dt_util.as_utc(now - timedelta(hours=RECENT_HOURS)),
                dt_util.as_utc(now), "5minute", recorded_units)
    sections: dict[str, dict[str, Any]] = {}
    alerts: list[dict[str, Any]] = list(flow)
    for meter in meters:
        meter_rows = rows.get(meter["id"]) or []
        recent_rows = recent.get(meter["id"]) or []
        live_unit = meter.get("unit") or _unit_of(hass, meter["id"])
        recorded_unit = recorded_units.get(meter["id"])
        # Recorder rows are in the recorder's unit, not today's sensor display unit.
        unit = recorded_unit if meter_rows else live_unit
        if meter_rows:
            hours = meter_stats.hourly(meter_rows)
        elif instance is not None:
            # no statistics for this meter: read its own history instead
            hours = await instance.async_add_executor_job(
                _history_rows, hass, meter, dt_util.as_utc(midnight - timedelta(days=DAYS)), dt_util.as_utc(upto))
        else:
            hours = {}
        today, usual = meter_stats.from_hours(hours, midnight, hours_in, DAYS)
        medium = meter["medium"]
        converted_today = _convert(today, unit, medium)
        converted_usual = _convert(usual, unit, medium)
        unusual, times_usual = (
            _unusual(medium, converted_today, converted_usual)
            if converted_today is not None and converted_usual is not None else (False, None)
        )
        alert = None
        background = None
        if medium == "water":
            litres = _convert_series(hours, unit, medium)
            if litres is not None:
                floor, nights = _background(litres)
                if nights and floor > 0:
                    background = {"litres_per_hour": round(floor, 2), "nights": nights}
                if leaks_enabled(hass):
                    alert = _leak(litres, _convert_rows(recent_rows, recorded_unit, medium),
                                  midnight, now, away, meter_stats.days_of_data(hours))
                last_full = upto - timedelta(hours=1)
                state = hass.states.get(meter["id"])
                # A missing bucket, an offline sensor, and movement below an alert threshold
                # are not evidence that the water stopped. Raw history is not a complete bucket.
                if (meter_rows and litres.get(last_full) == 0 and (
                    (state is None and ":" in meter["id"])
                    or (state is not None and state.state not in ("unknown", "unavailable")
                        and not state.attributes.get("restored"))
                )):
                    stopped[meter["id"]] = upto.isoformat()
        item = {"name": meter["name"], "id": meter["id"], "medium": medium, "unit": unit,
                "today": round(today, 3), "usual": round(usual, 3),
                "unusual": unusual, "times_usual": times_usual, "alert": alert,
                "background": background}
        key = medium if medium in CANONICAL else f"{medium}:{unit}"
        section = sections.setdefault(key, {"medium": medium, "unit": CANONICAL.get(medium) or unit,
                                            "today": 0.0, "usual": 0.0, "meters": [], "unconverted": []})
        section["meters"].append(item)
        if converted_today is None or converted_usual is None:
            section["unconverted"].append(meter["name"])
        else:
            section["today"] += converted_today
            section["usual"] += converted_usual
        if alert:
            alerts.append({"id": meter["id"], "name": meter["name"], "medium": medium, **alert})
    out = []
    for section in sections.values():
        total, usual_total = section["today"], section["usual"]
        unusual = False
        times_usual = None
        if section["medium"] in MIN_TODAY:
            floor = MIN_TODAY[section["medium"]]
            if usual_total > 0 and total >= floor and total >= UNUSUAL * max(usual_total, floor):
                unusual = True
                times_usual = round(total / usual_total, 1) if usual_total > 0 else None
        section["today"] = round(total, 3)
        section["usual"] = round(usual_total, 3)
        section["times_usual"] = times_usual
        section["unusual"] = unusual
        if section["unconverted"]:
            section["note"] = "One meter is in a unit that can't be compared with the others."
        out.append(section)
    return {"enabled": True, "media": out, "alerts": alerts, "note": None,
            "up_to": upto.strftime("%H:%M"), "stopped": stopped}


def _unit_of(hass: HomeAssistant, stat: str) -> str | None:
    """The unit a meter reports in."""
    if (st := hass.states.get(stat)) is not None:
        return st.attributes.get("unit_of_measurement")
    return None


def describe(report: dict[str, Any]) -> list[str]:
    """What the house says about the meters today."""
    lines: list[str] = []
    for section in report.get("media") or []:
        medium = section.get("medium")
        if not section.get("unusual"):
            continue
        times = section.get("times_usual")
        lines.append(f"{medium.capitalize()} is unusually high today: {section.get('today')} "
                     f"{section.get('unit')} so far" + (f", about {times}× the usual" if times else ""))
    for alert in report.get("alerts") or []:
        lines.append(_text(alert))
    return lines


# ----- watching -------------------------------------------------------------------------------
class MeterWatch:
    """Watches the utility meters: what is used today, and a word when the water looks like a leak."""

    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.meters")
        self.alerts: dict[str, Any] = {}
        self.noted: dict[str, str] = {}
        self._unsub = None
        self._stopped = False

    async def async_start(self) -> None:
        self._stopped = False
        data = await self._store.async_load() or {}
        self.alerts = dict(data.get("alerts") or {})
        self.noted = dict(data.get("noted") or {})
        self._unsub = async_track_time_interval(self.hass, self._every, timedelta(minutes=CHECK_MINUTES))

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        if self._unsub:
            self._unsub()
            self._unsub = None

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"alerts": self.alerts, "noted": self.noted}, 5)

    @callback
    def _every(self, _now: datetime) -> None:
        if self._stopped:
            return
        self.hass.async_create_background_task(self._async_check(), "sentient_meters")

    def _away(self) -> dict[str, Any] | None:
        """Whether everyone is out, and since when."""
        rt = self._rt()
        away = getattr(rt, "away", None) if rt is not None else None
        if away is None:
            return None
        try:
            return {"away": bool(away.everyone_away()), "since": away.away_since}
        except Exception as err:  # noqa: BLE001 - presence is not worth breaking the check over
            _LOGGER.debug("Away state unavailable: %s", err)
            return None

    async def _async_check(self) -> None:
        if self._stopped or not enabled(self.hass):
            return
        rt = self._rt()
        if rt is None:
            return
        try:
            report = await async_report(self.hass, away=self._away())
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Meter check skipped: %s", err)
            return
        now = dt_util.utcnow()
        for alert in report.get("alerts") or []:
            meter_id = alert["id"]
            previous = self.alerts.get(meter_id) or {}
            last_said = previous.get("last_said")
            said = dt_util.parse_datetime(last_said) if isinstance(last_said, str) else None
            repeat = said is not None and now - dt_util.as_utc(said) >= timedelta(hours=REPEAT_HOURS)
            if previous.get("reason") != alert.get("reason") or repeat:
                await self._say(rt, alert)
                self.alerts[meter_id] = {"reason": alert.get("reason"), "last_said": now.isoformat(),
                                         "since": alert.get("since")}
            else:
                self.alerts[meter_id] = {**previous, "since": alert.get("since")}
        active_ids = {alert["id"] for alert in report.get("alerts") or []}
        for meter_id, confirmed in (report.get("stopped") or {}).items():
            previous = self.alerts.get(meter_id)
            if not previous or meter_id in active_ids:
                continue
            since = previous.get("since") or previous.get("last_said")
            started = dt_util.parse_datetime(since) if since else None
            ended = dt_util.parse_datetime(confirmed)
            if started is None or ended is None or dt_util.as_utc(ended) <= dt_util.as_utc(started):
                continue
            self.alerts.pop(meter_id)
            await self._cleared(rt, previous)
        self._note_unusual(rt, report, now)
        self._save()

    def _note_unusual(self, rt: Any, report: dict[str, Any], now: datetime) -> None:
        """Put unusually high use on the timeline, once a day for each meter."""
        today = dt_util.as_local(now).date().isoformat()
        for section in report.get("media") or []:
            for meter in section.get("meters") or []:
                if not meter.get("unusual"):
                    continue
                if self.noted.get(meter["id"]) == today:
                    continue
                self.noted[meter["id"]] = today
                times = meter.get("times_usual")
                if times:
                    rt.timeline.add("meter", f"{meter['name']} is unusually high today: "
                                             f"{meter.get('today')} {meter.get('unit')} so far, "
                                             f"about {times}× the usual")
                else:
                    rt.timeline.add("meter", f"{meter['name']} is unusually high today: "
                                             f"{meter.get('today')} {meter.get('unit')} so far")

    async def _say(self, rt: Any, alert: dict[str, Any]) -> None:
        """Say it, and put it on the timeline where the phones can see it too."""
        text = _text(alert)
        rt.timeline.add("critical", text, alert.get("name"))
        speech = getattr(rt, "speech", None)
        if speech is None:
            return
        speakers = list(dict.fromkeys(list(speech.options.get("speakers") or [])
                                      + list(speech.options.get("fallback_speakers") or [])))
        try:
            await speech.async_say(text, "urgent", speakers or None, source="critical")
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Meter alert could not be spoken: %s", err)

    async def _cleared(self, rt: Any, previous: dict[str, Any]) -> None:
        """Say that it stopped."""
        rt.timeline.add("critical", "The water has stopped running.")
