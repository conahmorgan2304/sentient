"""The brain: Sentient's long-term memory and learning, in one place.

It owns the database (``db.py``) and runs:

* the **house ledger** — every change and its cause (``ledger.py``);
* **expectations** — what's usual when, and how surprising each change is (``expectations.py``);
* **unexplained changes** — an important device changing with nothing in Home Assistant behind it, said once
  and linked when it keeps happening ("the third day this week, always around 11am"); a repeat that isn't said is
  noted on the timeline once a day, not every time it's used;
* **reactions** — Sentient's own changes switched straight back count against it, remarks acted on count for it;
* **beliefs** — claims formed from the ledger and tested every night (``beliefs.py``);
* **case memory** — an AI job identical to a recent one reuses its answer instead of another call;
* **voice speed** — notices when a speaker takes far longer to hear you than you took to speak;
* **situations** — a few plain lines of what's going on now, for the voice;
* copies of facts, conversations and the timeline, kept a year and searchable.

Everything except case memory works without AI. Each part has its own switch (Settings → Memory & learning).
"""
from __future__ import annotations

from datetime import datetime, timedelta
import asyncio
import hashlib
import json
import logging
from typing import Any, Callable, Coroutine

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_time_change, async_track_time_interval
from homeassistant.util import dt as dt_util

from .beliefs import CONF_BELIEFS, Beliefs, day_bounds, find_by_itself
from .db import LEDGER_DAYS, MEMORY_DAYS, Database
from .expectations import BURST_SECONDS, CONF_EXPECTATIONS, DEAD, Expectations, async_warm_up, information
from .ledger import CONF_LEDGER, CAUSE_WORDS, Ledger, describe, resolve_entities

_LOGGER = logging.getLogger(__name__)

CONF_UNEXPLAINED = "unexplained_changes"
UP_MINUTES = 10  # someone moved inside this recently: a device changed "by itself" was most likely changed by them
CONF_UNEXPLAINED_ENTITIES = "unexplained_entities"
CONF_SURPRISE_GATING = "surprise_gating"  # off / watch / on
CONF_REACTIONS = "learn_reactions"
CONF_CASES = "ai_case_memory"
CONF_VOICE_SPEED = "voice_speed_watchdog"
CONF_VOICE_RESTART = "voice_speed_restart"
CONF_SITUATIONS = "situations"
DEFAULTS = {CONF_LEDGER: True, CONF_EXPECTATIONS: True, CONF_UNEXPLAINED: True, CONF_SURPRISE_GATING: "watch",
            CONF_REACTIONS: True, CONF_CASES: True, CONF_VOICE_SPEED: True, CONF_VOICE_RESTART: False,
            CONF_SITUATIONS: True, CONF_BELIEFS: True}
# devices whose unexplained changes matter by default (when none are chosen in Settings)
# things a person switches: putting one straight back after Sentient changed it is a reaction
TOGGLES = ("light", "switch", "fan", "cover", "climate", "humidifier", "input_boolean", "valve", "lock", "water_heater")
# things that are controlled (not sensors): one changing with nothing in Home Assistant behind it is worth counting
CONTROLLED = TOGGLES + ("media_player", "vacuum", "alarm_control_panel", "siren", "lawn_mower")
IMPORTANT_DOMAINS = ("climate", "water_heater", "valve")  # locks, doors and gates are used by hand: chosen, not default
UNEXPLAINED_GAP = 1800  # one mention per device per half hour
REVERT_SECONDS = 60  # 'straight back': longer is more likely someone leaving the room
REVERT_NOTE_SECONDS = 600  # the same thing put back again within this is one reaction, not several (a tablet resetting itself)
ACTED_SECONDS = 600
TOGETHER_SECONDS = 5  # things switched within this of each other are one act: a group and its lights, or a round of the house
ROUND_THINGS, ROUND_ROOMS = 3, 2  # this many things in this many rooms switched off at once: going to bed or out, not a complaint
# what a person does, for the prediction score (binary sensors count only as doors and windows)
SCORED_DOMAINS = ("light", "switch", "fan", "cover", "climate", "lock", "input_boolean", "humidifier", "water_heater",
                  "valve", "vacuum", "alarm_control_panel", "lawn_mower", "person")
OPENINGS = ("door", "garage_door", "opening", "window")
OUTCOMES_VERSION = 4  # raised when the reaction tally was being filled by something that wasn't a reaction
GATING_WATCH_DAYS = 7
GATING_WORTH = 20  # calls a week before it's worth suggesting
GATING_QUIET_SHARE = 0.95  # of would-skip changes the AI was asked about anyway, it stayed quiet at least this often
GATING_MIN_SAMPLES = 50  # ... over at least this many, before it suggests switching on
GATING_SAMPLE_EVERY = 20  # when on, one would-skip change in this many still goes to the AI, to check
GATING_SAMPLE_DAYS = 14
GATING_SAMPLE_MIN = 10  # samples in a fortnight before their speak rate is trusted
GATING_SAMPLE_SPEAK_LIMIT = 0.10  # samples the AI wanted to speak about: above this, back to watching
CASE_HOURS = 6
CASE_MAX = 200
# jobs whose answer only depends on what they're given: wording a remark, reading a manual or recipe, translating
CASE_TASKS = ("Sentient: worth saying?", "sentient manual", "sentient recipe", "Sentient: find ", "Sentient: speech language")
VOICE_GRACE = 20.0  # seconds of listening that are never called slow (people pause before speaking)
VOICE_RESTART_WAIT = 60


def _local(ts: float) -> datetime:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


def _clock(ts: float) -> str:
    return _local(ts).strftime("%H:%M")


def _hour_words(hour: int) -> str:
    return f"{12 if hour % 12 == 0 else hour % 12}{'am' if hour < 12 else 'pm'}"


def ordinal(n: int) -> str:
    return {2: "second", 3: "third", 4: "fourth", 5: "fifth"}.get(n, f"{n}th")


class Brain:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any],
                 db_path: str | None = None) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._entry_id = entry_id
        self.db = Database(hass, entry_id, db_path)
        self.ledger: Ledger | None = None
        self.expect = Expectations()
        self.beliefs = Beliefs(self.db)
        self.outcomes: dict[str, list[float]] = {"good": [], "bad": []}  # timestamps
        self.cases: dict[str, dict[str, Any]] = {}
        self.counters: dict[str, dict[str, int]] = {}  # day -> {ai_saved, gated, local}
        self.voice: dict[str, dict[str, Any]] = {}  # satellite -> {listening_since, samples[], warned}
        from .situations import SituationBook

        self.book = SituationBook(hass, lambda: self.options, rt_getter)  # ongoing situations with a start and an end
        self._said_unexplained: dict[str, float] = {}
        self._noted_day: dict[str, Any] = {}  # entity -> the day an unsaid repeat was last noted
        self._reverted: dict[str, float] = {}  # entity -> when a change of ours was last seen put straight back
        self._maybe: list[dict[str, Any]] = []  # changes of ours put straight back, waiting to see what went with them
        self._remarks: list[tuple[float, list[str]]] = []
        self._unsubs: list[Callable[[], None]] = []
        self.started = False
        self.warming = False
        self._jobs: set[asyncio.Task[Any]] = set()
        self._warm_task: Any = None
        self._generation = 0
        from .storage import RecoveryStore

        # forgotten periods not yet deleted from the database: kept on disk until they are
        self._forget_store: Any = RecoveryStore(hass, 1, f"sentient.{entry_id}.forget", atomic_writes=True)
        self._forget_pending: list[tuple[float, float]] = []
        self._forget_lock = asyncio.Lock()  # serialise durable registration, deletion and completion

    # ----- settings ---------------------------------------------------------------------------
    def on(self, key: str) -> bool:
        value = self.options.get(key, DEFAULTS.get(key))
        return value not in (False, None, "off")

    @property
    def gating(self) -> str:
        return str(self.options.get(CONF_SURPRISE_GATING, DEFAULTS[CONF_SURPRISE_GATING]) or "off")

    # ----- start and stop ---------------------------------------------------------------------
    @callback
    def _background(self, work: Coroutine[Any, Any, Any], name: str) -> None:
        """Keep database work tied to this instance, including callbacks already queued."""
        if not self.started:
            work.close()
            return
        task = self.hass.async_create_background_task(work, name)
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)

    async def async_start(self) -> None:
        await self.db.async_open()
        # a forget that was interrupted (Home Assistant stopped part-way) is finished before anything else is written
        unfinished = ((await self._forget_store.async_load()) or {}).get("pending") or []
        for start, end in unfinished:
            self.db.forget_window(float(start), float(end))
            self._forget_pending.append((float(start), float(end)))
        if self._forget_pending:
            # A crash may occur immediately after the durable intent is saved,
            # before the ordinary conversation stores have been cleared.
            # Replay that original bounded interval as well as SQLite deletion.
            from .privacy import async_flush_forgotten, async_load_dormant_records, forget_recent

            rt = self._rt()
            try:
                if rt is not None:
                    await async_load_dormant_records(rt)
                    for start, end in list(self._forget_pending):
                        forget_recent(rt, (end - start) / 3600, _registered=True,
                                      _since=dt_util.utc_from_timestamp(start), _until=end)
                    await async_flush_forgotten(rt)
                await self.async_finish_forget()
            except Exception:  # noqa: BLE001 - never stop the brain: the period stays blocked and is retried next start
                _LOGGER.warning("Sentient couldn't finish forgetting an interrupted period yet; it will try again at the "
                                "next start, and nothing from that period can be saved meanwhile", exc_info=True)
                if rt is not None and getattr(rt, "timeline", None) is not None:
                    rt.timeline.add("health", "An interrupted 'forget' couldn't be finished yet; it will finish at the next "
                                    "restart, and nothing from that period can be saved meanwhile.", "privacy")
        saved = await self.db.call(lambda c: {k: self.db.get_kv(c, k) for k in ("expectations", "outcomes", "cases", "counters")})
        self.expect.load(saved.get("expectations"))
        for start, end in unfinished:
            self.expect.forward_openings.forget(float(start), float(end))
        self.outcomes = saved.get("outcomes") or {"good": [], "bad": []}
        if (self.outcomes.get("v") or 0) < OUTCOMES_VERSION:
            # 1.5.0 counted a script finishing as being "put straight back", and up to 1.44.3 a device coming back
            # online after Sentient changed it was counted too; before 1.97.0 so was a switch or screen changing
            # itself back, and a yes never counted: start the tally again
            self.outcomes = {"good": [], "bad": [], "v": OUTCOMES_VERSION}
        # Earlier releases could save a backup reply under the primary
        # request key. Entries without a dispatch-source marker cannot be
        # recovered safely. Leave all other learning and verified cases intact.
        saved_cases = saved.get("cases")
        self.cases = ({key: row for key, row in saved_cases.items()
                       if isinstance(row, dict) and "source" in row}
                      if isinstance(saved_cases, dict) else {})
        self.counters = saved.get("counters") or {}
        rt = self._rt()
        if self.db.recovered and rt is not None:
            rt.timeline.add("health", "Sentient's memory database was damaged, so a fresh one was started. The old one is kept "
                            "beside it for inspection; facts and settings are unaffected.", self.db.recovered)
        self.ledger = Ledger(self.hass, self.db, getattr(rt, "own", None))
        self.ledger.score = self._score
        self.ledger.hooks.append(self._after_change)
        self.started = True
        await self.async_apply()
        self._unsubs += [
            async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=30),
            async_track_time_change(self.hass, self._nightly, hour=4, minute=40, second=0),
            async_track_time_interval(self.hass, self._every_ten, timedelta(minutes=10)),
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._satellite, event_filter=self._is_satellite),
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._opening_forecast_change,
                                       event_filter=self._is_pending_opening),
        ]
        from .const import EVENT_MODE_CHANGED, EVENT_NOTICED
        from .timeline import EVENT_TIMELINE

        self._unsubs.append(self.hass.bus.async_listen(EVENT_MODE_CHANGED, self._opening_forecast_mode))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_NOTICED, self._noticed))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_TIMELINE, self._timeline))
        self._background(self.async_sync_memories(), "sentient memory copy")

    async def async_apply(self) -> None:
        """Start or stop parts to match the settings."""
        if not self.started or self.ledger is None:
            return
        if self.on(CONF_LEDGER):
            await self.ledger.async_start()
        elif self.ledger.enabled:
            await self.ledger.async_stop()
        if not self._opening_forecasts_enabled():
            self.expect.forward_openings.pause()
        if self.on(CONF_EXPECTATIONS) and not self.expect.warmed and not self.warming:
            from homeassistant.helpers.start import async_at_started

            self.warming = True
            generation = self._generation

            @callback
            def _go(_hass: HomeAssistant) -> None:
                # only once every integration has loaded, or most devices wouldn't exist yet to be learned
                if generation == self._generation and self.started:
                    self._warm_task = self.hass.async_create_background_task(self._warm(generation), "sentient expectations warm-up")

            self._unsubs.append(async_at_started(self.hass, _go))
        elif not self.on(CONF_EXPECTATIONS):
            self._cancel_warm()

    def _cancel_warm(self) -> None:
        self._generation += 1  # anything still warming up is thrown away
        if self._warm_task is not None and not self._warm_task.done():
            self._warm_task.cancel()
        self._warm_task = None
        self.warming = False

    async def _warm(self, generation: int) -> None:
        """Learn the past into a separate model, then add it in, only if nothing was cleared or stopped meanwhile.
        History ends where the warm-up began, and live changes from then on are counted live, so nothing is counted twice."""
        try:
            past = Expectations()
            learned = await async_warm_up(self.hass, past)
            if generation != self._generation or not self.started or not self.on(CONF_EXPECTATIONS):
                return
            self.expect.merge(past)
            _LOGGER.debug("Expectations learned %s past changes", learned)
            await self.async_save()
        finally:
            if generation == self._generation:
                self.warming = False

    async def async_stop(self) -> None:
        was_started, self.started = self.started, False
        self._cancel_warm()
        self.voice.clear()
        self.expect.forward_openings.pause()
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        # An unfinished tick can otherwise issue another write after the final close.
        for task in self._jobs:
            task.cancel()
        if self._jobs:
            await asyncio.gather(*self._jobs, return_exceptions=True)
        if self.ledger is not None and self.ledger.enabled:
            await self.ledger.async_stop()
        if was_started:
            try:
                await self.async_save()
            finally:
                await self.hass.async_add_executor_job(self.db.close)

    async def async_save(self) -> None:
        # serialised here, in the event loop, so nothing changes underneath while the database thread writes it
        data = {k: json.dumps(v, default=str) for k, v in (("expectations", self.expect.dump()), ("outcomes", self.outcomes),
                                                          ("cases", self.cases), ("counters", self.counters))}
        await self.db.call(lambda c: [self.db.set_kv_text(c, k, v) for k, v in data.items()])

    async def async_prepare_forget(self, since: datetime) -> tuple[float, float]:
        """Persist a privacy deletion before touching any of the source stores.

        Call while holding _forget_lock. An interrupted operation is replayed on
        restart, even if Home Assistant stops immediately after this returns.
        """
        start, end = since.timestamp(), dt_util.utcnow().timestamp()
        pending = [*self._forget_pending, (start, end)]
        await self._forget_store.async_save({"pending": pending})
        self._forget_pending = pending
        self.db.forget_window(start, end)
        return start, end

    def forget_since(self, since: datetime, *, registered: bool = False, until: float | None = None) -> int:
        """'Forget the last N hours', the part that can't wait: the period is refused by every database write from now
        on, and changes still waiting to be saved are dropped. The database deletion itself is ``async_finish_forget``,
        which the caller awaits before saying it's done. (Expectations keep only counts, not records.)"""
        start, end = since.timestamp(), until if until is not None else dt_util.utcnow().timestamp()
        if not registered:
            # Legacy in-memory entry point. User-facing forgetting must call
            # async_prepare_forget first to guarantee restart recovery.
            self.db.forget_window(start, end)
            self._forget_pending.append((start, end))
        dropped = 0
        if self.ledger is not None:
            before = len(self.ledger._buffer)
            self.ledger._buffer = [r for r in self.ledger._buffer if not start <= r["ts"] <= end]
            dropped = before - len(self.ledger._buffer)
            for row in [r for r in self.ledger.recent if start <= r["ts"] <= end]:
                self.ledger.recent.remove(row)
        self._remarks = [(t, e) for t, e in self._remarks if t < start]
        self.expect.forward_openings.forget(start, end)
        return dropped

    async def async_finish_forget(self) -> dict[str, Any]:
        """Delete every pending forgotten period from the database, recorded first so a restart part-way finishes
        the job (see ``async_start``). Raises if the database couldn't be cleared."""
        pending = list(self._forget_pending)
        if not pending:
            return {}
        await self._forget_store.async_save({"pending": pending})
        gone: dict[str, int] = {}
        for start, end in pending:
            for key, n in (await self.db.call(lambda c, a=start, b=end: self.db.forget_since(c, a, b))).items():
                gone[key] = gone.get(key, 0) + n
        # The live memory store was loaded before Brain started. A forget
        # request also removes facts from that store, but its SQLite copies
        # previously survived until the next ten-minute sync. Reconcile
        # while the durable forget intent is still pending so a failed
        # database write will be retried after restart.
        runtime = self._rt()
        memory = getattr(runtime, "memory", None) if runtime is not None else None
        if memory is not None:
            items = memory.items
            live_refs = {str(m.id) for m in (items() if callable(items) else items)}
            gone["facts"] = await self.db.call(
                lambda c: self.db.reconcile_fact_copies(c, live_refs))
        await self.db.call(lambda c: self.db.set_kv_text(c, "cases", "{}"))
        remaining = [window for window in self._forget_pending if window not in pending]
        await self._forget_store.async_save({"pending": remaining})
        self._forget_pending = remaining
        return gone

    async def async_clear(self, what: str) -> None:
        """'ledger' (every recorded change) or 'learning' (expectations, beliefs, outcomes, cases)."""
        if what in ("ledger", "all") and self.ledger is not None:
            # everything up to now is gone, including what's waiting to be written or being written right now
            self.db.forget_window(0, dt_util.utcnow().timestamp(), "ledger")
            self.ledger._buffer = []
            self.ledger._last_number.clear()
        outcome_store = None
        if what in ("learning", "all"):
            rt = self._rt()
            if (rules := getattr(rt, "rules", None)) is not None and rules.outcomes.forget():
                outcome_store = rt.timeline._store
            self._cancel_warm()
            self.expect = Expectations()
            self.expect.warmed = True  # cleared on purpose: don't refill it from history
            self.outcomes, self.cases, self.counters = {"good": [], "bad": [], "v": OUTCOMES_VERSION}, {}, {}
        if self.ledger is not None and what in ("ledger", "all"):
            self.ledger.recent.clear()
        await self.db.call(lambda c: self.db.clear(c, what))
        if outcome_store is not None:
            from .storage import async_flush_pending

            await async_flush_pending([outcome_store])

    # ----- forward contact forecasts ----------------------------------------------------------
    def _opening_forecasts_enabled(self) -> bool:
        speech = getattr(self._rt(), "speech", None)
        return bool(self.started and self.hass.is_running and self.ledger and self.ledger.enabled
                    and self.on(CONF_EXPECTATIONS) and not getattr(speech, "guest_mode", False))

    @callback
    def _opening_forecast_mode(self, event: Event) -> None:
        if event.data.get("guest_mode"):
            self.expect.forward_openings.pause()

    @callback
    def _is_pending_opening(self, data: Any) -> bool:
        return data.get("entity_id") in self.expect.forward_openings.pending

    @callback
    def _opening_forecast_change(self, event: Event) -> None:
        if not self._opening_forecasts_enabled():
            self.expect.forward_openings.pause()
            return
        self.expect.forward_openings.observe(self.hass, event.data["entity_id"], event.data.get("old_state"),
                                             event.data.get("new_state"), event.time_fired.timestamp())

    # ----- every change -----------------------------------------------------------------------
    def _score(self, row: dict[str, Any]) -> float | None:
        if not self.on(CONF_EXPECTATIONS) or self.ledger is None:
            return None
        before = self.ledger.recent_rows(row["ts"] - 120)
        return self.expect.observe(row, before, scored=self._household(row))

    def _household(self, row: dict[str, Any]) -> bool:
        """Something the household did, so it counts towards the prediction score (everything is still learned from).

        Not Home Assistant's automations or Sentient's own changes (they run to a timetable), not settings or
        diagnostics, not motion, speakers or phones (they never stop), only what a person does: lights, switches,
        the heating, doors and windows, comings and goings."""
        if row.get("cause") in ("sentient", "home_assistant"):
            return False
        domain = row.get("domain")
        if domain == "binary_sensor":
            st = self.hass.states.get(row["entity"])
            if st is None or st.attributes.get("device_class") not in OPENINGS:
                return False
        elif domain not in SCORED_DOMAINS:
            return False
        entry = er.async_get(self.hass).async_get(row["entity"])
        return entry is None or entry.entity_category is None

    @callback
    def _after_change(self, row: dict[str, Any]) -> None:
        if self.on(CONF_UNEXPLAINED) and row["cause"] == "device" and self._important(row["entity"]):
            self._background(self._unexplained(row), "sentient unexplained change")
        if self.on(CONF_REACTIONS):
            self._reaction(row)
        if ((row.get("surprise") or 0) >= 0.6 and row["domain"] == "binary_sensor" and self.ledger is not None
                and row.get("reported") is True and row["old"] == "off" and row["new"] == "on"):
            st = self.hass.states.get(row["entity"])
            if st is not None and st.attributes.get("device_class") in ("door", "garage_door", "opening", "window"):
                missing = self.expect.broken_sequence(row, self.ledger.recent_rows(row["ts"] - 120))
                if missing and (rt := self._rt()) is not None:
                    first = missing.split("=")[0]
                    first_name = self.hass.states.get(first).name if self.hass.states.get(first) else first
                    rt.timeline.add("noticed", f"{row.get('name')} reported opening, with no matching {first_name} change recorded "
                                    "in the previous two minutes. This is unusual for this time.",
                                    "broken routine", entity_id=row["entity"],
                                    decision={"kind": "broken_sequence", "usual_first": missing, "surprise": row["surprise"], "ai_used": False})

    def _important(self, entity_id: str) -> bool:
        chosen = self.options.get(CONF_UNEXPLAINED_ENTITIES) or []
        if chosen:
            return entity_id in chosen
        return entity_id.split(".", 1)[0] in IMPORTANT_DOMAINS

    async def _unexplained(self, row: dict[str, Any]) -> None:
        if row["old"] in ("unavailable", "unknown") or row["new"] in ("unavailable", "unknown"):
            return
        last = self._said_unexplained.get(row["entity"], 0)
        if row["ts"] - last < UNEXPLAINED_GAP:
            return
        self._said_unexplained[row["entity"]] = row["ts"]  # reserved now, so a quick second change can't also be said
        week = row["ts"] - 7 * 86400
        earlier = await self.db.call(lambda c: self.db.changes(c, entities=[row["entity"]], since=week,
                                                              causes=["device"], limit=200))
        hour = _local(row["ts"]).hour
        same = {(_local(r["ts"]).date()) for r in earlier if r["new"] == row["new"]
                and min((_local(r["ts"]).hour - hour) % 24, (hour - _local(r["ts"]).hour) % 24) <= 1}
        same.add(_local(row["ts"]).date())
        surprise = row.get("surprise")
        speak = surprise is not None and surprise >= 0.6  # only said when it's unusual for the time
        if not speak and len(same) < 2:
            self._said_unexplained[row["entity"]] = last  # nothing said: free the slot again
            return  # usual, or still learning this device, and not a repeat: the ledger has it, nothing to say
        text = (f"{row.get('name') or row['entity']} went from {row['old']} to {row['new']} at {_clock(row['ts'])}, "
                "and nothing in Home Assistant did it — the device itself, its app, or someone at it.")
        if len(same) >= 3:  # two days aren't "always"
            text += f" That's the {ordinal(len(same))} day this week, always around {_hour_words(hour)}."
        rt = self._rt()
        if rt is None:
            return
        evidence = [describe(row)]
        if speak and self._someone_up(rt):
            # someone was up and moving a few minutes ago: almost certainly a person at the heater or the kettle,
            # who doesn't need telling (live 13 Nov: three phone alerts for things done by hand in the evening)
            speak = False
            evidence.append(f"someone was moving about in the house in the {UP_MINUTES} minutes before")
        # said (unusual for the time) it's house health and reaches phones; a repeat that's becoming usual (a kettle
        # switching itself off around the same time each day) is only noted on the timeline
        today = _local(row["ts"]).date()
        if not speak and self._noted_day.get(row["entity"]) == today:
            return  # already noted today (live 14 Nov: the kettle noted four times in an afternoon of tea)
        self._noted_day[row["entity"]] = today
        rt.timeline.add("health" if speak else "noticed", text, "unexplained change", entity_id=row["entity"],
                        decision={"kind": "unexplained_change", "evidence": evidence,
                                  "surprise": surprise, "repeats": len(same), "ai_used": False})
        if not speak:
            return  # a repeat that's becoming usual: on the timeline, not said
        from .reasons import because

        with because("it changed with nothing in Home Assistant behind it"):
            await rt.speech.async_say(text, "normal", None, source="unexplained")

    def _someone_up(self, rt: Any) -> bool:
        """The house isn't asleep and someone moved inside it in the last few minutes."""
        from .presence import moved_recently

        if getattr(getattr(rt, "sleep", None), "asleep", False):
            return False
        return moved_recently(self.hass, getattr(rt, "options", None) or self.options, UP_MINUTES)

    def _reaction(self, row: dict[str, Any]) -> None:
        """Sentient's change switched straight back = bad; a remark followed by a person acting = good."""
        if self.ledger is None or row["cause"] == "sentient" or row["domain"] not in TOGGLES:
            return  # scripts, scenes, buttons and the like switch themselves back: that's not a reaction
        if row["old"] in DEAD or row["new"] in DEAD:
            # 9 Dec (live): a tablet screen Sentient had just changed dropped off the network and came back "on";
            # 68 of those were counted as "put straight back" and none was a person
            return
        # with nothing in Home Assistant behind it, only a light is taken to be someone at its switch: a kettle clicks
        # off and a tablet dims its screen by themselves
        by_someone = row["cause"] != "home_assistant" and (row["cause"] != "device" or row["domain"] == "light")
        now = row["ts"]
        for prev in reversed(self.ledger.recent_rows(now - REVERT_SECONDS, row["entity"])[:-1]):
            if prev["old"] in DEAD or prev["new"] in DEAD:
                break  # it went offline in between: what came back is the device, not someone undoing it
            if prev["cause"] == "sentient" and prev["old"] == row["new"] and by_someone:
                # an automation or script restoring things (a camera alert putting the screen back) isn't a reaction
                if now - self._reverted.get(row["entity"], -REVERT_NOTE_SECONDS) < REVERT_NOTE_SECONDS:
                    break  # it keeps putting itself back (a tablet's own screen settings): learnt from once, not every time
                self._reverted[row["entity"]] = now
                self._maybe = [m for m in self._maybe if now - m["ts"] < REVERT_SECONDS] + [row]

                @callback
                def _settled(_now: datetime, row: dict[str, Any] = row) -> None:
                    if cancel in self._unsubs:
                        self._unsubs.remove(cancel)
                    self._put_back(row)

                cancel = async_call_later(self.hass, TOGETHER_SECONDS + 1, _settled)
                self._unsubs.append(cancel)
                break
        if row["cause"] in ("person", "voice", "device"):
            for when, entities in self._remarks:
                if 0 <= now - when <= ACTED_SECONDS and row["entity"] in entities:
                    self.outcomes["good"].append(now)
                    self._remarks.remove((when, entities))
                    break
        self._trim_outcomes()

    def _members(self, entity_id: str) -> list[str]:
        st = self.hass.states.get(entity_id)
        members = st.attributes.get("entity_id") if st is not None else None
        return list(members) if isinstance(members, (list, tuple, set)) else []

    def _put_back(self, row: dict[str, Any]) -> None:
        """A few seconds on: was it about this one thing, or part of something bigger? 24 Dec, live: one light group counted
        once for itself and again for each bulb, and switching off at bedtime counted as disliking every light."""
        from .presence import area_of

        def near(other: dict[str, Any]) -> bool:
            return abs(other["ts"] - row["ts"]) <= TOGETHER_SECONDS

        if self.ledger is None:
            return
        if row["new"] == "off":
            off = {r["entity"] for r in self.ledger.recent_rows(row["ts"] - TOGETHER_SECONDS)
                   if near(r) and r["new"] == "off" and r["domain"] in TOGGLES and r["cause"] != "sentient"}
            things = {e for e in off if not self._members(e)}
            if len(things) >= ROUND_THINGS and len({a for e in things if (a := area_of(self.hass, e))}) >= ROUND_ROOMS:
                return
        # a light group and its lights, or the lights of one room, are one reaction: the group's, else the first one's
        area = area_of(self.hass, row["entity"])
        same = [m for m in self._maybe if near(m) and m["new"] == row["new"] and (
            m["entity"] == row["entity"] or row["entity"] in self._members(m["entity"])
            or m["entity"] in self._members(row["entity"])
            or (area is not None and row["domain"] == m["domain"] == "light" and area_of(self.hass, m["entity"]) == area))]
        if same and min(same, key=lambda m: (not self._members(m["entity"]), m["ts"], m["entity"]))["entity"] != row["entity"]:
            return
        self.outcomes["bad"].append(row["ts"])
        rt = self._rt()
        if rt is not None and getattr(rt, "feedback", None) is not None:
            rt.feedback.record(row["entity"], 0.5, "switched straight back after Sentient changed it", kind="offers")
            rt.timeline.add("mind", f"Noted: {row.get('name') or row['entity']} was put back straight after I changed it.",
                            "learning from reactions", entity_id=row["entity"])
        self._trim_outcomes()

    def went_well(self) -> None:
        """Someone said yes to what it offered."""
        self.outcomes["good"].append(dt_util.utcnow().timestamp())
        self._trim_outcomes()

    def _trim_outcomes(self) -> None:
        cutoff = dt_util.utcnow().timestamp() - 30 * 86400
        self.outcomes = {k: ([t for t in v if t >= cutoff] if isinstance(v, list) else v) for k, v in self.outcomes.items()}

    @callback
    def _noticed(self, event: Event) -> None:
        if str(event.data.get("result", "")).startswith("spoken") or event.data.get("result") == "spoke":
            self._remarks = [(t, e) for t, e in self._remarks if dt_util.utcnow().timestamp() - t < ACTED_SECONDS]
            entities = event.data.get("attributed_entities", event.data.get("entities")) or []
            if entities or "attributed_entities" not in event.data:
                self._remarks.append((dt_util.utcnow().timestamp(), list(entities)))

    # ----- surprise for other features --------------------------------------------------------
    def surprise_now(self, entity_id: str, state: Any) -> float | None:
        if not self.on(CONF_EXPECTATIONS):
            return None
        st = self.hass.states.get(entity_id)
        row = {"entity": entity_id, "new": str(state), "old": "", "ts": dt_util.utcnow().timestamp(),
               "domain": entity_id.split(".", 1)[0]}
        if st is not None and str(state) == st.state:
            row["ts"] = st.last_changed.timestamp()
        return self.expect.surprise(row)

    def usual_now(self, changes: list[tuple[str, Any]]) -> bool | None:
        """True when every change is usual for this time (None while still learning any of them)."""
        scores = [self.surprise_now(e, s) for e, s in changes]
        if not scores or any(s is None for s in scores):
            return None
        return all(s < 0.3 for s in scores)

    def gate_remark(self, record: dict[str, Any], changes: list[tuple[str, Any]]) -> bool:
        """Surprise gating for remarks: True = skip asking the AI. In watch mode only notes what it would do."""
        mode = self.gating
        if mode == "off" or not self.on(CONF_EXPECTATIONS):
            return False
        usual = self.usual_now(changes)
        self.count("gate_considered")
        if usual is not True:
            self.count("gate_insufficient_history" if usual is None else "gate_not_usual")
            return False
        self.count("gate_eligible")
        if mode == "watch":
            record["would_skip"] = "usual for this time"
            self.count("would_gate")
            return False
        meta = self.counters.setdefault("_meta", {})
        meta["gate_seen"] = int(meta.get("gate_seen", 0)) + 1
        if meta["gate_seen"] % GATING_SAMPLE_EVERY == 0:
            record["gate_sample"] = True  # asked anyway, to check that skipping the usual still holds
            self.count("gate_sample")
            return False
        record["result"] = "skipped: usual for this time"
        self.count("gated")
        return True

    def gate_outcome(self, record: dict[str, Any], spoke: bool | None) -> None:
        """What the AI made of a change gating would have skipped (watch) or a sample (on): the evidence for both."""
        if spoke is None:
            if record.get("would_skip") or record.get("gate_sample"):
                self.count("gate_unverified_result")
            return
        if record.get("would_skip"):
            self.count("would_gate_spoke" if spoke else "would_gate_quiet")
        if record.get("gate_sample"):
            self.count("sample_spoke" if spoke else "sample_quiet")
            self._check_samples()

    def _sum(self, keys: tuple[str, ...], days: int | None = None) -> int:
        kept = sorted(k for k in self.counters if k[:1].isdigit())
        if days is not None:
            since = (dt_util.now().date() - timedelta(days=days - 1)).isoformat()
            kept = [d for d in kept if d >= since]
        return sum(self.counters[d].get(k, 0) for d in kept for k in keys)

    def answered_by(self, days: int = 7) -> dict[str, Any]:
        """Who answered over the last week: voice turns by Sentient's own rules, the main agent or the backup;
        background jobs by the usual AI or the stronger one. Counts only, never what was asked."""
        turns = {k: self._sum((f"turn_{k}",), days) for k in ("rules", "main", "backup")}
        jobs = {k: self._sum((f"job_{k}",), days) for k in ("usual", "strong")}
        return {"days": days, "turns": turns, "jobs": jobs}

    def gating_evidence(self) -> dict[str, Any]:
        """Watch mode: of the changes it would have skipped, how often the AI stayed quiet anyway (all days kept)."""
        quiet, spoke = self._sum(("would_gate_quiet",)), self._sum(("would_gate_spoke",))
        s_quiet = self._sum(("sample_quiet",), GATING_SAMPLE_DAYS)
        s_spoke = self._sum(("sample_spoke",), GATING_SAMPLE_DAYS)
        reasons = {key: self._sum((counter,), GATING_WATCH_DAYS)
                   for key, counter in (("considered", "gate_considered"),
                                        ("insufficient_history", "gate_insufficient_history"),
                                        ("not_usual", "gate_not_usual"), ("eligible", "gate_eligible"),
                                        ("unverified_result", "gate_unverified_result"))}
        return {"quiet": quiet, "spoke": spoke, "reasons": reasons, "reason_days": GATING_WATCH_DAYS,
                "quiet_percent": round(100 * quiet / (quiet + spoke)) if quiet + spoke else None,
                "samples": s_quiet + s_spoke,
                "sample_speak_percent": round(100 * s_spoke / (s_quiet + s_spoke)) if s_quiet + s_spoke else None}

    def _check_samples(self) -> None:
        """Switched on, but the samples show the AI often wanted to say something: back to watching, and say why."""
        if self.gating != "on":
            return
        quiet = self._sum(("sample_quiet",), GATING_SAMPLE_DAYS)
        spoke = self._sum(("sample_spoke",), GATING_SAMPLE_DAYS)
        if quiet + spoke < GATING_SAMPLE_MIN or spoke / (quiet + spoke) <= GATING_SAMPLE_SPEAK_LIMIT:
            return
        entry = self.hass.config_entries.async_get_entry(self._entry_id)
        if entry is None:
            return
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("mind", f"Back to only watching before skipping remarks: of {quiet + spoke} usual changes "
                            f"I checked with the AI anyway, it wanted to say something about {spoke}",
                            "skipping the usual was missing things", decision={"kind": "gating_back_to_watch", "ai_used": False})
        self.hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_SURPRISE_GATING: "watch"})

    def count(self, what: str) -> None:
        day = dt_util.now().date().isoformat()
        self.counters.setdefault(day, {})
        self.counters[day][what] = self.counters[day].get(what, 0) + 1
        days = sorted(k for k in self.counters if k[:1].isdigit())
        for key in days[:-60]:
            self.counters.pop(key, None)

    # ----- case memory ------------------------------------------------------------------------
    @staticmethod
    def case_key(data: dict[str, Any]) -> str | None:
        if data.get("attachments"):
            return None  # pictures and clips are never the same twice
        if data.get("task_name") == "Sentient: worth saying?" and "topic_id" in (data.get("structure") or {}):
            return None  # a grouped choice is valid only for its own batch; never cache it
        if not str(data.get("task_name") or "").startswith(CASE_TASKS):
            return None  # looks ahead, reflections, camera checks and the like are always asked afresh
        body = {k: data.get(k) for k in ("task_name", "instructions", "structure", "entity_id")}
        return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()

    def case_get(self, data: dict[str, Any]) -> dict[str, Any] | None:
        if not self.on(CONF_CASES) or (key := self.case_key(data)) is None:
            return None
        case = self.cases.get(key)
        if (not isinstance(case, dict) or "source" not in case
                or case["source"] != data.get("entity_id")):
            self.cases.pop(key, None)
            return None
        if dt_util.utcnow().timestamp() - case["ts"] > CASE_HOURS * 3600:
            return None
        self.count("ai_saved")
        return case["response"]

    def case_put(self, data: dict[str, Any], response: dict[str, Any] | None) -> None:
        if not self.on(CONF_CASES) or not response or (key := self.case_key(data)) is None:
            return
        self.cases[key] = {"ts": dt_util.utcnow().timestamp(), "source": data.get("entity_id"), "response": response}
        if len(self.cases) > CASE_MAX:
            for old in sorted(self.cases, key=lambda k: self.cases[k]["ts"])[: len(self.cases) - CASE_MAX]:
                self.cases.pop(old, None)

    def case_clear(self) -> None:
        self.cases.clear()

    # ----- voice speed ------------------------------------------------------------------------
    @staticmethod
    @callback
    def _is_satellite(data: Any) -> bool:
        return str(data.get("entity_id", "")).startswith("assist_satellite.")

    @callback
    def _satellite(self, event: Event) -> None:
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if new is None:
            self.voice.pop(event.data.get("entity_id"), None)
            return
        if old is not None and old.state == new.state:
            return
        info = self.voice.setdefault(new.entity_id, {"samples": [], "warned": 0.0})
        info.pop("heard_after", None)
        started = info.pop("listening_since", None)
        if new.state == "listening":
            info["listening_since"] = new.last_changed.timestamp()
        elif new.state == "processing" and old is not None and old.state == "listening" and started is not None:
            info["heard_after"] = max(0, new.last_changed.timestamp() - started)
        if new.state == "idle" and (restart := info.pop("restart_when_idle", None)):
            self.hass.async_create_background_task(
                self._restart_idle_speaker(new.entity_id, *restart), "sentient idle speaker restart",
            )
        elif new.state in ("unknown", "unavailable"):
            info.pop("restart_when_idle", None)

    def voice_request(self, satellite_id: str | None, text: str, context: Any = None, room: str | None = None) -> None:
        """Called for every voice request Sentient answers."""
        if self.ledger is not None and context is not None:
            self.ledger.note_context(context, "voice", room)
        if not satellite_id or not self.on(CONF_VOICE_SPEED):
            return
        info = self.voice.get(satellite_id)
        if not info or info.get("heard_after") is None:
            return
        took = info.pop("heard_after")
        words = max(1, len((text or "").split()))
        expected = 6 + words * 0.5
        slow = took > max(VOICE_GRACE, 2.5 * expected)
        info["samples"] = (info["samples"] + [{"seconds": round(took, 1), "words": words, "slow": slow}])[-5:]
        recent = info["samples"][-3:]
        now = dt_util.utcnow().timestamp()
        if slow and sum(s["slow"] for s in recent) >= 2 and now - info.get("warned", 0) > 6 * 3600:
            info["warned"] = now
            self.hass.async_create_background_task(self._slow_speaker(satellite_id, took, words), "sentient slow speaker")

    async def _slow_speaker(self, satellite_id: str, took: float, words: int) -> None:
        rt = self._rt()
        if rt is None:
            return
        st = self.hass.states.get(satellite_id)
        name = st.name if st else satellite_id
        text = (f"The {name} is slow to hear you: a {words}-word request took {round(took)} seconds to come through. "
                "Restarting it usually fixes this.")
        restart = self._restart_button(satellite_id)
        rt.timeline.add("health", text, "voice speed", entity_id=satellite_id, restart=restart)
        info = self.voice.get(satellite_id)
        if not (restart and st and info is not None and self.on(CONF_VOICE_RESTART)):
            return
        pending = (restart, self.options, dt_util.utcnow() + timedelta(seconds=VOICE_RESTART_WAIT))
        if st.state == "idle":
            await self._restart_idle_speaker(satellite_id, *pending)
        elif st.state in ("listening", "processing", "responding"):
            info["restart_when_idle"] = pending

    async def _restart_idle_speaker(self, satellite_id: str, restart: str, options: dict[str, Any],
                                    expires: datetime) -> None:
        state = self.hass.states.get(satellite_id)
        if (not self.started or satellite_id not in self.voice or not state or state.state != "idle"
                or options is not self.options
                or dt_util.utcnow() > expires or not self.on(CONF_VOICE_SPEED) or not self.on(CONF_VOICE_RESTART)
                or self._restart_button(satellite_id) != restart):
            return
        try:
            await self.hass.services.async_call("button", "press", {"entity_id": restart}, blocking=True)
        except Exception as err:  # noqa: BLE001 - an optional restart must not fail the voice watchdog
            _LOGGER.debug("The idle speaker restart failed: %s", err)

    def _restart_button(self, satellite_id: str) -> str | None:
        ents = er.async_get(self.hass)
        entry = ents.async_get(satellite_id)
        if entry is None or not entry.device_id:
            return None
        for e in er.async_entries_for_device(ents, entry.device_id):
            if e.domain == "button" and (e.original_device_class == "restart" or e.device_class == "restart"
                                         or e.entity_id.endswith("_restart")):
                return e.entity_id
        return None

    def voice_issues(self) -> list[dict[str, Any]]:
        out = []
        for sat, info in self.voice.items():
            recent = info.get("samples", [])[-3:]
            if recent and sum(s["slow"] for s in recent) >= 2:
                st = self.hass.states.get(sat)
                out.append({"entity_id": sat, "name": st.name if st else sat, "samples": recent,
                            "restart": self._restart_button(sat)})
        return out

    # ----- recall -----------------------------------------------------------------------------
    async def async_history(self, what: str | None = None, hours: float = 24, cause: str | None = None,
                            changed_to: str | None = None, limit: int = 20,
                            allowed: Callable[[str], bool] | None = None, summary: str | None = None,
                            *, bounds: tuple[float, float] | None = None) -> dict[str, Any]:
        if self.ledger is None or not self.ledger.enabled:
            return {"error": "The house ledger is switched off (Settings → Memory & learning)."}
        entities = resolve_entities(self.hass, what) if what else None
        if what and not entities:
            return {"error": f"No device or room called '{what}'."}
        now = dt_util.utcnow().timestamp()
        until = None
        if bounds is not None:
            from math import nextafter

            since, end = max(bounds[0], now - LEDGER_DAYS * 86400), min(bounds[1], now)
            if end <= since:
                return {"error": "The requested time is outside the retained house ledger."}
            # Database changes() uses an inclusive upper bound; named periods
            # are half-open, so midnight belongs only to the following day.
            until = nextafter(end, float("-inf"))
            hours = (end - since) / 3600
            bounds = (since, end)
        else:
            since = now - max(0.1, hours) * 3600
        if summary:
            from .history_stats import async_usage

            return await async_usage(self.hass, self.ledger, summary, entities, hours, allowed or (lambda _e: True), what,
                                     bounds=bounds)
        # who may see it is decided before the newest are picked: the 20 newest of a whole house are often all things
        # the voice may not read, and the answer used to come back as if nothing had happened
        rows = await self.ledger.async_changes(entities=entities, since=since, until=until, causes=[cause] if cause else None,
                                               changed_to=changed_to, limit=5000 if allowed is not None else limit)
        if allowed is not None:
            rows = [r for r in rows if allowed(r["entity"])]
        rows = rows[:limit]
        changes = [{
            "when": _local(r["ts"]).strftime("%a %d %b %H:%M"), "device": r.get("name") or r["entity"],
            "entity_id": r["entity"], "from": r["old"], "to": r["new"], "area": r.get("area"),
            "caused_by": CAUSE_WORDS.get(r["cause"], r["cause"]), "who": r.get("who"),
            "usual": information(r.get("surprise")),
        } for r in rows]
        out: dict[str, Any] = {"changes": changes, "hours": hours}
        if bounds is not None:
            from .history_stats import _period

            out["period"] = _period(*bounds)
        if not changes:
            out["note"] = "Nothing recorded for that in the ledger (it only knows changes since it was switched on)."
        return out

    async def async_root_cause(self, what: str, allowed: Callable[[str], bool] | None = None, *,
                               bounds: tuple[float, float] | None = None) -> dict[str, Any]:
        """Investigate one permitted device's latest change in the requested window."""
        if self.ledger is None or not self.ledger.enabled:
            return {"error": "The house ledger is switched off (Settings → Memory & learning)."}
        from homeassistant.helpers import area_registry as ar, device_registry as dr
        from .entity_names import text_aliases
        from .evidence import sensitive_reading
        from .ledger import describe_evidence, evidence_attribution
        from .presence import area_of
        from .room_heating_history import _private_area
        from .voice_locale import clean

        rt, ents, devices = self._rt(), er.async_get(self.hass), dr.async_get(self.hass)

        def private_area_names():
            return [area.name for area in ar.async_get(self.hass).async_list_areas() if _private_area(rt, area.id)]

        def eligible(eid):
            if getattr(getattr(rt, "speech", None), "guest_mode", False) or (allowed is not None and not allowed(eid)):
                return False
            entry, state = ents.async_get(eid), self.hass.states.get(eid)
            if entry is None and state is None:
                return False
            device = devices.async_get(entry.device_id) if entry and entry.device_id else None
            labels = (eid, getattr(state, "name", None), getattr(entry, "name", None),
                      getattr(entry, "original_name", None), getattr(device, "name", None),
                      getattr(device, "name_by_user", None), *text_aliases(self.hass, entry))
            return (not (entry and (entry.hidden_by or entry.disabled_by))
                    and not _private_area(rt, area_of(self.hass, eid))
                    and not (device and _private_area(rt, device.area_id))
                    and not any(sensitive_reading(clean(label)) for label in labels if isinstance(label, str)))

        entities = resolve_entities(self.hass, what)
        if not entities or not any(eligible(eid) for eid in entities):
            return {"error": "I couldn't identify a permitted device to investigate."}
        if len(entities) != 1:
            # Do not guess a target, or name inaccessible alternatives.
            return {"error": "Which specific device would you like me to investigate?", "needs_clarification": True}
        target = entities[0]
        last = await self.ledger.async_changes(entities=[target], limit=1,
                                               **({"since": bounds[0], "until": bounds[1]} if bounds else {}))
        if not eligible(target):
            return {"error": "That device is no longer available to investigate."}
        if not last:
            return {"error": "No recorded changes for that device in the requested period." if bounds
                    else "No recorded changes for that device yet."}
        row = last[0]
        private_areas = private_area_names()

        def row_visible(item):
            return (eligible(item["entity"]) and item.get("area") not in private_areas
                    and not sensitive_reading(clean(str(item.get("name") or ""))))

        if not row_visible(row):
            return {"error": "The recorded change is not available for this investigation."}
        entry = ents.async_get(target)
        siblings = [e.entity_id for e in er.async_entries_for_device(ents, entry.device_id)] if entry and entry.device_id else []
        permitted = [eid for eid in set(ents.entities) | {st.entity_id for st in self.hass.states.async_all()}
                     if eligible(eid)]
        window = await self.ledger.async_cause_window(related=list(dict.fromkeys([target, *siblings])),
                                                       area=row.get("area"), before=row["ts"],
                                                       allowed=permitted, private_areas=private_areas)
        private_areas = private_area_names()
        if not row_visible(row):
            return {"error": "That device is no longer available to investigate."}
        related = [{"when": _clock(r["ts"]), "line": describe_evidence(r),
                    "same_device": r["entity"] == target or r["entity"] in siblings,
                    "went_offline": r["new"] in ("unavailable", "unknown"),
                    "attribution": evidence_attribution(r)["kind"]}
                   for r in window if row_visible(r)][:15]
        attribution = evidence_attribution(row)
        verdict = attribution["summary"]
        if any(x["went_offline"] for x in related):
            verdict += " An earlier related report went offline; this is a possible lead, not proof of the cause."
        return {"device": row.get("name") or target, "last_change": describe_evidence(row),
                "when": _local(row["ts"]).strftime("%a %d %b %H:%M"),
                **({"window_start": dt_util.utc_from_timestamp(bounds[0]).isoformat(),
                    "window_end": dt_util.utc_from_timestamp(bounds[1]).isoformat()} if bounds else {}),
                "conclusion": verdict, "attribution": attribution["kind"], "timeline_before": list(reversed(related)),
                "limits": "Nearest relevant retained, permitted changes in the hour before this report. "
                          "Missing or sampled records and unlinked contexts cannot prove the cause or rule out other events."}

    async def async_search(self, words: list[str], kinds: list[str] | None = None, limit: int = 8) -> list[dict[str, Any]]:
        # An explicitly empty permitted scope is not an unrestricted search.
        limit = max(0, min(limit, 30))
        if not limit or (kinds is not None and not kinds):
            return []
        from .memory import _words, _expand

        direct = _words(" ".join(words))
        alternatives = sorted(_expand(direct) - direct)[:12]
        # Always union bounded lexical matches and known synonyms. An unrelated
        # literal match is not proof that the relevant memory was found.
        # Both branches use exactly the caller's permitted kinds before
        # ranking, deduplication or any optional local semantic reranking.
        def candidates(conn):
            rows = self.db.search(conn, words, kinds, limit)
            seen = {(row["kind"], row["ref"]) for row in rows}
            if alternatives:
                for row in self.db.search(conn, alternatives, kinds, limit):
                    key = row["kind"], row["ref"]
                    if key not in seen:
                        rows.append(row)
                        seen.add(key)
            return rows

        rows = await self.db.call(candidates)
        # Reorder only permitted rows. No broader data access or cloud lookup.
        from .retrieval_quality import rerank

        allowed_rows = [{"kind": r["kind"], "when": r.get("ts"),
                         "text": r["body"][:400]} for r in rows]
        ranked = rerank(" ".join([*words, *alternatives]), allowed_rows, limit=limit)
        rt = self._rt()
        if rt is None:
            return ranked
        from .semantic_memory import async_rerank

        return await async_rerank(self.hass, rt.options, " ".join(words), ranked)

    # ----- copies of facts, conversations and the timeline -------------------------------------
    async def async_sync_memories(self) -> None:
        rt = self._rt()
        if rt is None or not self.started:
            return
        items = rt.memory.household() if hasattr(rt.memory, "household") else rt.memory.items
        facts = [(m.id, m.created, m.text, {"category": m.category, "source": m.source})
                 for m in (items() if callable(items) else items)]
        episodes = []
        for e in list(getattr(rt.conversations, "episodes", []) or []):
            body = " ".join(f"{'They' if t.get('who') == 'them' else 'You'}: {t.get('text', '')}"
                            for t in e.get("turns", []) if isinstance(t, dict))
            # timestamped by last activity (as the conversation store forgets and expires them), start kept alongside
            episodes.append((str(e.get("id") or e.get("start")), e.get("last") or e.get("start"),
                             f"{e.get('room') or ''} {body}".strip(), {"room": e.get("room"), "start": e.get("start")}))

        def _sync(conn: Any) -> None:  # forgotten periods are refused inside put_memory
            have = {r[0] for r in conn.execute("SELECT ref FROM memories WHERE kind = 'fact'")}
            keep = set()
            for ref, ts, body, data in facts:
                keep.add(ref)
                self.db.put_memory(conn, "fact", ref, ts, body, data)
            for ref in have - keep:
                self.db.drop_memory(conn, "fact", ref)
            for ref, ts, body, data in episodes:
                self.db.put_memory(conn, "conversation", ref, ts, body, data)

        try:
            await self.db.call(_sync)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Memory copy failed", exc_info=True)

    @callback
    def _timeline(self, event: Event) -> None:
        item = dict(event.data)
        if not item.get("text"):
            return
        ref = hashlib.sha1(f"{item.get('time')}{item.get('kind')}{item.get('text')}".encode()).hexdigest()[:16]
        body = " — ".join(str(x) for x in (item.get("text"), item.get("detail")) if x)
        self._background(
            self.db.call(lambda c: self.db.put_memory(c, "timeline", ref, item.get("time"), body, {"kind": item.get("kind")})),
            "sentient timeline copy")

    # ----- what's going on now ----------------------------------------------------------------
    def situations(self) -> list[str]:
        if not self.on(CONF_SITUATIONS):
            return []
        # what's going on, each with when it started, its evidence and what ends it (situations.py); it covers
        # someone getting home and the house being asleep, which used to be lines of their own here
        out: list[str] = self.book.lines()
        now = dt_util.utcnow().timestamp()
        if self.ledger is not None:
            recent = self.ledger.recent_rows(now - 900)
            moving = sorted({r["area"] for r in recent if r["domain"] == "binary_sensor" and r["new"] == "on" and r.get("area")
                             and (st := self.hass.states.get(r["entity"])) is not None
                             and st.attributes.get("device_class") in ("motion", "occupancy", "presence")})
            if moving:
                out.append("Movement in the last 15 minutes: " + ", ".join(moving[:4]) + ".")
            odd: list[dict[str, Any]] = []
            for r in self.ledger.recent_rows(now - 3600):
                if (r.get("surprise") or 0) < 0.9 or r["cause"] == "sentient":
                    continue
                if any(o["entity"] == r["entity"] and 0 <= r["ts"] - o["ts"] <= BURST_SECONDS for o in odd):
                    continue  # the same device flickering: the first change says what happened
                odd.append(r)
            if odd:
                out.append("Unusual for this time in the last hour: " + "; ".join(
                    f"{r.get('name') or r['entity']} {r['new']} at {_clock(r['ts'])}" for r in odd[-3:]) + ".")
        return out[:8]

    # ----- trust in sensors -------------------------------------------------------------------
    def trust(self) -> list[dict[str, Any]]:
        """Sensors that count for less: ones that keep dropping offline, and ones that never rest."""
        rt = self._rt()
        out = []
        if rt is not None and getattr(rt, "watchdog", None) is not None:
            from .watchdog import recent_drop_times

            now = dt_util.utcnow()
            for device, times in rt.watchdog.drops.items():
                count = len(recent_drop_times(times, now))
                if count >= 3:
                    out.append({"name": device, "trust": round(max(0.1, 1 - 0.03 * count), 2),
                                "why": f"dropped offline {count} times this week"})
        if rt is not None and getattr(rt, "sleep", None) is not None:
            for r in rt.sleep.never_rests():
                out.append({"name": r.get("name"), "trust": 0.3, "why": "on most of the time, so it can't say who's up"})
        return sorted(out, key=lambda x: x["trust"])[:10]

    # ----- the nightly thinking ---------------------------------------------------------------
    @callback
    def _midnight(self, now: datetime) -> None:
        yesterday = dt_util.as_local(now) - timedelta(hours=1)
        if self.expect.last_day != yesterday.date().isoformat():
            self.expect.new_day(yesterday)
            self.expect.last_day = yesterday.date().isoformat()

    @callback
    def _every_ten(self, _now: datetime) -> None:
        try:
            self.expect.forward_openings.tick(self.hass, self.expect, _now.timestamp(),
                                              enabled=self._opening_forecasts_enabled())
        except Exception:  # noqa: BLE001 - a forecast must not stop ordinary Brain maintenance
            self.expect.forward_openings.pause()
            _LOGGER.debug("Opening forecast check failed", exc_info=True)
        self._background(self._tick(), "sentient brain save")

    async def _tick(self) -> None:
        if self.on(CONF_SITUATIONS):
            try:
                self.book.update()  # so a struggling heater's start is known even when nobody's talking
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Situations update failed", exc_info=True)
        try:
            await self.async_sync_memories()
            await self.async_save()
        except Exception:  # noqa: BLE001 - try again in ten minutes
            _LOGGER.debug("Brain save failed", exc_info=True)

    @callback
    def _nightly(self, now: datetime) -> None:
        self._background(self.async_think_overnight(now), "sentient overnight learning")

    async def async_think_overnight(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or dt_util.now()
        yesterday = dt_util.as_local(now) - timedelta(days=1)
        start, end = day_bounds(yesterday)
        cutoff_ledger = dt_util.utcnow().timestamp() - LEDGER_DAYS * 86400
        cutoff_memory = (dt_util.utcnow() - timedelta(days=MEMORY_DAYS)).isoformat()
        report: dict[str, Any] = {}

        def _night(conn: Any) -> dict[str, Any]:
            out: dict[str, Any] = {"pruned": self.db.prune_ledger(conn, cutoff_ledger)}
            for kind in ("conversation", "timeline"):
                self.db.prune_memories(conn, kind, cutoff_memory)
            if self.on(CONF_BELIEFS):
                # Per-belief exact indexed reads avoid missing an earlier event
                # in a busy house. The transition ledger does not prove complete
                # observation of an entity: an absent event is unverified.
                def rows_for(belief):
                    params = belief["params"]
                    return self.db.belief_rows(conn, params["entity"], params["state"], start, end)

                out["tested"] = self.beliefs.test_day(conn, rows_for, yesterday.date().isoformat())
                domains = ("climate", "light", "switch", "lock", "cover", "fan")
                configured = self.options.get(CONF_UNEXPLAINED_ENTITIES) or []
                chosen = [entity for entity in configured if isinstance(entity, str)]
                if not configured:
                    domains = tuple(dict.fromkeys((*domains, *IMPORTANT_DOMAINS)))
                fortnight = self.db.belief_candidates(conn, end - 14 * 86400, end, domains, chosen)
                found = find_by_itself(fortnight)
                out["formed"] = self.beliefs.upsert_new(conn, found)
                out["held"] = [b for b in self.beliefs.all(conn) if b["status"] == "held" and not b["asked"]]
            return out

        try:
            if self.ledger is not None:
                await self.ledger.async_flush()
            report = await self.db.call(_night)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Sentient's overnight learning failed", exc_info=True)
            return {}
        try:  # after the night's changes are committed: a checkpoint can't run inside a write transaction
            report["checkpoint"] = await self.db.call(self.db.checkpoint)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("WAL checkpoint failed", exc_info=True)
        rt = self._rt()
        for belief in report.pop("held", [])[:1]:
            if rt is not None and getattr(rt, "curiosity", None) is not None and rt.curiosity.enabled:
                p = belief["params"]
                name = (self.hass.states.get(p["entity"]).name if self.hass.states.get(p["entity"]) else p["entity"])
                question = f"Is {name} meant to go to {p['state']} by itself around {_hour_words(p['hour'])}? It keeps happening."
                if rt.curiosity.wonder(question, belief["claim"], "beliefs"):
                    await self.db.call(lambda c, bid=belief["id"]: self.beliefs.mark_asked(c, bid))
        self._suggest_gating(rt)
        score = self.expect.score(yesterday.date().isoformat())
        tested = report.get("tested") or {}
        if not (tested.get("held") or tested.get("missed") or tested.get("unverified")):
            tested = {}  # no patterns to test yet: "0 held, 0 missed" every night says nothing
        if rt is not None and (tested or score.get("judged")):
            parts = []
            if score.get("percent") is not None:
                parts.append(f"I expected {score['percent']}% of yesterday's {score['judged']} household changes")
            if tested:
                parts.append(f"tested beliefs: {tested.get('held', 0)} held, {tested.get('missed', 0)} missed"
                             + (f", {tested['unverified']} unverified" if tested.get("unverified") else "")
                             + (f", {tested['dropped']} dropped" if tested.get("dropped") else ""))
            if report.get("formed"):
                parts.append(f"{report['formed']} new pattern{'s' if report['formed'] != 1 else ''} to test")
            rt.timeline.add("mind", "Overnight: " + "; ".join(parts) + ".", "learning", decision={"kind": "overnight_learning", "ai_used": False})
        await self.async_save()
        return report

    def _suggest_gating(self, rt: Any) -> None:
        """After a week of watching, if skipping the usual would have saved real AI calls, say so once."""
        if self.gating != "watch" or rt is None or self.counters.get("_meta", {}).get("gating_suggested"):
            return
        days = sorted(k for k in self.counters if k[:1].isdigit())
        if len(days) < GATING_WATCH_DAYS:
            return
        saved = sum(self.counters[d].get("would_gate", 0) for d in days[-GATING_WATCH_DAYS:])
        if saved < GATING_WORTH:
            return
        evidence = self.gating_evidence()
        if evidence["quiet"] + evidence["spoke"] < GATING_MIN_SAMPLES \
                or evidence["quiet"] < GATING_QUIET_SHARE * (evidence["quiet"] + evidence["spoke"]):
            return  # saving calls is not enough: the AI must have stayed quiet about nearly all of them
        self.counters.setdefault("_meta", {})["gating_suggested"] = dt_util.utcnow().isoformat()
        rt.timeline.add("mind", f"Over the last week, skipping remarks about what's usual for the time would have saved "
                        f"{saved} AI calls. Switch it on in Settings → Memory & learning → Skip remarks about what's usual.",
                        f"a suggestion: the AI stayed quiet about {evidence['quiet_percent']}% of them", decision={"kind": "gating_suggestion", "would_save": saved,
                                  "quiet_percent": evidence["quiet_percent"], "ai_used": False})

    # ----- what the Mind tab shows ------------------------------------------------------------
    @staticmethod
    def _storage_counts(conn: Any) -> dict[str, Any]:
        return {
            "ledger": conn.execute("SELECT COUNT(*) FROM ledger").fetchone()[0],
            "memories": dict(conn.execute("SELECT kind, COUNT(*) FROM memories GROUP BY kind").fetchall()),
        }

    async def async_storage_status(self) -> dict[str, Any]:
        """Read committed storage counts for diagnostics without flushing the ledger."""
        def _counts(conn: Any) -> dict[str, Any]:
            return {**self._storage_counts(conn), "beliefs": conn.execute("SELECT COUNT(*) FROM beliefs").fetchone()[0]}

        return {
            **await self.db.call(_counts),
            "ledger_on": bool(self.ledger and self.ledger.enabled),
            "gating": self.gating,
            "warming": self.warming,
            "search": "full-text" if self.db.fts else "words",
            "prediction_percent": self.expect.score().get("percent"),
            "disk_mb": await self.hass.async_add_executor_job(self.db.size_mb),
        }

    async def async_status(self) -> dict[str, Any]:
        today = dt_util.now().date().isoformat()
        rt = self._rt()
        ai = getattr(rt, "ai", None) if rt is not None else None
        ai_today = ai.used if ai is not None and isinstance(getattr(type(ai), "used", None), property) else None
        counts = self.counters.get(today, {})
        saved = counts.get("ai_saved", 0) + counts.get("gated", 0) + counts.get("local", 0)
        good, bad = len(self.outcomes.get("good", [])), len(self.outcomes.get("bad", []))

        def _counts(conn: Any) -> dict[str, Any]:
            return {
                **self._storage_counts(conn),
                # controlled devices only: a motion sensor or thermometer changes by itself all the time, by design
                "unexplained_week": conn.execute(
                    f"SELECT COUNT(*) FROM ledger WHERE cause = 'device' AND ts > ? AND domain IN ({','.join('?' * len(CONTROLLED))}) "
                    "AND old NOT IN ('unavailable', 'unknown') AND new NOT IN ('unavailable', 'unknown')",  # not restarts
                    (dt_util.utcnow().timestamp() - 7 * 86400, *CONTROLLED)).fetchone()[0],
                "by_themselves": [{"name": r[0] or r[1], "entity_id": r[1], "times": r[2]} for r in conn.execute(
                    f"SELECT MAX(name), entity, COUNT(*) AS n FROM ledger WHERE cause = 'device' AND ts > ? "
                    f"AND domain IN ({','.join('?' * len(CONTROLLED))}) "
                    "AND old NOT IN ('unavailable', 'unknown') AND new NOT IN ('unavailable', 'unknown') "
                    "GROUP BY entity ORDER BY n DESC LIMIT 5",
                    (dt_util.utcnow().timestamp() - 7 * 86400, *CONTROLLED))],
                "beliefs": self.beliefs.all(conn)[:12],
            }

        if self.ledger is not None:
            await self.ledger.async_flush()
        stored = await self.db.call(_counts) if self.started else {}
        calls = ai_today if isinstance(ai_today, int) else None
        return {
            "ledger_on": bool(self.ledger and self.ledger.enabled), "expectations_on": self.on(CONF_EXPECTATIONS),
            "gating": self.gating, "warming": self.warming, "search": "full-text" if self.db.fts else "words",
            "prediction": {**self.expect.score(), "kind": "retrospective_familiarity"}, "trend": self.expect.trend(),
            "forward_openings": self.expect.forward_openings.report(dt_util.utcnow().timestamp()),
            "outcome": {"good": good, "bad": bad, "percent": round(100 * good / (good + bad)) if good + bad else None},
            "independence": {"ai_calls": calls, "without_ai": saved,
                             "percent": round(100 * saved / (saved + calls)) if calls is not None and saved + calls else None},
            "recall_misses": counts.get("recall_miss", 0), "would_skip": counts.get("would_gate", 0),
            "gating_evidence": self.gating_evidence(), "answered_by": self.answered_by(), "disk_mb": await self.hass.async_add_executor_job(self.db.size_mb),
            "voice": self.voice_issues(), "trust": self.trust(), "situations": self.situations(),
            "situation_book": self.book.listing() if self.on(CONF_SITUATIONS) else [], **stored,
        }
