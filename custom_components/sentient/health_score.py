"""House health score: 100 minus explained deductions, each naming its cause and what fixes it.

Optional (Settings → House health: "Health score", off by default). Plain rules, no AI. It reads what Home
Assistant already has: House health's own problems (devices offline, batteries low), update entities, the Repairs
list, the Backup integration's last successful automatic backup, and System Monitor's processor, memory and disk use
when those sensors exist. Anything it can't measure is listed as not measured and costs nothing.

Short-term load (processor and memory readings) is kept apart from accumulated neglect (everything else), so
a busy minute is never confused with a house that needs looking after. Load is refreshed from monitor state changes;
a reading older than two minutes is marked stale, retaining any last high deduction until a fresh reading or explicit
unavailable state arrives. Grace periods: a device must be offline for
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
LOAD_KEYS = ("processor_use", "memory_use_percent")
LOAD_UNMEASURED = ("processor (no usable System Monitor reading)", "memory (no usable System Monitor reading)",
                   "processor (last reported reading is stale)", "memory (last reported reading is stale)")
LOAD_STALE = timedelta(minutes=2)


def _host_sensor(hass: HomeAssistant, key: str, sources: tuple[str, ...] | None = None) -> tuple[float, str, datetime, str] | None:
    """System Monitor's reading for a measure (disk: the fullest one), with its name."""
    best: tuple[float, str, datetime, str] | None = None
    registry = er.async_get(hass)
    entries = registry.entities.values() if sources is None else (registry.async_get(entity) for entity in sources)
    for entry in entries:
        if entry is None or entry.platform != "systemmonitor" or entry.translation_key != key or entry.disabled_by:
            continue
        st = hass.states.get(entry.entity_id)
        try:
            value = float(st.state) if st is not None else math.nan
        except ValueError:
            continue
        if math.isfinite(value) and (best is None or (value, st.last_reported) > (best[0], best[2])):
            best = (value, st.name, st.last_reported, st.entity_id)
    return best


def host_load_sources(hass: HomeAssistant) -> tuple[str, ...]:
    """Only registered, enabled System Monitor processor/memory sensors."""
    return tuple(sorted(entry.entity_id for entry in er.async_get(hass).entities.values()
                        if entry.platform == "systemmonitor" and entry.translation_key in LOAD_KEYS
                        and not entry.disabled_by))


def stale_load_sources(hass: HomeAssistant, score: dict[str, Any], sources: tuple[str, ...]) -> tuple[str, ...]:
    """Subscribe to unchanged readings only while their measure is stale."""
    stale = {key for key, label in zip(LOAD_KEYS, LOAD_UNMEASURED[2:]) if label in score["not_measured"]}
    if not stale:
        return ()
    return tuple(sorted(reading[3] for key in stale if (reading := _host_sensor(hass, key, sources)) is not None))


def _load(hass: HomeAssistant, sources: tuple[str, ...] | None = None,
          now: datetime | None = None) -> tuple[list[dict], list[str]]:
    load, unmeasured = [], []
    now = now or dt_util.utcnow()
    if (cpu := _host_sensor(hass, LOAD_KEYS[0], sources)) is None:
        unmeasured.append(LOAD_UNMEASURED[0])
    else:
        stale = now - cpu[2] > LOAD_STALE
        if stale:
            unmeasured.append(LOAD_UNMEASURED[2])
        if cpu[0] > 80:
            load.append({"kind": "processor", "points": round(min(5.0, (cpu[0] - 80) / 4), 1),
                         "cause": f"Processor last reported at {cpu[0]:.0f}% (reading is stale)" if stale else f"Processor at {cpu[0]:.0f}% right now",
                         "fix": "Usually passes; if it stays high, look at what's busy (camera detection, a loop)."})
    if (mem := _host_sensor(hass, LOAD_KEYS[1], sources)) is None:
        unmeasured.append(LOAD_UNMEASURED[1])
    else:
        stale = now - mem[2] > LOAD_STALE
        if stale:
            unmeasured.append(LOAD_UNMEASURED[3])
        if mem[0] > 90:
            load.append({"kind": "memory", "points": round(min(5.0, (mem[0] - 90) / 2), 1),
                         "cause": f"Memory last reported at {mem[0]:.0f}% (reading is stale)" if stale else f"Memory at {mem[0]:.0f}% right now",
                         "fix": "Usually passes; if it stays high, restart the busiest app or add-on."})
    return load, unmeasured


def refresh_load(hass: HomeAssistant, score: dict[str, Any], sources: tuple[str, ...]) -> dict[str, Any]:
    """Replace transient load only; retain the last checked neglect evidence."""
    load, missing = _load(hass, sources)
    not_measured = [item for item in score["not_measured"] if item not in LOAD_UNMEASURED]
    # Keep the full-check ordering, including the final database note.
    index = len(not_measured) - 1 if not_measured and not_measured[-1] == "database size (no sensor in Home Assistant)" else len(not_measured)
    not_measured[index:index] = missing
    lost = sum(d["points"] for d in score["neglect"] + load)
    return {**score, "score": max(0, math.floor(100 - lost)) if lost else 100, "load": load,
            "load_points": round(sum(d["points"] for d in load), 1), "not_measured": not_measured}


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
    load, unmeasured = _load(hass, now=now)
    not_measured.extend(unmeasured)
    not_measured.append("database size (no sensor in Home Assistant)")

    lost = sum(d["points"] for d in neglect + load)
    score = max(0, math.floor(100 - lost)) if lost else 100
    return {"score": score, "neglect": neglect, "load": load,
            "neglect_points": round(sum(d["points"] for d in neglect), 1),
            "load_points": round(sum(d["points"] for d in load), 1), "not_measured": not_measured}
