"""Compare zero-estimate background AI candidates without using their answers.

Use completed provider jobs or complete recorded output, and keep aggregate
comparison evidence. The candidate cannot contribute to the delivered result.
"""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from inspect import isawaitable
import logging
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from time import monotonic

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import HassJob, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .background_review import BackgroundReview, evidence_window
from .local_shapes import LocalShape
from .model_routing import low_thinking_hint, provider_pair, reasoning_profile, stats
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

CONF_BACKGROUND_TRIAL = "ai_routing_background_trial"
CONF_LOCAL_FAULT_DRAFTS = "ai_routing_local_fault_drafts"
JOBS = frozenset({"worth saying?", "tomorrow", "overnight reflection", "the story of the day",
                  "tidy memory", "write up a fault", "briefing", "related words for memories", "daily digest"})
KEEP = 30
KEEP_SECONDS = 14 * 86400
CONF_TRIAL_DAILY_LIMIT = "ai_routing_background_trial_daily_limit"
DEFAULT_DAILY_LIMIT = 0  # adaptive, no fixed count limit
MAX_CONFIGURED_DAILY_LIMIT = 1000
MAX_PROMPT = 6000
MAX_FIELDS = 24
OPPORTUNITY_DAYS = 14
# Stable, content-free counters. Every family is bounded even if a caller
# supplies an unexpected reason; no prompt, entity ID or speech is retained.
SKIP_REASONS = frozenset({
    "attachments", "other_provider", "alternative_already_attempted", "same_provider",
    "invalid_reference", "long_prompt", "alternative_unavailable", "trial_limit",
    "provider_recovery", "busy_or_voice_active", "camera_headroom_unknown_or_busy",
    "stale_source", "interrupted_by_voice", "interrupted_by_resources_or_context",
    "no_result_watchdog", "queued_context_or_resources", "cancelled_before_dispatch",
    "provider_failed", "expired_waiting",
})
OPPORTUNITY_COUNTERS = frozenset({"considered", "deferred", "dispatched", "recorded_results",
                                   "valid", "paired_checks", "paired_passed",
                                   "subset_deferred", "subset_dispatched", "subset_recorded_results", "subset_valid",
                                   "subset_paired_checks", "subset_paired_passed",
                                   "deterministic_considered", "deterministic_dispatched",
                                   "deterministic_results", "deterministic_matched"})
# AI Task exposes a single blocking result, not a token/progress heartbeat. A generous
# no-result watchdog is the only portable way to release a stuck trial; it is
# not the foreground provider's latency target or a per-job completion deadline.
NO_RESULT_WATCHDOG_SECONDS = 600
# Cancellation does not prove that a provider has stopped computing. Give it
# recovery time only after an interruption or failure, not after a completed job.
RECOVERY_SECONDS = 60
RESOURCE_POLL_SECONDS = 5  # inspect existing state, never query Frigate or the AI
# A comparison whose caller can prove its source is still current waits for a
# quiet moment, so a paid reference isn't thrown away because the house was busy.
# Held in memory only, one per kind of job.
MAX_WAITING = 4
WAIT_SECONDS = 1800
WAIT_CHECK_SECONDS = 60  # looks at existing state only, and only while something waits
MAX_TRIAL_MS = 600000
LOCAL_FAULT_TASK = "Sentient: local fault draft"
LOCAL_FAULT_MAX_PROMPT = 12000  # bounded generic source and redacted counts, never household scripts
TRIAL_CHECK = ContextVar("sentient_trial_evidence_check", default=None)
READINESS_SAMPLES = 20
READINESS_REVIEWS = 5
QUALITY_RECOVERY_SAMPLES = 5
# Only the ordinary plain-text background jobs can currently be auto-routed.
QUALITY_ROUTED_FAMILIES = frozenset({"briefing", "daily digest"})
GUARDED_FAMILIES = {"briefing", "worth saying?", "the story of the day", "write up a fault", "tidy memory", "related words for memories", "daily digest"}
DECISION_FAMILIES = {"worth saying?", "tomorrow"}
# These callers explicitly select smart_ai_task ahead of the ordinary provider.
SMART_FAMILIES = {"overnight reflection", "write up a fault"}
DETERMINISTIC_FAMILIES = frozenset({"briefing", "the story of the day", "overnight reflection"})


@dataclass(frozen=True, slots=True)
class _RecordedReference:
    kind: str
    shape: LocalShape
    value: dict | str
    current: Callable[[], bool]


@contextmanager
def evidence_check(kind, check, *, current=None, tag_subset=None, local_shape=None, recorded_probe=None):
    """Supply an existing caller's local guard, never a field sent to a model."""
    token = TRIAL_CHECK.set((kind, check, current, tag_subset, local_shape, recorded_probe))
    try:
        yield
    finally:
        TRIAL_CHECK.reset(token)


async def checked(check, value):
    try:
        result = check(value)
        if isawaitable(result):
            result = await result
        return result if type(result) is bool else None
    except Exception:  # noqa: BLE001 - diagnostic only, never affect an ordinary answer
        return None



def profile(options):
    pair = provider_pair(options)
    if (not options.get(CONF_BACKGROUND_TRIAL) or not pair
            or type(options.get("ai_routing_alternative_cost")) not in (int, float)
            or options["ai_routing_alternative_cost"] != 0):
        return None
    return [*pair, reasoning_profile(options), options.get("smart_ai_task")]


def local_fault_enabled(options):
    return options.get(CONF_LOCAL_FAULT_DRAFTS) is True and options.get("ai_routing_enabled") is True


def local_fault_provider(options, ordinary):
    """The administrator explicitly confirms the zero-estimate alternative is local.

    No calibration score establishes suitability for prose or code. This route
    is separate from the learn-only trial; its output is always an untried draft.
    """
    pair = provider_pair(options)
    cost = options.get("ai_routing_alternative_cost")
    if (local_fault_enabled(options) and pair and type(cost) in (float, int)
            and cost == 0 and pair[1] != ordinary):
        return pair[1]
    return None


def daily_limit(options):
    raw = options.get(CONF_TRIAL_DAILY_LIMIT, DEFAULT_DAILY_LIMIT)
    value = finite_float(raw)
    # A malformed setting must not accidentally enable unlimited comparisons.
    return (int(value) if type(raw) is not bool and value is not None
            and value.is_integer() and 0 <= value <= MAX_CONFIGURED_DAILY_LIMIT else 12)


def family(data):
    name = data.get("task_name")
    if not isinstance(name, str) or not name.startswith("Sentient: "):
        return None
    kind = name.removeprefix("Sentient: ")
    return kind if kind in JOBS else None


def valid_output(schema, value):
    """Conservative shape check for the bounded text/boolean/select schemas.

    This is not a test of factual accuracy or the quality of written prose.
    """
    if (not isinstance(schema, dict) or not 0 < len(schema) <= MAX_FIELDS
            or not isinstance(value, dict) or not set(value) <= set(schema)):
        return False
    for key, field in schema.items():
        if not isinstance(field, dict) or not isinstance(field.get("selector"), dict):
            return False
        select = field["selector"]
        if len(select) != 1:
            return False
        typ, config = next(iter(select.items()))
        if typ not in {"boolean", "text", "select"} or not isinstance(config, dict):
            return False
        if key not in value or value[key] is None:
            if field.get("required"):
                return False
            continue
        item = value[key]
        if typ == "boolean" and type(item) is not bool:
            return False
        if typ == "text":
            if config.get("multiple"):
                if not isinstance(item, list) or len(item) > 20 or any(not isinstance(v, str) or len(v) > 6000 for v in item):
                    return False
            elif not isinstance(item, str) or len(item) > 6000:
                return False
        if typ == "select":
            options = config.get("options")
            if not isinstance(options, list) or not isinstance(item, str) or not any(
                    item == (option.get("value") if isinstance(option, dict) else option) for option in options):
                return False
    if value.get("speak") is True:
        if not isinstance(value.get("message"), str) or not value["message"].strip():
            return False
        if "topic_id" in schema and (not isinstance(value.get("topic_id"), str) or not value["topic_id"].strip()):
            return False
    return True


def decision(kind, schema, value):
    """Only compare explicit decisions, never imply that words mean the same thing."""
    if kind not in {"worth saying?", "tomorrow"} or "speak" not in schema:
        return None
    return (value.get("speak"), value.get("question") is True if "question" in schema else None,
            value.get("topic_id") or "" if "topic_id" in schema else None)


def resources_ready(hass, rt):
    """Use existing passive Frigate readings; do not poll."""
    # Reuse Home Assistant's own passive System Monitor entities, where
    # installed. A configured but stale/unknown sensor is not headroom.
    from .health_score import LOAD_KEYS, LOAD_STALE, _host_sensor, host_load_sources
    from homeassistant.helpers import entity_registry

    sources = host_load_sources(hass)
    registry = entity_registry.async_get(hass)
    keys = {entry.translation_key for entity in sources if (entry := registry.async_get(entity)) is not None}
    now = dt_util.utcnow()
    for key, ceiling in zip(LOAD_KEYS, (80, 85), strict=True):
        if key not in keys:
            continue  # optional System Monitor integration may not exist
        reading = _host_sensor(hass, key, sources)
        if reading is None or not 0 <= (now - reading[2]).total_seconds() <= LOAD_STALE.total_seconds():
            return False
        if not 0 <= reading[0] < ceiling:
            return False
    monitor = getattr(rt, "frigate_health", None)
    if (not hass.config_entries.async_entries("frigate")
            and not getattr(monitor, "mqtt_only_in_use", lambda: False)()):
        return True
    if monitor is None or not monitor.stats_fresh() or not monitor.stats:
        return False
    from .frigate_health import camera_rates_ready

    if not camera_rates_ready(monitor.stats):
        return False
    reading = monitor.load_reading()
    if not isinstance(reading, dict) or reading.get("all_camera_rates_ready") is not True:
        return False
    load = finite_float(reading.get("load"))
    # A fresh FPS report without a usable load report cannot establish
    # the headroom of a shared Frigate/AI machine.
    return load is not None and 0 <= load < 70


class BackgroundTrial:
    def __init__(self, owner):
        self.owner = owner
        self.rows = {}
        self.checks = {}
        # One adverse-evidence timestamp per reason and family, with no content.
        # Retain the hold for this configured trial profile until evidence improves;
        # expiry of the underlying comparison alone is not a quality recovery.
        self.quality_holds = {}
        self.skips = {}
        self.opportunities = {}
        self.active_kind = None
        self.day = ""
        self.attempts = 0
        self.task = None
        self._waiting = {}  # kind -> (resume, expires, stale_reason); never persisted
        self._wake = None
        self._interrupted = False
        self.recovery_until = 0.0
        self.review = BackgroundReview(owner.hass)
        from .background_fixtures import BackgroundFixtureLab

        self.fixture_lab = BackgroundFixtureLab(owner)

    def cancel(self):
        """Drop everything: settings, privacy, guest mode, switch-off or unload."""
        waiting, self._waiting = self._waiting, {}
        for kind in waiting:
            self.skip("queued_context_or_resources", kind)
        self._disarm()
        self._interrupted = False
        self._stop_task()

    def interrupt(self):
        """Yield to voice or the cameras now. What is waiting stays waiting."""
        self._interrupted = True
        self._stop_task()

    def _stop_task(self):
        if self.task is not None and not self.task.done():
            self.task.cancel()

    def _disarm(self):
        if self._wake is not None:
            self._wake()
            self._wake = None

    def _arm(self):
        if self._wake is None and self._waiting:
            self._wake = async_call_later(
                self.owner.hass, WAIT_CHECK_SECONDS, HassJob(self._woken, cancel_on_shutdown=True))

    @callback
    def _woken(self, _now=None):
        self._wake = None
        self._drain()

    def _prune_waiting(self):
        """Release expired or superseded snapshots before they block fresh work."""
        now = monotonic()
        for kind, (_, expires, stale_reason) in list(self._waiting.items()):
            try:
                reason = stale_reason()
            except Exception:  # noqa: BLE001 - an uncertain snapshot is not safe to retain
                reason = "cancelled"
            if reason is None and now >= expires:
                reason = "expired_waiting"
            if reason is not None:
                del self._waiting[kind]
                # Privacy, profile and settings invalidation must not recreate
                # counters for a cleared or obsolete comparison.
                if reason != "cancelled":
                    self.skip(reason, kind)

    def _drain(self):
        """Start the oldest waiting comparison, if this is a quiet moment."""
        if not self._waiting:
            return
        self._prune_waiting()
        now = monotonic()
        if (self.task is None and self._waiting and self.recovery_until <= now
                and not self.owner._background_busy()):
            kind = next(iter(self._waiting))
            resume, expires, _stale_reason = self._waiting.pop(kind)
            from contextvars import Context

            # Do not inherit another caller's receipt or review ContextVars.
            try:
                Context().run(resume, expires)
            except Exception:  # noqa: BLE001 - optional comparison must not disrupt HA
                self.skip("queued_context_or_resources", kind)
        self._arm()

    def clear(self):
        self.cancel()
        self.rows.clear()
        self.checks.clear()
        self.quality_holds.clear()
        self.review.clear()
        self.fixture_lab.clear()
        self.skips.clear()
        self.opportunities.clear()
        self.day, self.attempts = "", 0

    def _profile(self):
        key = profile(self.owner.options)
        identities = getattr(self.owner, "_provider_identities", None) or {}
        # Backup responses are not comparisons. Only the candidate and its
        # possible reference providers define the trial evidence.
        relevant = {p: value for p, value in identities.items() if key and p in (key[0], key[1], key[3])}
        return [*key, relevant] if key and relevant else key

    def _dates(self):
        today = dt_util.now().date()
        return [(today - timedelta(days=i)).isoformat() for i in range(OPPORTUNITY_DAYS)]

    def _trim_opportunities(self):
        allowed = set(self._dates())
        self.opportunities = {d: rows for d, rows in self.opportunities.items() if d in allowed}

    def _count(self, kind, counter):
        if kind not in JOBS or counter not in OPPORTUNITY_COUNTERS | SKIP_REASONS:
            return
        self._trim_opportunities()
        row = self.opportunities.setdefault(self._dates()[0], {}).setdefault(kind, {})
        row[counter] = min(10000, row.get(counter, 0) + 1)

    def skip(self, reason, kind=None):
        if reason not in SKIP_REASONS:
            return
        self.skips[reason] = min(10000, self.skips.get(reason, 0) + 1)
        self._count(kind or self.active_kind, reason)
        self.owner._save()

    def _opportunity_report(self):
        self._trim_opportunities()

        def aggregate(days):
            by_job = {}
            for rows in days:
                for kind, row in rows.items():
                    out = by_job.setdefault(kind, {})
                    for key, value in row.items():
                        out[key] = out.get(key, 0) + value
            return {kind: {**{k: row.get(k, 0) for k in sorted(OPPORTUNITY_COUNTERS)},
                           "skipped_by_reason": {k: row[k] for k in sorted(SKIP_REASONS) if row.get(k)}}
                    for kind, row in sorted(by_job.items())}

        return {"window_days": OPPORTUNITY_DAYS, "scope": "completed_provider_responses",
                "subset_scope": "diagnostic_only_not_readiness",
                "deterministic_scope": "completed_recorded_output_diagnostic_only",
                "today": aggregate([self.opportunities.get(self._dates()[0], {})]),
                "retained": aggregate(self.opportunities.values())}

    def _restore_opportunities(self, value):
        if not isinstance(value, dict):
            return
        for day in self._dates():
            rows = value.get(day)
            if not isinstance(rows, dict):
                continue
            clean = {kind: {k: v for k, v in rows[kind].items()
                            if k in OPPORTUNITY_COUNTERS | SKIP_REASONS and type(v) is int and 0 < v <= 10000}
                     for kind in JOBS & rows.keys() if isinstance(rows[kind], dict)}
            if clean:
                self.opportunities[day] = clean

    def _roll(self):
        today = dt_util.now().date().isoformat()
        if self.day != today:
            self.day, self.attempts = today, 0
        now = dt_util.utcnow().timestamp()
        for collection in (self.rows, self.checks):
            for kind in list(collection):
                collection[kind] = deque((row for row in collection[kind] if 0 <= now - row[0] <= evidence_window(kind)), maxlen=KEEP)
                if not collection[kind]:
                    collection.pop(kind)
        # Guard measurements belong to the same retained comparison, not old
        # samples which have since fallen out of the rolling window.
        for kind in list(self.checks):
            stamps = {row[0] for row in self.rows.get(kind, ())}
            self.checks[kind] = deque((row for row in self.checks[kind] if row[0] in stamps), maxlen=KEEP)
            if not self.checks[kind]:
                self.checks.pop(kind)
        return now

    def _budget_dispatches(self) -> int:
        # Model/profile changes invalidate evidence, while usage still records
        # the calls that consumed today's allowance. The older profile count
        # can be larger on installations without the equivalent usage record.
        return max(self.attempts, self.owner.routing_usage.trial_dispatches_today())

    def _sync_quality_holds(self):
        """Negative evidence can veto a previously authorised route, never authorise one.

        Only an independently checked original that passed and a candidate
        that failed, or a real administrator rejection, establishes a hold.
        Missing checks, interruptions, timeouts and format errors alone do not.
        Require later good comparisons or reviews before releasing the hold;
        the existing service reliability and cost rules still decide routing.
        """
        self._roll()
        if not self._profile():
            return
        reviewed = self.review.saved()
        for kind in QUALITY_ROUTED_FAMILIES:
            holds = self.quality_holds.get(kind, {})
            now = dt_util.utcnow().timestamp()
            checks = [row for row in self.checks.get(kind, ()) if 0 <= now - row[0] <= KEEP_SECONDS]
            reviews = [row for row in reviewed.get(kind, ()) if 0 <= now - row[0] <= KEEP_SECONDS]
            guard_failure = max((stamp for stamp, primary, candidate in checks if primary and not candidate), default=None)
            rejected = max((stamp for stamp, verdict in reviews if verdict == "reject"), default=None)
            for reason, latest in (("guard_failed", guard_failure), ("review_rejected", rejected)):
                if latest is not None:
                    holds[reason] = max(latest, holds.get(reason, latest))
            if "guard_failed" in holds and sum(
                    primary and candidate and stamp > holds["guard_failed"]
                    for stamp, primary, candidate in checks) >= QUALITY_RECOVERY_SAMPLES:
                holds.pop("guard_failed")
            if "review_rejected" in holds and sum(
                    verdict == "accept" and stamp > holds["review_rejected"]
                    for stamp, verdict in reviews) >= READINESS_REVIEWS:
                holds.pop("review_rejected")
            if holds:
                self.quality_holds[kind] = holds
            else:
                self.quality_holds.pop(kind, None)

    def routing_hold(self, data):
        """Check only the existing background request, without calling a model."""
        kind = family(data)
        if kind not in QUALITY_ROUTED_FAMILIES or not profile(self.owner.options):
            return None
        self._sync_quality_holds()
        holds = self.quality_holds.get(kind, {})
        return "guard_failed" if "guard_failed" in holds else ("review_rejected" if holds else None)

    def saved(self):
        key = self._profile()
        if not key:
            return None
        self._sync_quality_holds()
        self._trim_opportunities()
        return {"profile": key, "day": self.day, "attempts": self.attempts,
                "quality_holds": {kind: dict(holds) for kind, holds in self.quality_holds.items()},
                "opportunities": deepcopy(self.opportunities),
                "fixture_lab": self.fixture_lab.saved(),
                "rows": {kind: list(rows) for kind, rows in self.rows.items()},
                "reviews": self.review.saved(),
                "checks": {kind: list(rows) for kind, rows in self.checks.items()}}

    def restore(self, value):
        key = self._profile()
        if not key or not isinstance(value, dict) or value.get("profile") != key:
            return
        # Earlier releases could compare the selected smart provider against
        # itself when it was also configured as the trial alternative. Those
        # two caller families have no independent comparison in that profile.
        # Preserve real dispatch totals and all other job families.
        permitted = JOBS - SMART_FAMILIES if key[3] == key[1] else JOBS
        self.review.restore(value.get("reviews"), permitted)
        self._restore_opportunities(value.get("opportunities"))
        self.fixture_lab.restore(value.get("fixture_lab"))
        now = dt_util.utcnow().timestamp()
        holds = value.get("quality_holds")
        if isinstance(holds, dict):
            for kind in QUALITY_ROUTED_FAMILIES & permitted:
                if not isinstance(row := holds.get(kind), dict):
                    continue
                clean = {reason: stamp for reason in ("guard_failed", "review_rejected")
                         if type(row.get(reason)) in (float, int)
                         and (stamp := finite_float(row[reason])) is not None and 0 <= stamp <= now}
                if clean:
                    self.quality_holds[kind] = clean
        if value.get("day") == dt_util.now().date().isoformat() and type(value.get("attempts")) is int:
            self.day, self.attempts = value["day"], max(0, value["attempts"])
        for kind, rows in (value.get("rows") or {}).items() if isinstance(value.get("rows"), dict) else ():
            if kind not in permitted or not isinstance(rows, list):
                continue
            clean = []
            for row in rows[-KEEP:]:
                if not isinstance(row, (list, tuple)) or len(row) != 4:
                    continue
                stamp, valid, agrees, ms = row
                stamp = finite_float(stamp)
                if (stamp is not None and 0 <= now - stamp <= evidence_window(kind) and type(valid) is bool
                        and (agrees is None or type(agrees) is bool) and type(ms) is int and 0 <= ms <= MAX_TRIAL_MS):
                    clean.append((stamp, valid, agrees, ms))
            if clean:
                self.rows[kind] = deque(clean, maxlen=KEEP)

        for kind, rows in (value.get("checks") or {}).items() if isinstance(value.get("checks"), dict) else ():
            if kind not in permitted or kind not in GUARDED_FAMILIES or not isinstance(rows, list):
                continue
            clean = []
            for row in rows[-KEEP:]:
                if not isinstance(row, (list, tuple)) or len(row) != 3:
                    continue
                stamp, primary, candidate = row
                stamp = finite_float(stamp)
                if (stamp is not None and 0 <= now - stamp <= evidence_window(kind)
                        and type(primary) is bool and type(candidate) is bool):
                    clean.append((stamp, primary, candidate))
            if clean:
                self.checks[kind] = deque(clean, maxlen=KEEP)

    def readiness(self):
        """Show evidence gaps, never authority. A local guard is not semantic proof."""
        self._sync_quality_holds()
        reviewed = self.review.saved()
        fixtures = {row["job"]: row for row in self.fixture_lab.report()["families"]}
        key = self._profile()
        result = []
        for kind in sorted(JOBS):
            rows = list(self.rows.get(kind, ()))
            checks = list(self.checks.get(kind, ()))
            reviews = reviewed.get(kind, ())
            valid = sum(row[1] for row in rows)
            decisions = [row[2] for row in rows if row[2] is not None]
            agreed = sum(decisions)
            primary_passed = sum(row[1] for row in checks)
            candidate_passed = sum(row[2] for row in checks)
            accepted = sum(row[1] == "accept" for row in reviews)
            if key and key[3] == key[1] and kind in SMART_FAMILIES:
                reason = "same_provider"
            elif "guard_failed" in self.quality_holds.get(kind, {}):
                reason = "guard_failed"
            elif "review_rejected" in self.quality_holds.get(kind, {}):
                reason = "more_reviews"
            elif valid < len(rows):
                reason = "format_failed"
            elif candidate_passed < len(checks) or primary_passed < len(checks):
                reason = "guard_failed"
            elif agreed < len(decisions):
                reason = "decision_disagreement"
            elif len(rows) < READINESS_SAMPLES:
                reason = "more_comparisons"
            elif kind in DECISION_FAMILIES and len(decisions) < READINESS_SAMPLES:
                reason = "missing_checks"
            elif kind not in GUARDED_FAMILIES or len(checks) < READINESS_SAMPLES:
                reason = "missing_checks"
            elif accepted < READINESS_REVIEWS or accepted != len(reviews):
                reason = "more_reviews"
            else:
                reason = "not_semantic_proof"
            result.append({"job": kind, "samples": len(rows), "target": READINESS_SAMPLES,
                           "valid": valid, "decisions": len(decisions), "agreed": agreed,
                           "checks": len(checks), "primary_passed": primary_passed, "candidate_passed": candidate_passed,
                           "reviewed": len(reviews), "accepted": accepted, "review_target": READINESS_REVIEWS,
                           "readiness_window_days": evidence_window(kind) // 86400,
                           "routing_quality_window_days": KEEP_SECONDS // 86400,
                           "fixture_passed": fixtures.get(kind, {}).get("passed", 0),
                           "fixture_target": fixtures.get(kind, {}).get("target", 0),
                           "fixture_production_credit": False,
                           "reason": reason, "routing_quality_hold": bool(self.quality_holds.get(kind)),
                           "eligible_to_serve": False})
        return result

    def report(self):
        if not self._profile():
            return {"enabled": False}
        self._roll()
        jobs = []
        for kind, rows in sorted(self.rows.items()):
            decisions = [row[2] for row in rows if row[2] is not None]
            jobs.append({"job": kind, "samples": len(rows), "valid": sum(row[1] for row in rows),
                         "decisions": len(decisions), "agreed": sum(decisions),
                         "p95_ms": stats([(row[1], row[3]) for row in rows], minimum=1)["p95_ms"],
                         "watchdog_ms": NO_RESULT_WATCHDOG_SECONDS * 1000})
        return {"enabled": True, "attempts_today": self.attempts, "attempts_today_scope": "actual_local_dispatches_including_subsets",
                "budget_dispatches_today": self._budget_dispatches(), "daily_limit": daily_limit(self.owner.options), "jobs": jobs,
                "skips": dict(self.skips), "waiting": len(self._waiting), "serving": False, "readiness": self.readiness(),
                "opportunities": self._opportunity_report(),
                "fixture_lab": self.fixture_lab.report()}

    async def async_fault_draft(self, rt, data, current, validate):
        """One real local-only draft. Share the alternative slot with all trials.

        Return (status, answer, attempted). Defer for contention/privacy/budget
        rather than starting another job. On a usable context but unsupported or
        failed provider, the caller can use its original provider once. Never
        record this as a successful calibration sample or ordinary AI health.
        """
        from .ai import _structured
        from .outside import QUOTED_RULE
        from .selftest import ACTIVE

        owner = self.owner
        options = owner.options
        if not current() or ACTIVE.get() or owner.capped:
            return "defer", None, False
        if owner._background_busy() or not resources_ready(owner.hass, rt):
            return "defer", None, False
        provider = local_fault_provider(options, data.get("entity_id"))
        if not provider:
            return "fallback", None, False
        if self.recovery_until and monotonic() < self.recovery_until:
            return "defer", None, False
        state = owner.hass.states.get(provider)
        # AI Task entities need not have a meaningful state; only absence or
        # explicit unavailability establishes that the service cannot be used.
        if state is None or state.state == "unavailable":
            return "fallback", None, False
        prompt, schema = data.get("instructions"), data.get("structure")
        if (data.get("task_name") != "Sentient: write up a fault" or data.get("attachments")
                or not isinstance(prompt, str) or not isinstance(schema, dict)):
            return "defer", None, False
        hint = low_thinking_hint(options)
        prompt += "\nOnly suggest a change to the exact source file shown in this request. If the cause cannot be established, say so.\n"
        prompt += QUOTED_RULE
        job = _structured({"task_name": LOCAL_FAULT_TASK, "entity_id": provider,
                           "instructions": prompt, "structure": deepcopy(schema)})
        if hint:
            job["instructions"] += "\n" + hint
        if len(job["instructions"]) > LOCAL_FAULT_MAX_PROMPT:
            return "fallback", None, False
        owner._routing_alternative_busy = True
        attempted = False

        def ready():
            return (owner.options is options and current()
                    and not owner._voice_active() and not getattr(owner, "_routing_calibrating", False)
                    and resources_ready(owner.hass, rt))

        async def draft():
            nonlocal attempted
            if not ready() or not owner.spend("fault write-up"):
                return "defer", None
            attempted = True
            owner._roll()
            owner.service_attempts += 1
            owner.note_routing_usage("fault_draft_calls")
            owner._record_call(job)
            owner._save()

            @callback
            def interrupt(event):
                state = event.data.get("new_state")
                if (state is not None and state.entity_id.startswith("assist_satellite.")
                        and state.state in {"listening", "processing", "responding"}):
                    self.interrupt()

            unsubscribe = owner.hass.bus.async_listen(EVENT_STATE_CHANGED, interrupt)

            async def watch_resources():
                while True:
                    await asyncio.sleep(RESOURCE_POLL_SECONDS)
                    if not ready():
                        self.interrupt()
                        return

            watcher = asyncio.create_task(watch_resources())
            try:
                # AI Task has no progress heartbeat. This is a no-result
                # watchdog, not the foreground latency target.
                async with asyncio.timeout(NO_RESULT_WATCHDOG_SECONDS):
                    result = await owner._async_service(job)
                    value = result.get("data") if isinstance(result, dict) else None
                    if not ready():
                        return "defer", None
                    if valid_output(schema, value) and await validate(value):
                        return ("local", value) if ready() else ("defer", None)
                    self.recovery_until = monotonic() + RECOVERY_SECONDS
                    return ("fallback", None) if ready() else ("defer", None)
            except Exception:  # noqa: BLE001 - one ordinary fallback, never alter health/calibration
                self.recovery_until = monotonic() + RECOVERY_SECONDS
                return ("fallback", None) if ready() else ("defer", None)
            finally:
                unsubscribe()
                watcher.cancel()
                with suppress(asyncio.CancelledError):
                    await watcher

        try:
            task = owner.hass.async_create_background_task(draft(), LOCAL_FAULT_TASK)
        except Exception:
            owner._routing_alternative_busy = False
            raise
        self.task = task
        try:
            status, result = await task
            return status, result, attempted
        except asyncio.CancelledError:
            # Cancellation may not stop inference upstream. Leave a recovery
            # pause before the next local trial. Do not start a cloud retry.
            self.recovery_until = monotonic() + RECOVERY_SECONDS
            if (caller := asyncio.current_task()) is not None and caller.cancelling():
                raise
            return "defer", None, attempted
        finally:
            if self.task is task:
                self.task = None
                owner._routing_alternative_busy = False

    def consider_recorded(self, kind: str, shape: LocalShape, value: dict | str, current: Callable[[], bool]) -> bool:
        """Compare a complete recorded result on the verified local runner, without a paid reference."""
        from .background_fixtures import configured_candidate
        from .selftest import ACTIVE

        if kind not in DETERMINISTIC_FAMILIES or ACTIVE.get() or not profile(self.owner.options):
            return False
        try:
            if configured_candidate(self.owner) is None:
                return False
            self.owner.refresh_provider_identities()
            return bool(self.consider(None, None, _recorded=_RecordedReference(kind, shape, value, current)))
        except Exception:  # noqa: BLE001 - diagnostic failures must not affect a completed answer
            _LOGGER.debug("Could not start a recorded-output AI comparison", exc_info=True)
            return False

    def consider(self, data, response, original_structure=None, *, alternative_attempted=False,
                 _deferred=False, _tag_subset=False, _recorded: _RecordedReference | None = None,
                 _expires=None, _retried=False, _prepared_shape: LocalShape | None = None):
        """Start a bounded comparison after a provider response or complete recorded output.

        The caller returns independently of this diagnostic.
        """
        owner = self.owner
        options = owner.options
        key, kind = self._profile(), _recorded.kind if _recorded else family(data)
        if not key or not kind:
            return
        from .llm_api import _runtime
        rt = _runtime(owner.hass)
        if rt is None or rt.ai is not owner or rt.speech.guest_mode:
            return
        if not _deferred:
            self._count(kind, "deterministic_considered" if _recorded else "considered")
        if _recorded is None:
            if data.get("attachments"):
                self.skip("attachments", kind)
                return
            if data.get("entity_id") not in (key[0], key[1], key[3]):
                self.skip("other_provider", kind)
                return
            if alternative_attempted:
                # The ordinary route already tried this exact alternative.
                # An extra local call would obscure the original failure.
                self.skip("alternative_already_attempted", kind)
                return
            if data["entity_id"] == key[1]:
                # A routed or explicitly selected local answer is not an independent reference.
                self.skip("same_provider", kind)
                return
        schema = original_structure if isinstance(original_structure, dict) else (data or {}).get("structure")
        result = _recorded.value if _recorded else (response.get("data") if isinstance(response, dict) else None)
        # A one-language briefing and a written digest ask for plain text;
        # a split spoken/written briefing asks for a structured pair. Neither
        # a string nor a matching structure is evidence of factual accuracy.
        plain_text = (kind in {"briefing", "daily digest"} and original_structure is None
                      and (data or {}).get("structure") is None)

        def valid_format(value):
            if _recorded:
                # The exact, typed contract already decoded the wire answer.
                return isinstance(value, type(result)) and bool(value)
            if plain_text:
                return isinstance(value, str) and bool(value.strip()) and len(value) <= 6000
            return valid_output(schema, value)

        if not valid_format(result):
            self.skip("invalid_reference", kind)
            return
        hint = low_thinking_hint(options)
        shape = _recorded.shape if _recorded else _prepared_shape
        if _prepared_shape is not None:
            from .background_fixtures import configured_candidate

            if configured_candidate(owner) != key[1]:
                self.skip("alternative_unavailable", kind)
                return
        prompt = self._compact_prompt(shape) if shape else data.get("instructions")
        evidence = None if _recorded else TRIAL_CHECK.get()
        partial = _tag_subset and kind == "related words for memories"
        # A real local tagging caller can choose a small exact-ID subset even
        # when the full prompt fits. A partial comparison never earns readiness.
        subset = (evidence[3] if not partial and _prepared_shape is None and kind == "related words for memories"
                  and evidence and evidence[0] == kind and len(evidence) > 3
                  and evidence[2] is not None else None)
        selected = subset(data, result, hint) if callable(subset) else None

        def compact_adapter(original, reference):
            adapter = evidence[4] if evidence and evidence[0] == kind and len(evidence) > 4 else None
            if not callable(adapter):
                return None
            from .background_fixtures import configured_candidate

            if configured_candidate(owner) != key[1]:
                return None
            try:
                adapted = adapter(original, reference)
                if adapted is not None and len(self._compact_prompt(adapted)) + len(hint) + 1 <= MAX_PROMPT:
                    return adapted
            except Exception:  # noqa: BLE001 - diagnostic must never disrupt ordinary work
                pass
            return None

        # A complete source-bound contract may be much smaller than the
        # ordinary primary prompt. Bound the actual local request, not the
        # unrelated full primary context. Keep any tag subset decision intact.
        if (selected is None and shape is None and isinstance(prompt, str)
                and len(prompt) + len(hint) + 1 > MAX_PROMPT):
            shape = compact_adapter(prompt, result)
            if shape is not None:
                _prepared_shape = shape
                prompt = self._compact_prompt(shape)

        if (selected is not None or not isinstance(prompt, str)
                or len(prompt) + len(hint) + 1 > MAX_PROMPT):
            # Only the explicit tag caller can supply a bounded complete
            # subset and exact matching primary lines, and only as diagnostic
            # work. The ordinary paid response remains entirely untouched.
            if isinstance(selected, str):
                self.skip(selected if selected in {"invalid_reference", "alternative_unavailable"} else "long_prompt", kind)
                return
            if not isinstance(selected, tuple) or len(selected) != 3:
                self.skip("long_prompt", kind)
                # An oversized full reflection can still rehearse a strictly
                # bounded recorded-source selection. This is not a substitute
                # response, a paired decision, or evidence of readiness.
                probe = (evidence[5] if not _recorded and kind == "overnight reflection"
                         and evidence and evidence[0] == kind and len(evidence) > 5
                         and callable(evidence[2]) else None)
                if callable(probe):
                    from .background_fixtures import configured_candidate

                    if configured_candidate(owner) == key[1]:
                        try:
                            prepared = probe()
                            if prepared is not None and evidence[2]():
                                probe_shape, probe_value = prepared
                                return self.consider(None, None, _recorded=_RecordedReference(
                                    kind, probe_shape, probe_value, evidence[2]))
                        except Exception:  # noqa: BLE001 - never interfere with the completed primary
                            _LOGGER.debug("Could not start a recorded reflection probe", exc_info=True)
                return
            prompt, result, check = selected
            if (not isinstance(prompt, str) or len(prompt) + len(hint) + 1 > MAX_PROMPT
                    or not valid_format(result) or not callable(check)):
                self.skip("long_prompt", kind)
                return
            evidence = (kind, check, evidence[2], None, evidence[4] if len(evidence) > 4 else None)
            partial = True
        def candidate_available():
            state = owner.hass.states.get(key[1])
            return (state is not None and state.state != "unavailable"
                    and (not _recorded or state.state != "unknown" and not state.attributes.get("restored")))

        if not candidate_available():
            self.skip("alternative_unavailable", kind)
            return
        self._roll()
        limit = daily_limit(options)
        if owner.capped or (limit and self._budget_dispatches() >= limit):
            self.skip("trial_limit", kind)
            return
        # The caller's optional guard holds the reference transiently while
        # checking the pair. Only an explicit admin review may retain answers
        # after comparison, and even that stays in expiring RAM.
        verifier = evidence[1] if evidence and evidence[0] == kind and kind in GUARDED_FAMILIES else None
        # A caller may establish freshness of an exact diagnostic snapshot
        # even when it cannot establish the semantic quality of its prose.
        # That permits deferral, not additional check credit or authority.
        source_current = (_recorded.current if _recorded else
                          evidence[2] if evidence and evidence[0] == kind and callable(evidence[2]) else None)

        def evidence_ready():
            try:
                return source_current is None or source_current()
            except Exception:  # noqa: BLE001 - stale/uncertain source cannot be compared
                return False

        def identity_current():
            from .model_routing import provider_fingerprints

            known = getattr(owner, "_provider_identities", None)
            return known is None or provider_fingerprints(owner.hass, options) == known

        stamp = (owner._generation, getattr(rt.speech, "_privacy_generation", 0),
                 getattr(rt.speech, "_guest_generation", 0))

        def unchanged():
            return (owner.options is options and self._profile() == key and _runtime(owner.hass) is rt
                    and not rt.speech.guest_mode and stamp == (owner._generation,
                        getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))
                    and identity_current())

        def resumer(retried):
            # Retain only what a comparison needs, not provider metadata, tool
            # context, attachments, or ordinary request bookkeeping.
            if _recorded:
                frozen_data = frozen_response = frozen_structure = None
            else:
                frozen_data = {"task_name": data["task_name"], "entity_id": data["entity_id"], "instructions": prompt}
                if not plain_text:
                    frozen_data["structure"] = deepcopy(data["structure"])
                frozen_response = {"data": deepcopy(result)}
                frozen_structure = deepcopy(original_structure)

            def resume(expires):
                if not unchanged():
                    return  # no diagnostics resurrected after forget/privacy/settings changes
                if not evidence_ready():
                    self.skip("stale_source", kind)
                    return
                # Restore only this caller's guard, not its foreground task
                # context or budget/receipt bookkeeping variables.
                token = TRIAL_CHECK.set(evidence)
                try:
                    self.consider(frozen_data, frozen_response, frozen_structure, _deferred=True,
                                  _tag_subset=partial, _recorded=_recorded, _expires=expires, _retried=retried,
                                  _prepared_shape=_prepared_shape)
                finally:
                    TRIAL_CHECK.reset(token)

            return resume

        def wait(retried):
            """Hold this comparison for a quiet moment. Only a source that can
            be proven current later may be retained."""
            if source_current is None or not unchanged() or not evidence_ready():
                return False
            self._prune_waiting()
            if kind in self._waiting or len(self._waiting) >= MAX_WAITING:
                return False

            def stale_reason():
                if not unchanged():
                    return "cancelled"
                return None if evidence_ready() else "stale_source"

            self._waiting[kind] = (resumer(retried), _expires or monotonic() + WAIT_SECONDS, stale_reason)
            self._arm()
            return True

        blocked = ("busy_or_voice_active" if owner._background_busy()
                   else "provider_recovery" if self.recovery_until and monotonic() < self.recovery_until
                   else "camera_headroom_unknown_or_busy" if not resources_ready(owner.hass, rt)
                   else None)
        if blocked:
            if wait(_retried):
                if not _deferred:
                    self._count(kind, "subset_deferred" if partial else "deferred")
                    if self.active_kind is None:  # queueing behind a comparison is normal
                        self.skip(blocked, kind)
                    owner._save()
                return
            self.skip(blocked if evidence_ready() else "stale_source", kind)
            return
        if not evidence_ready():
            self.skip("stale_source", kind)
            return
        review_token = None if partial or _recorded else self.review.claim()
        review_reference = deepcopy(result) if review_token or verifier else None
        reference = None if _recorded else decision(kind, schema, result)
        job = {"entity_id": key[1], "task_name": f"Sentient: background trial {kind}",
               "instructions": f"{prompt}\n{hint}" if hint else prompt}
        if shape:
            job["structure"] = deepcopy(shape.structure)
        elif not plain_text:
            job["structure"] = deepcopy(data["structure"])
        # A source-bound small-model contract is different from the primary
        # wire format. Only a verified local candidate may use it, and the
        # decoded answer still passes the original shape and evidence guard.
        if shape is None:
            shape = compact_adapter(prompt, result)
            if shape is not None:
                from .ai import _structured

                job = _structured({**job, "instructions": self._compact_prompt(shape) + (f"\n{hint}" if hint else ""),
                                   "structure": deepcopy(shape.structure)})
        owner._routing_alternative_busy = True
        self._interrupted = False
        dispatched = False
        yielded = False

        def current():
            return unchanged() and evidence_ready()

        async def compare():
            nonlocal dispatched, yielded
            # The event loop might have started a voice turn before this task ran.
            if not current():
                return  # forget/guest/settings changed: do not recreate cleared counters
            if (owner._voice_active() or getattr(owner, "_routing_calibrating", False)
                    or not resources_ready(owner.hass, rt)):
                yielded = True
                self.skip("queued_context_or_resources", kind)
                return
            # A queued comparison consumes neither an attempt nor a daily
            # allowance. Recheck at execution, including a midnight rollover
            # or another ordinary job using the last budget slot.
            self._roll()
            limit = daily_limit(options)
            if owner.capped or (limit and self._budget_dispatches() >= limit):
                self.skip("trial_limit", kind)
                return
            if self.recovery_until and monotonic() < self.recovery_until:
                self.skip("provider_recovery", kind)
                return
            if not candidate_available():
                self.skip("alternative_unavailable", kind)
                return
            started = monotonic()
            valid = received = False
            value = None
            primary_check = candidate_check = None
            agrees = False if reference is not None else None

            @callback
            def interrupt(event):
                state = event.data.get("new_state")
                if (state is not None and state.entity_id.startswith("assist_satellite.")
                        and state.state in {"listening", "processing", "responding"}):
                    self.skip("interrupted_by_voice", kind)
                    self.interrupt()

            unsubscribe = owner.hass.bus.async_listen(EVENT_STATE_CHANGED, interrupt)

            async def watch_resources():
                # A deep job can span several fresh telemetry samples. Yield if
                # the existing camera telemetry becomes busy or the house begins another voice turn. No network polling.
                while True:
                    await asyncio.sleep(RESOURCE_POLL_SECONDS)
                    if not current():
                        self._stop_task()  # stale: drop this one only, never retried
                        return
                    if owner._voice_active() or not resources_ready(owner.hass, rt):
                        self.skip("interrupted_by_resources_or_context", kind)
                        self.interrupt()
                        return

            watcher = asyncio.create_task(watch_resources())
            try:
                owner._roll()
                self.attempts += 1
                # The global attempt count protects the actual runner budget;
                # the full-family counters never include a partial diagnostic.
                self._count(kind, "deterministic_dispatched" if _recorded else ("subset_dispatched" if partial else "dispatched"))
                dispatched = True
                owner.service_attempts += 1
                owner.note_routing_usage("trial_calls", job=kind)
                owner._record_call(job)
                owner._save()
                async with asyncio.timeout(NO_RESULT_WATCHDOG_SECONDS):
                    answer = await owner._async_service(job)
                received = True
                value = answer.get("data") if isinstance(answer, dict) else None
                if shape is not None:
                    value = shape.decode(value) if valid_output(shape.structure, value) else None
                valid = valid_format(value)
                if valid and reference is not None and verifier is None:
                    agrees = decision(kind, schema, value) == reference
                if valid and verifier and current() and resources_ready(owner.hass, rt) and not owner._voice_active():
                    primary_check = await checked(verifier, review_reference)
                    candidate_check = await checked(verifier, value)
                    if reference is not None:
                        # Two identical decisions that fail the caller's
                        # independent evidence guard are not usable agreement.
                        if (decision(kind, schema, value) != reference
                                or primary_check is False or candidate_check is False):
                            agrees = False
                        elif primary_check is True and candidate_check is True:
                            agrees = True
                        else:
                            # A guard returning unknown (e.g. non-English prose
                            # outside a lexical checker) is not disagreement or
                            # agreement. Keep it visibly unverified.
                            agrees = None
            except TimeoutError:
                self.skip("no_result_watchdog", kind)
                self.recovery_until = monotonic() + RECOVERY_SECONDS
            except Exception:  # noqa: BLE001 -- never change normal provider health or retry on another AI
                self.skip("provider_failed", kind)
                self.recovery_until = monotonic() + RECOVERY_SECONDS
            finally:
                unsubscribe()
                watcher.cancel()
                with suppress(asyncio.CancelledError):
                    await watcher
            if current():
                if _recorded:
                    if received and resources_ready(owner.hass, rt) and not owner._voice_active():
                        self._count(kind, "deterministic_results")
                        if valid and value == result:
                            self._count(kind, "deterministic_matched")
                        owner._save()
                    return
                if review_token:
                    self.review.finish(review_token, kind, prompt, review_reference, value, valid, agrees)
                stamp_completed = dt_util.utcnow().timestamp()
                self._count(kind, "subset_recorded_results" if partial else "recorded_results")
                if valid:
                    self._count(kind, "subset_valid" if partial else "valid")
                if partial:
                    if type(primary_check) is bool and type(candidate_check) is bool:
                        self._count(kind, "subset_paired_checks")
                        if primary_check and candidate_check:
                            self._count(kind, "subset_paired_passed")
                else:
                    self.rows.setdefault(kind, deque(maxlen=KEEP)).append(
                        (stamp_completed, valid, agrees, min(MAX_TRIAL_MS, round((monotonic() - started) * 1000))))
                    if type(primary_check) is bool and type(candidate_check) is bool:
                        self._count(kind, "paired_checks")
                        if primary_check and candidate_check:
                            self._count(kind, "paired_passed")
                        self.checks.setdefault(kind, deque(maxlen=KEEP)).append(
                            (stamp_completed, primary_check, candidate_check))
                owner._save()

        try:
            task = owner.hass.async_create_background_task(compare(), "sentient background AI trial", eager_start=False)
        except Exception:
            owner._routing_alternative_busy = False
            if review_token:
                self.review.abandon(review_token)
            raise
        self.task = task
        self.active_kind = kind

        def current_house():
            return owner.options is options and _runtime(owner.hass) is rt and not rt.speech.guest_mode

        def done(completed):
            if review_token and (completed.cancelled() or not current()):
                self.review.abandon(review_token)
            elif review_token and self.review.pending and self.review.pending.get("state") == "running":
                self.review.abandon(review_token)
            if self.task is completed:
                self.task = None
                self.active_kind = None
                if completed.cancelled() and not dispatched and current():
                    self.skip("cancelled_before_dispatch", kind)
                owner._routing_alternative_busy = False
                if completed.cancelled() and dispatched:
                    self.recovery_until = monotonic() + RECOVERY_SECONDS
                # Interrupted by voice or the cameras: the paid reference is
                # still good, so compare once more when the house is quiet.
                if not _retried and (yielded or completed.cancelled() and self._interrupted):
                    wait(True)
                self._interrupted = False
                if current_house():
                    self._drain()
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(done)
        return True

    @staticmethod
    def _compact_prompt(shape: LocalShape) -> str:
        from .ai import JSON_ONLY
        from .outside import QUOTED_RULE

        return f"{shape.instructions}\n\n{QUOTED_RULE}\n\n{JSON_ONLY}"
