"""House health score: 100 minus explained deductions, each naming its cause and what fixes it.

Optional (Settings → House health: "Health score", off by default). Plain rules, no AI. It reads what Home
Assistant already has: House health's own problems (devices offline, batteries low), update entities, the Repairs
list, the Backup integration's last successful automatic backup, and System Monitor's processor, memory and disk use
when those sensors exist. Anything it can't measure is listed as not measured and costs nothing.

Short-term load (processor and memory use right now) is kept apart from accumulated neglect (everything else), so
a busy minute is never confused with a house that needs looking after. Grace periods: a device must be offline for
an hour first (a day if it runs on batteries), an update must have waited a week. Exceptions: House health's ignore
list, and repairs ignored in Home Assistant, cost nothing. The score is rounded down, so 100 means nothing at all.

Points (each capped):
  device offline 3 (max 15) · battery low 1 (max 5) · update waiting 1 (max 5) · repair 2, error 4, critical 8
  (max 16) · last automatic backup over 3 days old 8, over 7 days 15, none 10 · disk over 85% 8, over 95% 15 ·
  processor over 80% up to 5 · memory over 90% up to 5
Nothing is stored.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .health import health_ignore_entities

CONF_HEALTH_SCORE = "health_score"
OFFLINE_GRACE = timedelta(hours=1)
BATTERY_DEVICE_GRACE = timedelta(days=1)
UPDATE_GRACE = timedelta(days=7)
BACKUP_STALE = timedelta(days=3)
BACKUP_VERY_STALE = timedelta(days=7)
CAPS = {"offline": 15, "battery": 5, "update": 5, "repair": 16}


def _host_sensor(hass: HomeAssistant, key: str) -> tuple[float, str] | None:
    """System Monitor's reading for a measure (disk: the fullest one), with its name."""
    best: tuple[float, str] | None = None
    for entry in er.async_get(hass).entities.values():
        if entry.platform != "systemmonitor" or entry.translation_key != key or entry.disabled_by:
            continue
        st = hass.states.get(entry.entity_id)
        try:
            value = float(st.state) if st is not None else math.nan
        except ValueError:
            continue
        if math.isfinite(value) and (best is None or value > best[0]):
            best = (value, st.name)
    return best


def _last_backup(hass: HomeAssistant) -> tuple[bool, datetime | None]:
    """(the Backup integration reports, when the last automatic backup succeeded)."""
    for entry in er.async_get(hass).entities.values():
        if entry.platform == "backup" and entry.translation_key == "last_successful_automatic_backup":
            st = hass.states.get(entry.entity_id)
            if st is None or st.state in ("unavailable",):
                return False, None
            return True, dt_util.parse_datetime(st.state) if st.state not in ("unknown", "") else None
    return False, None


def _has_battery(hass: HomeAssistant, device_id: str | None) -> bool:
    if not device_id:
        return False
    for entry in er.async_entries_for_device(er.async_get(hass), device_id):
        st = hass.states.get(entry.entity_id)
        if st is not None and st.attributes.get("device_class") == "battery":
            return True
    return False


def _repair_title(hass: HomeAssistant, issue: Any) -> str:
    """A repair as a person would read it: Home Assistant keeps only keys here, its title lives in the frontend
    (live 7 Dec the score said "Repair from homeassistant: config_entry_reauth")."""
    from homeassistant.loader import async_get_loaded_integration

    domain = getattr(issue, "issue_domain", None) or issue.domain
    try:
        owner = async_get_loaded_integration(hass, domain).name
    except Exception:  # noqa: BLE001 - not loaded (or gone): its domain is the best name there is
        owner = domain
    names = getattr(issue, "translation_placeholders", None) or {}
    key = issue.translation_key or issue.issue_id
    if key == "config_entry_reauth":
        return f"{names.get('name') or owner} needs you to sign in again"
    return f"A repair for {owner}: {str(key).replace('_', ' ')}"


def house_score(hass: HomeAssistant, health: Any, options: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    now = now or dt_util.utcnow()
    ignore = health_ignore_entities(hass, options)
    neglect: list[dict[str, Any]] = []
    load: list[dict[str, Any]] = []
    not_measured: list[str] = []
    totals: dict[str, float] = {}

    def take(group: list, kind: str, points: float, cause: str, fix: str) -> None:
        cap = CAPS.get(kind)
        have = totals.get(kind, 0.0)
        points = min(points, cap - have) if cap is not None else points
        if points <= 0:
            return
        totals[kind] = have + points
        group.append({"kind": kind, "points": round(points, 1), "cause": cause, "fix": fix})

    for issue in health.issues:  # what's cleared by hand or ignored doesn't count
        if issue.get("kind") == "offline":
            since = dt_util.parse_datetime(str(issue.get("since") or "")) or now
            grace = BATTERY_DEVICE_GRACE if _has_battery(hass, issue.get("device_id")) else OFFLINE_GRACE
            if now - since < grace:
                continue
            hours = int((now - since).total_seconds() // 3600)
            take(neglect, "offline", 3, f"{issue['name']} has been offline for {hours} h",
                 "Check its power and connection, or add it to House health's ignore list if it's retired.")
        elif issue.get("kind") == "battery":
            level = issue.get("level")
            take(neglect, "battery", 1, f"{issue['name']} is low" + (f" ({level}%)" if level is not None else ""),
                 "Replace or charge the battery.")

    for st in hass.states.async_all("update"):
        if st.state != "on" or st.entity_id in ignore or now - st.last_changed < UPDATE_GRACE:
            continue
        days = int((now - st.last_changed).total_seconds() // 86400)
        take(neglect, "update", 1, f"{st.name} has waited {days} days", "Install it from Settings, Updates.")

    from homeassistant.helpers import issue_registry as ir

    weight = {"critical": 8, "error": 4}
    for issue in ir.async_get(hass).issues.values():
        if not issue.active or issue.dismissed_version is not None:
            continue  # ignored in Home Assistant: the user's own exception
        sev = str(getattr(issue.severity, "value", issue.severity) or "warning")
        take(neglect, "repair", weight.get(sev, 2), _repair_title(hass, issue),
             "Open Settings, Repairs and follow it, or ignore it there if it doesn't matter.")

    reporting, last = _last_backup(hass)
    if not reporting:
        not_measured.append("backups (no Backup integration sensor)")
    elif last is None:
        take(neglect, "backup", 10, "No automatic backup has succeeded yet", "Set up automatic backups in Settings, System, Backups.")
    elif now - last > BACKUP_VERY_STALE:
        take(neglect, "backup", 15, f"The last automatic backup was {(now - last).days} days ago",
             "Check why automatic backups stopped (Settings, System, Backups).")
    elif now - last > BACKUP_STALE:
        take(neglect, "backup", 8, f"The last automatic backup was {(now - last).days} days ago",
             "Check automatic backups are scheduled and succeeding.")

    if (disk := _host_sensor(hass, "disk_use_percent")) is None:
        not_measured.append("disk (no System Monitor disk sensor)")
    elif disk[0] > 95:
        take(neglect, "disk", 15, f"Disk is {disk[0]:.0f}% full", "Free space: old backups, recordings or the database.")
    elif disk[0] > 85:
        take(neglect, "disk", 8, f"Disk is {disk[0]:.0f}% full", "Free space before it fills.")
    if (cpu := _host_sensor(hass, "processor_use")) is None:
        not_measured.append("processor (no System Monitor processor sensor)")
    elif cpu[0] > 80:
        take(load, "processor", min(5.0, (cpu[0] - 80) / 4), f"Processor at {cpu[0]:.0f}% right now",
             "Usually passes; if it stays high, look at what's busy (camera detection, a loop).")
    if (mem := _host_sensor(hass, "memory_use_percent")) is None:
        not_measured.append("memory (no System Monitor memory sensor)")
    elif mem[0] > 90:
        take(load, "memory", min(5.0, (mem[0] - 90) / 2), f"Memory at {mem[0]:.0f}% right now",
             "Usually passes; if it stays high, restart the busiest app or add-on.")
    not_measured.append("database size (no sensor in Home Assistant)")

    lost = sum(d["points"] for d in neglect + load)
    score = max(0, math.floor(100 - lost)) if lost else 100
    return {"score": score, "neglect": neglect, "load": load,
            "neglect_points": round(sum(d["points"] for d in neglect), 1),
            "load_points": round(sum(d["points"] for d in load), 1), "not_measured": not_measured}
