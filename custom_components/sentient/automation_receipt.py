"""Bounded, read-only trace observations for an approved automation edit.

Only HA's short trace metadata is inspected, never the extended trace or
its configuration/action payloads. The editor fingerprint binds the review
to the approved change at review time, not each individual retained trace.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

MAX_RETAINED = 100


def _time(value: Any) -> datetime | None:
    try:
        stamp = value if isinstance(value, datetime) else dt_util.parse_datetime(value) if isinstance(value, str) else None
    except (TypeError, ValueError):
        return None
    return stamp if stamp is not None and stamp.tzinfo is not None else None


def unique_loaded(hass: HomeAssistant, item_id: str) -> bool:
    return isinstance(item_id, str) and bool(item_id) and sum(
        s.attributes.get("id") == item_id for s in hass.states.async_all("automation")) == 1


def unknown(reason: str, start: datetime, end: datetime) -> dict[str, Any]:
    return {"status": "unknown", "reason": reason, "from": start.isoformat(), "through": end.isoformat()}


def sample(hass: HomeAssistant, item_id: str, start: datetime, end: datetime) -> dict[str, Any]:
    """Count terminal short trace observations in this exact ID and time range.

    Do not restore saved traces, change their retention or load the extended
    trace. Missing, excessive, malformed or conflicting metadata is unknown.
    """
    from homeassistant.components.trace.const import DATA_TRACE

    if not unique_loaded(hass, item_id):
        return unknown("automation missing or ambiguous", start, end)
    try:
        traces = hass.data.get(DATA_TRACE, {}).get(f"automation.{item_id}")
        if not traces:
            return unknown("no retained trace metadata", start, end)
        if len(traces) > MAX_RETAINED:
            return unknown("too many retained traces to check safely", start, end)
        counts = {"terminal": 0, "finished": 0, "errors": 0, "other": 0, "conditions_blocked": 0, "unverified": 0}
        for run_id, trace in traces.items():
            # Only short metadata; never call as_extended_dict, as_dict or
            # async_get_trace, nor restore all of HA's trace store.
            row = trace.as_short_dict()
            if (not isinstance(row, dict) or row.get("domain") != "automation"
                    or row.get("item_id") != item_id or not isinstance(run_id, str)
                    or row.get("run_id") != run_id):
                counts["unverified"] += 1
                continue
            times = row.get("timestamp")
            began = _time(times.get("start")) if isinstance(times, dict) else None
            if began is None:
                counts["unverified"] += 1
                continue
            if not start <= began < end:
                continue
            finished = _time(times.get("finish"))
            if row.get("state") != "stopped" or finished is None or not began <= finished <= end:
                counts["unverified"] += 1
                continue
            counts["terminal"] += 1
            execution = row.get("script_execution")
            if row.get("error") or execution == "error":
                counts["errors"] += 1
            elif execution == "failed_conditions":
                counts["conditions_blocked"] += 1
            elif execution == "finished":
                counts["finished"] += 1
            elif execution in ("aborted", "cancelled", "failed_single", "failed_max_runs", "disallowed_recursion_detected"):
                counts["other"] += 1
            else:
                counts["unverified"] += 1
        if not counts["terminal"]:
            return {**unknown("no retained terminal traces in this window", start, end),
                    "unverified": counts["unverified"]}
        return {"status": "observed", "from": start.isoformat(), "through": end.isoformat(), **counts}
    except Exception:  # noqa: BLE001 - never reveal raw trace errors or block an edit
        return unknown("trace metadata could not be read", start, end)


def describe(value: dict[str, Any] | None) -> str:
    if not value or value.get("status") != "observed":
        return "not verified (no reliable retained trace sample)" if value is None else f"not verified ({value.get('reason', 'no reliable retained trace sample')})"
    return (f"terminal traces: {value['terminal']}, marked finished: {value['finished']}, "
            f"errors: {value['errors']}, other stopped outcomes: {value['other']}, "
            + (f"blocked by conditions: {value['conditions_blocked']}, " if "conditions_blocked" in value else "")
            + f"unverified records: {value['unverified']}")
