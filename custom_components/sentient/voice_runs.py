"""Every speaker run timed from start to finish, and the runs that heard no words caught.

`voice_timing` only times Sentient's own turn. What someone waits for is longer: the speaker finishing hearing them,
speech-to-text, the agent, then text-to-speech. And a run that heard nothing never reaches Sentient at all: on 18 Dec
three of seven speaker runs ended with no words after 1.5 to 3.8 seconds of speech, and nothing in Sentient knew.

Home Assistant keeps its last ten runs of each voice pipeline (Settings → Voice assistants → Debug), with a
timestamp on every step. When a speaker goes back to idle, Sentient reads the runs that finished since it last
looked and keeps only how long each step took, how many words were heard (a count, never the words), whether it was
answered on the spot, and how it ended. No audio, no words. A no-text run also retains whether a voice activity event was recorded, without guessing why
there was no transcription. Nothing is read on a timer: only when a speaker finishes.

What it gives:
- the Mind page: how long after you stop talking the reply starts, which step is slowest, per speaker, by day;
- the Sentient Dashboard's Voice Nodes: each speaker's usual reply time and runs that heard nothing;
- House health: a speaker that keeps hearing no words, or whose replies are slower than the limit in Settings.

Setting "Time every speaker run" (on by default) turns it off and clears what was kept. Nothing is kept in guest mode.
"""

from __future__ import annotations

from collections import Counter, OrderedDict, deque
from datetime import datetime, timedelta
from statistics import median
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN

CONF_VOICE_RUN_HEALTH = "voice_run_health"
DEFAULT = True
CONF_VOICE_SLOW_SECONDS = "voice_slow_seconds"
DEFAULT_SLOW_SECONDS = 4
EVENT_VOICE_RUN = f"{DOMAIN}_voice_run"
KEEP = 400
KEEP_DAYS = 7
SAVE_DELAY = 30
NO_WORDS = "stt-no-text-recognized"
MISS_WINDOW = 6  # a speaker's last runs looked at for "keeps hearing nothing"
MISS_MIN = 3
SLOW_MIN_RUNS = 5  # answered runs in a day before a speaker's replies are called slow
LISTED = 8  # slow and unheard runs listed in the detailed summary; also the most tool names kept for one run
STAGES = ("heard_ms", "think_ms", "voice_ms")
STAGE_NAMES = {"heard_ms": "hearing you", "think_ms": "working out the answer",
               "voice_ms": "turning the reply into speech"}


def _field(item: Any, name: str) -> Any:
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def _ts(item: Any) -> datetime | None:
    value = _field(item, "timestamp")
    return dt_util.parse_datetime(value) if isinstance(value, str) else value if isinstance(value, datetime) else None


def _ms(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None:
        return None
    return max(0, round((end - start).total_seconds() * 1000))


def _work(events: list[Any]) -> dict[str, Any]:
    """Which tools an answer needed and how many times the model was asked, from the reply's deltas.

    Tool names and counts only: never what was passed to a tool or what it returned."""
    tools: list[str] = []
    rounds = 0
    for event in events:
        if str(_field(event, "type") or "") != "intent-progress":
            continue
        delta = _field(_field(event, "data") or {}, "chat_log_delta")
        if not delta:
            continue
        rounds += _field(delta, "role") == "assistant"
        names = [_field(call, "tool_name") for call in _field(delta, "tool_calls") or []]
        if _field(delta, "role") == "tool_result":
            names.append(_field(delta, "tool_name"))
        tools.extend(n for n in names if isinstance(n, str) and n not in tools)
    return {"tools": tools[:LISTED], "ai_rounds": rounds}


def parse_run(events: list[Any]) -> dict[str, Any] | None:
    """Timings and outcome of one finished pipeline run that listened for speech; None for anything else.

    *events* are Home Assistant's pipeline events (or their dicts): each has a type, data and an ISO timestamp."""
    first: dict[str, Any] = {}
    streaming_at = None
    for event in events or []:
        kind = str(_field(event, "type") or "")
        first.setdefault(kind, event)
        data = _field(event, "data") or {}
        if kind == "intent-progress" and streaming_at is None and isinstance(data, dict) and data.get("tts_start_streaming"):
            streaming_at = _ts(event)
    if "run-end" not in first or "stt-start" not in first:
        return None  # still going, or typed / announced with no listening
    start = _field(first.get("run-start"), "data") or {}
    stt_out = (_field(first.get("stt-end"), "data") or {}).get("stt_output") or {}
    text = stt_out.get("text") if isinstance(stt_out, dict) else None
    error = (_field(first.get("error"), "data") or {}).get("code") if "error" in first else None
    intent = _field(first.get("intent-end"), "data") or {}
    output = intent.get("intent_output") or {} if isinstance(intent, dict) else {}
    t = {kind: _ts(event) for kind, event in first.items()}
    speech_end = t.get("stt-vad-end") or t.get("stt-end")
    if error == NO_WORDS or ("stt-end" in first and not (text or "").strip()):
        outcome = "no_words"
    elif "intent-end" in first and not error:
        outcome = "answered"
    else:
        outcome = "error"
    row: dict[str, Any] = {
        "time": (t.get("run-start") or t.get("stt-start") or dt_util.utcnow()).isoformat(),
        "satellite": start.get("satellite_id") if isinstance(start, dict) else None,
        "outcome": outcome,
        "error": error if outcome == "error" else None,
        "words": len(text.split()) if isinstance(text, str) else 0,
        # how long the microphone was open: for a run that heard nothing, how long it listened before giving up
        "listened_ms": _ms(t.get("stt-start"), t.get("stt-end") or t.get("error") or t.get("run-end")),
    }
    if outcome == "no_words":
        # A VAD event is evidence of detected activity, not proof it was the person speaking.
        # Absence of an event does not prove silence: some pipelines may not emit one.
        row["voice_activity_reported"] = "stt-vad-start" in first or "stt-vad-end" in first
    if outcome == "answered":
        audio = streaming_at or t.get("tts-end") or t.get("intent-end")
        row.update(_work(events))
        row.update({
            "heard_ms": _ms(t.get("stt-vad-end"), t.get("stt-end")) if "stt-vad-end" in first else None,
            "think_ms": _ms(t.get("intent-start"), t.get("intent-end")),
            "voice_ms": _ms(t.get("intent-end"), t.get("tts-end")) if streaming_at is None and "tts-end" in first else None,
            # the one that matters: from when you stopped talking to when the reply could start playing
            "wait_ms": _ms(speech_end, audio),
            "local": bool(intent.get("processed_locally")) if isinstance(intent, dict) else False,
            "continued": bool(output.get("continue_conversation")) if isinstance(output, dict) else False,
        })
    return row


def _median(values: list[int]) -> int | None:
    values = [v for v in values if isinstance(v, (int, float))]
    return round(median(values)) if values else None


def _p90(values: list[int]) -> int | None:
    values = sorted(v for v in values if isinstance(v, (int, float)))
    return values[min(len(values) - 1, int(len(values) * 0.9))] if values else None


class VoiceRuns:
    def __init__(self, hass: HomeAssistant, entry_id: str | None, options: Callable[[], dict[str, Any]],
                 guest: Callable[[], bool] | None = None) -> None:
        self.hass = hass
        self._options = options
        self._guest = guest or (lambda: False)
        self.runs: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._store: Store[dict[str, Any]] | None = (
            Store(hass, 1, f"{DOMAIN}.{entry_id}.voice_runs") if entry_id else None)
        self._unsub: Callable[[], None] | None = None

    def enabled(self) -> bool:
        return bool(self._options().get(CONF_VOICE_RUN_HEALTH, DEFAULT))

    def slow_ms(self) -> int:
        try:
            return int(float(self._options().get(CONF_VOICE_SLOW_SECONDS, DEFAULT_SLOW_SECONDS)) * 1000)
        except (TypeError, ValueError):
            return DEFAULT_SLOW_SECONDS * 1000

    async def async_load(self) -> None:
        if self._store is None:
            return
        data = await self._store.async_load() or {}
        if not self.enabled():
            if data:
                await self._store.async_remove()
            return
        retained = [row for row in (data.get("runs") or [])[-KEEP:]
                    if isinstance(row, dict) and isinstance(row.get("time"), str)
                    and row.get("outcome") in ("answered", "no_words", "error")]
        # Older releases could append late-finishing runs out of order.
        for row in sorted(retained, key=lambda r: r["time"])[-KEEP:]:
            self.runs.append(row)
            if isinstance(row.get("id"), str):
                self._remember(row["id"])

    @callback
    def async_start(self) -> None:
        self._mark_existing(include_unfinished=self._guest())  # skip the previous debug history

        @callback
        def _changed(event) -> None:
            new, old = event.data.get("new_state"), event.data.get("old_state")
            if new is not None and new.state == "idle" and (old is None or old.state != "idle"):
                self.collect()

        @callback
        def _satellite(data) -> bool:
            return str(data.get("entity_id", "")).startswith("assist_satellite.")

        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, _changed, event_filter=_satellite)

    @callback
    def async_stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    def _remember(self, run_id: str) -> None:
        self._seen[run_id] = None
        while len(self._seen) > KEEP:
            self._seen.popitem(last=False)

    def _debug_runs(self):
        data = self.hass.data.get("assist_pipeline")
        debug = getattr(data, "pipeline_debug", None)
        if not isinstance(debug, dict):
            return
        for pipeline_id, runs in list(debug.items()):
            for run_id, run in list(getattr(runs, "items", lambda: [])()):
                yield pipeline_id, run_id, list(getattr(run, "events", None) or [])

    def _mark_existing(self, *, include_unfinished=False) -> None:
        for _pipeline, run_id, events in self._debug_runs():
            if include_unfinished or any(str(_field(e, "type")) == "run-end" for e in events):
                self._remember(run_id)

    @callback
    def discard_pending(self) -> None:
        """Do not collect runs spanning a privacy boundary, even if they finish later."""
        self._mark_existing(include_unfinished=True)

    @callback
    def collect(self) -> int:
        """Keep the runs that finished since the last look. Returns how many were added."""
        if not self.enabled() or self._guest():
            self.discard_pending()
            return 0
        added = []
        for pipeline_id, run_id, events in self._debug_runs():
            if run_id in self._seen:
                continue
            try:
                row = parse_run(events)
            except Exception:  # noqa: BLE001 - Home Assistant's debug data changing shape must never break anything
                row = None
            if row is None:
                if any(str(_field(e, "type")) == "run-end" for e in events):
                    self._remember(run_id)  # finished but didn't listen: nothing to time
                continue
            row["id"] = run_id
            row["pipeline"] = pipeline_id
            self._remember(run_id)
            added.append(row)
        if not added:
            return 0
        added.sort(key=lambda r: r["time"])
        if self.runs and added[0]["time"] < self.runs[-1]["time"]:
            # Runs from different satellites can finish in another order than
            # they began. Keep the newest-by-time rows, not newest arrival.
            ordered = sorted([*self.runs, *added], key=lambda r: r["time"])
            self.runs.clear()
            self.runs.extend(ordered[-KEEP:])
        else:
            self.runs.extend(added)
        cutoff = (dt_util.utcnow() - timedelta(days=KEEP_DAYS)).isoformat()
        while self.runs and self.runs[0]["time"] < cutoff:
            self.runs.popleft()
        if self._store is not None:
            self._store.async_delay_save(lambda: {"runs": list(self.runs)}, SAVE_DELAY)
        self.hass.bus.async_fire(EVENT_VOICE_RUN, {"runs": len(added)})
        return len(added)

    def clear(self) -> None:
        self.runs.clear()
        if self._store is not None:
            self.hass.async_create_task(self._store.async_remove())

    def _name(self, entity_id: str | None) -> str:
        state = self.hass.states.get(entity_id) if entity_id else None
        name = state.name if state is not None else (entity_id or "Another device")
        return name.removesuffix(" Assist satellite").removesuffix(" assist satellite")

    def _recent(self, hours: int = 24) -> list[dict[str, Any]]:
        since = (dt_util.utcnow() - timedelta(hours=hours)).isoformat()
        return [r for r in self.runs if r["time"] >= since]

    @staticmethod
    def _miss_evidence(rows: list[dict[str, Any]]) -> dict[str, int]:
        misses = [r.get("voice_activity_reported") for r in rows if r["outcome"] == "no_words"]
        return {"activity_reported": sum(v is True for v in misses),
                "no_event_recorded": sum(v is False for v in misses),
                "unknown": sum(v is not True and v is not False for v in misses)}

    @staticmethod
    def _stats(rows: list[dict[str, Any]], slow: int) -> dict[str, Any]:
        answered = [r for r in rows if r["outcome"] == "answered"]
        waits = [r.get("wait_ms") for r in answered]
        stages = {key: _median([r.get(key) for r in answered]) for key in STAGES}
        known = {k: v for k, v in stages.items() if v is not None}
        return {
            "runs": len(rows), "answered": len(answered),
            "no_words": sum(r["outcome"] == "no_words" for r in rows),
            "miss_evidence": VoiceRuns._miss_evidence(rows),
            "errors": sum(r["outcome"] == "error" for r in rows),
            "median_ms": _median(waits), "p90_ms": _p90(waits),
            "slow": sum(isinstance(w, (int, float)) and w > slow for w in waits),
            "local": sum(bool(r.get("local")) for r in answered),
            "stages_ms": stages, "slowest_stage": max(known, key=known.get) if known else None,
        }

    def _daily_summary(self, recent: list[dict[str, Any]], slow: int) -> dict[str, Any]:
        """Share the last 24 hours of statistics between the sensor and detailed view."""
        out = self._stats(recent, slow)
        out["slow_ms"] = slow
        out["error_codes"] = dict(Counter(r["error"] for r in recent if r.get("error")))
        out["speakers"] = {}
        for sat in sorted({r.get("satellite") or "" for r in recent}):
            rows = [r for r in recent if (r.get("satellite") or "") == sat]
            stats = self._stats(rows, slow)
            out["speakers"][sat or "other"] = {"name": self._name(sat or None), "runs": stats["runs"],
                                               "no_words": stats["no_words"], "miss_evidence": stats["miss_evidence"],
                                               "median_ms": stats["median_ms"],
                                               "slow": stats["slow"], "slowest_stage": stats["slowest_stage"]}
        return out

    def summary(self) -> dict[str, Any]:
        """The last day overall and per speaker, plus the last seven days one by one. Counts and timings only."""
        if not self.enabled() or self._guest():
            return {}
        slow = self.slow_ms()
        recent = self._recent()
        out = self._daily_summary(recent, slow)
        # the runs behind the counts, newest first, so a slow or missed one can be traced
        out["slow_runs"] = [
            {"time": r["time"], "speaker": self._name(r.get("satellite")), "wait_ms": r["wait_ms"],
             "think_ms": r.get("think_ms"), "local": bool(r.get("local")),
             "ai_rounds": r.get("ai_rounds"), "tools": r.get("tools")}
            for r in reversed(recent)
            if r["outcome"] == "answered" and isinstance(r.get("wait_ms"), (int, float)) and r["wait_ms"] > slow][:LISTED]
        out["unheard_runs"] = [
            {"time": r["time"], "speaker": self._name(r.get("satellite")), "listened_ms": r.get("listened_ms"),
             "voice_activity_reported": r.get("voice_activity_reported")}
            for r in reversed(recent) if r["outcome"] == "no_words"][:LISTED]
        days = []
        today = dt_util.as_local(dt_util.utcnow()).date()
        by_day = {}
        for row in self.runs:
            if (when := dt_util.parse_datetime(row["time"])) is not None:
                by_day.setdefault(dt_util.as_local(when).date(), []).append(row)
        for back in range(KEEP_DAYS - 1, -1, -1):
            day = today - timedelta(days=back)
            stats = self._stats(by_day.get(day, []), slow)
            days.append({"day": day.isoformat(), "runs": stats["runs"], "median_ms": stats["median_ms"],
                         "no_words": stats["no_words"]})
        out["days"] = days
        return out

    def compact(self) -> dict[str, Any]:
        """What the Mind sensor carries for cards and the Sentient Dashboard."""
        if not self.enabled() or self._guest():
            return {}
        full = self._daily_summary(self._recent(), self.slow_ms())
        return {k: full[k] for k in ("runs", "no_words", "miss_evidence", "median_ms", "slow", "slow_ms", "slowest_stage")} | {
            "speakers": {k: {x: v[x] for x in ("runs", "no_words", "miss_evidence", "median_ms", "slow")} for k, v in full["speakers"].items()}}

    def issues(self) -> list[dict[str, Any]]:
        """House health: a speaker that keeps hearing nothing, or whose replies are slower than the setting."""
        if not self.enabled() or self._guest():
            return []
        out = []
        recent = self._recent()
        slow = self.slow_ms()
        for sat in sorted({r.get("satellite") for r in recent if r.get("satellite")}):
            rows = [r for r in recent if r.get("satellite") == sat]
            name = self._name(sat)
            last = rows[-MISS_WINDOW:]
            missed = sum(r["outcome"] == "no_words" for r in last)
            if missed >= MISS_MIN and missed * 2 >= len(last):
                out.append({"kind": "voice", "name": name, "entity_id": sat, "since": last[0]["time"],
                            "miss_evidence": self._miss_evidence(last),
                            "text": f"{name} heard no words in {missed} of its last {len(last)} runs: check its "
                                    "microphone, or the wake word may be going off by itself"})
                continue
            stats = self._stats(rows, slow)
            if stats["answered"] >= SLOW_MIN_RUNS and (stats["median_ms"] or 0) > slow:
                stage = STAGE_NAMES.get(stats["slowest_stage"] or "", "")
                out.append({"kind": "voice", "name": name, "entity_id": sat, "since": rows[0]["time"],
                            "text": f"Replies on {name} usually start {stats['median_ms'] / 1000:.1f} s after you stop "
                                    f"talking (the limit set is {slow / 1000:g} s)"
                                    + (f"; the slowest part is {stage}" if stage else "")})
        return out


def of(rt) -> VoiceRuns | None:
    runs = getattr(rt, "voice_runs", None)
    return runs if isinstance(runs, VoiceRuns) else None
