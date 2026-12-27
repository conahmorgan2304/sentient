"""One long-running investigation: find out why a device keeps going offline.

Somebody asks ("find out why the porch sensor keeps going offline"). Home Assistant's own records are read back over the
last ten days, and then every three hours for up to a week. Each time it dropped out is set beside what else happened:

* did others on the same integration, or most of the house, go at the same moment?
* had a smart plug just been switched off, and does it go nearly every time that plug does?
* was its battery low, or its signal weak, just before?
* is it always at the same hour, or only while Home Assistant was restarting?

A cause is given only when it fits at least three drop-outs and seven in ten of them. It's reported once, with the
evidence, or after the week it says plainly that it doesn't know and what it ruled out. Plain rules, no AI, nothing
switched. When an integration is to blame, restarting it is put forward as an idea that waits for an administrator's yes.
After that, or after somebody says they've fixed it, it watches for a week and says once whether the fault came back.

Everything it needs is in its own small store and the recorder, so restarts don't matter. Settings → Mind: "Find out why
devices drop off" (on by default; it does nothing until asked). Off: open cases stop and everything it kept is removed.
"""
from __future__ import annotations

import asyncio
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
import logging
import re
from typing import Any
from uuid import uuid4

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er, llm
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import DOMAIN
from .llm_api import _exposed, _household_private, _runtime, _Tool

_LOGGER = logging.getLogger(__name__)

CONF_OFFLINE_CASES = "offline_cases"
DEFAULT = True
LOOK_EVERY = timedelta(hours=3)
LOOK_BACK = timedelta(days=10)
WATCH_FOR = timedelta(days=7)
KEEP_FOR = timedelta(days=30)
MAX_OPEN = 3
ENOUGH, SHARE = 3, 0.7  # drop-outs, and the part of them a cause has to fit
TOGETHER = 120  # seconds either side: "at the same moment"
BLIP = 60  # seconds: gone for less than this, or back for less than this, doesn't count
STARTING = 900  # seconds after Home Assistant starts, devices are still coming up
PLUG_BEFORE = 300
REJOIN = 7200  # seconds: after a repair, a device that was away gets this long to come back
LOW_BATTERY, WEAK_LQI, WEAK_DBM = 15, 40, -80
MOST_SIBLINGS, MOST_OTHERS, MOST_PLUGS = 40, 30, 60
OPEN = ("watching", "checking")
_SIGNAL = re.compile(r"link.?quality|\blqi\b|_lqi|rssi|signal", re.I)


# ----- the evidence, worked out from plain rows -------------------------------------------------
def gaps(rows: list[tuple[float, str]], end: float) -> list[tuple[float, float]]:
    """When it was away. Back for under a minute is still away; away for under a minute isn't."""
    out: list[list[float]] = []
    since: float | None = None
    for at, state in [*rows, (end, "")]:
        if state == STATE_UNAVAILABLE:
            since = at if since is None else since
        elif since is not None and state != "unknown":
            if out and since - out[-1][1] < BLIP:
                out[-1][1] = at
            else:
                out.append([since, at])
            since = None
    return [(a, b) for a, b in out if b - a >= BLIP]


def explain(drops: list[dict[str, Any]], zone: Any) -> dict[str, Any]:
    """What fits most of the drop-outs, or a cause of None. The surest kinds of evidence come first."""
    counted = [d for d in drops if not d.get("restart")]
    if not counted and len(drops) >= ENOUGH:
        return {"cause": "restart", "fits": len(drops), "of": len(drops)}
    total = len(counted)
    plugs = Counter(d["plug"] for d in counted if d.get("plug"))
    plug = plugs.most_common(1)[0][0] if plugs else None
    tests = {
        "house": [d for d in counted if d.get("whole_house")],
        "integration": [d for d in counted if d.get("together")],
        "plug": [d for d in counted if plug and d.get("plug") == plug],
        "battery": [d for d in counted if d.get("battery") is not None and d["battery"] <= LOW_BATTERY],
        "signal": [d for d in counted if weak(d.get("signal"))],
    }
    for cause, fits in tests.items():
        if len(fits) >= ENOUGH and len(fits) >= SHARE * total:
            return {"cause": cause, "fits": len(fits), "of": total, "plug": plug, "example": fits[-1]}
    if hour := _same_hour(counted, zone):
        return {"cause": "schedule", **hour, "of": total}
    return {"cause": None, "of": total}


def weak(signal: Any) -> bool:
    return bool(signal) and signal[0] < (WEAK_DBM if signal[1] == "dbm" else WEAK_LQI)


def _same_hour(drops: list[dict[str, Any]], zone: Any) -> dict[str, Any] | None:
    """Seven in ten within one hour of the day, on four different days or more."""
    best: list[datetime] = []
    local = [datetime.fromtimestamp(d["start"], zone) for d in drops]
    for first in local:
        near = [t for t in local if ((t.hour * 60 + t.minute) - (first.hour * 60 + first.minute)) % 1440 <= 60]
        if len(near) > len(best):
            best = near
            start = first
    if len({t.date() for t in best}) < 4 or len(best) < SHARE * len(drops):
        return None
    return {"fits": len(best), "hour": f"{start:%H:%M}"}


def _before(rows: list[tuple[float, str]], at: float) -> float | None:
    """The last number reported before *at*, no more than two days old."""
    for when, state in reversed(rows[:bisect_right(rows, (at, "\uffff"))]):
        try:
            return float(state) if at - when < 2 * 86400 else None
        except ValueError:
            continue
    return None


def _times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


# ----- reading the house ------------------------------------------------------------------------
def entry_ids(device: Any) -> set[str]:
    """What a device belongs to: one entry since Home Assistant 2026.11, which warns about the older list."""
    return {device.config_entry_id} if hasattr(device, "config_entry_id") else set(device.config_entries)


class Reader:
    """One look at the records for one device and what surrounds it."""

    def __init__(self, hass: HomeAssistant, case: dict[str, Any]) -> None:
        self.hass, self.case = hass, case
        self.entities, self.devices = er.async_get(hass), dr.async_get(hass)
        self.device = self.devices.async_get(case["device_id"])

    def main(self, device_id: str) -> str | None:
        """The entity a device is judged by: what it does, before what it reports about itself."""
        rows = [e for e in er.async_entries_for_device(self.entities, device_id)
                if self.hass.states.get(e.entity_id) is not None]
        rows.sort(key=lambda e: (e.entity_category is not None, e.domain in ("update", "button", "event"), e.entity_id))
        return rows[0].entity_id if rows else None

    def around(self) -> tuple[list[str], list[str], list[str], str | None, tuple[str, str] | None]:
        entries = entry_ids(self.device)
        siblings, others = [], []
        for item in list(self.devices.devices):  # newer Home Assistant iterates the devices themselves, older ones their ids
            device = self.devices.async_get(item) if isinstance(item, str) else item
            if device is None or device.id == self.device.id or device.disabled_by or device.entry_type is dr.DeviceEntryType.SERVICE:
                continue
            group, most = (siblings, MOST_SIBLINGS) if entries & entry_ids(device) else (others, MOST_OTHERS)
            if len(group) < most and (entity := self.main(device.id)):
                group.append(entity)
        own = er.async_entries_for_device(self.entities, self.device.id)
        own_ids = {e.entity_id for e in own}
        plugs = [s.entity_id for s in self.hass.states.async_all("switch") if s.entity_id not in own_ids
                 and not ((e := self.entities.async_get(s.entity_id)) and (e.entity_category or e.platform == DOMAIN))][:MOST_PLUGS]
        battery, signal = None, None
        for entry in own:
            if entry.domain != "sensor":
                continue
            state = self.hass.states.get(entry.entity_id)
            unit = str(state.attributes.get("unit_of_measurement") or "").lower() if state else ""
            kind = entry.device_class or entry.original_device_class
            if kind == "battery":
                battery = entry.entity_id
            elif kind == "signal_strength" or _SIGNAL.search(entry.entity_id):
                signal = (entry.entity_id, "dbm" if unit == "dbm" else "lqi")
        return siblings, others, plugs, battery, signal

    async def rows(self, entities: list[str], start: datetime, end: datetime) -> dict[str, list[tuple[float, str]]]:
        from homeassistant.components.recorder import get_instance, history

        if not entities:
            return {}
        read = partial(history.get_significant_states, self.hass, start, end, entities, include_start_time_state=True,
                       significant_changes_only=False, minimal_response=True, no_attributes=True)
        async with asyncio.timeout(120):
            found = await get_instance(self.hass).async_add_executor_job(read)
        return {entity: [self._row(r) for r in rows] for entity, rows in found.items()}

    @staticmethod
    def _row(row: Any) -> tuple[float, str]:
        if isinstance(row, dict):
            when = row["last_changed"]
            return (dt_util.parse_datetime(when) if isinstance(when, str) else when).timestamp(), str(row["state"])
        return row.last_changed.timestamp(), row.state

    async def drops(self, start: datetime, end: datetime) -> list[dict[str, Any]] | None:
        """Every time it was away, each with what was going on. None when the records can't be read."""
        from homeassistant.components.recorder import get_instance

        siblings, others, plugs, battery, signal = self.around()
        mine = (await self.rows([self.case["entity"]], start, end)).get(self.case["entity"])
        if mine is None:
            return None
        away = gaps(mine, end.timestamp())
        if not away:
            return []
        near = await self.rows([*siblings, *others], start, end)
        went = {e: [a for a, _ in gaps(rows, end.timestamp())] for e, rows in near.items()}
        switched = {e: [at for (at, state), (_, was) in zip(rows[1:], rows) if state == "off" and was == "on"]
                    for e, rows in (await self.rows(plugs, start, end)).items()}
        levels = await self.rows([e for e in (battery, signal[0] if signal else None) if e], start, end)
        starts = await get_instance(self.hass).async_add_executor_job(_starts, self.hass)
        begun = [a for a, _ in away]
        # a plug counts only if this device usually goes when it does: one that's often off with no effect is chance
        feeds = {e: offs for e, offs in switched.items()
                 if offs and sum(any(0 <= a - off <= PLUG_BEFORE for a in begun) for off in offs) >= SHARE * len(offs)}
        out = []
        for at, back in away:
            def gone(group: list[str]) -> int:
                return sum(any(abs(t - at) <= TOGETHER for t in went.get(e, ())) for e in group)

            found: dict[str, Any] = {"start": at, "end": back}
            if any(-TOGETHER <= at - began <= STARTING for began in starts):
                found["restart"] = True
            with_it, elsewhere = gone(siblings), gone(others)
            if siblings and with_it >= max(min(2, len(siblings)), 0.3 * len(siblings)):
                found["together"] = with_it
            if len(others) >= 3 and elsewhere >= max(3, 0.3 * len(others)):
                found["whole_house"] = elsewhere + with_it
            if plug := next((e for e, offs in feeds.items() if any(0 <= at - off <= PLUG_BEFORE for off in offs)), None):
                state = self.hass.states.get(plug)
                found["plug"] = state.name if state else plug
            if battery and (level := _before(levels.get(battery, []), at)) is not None:
                found["battery"] = level
            if signal and (level := _before(levels.get(signal[0], []), at)) is not None:
                found["signal"] = [level, signal[1]]
            out.append(found)
        return out


def _starts(hass: HomeAssistant) -> list[float]:
    """When Home Assistant started, as the recorder noted it."""
    from homeassistant.components.recorder.db_schema import RecorderRuns
    from homeassistant.components.recorder.util import session_scope

    with session_scope(hass=hass, read_only=True) as session:
        return [run.start.replace(tzinfo=run.start.tzinfo or dt_util.UTC).timestamp() for run in session.query(RecorderRuns.start)]


# ----- the cases --------------------------------------------------------------------------------
class OfflineCases:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], ideas: Any, rt_getter: Callable[[], Any]) -> None:
        self.hass, self.options, self.ideas, self._rt = hass, options, ideas, rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.offline_cases")
        self.cases: list[dict[str, Any]] = []
        self._unsub: Callable[[], None] | None = None
        self._lock = asyncio.Lock()
        ideas.handle("offline_reload", self._reload)

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_OFFLINE_CASES, DEFAULT))

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.cases = [c for c in data.get("cases") or [] if isinstance(c, dict) and c.get("device_id") and c.get("state")]
        self._unsub = async_track_time_interval(self.hass, self.async_look, LOOK_EVERY)
        self.configure()

    async def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        await self._store.async_save({"cases": self.cases})

    @callback
    def configure(self) -> None:
        if not self.enabled and self.cases:
            self.cases = []
            self.ideas.drop({"offline_reload"})
            self._save()

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"cases": self.cases}, 1)

    def find(self, device_id: str) -> dict[str, Any] | None:
        return next((c for c in reversed(self.cases) if c["device_id"] == device_id), None)

    async def async_open(self, device_id: str, entity: str, name: str) -> dict[str, Any]:
        """Start one. What the records already show is the answer when they show it."""
        case = self.find(device_id)
        if case is not None and case["state"] in OPEN:
            return case
        if sum(c["state"] in OPEN for c in self.cases) >= MAX_OPEN:
            return {"error": f"I'm already looking into {MAX_OPEN}. Stop one of those first."}
        now = dt_util.utcnow()
        case = {"id": uuid4().hex, "device_id": device_id, "entity": entity, "name": name, "asked": now.isoformat(),
                "since": (now - LOOK_BACK).isoformat(), "state": "watching", "drops": [], "report": None, "told": False}
        self.cases = [c for c in self.cases if c["device_id"] != device_id] + [case]
        async with self._lock:
            await self._look_at(case, now)
        case["told"] = case["report"] is not None  # the person asking is being told now
        self._save()
        return case

    def fixed(self, case: dict[str, Any], how: str) -> None:
        """Somebody, or a restart they agreed to, has put it right: see whether it holds."""
        case.update(state="checking", fixed=dt_util.utcnow().isoformat(), how=how, before=len(case["drops"]), report=None, told=False)
        self._save()

    def stop(self, case: dict[str, Any]) -> None:
        self.cases.remove(case)
        self.ideas.drop({"offline_reload"}, keep={i["id"] for i in self.ideas.open if i["data"].get("case") != case["id"]})
        self._save()

    async def async_look(self, _now: datetime | None = None) -> None:
        if not self.enabled or not self.cases:
            return
        now = dt_util.utcnow()
        async with self._lock:
            self.cases = [c for c in self.cases if c["state"] in OPEN or now - dt_util.parse_datetime(c["asked"]) < KEEP_FOR]
            for case in list(self.cases):
                if case["state"] in OPEN:
                    await self._look_at(case, now)
                if case["report"] and not case["told"] and case in self.cases:
                    await self._tell(case, now)
            self._save()

    async def _look_at(self, case: dict[str, Any], now: datetime) -> None:
        reader = Reader(self.hass, case)
        if reader.device is None:
            return self._finish(case, "unknown", f"{case['name']} isn't in Home Assistant any more, so I've stopped looking into it.")
        if (state := self.hass.states.get(case["entity"])) is None and (other := reader.main(case["device_id"])):
            case["entity"] = other  # renamed since
        checking = case["state"] == "checking"
        since = dt_util.parse_datetime(case["fixed"] if checking else case["since"])
        try:
            found = await reader.drops(since, now)
        except Exception:  # noqa: BLE001 - busy or still starting: the next look reads the same days again
            _LOGGER.debug("Sentient couldn't read the records for an offline device", exc_info=True)
            return None
        if found is None and state is None:
            return None
        found = found or []
        if checking:
            fixed = since.timestamp()  # already away when it was seen to: only counts if it doesn't come back
            return self._check(case, [d for d in found if d["end"] > fixed + REJOIN
                                      and (d["start"] <= fixed + STARTING or not d.get("restart"))], now)
        # days the recorder has since cleared away are kept from the earlier looks
        oldest = found[0]["start"] if found else float("inf")
        case["drops"] = [d for d in case["drops"] if d["start"] < oldest - 1] + found
        why = explain(case["drops"], dt_util.get_default_time_zone())
        if why["cause"]:
            self._finish(case, "answered", self._say(case, why, reader), why["cause"])
        elif now - dt_util.parse_datetime(case["asked"]) >= WATCH_FOR:
            self._finish(case, "unknown", self._say_unknown(case, reader))
        return None

    def _finish(self, case: dict[str, Any], state: str, report: str, cause: str | None = None) -> None:
        case.update(state=state, report=report, cause=cause)
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("mind", report, "you asked me to find out")
        self._save()

    def _say(self, case: dict[str, Any], why: dict[str, Any], reader: Reader) -> str:
        name, fits, total = case["name"], why["fits"], why["of"]
        went = f"{name} went offline {_times(total)}"
        every = "every time" if fits == total else f"{fits} of those times"
        example = why.get("example") or {}
        match why["cause"]:
            case "restart":
                return f"{name} only goes offline while Home Assistant is restarting ({_times(total)}), so nothing's wrong with it."
            case "house":
                return (f"{went}, and {every} much of the house went at the same moment ({example['whole_house']} other devices the last time). "
                        "That points to the network or the power, not to the device.")
            case "integration":
                entry = self._entry(reader)
                title = entry.title or entry.domain if entry else "integration"
                self._offer(case, entry, every)
                return (f"{went}, and {every} others on {title} went at the same moment ({example['together']} the last time). "
                        f"That points to {title} or its hub, not to the device.")
            case "plug":
                return f"{went}, and {every} {why['plug']} had just been switched off. It looks as though that's what powers it."
            case "battery":
                return f"{went}, and {every} its battery was low: {example['battery']:g}% the last time. Change the battery first, and tell me when you have."
            case "signal":
                level, unit = example["signal"]
                return (f"{went}, and {every} its signal was weak just before: {level:g}{' dBm' if unit == 'dbm' else ' link quality'} the last time. "
                        "Moving it closer, or putting a repeater between, is the thing to try.")
            case _:
                return (f"{went}, {every} within an hour of {why['hour']}. Something that happens then is the likely cause, such as a router "
                        "restarting, but I can't see what it is.")

    def _say_unknown(self, case: dict[str, Any], reader: Reader) -> str:
        name = case["name"]
        counted = [d for d in case["drops"] if not d.get("restart")]
        asked = dt_util.parse_datetime(case["asked"]).timestamp()
        if not any(d["start"] >= asked for d in counted):
            earlier = f" It did {_times(len(counted))} before that, which isn't enough to tell why." if counted else ""
            return f"{name} hasn't gone offline in the week I've been watching.{earlier}"
        seen = {k for d in counted for k in d}
        ruled = ["other devices going at the same time", *(["a low battery"] if "battery" in seen else []),
                 *(["a weak signal"] if "signal" in seen else []), "a plug being switched off", "a set time of day"]
        return (f"I don't know why {name} keeps going offline. It's gone {_times(len(counted))}, and nothing fits most of them: not "
                f"{', '.join(ruled[:-1])} or {ruled[-1]}.")

    def _check(self, case: dict[str, Any], again: list[dict[str, Any]], now: datetime) -> None:
        name, how = case["name"], case.get("how") or "it was put right"
        since = dt_util.parse_datetime(case["fixed"])
        if again and again[0]["start"] <= since.timestamp() + STARTING:
            self._finish(case, "came_back", f"{name} hasn't come back online properly since {how}, so that hasn't fixed it.")
        elif again:
            when = dt_util.as_local(dt_util.utc_from_timestamp(again[0]["start"]))
            self._finish(case, "came_back", f"{name} has gone offline again since {how}: {when:%A} at {when:%H:%M}. So that wasn't the whole of it.")
        elif now - since >= WATCH_FOR:
            self._finish(case, "held", f"{name} hasn't gone offline in the week since {how}. It went {_times(case['before'])} before that, so that looks to have fixed it.")
        else:
            return
        item = next((d for d in self.ideas.done if d["kind"] == "offline_reload" and d["data"].get("case") == case["id"]), None)
        if item is not None and item["outcome"] is None:
            self.ideas.settle(item, "helped" if case["state"] == "held" else "did not help", case["report"])

    async def _tell(self, case: dict[str, Any], now: datetime) -> None:
        """Out loud, once. When nobody can be told now (quiet hours, guests) the next look tries again."""
        rt = self._rt()
        if rt is None or rt.speech.guest_mode:
            return
        result = await rt.speech.async_say(case["report"], "normal", None, source="offline_case")
        case["told"] = bool(result.spoken)

    # ----- the one repair it can offer ----------------------------------------------------------
    def _entry(self, reader: Reader) -> Any:
        return next((e for i in entry_ids(reader.device) if (e := self.hass.config_entries.async_get_entry(i))), None)

    def _offer(self, case: dict[str, Any], entry: Any, every: str) -> None:
        repair = getattr(self._rt(), "self_repair", None)
        if entry is None or repair is None or not repair.enabled or repair._off_limits(entry.entry_id):
            return
        title = entry.title or entry.domain
        self.ideas.add(f"offline:{case['id']}", "offline_reload", f"Restart the {title} integration",
                       f"{case['name']} keeps going offline, {every} together with others on {title}",
                       {"entry_id": entry.entry_id, "title": title, "case": case["id"]})

    async def _reload(self, data: dict[str, Any]) -> dict[str, Any]:
        repair = getattr(self._rt(), "self_repair", None)
        entry = self.hass.config_entries.async_get_entry(data["entry_id"])
        case = next((c for c in self.cases if c["id"] == data["case"]), None)
        if not self.enabled or repair is None or not repair.enabled:
            return {"error": "Fixing its own problems is switched off"}
        if entry is None or case is None or repair._off_limits(data["entry_id"]):
            return {"error": f"I can't restart {data['title']} now"}
        if not await self.hass.config_entries.async_reload(data["entry_id"]) and entry.state is not ConfigEntryState.LOADED:
            return {"error": f"{data['title']} didn't start again. Check it in Settings"}
        self.fixed(case, f"I restarted {data['title']}")
        return {"note": "watching for a week to see whether it holds"}


class FindFaultTool(_Tool):
    acts = True  # starting or ending an investigation is a real result; "I'll keep an eye on it" isn't an empty promise
    name = "sentient_find_fault"
    description = (
        "Find out over the coming days why a device keeps going offline, dropping off or disconnecting: 'find out why the "
        "porch sensor keeps going offline'. action start with device: the records are read now, and if they already show why "
        "you get a report to give as it is; otherwise it's watched for up to a week and the house says what it found, once, "
        "so say it's being looked into and never guess a cause. action fixed when they've done something about it ('I've "
        "changed the battery in it'): it then checks for a week whether the fault comes back. action list gives what's being "
        "looked into and what was found; action stop ends one. It only reads: nothing is switched or restarted. For a device "
        "that is offline just now with no history of it, use sentient_why."
    )
    parameters = vol.Schema({vol.Required("action"): vol.In(["start", "list", "fixed", "stop"]), vol.Optional("device"): cv.string})

    async def async_call(self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext) -> Any:
        rt = _runtime(hass)
        cases = getattr(rt, "offline_cases", None)
        if cases is None or not cases.enabled:
            return {"error": "Finding out why devices drop off is switched off in Settings."}
        if _household_private(hass, llm_context):
            return {"error": "That isn't shared with guests or in a private room."}
        a = tool_input.tool_args
        if a["action"] == "list":
            shown = [c for c in cases.cases if _exposed(hass, c["entity"])]
            return {"looking_into": [{"device": c["name"], "since": c["asked"], "times_offline_so_far": len(c["drops"]),
                                      "doing": "checking the repair held" if c["state"] == "checking" else "watching"}
                                     for c in shown if c["state"] in OPEN],
                    "found": [{"device": c["name"], "report": c["report"]} for c in shown if c["report"]]}
        found = self._device(hass, a.get("device") or "")
        if found is None:
            return {"error": "No single device shared with Assist has that name. Ask which one they mean."}
        device_id, entity, name = found
        case = cases.find(device_id)
        if a["action"] == "start":
            if "recorder" not in hass.config.components:
                return {"error": "Home Assistant's history is switched off, so there's nothing to go on."}
            case = await cases.async_open(device_id, entity, name)
            if "error" in case:
                return case
            if case["report"]:
                return {"device": name, "report": case["report"]}
            return {"device": name, "times_offline_in_the_last_ten_days": len(case["drops"]),
                    "watching": "for up to a week; the house will say once what it found", "say": "No cause can be given yet."}
        if case is None:
            return {"error": f"I'm not looking into {name}."}
        if a["action"] == "stop":
            cases.stop(case)
            return {"stopped": True, "device": name}
        cases.fixed(case, "it was seen to")
        return {"device": name, "checking": "for a week; the house will say once whether it came back"}

    @staticmethod
    def _device(hass: HomeAssistant, said: str) -> tuple[str, str, str] | None:
        """(device, entity to watch, name) for the one device that answers to that name."""
        wanted = " ".join(re.sub(r"[^\w ]", " ", said.casefold()).removeprefix("the ").split())
        if not wanted:
            return None
        devices, found = dr.async_get(hass), {}
        for entry in er.async_get(hass).entities.values():
            state = hass.states.get(entry.entity_id)
            device = devices.async_get(entry.device_id) if entry.device_id else None
            if state is None or device is None or entry.platform == DOMAIN or not _exposed(hass, entry.entity_id):
                continue
            title = device.name_by_user or device.name or state.name
            names = {" ".join(re.sub(r"[^\w ]", " ", n.casefold()).split()) for n in (title, state.name, entry.entity_id)}
            rank = 0 if wanted in names else 1 if any(set(wanted.split()) <= set(n.split()) for n in names) else None
            if rank is not None:
                key = (rank, entry.entity_category is not None, entry.domain == "sensor", entry.entity_id)
                if entry.device_id not in found or key < found[entry.device_id][0]:
                    found[entry.device_id] = (key, entry.entity_id, title)
        best = min((f[0][0] for f in found.values()), default=None)
        top = [(d, f[1], f[2]) for d, f in found.items() if f[0][0] == best]
        return top[0] if len(top) == 1 else None
