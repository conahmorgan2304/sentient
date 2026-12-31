"""Self-repair: put right the faults that have a safe, known remedy, and check that it worked. No AI.

Two kinds of fault that used to be only reported, or not noticed at all:

* **An integration that stopped.** One that failed to start (Home Assistant doesn't try those again by itself), or whose
  devices all dropped off together. The remedy is a reload of that integration. Three minutes later the devices are
  looked at again, and whether it worked is remembered for each integration: one that doesn't help twice running isn't
  suggested again for a week, and House health says so instead.
* **An automation pointing at something that's gone.** A device renamed or replaced leaves automations quietly doing
  nothing. When Home Assistant told us the new name, or one device clearly fits, the remedy is to point the automation at
  it. The old version is kept so it can be put back, and is put back at once if the new one doesn't load.

Automations whose last runs all ended in an error, and faults with no safe remedy, go to House health in plain words.

Setting "Fix its own problems" (Settings → Mind): *off*; *ask first* (the default: each remedy waits for a yes); *by
itself once proven* (the same fault on an unchanged integration must have two verified, sustained recoveries;
automations are always asked about). Anything with a lock, alarm, siren or valve in it is never touched, only reported. Switching it off
clears waiting remedies; what worked before is kept.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from difflib import SequenceMatcher
import hashlib
import logging
import re
from typing import Any, Callable

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EVENT_HEALTH_CHANGED

_LOGGER = logging.getLogger(__name__)

CONF_SELF_REPAIR = "self_repair"
SELF_REPAIR_MODES = ["off", "ask", "auto"]
DEFAULT_SELF_REPAIR = "ask"

SETTLE = timedelta(minutes=20)  # after Sentient starts, integrations are still coming up
FAULT_FOR = timedelta(minutes=30)  # a fault this old isn't going to sort itself out
CHECK_AFTER = 180  # seconds after a reload before judging it
PROOF_AFTER = 900  # seconds after reload before it can earn permission
PROOF_MAX = 8  # bounded, recent receipts only
PROOF_AGE = timedelta(days=90)
RETRY_AFTER = timedelta(hours=1)
MAX_A_DAY = 2
PROVEN = 2  # reloads that worked before it does one by itself
GIVE_UP = 2  # failures in a row before it stops suggesting...
GIVE_UP_FOR = timedelta(days=7)  # ...for this long
DROPPED_TOGETHER = 3
BIG = 20  # devices: reloading something this size (a Zigbee stick, MQTT) is always asked about
GONE_FOR = timedelta(hours=24)  # an automation's device must be missing this long
LOOK_EVERY = timedelta(hours=6)
FAILED_RUNS = 3
LIKENESS = 0.82
NEVER_DOMAINS = {"lock", "alarm_control_panel", "siren", "valve"}
NEVER_COVERS = {"garage", "gate", "door"}
RENAMES_KEPT = 200
KINDS = {"repair_reload", "repair_automation"}
_FIELDS = {"triggers": "trigger", "conditions": "condition", "actions": "action"}


def swap(value: Any, old: str, new: str) -> Any:
    """*value* with one entity id replaced everywhere, templates included, and nothing that merely starts the same."""
    if isinstance(value, dict):
        return {k: swap(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [swap(v, old, new) for v in value]
    if isinstance(value, str) and old in value:
        return re.sub(rf"(?<![\w.]){re.escape(old)}(?![\w])", new, value)
    return value


def sensitive(hass: HomeAssistant, entity_id: str) -> bool:
    domain = entity_id.split(".", 1)[0]
    if domain in NEVER_DOMAINS:
        return True
    if domain != "cover":
        return False
    st = hass.states.get(entity_id)
    entry = er.async_get(hass).async_get(entity_id)
    kind = (st.attributes.get("device_class") if st else None) or (
        (entry.device_class or entry.original_device_class) if entry else None)
    return kind in NEVER_COVERS


class SelfRepair:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], ideas: Any,
                 rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self.ideas = ideas
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.self_repair")
        self.record: dict[str, dict[str, Any]] = {}  # config entry -> what reloads did for it
        self.renames: dict[str, str] = {}  # old entity id -> new, as Home Assistant reported them
        self.gone: dict[str, str] = {}  # missing entity id -> when it was first missed
        self._seen: dict[str, datetime] = {}  # config entry -> when its fault was first seen
        self._advice: list[dict[str, Any]] = []  # automations: found when it looks
        self._gave_up: list[dict[str, Any]] = []  # integrations a reload doesn't help
        self._checks: dict[str, Any] = {}  # config entry -> cancels the check after a reload
        self._recovery: dict[str, tuple] = {}  # provisional proofs awaiting revalidation; never persisted
        self._unsubs: list[Callable[[], None]] = []
        self._started = dt_util.utcnow()
        self.last_look: datetime | None = None
        ideas.handle("repair_reload", self._do_reload)
        ideas.handle("repair_automation", self._do_automation, self._undo_automation)

    @property
    def mode(self) -> str:
        mode = self.options.get(CONF_SELF_REPAIR, DEFAULT_SELF_REPAIR)
        return mode if mode in SELF_REPAIR_MODES else DEFAULT_SELF_REPAIR

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    # ----- life cycle -------------------------------------------------------------------------
    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.record = {k: v for k, v in (data.get("record") or {}).items() if isinstance(v, dict)}
        self.renames = dict(data.get("renames") or {})
        self.gone = dict(data.get("gone") or {})
        self._started = dt_util.utcnow()
        self._unsubs = [
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry),
            self.hass.bus.async_listen(EVENT_HEALTH_CHANGED, self._health),
            async_track_time_interval(self.hass, self._tick, timedelta(minutes=10)),
        ]
        self.configure()

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()
        for cancel in self._checks.values():
            cancel()
        self._checks.clear()
        self._recovery.clear()

    @callback
    def configure(self) -> None:
        """Switched off: nothing waits, nothing is flagged."""
        if not self.enabled:
            self.ideas.drop(KINDS)
            self._advice, self._gave_up = [], []
            self._seen.clear()
            self._recovery.clear()  # do not earn permission while disabled

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {
            "record": self.record, "renames": dict(list(self.renames.items())[-RENAMES_KEPT:]), "gone": self.gone}, 5)

    @callback
    def _registry(self, event: Event) -> None:
        if event.data.get("action") != "update" or not (old := event.data.get("old_entity_id")):
            return
        new = event.data["entity_id"]
        self.renames.pop(new, None)
        self.renames = {k: (new if v == old else v) for k, v in self.renames.items()}  # renamed twice: the latest name
        self.renames[old] = new
        self._save()

    @callback
    def _health(self, _event: Event) -> None:
        self.look_at_integrations()

    @callback
    def _tick(self, now: datetime) -> None:
        self.look_at_integrations()
        thinker = getattr(self._rt(), "thinker", None)
        if self.enabled and not getattr(thinker, "enabled", False) and (
                self.last_look is None or now - self.last_look >= LOOK_EVERY):
            self.hass.async_create_background_task(self.async_look(), "sentient self-repair")  # nobody else asks it to

    def _settling(self) -> bool:
        return not self.hass.is_running or dt_util.utcnow() - self._started < SETTLE

    # ----- integrations -----------------------------------------------------------------------
    def _offline(self) -> dict[str, list[str]]:
        """Config entry -> its devices that House health has offline (cleared ones too: they're still offline)."""
        rt = self._rt()
        health = getattr(rt, "health", None) if rt is not None else None
        out: dict[str, list[str]] = {}
        for issue in (health.all_issues if health is not None else []):
            if issue.get("kind") != "offline" or not (device_id := issue.get("device_id")):
                continue
            # Health has already identified the precise source of the outage;
            # reject a stale or ambiguous receipt rather than guessing a
            # different integration from a shared device's registry entry.
            if entry_id := health.offline_source(device_id):
                out.setdefault(entry_id, []).append(device_id)
        return out

    def faults(self) -> dict[str, dict[str, Any]]:
        """Integrations a reload could help: they failed to start, or their devices dropped off together."""
        offline = self._offline()
        out: dict[str, dict[str, Any]] = {}
        for entry in self.hass.config_entries.async_entries():
            if entry.domain == DOMAIN or entry.disabled_by or entry.source == "ignore":
                continue
            down = list(dict.fromkeys(offline.get(entry.entry_id, [])))
            if entry.state is ConfigEntryState.SETUP_ERROR:
                if any(True for _ in entry.async_get_active_flows(self.hass, {"reauth"})):
                    continue  # it's waiting for a sign-in: a reload can't help
                kind = "setup_error" + (f":{entry.reason}" if entry.reason else "")
                why = "it failed to start, and Home Assistant doesn't try that again by itself"
            elif entry.state is ConfigEntryState.LOADED and len(down) >= DROPPED_TOGETHER and entry.supports_unload:
                kind = "devices_offline"
                why = f"{len(down)} of its devices dropped off together"
            else:
                continue
            out[entry.entry_id] = {"entry": entry, "why": why, "devices": down, "kind": kind}
        return out

    def _scope(self, entry: Any, kind: str, devices: list[str]) -> str | None:
        """Bind authorisation to a fault, config revision and registry identities, not an entry ID alone."""
        revision = getattr(entry, "modified_at", None)
        if not isinstance(revision, datetime):
            return None  # older/unknown metadata cannot confer automatic authority
        registry = er.async_get(self.hass)
        inventory = sorted((e.id, e.entity_id, e.unique_id, e.platform, e.device_id or "",
                            str(e.disabled_by or ""))
                           for e in er.async_entries_for_config_entry(registry, entry.entry_id))
        key = (entry.entry_id, entry.domain, revision.isoformat(), kind, tuple(sorted(devices)), inventory)
        return hashlib.sha256(repr(key).encode()).hexdigest()

    def _receipts(self, entry_id: str) -> list[dict[str, str]]:
        now = dt_util.utcnow()
        rows = self.record.get(entry_id, {}).get("repair_proof", [])
        receipts = []
        if isinstance(rows, list):
            for row in rows[-PROOF_MAX:]:
                if not isinstance(row, dict) or not isinstance(row.get("scope"), str) or not isinstance(row.get("at"), str):
                    continue
                try:
                    at = dt_util.parse_datetime(row["at"])
                except ValueError:
                    continue
                if at is not None and at.tzinfo is not None and now - PROOF_AGE <= at <= now:
                    receipts.append({"scope": row["scope"], "at": row["at"]})
        return receipts

    def _qualified(self, entry_id: str, scope: str | None) -> int:
        if scope is None:
            return 0
        return len({r["at"] for r in self._receipts(entry_id) if r["scope"] == scope})

    def _reject_proof(self, entry_id: str, scope: str | None) -> None:
        if scope is not None:
            rec = self.record.get(entry_id, {})
            if "repair_proof" in rec:
                rec["repair_proof"] = [r for r in self._receipts(entry_id) if r["scope"] != scope]
                self._save()

    def _can_auto(self, entry_id: str, scope: str | None) -> bool:
        from .ask_label import labelled
        from .never import never_list

        protected = labelled(self.hass, self.options) | never_list(self.hass)
        entry_entities = er.async_entries_for_config_entry(er.async_get(self.hass), entry_id)
        return (self.mode == "auto" and (self.ideas.freedom is None or self.ideas.level("repair_reload") == "do")
                and self._qualified(entry_id, scope) >= PROVEN
                and not self.record.get(entry_id, {}).get("failed_running")
                and self._may_try(entry_id) and not self._off_limits(entry_id)
                and not any(e.entity_id in protected for e in entry_entities)
                and len(dr.async_entries_for_config_entry(dr.async_get(self.hass), entry_id)) <= BIG)

    def _check_recovery(self, entry_id: str, recovery: tuple, *, final: bool) -> bool:
        scope, kind, sources, started, recheck = recovery
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if (entry is None or entry.state is not ConfigEntryState.LOADED or self._off_limits(entry_id)
                or self._scope(entry, kind, list(sources)) != scope):
            return False
        results = [self._back(entry_id, device, source, recheck if final else started)
                   for device, source in sources.items()]
        # At the later checkpoint all originally affected devices must have a further genuine reading.
        # Before it, a known relapse immediately invalidates the pending proof.
        return all(r is True for r in results) if final else not any(r is False for r in results)

    def _off_limits(self, entry_id: str) -> bool:
        return any(sensitive(self.hass, e.entity_id)
                   for e in er.async_entries_for_config_entry(er.async_get(self.hass), entry_id))

    def _tries_today(self, entry_id: str) -> int:
        cutoff = (dt_util.utcnow() - timedelta(hours=24)).isoformat()
        return sum(1 for t in self.record.get(entry_id, {}).get("tries") or [] if t >= cutoff)

    def _may_try(self, entry_id: str) -> bool:
        rec = self.record.get(entry_id, {})
        tries = rec.get("tries") or []
        last = dt_util.parse_datetime(tries[-1]) if tries else None
        now = dt_util.utcnow()
        if entry_id in self._checks or self._tries_today(entry_id) >= MAX_A_DAY or (last and now - last < RETRY_AFTER):
            return False
        return not self._given_up(entry_id)

    def _given_up(self, entry_id: str) -> bool:
        rec = self.record.get(entry_id, {})
        tries = rec.get("tries") or []
        last = dt_util.parse_datetime(tries[-1]) if tries else None
        return bool(rec.get("failed_running", 0) >= GIVE_UP and last and dt_util.utcnow() - last < GIVE_UP_FOR)

    @callback
    def look_at_integrations(self) -> None:
        if not self.enabled or self._settling():
            return
        now = dt_util.utcnow()
        for entry_id, recovery in list(self._recovery.items()):
            if not self._check_recovery(entry_id, recovery, final=False):
                self._recovery.pop(entry_id, None)
                self._reject_proof(entry_id, recovery[0])
        faults = self.faults()
        self._seen = {k: v for k, v in self._seen.items() if k in faults}
        gave_up, wanted = [], set()
        for entry_id, fault in faults.items():
            title = fault["entry"].title or fault["entry"].domain
            if now - self._seen.setdefault(entry_id, now) < FAULT_FOR:
                continue
            if self._off_limits(entry_id):
                gave_up.append({"kind": "wear", "name": f"{title} stopped",
                                "text": f"{title} needs a look: {fault['why']}. It has a lock or alarm in it, so I won't restart it myself"})
                continue
            if self._given_up(entry_id):
                gave_up.append({"kind": "wear", "name": f"{title} stopped",
                                "text": f"{title} still isn't right after {self.record[entry_id]['failed_running']} restarts: "
                                        f"{fault['why']}. Check its power, network or sign-in"})
                continue
            if entry_id in self._checks:
                continue
            idea = f"repair:reload:{entry_id}"
            wanted.add(idea)
            if not self._may_try(entry_id):
                continue
            scope = self._scope(fault["entry"], fault["kind"], fault["devices"])
            # Historical counters still describe the outcome of past reloads, but carry no authority.
            worked = self._qualified(entry_id, scope)
            data = {"entry_id": entry_id, "title": title, "devices": fault["devices"]}
            if self._can_auto(entry_id, scope):
                data["scope"] = scope
                self.hass.async_create_background_task(self._by_itself(idea, title, fault["why"], worked, data),
                                                       "sentient self-repair reload")
                continue
            because = fault["why"] + (f". That has worked {worked} time{'s' if worked != 1 else ''} before" if worked else "")
            self.ideas.add(idea, "repair_reload", f"Restart the {title} integration", because, data)
        # one that came right by itself has nothing left to ask
        self.ideas.drop({"repair_reload"}, keep=wanted)
        self._gave_up = gave_up

    async def _by_itself(self, idea: str, title: str, why: str, worked: int, data: dict[str, Any]) -> None:
        if data["entry_id"] in self._checks or not self.ideas.wanted(idea) and not any(i["id"] == idea for i in self.ideas.open):
            return
        await self.ideas.async_do({"id": idea, "kind": "repair_reload", "change": f"Restart the {title} integration",
                                   "because": why, "data": {**data, "by_itself": worked}, "by_itself": True})

    async def _do_reload(self, data: dict[str, Any]) -> dict[str, Any]:
        entry_id = data["entry_id"]
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if not self.enabled:
            return {"error": "Fixing its own problems is switched off"}
        fault = self.faults().get(entry_id)
        if entry is None or fault is None:
            return {"error": f"{data['title']} has come right by itself, so there was nothing to do"}
        if self._off_limits(entry_id) or not self._may_try(entry_id):
            return {"error": f"I can't restart {data['title']} now"}
        # A waiting suggestion may describe an older set of offline devices. Judge only
        # the fault that actually prompted the approved reload, and bind its sources.
        devices = list(dict.fromkeys(fault["devices"]))
        data["devices"] = devices
        kind = fault["kind"]
        scope = self._scope(entry, kind, devices)
        if data.get("by_itself") and (scope != data.get("scope") or not self._can_auto(entry_id, scope)):
            return {"error": "The repair no longer has matching permission and evidence; ask before restarting"}
        started = dt_util.utcnow()
        sources = {}
        for device in devices:
            source = self._sources(entry_id, device)
            # Health may still list a device that came back while the idea was pending.
            # An unknown or already readable starting state cannot prove a recovery.
            before = self._back(entry_id, device, source, datetime.min.replace(tzinfo=started.tzinfo))
            sources[device] = source if before is False else ()
        if data.get("by_itself") and any(not source for source in sources.values()):
            return {"error": "The offline devices could not all be verified; ask before restarting"}
        rec = self.record.setdefault(entry_id, {"worked": 0, "failed": 0, "failed_running": 0, "tries": []})
        rec["tries"] = [*(rec.get("tries") or []), dt_util.utcnow().isoformat()][-10:]
        rec["title"] = data["title"]
        self._save()
        self._checks[entry_id] = lambda: None  # held from here, so two answers can't reload it twice
        try:
            await self.hass.config_entries.async_reload(entry_id)
        except Exception as err:  # noqa: BLE001 - it's judged on what comes back, like any other try
            _LOGGER.debug("Reloading %s failed: %s", data["title"], err)

        @callback
        def _look(_now: datetime) -> None:
            self._checks.pop(entry_id, None)
            worked = self._judge(entry_id, data["title"], sources, started)
            recovery = (scope, kind, sources, started, dt_util.utcnow())
            if (scope is not None and self.enabled and worked is True
                    and self._check_recovery(entry_id, recovery, final=False)
                    and all(self._back(entry_id, d, src, started) is True for d, src in sources.items())):
                self._recovery[entry_id] = recovery
                self._checks[entry_id] = async_call_later(self.hass, PROOF_AFTER - CHECK_AFTER, _prove)
            else:
                self._reject_proof(entry_id, scope)

        @callback
        def _prove(_now: datetime) -> None:
            self._checks.pop(entry_id, None)
            recovery = self._recovery.pop(entry_id, None)
            if recovery is not None and self.enabled and self._check_recovery(entry_id, recovery, final=True):
                rec["repair_proof"] = [*self._receipts(entry_id), {"scope": scope, "at": dt_util.utcnow().isoformat()}][-PROOF_MAX:]
                self._save()
            else:
                self._reject_proof(entry_id, scope)

        self._checks[entry_id] = async_call_later(self.hass, CHECK_AFTER, _look)
        n = data.get("by_itself")
        return {"note": (f"by itself, because it has worked {n} times before" if n else "you said yes") + "; checking it in three minutes"}

    def _entities(self, entry_id: str, device_id: str) -> list:
        return [e for e in er.async_entries_for_device(er.async_get(self.hass), device_id)
                if e.config_entry_id == entry_id and not e.disabled_by and e.domain != "update"]

    def _sources(self, entry_id: str, device_id: str) -> tuple:
        return tuple(sorted((e.id, e.unique_id, e.platform) for e in self._entities(entry_id, device_id)))

    def _back(self, entry_id: str, device_id: str, source: tuple, started: datetime) -> bool | None:
        """True/false only from a genuine reading from the same device after the reload began."""
        from .health import PRIMARY_DOMAINS

        if not source or self._sources(entry_id, device_id) != source:
            return None
        entries = self._entities(entry_id, device_id)
        now = dt_util.utcnow()

        def fresh(state):
            return (state is not None and started < state.last_reported <= now
                    and not state.attributes.get("restored") and not state.attributes.get("assumed_state"))

        # Like House health, an explicit lost connection overrides a cached reading,
        # and the main entity takes priority over incidental cloud/diagnostic sensors.
        states = [(e, self.hass.states.get(e.entity_id)) for e in entries]
        connections = [s for e, s in states if e.domain == "binary_sensor" and (
            (e.device_class or e.original_device_class) == "connectivity"
            or (s is not None and s.attributes.get("device_class") == "connectivity"))]
        if any(fresh(s) and s.state == "off" for s in connections):
            return False
        if any(not fresh(s) or s.state != "on" for s in connections):
            return None
        mains = [s for e, s in states if e.entity_category is None and e.domain in PRIMARY_DOMAINS]
        judged = mains or [s for e, s in states if e.entity_category is None]
        if any(fresh(s) and s.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE, "") for s in judged):
            return True
        if judged and all(fresh(s) and s.state == STATE_UNAVAILABLE for s in judged):
            return False
        return None

    @callback
    def _judge(self, entry_id: str, title: str, sources: dict[str, tuple], started: datetime) -> bool | None:
        entry = self.hass.config_entries.async_get_entry(entry_id)
        devices = len(sources)
        back = down = 0
        worked = None
        why = f"I couldn't verify whether the repair to {title} held."
        if entry is not None and entry.state is ConfigEntryState.LOADED:
            results = [self._back(entry_id, device, source, started) for device, source in sources.items()]
            back = results.count(True)
            down = results.count(False)
            if not devices or back * 2 > devices:
                worked = True
                why = f"{back} of {devices} devices confirmed recovered" if devices else "it's running again"
            elif (devices - down) * 2 <= devices:
                # Even all unknown devices recovering could not change the majority.
                worked = False
                why = f"{down} of {devices} devices confirmed unavailable"
        elif entry is not None and entry.state is ConfigEntryState.SETUP_ERROR:
            worked = False
            why = "it still won't start"

        rec = self.record.setdefault(entry_id, {"worked": 0, "failed": 0, "failed_running": 0, "tries": []})
        if worked is True:
            rec["worked"] = rec.get("worked", 0) + 1
            rec["verified_worked"] = rec.get("verified_worked", 0) + 1
            rec["failed_running"] = 0
        elif worked is False:
            rec["failed"] = rec.get("failed", 0) + 1
            rec["failed_running"] = rec.get("failed_running", 0) + 1
        self._save()
        item = next((d for d in reversed(self.ideas.done) if d["id"] == f"repair:reload:{entry_id}" and d["outcome"] is None), None)
        if item is not None:
            self.ideas.settle(item, "helped" if worked is True else "did not help" if worked is False else "unverified", why)
        rt = self._rt()
        if rt is not None and getattr(rt, "health", None) is not None:
            rt.health.async_check()
        return worked

    # ----- automations ------------------------------------------------------------------------
    def _exists(self, entity_id: str) -> bool:
        # an entity whose integration isn't running has no state but is still registered: not gone
        return self.hass.states.get(entity_id) is not None or er.async_get(self.hass).async_get(entity_id) is not None

    def replacement(self, entity_id: str) -> tuple[str | None, bool]:
        """(what it should be now, whether Home Assistant said so). A guess is only made when one device clearly fits."""
        if (new := self.renames.get(entity_id)) and self._exists(new):
            return new, True
        domain, name = entity_id.split(".", 1)
        scored = sorted(((SequenceMatcher(None, name, s.entity_id.split(".", 1)[1]).ratio(), s.entity_id)
                         for s in self.hass.states.async_all(domain)), reverse=True)[:2]
        if not scored or scored[0][0] < LIKENESS or (len(scored) > 1 and scored[0][0] - scored[1][0] < 0.05):
            return None, False
        return scored[0][1], False

    async def async_look(self) -> dict[str, int]:
        """Look through every automation and script for devices that are gone, and runs that keep failing."""
        if not self.enabled or self._settling():
            return {"checked": 0, "broken": 0}
        self.last_look = now = dt_util.utcnow()
        advice: list[dict[str, Any]] = []
        missing: set[str] = set()
        wanted: set[str] = set()
        checked = 0
        for domain in ("automation", "script"):
            component = self.hass.data.get(domain)
            for item in list(getattr(component, "entities", None) or []):
                checked += 1
                try:
                    used = set(item.referenced_entities)
                except Exception:  # noqa: BLE001 - one odd automation mustn't hide the rest
                    continue
                name = item.name or item.entity_id
                for entity_id in sorted(e for e in used if isinstance(e, str) and "." in e and "{" not in e and not self._exists(e)):
                    missing.add(entity_id)
                    since = dt_util.parse_datetime(self.gone.setdefault(entity_id, now.isoformat())) or now
                    renamed = self.renames.get(entity_id)
                    if not renamed and now - since < GONE_FOR:
                        continue
                    new, sure = self.replacement(entity_id)
                    if new and await self._can_edit(item, entity_id, new):
                        idea = f"repair:automation:{item.unique_id}:{entity_id}"
                        wanted.add(idea)
                        self.ideas.add(idea, "repair_automation", f"Point the automation \"{name}\" at {new} instead of {entity_id}",
                                       f"{entity_id} " + ("was renamed to that" if sure else "no longer exists and that's the closest match"),
                                       {"automation": item.unique_id, "name": name, "old": entity_id, "new": new})
                        if any(i["id"] == idea for i in self.ideas.open):
                            continue
                    advice.append({"kind": "wear", "name": f"{name}: {entity_id}", "entity_id": item.entity_id,
                                   "text": f"The {domain} \"{name}\" uses {entity_id}, which no longer exists"
                                           + (f" ({new} looks like its new name)" if new else "")})
                if domain == "automation" and item.unique_id and (error := await self._failing(item.unique_id)):
                    advice.append({"kind": "wear", "name": f"{name} failing", "entity_id": item.entity_id,
                                   "text": f"The automation \"{name}\" ended in an error the last {FAILED_RUNS} times it ran: {error}"})
        self.gone = {k: v for k, v in self.gone.items() if k in missing}
        self.ideas.drop({"repair_automation"}, keep=wanted)
        self._advice = advice[:6]
        self._save()
        return {"checked": checked, "broken": len(missing)}

    async def _failing(self, item_id: str) -> str | None:
        from homeassistant.components.trace.const import DATA_TRACE

        if DATA_TRACE not in self.hass.data:
            return None
        from homeassistant.components.trace.util import async_list_traces

        from .automation_review import _trace_start

        runs = sorted(await async_list_traces(self.hass, "automation", f"automation.{item_id}"), key=_trace_start)[-FAILED_RUNS:]
        if len(runs) < FAILED_RUNS or not all(r.get("script_execution") == "error" or r.get("error") for r in runs):
            return None
        return str(runs[-1].get("error") or "no reason given")[:140]

    async def _can_edit(self, item: Any, old: str, new: str) -> bool:
        """Only an automation from Home Assistant's own editor, with nothing sensitive in it or being put into it."""
        if item.entity_id.split(".", 1)[0] != "automation" or not item.unique_id:
            return False
        from .automation_review import async_read

        try:
            config = await async_read(self.hass, item.unique_id)
        except Exception:  # noqa: BLE001 - an unreadable editor file: say so in words, don't touch it
            return False
        return config is not None and "use_blueprint" not in config and not self._hands_off(config, new)

    def _hands_off(self, config: dict[str, Any], new: str) -> bool:
        from .ask_label import asks_first
        from .never import blocked
        from .skills import referenced_entities, referenced_services

        used = referenced_entities(config) | {new}
        return (any(sensitive(self.hass, e) for e in used)
                or any(s.split(".", 1)[0] in NEVER_DOMAINS for s in referenced_services(config))
                or blocked(self.hass, new) or asks_first(self.hass, self.options, new))

    async def _do_automation(self, data: dict[str, Any]) -> dict[str, Any]:
        if not self.enabled:
            return {"error": "Fixing its own problems is switched off"}
        if self._exists(data["old"]) or not self._exists(data["new"]):
            return {"error": "The devices have changed since, so I left it alone"}
        from .automation_review import async_read

        config = await async_read(self.hass, data["automation"])
        if config is None or self._hands_off(config, data["new"]):
            return {"error": "That automation can't be edited from here any more"}
        patch = {}
        for key, legacy in _FIELDS.items():
            value = config.get(key, config.get(legacy))
            if value is not None:
                patch[key] = swap(value if isinstance(value, list) else [value], data["old"], data["new"])
        return await async_change_automation(self.hass, data["automation"], config, patch)

    async def _undo_automation(self, undo: dict[str, Any]) -> dict[str, Any]:
        return await async_put_back_automation(self.hass, undo)

    # ----- reading ----------------------------------------------------------------------------
    def issues(self) -> list[dict[str, Any]]:
        """For House health: what it found and won't (or can't) put right."""
        return [*self._gave_up, *self._advice] if self.enabled else []

    def summary(self) -> dict[str, Any]:
        worked = sum(r.get("worked", 0) for r in self.record.values())
        verified = sum(r.get("verified_worked", 0) for r in self.record.values())
        return {"mode": self.mode,
                "worked": worked,
                "verified_worked": verified,
                "historical_worked_without_verification": worked - verified,
                "verified_required_per_integration": PROVEN,
                "qualified_recoveries": sum(len(self._receipts(k)) for k in self.record),
                "qualification_pending": len(self._recovery),
                "failed": sum(r.get("failed", 0) for r in self.record.values()),
                "last_look": self.last_look.isoformat() if self.last_look else None}


async def async_change_automation(hass: HomeAssistant, item_id: str, config: dict[str, Any],
                                  patch: dict[str, Any]) -> dict[str, Any]:
    """Edit one automation from the editor file: validated first, reloaded, checked, and put back if it won't load."""
    from homeassistant.components.automation.config import async_validate_config_item

    from .automation_review import async_replace, candidate
    from .skills import async_activate, automation_fingerprint

    before = deepcopy(config)
    new = candidate(config, patch)
    try:
        checked = await async_validate_config_item(hass, item_id, {"id": item_id, **deepcopy(new)})
    except Exception:  # noqa: BLE001 - some faults are raised rather than reported
        checked = None
    if checked is None or getattr(checked, "validation_error", None):
        return {"error": "Home Assistant wouldn't accept the change, so nothing was saved"}
    was = next((s.state for s in hass.states.async_all("automation") if s.attributes.get("id") == item_id), None)
    await async_replace(hass, item_id, automation_fingerprint(config), new)
    undo = {"automation": item_id, "config": before, "fingerprint": automation_fingerprint({"id": item_id, **new})}
    result = await async_activate(hass, item_id)
    now = next((s.state for s in hass.states.async_all("automation") if s.attributes.get("id") == item_id), None)
    if not result.get("loaded") or (now == STATE_UNAVAILABLE and was != STATE_UNAVAILABLE):
        put_back = await async_put_back_automation(hass, undo)
        return {"error": "It didn't load properly, so I put it back as it was" if "error" not in put_back
                else "It didn't load properly, and I couldn't put it back: check it in Settings, Automations"}
    return {"undo": undo}


async def async_put_back_automation(hass: HomeAssistant, undo: dict[str, Any]) -> dict[str, Any]:
    from .automation_review import async_replace
    from .skills import async_activate

    await async_replace(hass, undo["automation"], undo["fingerprint"],
                        {k: v for k, v in undo["config"].items() if k != "id"})
    result = await async_activate(hass, undo["automation"])
    return {"done": True} if result.get("loaded") else {"error": "It's back in the file but hasn't loaded: reload automations"}
