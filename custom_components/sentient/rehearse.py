"""Rehearse an automation against the house's own history before anyone is asked to say yes to it. No AI.

"This would have run 9 times in the last fortnight. Seven times someone did the same thing themselves; twice someone
wanted the opposite." The triggers and conditions are worked through against the ledger, and at each moment it would have
run, what people did around then is the verdict:

* already: the device was that way anyway, so nothing would have changed;
* wanted: a person did the same thing within three quarters of an hour after;
* against: a person had just set it the other way, or did so soon after;
* nothing to go on: nobody touched it.

Only what the ledger can answer is rehearsed: times, sunrise and sunset, and things going on, off, open or closed. For
anything else it says it can't, rather than guessing. An unrecorded device is not given today's state or its first
recorded state for earlier days; unknown conditions and outcomes are kept apart from confirmed runs. Nothing is switched.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from math import isfinite
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

DAYS = 28
WANTED_WITHIN = 45 * 60
AGAINST_WITHIN = 30 * 60
ROWS = 100_000
MAX_RUNS = 5000
PAIR_ENTITIES = 32
PAIR_NODES = 2000
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
# A "device" cause may be a hardware event or the device's own automation, not a person.
PEOPLE = ("person", "voice")
_RESULT = {"turn_on": "on", "turn_off": "off", "open_cover": "open", "close_cover": "closed", "set_hvac_mode": None}
_NOTES = {"id", "alias", "enabled", "variables"}


class CannotRehearse(Exception):
    """Something in it the ledger can't answer; the message says what."""


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


def _clock(value: Any) -> time:
    try:
        return time.fromisoformat(str(value))
    except ValueError:
        raise CannotRehearse("its time comes from another device") from None


def _seconds(value: Any) -> float:
    if value in (None, ""):
        return 0.0
    if isinstance(value, dict):
        try:
            return timedelta(**{k: float(v) for k, v in value.items()}).total_seconds()
        except (TypeError, ValueError):
            raise CannotRehearse("one of its waits is a template") from None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value)
    sign = -1 if text.startswith("-") else 1
    try:
        parts = [float(p) for p in text.lstrip("+-").split(":")]
    except ValueError:
        raise CannotRehearse("one of its waits is a template") from None
    parts = [0.0] * (3 - len(parts)) + parts if len(parts) != 2 else [*parts, 0.0]
    return sign * (parts[0] * 3600 + parts[1] * 60 + parts[2])


class History:
    """What was what, and when, for the entities an automation names."""

    def __init__(self, hass: HomeAssistant, rows: Iterable[dict[str, Any]], start: float, end: float) -> None:
        self.hass = hass
        self.start, self.end = start, end
        self.rows: dict[str, list[dict[str, Any]]] = {}
        for row in rows:  # oldest first
            self.rows.setdefault(row["entity"], []).append(row)
        self._at = {e: [r["ts"] for r in rows] for e, rows in self.rows.items()}

    def state(self, entity_id: str, ts: float) -> str | None:
        rows = self.rows.get(entity_id)
        if not rows:
            return None
        i = bisect_right(self._at[entity_id], ts)
        if not i:
            return None  # the first report is not evidence of how long its old state lasted
        value = rows[i - 1]["new"]
        # A broken chain means something changed without a corresponding ledger entry.
        # Don't project the preceding state across that gap.
        if i < len(rows) and rows[i]["old"] != value and rows[i - 1]["ts"] != ts:
            return None
        return value if value not in (None, "unknown", "unavailable") else None

    def near(self, entity_id: str, start: float, end: float) -> Iterable[dict[str, Any]]:
        """Only the rows within this verdict's observation window, not the whole month's ledger."""
        times = self._at.get(entity_id, [])
        return self.rows.get(entity_id, [])[bisect_left(times, start):bisect_right(times, end)]


def _named(value: Any) -> set[str]:
    from .skills import referenced_entities

    return referenced_entities(value)


def _enabled(item: dict[str, Any]) -> bool:
    enabled = item.get("enabled", True)
    if not isinstance(enabled, bool):
        raise CannotRehearse("whether part of it is enabled comes from a template")
    return enabled


def _times(hass: HomeAssistant, trigger: dict[str, Any], history: History) -> list[float]:
    if not isinstance(trigger, dict):
        raise CannotRehearse("one of its triggers isn't supported")
    if not _enabled(trigger):
        return []
    kind = trigger.get("trigger", trigger.get("platform"))
    known = {"time": {"at", "weekday"}, "sun": {"event", "offset"}, "state": {"entity_id", "to", "from", "for"}}
    if kind not in known:
        raise CannotRehearse(f"it starts from {'something' if not kind else 'a ' + str(kind).replace('_', ' ')} the ledger doesn't keep")
    if extra := set(trigger) - known[kind] - _NOTES - {"trigger", "platform"}:
        raise CannotRehearse(f"it uses {', '.join(sorted(extra))}")
    if kind == "state":
        wait = _seconds(trigger.get("for"))
        to, was = ([str(v) for v in _list(trigger.get(k))] for k in ("to", "from"))
        if not to and not was and "to" not in trigger and "from" not in trigger:
            raise CannotRehearse("its trigger also catches attribute changes the ledger doesn't keep")
        out = []
        for entity_id in _list(trigger.get("entity_id")):
            rows = history.rows.get(entity_id, [])
            if not rows:
                raise CannotRehearse("there are no recorded changes for one of its trigger devices")
            for i, row in enumerate(rows):
                due = row["ts"] + wait
                if not history.start <= due < history.end - WANTED_WITHIN:
                    continue
                if (to and row["new"] not in to) or (was and row["old"] not in was):
                    continue
                dead = (None, "unknown", "unavailable")
                # A recovery is a reported state transition, not proof of an ordinary
                # physical action. Only explicitly requested availability changes qualify.
                if ((row["old"] in dead and row["old"] not in was)
                        or (row["new"] in dead and row["new"] not in to)):
                    raise CannotRehearse("a trigger may have been a device going offline or reporting back")
                if wait:
                    if i + 1 >= len(rows):
                        raise CannotRehearse("the end of a trigger's waiting period isn't corroborated by the ledger")
                    following = rows[i + 1]
                    if following["old"] != row["new"]:
                        raise CannotRehearse("part of a trigger's waiting period is missing from the ledger")
                    elapsed = following["ts"] - row["ts"]
                    if elapsed < wait:
                        continue
                    if elapsed == wait:
                        raise CannotRehearse("a trigger changed just as its wait ended")
                out.append(due)
        return out
    out = []
    day = dt_util.as_local(dt_util.utc_from_timestamp(history.start)).date()
    last = dt_util.as_local(dt_util.utc_from_timestamp(history.end)).date()
    while day <= last:
        if kind == "time":
            if not trigger.get("weekday") or WEEKDAYS[day.weekday()] in _list(trigger["weekday"]):
                out += [_moment(day, _clock(at)) for at in _list(trigger.get("at"))]
        elif (at := _sun(hass, trigger.get("event"), day)) is not None:
            out.append(at + _seconds(trigger.get("offset")))
        day += timedelta(days=1)
    return out


def _moment(day: date, at: time) -> float:
    return datetime.combine(day, at, tzinfo=dt_util.get_default_time_zone()).timestamp()


def _sun(hass: HomeAssistant, event: Any, day: date) -> float | None:
    from homeassistant.helpers.sun import get_astral_event_date

    if event not in ("sunrise", "sunset"):
        raise CannotRehearse("it follows the sun in a way I can't work out")
    at = get_astral_event_date(hass, event, day)
    return at.timestamp() if at else None


def _all(values: Iterable[bool | None]) -> bool | None:
    values = list(values)
    return False if False in values else None if None in values else True


def _any(values: Iterable[bool | None]) -> bool | None:
    values = list(values)
    return True if True in values else None if None in values else False


def _passes(hass: HomeAssistant, condition: Any, ts: float, history: History) -> bool | None:
    if not isinstance(condition, dict):
        raise CannotRehearse("one of its conditions is a template")
    if not _enabled(condition):
        return True
    kind = condition.get("condition")
    if kind in ("and", "or", "not"):
        # A disabled condition participates in neither branch, including NOT and OR.
        inner = [_passes(hass, c, ts, history) for c in _list(condition.get("conditions"))
                 if not isinstance(c, dict) or _enabled(c)]
        if not inner:
            return kind != "or"
        if kind == "and":
            return _all(inner)
        verdict = _any(inner)
        return verdict if kind == "or" or verdict is None else not verdict
    known = {"time": {"after", "before", "weekday"}, "state": {"entity_id", "state", "match"},
             "sun": {"after", "before", "after_offset", "before_offset"}}
    if kind not in known or set(condition) - known[kind] - _NOTES - {"condition"}:
        raise CannotRehearse(f"I can't check its {str(kind).replace('_', ' ')} condition in the past")
    local = dt_util.as_local(dt_util.utc_from_timestamp(ts))
    if kind == "state":
        want = [str(v) for v in _list(condition.get("state"))]
        hits = [state in want if (state := history.state(e, ts)) is not None else None
                for e in _list(condition.get("entity_id"))]
        return _any(hits) if condition.get("match") == "any" else _all(hits)
    if kind == "time":
        if condition.get("weekday") and WEEKDAYS[local.weekday()] not in _list(condition["weekday"]):
            return False
        after = _clock(condition["after"]) if condition.get("after") else time(0)
        before = _clock(condition["before"]) if condition.get("before") else None
        now = local.time()
        if before is None:
            return now >= after
        return after <= now < before if after < before else now >= after or now < before
    after, before = condition.get("after"), condition.get("before")
    rise, fall = _sun(hass, "sunrise", local.date()), _sun(hass, "sunset", local.date())
    at = {"sunrise": rise, "sunset": fall}
    if any(v is not None and at.get(v) is None for v in (after, before)):
        raise CannotRehearse("it follows the sun in a way I can't work out")
    late = ts >= at[after] + _seconds(condition.get("after_offset")) if after else True
    early = ts < at[before] + _seconds(condition.get("before_offset")) if before else True
    # Home Assistant reads "after sunset and before sunrise" as the night, either side of midnight
    return (late or early) if after == "sunset" and before == "sunrise" else (late and early)


def _effects(config: dict[str, Any]) -> dict[str, str]:
    """entity -> the state its actions would leave it in."""
    out: dict[str, str] = {}
    for step in _list(config.get("actions", config.get("action"))):
        if isinstance(step, dict) and not _enabled(step):
            continue
        service = step.get("action", step.get("service")) if isinstance(step, dict) else None
        if not isinstance(service, str) or "." not in service:
            raise CannotRehearse("it does more than switch things")
        domain, name = service.split(".", 1)
        target = step.get("target") if isinstance(step.get("target"), dict) else {}
        data = step.get("data") if isinstance(step.get("data"), dict) else {}
        entities = [e for source in (target, data, step) for e in _list(source.get("entity_id"))]
        want = data.get("hvac_mode") if name == "set_hvac_mode" else _RESULT.get(name)
        allowed = ({"light", "switch", "fan", "input_boolean"} if name in ("turn_on", "turn_off")
                   else {"cover"} if name in ("open_cover", "close_cover")
                   else {"climate"} if name == "set_hvac_mode" else set())
        permitted_data = {"entity_id", "hvac_mode"} if name == "set_hvac_mode" else {"entity_id"}
        if (want is None or not entities or set(target) - {"entity_id"} or set(data) - permitted_data
                or any(key in step and not isinstance(step[key], dict) for key in ("data", "target"))
                or set(step) - _NOTES - {"action", "service", "target", "data", "entity_id"}
                or any(not isinstance(e, str) or e.partition(".")[0] not in allowed
                       or domain not in ("homeassistant", e.partition(".")[0]) for e in entities)):
            raise CannotRehearse("it does something with no clear before and after in the ledger")
        if any(e in out and out[e] != want for e in entities):
            raise CannotRehearse("it changes the same device more than one way")
        out.update({e: str(want) for e in entities})
    if not out:
        raise CannotRehearse("it doesn't switch anything")
    return out


def _verdict(entity_id: str, want: str, ts: float, history: History) -> str:
    state = history.state(entity_id, ts)
    if state is None:
        return "unclear"
    if state == want:
        return "already"
    for row in history.near(entity_id, ts - AGAINST_WITHIN, ts + WANTED_WITHIN):
        if row["old"] in ("unavailable", "unknown", None) or row["new"] in ("unavailable", "unknown", None):
            return "unclear"
        if row["cause"] not in PEOPLE:
            continue
        if ts - AGAINST_WITHIN <= row["ts"] <= ts and row["new"] != want:
            return "against"  # someone had only just set it the other way
        if ts < row["ts"] <= ts + WANTED_WITHIN:
            return "wanted" if row["new"] == want else "against"
    return "unclear"


def run(hass: HomeAssistant, config: dict[str, Any], history: History, *, paired=False) -> dict[str, int]:
    effects = _effects(config)
    for entity_id in effects:
        state = hass.states.get(entity_id)
        if state is not None and isinstance(state.attributes.get("entity_id"), (list, tuple)):
            raise CannotRehearse("one of its targets is a group, whose members may have been different")
    moments = sorted({t for trigger in _list(config.get("triggers", config.get("trigger")))
                      for t in _times(hass, trigger, history) if history.start <= t < history.end - WANTED_WITHIN})
    if len(moments) > MAX_RUNS:
        raise CannotRehearse("it would run too often to go through")
    counts = {"runs": 0, "already": 0, "wanted": 0, "against": 0, "unclear": 0, "unknown_conditions": 0}
    if paired:
        counts.update(trigger_moments=len(moments), blocked_conditions=0)
    for ts in moments:
        passes = _all(_passes(hass, c, ts, history) for c in _list(config.get("conditions", config.get("condition"))))
        if passes is None:
            counts["unknown_conditions"] += 1
            continue
        if not passes:
            if paired:
                counts["blocked_conditions"] += 1
            continue
        counts["runs"] += 1
        verdicts = {_verdict(e, want, ts, history) for e, want in effects.items()}
        counts[next(v for v in ("against", "unclear", "wanted", "already") if v in verdicts)] += 1
    return counts


def _times_word(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def words(counts: dict[str, int], days: int) -> str:
    unknown = counts.get("unknown_conditions", 0)
    if not counts["runs"] and not unknown:
        return f"in the last {days} days no runs were found in the recorded history"
    parts = [f"in the last {days} days it would have run {_times_word(counts['runs'])}"
             if counts["runs"] else f"in the last {days} days there were no confirmed runs"]
    if unknown and counts["runs"]:
        parts[0] += " where its conditions could be checked"
    if counts["wanted"]:
        parts.append(f"{_times_word(counts['wanted'])} someone did it themselves soon after")
    if counts["already"]:
        parts.append(f"{_times_word(counts['already'])} it was already done")
    if counts["against"]:
        parts.append(f"{_times_word(counts['against'])} someone wanted the opposite")
    elif counts["runs"] and not counts["unclear"] and not unknown:
        parts.append("it never went against what anyone did")
    if counts["unclear"]:
        parts.append(f"{_times_word(counts['unclear'])} there wasn't enough evidence to tell what anyone wanted")
    if unknown:
        parts.append(f"{_times_word(unknown)} the conditions couldn't be checked")
    return "; ".join(parts)


async def async_rehearse(hass: HomeAssistant, ledger: Any, config: dict[str, Any], days: int = DAYS) -> dict[str, Any]:
    """{"ok": True, counts…, "days", "says"} or {"ok": False, "why"}."""
    if ledger is None or not ledger.enabled:
        return {"ok": False, "why": "the house ledger is switched off"}
    end = dt_util.utcnow().timestamp()
    try:
        first = await ledger.async_first()
        if first is None or end - first < 3 * 86400:
            return {"ok": False, "why": "there isn't enough recorded yet"}
        start = max(first, end - days * 86400)
        entities = sorted(_named(config))
        rows = await ledger.async_changes(entities=entities, since=start, until=end, limit=ROWS) if entities else []
        if len(rows) >= ROWS:
            raise CannotRehearse("its devices change too often to go through")
        # Sometimes the last change was before the chosen window. Use that recorded
        # transition as the baseline, not a live value or an invented first state.
        baseline = await ledger.async_preceding(entities, start) if entities else []
    except CannotRehearse as err:
        return {"ok": False, "why": str(err)}
    except Exception:  # the voice should still be able to explain why its preview is unavailable
        return {"ok": False, "why": "the recorded history couldn't be read"}
    try:
        counts = run(hass, config, History(hass, [*baseline, *reversed(rows)], start, end))
    except CannotRehearse as err:
        return {"ok": False, "why": str(err)}
    covered = max(1, round((end - start) / 86400))
    return {"ok": True, **counts, "days": covered, "says": words(counts, covered)}


def _pair_supported(config: dict[str, Any]) -> bool:
    """Reject unsupported shapes even if no trigger moment reaches them.

    This narrow comparison supports only the existing deterministic rehearsal
    primitives. Never traverse an unbounded or templated configuration.
    """
    stack = [config]
    nodes = 0
    while stack:
        value = stack.pop()
        nodes += 1
        if nodes + len(stack) > PAIR_NODES:
            return False
        if isinstance(value, dict):
            if len(value) > PAIR_NODES - nodes - len(stack):
                return False
            if set(value) & {"device_id", "area_id", "label_id", "floor_id", "use_blueprint"}:
                return False
            stack.extend(value.values())
        elif isinstance(value, list):
            if len(value) > PAIR_NODES - nodes - len(stack):
                return False
            stack.extend(value)
        elif isinstance(value, str) and any(mark in value for mark in ("{{", "{%", "{#")):
            return False
    try:
        _effects(config)
        triggers = _list(config.get("triggers", config.get("trigger")))
        if not triggers:
            return False
        for trigger in triggers:
            if not isinstance(trigger, dict):
                return False
            kind = trigger.get("trigger", trigger.get("platform"))
            if kind not in ("state", "time", "sun"):
                return False
            if kind == "state":
                if (not trigger.get("entity_id") or not ({"to", "from"} & trigger.keys())
                        or not 0 <= _seconds(trigger.get("for")) < float("inf")):
                    return False
            elif kind == "time":
                times = _list(trigger.get("at"))
                if not times:
                    return False
                for at in times:
                    _clock(at)
            elif trigger.get("event") not in ("sunrise", "sunset") or not isfinite(_seconds(trigger.get("offset"))):
                return False
        conditions = list(_list(config.get("conditions", config.get("condition"))))
        while conditions:
            condition = conditions.pop()
            if not isinstance(condition, dict):
                return False
            kind = condition.get("condition")
            known = {"and": {"conditions"}, "or": {"conditions"}, "not": {"conditions"},
                     "state": {"entity_id", "state", "match"}, "time": {"after", "before", "weekday"},
                     "sun": {"after", "before", "after_offset", "before_offset"}}
            if kind not in known or set(condition) - known[kind] - _NOTES - {"condition"}:
                return False
            if kind in ("and", "or", "not"):
                conditions = conditions + _list(condition.get("conditions"))
            elif kind == "state":
                if (not condition.get("entity_id") or not _list(condition.get("state"))
                        or condition.get("match", "all") not in ("all", "any")):
                    return False
            elif kind == "time":
                if not any(condition.get(key) for key in ("after", "before", "weekday")):
                    return False
                for key in ("after", "before"):
                    if condition.get(key):
                        _clock(condition[key])
            elif (not any(condition.get(key) for key in ("after", "before"))
                  or any(condition.get(key) not in (None, "sunrise", "sunset") for key in ("after", "before"))
                  or not all(isfinite(_seconds(condition.get(key))) for key in ("after_offset", "before_offset"))):
                return False
    except (CannotRehearse, TypeError, ValueError, KeyError):
        return False
    return True


async def async_paired_rehearse(hass: HomeAssistant, ledger: Any, original: dict, proposed: dict, permit) -> dict:
    """Apply two hypothetical configurations to exactly the same retained records.

    The permission callback is checked before and after reading the union. It
    denies hidden or private entities; an unsupported side never permits a
    standalone comparison against a different sample.
    """
    def unavailable(reason):
        return {"status": "unverified", "reason": reason}
    if ledger is None or not ledger.enabled:
        return unavailable("The house ledger is switched off.")
    try:
        if not _pair_supported(original) or not _pair_supported(proposed):
            return unavailable("One configuration uses unsupported rehearsal rules.")
        entities = sorted(_named(original) | _named(proposed))
        if not entities or len(entities) > PAIR_ENTITIES:
            return unavailable("The shared entity set is empty or too large to compare.")
        if not await permit(entities):
            return unavailable("The shared records are not accessible for this request.")
        end = dt_util.utcnow().timestamp()
        first = await ledger.async_first()
        if first is None or end - first < 3 * 86400:
            return unavailable("There is not enough recorded history yet.")
        start = max(first, end - DAYS * 86400)
        if not ledger.enabled or not await permit(entities):
            return unavailable("The shared records are not accessible for this request.")
        rows = await ledger.async_changes(entities=entities, since=start, until=end, limit=ROWS)
        if len(rows) >= ROWS:
            return unavailable("The shared record sample is too large to compare safely.")
        if not ledger.enabled or not await permit(entities):
            return unavailable("The shared records are not accessible for this request.")
        baseline = await ledger.async_preceding(entities, start)
        if not ledger.enabled or not await permit(entities):
            return unavailable("The shared records are not accessible for this request.")
        history = History(hass, [*baseline, *reversed(rows)], start, end)
        before = run(hass, original, history, paired=True)
        after = run(hass, proposed, history, paired=True)
    except Exception:  # noqa: BLE001 - raw configuration/history exceptions must not be disclosed
        return unavailable("One configuration or its shared recorded evidence could not be rehearsed safely.")
    if not ledger.enabled:
        return unavailable("The house ledger is switched off.")
    return {"status": "observed_hypotheticals", "from": dt_util.utc_from_timestamp(start).isoformat(),
            "through": dt_util.utc_from_timestamp(end).isoformat(),
            "trigger_cutoff_exclusive": dt_util.utc_from_timestamp(end - WANTED_WITHIN).isoformat(),
            "original": before, "proposed": after,
            "limits": ("Both configurations were rehearsed against the same retained state changes, not actual historical revisions. "
                       "Only supported trigger moments with settled conditions count as hypothetical runs; the final 45 minutes "
                       "are excluded to allow outcome observations. Missing records may hide other runs. "
                       "No automation was run, no device outcome is proved and no improvement is certified.")}
