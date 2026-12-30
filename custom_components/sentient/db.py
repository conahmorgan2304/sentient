"""Sentient's own database: one SQLite file for everything it remembers over the long term.

SQLite is part of Python, so there is nothing to install. The file sits with Home Assistant's other storage
(``.storage/sentient.<entry>.db``), so Home Assistant's backups include it. Every call runs in the executor,
never in Home Assistant's event loop.

What lives here:

* ``ledger`` — every change in the house and what (or who) caused it, kept for 90 days, then summarised by day;
* ``life_days`` — one line a day for each device, kept for years when that is switched on (life.py);
* ``memories`` — facts, conversations and the timeline, copied here as they happen and kept for a year, with
  full-text search (FTS5, ranked by BM25) across all of them;
* ``beliefs`` — claims it has formed about the house and how well they hold up;
* ``kv`` — small learned models (expectations, outcomes, cases, scores) saved as JSON;
* ``doc_files`` and ``doc_pages`` — the household's manuals read page by page, with their own search (pages.py).

If the Python build has no FTS5, searching falls back to plain word matching.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from typing import Any, Callable

from homeassistant.core import HomeAssistant

LEDGER_DAYS = 90
LEDGER_MAX_ROWS = 400_000  # about 60 MB: the oldest go first beyond this
MEMORY_DAYS = 365
_WORD = re.compile(r"[\w']{2,}", re.UNICODE)

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS ledger (
        id INTEGER PRIMARY KEY, ts REAL NOT NULL, entity TEXT NOT NULL, name TEXT, domain TEXT, area TEXT,
        old TEXT, new TEXT, cause TEXT, who TEXT, surprise REAL)""",
    "CREATE INDEX IF NOT EXISTS ledger_entity ON ledger(entity, ts)",
    "CREATE INDEX IF NOT EXISTS ledger_ts ON ledger(ts)",
    """CREATE TABLE IF NOT EXISTS ledger_days (day TEXT NOT NULL, entity TEXT NOT NULL, changes INTEGER,
        unexplained INTEGER, PRIMARY KEY (day, entity))""",
    # life at home (life.py): one line a day for each device, kept for years. A row with no entity: that day is done with.
    """CREATE TABLE IF NOT EXISTS life_days (day TEXT NOT NULL, entity TEXT NOT NULL, name TEXT, on_s INTEGER,
        known_s INTEGER, night_s INTEGER, night_known_s INTEGER, times INTEGER, PRIMARY KEY (day, entity))""",
    "CREATE INDEX IF NOT EXISTS life_days_entity ON life_days(entity, day)",
    """CREATE TABLE IF NOT EXISTS memories (kind TEXT NOT NULL, ref TEXT NOT NULL, ts TEXT, body TEXT, data TEXT,
        PRIMARY KEY (kind, ref))""",
    "CREATE INDEX IF NOT EXISTS memories_ts ON memories(kind, ts)",
    """CREATE TABLE IF NOT EXISTS beliefs (id TEXT PRIMARY KEY, kind TEXT, subject TEXT, claim TEXT, params TEXT,
        support INTEGER DEFAULT 0, against INTEGER DEFAULT 0, created TEXT, tested TEXT, status TEXT DEFAULT 'open',
        asked INTEGER DEFAULT 0)""",
    "CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)",
]
FTS = "CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(kind UNINDEXED, ref UNINDEXED, body)"


STOP = {"the", "and", "what", "when", "where", "which", "did", "does", "have", "with", "about", "from", "this",
        "that", "there", "was", "were", "you", "any", "anything", "tell"}


def stem(token: str) -> str:
    """A rough stem so boilers/boiler and banging/bang find each other (searched as a prefix)."""
    for suffix in ("ing", "ies", "es", "ed", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def _epoch(ts: Any) -> float | None:
    """An ISO time (with or without a zone; no zone is UTC) or a number, as epoch seconds."""
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)):
        return float(ts)
    from datetime import datetime, timezone

    try:
        when = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()


def fts_query(words: list[str]) -> str:
    """An FTS5 query matching any of the words (quoted, so nothing in them is read as syntax)."""
    out = []
    for w in words:
        for token in _WORD.findall(w.casefold().replace('"', " ")):
            if token in STOP:
                continue
            token = stem(token)
            out.append(f'"{token}"*' if len(token) > 3 else f'"{token}"')
    return " OR ".join(dict.fromkeys(out))


class Database:
    def __init__(self, hass: HomeAssistant, entry_id: str, path: str | None = None) -> None:
        self.hass = hass
        self.path = path or hass.config.path(".storage", f"sentient.{entry_id}.db")
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()
        self.fts = False
        self.recovered: str | None = None  # where a damaged database was set aside
        # periods forgotten or cleared (epoch start, end): checked inside every write, so a write queued or already
        # running when something was forgotten can't bring it back
        self.forgotten: list[tuple[float, float, str]] = []  # (start, end, "all" or "ledger")

    def forget_window(self, start: float, end: float, scope: str = "all") -> None:
        self.forgotten = (self.forgotten + [(start, end, scope)])[-500:]

    def is_forgotten(self, ts: float | None, what: str = "memories") -> bool:
        return ts is not None and any(a <= ts <= b and (scope == "all" or scope == what) for a, b, scope in self.forgotten)

    # ----- plumbing ---------------------------------------------------------------------------
    def _open(self) -> sqlite3.Connection:
        if self._conn is None:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            try:
                conn = self._connect()
            except sqlite3.DatabaseError:
                # damaged (a power cut mid-write, a full disk): kept aside for inspection, and a fresh one started
                aside = f"{self.path}.damaged-{int(time.time())}"
                for suffix in ("", "-wal", "-shm"):
                    if os.path.exists(self.path + suffix):
                        os.replace(self.path + suffix, aside + suffix)
                self.recovered = aside
                conn = self._connect()
            self._conn = conn
        return self._conn

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        try:
            conn.row_factory = sqlite3.Row
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("quick_check failed")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            from .pages import FTS as PAGES_FTS, SCHEMA as PAGES

            for stmt in SCHEMA + PAGES:
                conn.execute(stmt)
            try:
                conn.execute(FTS)
                conn.execute(PAGES_FTS)
                self.fts = True
            except sqlite3.OperationalError:
                self.fts = False
            conn.commit()
            return conn
        except Exception:
            conn.close()
            raise

    def run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        """Run fn(connection) in this thread (callers in the event loop use ``call``)."""
        with self._lock:
            conn = self._open()
            try:
                out = fn(conn)
                conn.commit()
                return out
            except Exception:
                conn.rollback()
                raise

    async def call(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        return await self.hass.async_add_executor_job(self.run, fn)

    @staticmethod
    def checkpoint(conn: sqlite3.Connection) -> list[int]:
        """Fold the write-ahead log into the main file (run on its own, never inside a write)."""
        return list(conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())

    def size_mb(self) -> float:
        total = sum(os.path.getsize(p) for p in (self.path, self.path + "-wal") if os.path.exists(p))
        return round(total / 1_048_576, 1)

    async def async_open(self) -> None:
        await self.call(lambda conn: None)

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # ----- the ledger -------------------------------------------------------------------------
    def add_changes(self, conn: sqlite3.Connection, rows: list[tuple]) -> None:
        rows = [r for r in rows if not self.is_forgotten(r[0], "ledger")]
        conn.executemany("INSERT INTO ledger (ts, entity, name, domain, area, old, new, cause, who, surprise) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?)", rows)

    @staticmethod
    def changes(conn: sqlite3.Connection, *, entities: list[str] | None = None, since: float | None = None,
                until: float | None = None, causes: list[str] | None = None, limit: int = 50,
                newest_first: bool = True, domains: list[str] | None = None,
                changed_to: str | None = None) -> list[dict[str, Any]]:
        where, args = [], []
        if entities:
            where.append(f"entity IN ({','.join('?' * len(entities))})")
            args += entities
        if since is not None:
            where.append("ts >= ?")
            args.append(since)
        if until is not None:
            where.append("ts <= ?")
            args.append(until)
        if causes:
            where.append(f"cause IN ({','.join('?' * len(causes))})")
            args += causes
        if domains:
            where.append(f"domain IN ({','.join('?' * len(domains))})")
            args += domains
        if changed_to is not None:
            where.append("lower(new) = ?")
            args.append(changed_to.lower())
        sql = "SELECT * FROM ledger" + (" WHERE " + " AND ".join(where) if where else "")
        sql += f" ORDER BY ts {'DESC' if newest_first else 'ASC'} LIMIT ?"
        return [dict(r) for r in conn.execute(sql, [*args, limit])]

    @staticmethod
    def belief_rows(conn: sqlite3.Connection, entity: str, state: str,
                    start: float, end: float):
        """Stream exact candidate changes for one belief, not a capped global sample."""
        cursor = conn.execute(
            "SELECT entity, name, old, new, ts FROM ledger WHERE entity = ? AND new = ? "
            "AND ts >= ? AND ts < ? AND cause = 'device' "
            "AND old NOT IN ('unavailable', 'unknown') ORDER BY ts",
            (entity, state, start, end),
        )
        return (dict(row) for row in cursor)

    @staticmethod
    def belief_candidates(conn: sqlite3.Connection, start: float, end: float,
                          domains: tuple[str, ...], chosen: list[str]):
        """Stream only eligible device changes for formation; telemetry cannot use up a row cap."""
        where = [f"domain IN ({','.join('?' for _ in domains)})"]
        args = list(domains)
        if chosen:
            where.append(f"entity IN ({','.join('?' for _ in chosen)})")
            args.extend(chosen)
        cursor = conn.execute(
            "SELECT entity, name, old, new, ts FROM ledger WHERE ts >= ? AND ts < ? "
            "AND cause = 'device' AND old NOT IN ('unavailable', 'unknown') "
            "AND new NOT IN ('unavailable', 'unknown') AND (" + " OR ".join(where) + ")",
            (start, end, *args),
        )
        return (dict(row) for row in cursor)

    @staticmethod
    def cause_window(conn: sqlite3.Connection, *, related: list[str], area: str | None,
                     before: float, allowed: list[str], private_areas: list[str], limit: int = 50):
        """Nearest relevant, permitted transitions strictly before an observed change."""
        if not related or not allowed:
            return []
        marks = lambda items: ",".join("?" for _ in items)
        where = f"entity IN ({marks(related)})"
        params = list(related)
        if area:
            where += (" OR (area = ? AND (domain != 'sensor' OR old IN ('unknown','unavailable') "
                      "OR new IN ('unknown','unavailable')))")
            params.append(area)
        sql = (f"SELECT * FROM ledger WHERE ts >= ? AND ts < ? AND ({where}) "
               f"AND entity IN ({marks(allowed)})")
        args = [before - 3600, before, *params, *allowed]
        if private_areas:
            sql += f" AND (area IS NULL OR area NOT IN ({marks(private_areas)}))"
            args.extend(private_areas)
        sql += " ORDER BY ts DESC, id DESC LIMIT ?"
        return [dict(row) for row in conn.execute(sql, [*args, limit])]

    @staticmethod
    def first_change(conn: sqlite3.Connection) -> float | None:
        """When the oldest change still kept in full was recorded."""
        return conn.execute("SELECT MIN(ts) FROM ledger").fetchone()[0]

    @staticmethod
    def daily_counts(conn: sqlite3.Connection, since: float, domains: list[str], offset: float = 0) -> list[tuple[str, int, int]]:
        """(entity, day number, real changes that day): going offline and coming back aren't changes."""
        marks = ",".join("?" * len(domains))
        return [tuple(r) for r in conn.execute(
            f"SELECT entity, CAST((ts + ?) / 86400 AS INTEGER) AS day, COUNT(*) FROM ledger WHERE ts >= ? AND domain IN ({marks}) "
            "AND old NOT IN ('unavailable', 'unknown') AND new NOT IN ('unavailable', 'unknown') GROUP BY entity, day",
            (offset, since, *domains))]

    @staticmethod
    def went_offline(conn: sqlite3.Connection, since: float) -> list[tuple[float, str]]:
        return [tuple(r) for r in conn.execute(
            "SELECT ts, entity FROM ledger WHERE ts >= ? AND new = 'unavailable' ORDER BY ts", (since,))]

    @staticmethod
    def _summarise_and_drop(conn: sqlite3.Connection, where: str, args: tuple) -> int:
        """Add the rows' counts to each day's summary (adding, so a day pruned over two nights isn't overwritten),
        then let the detail go."""
        conn.execute(
            "INSERT INTO ledger_days (day, entity, changes, unexplained) "
            f"SELECT date(ts, 'unixepoch'), entity, COUNT(*), SUM(cause = 'device') FROM ledger WHERE {where} "
            "GROUP BY date(ts, 'unixepoch'), entity "
            "ON CONFLICT(day, entity) DO UPDATE SET changes = changes + excluded.changes, "
            "unexplained = unexplained + excluded.unexplained", args)
        return conn.execute(f"DELETE FROM ledger WHERE {where}", args).rowcount

    @classmethod
    def prune_ledger(cls, conn: sqlite3.Connection, cutoff: float, max_rows: int | None = None) -> int:
        """Older than 90 days, and the oldest beyond the size cap: summarised by day, then dropped."""
        gone = cls._summarise_and_drop(conn, "ts < ?", (cutoff,))
        over = conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0] - (max_rows or LEDGER_MAX_ROWS)
        if over > 0:
            last = conn.execute("SELECT id FROM ledger ORDER BY ts, id LIMIT 1 OFFSET ?", (over - 1,)).fetchone()[0]
            edge = conn.execute("SELECT ts FROM ledger WHERE id = ?", (last,)).fetchone()[0]
            gone += cls._summarise_and_drop(conn, "(ts < ? OR (ts = ? AND id <= ?))", (edge, edge, last))
        return gone

    # ----- memories and search ----------------------------------------------------------------
    def put_memory(self, conn: sqlite3.Connection, kind: str, ref: str, ts: str | None, body: str,
                   data: dict[str, Any] | None = None) -> None:
        if self.is_forgotten(_epoch(ts)):
            return
        conn.execute("INSERT OR REPLACE INTO memories (kind, ref, ts, body, data) VALUES (?,?,?,?,?)",
                     (kind, ref, ts, body, json.dumps(data or {}, default=str)))
        if self.fts:
            conn.execute("DELETE FROM memories_fts WHERE kind = ? AND ref = ?", (kind, ref))
            conn.execute("INSERT INTO memories_fts (kind, ref, body) VALUES (?,?,?)", (kind, ref, body))

    def drop_memory(self, conn: sqlite3.Connection, kind: str, ref: str) -> None:
        conn.execute("DELETE FROM memories WHERE kind = ? AND ref = ?", (kind, ref))
        if self.fts:
            conn.execute("DELETE FROM memories_fts WHERE kind = ? AND ref = ?", (kind, ref))

    def search(self, conn: sqlite3.Connection, words: list[str], kinds: list[str] | None = None,
               limit: int = 10) -> list[dict[str, Any]]:
        """Best matches first (BM25), across facts, conversations and the timeline."""
        query = fts_query(words)
        if not query:
            return []
        kind_sql = f" AND m.kind IN ({','.join('?' * len(kinds))})" if kinds else ""
        if self.fts:
            sql = ("SELECT m.kind, m.ref, m.ts, m.body, bm25(memories_fts) AS rank FROM memories_fts "
                   "JOIN memories m ON m.kind = memories_fts.kind AND m.ref = memories_fts.ref "
                   f"WHERE memories_fts MATCH ?{kind_sql} ORDER BY rank LIMIT ?")
            try:
                return [dict(r) for r in conn.execute(sql, [query, *(kinds or []), limit])]
            except sqlite3.OperationalError:
                pass
        tokens = [t for w in words for t in _WORD.findall(w.casefold())]
        if not tokens:
            return []
        like = " OR ".join("lower(m.body) LIKE ?" for _ in tokens)
        sql = f"SELECT m.kind, m.ref, m.ts, m.body, 0 AS rank FROM memories m WHERE ({like}){kind_sql} ORDER BY m.ts DESC LIMIT ?"
        return [dict(r) for r in conn.execute(sql, [*(f"%{t}%" for t in tokens), *(kinds or []), limit])]

    @staticmethod
    def prune_memories(conn: sqlite3.Connection, kind: str, cutoff_iso: str) -> int:
        refs = [r[0] for r in conn.execute("SELECT ref FROM memories WHERE kind = ? AND ts < ?", (kind, cutoff_iso))]
        conn.executemany("DELETE FROM memories WHERE kind = ? AND ref = ?", [(kind, r) for r in refs])
        try:
            conn.executemany("DELETE FROM memories_fts WHERE kind = ? AND ref = ?", [(kind, r) for r in refs])
        except sqlite3.OperationalError:
            pass
        return len(refs)

    # ----- small saved models -----------------------------------------------------------------
    @staticmethod
    def get_kv(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
        row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    @staticmethod
    def set_kv(conn: sqlite3.Connection, key: str, value: Any) -> None:
        conn.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, json.dumps(value, default=str)))

    def set_kv_text(self, conn: sqlite3.Connection, key: str, text: str) -> None:
        """Already serialised (in the event loop, so nothing changes while it's written)."""
        if key == "expectations" and self.forgotten:
            from .opening_forecasts import forget_dump

            model = json.loads(text)
            for start, end, scope in self.forgotten:
                if scope == "all":
                    forget_dump(model.get("forward_openings"), start, end)
            text = json.dumps(model)
        conn.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, text))

    def reconcile_fact_copies(self, conn: sqlite3.Connection, live_refs: set[str]) -> int:
        """Immediately remove stale copies of facts no longer in live memory.

        The live MemoryStore is the authority. Keep pinned and older facts
        that still exist there; delete both the SQLite copy and FTS entry in
        the same database transaction.
        """
        stale = [ref for (ref,) in conn.execute("SELECT ref FROM memories WHERE kind = 'fact'")
                 if ref not in live_refs]
        if stale:
            conn.executemany("DELETE FROM memories WHERE kind = 'fact' AND ref = ?",
                             [(ref,) for ref in stale])
            if self.fts:
                conn.executemany("DELETE FROM memories_fts WHERE kind = 'fact' AND ref = ?",
                                 [(ref,) for ref in stale])
        return len(stale)

    def forget_since(self, conn: sqlite3.Connection, start: float, end: float) -> dict[str, int]:
        """Everything timestamped in the window: ledger rows, copied conversations and timeline entries (and their
        search index). Facts are copied from the live store, so a fact forgotten there goes at the next copy."""
        gone = {"ledger": conn.execute("DELETE FROM ledger WHERE ts >= ? AND ts <= ?", (start, end)).rowcount}
        from . import life

        gone["life_days"] = life.forget(conn, start, end)
        # The new forecast receipts are timestamped observations. Delete their
        # overlapping windows before clearing the durable forget request.
        model = self.get_kv(conn, "expectations")
        if isinstance(model, dict) and "forward_openings" in model:
            from .opening_forecasts import forget_dump

            forget_dump(model["forward_openings"], start, end)
            self.set_kv(conn, "expectations", model)
        for kind in ("conversation", "timeline"):
            refs = [r[0] for r in conn.execute("SELECT ref, ts FROM memories WHERE kind = ?", (kind,))
                    if (t := _epoch(r[1])) is not None and start <= t <= end]
            conn.executemany("DELETE FROM memories WHERE kind = ? AND ref = ?", [(kind, r) for r in refs])
            if self.fts:
                conn.executemany("DELETE FROM memories_fts WHERE kind = ? AND ref = ?", [(kind, r) for r in refs])
            gone[kind] = len(refs)
        return gone

    # ----- clearing ---------------------------------------------------------------------------
    def clear(self, conn: sqlite3.Connection, what: str) -> None:
        if what in ("ledger", "all"):
            conn.execute("DELETE FROM ledger")
            conn.execute("DELETE FROM ledger_days")
            from . import life

            life.forget(conn, 0, time.time())
        if what in ("learning", "all"):
            conn.execute("DELETE FROM beliefs")
            conn.execute("DELETE FROM kv")
        if what == "all":
            conn.execute("DELETE FROM memories")
            if self.fts:
                conn.execute("DELETE FROM memories_fts")
