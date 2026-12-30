"""Exact-ID short trace metadata, not actions or full trace bodies."""
from datetime import timedelta

from homeassistant.components.trace.const import DATA_TRACE
from homeassistant.util import dt as dt_util

from custom_components.sentient.automation_receipt import sample


class ShortTrace:
    def __init__(self, run_id, start, finish, *, item="porch", state="stopped", execution="finished", error=None):
        self.row = {"run_id": run_id, "domain": "automation", "item_id": item,
                    "timestamp": {"start": start, "finish": finish}, "state": state,
                    "script_execution": execution, "error": error}

    def as_short_dict(self):
        return self.row

    def as_extended_dict(self):
        raise AssertionError("Must not access action or configuration payloads")

    def as_dict(self):
        raise AssertionError("Must not access the full trace")


def test_only_exact_id_terminal_observations_are_counted(hass):
    now = dt_util.utcnow()
    start = now - timedelta(days=7)
    began = now - timedelta(days=1)
    hass.states.async_set("automation.porch", "on", {"id": "porch"})
    hass.data[DATA_TRACE] = {"automation.porch": {
        "done": ShortTrace("done", began, began + timedelta(seconds=1)),
        "bad": ShortTrace("bad", began, began, execution="error", error="synthetic-private-error"),
        "wrong": ShortTrace("wrong", began, began, item="different"),
        "cancelled": ShortTrace("cancelled", began, began, execution="cancelled"),
        "running": ShortTrace("running", began, None, state="running", execution=None),
        "old": ShortTrace("old", start - timedelta(seconds=1), start),
        "late": ShortTrace("late", now, now + timedelta(seconds=1)),
        "crosses": ShortTrace("crosses", began, now + timedelta(seconds=1)),
        "stopped": ShortTrace("stopped", began, began, execution=None),
    }, "automation.other": {"other": ShortTrace("other", began, began, item="other")}}
    result = sample(hass, "porch", start, now)
    assert result["status"] == "observed"
    assert (result["terminal"], result["finished"], result["errors"], result["other"]) == (4, 1, 1, 1)
    assert result["unverified"] == 4
    assert "synthetic-private-error" not in str(result)
    assert "run_id" not in result


def test_missing_ambiguous_and_incomplete_traces_are_not_success(hass):
    now = dt_util.utcnow()
    start = now - timedelta(days=7)
    hass.states.async_set("automation.porch", "on", {"id": "porch"})
    no_trace = sample(hass, "porch", start, now)
    assert no_trace["status"] == "unknown"
    began = now - timedelta(days=1)
    hass.data[DATA_TRACE] = {"automation.porch": {"pending": ShortTrace("pending", began, None, state="running")}}
    assert sample(hass, "porch", start, now)["status"] == "unknown"
    hass.states.async_set("automation.other", "off", {"id": "porch"})
    assert "ambiguous" in sample(hass, "porch", start, now)["reason"]


def test_conditions_blocking_is_a_distinct_observed_outcome(hass):
    now = dt_util.utcnow()
    began = now - timedelta(minutes=10)
    hass.states.async_set("automation.porch", "on", {"id": "porch"})
    hass.data[DATA_TRACE] = {"automation.porch": {
        "blocked": ShortTrace("blocked", began, began, execution="failed_conditions"),
        "finished": ShortTrace("finished", began, began, execution="finished"),
    }}
    result = sample(hass, "porch", now - timedelta(hours=1), now)
    assert result["conditions_blocked"] == 1
    assert result["finished"] == 1 and result["other"] == 0 and result["unverified"] == 0
