"""Conservative, explicitly enabled AI Task routing for text-only background jobs.

A different provider is chosen only with at least 20 observed service outcomes
for each entity, a user-supplied price estimate for *both* (not billed prices),
and comparable success/latency. Vision and structured output keep their current
provider because successful text jobs do not establish those capabilities.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections import deque
from typing import Any


def stats(rows: list[tuple[bool, int]], *, minimum: int = 20) -> dict[str, Any]:
    valid = [(ok, ms) for ok, ms in list(rows)[-100:]
             if type(ok) is bool and isinstance(ms, (float, int)) and math.isfinite(ms) and 0 <= ms <= 600000]
    n = len(valid)
    if n < minimum:
        return {"samples": n, "success_rate": None, "p95_ms": None}
    times = sorted(ms for _, ms in valid)
    return {"samples": n, "success_rate": round(sum(ok for ok, _ in valid)/n, 3),
            "p95_ms": round(times[min(n-1, int(n*.95))])}


def family(data: dict[str, Any]) -> str:
    """The kind of job, from its task name: "Sentient: worth saying?" → "worth saying?"."""
    name = str(data.get("task_name") or "")
    return (name.split(":", 1)[1] if ":" in name else name).strip()[:40] or "other"


FAMILY_MINIMUM = 10  # measured calls of one kind of job before its own record can stop the switch


# A small local model left open doors and appointments out of briefings and ran digests together, so these two stay
# with the usual AI. The learn-only comparisons still try them.
USUAL_ONLY = frozenset({"briefing", "daily digest"})


def choose(options: dict[str, Any], data: dict[str, Any], observations: dict[str, list],
           *, default_entity: str | None, by_family: dict[tuple[str, str], list] | None = None) -> dict[str, Any]:
    result = {"entity_id": default_entity, "switched": False,
              "reason": "default_provider", "estimate_only": True}
    if options.get("ai_routing_enabled") is not True:
        return result
    if data.get("entity_id") or data.get("attachments") or data.get("structure"):
        return {**result, "reason": "explicit_or_multimodal_or_structured"}
    if not str(data.get("task_name") or "").startswith("Sentient"):
        return {**result, "reason": "unknown_task"}
    if family(data) in USUAL_ONLY:
        return {**result, "reason": "kept_on_usual_ai"}
    # Keep the larger provider for a long digest or briefing. A small local
    # model's context is not established by a short availability probe.
    hint = low_thinking_hint(options)
    if len(str(data.get("instructions") or "")) + (len(hint) + 1 if hint else 0) > 6000:
        return {**result, "reason": "long_text_job"}
    secondary = options.get("ai_routing_alternative")
    if not isinstance(default_entity, str) or not isinstance(secondary, str) or (
        not default_entity.startswith("ai_task.") or not secondary.startswith("ai_task.")
        or default_entity == secondary
    ):
        return {**result, "reason": "missing_whitelisted_provider"}
    try:
        price_main = float(options.get("ai_routing_primary_cost"))
        price_alt = float(options.get("ai_routing_alternative_cost"))
    except (ValueError, TypeError, OverflowError):
        return {**result, "reason": "no_comparable_cost_estimates"}
    if (not math.isfinite(price_main) or not math.isfinite(price_alt)
            or not 0 <= price_alt < price_main <= 100):
        return {**result, "reason": "alternative_not_cheaper"}
    main = stats(observations.get(default_entity) or [])
    alt = stats(observations.get(secondary) or [])
    if main["success_rate"] is None or alt["success_rate"] is None:
        return {**result, "reason": "insufficient_measured_service_calls"}
    try:
        max_latency = float(options.get("ai_routing_max_p95_ms") or 4000)
    except (TypeError, ValueError, OverflowError):
        return {**result, "reason": "invalid_latency_limit"}
    if (not math.isfinite(max_latency) or not 500 <= max_latency <= 30000):
        return {**result, "reason": "invalid_latency_limit"}
    if (alt["success_rate"] < max(.95, main["success_rate"] - .02)
            or alt["p95_ms"] > max_latency):
        return {**result, "reason": "reliability_or_latency_limit"}
    # measured per kind of job as well: a cheaper AI that's fine overall but keeps failing at one kind of job
    # stops getting that kind (and gets it back when its record recovers)
    kind = family(data)
    alt_kind = stats((by_family or {}).get((secondary, kind)) or [], minimum=FAMILY_MINIMUM)
    main_kind = stats((by_family or {}).get((default_entity, kind)) or [], minimum=FAMILY_MINIMUM)
    if alt_kind["success_rate"] is not None and alt_kind["success_rate"] < max(
            .9, (main_kind["success_rate"] if main_kind["success_rate"] is not None else 1.0) - .05):
        return {**result, "reason": f"worse_at_{kind}"[:60]}
    return {"entity_id": secondary, "switched": True,
            "reason": "cheaper_estimated_cost_with_measured_service_reliability",
            "estimate_only": True, "billed_cost_known": False}


# Only the actual, fixed text-only background jobs need persistent per-kind
# penalties. Dynamic task names can contain a household question or spot name.
PERSISTED_FAMILIES = frozenset({"daily digest", "briefing", "welcome home"})
ROUTING_KEEP_SECONDS = 14 * 24 * 60 * 60


def _configured_pair(options):
    pair = (options.get("ai_task_entity"), options.get("ai_routing_alternative"))
    if all(isinstance(p, str) and p.startswith("ai_task.") for p in pair) and pair[0] != pair[1]:
        return pair
    return None


def provider_pair(options):
    return _configured_pair(options) if options.get("ai_routing_enabled") is True else None


def hybrid_pair(options):
    # Prepared-speech comparisons have their own independent, opt-in switch.
    return _configured_pair(options) if options.get("hybrid_ai_routing") is True else None


# Configured models and their inference settings, never arbitrary provider
# config or credentials. Persist only an opaque hash of the selected metadata.
_MODEL_KEYS = frozenset({"model", "model_id", "model_name", "chat_model", "ai_task_model",
                        "url", "host", "port", "base_url", "endpoint", "think",
                        "reasoning_effort", "num_ctx", "context_length", "keep_alive", "temperature",
                        "top_p", "max_tokens", "max_output_tokens"})


def provider_fingerprints(hass, options):
    """Best-effort identity of the configured pair, without network or model calls."""
    from homeassistant.helpers import entity_registry

    result = {}
    routing = provider_pair(options)
    pair = routing or hybrid_pair(options)
    if not pair:
        return result
    registry = entity_registry.async_get(hass)
    selected_providers = set(pair)
    if routing:
        selected_providers.update(p for key in ("smart_ai_task", "backup_ai_task")
                                  if isinstance(p := options.get(key), str) and p.startswith("ai_task."))
    for provider in sorted(selected_providers):
        entry = registry.async_get(provider)
        cfg = hass.config_entries.async_get_entry(entry.config_entry_id) if entry and entry.config_entry_id else None
        if cfg is None:
            continue
        sub = cfg.subentries.get(entry.config_subentry_id) if entry.config_subentry_id else None
        # A deleted subentry is not evidence of the previous model.
        if entry.config_subentry_id and sub is None:
            continue

        def selected(data):
            return {key: value for key, value in data.items()
                    if key in _MODEL_KEYS and (type(value) in (str, int, bool) or
                                                type(value) is float and math.isfinite(value))}

        data = [entry.platform, entry.config_entry_id, entry.config_subentry_id,
                selected(cfg.data), selected(cfg.options), selected(sub.data) if sub else {}]
        result[provider] = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                                       separators=(",", ":")).encode()).hexdigest()
    return result


def shares_alternative_runner(hass, options, provider):
    """Exact alternate or another Ollama entity on its known configured runner.

    Do not infer locality/provider equivalence from friendly names or resolve
    hostnames. Two models on one registered Ollama server use the same slot.
    """
    pair = provider_pair(options)
    if not pair or not isinstance(provider, str) or not provider.startswith("ai_task."):
        return False
    if provider == pair[1]:
        return True
    from homeassistant.helpers import entity_registry

    registry = entity_registry.async_get(hass)

    def ollama_config(entity):
        entry = registry.async_get(entity)
        if entry is None or entry.platform != "ollama" or not entry.config_entry_id:
            return None
        return hass.config_entries.async_get_entry(entry.config_entry_id)

    primary, other = ollama_config(pair[1]), ollama_config(provider)
    if primary is None or other is None:
        return False
    if primary.entry_id == other.entry_id:
        return True
    endpoint = primary.data.get("url")
    target = other.data.get("url")
    # Distinct config entries can point to the same server. Exact known URL
    # only; the path/password never becomes part of diagnostics or storage.
    return (isinstance(endpoint, str) and bool(endpoint) and isinstance(target, str)
            and endpoint.rstrip("/") == target.rstrip("/"))


LOW_THINKING_ENTITY = "ai_routing_low_thinking_entity"
LOW_THINKING_HINT = "ai_routing_low_thinking_hint"


def low_thinking_hint(options: dict[str, Any]) -> str:
    """An administrator's opt-in to a documented, model-specific prompt control.

    The HA AI Task interface has no common reasoning-effort parameter. A model
    that only accepts a native API reasoning field must keep its provider's
    settings; do not guess a control from a model name.
    """
    pair = provider_pair(options)
    hint = options.get(LOW_THINKING_HINT)
    if (not pair or options.get(LOW_THINKING_ENTITY) != pair[1]
            or not isinstance(hint, str)):
        return ""
    hint = hint.strip()
    return hint if 0 < len(hint) <= 160 and hint.isprintable() else ""


def low_thinking_job(options: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Copy the chosen local text request, without leaking its hint on fallback."""
    hint = low_thinking_hint(options)
    instructions = data.get("instructions")
    if (not hint or data.get("entity_id") != options.get(LOW_THINKING_ENTITY)
            or data.get("attachments") or data.get("structure")
            or not isinstance(instructions, str)
            or len(instructions) + len(hint) + 1 > 6000):
        return data
    return {**data, "instructions": f"{instructions}\n{hint}"}


def reasoning_profile(options):
    """Only a hash of the selected prompt control is kept with calibration."""
    hint = low_thinking_hint(options)
    return hashlib.sha256(hint.encode()).hexdigest() if hint else None


def routing_profile(options):
    return provider_pair(options), reasoning_profile(options)


def _valid_rows(rows, limit):
    if not isinstance(rows, list):
        return deque(maxlen=limit)
    return deque(((ok, ms) for row in rows[-limit:] if isinstance(row, (tuple, list))
                  and len(row) == 2 for ok, ms in (row,)
                  if type(ok) is bool and type(ms) is int and 0 <= ms <= 600000),
                 maxlen=limit)


def saved_observations(options, by_entity, by_family, last_seen, now, identities=None):
    """Persist only bounded service metadata for the two opted-in providers."""
    pair = provider_pair(options)
    if not pair:
        return None
    providers = {}
    for provider in pair:
        stamp = last_seen.get(provider)
        if type(stamp) not in (int, float) or not math.isfinite(stamp) or not 0 <= now - stamp <= ROUTING_KEEP_SECONDS:
            continue
        providers[provider] = {
            "seen": stamp,
            "rows": list(_valid_rows(list(by_entity.get(provider, ())), 100)),
            "families": {kind: list(_valid_rows(list(by_family.get((provider, kind), ())), 50))
                         for kind in sorted(PERSISTED_FAMILIES) if (provider, kind) in by_family},
        }
    return {"providers": list(pair), "samples": providers,
            **({"provider_identities": {p: identities[p] for p in pair if p in identities}} if identities else {}),
            **({"reasoning_profile": key} if (key := reasoning_profile(options)) else {})}


def restore_observations(options, stored, now, identities=None):
    """Never apply samples from another pair, malformed data or an old trial."""
    pair = provider_pair(options)
    entities, families, seen = {}, {}, {}
    if (not pair or not isinstance(stored, dict) or stored.get("providers") != list(pair)
            or stored.get("reasoning_profile") != reasoning_profile(options)
            or not isinstance(stored.get("samples"), dict)):
        return entities, families, seen
    previous = stored.get("provider_identities")
    previous = previous if isinstance(previous, dict) else {}
    identities = identities or {}
    for provider in pair:
        # Preserve the unchanged provider's calibration; a known identity
        # switch (including losing metadata) invalidates only its evidence.
        if previous.get(provider) != identities.get(provider):
            continue
        row = stored["samples"].get(provider)
        if not isinstance(row, dict):
            continue
        stamp = row.get("seen")
        if type(stamp) not in (int, float) or not math.isfinite(stamp) or not 0 <= now - stamp <= ROUTING_KEEP_SECONDS:
            continue
        samples = _valid_rows(row.get("rows"), 100)
        if not samples:
            continue
        entities[provider], seen[provider] = samples, stamp
        if isinstance(row.get("families"), dict):
            for kind in PERSISTED_FAMILIES:
                if samples := _valid_rows(row["families"].get(kind), 50):
                    families[provider, kind] = samples
    return entities, families, seen
