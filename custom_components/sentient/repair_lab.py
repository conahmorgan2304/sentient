"""Read-only evidence around a repair draft. No test is started and no fix is applied.

The reliability log retains only flagged turns; silence is not evidence of a
repair. The existing scheduled self-test supplies independently marked samples.
Its original marks are saved separately so retrospective rejudging cannot
be mistaken for a new observation.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from homeassistant.util import dt as dt_util

MAX_CASES = 32
MAX_QUESTIONS = 10
_UNCERTAIN = re.compile(r"\b(?:unavailable|unsettled|unknown|unverified|no usable|no reading|not verified|no evidence)\b", re.I)
_NOT_GRADED = {"asked often", "again", "unknowable", "impossible", "no lock", "vague"}


def _time(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = dt_util.parse_datetime(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed is not None and parsed.tzinfo is not None else None


def question_key(value: Any) -> str | None:
    # Exact words, apart from casing and whitespace. A clipped question cannot
    # bind a test of the complete question.
    if not isinstance(value, str) or not value.strip() or value.endswith(("…", "...")):
        return None
    normal = " ".join(value.casefold().split())
    return hashlib.sha256(normal.encode()).hexdigest()


def snapshot(results: list[dict[str, Any]], when: str, version: str) -> dict[str, Any]:
    """Capture the original marks from the already completed household self-test."""
    from .selftest import DOESNT_KNOW, UNVERIFIED_EVIDENCE

    checks = []
    for row in results[:MAX_CASES]:
        outcome = row.get("outcome")
        key = row.get("key")
        unavailable = bool(_UNCERTAIN.search(str(row.get("expected") or "")))
        abstained = bool(DOESNT_KNOW.search(str(row.get("answer") or "")))
        if (key in _NOT_GRADED or row.get("kind") in ("unknowable", "impossible", "vague")
                or outcome in (None, UNVERIFIED_EVIDENCE, "incorrect_test_expectation", "correct_uncertainty")
                or row.get("right") is None or unavailable):
            status = "unverified"
        elif (row.get("right") is True and outcome in ("correct", "correct_with_evidence")
              and not row.get("tool_errors") and not abstained):
            status = "passed"
        elif row.get("right") is False:
            status = "failed"
        else:
            status = "unverified"
        # The self-test already stores the question. Keep only its digest and
        # the original mark in this extra bounded snapshot, not another transcript.
        if digest := question_key(row.get("question")):
            checks.append({"question": digest, "status": status})
    return {"time": when, "version": version, "checks": checks}


def _sample(rt, keys: set[str], made: str, *, after: bool) -> dict[str, Any] | None:
    writeups = getattr(rt, "writeups", None)
    evidence = getattr(writeups, "last_test", None)
    if not isinstance(evidence, dict):
        return None
    when, cut = _time(evidence.get("time")), _time(made)
    now = dt_util.utcnow()
    from datetime import timedelta

    if (when is None or cut is None or not now - timedelta(days=14) <= when <= now
            or (when > cut) != after):
        return None
    counts = {"passed": 0, "failed": 0, "unverified": 0}
    # Duplicated rows must not inflate a sample. If the same question has
    # inconsistent grades, keep the least favourable observed result.
    unique: dict[str, str] = {}
    rank = {"passed": 0, "unverified": 1, "failed": 2}
    for row in (evidence.get("checks") or [])[:MAX_CASES]:
        if not isinstance(row, dict) or row.get("question") not in keys or row.get("status") not in rank:
            continue
        digest, mark = row["question"], row["status"]
        if digest not in unique or rank[mark] > rank[unique[digest]]:
            unique[digest] = mark
    for mark in unique.values():
        counts[mark] += 1
    return {"time": evidence["time"], "version": evidence.get("version"), **counts} if unique else None


def baseline(rt, item: dict[str, Any]) -> dict[str, Any]:
    """Bind one immutable before-sample to the time and questions of this draft."""
    from .writeups import plain_question

    keys = {digest for row in item.get("turns", [])[:MAX_QUESTIONS]
            if isinstance(row.get("asked"), str) and plain_question(row["asked"])
            and (digest := question_key(row["asked"])) is not None}
    return {"questions": sorted(keys), "faults_before": len(item.get("turns", [])),
            "selftest_before": _sample(rt, keys, item["made"], after=False)}


def report(rt, item: dict[str, Any]) -> dict[str, Any]:
    """Compare retained observations; never infer repair success from missing evidence."""
    from .writeups import signature

    saved = item.get("repair_baseline")
    keys = set(saved.get("questions", [])[:MAX_QUESTIONS]) if isinstance(saved, dict) else set()
    made = _time(item.get("made"))
    reliability = getattr(rt, "reliability", None)
    occurrences = set()
    if made and reliability is not None and reliability.enabled:
        for row in reliability.records[:200]:
            when = _time(row.get("time"))
            if when is None or not made < when <= dt_util.utcnow():
                continue
            for problem in row.get("problems") or []:
                if problem.get("kind") != item.get("kind"):
                    continue
                sig = signature(problem["kind"], str(problem.get("detail") or ""), row.get("tools") or [])
                if hashlib.sha1("|".join(sig).encode()).hexdigest()[:10] == item["id"]:
                    occurrences.add(row["time"])
    return {
        "draft_time": item.get("made"),
        "faults_before": saved.get("faults_before") if isinstance(saved, dict) else None,
        "recurrences_observed": len(occurrences) if made and reliability is not None and reliability.enabled else None,
        "selftest_before": saved.get("selftest_before") if isinstance(saved, dict) else None,
        "selftest_after": _sample(rt, keys, item["made"], after=True) if keys else None,
        "repair_applied": None,
    }


def text(report: dict[str, Any]) -> str:
    def sample(value):
        if not value:
            return "No matching, independently graded test was retained."
        return (f"{value['time']} (Sentient {value.get('version') or 'unknown version'}): {value['passed']} passed, {value['failed']} failed, "
                f"{value['unverified']} not verified.")

    before, repeat = report["faults_before"], report["recurrences_observed"]
    return ("## Repair lab — observation only\n"
            f"Retained fault examples behind the draft: {before if before is not None else 'not recorded'}.\n"
            f"Matching faults observed after the draft: {repeat if repeat is not None else 'not available'}.\n"
            f"Matching household tests before: {sample(report['selftest_before'])}\n"
            f"Matching household tests after: {sample(report['selftest_after'])}\n"
            "Only retained faults and the most recent matching household test are compared. No recorded recurrence "
            "does not mean the fault is fixed. These are observations around the draft, not proof that a proposed "
            "repair was applied or caused a change. Nothing is executed here.")
