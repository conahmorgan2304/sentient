"""Shared meter statistics: today's use of a utility meter against the same window over the past week.

Home Assistant's recorder keeps the change of a cumulative meter (water, gas, heat) in hourly and
five-minute buckets. These helpers turn those rows into the numbers the house compares: today's use
up to the last full hour, the median of the same window over the past week, and the same hour of the
day across those days.

Nothing here knows what a meter measures - the caller does that. A meter that was reset (a negative
change) is not consumption, so it is left out rather than counted backwards.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.util import dt as dt_util

from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

DAYS = 7  # a week of history to compare against


def row_start(row: dict[str, Any]) -> datetime | None:
    """When a statistics row starts, in local time."""
    start = row.get("start")
    if isinstance(start, (int, float)):
        try:
            return dt_util.as_local(dt_util.utc_from_timestamp(start))
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(start, datetime):
        return dt_util.as_local(start)
    return None


def row_change(row: dict[str, Any]) -> float | None:
    """The change a row records, or None when the row has none."""
    change = row.get("change")
    if not isinstance(change, (int, float)):
        return None
    return finite_float(change)


def _hour_of(when: datetime) -> datetime:
    return when.replace(minute=0, second=0, microsecond=0)


def _day_of(when: datetime) -> datetime:
    return when.replace(hour=0, minute=0, second=0, microsecond=0)


def from_hours(
    hours: dict[datetime, float],
    midnight: datetime,
    hours_in: float,
    days: int = DAYS,
) -> tuple[float, float]:
    """Today's use up to the last full hour, and the median of the same window over the past days."""
    today = 0.0
    past = [0.0] * days
    for hour_start, change in hours.items():
        day_start = _day_of(hour_start)
        if day_start == midnight:
            today += change
            continue
        ago = (midnight - day_start).days
        if 1 <= ago <= days and (hour_start - day_start).total_seconds() / 3600 < hours_in:
            past[ago - 1] += change
    return today, sorted(past)[days // 2]  # median: one odd day doesn't skew it


def today_and_usual(
    rows: Iterable[Sequence[dict[str, Any]]],
    midnight: datetime,
    hours_in: float,
    days: int = DAYS,
) -> tuple[float, float]:
    """Today's use up to the last full hour, and the median of the same window over the past days.

    `rows` holds one list of statistics rows per meter; several meters are added together, so the
    whole house can be compared with one number.
    """
    hours: dict[datetime, float] = {}
    for rows_for_meter in rows:
        for hour, change in hourly(rows_for_meter).items():
            hours[hour] = hours.get(hour, 0.0) + change
    return from_hours(hours, midnight, hours_in, days)


def hourly(rows: Iterable[dict[str, Any]]) -> dict[datetime, float]:
    """Local hour -> what the meter recorded in that hour."""
    out: dict[datetime, float] = {}
    for row in rows:
        change = row_change(row)
        when = row_start(row)
        if change is None or when is None or change < 0:
            continue
        hour = _hour_of(when)
        out[hour] = out.get(hour, 0.0) + change
    return out


def hour_of_day_median(hours: dict[datetime, float], midnight: datetime, days: int = DAYS) -> dict[int, tuple[float, int]]:
    """Median change and the number of days behind it, for each hour of the day over the past days."""
    per_hour: dict[int, list[float]] = {}
    for hour_start, change in hours.items():
        ago = (midnight - _day_of(hour_start)).days
        if not 1 <= ago <= days:
            continue
        per_hour.setdefault(hour_start.hour, []).append(change)
    out: dict[int, tuple[float, int]] = {}
    for hour, values in per_hour.items():
        values.sort()
        out[hour] = (values[len(values) // 2], len(values))
    return out


def days_of_data(hours: dict[datetime, float]) -> int:
    """How many different days the meter has readings for."""
    return len({_day_of(hour) for hour in hours})


def since(rows: Iterable[dict[str, Any]], moment: datetime) -> float:
    """What the meter recorded from `moment` onwards."""
    total = 0.0
    for row in rows:
        change = row_change(row)
        when = row_start(row)
        if change is None or when is None or change < 0:
            continue
        if when >= moment:
            total += change
    return total


def last_full_hour(hours: dict[datetime, float], now: datetime) -> datetime | None:
    """The most recent hour that has finished, or None when there is none."""
    latest = None
    for hour_start in hours:
        if hour_start + timedelta(hours=1) > now:
            continue
        if latest is None or hour_start > latest:
            latest = hour_start
    return latest


def from_history(states: Sequence[Any], kind: str | None, unit: str | None) -> dict[datetime, float]:
    """Hourly changes from raw state history, for a meter the recorder has no statistics for.

    Only cumulative meters (a running total) can be read this way; each increase is put in the hour
    it was seen in. A reading that goes backwards means the meter was reset: the difference is left
    out rather than counted as negative use.
    """
    out: dict[datetime, float] = {}
    previous: float | None = None
    for state in sorted(states, key=lambda s: s.last_updated):
        if unit is not None and state.attributes.get("unit_of_measurement") != unit:
            previous = None
            continue
        if kind is not None and state.attributes.get("state_class") != kind:
            previous = None
            continue
        value = finite_float(state.state)
        if value is None:
            previous = None
            continue
        if previous is not None and value >= previous:
            when = _hour_of(dt_util.as_local(state.last_updated))
            out[when] = out.get(when, 0.0) + value - previous
        previous = value
    return out
