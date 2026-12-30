"""How much things are used, from the house ledger: how often, how long, by day, and against the time before. No AI.

The ledger already had every change and what caused it, but could only be read back a line at a time, so "what's the most
used device in this house?" got "I don't track usage counts" from a house with hundreds of thousands of them recorded.
The counting is done here, never by the voice.

A use is something coming on (or opening, or starting to play). Dropping offline and coming back isn't one. Time on is
only counted between changes that were really recorded: where the record has a hole, that stretch is left out and said so.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

SUMMARIES = ["most_used", "totals", "by_day", "compare"]
# what people use; sensors, scripts, scenes and buttons aren't "devices" anyone means by "most used"
USED = ("light", "switch", "fan", "cover", "climate", "humidifier", "media_player", "vacuum", "lock", "water_heater",
        "valve", "lawn_mower", "remote")
COUNTABLE = (*USED, "binary_sensor", "input_boolean", "siren")
DEAD = ("unavailable", "unknown")
RESTING = {"off", "closed", "idle", "standby", "paused", "docked", "locked", "stopped", "returning", "buffering", "none", ""}
ROWS = 200_000
TOP = 8
MAX_DAYS = 90
CAUSES = {"person": "someone in the app or a dashboard", "voice": "voice", "automation": "automations", "script": "scripts",
          "sentient": "Sentient", "device": "the device itself or by hand", "home_assistant": "other integrations"}

SET_FOR = "how long it was switched on, not how long it was heating or cooling: never say it ran or heated that long"


def busy(state: str | None) -> bool:
    return str(state or "").casefold() not in RESTING and state not in DEAD


def tally(rows: Iterable[dict[str, Any]], start: float, end: float, on_now: dict[str, bool]) -> dict[str, dict[str, Any]]:
    """Per entity: times it came on, seconds on, who by, and whether the record has holes. *rows* oldest first."""
    out: dict[str, dict[str, Any]] = {}
    since: dict[str, float | None] = {}  # on since when; None while off
    for row in rows:
        e, ts = row["entity"], row["ts"]
        if e not in out:
            out[e] = {"entity": e, "name": row.get("name") or e, "times": 0, "seconds": 0.0, "by": {}, "holes": 0, "last": None}
            since[e] = start if busy(row["old"]) else None
        item = out[e]
        item["name"] = row.get("name") or item["name"]
        was, now = busy(row["old"]), busy(row["new"])
        began = since[e]
        if began is not None:
            if was or row["old"] in DEAD and now:
                item["seconds"] += ts - began  # on until this change (or it dropped off for a moment and is still on)
            else:
                item["holes"] += 1  # it went off without that being recorded: how long it was on isn't known
        elif was:
            item["holes"] += 1
        if now and not was and row["old"] not in DEAD:
            item["times"] += 1
            item["last"] = ts
            item["by"][row["cause"]] = item["by"].get(row["cause"], 0) + 1
        since[e] = ts if now else None
    for e, began in since.items():
        if began is not None:
            if on_now.get(e, True):
                out[e]["seconds"] += max(0.0, end - began)
            else:
                out[e]["holes"] += 1
    return out


def spell(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h" + (f" {rest} min" if rest and hours < 48 else "")


def _only_set(item: dict[str, Any]) -> bool:
    """A thermostat's state is the mode it's set to: "heat" all week isn't heating all week."""
    return item["entity"].split(".", 1)[0] in ("climate", "water_heater")


def _line(item: dict[str, Any]) -> dict[str, Any]:
    out = {"device": item["name"], "times_on": item["times"], "time_on": spell(item["seconds"])}
    if _only_set(item):
        out["switched_on_for"] = out.pop("time_on")
        out["means"] = SET_FOR
    if item["by"]:
        out["put_on_by"] = {CAUSES.get(k, k): n for k, n in sorted(item["by"].items(), key=lambda kv: -kv[1])}
    if item["holes"]:
        out["note"] = "some of its changes weren't recorded, so it was on for at least this long"
    return out


def _counts_as_device(hass: HomeAssistant, entity_id: str) -> bool:
    """Not a group (its members are counted), a setting, or something hidden."""
    st = hass.states.get(entity_id)
    if st is not None and isinstance(st.attributes.get("entity_id"), (list, tuple)):
        return False
    entry = er.async_get(hass).async_get(entity_id)
    return entry is None or not (entry.entity_category or entry.hidden_by)


async def async_usage(hass: HomeAssistant, ledger: Any, summary: str, entities: list[str] | None, hours: float,
                      allowed: Callable[[str], bool], what: str | None = None, *,
                      bounds: tuple[float, float] | None = None) -> dict[str, Any]:
    """Answer a "how much" question. *entities* None means the whole house."""
    now = dt_util.utcnow().timestamp()
    until = None
    if bounds is not None:
        from math import nextafter

        start, now = max(bounds[0], now - MAX_DAYS * 86400), min(bounds[1], now)
        if now <= start:
            return {"error": "The requested time is outside the retained house ledger."}
        hours = (now - start) / 3600
        until = nextafter(now, float("-inf"))
    else:
        hours = min(max(1.0, hours), MAX_DAYS * 24)
        start = now - hours * 3600
    if entities is not None:
        entities = [e for e in entities if allowed(e) and e.split(".", 1)[0] in COUNTABLE]
        if len(entities) > 1:
            entities = [e for e in entities if _counts_as_device(hass, e)]
            # a room: what's used in it, not each of its sensors (unless sensors are all there is)
            entities = [e for e in entities if e.split(".", 1)[0] in USED] or entities
        if not entities:
            return {"error": f"'{what}' has nothing that goes on and off to count. For a reading such as a temperature or energy, "
                             "use its own history or meter."}
    first = await ledger.async_first()
    if first is None:
        return {"error": "The house ledger hasn't recorded anything yet."}
    earliest = start - hours * 3600 if summary == "compare" else start
    rows = await ledger.async_changes(entities=entities, domains=None if entities else list(USED), since=earliest,
                                      until=until, limit=ROWS)
    cut = rows[-1]["ts"] if len(rows) >= ROWS else None  # the oldest of what could be read
    rows = [r for r in reversed(rows) if entities is not None or (allowed(r["entity"]) and _counts_as_device(hass, r["entity"]))]
    begins = max(first, cut or 0)
    if bounds is not None:
        # Today's state is not evidence of the state at yesterday's end.
        on_now = {r["entity"]: busy(r["new"]) for r in rows}
    else:
        on_now = {r["entity"]: (st is None or st.state in DEAD or busy(st.state))
                  for r in rows for st in (hass.states.get(r["entity"]),)}
    out: dict[str, Any] = {"summary": summary, "period": _period(max(start, begins), now),
                           "counting": "a use is it coming on, opening or starting to play"}
    if bounds is not None:
        out["record_scope"] = "Only recorded changes in the requested period are included. Devices without records may be missing; current states were not used."
        if begins >= now:
            return {"error": "The house ledger has no records that far back.", "period": _period(start, now)}
    if begins > earliest + 3600:
        out["record_starts"] = dt_util.as_local(dt_util.utc_from_timestamp(begins)).strftime("%a %d %b %H:%M")
        out["limits"] = "The record doesn't go back as far as was asked. Say the period it does cover."
    current = tally([r for r in rows if r["ts"] >= start], max(start, begins), now, on_now)
    if entities is not None and bounds is None:  # current-state extrapolation is never used for a named historical window
        for e in entities:
            st = hass.states.get(e)
            if e not in current and st is not None:
                current[e] = {"entity": e, "name": st.name, "times": 0, "seconds": now - max(start, begins) if busy(st.state) else 0.0,
                              "by": {}, "holes": 0, "last": None}
    if summary == "most_used":
        used = [i for i in current.values() if i["times"] or i["seconds"]]
        out["most_often"] = [_line(i) for i in sorted(used, key=lambda i: (-i["times"], -i["seconds"]))[:TOP] if i["times"]]
        out["longest_on"] = [_line(i) for i in sorted(used, key=lambda i: -i["seconds"])
                             if i["seconds"] and not _only_set(i)][:TOP]
        out["devices_used"] = len(used)
        out["say"] = "Give the top one by times used, and mention the longest on if it's a different device."
    elif summary == "by_day":
        out["days"] = _by_day(rows, max(start, begins), now, on_now)
        out["devices"] = [i["name"] for i in list(current.values())[:TOP]]
        if any(_only_set(i) for i in current.values()):
            out["means"] = f"for a thermostat, time_on is {SET_FOR}"
    elif summary == "compare":
        if begins > earliest + 3600:
            out["error"] = "The record doesn't go back far enough to compare with the period before."
            return out
        before = tally([r for r in rows if r["ts"] < start], earliest, start, {})
        out["devices"] = []
        for e, item in sorted(current.items(), key=lambda kv: -max(kv[1]["times"], before.get(kv[0], {}).get("times", 0)))[:TOP]:
            old = before.get(e)
            out["devices"].append({**_line(item), "before": _line(old) if old else {"times_on": 0, "time_on": "0 min"}})
        out["all_devices"] = {"times_on": sum(i["times"] for i in current.values()),
                              "before": sum(i["times"] for i in before.values())}
    else:
        items = sorted(current.values(), key=lambda i: (-i["times"], -i["seconds"]))
        out["devices"] = [{**_line(i), **({"last_on": dt_util.as_local(dt_util.utc_from_timestamp(i["last"])).strftime("%a %d %b %H:%M")}
                                          if i["last"] else {})} for i in items[:TOP]]
        if len(items) > 1:
            out["all_devices"] = {"times_on": sum(i["times"] for i in items), "devices": len(items)}
    return out


def _period(start: float, end: float) -> str:
    a, b = (dt_util.as_local(dt_util.utc_from_timestamp(t)) for t in (start, end))
    return f"{a:%a} {a.day} {a:%b %H:%M} to {b:%a} {b.day} {b:%b %H:%M}"


def _by_day(rows: list[dict[str, Any]], start: float, end: float, on_now: dict[str, bool]) -> list[dict[str, Any]]:
    out = []
    day = dt_util.start_of_local_day(dt_util.as_local(dt_util.utc_from_timestamp(start)))
    on: dict[str, bool] = {}  # what was still on at midnight, for a device with nothing recorded that day
    names = {r["entity"]: r.get("name") or r["entity"] for r in rows}
    for r in rows:
        on.setdefault(r["entity"], busy(r["old"]))
    while day.timestamp() < end:
        after = dt_util.start_of_local_day(day.date() + timedelta(days=1))
        a, b = max(day.timestamp(), start), min(after.timestamp(), end)
        todays = [r for r in rows if a <= r["ts"] < b]
        last = {r["entity"]: busy(r["new"]) for r in todays}
        found = tally(todays, a, b, {**last, **(on_now if b == end else {})})
        for e, still in on.items():
            if still and e not in found:
                found[e] = {"name": names[e], "times": 0, "seconds": b - a, "by": {}, "holes": 0, "last": None}
        on.update(last)
        out.append({"day": f"{day:%a} {day.day} {day:%b}", "times_on": sum(i["times"] for i in found.values()),
                    "time_on": spell(sum(i["seconds"] for i in found.values()))})
        day = after
    return out[-31:]
