"""Bounded, exact-context state observations for the existing approved-edit review.

A matching state transition proves only that Home Assistant reported the target
state under this run's context. It is not proof of physical operation, complete
coverage, or the result of an earlier/later revision of an automation.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import timedelta
from hashlib import sha256
from typing import Any

from homeassistant.helpers import entity_registry

MAX_TARGETS = 20
MAX_PENDING = 128
REPORT_WINDOW = timedelta(minutes=5)
_STATES = {"on", "off"}
_DOMAINS = {"light", "fan", "switch", "input_boolean"}


def binding(hass, rt, entity):
    from .evidence import visible_for_monitoring
    from .llm_api import _exposed
    from .presence import area_of
    from .room_heating_history import _private_area

    entry = entity_registry.async_get(hass).async_get(entity)
    state = hass.states.get(entity)
    if (entry is None or entry.disabled_by or entry.hidden_by or state is None
            or not _exposed(hass, entity) or not visible_for_monitoring(state, True)
            or _private_area(rt, area_of(hass, entity))
            or isinstance(state.attributes.get("entity_id"), (list, tuple))):
        return None
    # A stable registry binding without persisting the underlying identifiers.
    identity = (entry.id, entry.platform, entry.unique_id, entry.config_entry_id, entry.created_at)
    return sha256(repr(identity).encode()).hexdigest()


def prepare(hass, rt, config):
    """Only literal, deterministic, rehearsal-supported on/off target sets."""
    from .rehearse import _effects, _pair_supported

    try:
        if rt is None or rt.speech.guest_mode or not _pair_supported(config):
            return None
        effects = _effects(config)
        if not 1 <= len(effects) <= MAX_TARGETS:
            return None
        targets = {}
        for entity, want in effects.items():
            if (entity.partition(".")[0] not in _DOMAINS or want not in _STATES
                    or not (registered := binding(hass, rt, entity))):
                return None
            targets[entity] = {"want": want, "binding": registered}
        return {"targets": targets, "runs": 0, "needed": 0, "matched": 0,
                "already": 0, "unknown_start": 0}
    except Exception:  # noqa: BLE001 - optional evidence cannot block an approved edit
        return None


def current(hass, rt, review):
    try:
        targets = review.get("targets")
        return (isinstance(targets, dict) and 1 <= len(targets) <= MAX_TARGETS
                and all(isinstance(target, dict) and target.get("want") in _STATES
                        and isinstance(target.get("binding"), str)
                        and binding(hass, rt, entity) == target["binding"] for entity, target in targets.items()))
    except Exception:  # noqa: BLE001 - unavailable registry evidence is unknown
        return False


def reported(state):
    return (state is not None and state.state in _STATES
            and not state.attributes.get("restored") and not state.attributes.get("assumed_state"))


def stamp(rt):
    return (getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))


class Observations:
    """Ephemeral run links; only aggregate counts are persisted in the idea."""

    def __init__(self):
        self.pending: OrderedDict[str, tuple] = OrderedDict()
        self.seen: OrderedDict[str, Any] = OrderedDict()

    def clear(self):
        self.pending.clear()
        self.seen.clear()

    def begin(self, hass, rt, item, event, review, until):
        now = event.time_fired
        deadline = min(until, now + REPORT_WINDOW)
        # No context is retained across restart, or for another run.
        while self.pending and next(iter(self.pending.values()))[2] < now:
            self.pending.popitem(last=False)
        while self.seen and next(iter(self.seen.values())) < now:
            self.seen.popitem(last=False)
        if not current(hass, rt, review) or event.context.id in self.seen:
            return
        self.seen[event.context.id] = deadline
        while len(self.seen) > MAX_PENDING:
            old_context, _ = self.seen.popitem(last=False)
            self.pending.pop(old_context, None)
        expected = {}
        review["runs"] += 1
        for entity, target in review["targets"].items():
            state = hass.states.get(entity)
            if not reported(state):
                review["unknown_start"] += 1
            elif state.state == target["want"]:
                review["already"] += 1
            else:
                review["needed"] += 1
                expected[entity] = target
        if expected:
            self.pending[event.context.id] = (item, now, deadline, expected, stamp(rt), rt.options)
        while len(self.pending) > MAX_PENDING:
            self.pending.popitem(last=False)

    def observe(self, hass, rt, event, waiting):
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if new is None or (found := self.pending.get(new.context.id)) is None:
            return False
        item, began, deadline, expected, generation, options = found
        if (not began <= event.time_fired < deadline or stamp(rt) != generation or rt.options is not options
                or rt.speech.guest_mode or not any(candidate is item for candidate in waiting)):
            self.pending.pop(new.context.id, None)
            return False
        target = expected.get(new.entity_id)
        if (event.context.id != new.context.id or event.data.get("entity_id") != new.entity_id
                or target is None or not reported(old) or not reported(new) or old.entity_id != new.entity_id
                or old.state == new.state or new.state != target["want"]
                or binding(hass, rt, new.entity_id) != target["binding"]):
            return False
        review = item["data"]["trace_review"]["device_evidence"]
        review["matched"] += 1
        expected.pop(new.entity_id)
        if not expected:
            self.pending.pop(new.context.id, None)
        return True


def summary(review, verified):
    """No inference from absent reports, completed traces, or already-correct devices."""
    if not verified or not review or not review.get("runs"):
        return {"status": "unknown", "reason": "No attributable device transition sample is available."}
    return {"status": "observed" if review["matched"] else "unknown",
            **{key: review[key] for key in ("runs", "needed", "matched", "already", "unknown_start")},
            "without_matching_report": max(0, review["needed"] - review["matched"])}


def describe(result):
    if "runs" not in result:
        return "Device response not verified: no attributable device transition sample is available."
    matched = result["matched"]
    return (f"Exact-context device reports: {matched} matching state transition{'s' if matched != 1 else ''}; "
            f"{result['already']} targets already reported the requested state when the run began; "
            f"{result['without_matching_report']} target changes without a matching report; "
            f"{result['unknown_start']} target states unavailable or unverified at the start. "
            "Unmatched reports are not proven failures, and reported transitions do not prove physical operation.")
