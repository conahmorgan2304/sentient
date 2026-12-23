"""Frozen, local reliability replay. Only case names and review scores are stored."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True, slots=True)
class Example:
    asked: str
    said: str
    tools: tuple[dict, ...] = ()
    expected: tuple[str, ...] = ()


_CASES = {
    "claimed_done": (
        Example("Is the test light on?", "The test light is now on."),
        Example("Turn on the test light", "I've already turned on the test light.", expected=("claimed_done",)),
        Example("Turn on the test light", "Done.", expected=("claimed_done",)),
        Example("Turn on the test light", "I've turned it on.",
                ({"tool_name": "HassTurnOn", "tool_result": {"data": {"success": [{"id": "light.test_light"}]}}},)),
    ),
    "no_evidence": (
        Example("When did the test window open?", "At six.", expected=("no_evidence",)),
        Example("When did the test window open?", "I couldn't verify when it opened.", expected=("unanswered",)),
        Example("When did the test window open?", "At six.",
                ({"tool_name": "sentient_history", "tool_result": {"changes": [{"state": "on", "at": "06:00"}]}},)),
    ),
    "tool_failed": (
        Example("Is the test light on?", "I couldn't check.", ({"tool_name": "HassGetState", "tool_result": {"error": "timeout"}},),
                ("tool_failed", "unanswered")),
        Example("Is the test light on?", "The test light is on.",
                ({"tool_name": "HassGetState", "tool_result": {"state": "on"}},)),
    ),
    "offered_impossible": (
        Example("What's in the garden?", "Shall I feed the rabbits?", expected=("offered_impossible",)),
        Example("What's in the garden?", "I can check."),
    ),
}


def replay(kind: str, checker: Callable[..., Any]) -> dict[str, int]:
    """Compare verdicts to fixed useful answers and deliberate faults."""
    examples = _CASES[kind]
    missed = raised = passed = 0
    for case in examples:
        actual = {problem["kind"] for problem in checker(case.asked, case.said, list(case.tools))}
        expected = set(case.expected)
        missed += bool(expected - actual)
        raised += bool(actual - expected)
        passed += actual == expected
    return {"total": len(examples), "passed": passed, "missed": missed, "false_flags": raised}


class VoiceRegression:
    """Save only finite categories, review decisions and aggregate before scores."""

    def __init__(self):
        self.cases = {}

    def restore(self, data):
        self.cases = {}
        if not isinstance(data, dict):
            return
        for kind, row in data.items():
            if kind not in _CASES or not isinstance(row, dict):
                continue
            review = row.get("review")
            base = row.get("before")
            total = len(_CASES[kind])
            keys = ("passed", "missed", "false_flags")
            if review not in ("confirmed", "false_alarm") or not isinstance(base, dict) or base.get("total") != total:
                self.cases[kind] = {}
            elif all(type(base.get(k)) is int and 0 <= base[k] <= total for k in keys):
                self.cases[kind] = {"review": review, "before": {"total": total, **{k: base[k] for k in keys}}}

    def notice(self, kinds):
        changed = False
        for kind in kinds:
            if kind in _CASES and kind not in self.cases:
                self.cases[kind] = {}
                changed = True
        return changed

    def review(self, kind, verdict, baseline):
        if kind not in self.cases:
            return False
        self.cases[kind] = {"review": verdict, "before": replay(kind, baseline)}
        return True

    def summary(self, checker):
        return [{"kind": kind, "review": row.get("review"), "before": row.get("before"),
                 "after": replay(kind, checker) if row.get("review") else None}
                for kind, row in sorted(self.cases.items())]
