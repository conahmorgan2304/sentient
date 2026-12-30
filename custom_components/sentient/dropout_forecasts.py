"""Learn recurrence from the existing House Health observations, never from silence.

The optional offline investigation switch also controls this small passive reliability measure.
Only confirmed health outages create a record. A recovery followed by the next confirmed outage
supplies a historical interval, provided the same source remained observable throughout.
Predictions made at recovery are compared with the next 24 hours of health observations.
This is about *reported* connectivity, not a guarantee of physical connectivity.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .numeric import finite_float

HORIZON = timedelta(hours=24)
MAX_GAP = timedelta(minutes=12)  # existing five-minute health checks, plus scheduling slack
KEEP = timedelta(days=30)
MAX_DEVICES = 80
MAX_INTERVALS = 10
MAX_OUTCOMES = 20
MIN_INTERVALS = 2  # explicitly a small observed sample, not a probability
OUTCOMES = ("hit", "false_alarm", "miss", "clear", "unverified")


@dataclass(frozen=True)
class Observation:
    source: str
    status: str  # online, pending (health still verifying), offline
    name: str


@dataclass
class _Seen:
    at: datetime
    status: str  # last confirmed status; pending doesn't establish a transition
    recovery: datetime | None
    observation: Observation


class DropoutForecasts:
    def __init__(self, saved: Any = None) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self._seen: dict[str, _Seen] = {}
        if not isinstance(saved, dict):
            return
        for device, row in list(saved.items())[-MAX_DEVICES:]:
            if not isinstance(row, dict) or not isinstance(row.get("source"), str):
                continue
            activity = finite_float(row.get("activity"))
            if activity is None:
                continue
            intervals = row.get("intervals")
            intervals = [v for n in intervals[-MAX_INTERVALS:]
                         if (v := finite_float(n)) is not None and 0 < v <= KEEP.total_seconds()] if isinstance(intervals, list) else []
            outcomes = row.get("outcomes")
            outcomes = [o for o in outcomes[-MAX_OUTCOMES:] if o in OUTCOMES] if isinstance(outcomes, list) else []
            if isinstance(row.get("pending"), dict):
                outcomes = [*outcomes, "unverified"][-MAX_OUTCOMES:]
            self.rows[device] = {"source": row["source"], "activity": activity,
                                 "intervals": intervals, "outcomes": outcomes}

    def clear(self) -> bool:
        changed = bool(self.rows)
        self.rows.clear()
        self._seen.clear()
        return changed

    @property
    def tracked(self) -> set[str]:
        return set(self.rows)

    def _settle(self, row: dict[str, Any], result: str, now: datetime) -> bool:
        if not row.pop("pending", None):
            return False
        outcomes = row["outcomes"]
        outcomes.append(result)
        del outcomes[:-MAX_OUTCOMES]
        row["activity"] = now.timestamp()
        return True

    def observe(self, now: datetime, observations: dict[str, Observation],
                excluded: set[str], *, paused: bool = False) -> bool:
        """Return whether persistent data changed; ordinary repeated checks do not write storage."""
        changed = False
        for device, row in list(self.rows.items()):
            if device in excluded or now.timestamp() - row["activity"] > KEEP.total_seconds():
                self.rows.pop(device)
                self._seen.pop(device, None)
                changed = True
                continue
            seen = self._seen.get(device)
            observation = observations.get(device)
            if paused or observation is None or (seen and not timedelta(0) <= now - seen.at <= MAX_GAP):
                changed |= self._settle(row, "unverified", now)
                self._seen.pop(device, None)
        if paused:
            return changed
        for device, observation in observations.items():
            if device in excluded:
                continue
            row = self.rows.get(device)
            if row is not None and row["source"] != observation.source:
                # Never transfer a previous source's intervals or results to another one.
                self.rows.pop(device)
                self._seen.pop(device, None)
                row = None
                changed = True
            if row is None:
                if observation.status != "offline" or len(self.rows) >= MAX_DEVICES:
                    continue
                row = self.rows[device] = {"source": observation.source, "activity": now.timestamp(),
                                           "intervals": [], "outcomes": []}
                changed = True
            previous = self._seen.get(device)
            status = previous.status if previous else observation.status
            recovery = previous.recovery if previous else None
            pending = row.get("pending")
            if pending:
                due = pending["through"]
                if observation.status == "offline" and now.timestamp() <= due:
                    changed |= self._settle(row, "hit" if pending["predicted"] else "miss", now)
                elif now.timestamp() >= due:
                    # A quiet result needs a confirming online observation at the end of the full
                    # continuous checking window. A pending/disconnected reading isn't a clearance.
                    result = ("false_alarm" if pending["predicted"] else "clear") if observation.status == "online" else "unverified"
                    changed |= self._settle(row, result, now)
            if previous and observation.status != "pending" and observation.status != status:
                if status == "online" and observation.status == "offline":
                    if recovery and 0 < (seconds := (now - recovery).total_seconds()) <= KEEP.total_seconds():
                        row["intervals"] = [*row["intervals"], seconds][-MAX_INTERVALS:]
                        changed = True
                    recovery = None
                    row["activity"] = now.timestamp()
                    changed = True
                elif status == "offline" and observation.status == "online":
                    recovery = now
                    row["activity"] = now.timestamp()
                    if len(row["intervals"]) >= MIN_INTERVALS:
                        # Count actual repeats within the forecast horizon. A median can hide a
                        # split sample (e.g. ten minutes and 25 hours) and imply a repeat
                        # despite only half the intervals supporting it. An even split is
                        # inconclusive, not a warning or a forecast that the device will be clear.
                        intervals = row["intervals"]
                        within = sum(seconds <= HORIZON.total_seconds() for seconds in intervals)
                        if 2 * within != len(intervals):
                            row["pending"] = {"through": (now + HORIZON).timestamp(),
                                              "predicted": 2 * within > len(intervals),
                                              "samples": len(intervals), "within_horizon": within}
                    changed = True
                status = observation.status
            self._seen[device] = _Seen(now, status, recovery, observation)
        return changed

    def report(self, now: datetime, excluded: set[str]) -> dict[str, Any]:
        upcoming = []
        totals = dict.fromkeys(OUTCOMES, 0)
        for device, row in self.rows.items():
            if device in excluded or not 0 <= now.timestamp() - row["activity"] <= KEEP.total_seconds():
                continue
            for result in row["outcomes"]:
                totals[result] += 1
            pending = row.get("pending")
            seen = self._seen.get(device)
            if (pending and pending["predicted"] and seen and seen.observation.status == "online"
                    and timedelta(0) <= now - seen.at <= MAX_GAP and now.timestamp() <= pending["through"]):
                upcoming.append({"name": seen.observation.name,
                                 "through": datetime.fromtimestamp(pending["through"], now.tzinfo).isoformat(),
                                 "samples": pending["samples"],
                                 "within_horizon": pending["within_horizon"],
                                 # Only fully checked positive forecasts contribute here.
                                 # Misses, clear forecasts and unknown outcomes aren't
                                 # evidence that a previous warning was right or wrong.
                                 "checked_hits": row["outcomes"].count("hit"),
                                 "checked_false_alarms": row["outcomes"].count("false_alarm")})
        return {"upcoming": upcoming[:6], "outcomes": totals} if upcoming or any(totals.values()) else {}
