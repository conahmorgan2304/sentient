"""Count actual provider dispatch substitutions, not estimates of a bill.

The usual provider was not dispatched for a successful alternative response.
A configured positive/zero price is only an administrator's estimate, not
evidence of billing, locality or semantic correctness.
"""
from copy import deepcopy
from datetime import timedelta

from homeassistant.util import dt as dt_util

from .numeric import finite_float

KEEP = 7
REPLACEMENTS = ("text_response", "verified_speech_pack", "fault_draft")
COUNTERS = {*REPLACEMENTS, "zero_estimate_replacements", "trial_calls", "fault_draft_calls", "routed_fallbacks",
            "camera_headroom_deferrals", "fault_draft_accepted", "quality_deferrals",
            "ordinary_trial_family", "ordinary_media", "ordinary_other", "ordinary_without_trial_profile"}


class RoutingUsage:
    def __init__(self):
        self.days = {}

    def clear(self):
        self.days.clear()

    def _dates(self):
        today = dt_util.now().date()
        return [(today - timedelta(days=i)).isoformat() for i in range(KEEP)]

    def _trim(self):
        allowed = set(self._dates())
        self.days = {d: row for d, row in self.days.items() if d in allowed}

    def count(self, key, zero_estimate=False, *, job=None):
        if key not in COUNTERS:
            return
        self._trim()
        row = self.days.setdefault(dt_util.now().date().isoformat(), {})

        def increment(target):
            target[key] = target.get(key, 0) + 1
            if key in REPLACEMENTS and zero_estimate:
                target["zero_estimate_replacements"] = target.get("zero_estimate_replacements", 0) + 1

        increment(row)
        from .background_trial import JOBS

        if key in {"fault_draft", "fault_draft_calls", "fault_draft_accepted"}:
            job = "write up a fault"
        if isinstance(job, str) and job in JOBS:
            increment(row.setdefault("by_job", {}).setdefault(job, {}))

    def trial_dispatches_today(self) -> int:
        """Actual shadow dispatches across the day's provider profiles."""
        return self.days.get(dt_util.now().date().isoformat(), {}).get("trial_calls", 0)

    def saved(self):
        self._trim()
        return deepcopy(self.days)

    def restore(self, data):
        self.days = {}
        if not isinstance(data, dict):
            return
        for day in self._dates():
            row = data.get(day)
            if not isinstance(row, dict):
                continue
            clean = self._clean(row)
            from .background_trial import JOBS

            jobs = row.get("by_job")
            if isinstance(jobs, dict):
                # The aggregate is the upper bound on attributed activity.
                # Old history has no family receipts and must not be invented.
                attributed = {}
                remaining = dict(clean)
                for job in sorted(JOBS & jobs.keys()):
                    if isinstance(jobs[job], dict):
                        scoped = self._clean(jobs[job])
                        scoped = {key: min(value, remaining.get(key, 0)) for key, value in scoped.items()}
                        scoped = self._clean(scoped)
                        for key, value in scoped.items():
                            remaining[key] = remaining.get(key, 0) - value
                        attributed[job] = scoped
                if attributed:
                    clean["by_job"] = attributed
            self.days[day] = clean

    @staticmethod
    def _clean(row):
        clean = {k: v for k, v in row.items() if k in COUNTERS and type(v) is int and 0 <= v <= 1000000}
        if "ordinary_without_trial_profile" in clean:
            clean["ordinary_without_trial_profile"] = min(clean["ordinary_without_trial_profile"],
                                                           clean.get("ordinary_trial_family", 0))
        clean["zero_estimate_replacements"] = min(clean.get("zero_estimate_replacements", 0),
                                                   sum(clean.get(k, 0) for k in REPLACEMENTS))
        return clean

    def report(self):
        self._trim()

        def summary(rows):
            out = {k: sum(row.get(k, 0) for row in rows) for k in sorted(COUNTERS)}
            out["replaced"] = sum(out[k] for k in REPLACEMENTS)
            return out

        today = self.days.get(self._dates()[0], {})
        days = list(self.days.values())
        jobs = sorted({job for row in days for job in row.get("by_job", {})})
        return {"today": summary([today]), "last_7_days": summary(days), "billed_savings_known": False,
                "by_job": {job: {"today": summary([today.get("by_job", {}).get(job, {})]),
                                 "last_7_days": summary([row.get("by_job", {}).get(job, {}) for row in days])}
                           for job in jobs}}


def zero_estimate_replacement(options, ordinary, alternative):
    """Do not apply the primary's estimate to an explicitly chosen strong AI."""
    if ordinary != options.get("ai_task_entity") or alternative != options.get("ai_routing_alternative"):
        return False
    if not ordinary or not alternative or ordinary == alternative:
        return False
    primary = options.get("ai_routing_primary_cost")
    secondary = options.get("ai_routing_alternative_cost")
    return (type(primary) in (int, float) and type(secondary) in (int, float)
            and finite_float(primary) is not None and 0 < primary <= 100 and secondary == 0)
