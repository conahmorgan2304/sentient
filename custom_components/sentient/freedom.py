"""Earned freedom: how much each type of job may be done without asking, worked out from how it has gone.

A rung for each job, from most careful to least: **suggest** (it waits on the Mind page), **ask** (out loud), **tell** (say
it, then do it) and **do**. What Settings allows is always the most a job may do. Below that it's earned:

* a job Settings already lets the house do starts where Settings put it; a new type of job starts at suggest;
* one bad call (a person put it back, or it didn't help) and that job drops a rung straight away;
* a run of good ones and it goes back up one, never past what Settings allows.

Anything that writes or edits an automation always waits for an administrator's yes. Locks, alarms, valves, garage doors
and gates aren't jobs here at all: other rules keep those out of reach, however well everything else goes.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_TRUST_COVERS, CONF_TRUST_HEATING, CONF_TRUST_LIGHTS, CONF_TRUST_SWITCHES, DOMAIN

CONF_FREEDOM = "earned_freedom"
RUNGS = ["suggest", "ask", "tell", "do"]
_SETTING = {"lights": CONF_TRUST_LIGHTS, "switches": CONF_TRUST_SWITCHES, "blinds": CONF_TRUST_COVERS,
            "heating": CONF_TRUST_HEATING}
DEVICES = ["ask", "tell", "do"]  # a routine it was told to take over is never left as a suggestion
IDEAS = ["suggest", "ask", "do"]  # what the thinker or self-repair would do
# job -> its name, the rungs it has, where it starts, and how many good ones in a row earn the next rung
JOBS: dict[str, tuple[str, list[str], str, int]] = {
    "lights": ("Lights in learned routines", DEVICES, "do", 5),
    "switches": ("Switches in learned routines", DEVICES, "do", 5),
    "blinds": ("Blinds in learned routines", DEVICES, "do", 5),
    "heating": ("Warming the heating early", DEVICES, "do", 5),
    "repair_reload": ("Restarting integrations that failed", IDEAS, "do", 3),
    "adapt_motion": ("Quiet times for its motion lights", IDEAS, "suggest", 3),
}
ALWAYS_WAITS = {"repair_automation", "adapt_automation", "adapt_stop", "draft"}  # changes to automations


class Freedom:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.freedom")
        self.jobs: dict[str, dict[str, Any]] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_FREEDOM, True))

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.jobs = {}
        for job, rec in (data.get("jobs") or {}).items():
            if job in JOBS and isinstance(rec, dict) and rec.get("rung") in JOBS[job][1]:
                self.jobs[job] = {"rung": rec["rung"], **{k: int(rec.get(k) or 0) for k in ("run", "good", "bad")},
                                  "last": rec.get("last")}

    def _data(self) -> dict[str, Any]:
        return {"jobs": self.jobs}

    async def async_flush(self) -> None:
        await self._store.async_save(self._data())

    def _record(self, job: str) -> dict[str, Any]:
        return self.jobs.setdefault(job, {"rung": JOBS[job][2], "run": 0, "good": 0, "bad": 0, "last": None})

    # ----- where a job stands -----------------------------------------------------------------
    def limit(self, job: str) -> str:
        """The most Settings lets this job do."""
        if job in _SETTING:
            value = self.options.get(_SETTING[job], "do")
            return value if value in DEVICES else "do"
        if job == "repair_reload":
            from .self_repair import CONF_SELF_REPAIR, DEFAULT_SELF_REPAIR

            return "do" if self.options.get(CONF_SELF_REPAIR, DEFAULT_SELF_REPAIR) == "auto" else "ask"
        return "do" if job in JOBS and self.enabled else "suggest"

    def level(self, job: str) -> str:
        """What it may do now: what it has earned, and never more than Settings allows."""
        limit = self.limit(job)
        if job not in JOBS or not self.enabled:
            # switched off: what Settings says, and new ideas only ever suggested
            return limit if job in _SETTING or limit == "do" else "suggest"
        rung = self.jobs.get(job, {}).get("rung", JOBS[job][2])
        return min(rung, limit, key=RUNGS.index)

    # ----- how it went ------------------------------------------------------------------------
    def good(self, job: str, why: str) -> None:
        if job not in JOBS or not self.enabled:
            return
        rec, now = self._record(job), self.level(job)
        name, rungs, _start, needed = JOBS[job]
        rec["good"] += 1
        rec["run"] += 1
        if rec["run"] >= needed and RUNGS.index(now) < RUNGS.index(self.limit(job)):
            rec["rung"] = rungs[rungs.index(now) + 1]
            self._moved(rec, f"{name}: now {self._says(rec['rung'])}", f"{rec['run']} good ones in a row")
            rec["run"] = 0
        self._save()

    def bad(self, job: str, why: str) -> None:
        if job not in JOBS or not self.enabled:
            return
        rec, now = self._record(job), self.level(job)
        name, rungs, _start, _needed = JOBS[job]
        rec["bad"] += 1
        rec["run"] = 0
        if (i := rungs.index(now)) > 0:
            rec["rung"] = rungs[i - 1]
            self._moved(rec, f"{name}: back to {self._says(rec['rung'])}", why)
        self._save()

    def no(self, job: str) -> None:
        """Turned down before anything was done: not a mistake, but the run of good ones starts again."""
        if job in self.jobs and self.enabled:
            self.jobs[job]["run"] = 0
            self._save()

    @staticmethod
    def _says(rung: str) -> str:
        return {"suggest": "suggesting it", "ask": "asking first", "tell": "saying so first", "do": "just doing it"}[rung]

    def _moved(self, rec: dict[str, Any], text: str, why: str) -> None:
        rec["last"] = {"text": text, "why": why, "time": dt_util.utcnow().isoformat()}
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("mind", text, why)

    def _save(self) -> None:
        self._store.async_delay_save(self._data, 5)

    # ----- reporting --------------------------------------------------------------------------
    def listing(self) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        out = []
        for job, (name, _rungs, _start, needed) in JOBS.items():
            rec = self.jobs.get(job, {})
            level, limit = self.level(job), self.limit(job)
            out.append({"job": job, "name": name, "level": level, "says": self._says(level), "limit": limit,
                        "good": rec.get("good", 0), "bad": rec.get("bad", 0),
                        "to_go": None if level == limit else max(1, needed - rec.get("run", 0)), "last": rec.get("last")})
        return out
