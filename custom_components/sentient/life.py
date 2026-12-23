"""Life at home: a small record of each day, kept for years, and the questions it answers.

Home Assistant keeps states for about ten days and the house ledger for ninety. "When did we last have the heating on
all night?" and "what was different the week the bill jumped?" need longer than that. So for each device and each day
this keeps one line: how long it was on, how long during the night, how many times it came on, and how much of the day
was really recorded. It is worked out from the ledger, and for thermostats from their history (asking for heat, not just
set to heat). Readings and energy aren't copied: Home Assistant's own long-term statistics already keep them.

A day is only kept once its night is over; the days since are worked out when somebody asks. Stretches nobody recorded
count as not known, never as off. No AI, and nothing in the house is changed.

Switch: Settings -> Mind -> Remember life at home for years (off by default). Switched off, nothing more is kept or read;
the days kept so far stay. "Forget the last N hours" drops the days it touches, and clearing the ledger clears it all.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
import asyncio
import logging
import sqlite3
from statistics import mean, median
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .history_stats import DEAD, USED, _counts_as_device, busy, spell
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

CONF_LIFE = "life_memory"
KEEP_DAYS = 5 * 366
OPENINGS = ("door", "window", "garage_door", "opening")
PAUSE = 2 * 3600  # heating that pauses for less than this during the night was still left on
BACK = 120  # days before today that are looked at for something not kept yet
CHUNK = 7  # days read from the ledger at a time, so the database is never held for long
ALL = 0.95  # on for this share of what was recorded: "all night"
SEEN = 0.9  # and this share of the night has to have been recorded
FULL_DAY = 20 * 3600  # a day with less than this recorded isn't compared
BASELINE = 4  # a period is compared with up to this many the same length before it
MOST_BASELINE_DAYS = 56
WEEKS = 52
TOP = 6
HEATING_WORDS = {"heating", "the heating", "central heating", "main heating", "boiler"}


class Day(NamedTuple):
    day: str
    start: float
    end: float
    night: float  # the night that begins on this day
    morning: float


class Row(NamedTuple):
    """One device on one day. Seconds, except *times*."""

    day: str
    entity: str
    name: str
    on: float
    known: float
    night: float
    night_known: float
    times: int


def night_hours(options: dict[str, Any]) -> tuple[int, int]:
    """Minutes after midnight that the night begins and ends: the quiet hours, else 22:00 to 07:00."""
    from .goal_plans import minutes

    begins, ends = minutes(options.get("quiet_start")), minutes(options.get("quiet_end"))
    return (22 * 60, 7 * 60) if begins is None or ends is None or begins == ends else (begins, ends)


def day_of(day: date, night: tuple[int, int]) -> Day:
    """A local day and the night that follows it (a night that begins after midnight still belongs to the evening)."""
    begins, ends = night
    first = day + timedelta(days=1) if begins < 12 * 60 else day
    last = first if ends > begins else first + timedelta(days=1)

    def at(d: date, minute: int) -> float:
        # by the clock, so a night the clocks change in still ends at the right time
        return dt_util.start_of_local_day(d).replace(hour=minute // 60, minute=minute % 60).timestamp()

    return Day(day.isoformat(), at(day, 0), at(day + timedelta(days=1), 0), at(first, begins), at(last, ends))


Change = tuple[float, bool | None, bool | None]  # when, what it was, what it became (None: not known)


def stretches(changes: Iterable[Change], start: float, end: float, before: bool | None) -> list[tuple[float, float, bool]]:
    """The stretches between *start* and *end* that are really known, and whether it was on. *before* is what it was at
    the start. Where what it was doesn't match what it had last become, something wasn't recorded: that is left out."""
    out: list[tuple[float, float, bool]] = []
    since, state = start, before
    for when, old, new in changes:
        if state is not None and old == state and when > since:
            out.append((since, when, state))
        since, state = max(when, start), new
    if state is not None and end > since:
        out.append((since, end, state))
    return out


def joined(known: list[tuple[float, float, bool]], gap: float) -> list[tuple[float, float, bool]]:
    """The same stretches, with short breaks counted as on: heating that is left on still pauses once it's warm."""
    return [(a, b, on or (0 < n < len(known) - 1 and b - a <= gap and known[n - 1][2] and known[n + 1][2]
                          and known[n - 1][1] == a and known[n + 1][0] == b)) for n, (a, b, on) in enumerate(known)]


def merged(known: list[tuple[float, float, bool]]) -> list[tuple[float, float, bool]]:
    """Neighbouring stretches in the same state as one (a thermostat reports often without changing its mind)."""
    out: list[tuple[float, float, bool]] = []
    for a, b, on in known:
        if out and out[-1][1] == a and out[-1][2] == on:
            out[-1] = (out[-1][0], b, on)
        else:
            out.append((a, b, on))
    return out


def add_up(entity: str, name: str, changes: list[Change], known: list[tuple[float, float, bool]], days: Iterable[Day]) -> list[Row]:
    """One row for each day anything was known about."""
    known = merged(known)
    nights = joined(known, PAUSE) if entity.startswith("climate.") else known

    def within(a: float, b: float, spans: list[tuple[float, float, bool]]) -> tuple[float, float]:
        on = seen = 0.0
        for start, end, state in spans:
            if (part := min(end, b) - max(start, a)) > 0:
                seen += part
                on += part if state else 0.0
        return on, seen

    rows = []
    for d in days:
        on, seen = within(d.start, d.end, known)
        night, night_seen = within(d.night, d.morning, nights)
        if seen or night_seen:
            times = sum(1 for when, old, new in changes if new and old is False and d.start <= when < d.end)
            rows.append(Row(d.day, entity, name, round(on), round(seen), round(night), round(night_seen), times))
    return rows


# ----- the database (all called on its own thread) ---------------------------------------------------------------
def finished(conn: sqlite3.Connection) -> set[str]:
    """The days that are done with: kept, or forgotten. Those are never worked out again."""
    return {r[0] for r in conn.execute("SELECT day FROM life_days WHERE entity = ''")}


def finish(conn: sqlite3.Connection, days: Iterable[str]) -> None:
    conn.executemany("INSERT OR IGNORE INTO life_days (day, entity) VALUES (?, '')", [(d,) for d in days])


def forget(conn: sqlite3.Connection, start: float, end: float) -> int:
    """Drop every day the period touches, its night included, and never work it out again from what is left."""
    begins, ends = (dt_util.as_local(dt_util.utc_from_timestamp(t)) for t in (max(start, end - KEEP_DAYS * 86400), end))
    first, last = begins.date(), ends.date()
    if begins.hour < 12:
        first -= timedelta(days=1)  # it may still have been the night of the day before
    gone = conn.execute("DELETE FROM life_days WHERE entity != '' AND day >= ? AND day <= ?", (first.isoformat(), last.isoformat())).rowcount
    finish(conn, [(last - timedelta(days=n)).isoformat() for n in range((last - first).days + 1)])
    return gone


def keep(conn: sqlite3.Connection, days: Iterable[Day], rows: Iterable[Row], oldest: str) -> None:
    conn.executemany("INSERT OR IGNORE INTO life_days (day, entity, name, on_s, known_s, night_s, night_known_s, times) "
                     "VALUES (?,?,?,?,?,?,?,?)", rows)
    finish(conn, [d.day for d in days])
    conn.execute("DELETE FROM life_days WHERE day < ?", (oldest,))


def read(conn: sqlite3.Connection, entities: Iterable[str] | None = None, since: str = "", until: str = "9999") -> list[Row]:
    wanted = None if entities is None else list(entities)
    where = "" if wanted is None else f" AND entity IN ({','.join('?' * len(wanted))})"
    return [Row(*r) for r in conn.execute(
        "SELECT day, entity, name, on_s, known_s, night_s, night_known_s, times FROM life_days "
        f"WHERE entity != '' AND day >= ? AND day <= ?{where} ORDER BY day", (since, until, *(wanted or [])))]


def from_ledger(conn: sqlite3.Connection, days: list[Day], until: float) -> dict[str, tuple[str, list[Change], list]]:
    """entity -> its name, its changes and the stretches known, over *days* (oldest first)."""
    def known(state: str | None, domain: str) -> bool | None:
        if state in DEAD or state is None:
            return None
        return state == "home" if domain == "person" else busy(state)

    first = conn.execute("SELECT MIN(ts) FROM ledger").fetchone()[0]
    if first is None or not days:
        return {}
    start, end = max(days[0].start, first), min(max(days[-1].end, days[-1].morning), until)
    if end <= start:
        return {}
    domains = [d for d in (*USED, "person", "binary_sensor") if d != "climate"]
    marks = ",".join("?" * len(domains))
    names: dict[str, str] = {}
    before: dict[str, bool | None] = {}
    # what each was at the start: what it had last become. SQLite gives the other columns from the row MAX() picked.
    for entity, name, domain, new, _ts in conn.execute(
            f"SELECT entity, name, domain, new, MAX(ts) FROM ledger WHERE ts < ? AND domain IN ({marks}) GROUP BY entity", (start, *domains)):
        names[entity], before[entity] = name or entity, known(new, domain)
    changes: dict[str, list[Change]] = {e: [] for e in names}
    for ts, entity, name, domain, old, new in conn.execute(
            f"SELECT ts, entity, name, domain, old, new FROM ledger WHERE ts >= ? AND ts < ? AND domain IN ({marks}) ORDER BY ts, id",
            (start, end, *domains)):
        names[entity] = name or entity
        if entity not in changes:
            changes[entity], before[entity] = [], known(old, domain)  # nothing earlier was recorded: it had been like this
        changes[entity].append((ts, known(old, domain), known(new, domain)))
    return {e: (names[e], changes[e], stretches(changes[e], start, end, before[e])) for e in names}


def together(rows: list[Row]) -> list[Row]:
    """Several thermostats that are together "the heating": for each day the one that was on longest."""
    best: dict[str, Row] = {}
    for r in rows:
        if r.day not in best or (r.night, r.on) > (best[r.day].night, best[r.day].on):
            best[r.day] = r
    return [best[d] for d in sorted(best)]


def nice(day: str | date) -> str:
    d = date.fromisoformat(day) if isinstance(day, str) else day
    return f"{d:%A} {d.day} {d:%B}" + (f" {d.year}" if d.year != dt_util.now().year else "")


def _coverage(out: dict[str, Any], recorded: set[str], through: date, partial: int, matched: bool) -> None:
    """Count calendar gaps separately from dates with insufficient readings."""
    if partial:
        out["days_not_fully_recorded"] = partial
    dates = [date.fromisoformat(day) for day in recorded]
    expected = (through - min(dates)).days + 1
    missing = expected - sum(day <= through for day in dates)
    if missing > 0:
        out["days_missing"] = missing
    if partial or missing > 0 or expected <= 0:
        out["say"] = ("Give the last confirmed date only. Gaps in the history mean there may be other occasions." if matched
                      else "I can't tell. No match was recorded, but there are gaps in the history.")
    elif not matched:
        out["say"] = "Not since the record starts. Say when it starts; before that isn't known."


class Life:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._unsubs: list[Callable[[], None]] = []
        self._stopped = False
        self._job: asyncio.Task[Any] | None = None
        self._keeping = False

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_LIFE))

    async def async_start(self) -> None:
        from homeassistant.helpers.start import async_at_started

        self._stopped = False
        self._unsubs.append(async_track_time_change(self.hass, self._nightly, hour=4, minute=40, second=0))
        self._unsubs.append(async_at_started(self.hass, self._nightly))  # catches up after a night switched off

    @callback
    def async_stop(self) -> None:
        if self._job is not None:
            self._job.cancel()
            self._job = None
        self._stopped = True
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _nightly(self, _now: Any) -> None:
        if self.enabled and not self._stopped and not self._keeping:
            self._job = self.hass.async_create_background_task(self.async_keep(), "sentient_life_at_home")

    def _brain(self) -> Any:
        rt = self._rt()
        brain = getattr(rt, "brain", None) if rt is not None else None
        return brain if brain is not None and brain.started else None

    # ----- keeping ------------------------------------------------------------------------------------------
    async def async_keep(self) -> int:
        """Keep every day that is over and not kept yet. Returns how many."""
        brain = self._brain()
        if brain is None or self._keeping or self._stopped or not self.enabled:
            return 0
        self._keeping = True
        kept = 0
        try:
            now = dt_util.utcnow().timestamp()
            days = [d for d in await self._days_owed(brain) if d.morning <= now]
            oldest = (dt_util.now().date() - timedelta(days=KEEP_DAYS)).isoformat()
            for at in range(0, len(days), CHUNK):
                if self._stopped or not self.enabled:
                    break
                part = days[at:at + CHUNK]
                rows = await self._work_out(brain, part)
                # a day forgotten while it was being worked out isn't kept
                part = [d for d in part if not any(a <= d.morning and b >= d.start for a, b, _ in brain.db.forgotten)]
                good = {d.day for d in part}
                await brain.db.call(lambda c, p=part, r=rows, g=good: keep(c, p, [x for x in r if x.day in g], oldest))
                kept += len(part)
        except Exception:  # noqa: BLE001 - tried again the next night; the ledger still has it
            _LOGGER.warning("Sentient couldn't keep the record of life at home", exc_info=True)
        finally:
            self._keeping = False
        return kept

    async def _days_owed(self, brain: Any) -> list[Day]:
        """The days not kept yet, today included, oldest first."""
        if brain.ledger is not None:
            await brain.ledger.async_flush()
        done, first = await brain.db.call(lambda c: (finished(c), brain.db.first_change(c)))
        today = dt_util.now().date()
        recorded = dt_util.as_local(dt_util.utc_from_timestamp(first)).date() if first else today
        # thermostats come from Home Assistant's own history, which can be older than a new ledger
        begin = max(min(recorded, today - timedelta(days=30)), today - timedelta(days=BACK))
        night = night_hours(self.options)
        return [day_of(begin + timedelta(days=n), night) for n in range((today - begin).days + 1)
                if (begin + timedelta(days=n)).isoformat() not in done]

    async def _work_out(self, brain: Any, days: list[Day]) -> list[Row]:
        if not days:
            return []
        now = dt_util.utcnow().timestamp()
        found = await brain.db.call(lambda c: from_ledger(c, days, now))
        found = {e: v for e, v in found.items() if self._wanted(e)}
        found.update(await self._thermostats(days, now))
        return await self.hass.async_add_executor_job(
            lambda: [r for e, (name, changes, known) in found.items() for r in add_up(e, name, changes, known, days)])

    def _wanted(self, entity: str) -> bool:
        if entity.startswith("binary_sensor."):
            st = self.hass.states.get(entity)
            if st is None or st.attributes.get("device_class") not in OPENINGS:
                return False
        return _counts_as_device(self.hass, entity)

    async def _thermostats(self, days: list[Day], now: float) -> dict[str, tuple[str, list[Change], list]]:
        """When each thermostat was asking for heat, from Home Assistant's history while it still has it."""
        names = {s.entity_id: s.name for s in self.hass.states.async_all("climate")}
        if not names or "recorder" not in self.hass.config.components:
            return {}
        from homeassistant.components.recorder import get_instance, history

        from .house_model import calling

        start, end = days[0].start, min(max(days[-1].end, days[-1].morning), now)
        if end <= start:
            return {}
        states: dict[str, list[State]] = await get_instance(self.hass).async_add_executor_job(
            lambda: history.get_significant_states(
                self.hass, dt_util.utc_from_timestamp(start), dt_util.utc_from_timestamp(end), list(names),
                significant_changes_only=False, minimal_response=False))
        out = {}
        for entity, seen in states.items():
            changes: list[Change] = []
            was: bool | None = None
            for st in seen:
                asks = calling(st)
                changes.append((max(st.last_updated.timestamp(), start), was, asks))
                was = asks
            if any(new is not None for _, _, new in changes):
                out[entity] = (names[entity], changes, stretches(changes, start, end, None))
        return out

    async def _rows(self, entities: list[str] | None, since: str = "", until: str = "9999") -> list[Row]:
        """Kept days, and the ones since worked out now."""
        brain = self._brain()
        if brain is None:
            return []
        rows = await brain.db.call(lambda c: read(c, entities, since, until))
        owed = [d for d in await self._days_owed(brain) if since <= d.day <= until]
        fresh: list[Row] = []
        for at in range(0, len(owed), CHUNK):
            fresh += await self._work_out(brain, owed[at:at + CHUNK])
        return rows + [r for r in fresh if entities is None or r.entity in entities]

    # ----- what was asked about -----------------------------------------------------------------------------
    def find(self, what: str | None, readable: Callable[[str], bool], on_off: bool = True) -> tuple[list[str], str] | str:
        """The entities meant and what to call them, or why not."""
        from .watches import resolve_entity

        said = str(what or "").strip()
        if not said:
            return "Say which device or reading."
        if said.casefold() in HEATING_WORDS and (model := getattr(self._rt(), "house_model", None)) is not None:
            main = model.main_heating()
            if main and all(readable(e) for e in main):
                return main, "the heating"
            return "The heating isn't shared with voice assistants." if main else "No main heating is chosen in Settings."
        entity = resolve_entity(self.hass, said)
        if on_off and entity is not None and entity.split(".", 1)[0] not in (*USED, "person", "binary_sensor"):
            # "the dryer" is the thing that goes on and off, not its power reading
            entity = next((e for d in USED if (e := resolve_entity(self.hass, said, d))), entity)
        if entity is None or not readable(entity):
            return f"No device called '{said}' that voice assistants may use."
        return [entity], self.hass.states.get(entity).name

    async def _daily(self, stats: Iterable[str], start: date, end: date) -> dict[str, dict[str, dict[str, float]]]:
        """statistic -> day -> its min, mean, max and change, from Home Assistant's long-term statistics."""
        ids = set(stats)
        if not ids or "recorder" not in self.hass.config.components:
            return {}
        from homeassistant.components.recorder import get_instance
        from homeassistant.components.recorder.statistics import statistics_during_period

        found = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period, self.hass, dt_util.as_utc(dt_util.start_of_local_day(start)),
            dt_util.as_utc(dt_util.start_of_local_day(end + timedelta(days=1))), ids, "day", {"energy": "kWh"},
            {"min", "mean", "max", "change"})
        out: dict[str, dict[str, dict[str, float]]] = {}
        for stat, rows in found.items():
            for r in rows:
                values = {k: v for k in ("min", "mean", "max", "change") if (v := finite_float(r.get(k))) is not None}
                if values.get("change", 0) < 0:
                    values.pop("change")  # the meter was reset or replaced: not something that was used
                day = dt_util.as_local(dt_util.utc_from_timestamp(r["start"])).date()
                if values and start <= day <= end:  # by the day, Home Assistant adds the one after the end too
                    out.setdefault(stat, {})[day.isoformat()] = values
        return out

    # ----- "when did we last…?" -----------------------------------------------------------------------------
    async def async_last_time(self, what: str | None, readable: Callable[[str], bool], how: str = "on", hours: float | None = None,
                              above: float | None = None, below: float | None = None) -> dict[str, Any]:
        found = self.find(what, readable, on_off=above is None and below is None)
        if isinstance(found, str):
            return {"error": found}
        entities, name = found
        today = dt_util.now().date()
        if above is not None or below is not None:
            return await self._last_reading(entities[0], name, above, below, today)
        rows = await self._rows(entities)
        rows = together(rows) if len(entities) > 1 else rows
        if not rows:
            return {"error": f"Nothing is recorded about {name} going on and off."}

        def matches(r: Row) -> bool | None:
            """None: too little of it was recorded to say."""
            if how == "all_night":
                d = day_of(date.fromisoformat(r.day), night)
                ok = r.night >= r.night_known * ALL and r.night > 0
                return None if r.night_known < (d.morning - d.night) * SEEN else ok
            if how == "all_day":
                d = day_of(date.fromisoformat(r.day), night)
                ok = r.on >= r.known * ALL and r.on > 0
                return None if r.known < (d.end - d.start) * SEEN else ok
            if hours is not None:
                return True if r.on >= hours * 3600 else (None if r.known < FULL_DAY else False)
            return True if r.on or r.times else (None if r.known < FULL_DAY else False)

        night = night_hours(self.options)
        now = dt_util.utcnow().timestamp()
        judged = [(r, matches(r)) for r in rows if how != "all_night" or day_of(date.fromisoformat(r.day), night).morning <= now]
        yes = [r for r, ok in judged if ok]
        out: dict[str, Any] = {"device": name, "asked": how if hours is None else f"on for at least {hours:g} hours in a day",
                               "record_starts": nice(rows[0].day), "days_recorded": len({r.day for r in rows})}
        if how == "all_night":
            if entities[0].startswith("climate."):
                out["counting"] = "asking for heat, with pauses of under two hours counted as still on"
            out["night_means"] = f"{night[0] // 60:02d}:{night[0] % 60:02d} to {night[1] // 60:02d}:{night[1] % 60:02d}"
        # Only completed days (including their night) can be expected yet.
        through = today - timedelta(days=1)
        if day_of(through, night).morning > now:
            through -= timedelta(days=1)
        _coverage(out, {r.day for r in rows}, through, sum(ok is None for _, ok in judged), bool(yes))
        if not yes:
            return {**out, "last": None}
        last = yes[-1]
        out["last"] = f"the night of {nice(last.day)}" if how == "all_night" else nice(last.day)
        out["days_ago"] = (today - date.fromisoformat(last.day)).days
        out["on_for"] = spell(last.night if how == "all_night" else last.on)
        out["times_since_the_record_starts"] = len(yes)
        if len(yes) > 1:
            out["before_that"] = [nice(r.day) for r in reversed(yes[-4:-1])]
        return out

    async def _last_reading(self, entity: str, name: str, above: float | None, below: float | None, today: date) -> dict[str, Any]:
        days = (await self._daily([entity], today - timedelta(days=KEEP_DAYS), today)).get(entity)
        if not days:
            return {"error": f"Home Assistant keeps no long-term statistics for {name}."}
        st = self.hass.states.get(entity)
        total = all("mean" not in v for v in days.values())  # a meter: what matters is what it added that day
        high, low = ("change", "change") if total else ("max", "min")
        # today isn't over: a total so far can be above a figure already, but not below it
        hits = [d for d, v in sorted(days.items()) if (above is None or v.get(high, above) > above)
                and (below is None or (v.get(low, below) < below and not (total and d == today.isoformat())))]
        out: dict[str, Any] = {"reading": name, "unit": "kWh" if total and st and st.attributes.get("device_class") == "energy" else (
            st.attributes.get("unit_of_measurement") if st else None), "record_starts": nice(min(days)), "days_recorded": len(days),
            "figures": "a day's total" if total else "the day's highest or lowest reading"}
        incomplete = sum((above is not None and high not in v) or (below is not None and low not in v) for v in days.values())
        _coverage(out, set(days), today - timedelta(days=1), incomplete, bool(hits))
        if not hits:
            return {**out, "last": None}
        last = hits[-1]
        return {**out, "last": nice(last), "days_ago": (today - date.fromisoformat(last)).days,
                "it_was": round(days[last][high if above is not None else low], 2), "days_like_that": len(hits)}

    # ----- "how much each month?" ---------------------------------------------------------------------------
    async def async_by_month(self, what: str | None, readable: Callable[[str], bool], months: int = 12) -> dict[str, Any]:
        found = self.find(what, readable, on_off=False)
        if isinstance(found, str):
            return {"error": found}
        entities, name = found
        today = dt_util.now().date()
        begin = today.replace(day=1)
        for _ in range(max(1, min(60, months)) - 1):
            begin = (begin - timedelta(days=1)).replace(day=1)
        by: dict[str, list[Any]] = {}
        if entities[0].startswith(("sensor.", "number.")):
            days = (await self._daily([entities[0]], begin, today)).get(entities[0], {})
            for d, v in sorted(days.items()):
                by.setdefault(d[:7], []).append(v)
            st = self.hass.states.get(entities[0])
            unit = "kWh" if st and st.attributes.get("device_class") == "energy" else (st.attributes.get("unit_of_measurement") if st else None)
            rows = []
            for month, values in by.items():
                line: dict[str, Any] = {"month": self._month(month), "days_recorded": len(values)}
                if changes := [v["change"] for v in values if "change" in v]:
                    line.update(total=round(sum(changes), 1), a_day=round(mean(changes), 2))
                elif means := [v["mean"] for v in values if "mean" in v]:
                    line.update(average=round(mean(means), 1), highest=round(max(v.get("max", v["mean"]) for v in values if "mean" in v), 1),
                                lowest=round(min(v.get("min", v["mean"]) for v in values if "mean" in v), 1))
                rows.append(line)
            return {"reading": name, "unit": unit, "months": rows} if rows else {
                "error": f"Home Assistant keeps no long-term statistics for {name}."}
        kept = await self._rows(entities, begin.isoformat())
        for r in together(kept) if len(entities) > 1 else kept:
            by.setdefault(r.day[:7], []).append(r)
        if not by:
            return {"error": f"Nothing is recorded about {name} going on and off."}
        return {"device": name, "months": [
            {"month": self._month(m), "days_recorded": len(rows), "time_on": spell(sum(r.on for r in rows)),
             "hours_a_day": round(mean(r.on for r in rows) / 3600, 1), "times_on": sum(r.times for r in rows)}
            for m, rows in by.items()], "note": "A month with few days recorded can't be compared by its total: use hours_a_day."}

    @staticmethod
    def _month(month: str) -> str:
        return f"{date.fromisoformat(month + '-01'):%B %Y}"

    # ----- "what was different that week?" ------------------------------------------------------------------
    async def _energy(self) -> tuple[dict[str, str], set[str]]:
        from . import energy

        prefs = await energy._prefs(self.hass)
        return energy._devices(prefs, self.hass), energy._grid(prefs)

    async def async_biggest_week(self, readable: Callable[[str], bool]) -> dict[str, Any]:
        """The week electricity use went up most against the weeks before it, and what was different in it."""
        devices, grid = await self._energy()
        meters = grid or set(devices)
        if not meters:
            return {"error": "Nothing on the Energy dashboard to compare weeks with."}
        today = dt_util.now().date()
        monday = today - timedelta(days=today.weekday())
        days = await self._daily(meters, monday - timedelta(weeks=WEEKS), monday - timedelta(days=1))
        weeks: dict[date, dict[str, float]] = {}
        for values in days.values():
            for d, v in values.items():
                if "change" in v:
                    on = date.fromisoformat(d)
                    week = weeks.setdefault(on - timedelta(days=on.weekday()), {})
                    week[d] = week.get(d, 0.0) + v["change"]
        totals = {w: sum(v.values()) for w, v in sorted(weeks.items()) if len(v) == 7}
        rises = []
        for week, total in totals.items():
            before = [totals[w] for n in range(1, BASELINE + 1) if (w := week - timedelta(weeks=n)) in totals]
            if len(before) >= 2:
                rises.append((total - median(before), week, total, median(before)))
        if not rises:
            return {"error": "There aren't enough full weeks of energy records to compare yet."}
        rise, week, total, usual = max(rises)
        if rise <= 0.1 * max(usual, 1):
            return {"weeks_compared": len(rises), "say": "No week stands out: none used over a tenth more than the weeks before it."}
        return {"week_with_the_biggest_rise": f"{nice(week)} to {nice(week + timedelta(days=6))}", "kwh": round(total, 1),
                "weeks_before_kwh": round(usual, 1), "weeks_compared": len(rises),
                "measured": "grid import" if grid else "only the devices on the Energy dashboard, not the whole house",
                **await self.async_what_changed(week, week + timedelta(days=6), readable)}

    async def async_what_changed(self, start: date, end: date, readable: Callable[[str], bool]) -> dict[str, Any]:
        """A period against the same length of time before it: energy, how long things were on, temperatures."""
        today = dt_util.now().date()
        if end < start or start >= today:
            return {"error": "That period hasn't happened, or its dates are the wrong way round."}
        end = min(end, today - timedelta(days=1))  # today isn't over
        length = (end - start).days + 1
        if length > 92:
            return {"error": "Compare three months at most."}
        first = start - timedelta(days=min(BASELINE * length, max(MOST_BASELINE_DAYS, length)))
        devices, grid = await self._energy()
        model = getattr(self._rt(), "house_model", None)
        temps: dict[str, str] = {}
        if model is not None:
            sensors = {s for each in model.room_sensors().values() for s in each if readable(s)}
            if (outside := model.outside_sensor()) and readable(outside):
                sensors.add(outside)
            temps = {s: self.hass.states.get(s).name for s in sensors if self.hass.states.get(s)}
        stats = await self._daily({*devices, *grid, *temps}, first, end)
        rows = [r for r in await self._rows(None, first.isoformat(), end.isoformat()) if readable(r.entity) and r.known >= FULL_DAY]

        def split(days: dict[str, float]) -> tuple[float, float] | None:
            """The daily average in the period and before it, or None when either has too few days."""
            during = [v for d, v in days.items() if d >= start.isoformat()]
            before = [v for d, v in days.items() if d < start.isoformat()]
            return (mean(during), mean(before)) if len(during) * 2 >= length and len(before) * 2 >= length else None

        from . import energy

        price = energy._price(self.hass)

        def used(ids: Iterable[str]) -> dict[str, float]:
            days: dict[str, float] = {}
            for stat in ids:
                for d, v in stats.get(stat, {}).items():
                    if "change" in v:
                        days[d] = days.get(d, 0.0) + v["change"]
            return days

        def energy_line(name: str, a: float, b: float) -> dict[str, Any]:
            line = {"name": name, "kwh_a_day": round(a, 2), "before": round(b, 2), "extra_kwh": round((a - b) * length, 1)}
            if price:
                line["extra_cost"] = energy.money(self.hass, abs(a - b) * length * price / 100)
                line["cost_went"] = "up" if a >= b else "down"
            return line

        out: dict[str, Any] = {"period": f"{nice(start)} to {nice(end)}", "compared_with": f"{nice(first)} to {nice(start - timedelta(days=1))}"}
        if grid and (total := split(used(grid))):
            out["grid_electricity"] = energy_line("Grid import", *total)
        changed = [(a - b, stat, a, b) for stat in devices if (s := split(used([stat]))) for a, b in [s]
                   if abs(a - b) * length >= 0.3 and abs(a - b) >= 0.15 * max(a, b)]
        out["energy"] = [energy_line(devices[stat], a, b) for _, stat, a, b in sorted(changed, key=lambda c: -abs(c[0]))[:TOP]]
        on: dict[str, dict[str, float]] = {}
        names: dict[str, str] = {}
        for r in rows:
            on.setdefault(r.entity, {})[r.day] = r.on / 3600
            names[r.entity] = r.name
        moved = [(a - b, e, a, b) for e, days in on.items() if (s := split(days)) for a, b in [s]
                 if abs(a - b) >= 0.5 and abs(a - b) >= 0.25 * max(a, b)]
        heating = set(model.main_heating()) if model is not None else set()
        lines = []
        for _, e, a, b in sorted(moved, key=lambda m: (m[1] not in heating, -abs(m[0]))):
            kind = e.split(".", 1)[0]
            lines.append({"name": names[e], "hours_a_day": round(a, 1), "before": round(b, 1), "counting": {
                "climate": "asking for heat", "person": "at home", "binary_sensor": "open", "cover": "open", "lock": "unlocked"}.get(kind, "on")})
        out["time_on"] = lines[:TOP + 2]
        shifts = [(a - b, temps[t], a, b) for t in temps if (s := split({d: v["mean"] for d, v in stats.get(t, {}).items() if "mean" in v}))
                  for a, b in [s] if abs(a - b) >= 0.7]
        out["temperatures"] = [{"name": n, "average": round(a, 1), "before": round(b, 1)}
                               for _, n, a, b in sorted(shifts, key=lambda x: -abs(x[0]))[:TOP]]
        missing = []
        if not devices and not grid:
            missing.append("no energy is measured on the Energy dashboard")
        if not on or not any(split(days) for days in on.values()):
            missing.append("what was on isn't recorded for both periods")
        if missing:
            out["not_known"] = missing
        out["say"] = ("Say the two or three biggest differences first. These happened at the same time; that doesn't prove one caused "
                      "another. The bill itself isn't seen, and anything not measured (often gas) is missing.")
        return out
