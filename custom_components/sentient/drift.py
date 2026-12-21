"""Devices drifting from their own normal, before they fail. Read from the house ledger; no AI.

House health says what's broken, and the watchdog what has dropped off four times in a week, is draining or is slowing
down. This looks for the change that comes first, judging each device only against its own past weeks:

* **dropping off more than it used to**: twice or more this week and at least three times its usual week. When many
  devices drop in the same minute that's their integration or the network, not each device, so it isn't counted;
* **gone quiet**: a sensor that has changed nearly every day for weeks, still says it's online, and has said nothing new
  for three days. A dead sensor often looks exactly like this;
* **chattering**: a sensor changing many times more often than it used to, as a loose contact or a dying battery does.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from statistics import median
from typing import Any

DAY = 86400
WEEKS = 5  # this week, and the four before it
MIN_WEEKS = 2  # of its past before it has a normal
DROPS_NOW = 2
DROPS_TIMES = 3
DROPS_FLAGGED = 4  # the watchdog says so from here
TOGETHER = 5  # devices in the same minute
QUIET_DAYS = 3
REGULAR = 0.9  # share of its past days it changed on
MIN_DAYS = 14
STILL_LIVELY = 0.5  # of the regular ones: when most have gone quiet the house is empty, not broken
CHATTER_TIMES = 5
CHATTER_A_DAY = 60


def dropping(drops: Iterable[tuple[float, str]], now: float, first: float) -> list[dict[str, Any]]:
    """*drops*: (when, device) each time one went offline."""
    minutes: dict[int, set[str]] = {}
    for ts, device in drops:
        minutes.setdefault(int(ts // 60), set()).add(device)
    seen: dict[str, list[float]] = {}
    for minute, devices in sorted(minutes.items()):
        near = devices | minutes.get(minute - 1, set()) | minutes.get(minute + 1, set())
        if len(near) >= TOGETHER:
            continue
        for device in devices:
            if minute * 60 - (seen.get(device) or [0])[-1] >= 600 or device not in seen:
                seen.setdefault(device, []).append(minute * 60)  # flapping for a few minutes is one drop
    weeks = min(WEEKS - 1, int((now - 7 * DAY - first) // (7 * DAY)))
    if weeks < MIN_WEEKS:
        return []
    out = []
    for device, times in seen.items():
        this = sum(1 for t in times if t >= now - 7 * DAY)
        before = sum(1 for t in times if now - (weeks + 1) * 7 * DAY <= t < now - 7 * DAY) / weeks
        if DROPS_NOW <= this < DROPS_FLAGGED and this >= DROPS_TIMES * before:
            out.append({"device": device, "times": this, "usual": round(before, 1), "weeks": weeks})
    return out


def sensors(days: dict[str, dict[int, int]], today: int, first_day: int,
            fine: Callable[[str], bool]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(gone quiet, chattering). *days*: entity -> {day number: changes}. *fine*: it still says it's online."""
    quiet, chatty = [], []
    regular = 0
    for entity, counts in days.items():
        last = max(counts)
        begins = max(first_day + 1, min(counts))
        past = last - begins + 1
        if past < MIN_DAYS:
            continue
        if sum(1 for d in counts if begins <= d <= last) >= REGULAR * past:
            regular += 1
            if today - last > QUIET_DAYS and fine(entity):
                quiet.append({"entity": entity, "days": today - last})
        now = [counts.get(d, 0) for d in range(today - 2, today)]  # the last two whole days
        old = [counts.get(d, 0) for d in range(begins, today - 7)]
        if len(old) >= MIN_DAYS and min(now) >= CHATTER_A_DAY and min(now) >= CHATTER_TIMES * max(1, median(old)) \
                and min(now) > 1.5 * max(old):
            chatty.append({"entity": entity, "now": round(sum(now) / 2), "usual": round(median(old))})
    if regular and len(quiet) > (1 - STILL_LIVELY) * regular:
        quiet = []
    return quiet, chatty
