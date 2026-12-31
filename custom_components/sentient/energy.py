"""Energy: what's used the most today, and anything using far more than usual.

Reads the devices already set up on Home Assistant's Energy dashboard (no list to keep
here) and the grid meter, and compares today, up to the last full hour, with the same part
of the day over the past week. Plain statistics, no AI.
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import meter_stats
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)
DAYS = 7
UNUSUAL = 2.0  # at least this many times the usual
MIN_KWH = 0.3  # ignore tiny amounts


async def _prefs(hass: HomeAssistant) -> dict[str, Any]:
    """The Energy dashboard's own settings."""
    try:
        from homeassistant.components.energy.data import async_get_manager

        manager = await async_get_manager(hass)
        return manager.data or {}
    except Exception as err:  # noqa: BLE001 - energy not set up
        _LOGGER.debug("No energy prefs: %s", err)
        return {}


def _devices(prefs: dict[str, Any], hass: HomeAssistant) -> dict[str, str]:
    """statistic id -> name, from the Energy dashboard's device list."""
    out = {}
    for dev in prefs.get("device_consumption", []) or []:
        stat = dev.get("stat_consumption")
        if stat:
            st = hass.states.get(stat)
            out[stat] = dev.get("name") or (st.name if st else stat)
    return out


def _grid(prefs: dict[str, Any]) -> set[str]:
    """Unique electricity import statistics, not whole-house consumption."""
    meters = set()
    for source in prefs.get("energy_sources", []) or []:
        if source.get("type") != "grid":
            continue
        if stat := source.get("stat_energy_from"):
            meters.add(stat)
        meters.update(flow["stat_energy_from"] for flow in source.get("flow_from", []) or []
                      if flow.get("stat_energy_from"))
    return meters


def _grid_export(prefs: dict[str, Any]) -> set[str]:
    """Explicit export counters, never inferred from net consumption."""
    meters = set()
    for source in prefs.get("energy_sources", []) or []:
        if source.get("type") != "grid":
            continue
        if stat := source.get("stat_energy_to"):
            meters.add(stat)
        meters.update(flow["stat_energy_to"] for flow in source.get("flow_to", []) or []
                      if flow.get("stat_energy_to"))
    return meters - _grid(prefs)


def _batteries(prefs: dict[str, Any], hass: HomeAssistant) -> list[dict[str, Any]]:
    """Read configured HA storage counters; a duplicate is not another battery."""
    out = []
    seen = set()
    used = _grid(prefs) | _grid_export(prefs)
    for source in prefs.get("energy_sources", []) or []:
        if source.get("type") != "battery":
            continue
        charge, discharge = source.get("stat_energy_to"), source.get("stat_energy_from")
        key = (charge, discharge)
        if key in seen or not any(key):
            continue
        seen.add(key)
        if charge == discharge or charge in used or discharge in used:
            continue
        used.update(stat for stat in key if stat)
        state = hass.states.get(charge or discharge)
        out.append({"name": source.get("name") or (state.name if state else charge or discharge),
                    "charge": charge, "discharge": discharge, "rate": source.get("stat_rate")})
    return out


def _battery_rate(hass: HomeAssistant, stat: str | None) -> float | None:
    """HA's signed storage power is positive for discharge, negative for charge."""
    state = hass.states.get(stat) if stat else None
    if state is None:
        return None
    factor = {"W": 1, "kW": 1000, "MW": 1e6, "mW": .001}.get(state.attributes.get("unit_of_measurement"))
    value = finite_float(state.state)
    return round(value * factor, 2) if value is not None and factor else None


def _observed_usage(rows: dict[str, Any], stats: set[str], midnight, hours_in: float) -> dict[str, Any] | None:
    """Do not turn absent current-day measurements into a zero reading."""
    if not stats or not all(any(midnight <= hour < midnight + timedelta(hours=hours_in)
                                 for hour in meter_stats.hourly(rows.get(stat, []))) for stat in stats):
        return None
    return _usage(rows, stats, midnight, hours_in)


def enabled(hass: HomeAssistant) -> bool:
    from .const import CONF_ENERGY, DOMAIN

    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return not entries or bool(entries[0].runtime_data.options.get(CONF_ENERGY, True))


def _price(hass: HomeAssistant) -> float | None:
    from .const import CONF_ENERGY_PRICE, DOMAIN

    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    value = entries[0].runtime_data.options.get(CONF_ENERGY_PRICE) if entries else None
    if not value:
        return None
    # in pence or cents per kWh (24.5); a rate under 1 can only be pounds or dollars (0.245, 0.1201): convert it
    rate = float(value)
    return rate * 100 if 0 < rate < 1 else rate


def currency(hass: HomeAssistant) -> tuple[str, str]:
    """(ISO code, symbol to show) — the chosen currency, else Home Assistant's own."""
    from .const import CONF_ENERGY_CURRENCY, CURRENCY_SYMBOLS, DOMAIN

    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    code = (entries[0].runtime_data.options.get(CONF_ENERGY_CURRENCY) if entries else None) or hass.config.currency or "GBP"
    code = str(code).strip().upper()
    return code, CURRENCY_SYMBOLS.get(code, f"{code} ")


def money(hass: HomeAssistant, amount: float) -> str:
    return f"{currency(hass)[1]}{amount:.2f}"


def _usage(rows: dict[str, Any], stats: set[str], midnight, hours_in: float) -> dict[str, Any]:
    """What the selected meters recorded today up to the last full hour, against the same window last week."""
    today, usual = meter_stats.today_and_usual(
        (rows.get(stat, []) for stat in sorted(stats)), midnight, hours_in, DAYS)
    item: dict[str, Any] = {"kwh": round(today, 2), "usual": round(usual, 2)}
    if today >= MIN_KWH and today >= UNUSUAL * max(usual, 0.05):
        item["unusual"] = True
        item["times_usual"] = round(today / usual, 1) if usual > 0.05 else None
    return item


async def async_report(hass: HomeAssistant, can_read=None) -> dict[str, Any]:
    if not enabled(hass):
        return {"enabled": False, "devices": [], "unusual": [], "note": "Energy insight is turned off in Sentient's settings"}
    prefs = await _prefs(hass)
    devices = _devices(prefs, hass)
    grid = _grid(prefs)
    exports = _grid_export(prefs)
    batteries = _batteries(prefs, hass)
    if can_read is not None:
        devices = {stat: name for stat,name in devices.items() if can_read(stat)}
        grid = {stat for stat in grid if can_read(stat)}
        exports = {stat for stat in exports if can_read(stat)}
        batteries = [b for b in batteries if all(not b[k] or can_read(b[k]) for k in ("charge", "discharge", "rate"))]
    if not devices and not grid and not exports and not batteries:
        return {"enabled": True, "devices": [], "unusual": [],
                "note": "No devices and no grid meter on the Energy dashboard"}
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import statistics_during_period

    now = dt_util.now()
    upto = now.replace(minute=0, second=0, microsecond=0)  # last full hour
    midnight = upto.replace(hour=0)
    start = dt_util.as_utc(midnight - timedelta(days=DAYS))
    meters = set(devices) | grid | exports | {stat for b in batteries for stat in (b["charge"], b["discharge"]) if stat}
    rows = await get_instance(hass).async_add_executor_job(
        statistics_during_period, hass, start, dt_util.as_utc(upto), meters, "hour", {"energy": "kWh"}, {"change"}
    )
    hours_in = (upto - midnight).total_seconds() / 3600
    out = [{"name": name, **_usage(rows, {stat}, midnight, hours_in)} for stat, name in devices.items()]
    out.sort(key=lambda i: i["kwh"], reverse=True)
    house = {"name": "Grid import", **_usage(rows, grid, midnight, hours_in)} if grid else None
    device_total = round(sum(i["kwh"] for i in out), 2)
    device_usual = round(sum(i["usual"] for i in out), 2)
    total = house["kwh"] if house else device_total
    total_usual = house["usual"] if house else device_usual
    price = _price(hass)
    export = _observed_usage(rows, exports, midnight, hours_in)
    storage = []
    for battery in batteries:
        charge = _observed_usage(rows, {battery["charge"]} if battery["charge"] else set(), midnight, hours_in)
        discharge = _observed_usage(rows, {battery["discharge"]} if battery["discharge"] else set(), midnight, hours_in)
        storage.append({"name": battery["name"], "power_w": _battery_rate(hass, battery["rate"]),
                        "charge_kwh": charge["kwh"] if charge else None,
                        "discharge_kwh": discharge["kwh"] if discharge else None})
    return {
        "enabled": True,
        "cost_today": round(total * price / 100, 2) if price else None,
        "currency": currency(hass)[0],
        "currency_symbol": currency(hass)[1],
        "up_to": upto.strftime("%H:%M"),
        "total_kwh": total,
        "total_scope": "grid_import" if house else "tracked_devices",
        "device_total_kwh": device_total,
        "device_data_available": _observed_usage(rows, set(devices), midnight, hours_in) is not None,
        "device_usual_kwh": device_usual,
        "usual_kwh": total_usual,
        "devices": out,
        "house": house,
        "grid_export": {"kwh": export["kwh"] if export else None} if exports else None,
        "batteries": storage,
        "unusual": [i for i in out if i.get("unusual")],
    }


def describe(report: dict[str, Any]) -> list[str]:
    lines = []
    house = report.get("house") or {}
    if house.get("unusual"):
        if house.get("times_usual"):
            lines.append(f"{house['name']} recorded {house['kwh']} kWh today, about {house['times_usual']}× its usual")
        else:
            lines.append(f"{house['name']} recorded {house['kwh']} kWh today, when it's normally next to nothing")
    for i in report.get("unusual", [])[:3]:
        if i.get("times_usual"):
            lines.append(f"{i['name']} has used {i['kwh']} kWh today, about {i['times_usual']}× its usual")
        else:
            lines.append(f"{i['name']} has used {i['kwh']} kWh today, when it's normally next to nothing")
    return lines
