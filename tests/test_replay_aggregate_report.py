"""Shareable replay results omit all household data, while retaining regression checks."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("replay_cli", Path(__file__).parents[1] / "scripts/replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


async def test_aggregate_report_never_includes_private_text_timestamps_refs_or_reasons(hass):
    private = "Sensitive household name"
    protected = {"action":"spoke","text":private,"time":"2026-12-31T10:15:00+00:00",
                 "phoned":False,"kind":"critical","source":private}
    held = {"action":"held","text":private,"time":"2026-12-31T10:16:00+00:00",
            "phoned":False,"reason":private}
    old = {"ref":private,"from":"2026-12-31T10:00:00","to":"2026-12-31T11:00:00",
           "decisions":[protected,held],"ai_requests":3}
    new = {"ref":private,"decisions":[held],"ai_requests":2}
    report, failed = replay.aggregate_report([(old,new),(new,old)])
    assert failed  # per-period regression isn't hidden behind equal aggregates
    assert "Periods with a regression: 1" in report
    assert "| AI requests | 5 | 5 |" in report
    assert private not in report and "2026" not in report and "10:15" not in report
    assert "billed savings" in report
