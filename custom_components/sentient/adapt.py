"""What people keep putting back: found in the house ledger, by plain rules. No AI.

Someone switching off a light seconds after a motion light or an automation put it on is telling the house something.
Once means nothing. The same thing, at about the same time of day, on three or more days in a fortnight, and more often
than it's left alone, is worth changing. Only a person's own doing counts: a named user, a voice request, or a light
switched off with nothing in Home Assistant behind it, which is someone at its switch or its own app (unless it always
takes the same time, which is the light's own timer). Any other device changing by itself, dropping offline, or being changed back by another automation does not, and a light group that only
reports what its lights did isn't counted on top of them.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

DAYS = 14
WITHIN = 120  # seconds: later is more likely someone finished with it
WINDOW = 120  # minutes: "about the same time of day"
MIN_DAYS = 3
MIN_SHARE = 0.5  # of the times it was done in that window, at least this many were put back
SETTLING = 2  # seconds: a bulb flicking back as it comes on
TIMER_SPREAD = 3  # seconds: put back by itself after the same time every time is a timer, not a person
SAME_ACT = 5  # seconds: one switch-on reported twice
DEAD = ("unavailable", "unknown")
DAY = 1440


def _local(ts: float) -> datetime:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


def _minute(ts: float) -> int:
    when = _local(ts)
    return when.hour * 60 + when.minute


def _night(ts: float) -> str:
    """The day it belongs to: 01:00 goes with the evening before it."""
    return (_local(ts) - timedelta(hours=5)).date().isoformat()


def inside(minute: int, start: int, end: int) -> bool:
    return start <= minute < end if start <= end else minute >= start or minute < end


def acts(rows: Iterable[dict[str, Any]], skip: set[str] = frozenset()) -> list[dict[str, Any]]:
    """Everything the house did (Sentient or an automation), oldest first, each marked with whether a person put it back."""
    out: list[dict[str, Any]] = []
    last: dict[str, dict[str, Any]] = {}
    for row in rows:
        entity = row["entity"]
        if entity in skip:
            continue
        if row["old"] in DEAD or row["new"] in DEAD:
            last.pop(entity, None)
            continue
        act = last.pop(entity, None)
        if act is not None and row["new"] == act["was"] and (took := row["ts"] - act["ts"]) <= WITHIN:
            if row["cause"] in ("person", "voice"):
                act["put_back"] = True
            elif (row["cause"] == "device" and entity.startswith("light.") and act["to"] == "on"
                  and row["new"] == "off" and took > SETTLING):
                act.update(put_back=True, took=took)  # at the light's own switch, as far as anyone can tell
        if row["cause"] in ("sentient", "automation") and row.get("who"):
            who = row["who"].split(" (reported by", 1)[0]  # a slow device's change, matched to who asked for it
            act = {"entity": entity, "name": row.get("name") or entity, "cause": row["cause"], "who": who,
                   "was": row["old"], "to": row["new"], "ts": row["ts"], "put_back": False}
            out.append(act)
            last[entity] = act
    return out


def put_backs(done: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The habits of putting back worth acting on, strongest first."""
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for act in done:
        groups.setdefault((act["entity"], act["cause"], act["who"], act["to"]), []).append(act)
    found = []
    for (entity, cause, who, to), items in groups.items():
        took = [a["took"] for a in items if a.get("took") is not None]
        timer = len(took) >= MIN_DAYS and max(took) - min(took) <= TIMER_SPREAD
        undone = [a for a in items if a["put_back"] and not (timer and a.get("took") is not None)]
        if len({_night(a["ts"]) for a in undone}) < MIN_DAYS:
            continue
        best: tuple[int, int, int] | None = None  # (days, -width, start)
        for first in undone:
            start = _minute(first["ts"])
            near = [a for a in undone if (_minute(a["ts"]) - start) % DAY <= WINDOW]
            width = max((_minute(a["ts"]) - start) % DAY for a in near)
            score = (len({_night(a["ts"]) for a in near}), -width, start)
            if best is None or score > best:
                best = score
        days, width, start = best[0], -best[1], best[2]
        if days < MIN_DAYS:
            continue
        # rounded out to the half hour, with a little room either side
        low, high = (start - 10) // 30 * 30, -(-(start + width + 10) // 30) * 30
        begin, end = low % DAY, high % DAY
        there = [a for a in items if inside(_minute(a["ts"]), begin, end)]
        back = [a for a in there if a in undone]
        if not there or len(back) < MIN_SHARE * len(there):
            continue
        found.append({"entity": entity, "name": items[-1]["name"], "cause": cause, "who": who, "to": to,
                      "days": days, "times": len(back), "done": len(there), "start": begin, "end": end,
                      "unsigned": sum(a.get("took") is not None for a in back)})
    return sorted(found, key=lambda f: (f["days"], f["times"]), reverse=True)


def clock(minute: int) -> str:
    return f"{minute % DAY // 60:02d}:{minute % 60:02d}"


def join(a: tuple[int, int], b: tuple[int, int]) -> tuple[int, int] | None:
    """Two times of day as one, when they meet or overlap (None when they don't)."""
    for (s1, e1), (s2, e2) in ((a, b), (b, a)):
        if (s2 - s1) % DAY <= (e1 - s1) % DAY:  # the second starts during the first
            length = max((e1 - s1) % DAY, (s2 - s1) % DAY + (e2 - s2) % DAY)
            return None if length >= DAY else (s1, (s1 + length) % DAY)
    return None
