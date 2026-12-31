"""Measured AI Task choice for public, verifiable prepared speech data."""
from __future__ import annotations

from collections import deque
from time import monotonic

from .const import CONF_AI_TASK_ENTITY
from .model_routing import stats
from .numeric import finite_float
from .voice_locale import ANSWERS, FOLLOWUPS, LABELS, _alert_words, clean

MINIMUM = 3
KEEP = 20
OKAY = {
    "fi": {"selvä", "hyvä on", "okei"},
    "fr": {"d'accord", "très bien"},
    "de": {"okay", "in ordnung", "alles klar"},
    "es": {"de acuerdo", "está bien", "vale"},
}
ADDITIONAL_FOLLOWUPS = {"de": "Kann ich noch etwas für Sie tun?", "es": "¿Puedo ayudarte en algo más?"}
ADDITIONAL_ENDINGS = {"de": {"das ist alles", "nein danke", "hör auf zuzuhören", "brich das ab"},
                      "es": {"eso es todo", "no gracias", "deja de escuchar", "cancela eso"}}


def verified_pack(pack, language, alerts):
    """Check meaning against fixed Sentient phrasing, not a provider's verdict."""
    code = language.split("-")[0].lower()
    if code not in OKAY or not pack or not all(label in alerts for label in LABELS):
        return False
    followup = FOLLOWUPS.get(code) or ADDITIONAL_FOLLOWUPS[code]
    endings = ANSWERS[code]["end"] or ADDITIONAL_ENDINGS[code]
    return (clean(pack["followup"]) == clean(followup)
            and clean(pack["okay"]) in OKAY[code]
            and all(clean(text) in endings for text in pack["end"])
            and all(clean(text) in ANSWERS[code]["no"] for text in pack["no"])
            and all(clean(pack["alerts"][label]) == clean(alerts[label]) for label in LABELS))


class HybridModel:
    """Stores count, outcome and latency for a bounded set of provider/language pairs."""

    def __init__(self, owner):
        self.owner = owner
        self.samples = {}
        self.latest = None

    def clear(self):
        self.samples.clear()
        self.latest = None

    def invalidate_providers(self, providers):
        """Discard comparisons for changed models, retaining an unchanged reference."""
        for key in list(self.samples):
            if key[0] in providers:
                self.samples.pop(key, None)
        self.latest = None

    def restore(self, data):
        if not isinstance(data, list):
            return
        for row in data[:12]:
            if not isinstance(row, list) or len(row) != 3:
                continue
            provider, code, samples = row
            if not isinstance(provider, str) or not provider.startswith("ai_task.") or not isinstance(code, str) or code not in OKAY:
                continue
            if isinstance(samples, list):
                self.samples[provider, code] = deque(
                    ((ok, ms) for item in samples[-KEEP:] if isinstance(item, list) and len(item) == 2
                     for ok, ms in (item,) if type(ok) is bool and type(ms) is int and 0 <= ms <= 60000), maxlen=KEEP)

    def saved(self):
        return [[provider, code, list(rows)] for (provider, code), rows in list(self.samples.items())[-12:]]

    def candidate(self, code):
        # The AI Task gate refreshes identity at dispatch, which is too late
        # for this earlier choice. Revoke old model evidence before reading
        # the measured comparisons.
        self.owner.refresh_provider_identities()
        options = self.owner.options
        main = options.get(CONF_AI_TASK_ENTITY)
        candidate = options.get("ai_routing_alternative")
        if (not main or not candidate or main == candidate or not candidate.startswith("ai_task.")
                or code not in OKAY):
            return None, "not_configured"
        entity = self.owner.hass.states.get(candidate)
        if entity is None or entity.state == "unavailable":
            return None, "unavailable"
        main_cost = finite_float(options.get("ai_routing_primary_cost"))
        candidate_cost = finite_float(options.get("ai_routing_alternative_cost"))
        if main_cost is None or candidate_cost is None or not 0 <= candidate_cost < main_cost <= 100:
            return None, "unknown_or_higher_estimated_cost"
        old = stats(list(self.samples.get((main, code), ())), minimum=MINIMUM)
        new = stats(list(self.samples.get((candidate, code), ())), minimum=MINIMUM)
        if old["p95_ms"] is None or new["p95_ms"] is None:
            return None, "needs_verified_comparison"
        limit = finite_float(options.get("ai_routing_max_p95_ms")) or 4000
        if new["success_rate"] != 1 or new["p95_ms"] > min(old["p95_ms"], limit):
            return None, "candidate_failed_comparison"
        return candidate, "matched_reference"

    async def async_prepare(self, data, language, timeout, validate):
        """One existing job. Shadow computes the choice without calling a second provider."""
        from .ai import AIUnavailable, TEXT_JOB_ATTEMPTS, async_generate, gate
        from .const import CONF_HYBRID_AI_ROUTING

        owner = self.owner
        options = owner.options
        code = language.split("-")[0].lower()
        if not options.get(CONF_HYBRID_AI_ROUTING) or code not in OKAY or not data.get("entity_id"):
            return validate((await async_generate(owner.hass, data, timeout)).get("data"))
        from .llm_api import _runtime
        from .selftest import ACTIVE

        rt = _runtime(owner.hass)
        if gate(owner.hass) is not owner or not rt or rt.speech.guest_mode or ACTIVE.get():
            return validate((await async_generate(owner.hass, data, timeout)).get("data"))
        from . import phrases

        if code in ADDITIONAL_FOLLOWUPS:
            await phrases.async_load(owner.hass, language)
            if gate(owner.hass) is not owner or owner.options is not options or rt.speech.guest_mode:
                return None
        alerts = _alert_words(language)
        target, reason = self.candidate(code) if all(label in alerts for label in LABELS) else (None, "reference_unavailable")
        if target and (owner._routing_alternative_busy
                       or owner.background_trial.recovery_until > monotonic()):
            target, reason = None, "alternative_busy_or_recovering"
        if target and options.get("hybrid_ai_use_candidate") and not owner._alternative_headroom():
            target, reason = None, "alternative_camera_headroom"
            owner.note_routing_usage("camera_headroom_deferrals")
        use_candidate = bool(target and options.get("hybrid_ai_use_candidate"))
        job = {**data, "entity_id": target} if use_candidate else data
        started = monotonic()
        pack = None
        verified = False
        attempts = []
        token = TEXT_JOB_ATTEMPTS.set(attempts)
        generation = owner._generation
        if use_candidate:
            owner._routing_alternative_busy = True
        try:
            result = (await async_generate(owner.hass, job, timeout, isolated_provider=use_candidate)).get("data")
            pack = validate(result)
            verified = verified_pack(pack, language, alerts)
        finally:
            if use_candidate:
                owner._routing_alternative_busy = False
            TEXT_JOB_ATTEMPTS.reset(token)
            if (attempts and generation == owner._generation and options is owner.options
                    and not rt.speech.guest_mode):
                elapsed = max(0, min(60000, round((monotonic() - started) * 1000)))
                provider = attempts[0] if len(attempts) == 1 else None
                key = (provider, code)
                if provider:
                    if len(self.samples) >= 12 and key not in self.samples:
                        self.samples.pop(next(iter(self.samples)))
                    self.samples.setdefault(key, deque(maxlen=KEEP)).append((verified, elapsed))
                estimated = None
                if provider and provider == job.get("entity_id"):
                    cost = options.get("ai_routing_alternative_cost" if use_candidate else "ai_routing_primary_cost")
                    if not isinstance(cost, bool):
                        estimated = finite_float(cost)
                self.latest = {"job": "prepare speech language", "calls": len(attempts), "latency_ms": elapsed,
                               "verified": verified, "tools": 0, "provider": provider,
                               "candidate_used": use_candidate, "reason": reason, "billed_cost": None,
                               "estimated_cost": estimated if provider and estimated is not None and 0 <= estimated <= 100 else None}
                if use_candidate and verified and attempts == [target]:
                    owner.note_routing_usage("verified_speech_pack", data.get("entity_id"), target)
                owner._save()
        if use_candidate and not verified:
            raise AIUnavailable("The prepared speech pack did not match the local reference")
        return pack

    def report(self):
        # A read-only diagnostic must not keep displaying proof for a model
        # changed since the last job, nor dispatch a model to check it.
        self.owner.refresh_provider_identities()
        return {"latest": self.latest, "minimum_samples": MINIMUM,
                "providers": [{"provider": provider, "language": code, "calls": len(rows),
                               "verified": sum(ok for ok, _ in rows),
                               "p95_ms": stats(list(rows), minimum=1)["p95_ms"]}
                              for (provider, code), rows in self.samples.items()]}
