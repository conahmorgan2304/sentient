"""Observed before/after comparisons without claims of causation."""
from __future__ import annotations
from typing import Any
from datetime import datetime, timezone, timedelta
import re

SELFTEST_VERSIONS = 8
SELFTEST_DAYS = 30
MIN_SELFTEST_PAIRS = 8
_MARKS = {"passed": 0, "unverified": 1, "failed": 2}

def compare(before: dict[str, Any], after: dict[str, Any], *, metric: str,
            min_samples: int = 20) -> dict[str, Any]:
    try:
        b, a = before[metric], after[metric]
        bn, an = int(before["samples"]), int(after["samples"])
        b, a = float(b), float(a)
        if not (bn >= min_samples and an >= min_samples and 0 <= b <= 1 and 0 <= a <= 1):
            raise ValueError()
    except (TypeError, ValueError, KeyError, OverflowError):
        return {"measured": False, "difference": None, "causal_improvement": None}
    return {"measured": True, "before": b, "after": a, "difference": round(a-b, 3),
            "samples_before": bn, "samples_after": an, "causal_improvement": None,
            "note": "Observed association only; changing household conditions may explain differences."}



def retain_selftests(items: list, *, now: datetime | None = None) -> list[dict]:
    """Bounded latest independently graded check digests per observed version."""
    now = now or datetime.now(timezone.utc)
    latest = {}
    for item in items[-SELFTEST_VERSIONS * 2:] if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        version, stamp = item.get("version"), item.get("time")
        if (not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+.][a-zA-Z0-9.-]+)?", version)
                or not isinstance(stamp, str)):
            continue
        try:
            when = datetime.fromisoformat(stamp)
            if when.tzinfo is None or not now - timedelta(days=SELFTEST_DAYS) <= when <= now:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        checks = {}
        raw = item.get("checks")
        for row in raw[:32] if isinstance(raw, list) else []:
            if not isinstance(row, dict):
                continue
            key, mark = row.get("question"), row.get("status")
            if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key) or not isinstance(mark, str) or mark not in _MARKS:
                continue
            if key not in checks or _MARKS[mark] > _MARKS[checks[key]]:
                checks[key] = mark
        if checks and (version not in latest or when >= latest[version][0]):
            latest[version] = (when, {"version": version, "time": stamp, "checks": [
                {"question": key, "status": mark} for key, mark in checks.items()]})
    return [item for _, item in sorted(latest.values(), key=lambda entry: entry[0])][-SELFTEST_VERSIONS:]


def compare_selftests(items: list, *, now: datetime | None = None) -> dict[str, Any]:
    """Compare original grades for exact matched questions across two actual versioned tests."""
    history = retain_selftests(items, now=now)
    empty = {"measured": False, "difference": None, "causal_improvement": None,
             "metric": "paired_selftest_pass_fraction", "matched_questions": 0, "unverified_pairs": 0,
             "minimum_pairs": MIN_SELFTEST_PAIRS,
             "note": "Paired household self-test evidence only; not general voice accuracy or causal improvement."}
    if len(history) < 2:
        return {**empty, "reason": "No two retained, independently graded versions to compare."}
    old, new = history[-2:]
    if datetime.fromisoformat(old["time"]) >= datetime.fromisoformat(new["time"]):
        return {**empty, "reason": "The two versioned tests do not have a proven before/after order."}
    before = {row["question"]: row["status"] for row in old["checks"]}
    after = {row["question"]: row["status"] for row in new["checks"]}
    shared = set(before) & set(after)
    pairs = [key for key in shared if before[key] != "unverified" and after[key] != "unverified"]
    info = {**empty, "before_version": old["version"], "after_version": new["version"],
            "before_time": old["time"], "after_time": new["time"], "matched_questions": len(shared),
            "unverified_pairs": len(shared) - len(pairs), "comparable_pairs": len(pairs)}
    if len(pairs) < MIN_SELFTEST_PAIRS:
        return {**info, "reason": "Too few matching independently graded questions."}
    n = len(pairs)
    before_pass = sum(before[key] == "passed" for key in pairs)
    after_pass = sum(after[key] == "passed" for key in pairs)
    observed = compare({"samples": n, "rate": before_pass/n}, {"samples": n, "rate": after_pass/n},
                       metric="rate", min_samples=MIN_SELFTEST_PAIRS)
    return {**info, **observed, "before_passed": before_pass, "after_passed": after_pass,
            "improved_pairs": sum(before[key] == "failed" and after[key] == "passed" for key in pairs),
            "regressed_pairs": sum(before[key] == "passed" and after[key] == "failed" for key in pairs),
            "note": empty["note"]}
