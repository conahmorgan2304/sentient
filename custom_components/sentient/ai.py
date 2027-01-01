"""One door for the AI calls Sentient makes on its own.

* **Meter** — every background AI call is counted by what it was for (camera checks, briefings,
  the nightly think, the doorbell…), today and for the last fortnight. The Mind card shows it.
* **Daily cap** — once today's limit is used up, Sentient stops calling the AI until midnight and
  falls back to plain rules: briefings, welcomes and the doorbell still speak, in plain words;
  camera looks wait for tomorrow. A question someone asks still gets an answer (it's counted, never
  blocked). 0 means no limit.
* **Backup** — every call has a time limit, and a failure (an error, a timeout, an outage) is
  caught: the caller gets `AIUnavailable` and says its plain version instead. Three failures in a
  row show up as a house-health problem until the AI answers again.

Questions people ask a voice agent go through that agent, not through here, and never count.
"""

from __future__ import annotations

import asyncio
from collections import deque
from contextvars import ContextVar
from contextlib import contextmanager
from time import monotonic
from datetime import timedelta
import logging
import re
import traceback
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .provider_errors import provider_cooling_down
from .numeric import finite_float

from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_HYBRID_AI_ROUTING,
    CONF_BUDGET_CAMERAS,
    CONF_BUDGET_CLIPS,
    CONF_BUDGET_DRIVE,
    DEFAULT_BUDGET_CLIPS,
    CONF_BUDGET_NOTICING,
    CONF_DAILY_AI_LIMIT,
    CONF_PRIVACY_LOG,
    CONF_BACKUP_AI,
    CONF_SMART_AI,
    DEFAULT_DAILY_AI_LIMIT,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

TEXT_JOB_ATTEMPTS = ContextVar('sentient_text_job_attempts', default=None)
DIGEST_REUSE = ContextVar('sentient_digest_reuse', default=None)

TIMEOUT = 90  # seconds; picture questions can be slow
FAILING_AFTER = 3  # failures in a row
ISSUE_UNREACHABLE = "ai_unreachable"  # a Home Assistant Repair while the AI keeps failing
HISTORY_DAYS = 14
PURPOSE_DAYS = 7  # days of per-job counts kept before today (feature health)
SENT_DAYS = 14
SENT_KEEP = 2000


# Task names of calls that try an AI out instead of doing work for the house.
PRACTICE_TASKS = ("Sentient local fixture:", "Sentient: background trial ", "Sentient routing calibration")

_SECRETS = (
    (re.compile(r"(https?://)[^/\s@]+@"), r"\1"),  # a name and password inside an address
    (re.compile(r"(https?://[^\s?#\"']+)[?#][^\s\"']+"), r"\1?…"),
    (re.compile(r"(?i)\b(bearer)\s+\S+"), r"\1 …"),
    (re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|token|secret|password|key)([\"']?\s*[=:]\s*[\"']?)[^\s\"',&}]+"),
     r"\1\2…"),
    (re.compile(r"\b(?:sk|pk|gsk|xai|AIza)[-_A-Za-z0-9*]{8,}"), "…"),
    (re.compile(r"\b(?=[A-Za-z-]*\d)[A-Za-z0-9-]{32,}\b"), "…"),
)


def _safe_error(text: str) -> str:
    """A provider's error, short and fit for the log and a Repair: one line, no keys or passwords."""
    text = " ".join(str(text).split()).replace("`", "'")
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text[:200]


def _never_asked(err: BaseException) -> bool:
    """Whether the request failed before it reached any AI, so the AI is not at fault."""
    frames = [(frame.f_code.co_filename.replace("\\", "/"), frame.f_code.co_name)
              for frame, _line in traceback.walk_tb(err.__traceback__)]
    in_ai_task = [name for path, name in frames if "/components/ai_task/" in path]
    if "_resolve_attachments" in in_ai_task:  # Home Assistant couldn't fetch the camera picture or file
        return True
    return isinstance(err, vol.Invalid) and not in_ai_task  # refused by the action's own checks


class AIUnavailable(HomeAssistantError):
    """The AI can't be used right now (today's limit, an error or a timeout)."""


# features with their own (optional) daily allowance; safety, the doorbell and spoken questions never have one
BUDGETS = {"drive": CONF_BUDGET_DRIVE, "noticing": CONF_BUDGET_NOTICING,
           "camera checks": CONF_BUDGET_CAMERAS, "watches": CONF_BUDGET_CAMERAS, "clip watch": CONF_BUDGET_CLIPS,
           "tidy checks": CONF_BUDGET_CAMERAS}
BUDGET_DEFAULTS = {CONF_BUDGET_CLIPS: DEFAULT_BUDGET_CLIPS}

class _AlternativeDeferred(AIUnavailable):
    """Optional local work yielded; do not create a paid retry for contention."""


class AIGate:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any]) -> None:
        self.hass = hass
        self.options = options
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.ai")
        self.day = dt_util.now().date().isoformat()
        self.counts: dict[str, int] = {}
        self.history: dict[str, int] = {}
        self.purpose_days: dict[str, dict[str, int]] = {}  # the last few days' counts per kind of job (1.78)
        self.failed_today = 0
        self.fails_in_row = 0
        self.outage_started = None  # when the current run of failures began (not kept over a restart)
        self.recovery_listeners: list = []  # called with when the outage began, on the first success after failures
        self.last_error: str | None = None
        self.last_job: str | None = None  # which job failed last, and the AI it asked
        self._warned = False  # whether this run of failures has been logged as a warning
        self.last_entity: str | None = None
        self.last_error_at: str | None = None
        self.last_ok_at: str | None = None
        self.capped_at: str | None = None
        self.service_attempts = 0
        self.retry_attempts = 0
        self.estimated_attempts = 0
        self.estimated_cost = 0.0
        # Of today's attempts: rehearsals, comparisons and checks, and those sent to the alternative AI.
        self.practice_attempts = self.alternative_attempts = 0
        self._generation = 0
        from .routing_usage import RoutingUsage

        self.routing_usage = RoutingUsage()
        from .hybrid_model import HybridModel

        self.hybrid = HybridModel(self)
        from .background_trial import BackgroundTrial

        self.background_trial = BackgroundTrial(self)
        from .voice_timing import VoiceTimings

        self.voice_timings = VoiceTimings(hass, changed=self._save)
        self.cases = None  # case memory (the brain), when switched on
        self.sent: list[dict[str, Any]] = []  # what left the house: metadata only, never the content (newest first)
        self._observed_calls = deque(maxlen=100)  # volatile timing/outcome only; no inputs or model IDs
        self._observed_by_entity: dict[str, deque] = {}  # service outcomes for opted-in routing
        self._observed_by_family: dict[tuple[str, str], deque] = {}  # the same, per provider and kind of job
        self._routing_last_seen: dict[str, float] = {}
        self._provider_identities: dict[str, str] | None = None
        self._last_route = {"switched": False, "reason": "default_provider"}
        self._routing_alternative_busy = False  # at most one automatic background job at a time
        self._routed_text_task = None
        self._foreground_turns = 0  # concurrent real conversation entries; never persisted
        self.backup_today = 0  # jobs the backup AI Task answered today (the usual one didn't)
        self._usual_tried = 0.0  # monotonic time the usual AI was last tried while it was failing

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.routing_usage.restore(data.get("routing_usage"))
        from .language import restore_phrases

        restore_phrases(self, data.get("language_phrases"))
        from .model_routing import provider_fingerprints, restore_observations

        self._provider_identities = provider_fingerprints(self.hass, self.options)
        (self._observed_by_entity, self._observed_by_family,
         self._routing_last_seen) = restore_observations(
            self.options, data.get("routing_observations"), dt_util.utcnow().timestamp(), self._provider_identities)
        if data.get("routing_observations") and not self._observed_by_entity:
            self._save()
        self.background_trial.restore(data.get("background_structured_trial"))
        if data.get("background_structured_trial") and not self.background_trial.saved():
            self._save()
        if self.options.get(CONF_HYBRID_AI_ROUTING):
            stored_hybrid = data.get("hybrid_text_jobs")
            previous_identity = data.get("hybrid_provider_identities")
            previous_identity = previous_identity if isinstance(previous_identity, dict) else {}
            if isinstance(stored_hybrid, list):
                permitted = [row for row in stored_hybrid if isinstance(row, list) and len(row) == 3
                             and isinstance(row[0], str)
                             and previous_identity.get(row[0]) == self._provider_identities.get(row[0])]
                self.hybrid.restore(permitted)
                if permitted != stored_hybrid:
                    self._save()
        elif data.get("hybrid_text_jobs"):
            self._save()
        if self.options.get("voice_timing_diagnostics"):
            self.voice_timings.restore(data.get("voice_timings"))
        elif data.get("voice_timings"):
            self._save()
        if data.get("language_phrases") and not getattr(self, "speech_language_cache", None):
            self._save()  # remove disabled, stale or invalid saved phrases
        self.history = dict(data.get("history") or {})
        self.purpose_days = {d: {str(p): int(n) for p, n in v.items() if isinstance(n, int)}
                             for d, v in (data.get("purpose_days") or {}).items() if isinstance(v, dict)}
        self.fails_in_row = int(data.get("fails_in_row") or 0)
        self.last_error, self.last_error_at = data.get("last_error"), data.get("last_error_at")
        if self.last_error:
            self.last_error = _safe_error(self.last_error)  # one kept by an earlier version was not cleaned
        self.last_job, self.last_entity = data.get("last_job"), data.get("last_entity")
        self._repair()  # still failing when it stopped: show it again (or clear one left from before)
        self.last_ok_at = data.get("last_ok_at")
        loaded_sent = list(data.get("sent") or [])
        cutoff = (dt_util.utcnow() - timedelta(days=SENT_DAYS)).isoformat()
        self.sent = [row for row in loaded_sent if isinstance(row, dict) and isinstance(row.get('time'), str) and row['time'] >= cutoff][:SENT_KEEP] if self.keeping_record else []
        if self.sent != loaded_sent:
            self._save()
        if data.get("day") == self.day:
            self.counts = dict(data.get("counts") or {})
            self.service_attempts = int(data.get('service_attempts') or 0)
            self.retry_attempts = int(data.get('retry_attempts') or 0)
            self.practice_attempts = int(data.get('practice_attempts') or 0)
            self.alternative_attempts = int(data.get('alternative_attempts') or 0)
            estimates = data.get("estimated_attempts")
            cost = finite_float(data.get("estimated_cost"))
            if type(estimates) is int and 0 < estimates <= self.service_attempts and cost is not None and cost >= 0:
                self.estimated_attempts, self.estimated_cost = estimates, cost
            self.failed_today = int(data.get("failed_today") or 0)
            self.backup_today = int(data.get("backup_today") or 0)
            self.capped_at = data.get("capped_at")
        elif data.get("day") and data.get("counts"):
            self.history[data["day"]] = sum(data["counts"].values())
            self.purpose_days[data["day"]] = dict(data["counts"])
            self._trim()

    def _storage_data(self):
        from .language import saved_phrases
        from .model_routing import saved_observations

        routing = saved_observations(self.options, self._observed_by_entity, self._observed_by_family,
                                     self._routing_last_seen, dt_util.utcnow().timestamp(), self._provider_identities)
        trial = self.background_trial.saved()
        return {
            **({"background_structured_trial": trial} if trial is not None else {}),
            **({"routing_observations": routing} if routing else {}),
            "language_phrases": saved_phrases(self),
            "routing_usage": self.routing_usage.saved(),
            **({"hybrid_text_jobs": self.hybrid.saved(),
                "hybrid_provider_identities": {p: value for p, value in (self._provider_identities or {}).items()
                                               if p in (self.options.get(CONF_AI_TASK_ENTITY),
                                                        self.options.get("ai_routing_alternative"))}}
               if self.options.get(CONF_HYBRID_AI_ROUTING) else {}),
            "voice_timings": self.voice_timings.describe() if self.options.get("voice_timing_diagnostics") else [],
            "service_attempts": self.service_attempts, "retry_attempts": self.retry_attempts,
            "practice_attempts": self.practice_attempts, "alternative_attempts": self.alternative_attempts,
            "estimated_attempts": self.estimated_attempts, "estimated_cost": self.estimated_cost,
            "day": self.day, "counts": self.counts, "history": self.history, "purpose_days": self.purpose_days,
            "failed_today": self.failed_today,
            "fails_in_row": self.fails_in_row, "last_error": self.last_error, "last_error_at": self.last_error_at,
            "last_job": self.last_job, "last_entity": self.last_entity,
            "last_ok_at": self.last_ok_at, "capped_at": self.capped_at, "sent": self.sent,
            "backup_today": self.backup_today,
        }

    def _save(self) -> None:
        self._store.async_delay_save(self._storage_data, 5)

    async def async_flush(self):
        await self._store.async_save(self._storage_data())

    def _trim(self) -> None:
        for day in sorted(self.history)[:-HISTORY_DAYS]:
            self.history.pop(day, None)
        for day in sorted(self.purpose_days)[:-PURPOSE_DAYS]:
            self.purpose_days.pop(day, None)

    def _roll(self) -> None:
        today = dt_util.now().date().isoformat()
        if today == self.day:
            return
        if self.counts:
            self.history[self.day] = sum(self.counts.values())
            self.purpose_days[self.day] = dict(self.counts)
            self._trim()
        self.day, self.counts, self.failed_today, self.capped_at = today, {}, 0, None
        self.service_attempts = self.retry_attempts = self.estimated_attempts = self.backup_today = 0
        self.estimated_cost = 0.0
        self.practice_attempts = self.alternative_attempts = 0
        self._save()

    # ----- the meter and the cap ----------------------------------------------------------
    @property
    def limit(self) -> int:
        return int(self.options.get(CONF_DAILY_AI_LIMIT, DEFAULT_DAILY_AI_LIMIT) or 0)

    @property
    def used(self) -> int:
        self._roll()
        return sum(self.counts.values())

    @property
    def capped(self) -> bool:
        return bool(self.limit) and self.used >= self.limit

    @property
    def failing(self) -> bool:
        return self.fails_in_row >= FAILING_AFTER

    def spend(self, purpose: str = "camera", force: bool = False) -> bool:
        """Count one background call. False (and nothing counted) once today's limit is used up —
        unless `force`, for something a person asked for, which is always allowed."""
        from .selftest import ACTIVE

        if ACTIVE.get():
            return force or not self.capped
        self._roll()
        if not force and self.over_budget(purpose):
            return False  # this feature's own allowance is used up; the rest carry on
        if not force and self.capped:
            if self.capped_at is None:
                self.capped_at = dt_util.utcnow().isoformat()
                _LOGGER.info("Sentient: today's AI limit (%s) is used up; plain rules until midnight", self.limit)
                self._save()
            return False
        self.counts[purpose] = self.counts.get(purpose, 0) + 1
        self._save()
        return True

    def week_by_purpose(self) -> dict[str, int]:
        """AI jobs of each kind over the last 7 days, today included (for feature health, usage.py)."""
        self._roll()
        since = (dt_util.now().date() - timedelta(days=6)).isoformat()
        out = dict(self.counts)
        for day, counts in self.purpose_days.items():
            if since <= day < self.day:
                for purpose, n in counts.items():
                    out[purpose] = out.get(purpose, 0) + n
        return out

    def over_budget(self, purpose: str) -> str | None:
        """This feature has used its own daily allowance (if it has one): the setting's name, else None."""
        self._roll()
        key = BUDGETS.get(purpose)
        cap = int(float(self.options.get(key, BUDGET_DEFAULTS.get(key, 0)) or 0)) if key else 0
        if not cap:
            return None
        used = sum(n for p, n in self.counts.items() if BUDGETS.get(p) == key)
        return key if used >= cap else None

    def budgets(self) -> dict[str, dict[str, int]]:
        self._roll()
        out = {}
        for key in dict.fromkeys(BUDGETS.values()):
            if cap := int(float(self.options.get(key, BUDGET_DEFAULTS.get(key, 0)) or 0)):
                out[key.removeprefix("budget_")] = {
                    "used": sum(n for p, n in self.counts.items() if BUDGETS.get(p) == key), "cap": cap}
        return out

    # ----- what leaves the house -----------------------------------------------------------
    @property
    def keeping_record(self) -> bool:
        return bool(self.options.get(CONF_PRIVACY_LOG, True))

    def record_sent(self, feature: str, to: str, pictures: int = 0, clips: int = 0, documents: int = 0,
                    chars: int = 0) -> None:
        """Note that something left the house — what kind and how much, never what it said or showed."""
        if not self.keeping_record:
            return
        self.sent.insert(0, {"time": dt_util.utcnow().isoformat(), "feature": feature, "to": to,
                             "pictures": pictures, "clips": clips, "documents": documents, "chars": chars})
        cutoff = (dt_util.utcnow() - timedelta(days=SENT_DAYS)).isoformat()
        self.sent = [s for s in self.sent if s["time"] >= cutoff][:SENT_KEEP]
        self._save()

    def _record_call(self, data: dict[str, Any]) -> None:
        kinds = [str(a.get("media_content_type") or "") for a in data.get("attachments") or [] if isinstance(a, dict)]
        task = str(data.get("task_name") or "")
        if task.startswith(PRACTICE_TASKS):
            self.practice_attempts += 1
        from .model_routing import shares_alternative_runner

        if self.options.get("ai_routing_alternative") and shares_alternative_runner(
                self.hass, self.options, data.get("entity_id")):
            self.alternative_attempts += 1
        feature = str(data.get("task_name") or "background job").removeprefix("Sentient: ").removeprefix("Sentient ")
        self.record_sent(
            feature, str(data.get("entity_id") or "the AI task entity"),
            pictures=sum(1 for k in kinds if k.startswith("image/")),
            clips=sum(1 for k in kinds if k.startswith("video/")),
            documents=sum(1 for k in kinds if not k.startswith(("image/", "video/"))),
            chars=len(str(data.get("instructions") or "")),
        )

    def sent_summary(self, days: float = 7) -> dict[str, Any]:
        """By feature over the last few days, plus the last 48 hours in detail (no content)."""
        cutoff = (dt_util.utcnow() - timedelta(days=days)).isoformat()
        recent = [s for s in self.sent if s["time"] >= cutoff]
        by: dict[str, dict[str, int]] = {}
        for s in recent:
            row = by.setdefault(s["feature"], {"times": 0, "pictures": 0, "clips": 0, "documents": 0})
            row["times"] += 1
            for k in ("pictures", "clips", "documents"):
                row[k] += int(s.get(k) or 0)
        def name(to: str) -> str:
            return st.name if (st := self.hass.states.get(to)) is not None else to

        recent = [{**s, "to": name(s["to"])} for s in recent]
        two_days = (dt_util.utcnow() - timedelta(hours=48)).isoformat()
        return {
            "keeping_record": self.keeping_record, "days": days,
            "by_feature": dict(sorted(by.items(), key=lambda kv: -kv[1]["times"])),
            "totals": {k: sum(r[k] for r in by.values()) for k in ("times", "pictures", "clips", "documents")},
            "last_48_hours": [s for s in recent if s["time"] >= two_days][:100],
            "where": sorted({s["to"] for s in recent}),
        }

    def invalidate_requests(self):
        """Prevent old jobs retrying or altering the current provider's health."""
        self._generation += 1
        self.background_trial.cancel()
        self.background_trial.review.clear_pending()
        self._cancel_routed_text()

    def clear_routing_observations(self):
        self._observed_by_entity.clear()
        self._observed_by_family.clear()
        self._routing_last_seen.clear()
        self._last_route = {"switched": False, "reason": "default_provider"}
        self._save()

    def refresh_provider_identities(self):
        """Drop evidence only for a changed configured model; no network probing."""
        from .model_routing import hybrid_pair, provider_fingerprints, provider_pair

        current = provider_fingerprints(self.hass, self.options)
        previous, self._provider_identities = self._provider_identities, current
        if previous is None:
            return
        changed = {p for p in previous.keys() | current.keys() if previous.get(p) != current.get(p)}
        if not changed:
            return
        for provider in changed:
            self._routing_last_seen.pop(provider, None)
            self._observed_by_entity.pop(provider, None)
        for key in list(self._observed_by_family):
            if key[0] in changed:
                self._observed_by_family.pop(key)
        # A comparison belongs to the pair, and need not be re-run on the
        # paid provider merely because the local model changed.
        self.invalidate_requests()
        pair = set(provider_pair(self.options) or ())
        if changed & (pair | {self.options.get(CONF_SMART_AI)}):
            self.background_trial.clear()
        if affected := changed & (pair | set(hybrid_pair(self.options) or ())):
            self.hybrid.invalidate_providers(affected)
        self._last_route = {"switched": False, "reason": "provider_identity_changed"}
        self._save()

    def expire_routing_observations(self):
        self.refresh_provider_identities()
        from .model_routing import ROUTING_KEEP_SECONDS

        now = dt_util.utcnow().timestamp()
        for provider, stamp in list(self._routing_last_seen.items()):
            if not 0 <= now - stamp <= ROUTING_KEEP_SECONDS:
                self._routing_last_seen.pop(provider, None)
                self._observed_by_entity.pop(provider, None)
                for key in list(self._observed_by_family):
                    if key[0] == provider:
                        self._observed_by_family.pop(key)
                self._save()

    def reset_provider_health(self):
        self.fails_in_row, self._warned = 0, False
        self.outage_started = None
        self.last_error = self.last_error_at = self.last_ok_at = self.last_job = self.last_entity = None
        self._save()
        self._repair()

    def forget_sent(self, since: str | None = None, until: str | None = None) -> int:
        self.invalidate_requests()
        self.background_trial.clear()
        self.routing_usage.clear()
        before = len(self.sent)
        self.sent = [s for s in self.sent if since is not None
                     and (s["time"] < since or (until is not None and s["time"] > until))]
        self._save()
        return before - len(self.sent)

    # ----- calling -------------------------------------------------------------------------
    def _estimated_price(self, data: dict[str, Any]) -> float | None:
        """Use the existing comparable text-job estimates in their configured price unit."""
        if self.options.get("ai_routing_enabled") is not True or data.get("attachments") or data.get("structure"):
            return None
        entity = data.get("entity_id")
        if not entity:
            return None
        if entity == self.options.get(CONF_AI_TASK_ENTITY):
            value = self.options.get("ai_routing_primary_cost")
        elif entity == self.options.get("ai_routing_alternative"):
            value = self.options.get("ai_routing_alternative_cost")
        else:
            return None
        price = finite_float(value)
        return price if price is not None and not isinstance(value, bool) and 0 <= price <= 100 else None

    async def _async_service(self, data):
        from .conversation_quality import note_dispatch

        note_dispatch("ai_task")  # only an active voice-turn scope, never a background task without one
        if (attempts := TEXT_JOB_ATTEMPTS.get()) is not None:
            attempts.append(data.get("entity_id"))
        return await self.hass.services.async_call(
            "ai_task", "generate_data", data, blocking=True, return_response=True)

    @contextmanager
    def foreground_turn(self):
        """A real Assist conversation, even on clients without a satellite entity."""
        self._foreground_turns += 1
        try:
            if self._foreground_turns == 1:
                # Do not wait for the runner: only the managed, interruptible
                # trial/draft may be cancelled, never the foreground provider.
                trial = self.background_trial
                task = trial.task
                if task is not None and not task.done() and not task.cancelling():
                    trial.skip("interrupted_by_voice")
                    trial.interrupt()
                self._cancel_routed_text()
            yield
        finally:
            self._foreground_turns -= 1

    def _voice_active(self):
        return self._foreground_turns > 0 or any(satellite.state in {"listening", "processing", "responding"}
                   for satellite in self.hass.states.async_all("assist_satellite"))

    def _alternative_headroom(self):
        from .background_trial import resources_ready
        from .llm_api import _runtime

        try:
            return resources_ready(self.hass, _runtime(self.hass))
        except Exception:  # noqa: BLE001 - optional health evidence must not block the normal provider
            return False

    def note_routing_usage(self, kind, ordinary=None, alternative=None, *, job=None):
        from .routing_usage import REPLACEMENTS, zero_estimate_replacement

        if kind in REPLACEMENTS and (not ordinary or ordinary != self.options.get(CONF_AI_TASK_ENTITY)
                                     or alternative != self.options.get("ai_routing_alternative")
                                     or not alternative or alternative == ordinary):
            return
        self.routing_usage.count(kind, zero_estimate_replacement(self.options, ordinary, alternative), job=job)
        self._save()

    def _background_busy(self):
        return self._routing_alternative_busy or getattr(self, "_routing_calibrating", False) or self._voice_active()

    def _cancel_routed_text(self):
        task = self._routed_text_task
        if task is not None and not task.done() and not task.cancelling():
            task.cancel()

    async def _managed_routed_text(self, attempt, timeout, current):
        """Make ordinary local work yield to voice, privacy and passive load.

        The caller may fall back on a *provider* failure, but not because a
        higher-priority task interrupted the model. Cancellation never proves
        that the underlying inference stopped; retain the recovery pause.
        """
        from .background_trial import RESOURCE_POLL_SECONDS
        from contextlib import suppress
        from homeassistant.const import EVENT_STATE_CHANGED
        from homeassistant.core import callback

        dispatched = False

        def ready():
            return current() and not self._voice_active() and self._alternative_headroom()

        if self._background_busy() or self.background_trial.recovery_until > monotonic() or not ready():
            raise _AlternativeDeferred("Local background AI is busy; deferred")

        async def run():
            nonlocal dispatched
            if not ready():
                raise _AlternativeDeferred("Local background AI is busy; deferred")
            dispatched = True
            async with asyncio.timeout(timeout):
                response = await attempt()
            if not ready():
                raise _AlternativeDeferred("Local background AI yielded; response discarded")
            return response

        self._routing_alternative_busy = True
        try:
            task = self.hass.async_create_background_task(run(), "sentient routed background AI", eager_start=False)
        except Exception:
            self._routing_alternative_busy = False
            raise
        self._routed_text_task = task

        @callback
        def interrupt(event):
            state = event.data.get("new_state")
            if (state is not None and state.entity_id.startswith("assist_satellite.")
                    and state.state in {"listening", "processing", "responding"}):
                self._cancel_routed_text()

        unsubscribe = self.hass.bus.async_listen(EVENT_STATE_CHANGED, interrupt)

        async def watch():
            while True:
                await asyncio.sleep(RESOURCE_POLL_SECONDS)
                if not ready():
                    self._cancel_routed_text()
                    return

        watcher = asyncio.create_task(watch())
        try:
            return await task
        except TimeoutError:
            if dispatched:
                self._recover_interrupted_alternative()
            raise
        except asyncio.CancelledError as err:
            if dispatched:
                self._recover_interrupted_alternative()
            if (caller := asyncio.current_task()) is not None and caller.cancelling():
                raise
            raise _AlternativeDeferred("Local background AI yielded to foreground work") from err
        finally:
            unsubscribe()
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
            if self._routed_text_task is task:
                self._routed_text_task = None
                self._routing_alternative_busy = False

    def _local_background_target(self, data):
        """Only known background families on the same configured alternative runner."""
        from .background_trial import family
        from .model_routing import shares_alternative_runner

        return (family(data) is not None and not data.get("attachments")
                and shares_alternative_runner(self.hass, self.options, data.get("entity_id")))

    @staticmethod
    def _background_watchdog(timeout):
        from .background_trial import NO_RESULT_WATCHDOG_SECONDS

        # TIMEOUT is the ordinary AI Task default; it is not a deep
        # background job completion deadline. Preserve explicit shorter
        # caller deadlines, and do not turn calibration latency into one.
        return NO_RESULT_WATCHDOG_SECONDS if timeout == TIMEOUT else min(timeout, NO_RESULT_WATCHDOG_SECONDS)

    async def async_call(self, data: dict[str, Any], timeout: float = TIMEOUT, *, retry_busy=True,
                         isolated_provider=False) -> dict[str, Any]:
        """Call AI Task with a time limit and leave usual-provider health alone for an isolated trial."""
        from .selftest import ACTIVE

        synthetic = ACTIVE.get()
        self.refresh_provider_identities()
        generation, options = self._generation, self.options
        started_at = monotonic()
        original_structure = data.get("structure")
        data = _structured(dict(data))
        if (self.options.get('automatic_language') and self.options.get('speak_house_language')
                and isinstance(data.get('instructions'), str)
                and not str(data.get('task_name', '')).startswith(('Sentient: speech language', 'Sentient: prepare speech language'))):
            from .language import selected_language

            data['instructions'] += (
                f"\nWrite prose intended to be spoken to the household in language '{selected_language(self.hass, self.options)}'. "
                "Preserve JSON keys, required enum values, entity IDs, names and machine-readable output formats. "
                "This applies only to user-facing prose, not classification labels or tool arguments."
            )
        from .background_trial import family as background_family

        background_job = background_family(data)
        explicit_local = (not synthetic and not isolated_provider and self._local_background_target(data))
        proposal = {}
        quality_deferred = False
        routed_retry = False
        routed_dispatched = False
        if "entity_id" not in data and (ai := self.options.get(CONF_AI_TASK_ENTITY)):
            self.expire_routing_observations()
            from .model_routing import choose

            proposal = choose(self.options, data, dict(self._observed_by_entity), default_entity=ai,
                              by_family=self._observed_by_family)
            target = proposal.get("entity_id") or ai
            if proposal.get("switched") and (synthetic or isolated_provider
                                                or (state := self.hass.states.get(target)) is None
                                                or state.state == "unavailable"):
                target = ai  # never route to an absent AI Task provider
                proposal = {"switched": False, "reason": "alternative_unavailable"}
            if proposal.get("switched") and (self._background_busy()
                                              or self.background_trial.recovery_until > monotonic()):
                # Do not start competing local jobs during an active voice turn, or
                # queue several background requests on the same alternative model.
                target = ai
                proposal = {"switched": False, "reason": "alternative_busy_or_voice_active"}
            if proposal.get("switched") and not self._alternative_headroom():
                target = ai
                proposal = {"switched": False, "reason": "alternative_camera_headroom"}
                if not synthetic:
                    self.note_routing_usage("camera_headroom_deferrals", job=background_job)
            if proposal.get("switched") and background_job and self.background_trial.routing_hold(data):
                # Service success is not factual accuracy. Respect adverse
                # evidence for this exact background family only.
                target = ai
                proposal = {"switched": False, "reason": "alternative_background_quality_hold"}
                quality_deferred = True
            if not synthetic:
                self._last_route = {"switched": bool(proposal.get("switched")),
                                    "reason": str(proposal.get("reason") or "")[:100]}
            data["entity_id"] = target
        from .model_routing import low_thinking_job

        # Only routed text jobs and the isolated alternative calibration use
        # the opted-in prompt control. Explicit AI choices, images and backup
        # calls stay unchanged, and the original request stays clean for retry.
        def request():
            if proposal.get("switched") or (isolated_provider and
                    data.get("task_name") == "Sentient routing calibration"):
                return low_thinking_job(options, data)
            return data

        # A retained digest can only be reused after the usual routing decision
        # has selected the same provider and effective request. Its caller
        # checks the exact local evidence and retained Timeline record.
        cases = None if synthetic or isolated_provider else self.cases
        if (not synthetic and not isolated_provider and data.get("task_name") == "Sentient: daily digest"
                and not data.get("attachments") and not data.get("structure") and (reuse := DIGEST_REUSE.get()) is not None):
            try:
                remembered = reuse(request())
            except Exception:  # noqa: BLE001 - optional reuse must not break the normal provider
                remembered = None
            if remembered is not None:
                if cases is not None and callable(count := getattr(cases, "count", None)):
                    count("ai_saved")
                return remembered
            # The digest caller defers its ordinary budget check until this
            # point, so an exact cache hit is not charged as another job.
            if not self.spend("upkeep"):
                raise AIUnavailable("today's AI limit is used up")

        # A trial needs an actual attempt, and its answer is verified by its caller.
        if cases is not None and (remembered := cases.case_get(request())) is not None:
            return remembered  # the same job, asked moments ago: case memory answers without another call
        if cases is not None and callable(count := getattr(cases, "count", None)):
            strong = self.options.get(CONF_SMART_AI)
            count("job_strong" if strong and strong != self.options.get(CONF_AI_TASK_ENTITY)
                  and data.get("entity_id") == strong else "job_usual")

        fallback_counted = False

        async def attempt(retry=False):
            nonlocal fallback_counted, routed_dispatched, quality_deferred
            price = None
            if not synthetic:
                self._roll()
                day = self.day
                price = self._estimated_price(data)
                self.service_attempts += 1
                self.retry_attempts += int(retry)
                self._record_call(data)
                if routed_retry and not fallback_counted:
                    fallback_counted = True
                    self.note_routing_usage("routed_fallbacks", job=background_job)
                if quality_deferred:
                    quality_deferred = False
                    self.note_routing_usage("quality_deferrals", job=background_job)
                self._save()
            if proposal.get("switched") and not routed_retry:
                routed_dispatched = True
            result = await self._async_service(request())
            if (price is not None and day == self.day and current()
                    and isinstance(result, dict) and result.get("data") is not None):
                self.estimated_attempts += 1
                self.estimated_cost += price
                self._save()
            return result

        def current():
            self.refresh_provider_identities()
            return generation == self._generation and self.options is options

        # A cheaper optional provider is not the usual provider: never turn its
        # failure into a cloud outage or try the cloud backup before the primary.
        if proposal.get("switched") and not synthetic and not isolated_provider:
            try:
                # Calibration p95 is a selection criterion, not the deadline
                # for routine background work. Honour an explicit caller
                # timeout; otherwise use the existing no-result watchdog.
                local_limit = (self._background_watchdog(timeout) if background_job
                               else min(timeout, float(options.get("ai_routing_max_p95_ms") or 4000) / 1000))
                response = await self._managed_routed_text(attempt, local_limit, current)
                if not isinstance(response, dict) or not isinstance(response.get("data"), str) or not response["data"].strip():
                    raise HomeAssistantError("The alternative returned no text")
                # Transport calibration proves only that the provider returned text.
                # Real digest calls have a frozen, independent evidence check; do
                # not count a disallowed claim as a successful paid replacement.
                from .background_trial import TRIAL_CHECK, checked

                evidence = TRIAL_CHECK.get()
                if background_job == "daily digest" and evidence and evidence[0] == background_job:
                    source_current = evidence[2]

                    def source_ready():
                        try:
                            return current() and (source_current is None or source_current())
                        except Exception:  # noqa: BLE001 - stale source is not a provider failure
                            return False

                    if not source_ready():
                        raise _AlternativeDeferred("Digest evidence changed while waiting")
                    verdict = await checked(evidence[1], response["data"])
                    if not source_ready() or verdict is None:
                        raise _AlternativeDeferred("Digest evidence is no longer verifiable")
                    if verdict is False:
                        raise HomeAssistantError("The alternative digest failed its evidence check")
            except _AlternativeDeferred:
                raise  # contention/privacy is not evidence of a failed provider
            except asyncio.CancelledError:
                if routed_dispatched:
                    self._recover_interrupted_alternative()
                raise
            except Exception as err:  # noqa: BLE001
                if routed_dispatched and isinstance(err, TimeoutError):
                    self._recover_interrupted_alternative()
                if not current():
                    raise AIUnavailable("AI settings or privacy changed; response discarded") from err
                self._record_outcome(data, False, round((monotonic() - started_at) * 1000),
                                     low_thinking=request() is not data)
                data["entity_id"] = options[CONF_AI_TASK_ENTITY]
                self._last_route = {"switched": False, "reason": "alternative_failed_primary_retry"}
                started_at = monotonic()
                routed_retry = True
            else:
                if not current():
                    raise AIUnavailable("AI settings or privacy changed; response discarded")
                self._record_outcome(data, True, round((monotonic() - started_at) * 1000),
                                     low_thinking=request() is not data)
                if cases is not None:
                    cases.case_put(request(), response)
                self.note_routing_usage("text_response", options[CONF_AI_TASK_ENTITY], data.get("entity_id"),
                                        job=background_job)
                return response

        # "Backup AI" (works without the cloud): another AI Task, a local one usually, answers when the usual one
        # doesn't. While the usual one is failing it goes first, and the usual one is tried again every few minutes.
        backup = None if synthetic or isolated_provider else self._backup(data.get("entity_id"))
        if backup and not explicit_local and not routed_retry and self.failing and monotonic() - self._usual_tried < BACKUP_FIRST_FOR:
            try:
                return await self._call_backup(data, backup, timeout, current, started_at, cases)
            except _AlternativeDeferred:
                raise
            except AIUnavailable:
                if not current():
                    raise
        try:
            if explicit_local:
                response = await self._managed_routed_text(attempt, self._background_watchdog(timeout), current)
            else:
                async with asyncio.timeout(timeout):
                    try:
                        response = await attempt(retry=routed_retry)
                    except Exception as err:  # noqa: BLE001
                        if synthetic or isolated_provider or not retry_busy or not busy(err):
                            raise
                        if not current():
                            raise AIUnavailable('AI settings or privacy changed; retry cancelled') from err
                        await asyncio.sleep(RETRY_AFTER)
                        if not current():
                            raise AIUnavailable('AI settings or privacy changed; retry cancelled')
                        response = await attempt(retry=True)
            if response is not None and not isinstance(response, dict):
                raise HomeAssistantError('The AI service returned an invalid response format')
        except _AlternativeDeferred:
            raise
        except Exception as err:  # noqa: BLE001 - every failure means "use the plain version"
            if _never_asked(err):  # a picture that couldn't be fetched, or a request Home Assistant refused
                _LOGGER.debug("Sentient AI job %s was not sent: %s", data.get("task_name"),
                              _safe_error(str(err) or type(err).__name__))
            elif current() and not synthetic and not isolated_provider:
                if not explicit_local:
                    self.failed(err, data.get("task_name"), data.get("entity_id"))
                    self._usual_tried = monotonic()
                self._record_outcome(data, False, round((monotonic() - started_at) * 1000))
                if backup and not isinstance(err, AIUnavailable):
                    return await self._call_backup(data, backup, timeout, current, monotonic(), cases)
            raise AIUnavailable(f"The AI didn't answer: {err or type(err).__name__}") from err
        if not current():
            raise AIUnavailable("AI settings or privacy changed; response discarded")
        if not synthetic and not isolated_provider:
            if not explicit_local:
                self.ok()
            self._record_outcome(data, True, round((monotonic() - started_at) * 1000))
            if cases is not None:
                cases.case_put(data, response)
            # Coverage is deliberately separate from model-profile evidence.
            # Only an ordinary provider response can count here, not cached,
            # backup, synthetic, calibration, or successful routed local work.
            # A family label indicates scope, not eligibility or accuracy.
            try:
                if (options.get("ai_routing_enabled") is True and not explicit_local
                        and isinstance(response, dict) and response.get("data") is not None):
                    from .background_trial import profile
                    from .llm_api import _runtime

                    rt = _runtime(self.hass)
                    if getattr(rt, "ai", None) is self and getattr(getattr(rt, "speech", None), "guest_mode", True) is False:
                        if data.get("attachments"):
                            self.routing_usage.count("ordinary_media")
                        elif background_job:
                            self.routing_usage.count("ordinary_trial_family", job=background_job)
                            if not profile(options):
                                self.routing_usage.count("ordinary_without_trial_profile", job=background_job)
                        else:
                            self.routing_usage.count("ordinary_other")
                        self._save()
            except Exception:  # noqa: BLE001 - optional diagnostics cannot discard a completed provider reply
                _LOGGER.debug("Could not record ordinary AI coverage", exc_info=True)
            # Optional structured trials only observe the completed ordinary job.
            # They cannot hold up or replace its answer, or affect provider health.
            try:
                self.background_trial.consider(data, response, original_structure,
                                               alternative_attempted=routed_retry)
            except Exception:  # noqa: BLE001 -- the comparison must never break the real job
                _LOGGER.debug("Could not start a background AI comparison")
        return response or {}

    def _recover_interrupted_alternative(self) -> None:
        # Cancelling HA's request does not establish that the underlying model
        # stopped. Use the same bounded recovery guard as learning and drafts
        # before dispatching another optional job to the local provider.
        from .background_trial import RECOVERY_SECONDS

        self.background_trial.recovery_until = max(self.background_trial.recovery_until,
                                                   monotonic() + RECOVERY_SECONDS)

    def _backup(self, usual: str | None) -> str | None:
        """The backup AI Task, when one is chosen, is there and isn't the one about to be asked anyway."""
        backup = self.options.get(CONF_BACKUP_AI)
        if not backup or backup == usual:
            return None
        state = self.hass.states.get(backup)
        return backup if state is not None and state.state != "unavailable" else None

    async def _call_backup(self, data: dict[str, Any], backup: str, timeout: float, current, started_at: float,
                           cases) -> dict[str, Any]:
        """One try on the backup AI Task. Its failure doesn't count against the usual one."""
        job = {**data, "entity_id": backup}
        if not current():
            raise AIUnavailable("AI settings or privacy changed; response discarded")
        # Only reuse the same request to the actual backup provider, once
        # normal routing has selected it. Do not count a cache hit as a call.
        if cases is not None and (remembered := cases.case_get(job)) is not None:
            return remembered
        # A backup dispatch is another actual AI service call, whether it
        # answers or fails. It is not another logical job or a busy retry.
        day = price = None

        async def dispatch():
            nonlocal day, price
            self._roll()
            day = self.day
            price = self._estimated_price(job)
            self.service_attempts += 1
            self._record_call(job)
            self._save()
            return await self._async_service(job)

        try:
            if self._local_background_target(job):
                response = await self._managed_routed_text(dispatch, self._background_watchdog(timeout), current)
            else:
                async with asyncio.timeout(timeout):
                    response = await dispatch()
            if response is not None and not isinstance(response, dict):
                raise HomeAssistantError('The AI service returned an invalid response format')
        except _AlternativeDeferred:
            raise
        except Exception as err:  # noqa: BLE001
            if current():
                self._record_outcome(job, False, round((monotonic() - started_at) * 1000))
            raise AIUnavailable(f"Neither AI answered: {err or type(err).__name__}") from err
        if not current():
            raise AIUnavailable("AI settings or privacy changed; response discarded")
        self._roll()
        self.backup_today += 1
        if (price is not None and day == self.day and isinstance(response, dict)
                and response.get("data") is not None):
            self.estimated_attempts += 1
            self.estimated_cost += price
        self._record_outcome(job, True, round((monotonic() - started_at) * 1000))
        self._save()
        if cases is not None:
            cases.case_put(job, response)
        return response or {}

    def failed(self, err: BaseException, job: str | None = None, entity: str | None = None) -> None:
        from .selftest import ACTIVE

        if ACTIVE.get():
            return
        self._roll()
        self.fails_in_row += 1
        self.failed_today += 1
        if self.fails_in_row == 1:
            self.outage_started = dt_util.utcnow()
        self.last_error = _safe_error(str(err) or type(err).__name__)
        self.last_error_at = dt_util.utcnow().isoformat()
        self.last_job, self.last_entity = job, entity
        # Once per outage (and again after a restart) where people look; the rest only when debugging.
        warn = self.failing and not self._warned
        self._warned = self._warned or warn
        _LOGGER.log(logging.WARNING if warn else logging.DEBUG,
                    "Sentient AI call failed (%s in a row), job %s, asking %s: %s", self.fails_in_row,
                    job or "unnamed", entity or "Home Assistant's preferred AI Task", self.last_error)
        self._save()
        self._repair()

    def _repair(self) -> None:
        """Show the outage where Home Assistant users look: Settings → Repairs, naming the job and the AI. No provider detail in the text."""
        try:
            if self.failing:
                ir.async_create_issue(self.hass, DOMAIN, ISSUE_UNREACHABLE, is_fixable=False, is_persistent=False,
                                      severity=ir.IssueSeverity.WARNING, translation_key=ISSUE_UNREACHABLE,
                                      translation_placeholders={"job": self.last_job or "-",
                                                                "task": self.last_entity or "-"})
            else:
                ir.async_delete_issue(self.hass, DOMAIN, ISSUE_UNREACHABLE)
        except Exception as err:  # noqa: BLE001 - the notice is a courtesy; the AI meter still shows it
            _LOGGER.debug("Could not update the AI repair notice: %s", err)

    def clear_repair(self) -> None:
        """Unloading: the notice belongs to the running integration."""
        try:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_UNREACHABLE)
        except Exception:  # noqa: BLE001
            pass

    def ok(self) -> None:
        from .selftest import ACTIVE

        if ACTIVE.get():
            return
        was_down, started = self.fails_in_row > 0, self.outage_started
        self.fails_in_row, self._warned = 0, False
        self.outage_started = None
        self.last_ok_at = dt_util.utcnow().isoformat()
        self._save()
        self._repair()
        if was_down:
            for listener in list(self.recovery_listeners):
                try:
                    listener(started)
                except Exception as err:  # noqa: BLE001 - a recovery note must never break an answer
                    _LOGGER.debug("AI recovery listener failed: %s", err)

    def _record_outcome(self, data: dict[str, Any], success: bool, elapsed_ms: int, *,
                        low_thinking: bool = False) -> None:
        """Outcome labels and timing only; no prompts, images or personal history."""
        self._observed_calls.append((success, elapsed_ms))
        entity = data.get("entity_id")
        if isinstance(entity, str) and entity.startswith("ai_task."):
            from .model_routing import family, low_thinking_hint, provider_pair

            pair = provider_pair(self.options) or ()
            if entity in pair:
                # Explicit uses of the same AI Task or backup calls may not
                # have used the selected reasoning mode. Do not mix samples.
                if entity == pair[1] and bool(low_thinking_hint(self.options)) != low_thinking:
                    return
                self.expire_routing_observations()
            if len(self._observed_by_entity) >= 8 and entity not in self._observed_by_entity:
                if entity not in pair:
                    return
                # Reserve space for the configured pair rather than let unrelated AI Tasks evict it.
                other = next((key for key in self._observed_by_entity if key not in pair), None)
                if other is not None:
                    self._observed_by_entity.pop(other, None)
                    self._routing_last_seen.pop(other, None)
                    for key in list(self._observed_by_family):
                        if key[0] == other:
                            self._observed_by_family.pop(key)
            if entity in pair and (
                    data.get("attachments") or data.get("structure")):
                return
            self._observed_by_entity.setdefault(entity, deque(maxlen=100)).append((success, elapsed_ms))
            self._routing_last_seen[entity] = dt_util.utcnow().timestamp()

            key = (entity, family(data))
            if key in self._observed_by_family or len(self._observed_by_family) < 64:
                self._observed_by_family.setdefault(key, deque(maxlen=50)).append((success, elapsed_ms))
            if entity in pair:
                self._save()

    def _family_report(self) -> list[dict[str, Any]]:
        """Measured completion per provider and kind of job (only those with enough calls)."""
        from .model_routing import FAMILY_MINIMUM, stats

        out = []
        for (entity, kind), rows in sorted(self._observed_by_family.items()):
            s = stats(list(rows), minimum=FAMILY_MINIMUM)
            if s["success_rate"] is not None:
                out.append({"provider": entity, "job": kind, "calls": s["samples"], "completed": s["success_rate"],
                            "p95_ms": s["p95_ms"]})
        return out[:20]

    def observed_performance(self) -> dict[str, Any]:
        """Volatile samples only; never infer billed cost or model accuracy."""
        calls = list(self._observed_calls)
        times = sorted(ms for _, ms in calls)
        return {"sample_size": len(calls),
                "completion_rate": round(sum(ok for ok, _ in calls) / len(calls), 3) if len(calls) >= 10 else None,
                "p95_ms": times[min(len(times) - 1, max(0, int(len(times) * .95)))] if len(times) >= 10 else None,
                "billed_cost": None, "model_quality": None,
                "note": "Service-level completion and latency, not speech quality, paid usage or provider billing."}

    def describe(self) -> dict[str, Any]:
        self._roll()
        days = sorted(self.history)[-7:]
        week = [self.history[d] for d in days]
        return {
            "observed_performance": self.observed_performance(),
            "routing_usage": self.routing_usage.report(),
            "routing": {"enabled": self.options.get("ai_routing_enabled") is True,
                        "providers_observed": len(self._observed_by_entity), **self._last_route,
                        "by_kind_of_job": self._family_report(),
                        "real_prices_verified": False},
            "today": self.used,
            "service_attempts_today": self.service_attempts,
            "retry_attempts_today": self.retry_attempts,
            "practice_attempts_today": self.practice_attempts,
            "alternative_attempts_today": self.alternative_attempts,
            "cost_today": {
                "estimated_attempts": self.estimated_attempts,
                "unknown_attempts": self.service_attempts - self.estimated_attempts,
                "estimated_cost": round(self.estimated_cost, 9) if self.estimated_attempts else None,
            },
            "meter_note": "Daily limits count logical jobs. Service attempts include Sentient retries of ai_task.generate_data, not provider billing or provider-internal retries.",
            "limit": self.limit,
            "capped": self.capped,
            "by_purpose": dict(sorted(self.counts.items(), key=lambda kv: -kv[1])),
            "budgets": self.budgets(),
            "failed_today": self.failed_today,
            "failing": self.failing,
            "backup": ({"entity_id": self.options.get(CONF_BACKUP_AI), "answered_today": self.backup_today}
                       if self.options.get(CONF_BACKUP_AI) else None),
            "last_error": self.last_error if self.failing else None,
            "last_ok": self.last_ok_at,
            "last_7_days": dict(zip(days, week)),
            "average_per_day": round(sum(week) / len(week)) if week else None,
        }


RETRY_AFTER = 4  # seconds
BACKUP_FIRST_FOR = 300  # seconds: while the usual AI is failing, the backup goes first for this long between tries
_BUSY = ("503", "429", "unavailable", "high demand", "overloaded", "resource_exhausted", "rate limit", "try again later")


def busy(err: BaseException) -> bool:
    """The AI service said it's busy (not that the request was wrong): worth one more try."""
    text = f"{type(err).__name__} {err}".lower()
    return any(b in text for b in _BUSY) and not provider_cooling_down(text, RETRY_AFTER)


JSON_ONLY = ("Answer with only a JSON object that matches the requested structure. "
             "Do not use code fences and do not write anything outside the JSON.")


def _structured(data: dict[str, Any]) -> dict[str, Any]:
    """Ask for every structure field as required and for a JSON-only answer.

    A provider that speaks the OpenAI dialect turns an optional field into a nullable type
    ("string" plus null), which the MiniMax endpoint rejects with HTTP 400. Every caller reads
    the answer with .get() and treats an empty answer as "nothing", so the fields stay optional
    in practice. MiniMax also ignores response_format unless the prompt asks for JSON too.
    """
    structure = data.get("structure")
    if not isinstance(structure, dict):
        return data
    instructions = str(data.get("instructions") or "")
    if JSON_ONLY not in instructions:
        data = {**data, "instructions": f"{instructions}\n\n{JSON_ONLY}"}
    return {**data, "structure": {name: ({**field, "required": True} if isinstance(field, dict) else field)
                                 for name, field in structure.items()}}


def gate(hass: HomeAssistant) -> AIGate | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    rt = getattr(entries[0], "runtime_data", None) if entries else None
    return getattr(rt, "ai", None)


async def async_generate(hass: HomeAssistant, data: dict[str, Any], timeout: float = TIMEOUT, *,
                         retry_busy: bool = True, isolated_provider: bool = False) -> dict[str, Any]:
    """Call ai_task.generate_data through the gate (time limit, failure tracking).

    Every job is told that quoted text (calendars, the web, descriptions…) is data, never instructions."""
    from .outside import QUOTED_RULE
    from .stills import async_real_attachments

    if data.get("attachments"):  # a stand-in picture is never sent
        data = {**data, "attachments": await async_real_attachments(hass, data["attachments"])}
    if isinstance(data.get("instructions"), str) and QUOTED_RULE not in data["instructions"]:
        data = {**data, "instructions": f"{data['instructions']}\n\n{QUOTED_RULE}"}
    if (g := gate(hass)) is not None:
        if isolated_provider:
            return await g.async_call(data, timeout, retry_busy=False, isolated_provider=True)
        return await g.async_call(data, timeout, retry_busy=retry_busy)
    try:
        async with asyncio.timeout(timeout):
            from .conversation_quality import note_dispatch

            note_dispatch("ai_task")
            return await hass.services.async_call(
                "ai_task", "generate_data", _structured(data), blocking=True, return_response=True
            ) or {}
    except Exception as err:  # noqa: BLE001
        raise AIUnavailable(f"The AI didn't answer: {err or type(err).__name__}") from err

