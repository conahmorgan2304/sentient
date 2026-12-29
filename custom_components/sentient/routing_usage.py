"""Count actual provider dispatch substitutions, not estimates of a bill.

The usual provider was not dispatched for a successful alternative response.
A configured positive/zero price is only an administrator's estimate, not
evidence of billing, locality or semantic correctness.
"""
from datetime import timedelta

from homeassistant.util import dt as dt_util

from .numeric import finite_float

KEEP = 7
REPLACEMENTS = ("text_response", "verified_speech_pack", "fault_draft")
COUNTERS = {*REPLACEMENTS, "zero_estimate_replacements", "trial_calls", "fault_draft_calls", "routed_fallbacks",
            "camera_headroom_deferrals", "fault_draft_accepted"}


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

    def count(self, key, zero_estimate=False):
        if key not in COUNTERS:
            return
        self._trim()
        row = self.days.setdefault(dt_util.now().date().isoformat(), {})
        row[key] = row.get(key, 0) + 1
        if key in REPLACEMENTS and zero_estimate:
            row["zero_estimate_replacements"] = row.get("zero_estimate_replacements", 0) + 1

    def saved(self):
        self._trim()
        return {day: dict(row) for day, row in self.days.items()}

    def restore(self, data):
        self.days = {}
        if not isinstance(data, dict):
            return
        for day in self._dates():
            row = data.get(day)
            if not isinstance(row, dict):
                continue
            clean = {k: v for k, v in row.items() if k in COUNTERS and type(v) is int and 0 <= v <= 1000000}
            clean["zero_estimate_replacements"] = min(clean.get("zero_estimate_replacements", 0),
                                                       sum(clean.get(k, 0) for k in REPLACEMENTS))
            self.days[day] = clean

    def report(self):
        self._trim()

        def summary(rows):
            out = {k: sum(row.get(k, 0) for row in rows) for k in sorted(COUNTERS)}
            out["replaced"] = sum(out[k] for k in REPLACEMENTS)
            return out

        return {"today": summary([self.days.get(self._dates()[0], {})]),
                "last_7_days": summary(list(self.days.values())), "billed_savings_known": False}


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
