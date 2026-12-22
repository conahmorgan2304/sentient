"""How a room warms and cools, learned from its own temperatures (no AI, no Home Assistant).

A room loses heat faster the bigger the difference with outside, and gains it while the heating is on. Three or four
numbers per room, fitted to hourly readings by least squares:

    change in an hour = loss × (outside − room) + gain × (share of the hour the heating was on)
                        + own_gain × (the same for a heater in the room itself) + steady

``steady`` is everything else that is always there (people, sun, the fridge). With little history it can't be told
apart from the loss, and a fit with it then predicts nonsense (tried on two real days, 20 and 21 Dec: worse than
assuming nothing changes). So the simpler form without it is tried too, and whichever forecasts days it has not seen
better is used.

**A room counts as learned only when it beats doing nothing.** The last days are kept out of the fit; the model runs
three hours ahead through them and is compared with "it stays as it is now". If it isn't clearly better, or the
numbers aren't physically possible, the room stays "still learning" and nothing is said from it.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from statistics import mean

AHEAD = 3  # hours the check runs ahead
MIN_HOURS = 96  # four days of usable hours before a room is fitted at all
MIN_HEATED = 6  # hours with the heating on for a good part, before its effect can be told
MIN_CHECKS = 12
BETTER_THAN_NOTHING = 0.9  # the error must be under this share of "it stays as it is"
STEP = 0.25  # hours, when looking ahead
RIDGE = 0.01

Series = dict[int, float]  # whole hours since 1970 -> value


@dataclass
class Room:
    loss: float  # share of the difference with outside lost in an hour
    gain: float  # degrees an hour from the main heating, on all the time
    own_gain: float  # degrees an hour from a heater in the room itself
    steady: float  # degrees an hour from everything else
    hours: int
    error: float  # average miss, three hours ahead, on days it wasn't fitted to
    nothing: float  # the same for "it stays as it is now"
    checks: int

    def change(self, temp: float, outside: float, on: float, own: float = 0.0) -> float:
        """Degrees an hour right now."""
        return self.loss * (outside - temp) + self.gain * on + self.own_gain * own + self.steady

    def dump(self) -> dict[str, float]:
        return {k: round(v, 5) for k, v in asdict(self).items()}


def solve(rows: list[list[float]], values: list[float]) -> list[float] | None:
    """Least squares by the normal equations, very slightly damped so thin history can't blow up."""
    n = len(rows[0]) if rows else 0
    if not n:
        return None
    a = [[sum(r[i] * r[j] for r in rows) + (RIDGE if i == j else 0.0) for j in range(n)]
         + [sum(r[i] * v for r, v in zip(rows, values))] for i in range(n)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda k: abs(a[k][i]))
        if abs(a[pivot][i]) < 1e-9:
            return None
        a[i], a[pivot] = a[pivot], a[i]
        for k in range(n):
            if k != i:
                f = a[k][i] / a[i][i]
                a[k] = [x - f * y for x, y in zip(a[k], a[i])]
    return [a[i][n] / a[i][i] for i in range(n)]


def _between(series: Series, hour: int) -> float:
    """The heating's share across the hour between two hourly averages (half of each)."""
    return (series.get(hour, 0.0) + series.get(hour + 1, 0.0)) / 2


def _usable(temps: Series, outside: Series, on: Series, own: Series | None) -> list[int]:
    return [h for h in sorted(temps) if h + 1 in temps and h in outside and h in on and h + 1 in on
            and (own is None or (h in own and h + 1 in own))]


def _fit(hours: list[int], temps: Series, outside: Series, on: Series, own: Series | None,
         steady: bool) -> tuple[float, float, float, float] | None:
    """(loss, gain, own_gain, steady), or None when they aren't physically possible."""
    names = ["loss", "gain", *(["own"] if own is not None else []), *(["steady"] if steady else [])]

    def row(h: int) -> list[float]:
        values = {"loss": outside[h] - temps[h], "gain": _between(on, h),
                  "own": _between(own, h) if own is not None else 0.0, "steady": 1.0}
        return [values[n] for n in names]

    found = solve([row(h) for h in hours], [temps[h + 1] - temps[h] for h in hours])
    if found is None:
        return None
    out = dict(zip(names, found))
    if own is not None and out["own"] < 0:  # a heater can't cool a room: it was hardly used, so leave it out
        return _fit(hours, temps, outside, on, None, steady)
    if not 0 < out["loss"] < 1 or out["gain"] < 0:
        return None
    return out["loss"], out["gain"], out.get("own", 0.0), out.get("steady", 0.0)


def _check(numbers: tuple[float, float, float, float], starts: list[int], temps: Series, outside: Series, on: Series,
           own: Series | None) -> tuple[float, float, int]:
    """(average miss, the same for 'stays as it is', how many) running AHEAD hours from each start."""
    loss, gain, own_gain, steady = numbers
    known = set(starts)
    misses, nothing = [], []
    for s in starts:
        if not all(h in known for h in range(s, s + AHEAD)):
            continue
        temp = temps[s]
        for h in range(s, s + AHEAD):
            temp += (loss * (outside[h] - temp) + gain * _between(on, h)
                     + own_gain * (_between(own, h) if own is not None else 0.0) + steady)
        misses.append(abs(temp - temps[s + AHEAD]))
        nothing.append(abs(temps[s] - temps[s + AHEAD]))
    return (mean(misses), mean(nothing), len(misses)) if misses else (0.0, 0.0, 0)


def learn(temps: Series, outside: Series, on: Series, own: Series | None = None) -> tuple[Room | None, str]:
    """The room's numbers, or why there aren't any yet."""
    hours = _usable(temps, outside, on, own)
    if len(hours) < MIN_HOURS:
        return None, f"only {len(hours)} usable hours of history so far (it needs {MIN_HOURS})"
    if sum(1 for h in hours if _between(on, h) >= 0.5) < MIN_HEATED:
        return None, "the heating has hardly been on, so its effect can't be told yet"
    if own is not None and sum(1 for h in hours if _between(own, h) >= 0.5) < MIN_HEATED:
        own = None  # the room's own heater was hardly used: learned without it
    first, second = int(len(hours) * 0.6), int(len(hours) * 0.8)
    fits = []
    for steady in (False, True):  # which form: chosen on the middle days
        if (numbers := _fit(hours[:first], temps, outside, on, own, steady)) is None:
            continue
        miss, _, count = _check(numbers, hours[first:second], temps, outside, on, own)
        if count:
            fits.append((miss, steady))
    if not fits:
        return None, "the readings don't fit how a room warms and cools yet"
    steady = min(fits)[1]
    numbers = _fit(hours[:second], temps, outside, on, own, steady)  # and judged on the last days, which it never saw
    if numbers is None:
        return None, "the readings don't fit how a room warms and cools yet"
    miss, nothing, count = _check(numbers, hours[second:], temps, outside, on, own)
    if count < MIN_CHECKS:
        return None, "not enough recent hours to check it against"
    if miss >= nothing * BETTER_THAN_NOTHING:
        return None, f"its forecasts miss by {miss:.1f}° over {AHEAD} hours, no better than assuming no change"
    final = _fit(hours, temps, outside, on, own, steady) or numbers
    return Room(*final, hours=len(hours), error=miss, nothing=nothing, checks=count), "learned"


def hold(room: Room, temp: float, outside: float, own: bool = False) -> float:
    """The share of the time the heating must be on to keep this temperature (0 to 1)."""
    power = room.own_gain if own else room.gain
    if power <= 0:
        return 0.0
    return min(1.0, max(0.0, (room.loss * (temp - outside) - room.steady) / power))


def look_ahead(zone: Room, rooms: dict[str, Room], temps: dict[str, float], zone_temp: float, outside: Callable[[float], float],
               target: Callable[[float], float | None], hours: float) -> dict[str, object]:
    """Run the thermostat's zone and the rooms forward. `target(h)` is what the thermostat is asked for h hours from
    now (None: off). Returns each room's temperature every quarter of an hour and how long the heating was on."""
    zone_track, on_track = [zone_temp], []
    tracks = {name: [temps[name]] for name in rooms if name in temps}
    for step in range(round(hours / STEP)):
        at = step * STEP
        out, want, here = outside(at), target(at), zone_track[-1]
        on = 0.0
        if want is not None:
            idle, full = here + zone.change(here, out, 0) * STEP, here + zone.change(here, out, 1) * STEP
            # just enough to reach the target by the end of the step: none, some or all of it
            on = 1.0 if full <= want else 0.0 if idle >= want else (want - idle) / (full - idle)
        zone_track.append(here + zone.change(here, out, on) * STEP)
        on_track.append(on)
        for name, track in tracks.items():
            track.append(track[-1] + rooms[name].change(track[-1], out, on) * STEP)
    return {"zone": zone_track, "rooms": tracks, "on": on_track, "hours_on": sum(on_track) * STEP}


def first_at(track: list[float], level: float, rising: bool) -> float | None:
    """Hours until the track first gets to a level, or None when it doesn't."""
    for i, temp in enumerate(track):
        if (temp >= level - 0.05) if rising else (temp <= level + 0.05):
            return i * STEP
    return None
