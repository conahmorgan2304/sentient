"""Prospective evidence for reported contact openings, distinct from event familiarity.

No alerts, actions, person identification or claims about physical/open/locked state.
The existing expectations model supplies a heuristic, not a probability. Each trial
starts with a closed, real source and freezes that decision for the next hour. Only
live observations can score it. Silence, missing data and restart are not proof.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .numeric import finite_float

HORIZON = 3600
MAX_GAP = 12 * 60  # the existing ten-minute Brain tick, plus slack
MAX_SOURCES = 32
MAX_RECEIPTS = 400
KEEP = 30 * 86400
OUTCOMES = ("hit", "false_alarm", "miss", "clear", "unverified")
CLASSES = {"door", "garage_door", "opening", "window"}


@dataclass
class Trial:
    start: float
    through: float
    checked: float
    expected: bool
    source: tuple


def _source(hass: HomeAssistant, state: State | None, now: float) -> tuple | None:
    if (state is None or state.domain != "binary_sensor" or state.state not in ("on", "off")
            or state.attributes.get("device_class") not in CLASSES or state.attributes.get("restored")
            or state.attributes.get("assumed_state") or state.last_reported.timestamp() > now):
        return None
    entry = er.async_get(hass).async_get(state.entity_id)
    if (entry is None or entry.disabled_by or entry.entity_category is not None or not entry.device_id
            or not entry.config_entry_id or entry.platform in ("template", "group")):
        return None
    cfg = hass.config_entries.async_get_entry(entry.config_entry_id)
    if cfg is None or cfg.state is not ConfigEntryState.LOADED:
        return None
    return (entry.id, entry.device_id, entry.platform, entry.unique_id, cfg.entry_id,
            cfg.modified_at, state.attributes.get("device_class"))


class OpeningForecasts:
    def __init__(self) -> None:
        self.pending: dict[str, Trial] = {}
        self.receipts: list[dict[str, Any]] = []
        self.next_start = 0.0

    def dump(self) -> dict[str, Any]:
        # Do not persist source or entity identity. Pending windows survive a
        # restart only as anonymous, unverified opportunities, never as proof.
        return {"receipts": self.receipts, "pending": [t.start for t in self.pending.values()]}

    def load(self, data: Any) -> None:
        self.pending.clear()
        self.receipts.clear()
        self.next_start = 0.0
        if not isinstance(data, dict):
            return
        raw = data.get("receipts")
        if isinstance(raw, list):
            for row in raw[-MAX_RECEIPTS:]:
                if (isinstance(row, dict) and row.get("result") in OUTCOMES
                        and (start := finite_float(row.get("start"))) is not None):
                    self._receipt(start, row["result"])
        pending = data.get("pending")
        if isinstance(pending, list):
            for value in pending[-MAX_SOURCES:]:
                if (start := finite_float(value)) is not None:
                    self._receipt(start, "unverified")

    def _receipt(self, start: float, result: str) -> None:
        self.receipts.append({"start": start, "result": result})
        del self.receipts[:-MAX_RECEIPTS]

    def _settle(self, entity: str, result: str) -> None:
        if (trial := self.pending.pop(entity, None)) is not None:
            self._receipt(trial.start, result)

    def pause(self) -> None:
        for entity in list(self.pending):
            self._settle(entity, "unverified")
        self.next_start = 0.0

    def forget(self, start: float, end: float) -> None:
        # The score itself is an observation over this window. A deletion of
        # any of that period deletes the receipt, not just its original start.
        self.receipts = [r for r in self.receipts if r["start"] > end or r["start"] + HORIZON < start]
        self.pending = {e: t for e, t in self.pending.items() if t.start > end or t.through < start}

    def observe(self, hass: HomeAssistant, entity: str, old: State | None, new: State | None, now: float) -> None:
        trial = self.pending.get(entity)
        if trial is None:
            return
        if (not 0 <= now - trial.checked <= MAX_GAP or _source(hass, old, now) != trial.source
                or _source(hass, new, now) != trial.source):
            self._settle(entity, "unverified")
            return
        if old.state == "off" and new.state == "on" and now <= trial.through:
            if trial.start < now and trial.start < new.last_reported.timestamp() <= now:
                self._settle(entity, "hit" if trial.expected else "miss")
            else:
                self._settle(entity, "unverified")

    def tick(self, hass: HomeAssistant, model: Any, now: float, *, enabled: bool) -> None:
        self.receipts = [r for r in self.receipts if 0 <= now - r["start"] <= KEEP]
        if not enabled:
            self.pause()
            return
        for entity, trial in list(self.pending.items()):
            state = hass.states.get(entity)
            if (not 0 <= now - trial.checked <= MAX_GAP or _source(hass, state, now) != trial.source):
                self._settle(entity, "unverified")
            elif now >= trial.through:
                # A later genuine report from this same source is essential.
                # An unchanged cached closed state is not an observed negative.
                result = ("false_alarm" if trial.expected else "clear") if state.last_reported.timestamp() >= trial.through else "unverified"
                self._settle(entity, result)
            else:
                trial.checked = now
        if now < self.next_start:
            return
        self.next_start = now + HORIZON
        from .expectations import EXPECTED_RATE

        candidates = []
        for state in hass.states.async_all("binary_sensor"):
            if (state.state != "off" or not model.known(state.entity_id)
                    or state.entity_id in self.pending or (source := _source(hass, state, now)) is None
                    or not 0 <= now - state.last_reported.timestamp() <= MAX_GAP):
                continue
            # A count-based guess from prior familiarity, not a calibrated
            # probability. Freeze it now, before any event in this window.
            rate = model.rate(state.entity_id, "on", now + HORIZON / 2)
            expected = rate >= EXPECTED_RATE
            candidates.append((not expected, state.entity_id, source))
        # Bounded work; put expected openings first. Report raw outcomes, not
        # a misleading accuracy percentage dominated by negative forecasts.
        for negative, entity, source in sorted(candidates)[:MAX_SOURCES]:
            self.pending[entity] = Trial(now, now + HORIZON, now, not negative, source)

    def report(self, now: float) -> dict[str, Any]:
        totals = dict.fromkeys(OUTCOMES, 0)
        for row in self.receipts:
            if 0 <= now - row["start"] <= KEEP:
                totals[row["result"]] += 1
        return {"kind": "reported_contact_openings", "horizon_minutes": HORIZON // 60,
                "outcomes": totals, "pending": len(self.pending), "source_limit": MAX_SOURCES,
                "recent_receipt_limit": MAX_RECEIPTS}


def forget_dump(data: Any, start: float, end: float) -> None:
    """Scrub a saved payload without resuming a pending window. Used also for queued database writes."""
    if not isinstance(data, dict):
        return
    def keep(value: Any) -> bool:
        at = finite_float(value)
        return at is not None and (at > end or at + HORIZON < start)
    if isinstance(data.get("receipts"), list):
        data["receipts"] = [row for row in data["receipts"] if isinstance(row, dict) and keep(row.get("start"))]
    if isinstance(data.get("pending"), list):
        data["pending"] = [at for at in data["pending"] if keep(at)]
