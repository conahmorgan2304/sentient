"""The background thinker: what Sentient does with a quiet house. No AI.

One brain, two paces. The quick part answers people. When nobody is moving about and no speaker is in use, this goes
through what the house recorded and looks for things worth changing:

* something the house does that people keep putting back (adapt.py), and the one change that would stop it: quiet times
  for that motion light, or an automation left alone at that time of day;
* a habit that has held up against weeks of the house's own history, drafted as a real Home Assistant automation and
  rehearsed against what people did (rehearse.py) before anyone is asked;
* devices drifting from their own normal before they fail (drift.py), which House health then says;
* automations that point at devices that are gone, or keep failing (self_repair.py);
* what came of the ideas already said yes to. One of its own automations that people keep undoing is offered back.

Everything it finds goes to the one list of ideas (ideas.py) and waits for a yes. The one exception is quiet times for
its own motion lights, once enough of those have helped to earn it (freedom.py); it says so, and they can be put back.

Setting "Background thinker" (Settings → Mind), on by default. Off: it stops looking and its waiting ideas are cleared;
changes already said yes to stay, with what's needed to put them back.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import asyncio
import logging
from typing import Any, Callable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from . import adapt, drift
from .self_repair import async_change_automation, async_put_back_automation, sensitive

_LOGGER = logging.getLogger(__name__)

CONF_THINKER = "background_thinker"
QUIET_MINUTES = 20
THINK_EVERY = timedelta(hours=6)
CHECK_EVERY = timedelta(minutes=10)
SETTLE = timedelta(minutes=30)
KINDS = {"adapt_motion", "adapt_automation", "adapt_stop", "draft"}
JUDGE_AFTER = timedelta(days=7)
HISTORY_DAYS = 90
ROWS = 50_000
MADE_BY = "Made by Sentient"
MOTION = "motion lights"
MAX_AGAINST = 0.15  # of the times it would have run: more often than this and it isn't suggested
MAX_DRAFTS = 1  # new automations suggested at a time


class Thinker:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], ideas: Any, rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self.ideas = ideas
        self._rt = rt_getter
        self._unsub: Callable[[], None] | None = None
        self._started = dt_util.utcnow()
        self._job: asyncio.Task[Any] | None = None
        self._thinking = False
        self._drifting: list[dict[str, Any]] = []
        self.last: dict[str, Any] | None = None  # when it last thought, and what it looked at
        ideas.handle("adapt_motion", self._do_motion, self._undo_motion)
        ideas.handle("adapt_automation", self._do_condition, self._undo_automation)
        ideas.handle("adapt_stop", self._do_stop, self._undo_stop)
        ideas.handle("draft", self._do_draft, self._undo_draft)

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_THINKER, True))

    async def async_start(self) -> None:
        self._started = dt_util.utcnow()
        self._unsub = async_track_time_interval(self.hass, self._tick, CHECK_EVERY)
        self.configure()

    @callback
    def async_stop(self) -> None:
        if self._job is not None:
            self._job.cancel()
            self._job = None
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def configure(self) -> None:
        if not self.enabled:
            self.ideas.drop(KINDS)
            self.last, self._drifting = None, []

    # ----- when -------------------------------------------------------------------------------
    def quiet(self) -> bool:
        """Nobody moving about for a while (or the house asleep), and no speaker in the middle of anything."""
        from .presence import moved_recently

        if any(s.state not in ("idle", "unavailable", "unknown") for s in self.hass.states.async_all("assist_satellite")):
            return False
        rt = self._rt()
        if getattr(getattr(rt, "sleep", None), "asleep", False):
            return True
        return not moved_recently(self.hass, self.options, QUIET_MINUTES)

    @callback
    def _tick(self, now: datetime) -> None:
        if self._unsub is None or not self.enabled or self._thinking or now - self._started < SETTLE:
            return
        if self.last and now - dt_util.parse_datetime(self.last["time"]) < THINK_EVERY:
            return
        if self.quiet():
            self._job = self.hass.async_create_background_task(self.async_think(), "sentient background thinking")

    # ----- thinking ---------------------------------------------------------------------------
    async def async_think(self) -> dict[str, Any]:
        if not self.enabled or self._thinking:
            return {}
        self._thinking = True
        report: dict[str, Any] = {"time": dt_util.utcnow().isoformat()}
        wanted: set[str] = set()
        rt = self._rt()
        try:
            if (repair := getattr(rt, "self_repair", None)) is not None:
                report["automations"] = await repair.async_look()
            brain = getattr(rt, "brain", None)
            if brain is not None and brain.ledger is not None and brain.ledger.enabled:
                acts, complete, manual_on = await self._acts(brain)
                report["house_actions"] = len(acts)
                self._judge(acts, history_complete=complete, manual_on=manual_on)
                found = adapt.put_backs(acts)
                report["put_backs"] = len(found)
                for habit in found:
                    if idea := await self._change_for(habit):
                        wanted.add(idea)
                for idea in await self._drafts(brain):
                    wanted.add(idea)
                self._drifting = await self._drift(brain)
                report["drifting"] = len(self._drifting)
            if (skills := getattr(rt, "skill_maker", None)) is not None and self.enabled:
                report["skill"] = await skills.async_from_failures()
            if (writeups := getattr(rt, "writeups", None)) is not None and self.enabled:
                report["written_up"] = await writeups.async_look()
            if self.enabled:  # not switched off meanwhile
                self.ideas.drop(KINDS, keep=wanted)
                self.last = report
                if (health := getattr(rt, "health", None)) is not None:
                    health.async_check()
            else:
                self.configure()
        except Exception:  # noqa: BLE001 - thinking is an extra: the house carries on without it
            _LOGGER.warning("Sentient's background thinking failed", exc_info=True)
            self.last = {**report, "failed": True}  # not tried again until it's next due
        finally:
            self._thinking = False
        return report

    async def _acts(self, brain: Any) -> tuple[list[dict[str, Any]], bool, list[dict[str, Any]]]:
        from .brain import TOGGLES

        since = dt_util.utcnow().timestamp() - adapt.DAYS * 86400
        domains = list(TOGGLES)
        if any(i["kind"] == "adapt_stop" and not i.get("outcome") for i in self.ideas.done):
            domains.append("automation")  # only while a stopped automation needs a review
        rows = await brain.ledger.async_changes(since=since, domains=domains, limit=ROWS)
        groups = {s.entity_id for s in self.hass.states.async_all()
                  if isinstance(s.attributes.get("entity_id"), (list, tuple))}
        manual_on = [r for r in rows if r["cause"] in ("person", "voice") and r["old"] == "off" and r["new"] == "on"]
        return adapt.acts((r for r in reversed(rows) if r["domain"] != "automation"), groups), len(rows) < ROWS, manual_on

    # ----- what people keep putting back ------------------------------------------------------
    async def _change_for(self, habit: dict[str, Any]) -> str | None:
        """The one change that would stop it, as an idea. None when there isn't a safe one."""
        because = (f"it was put back {habit['times']} of the {habit['done']} times it did that between {adapt.clock(habit['start'])} "
                   f"and {adapt.clock(habit['end'])}, on {habit['days']} days in the last fortnight")
        if habit.get("unsigned"):
            because += ". Someone used the light's own switch or app, so I can't tell who"
        if habit["cause"] == "sentient":
            if habit["who"] != MOTION or habit["to"] != "on":
                return None  # learned routines are handed back by innerlife.py; trust levels step down in trust.py
            window = self._motion_window(habit)
            if window is None:
                return None
            start, end = window
            idea = f"adapt:motion:{habit['entity']}"
            self.ideas.add(idea, "adapt_motion",
                           f"Leave the {habit['name']} off between {adapt.clock(start)} and {adapt.clock(end)} when there's movement",
                           because, {**habit, "quiet_start": adapt.clock(start), "quiet_end": adapt.clock(end)})
            await self.ideas.async_by_itself(idea)
            return idea
        config, item_id = await self._automation(habit["who"])
        if config is None:
            return None
        name = habit["who"]
        if str(config.get("description") or "").startswith(MADE_BY):
            idea = f"adapt:stop:{item_id}"
            self.ideas.add(idea, "adapt_stop", f"Switch off the automation \"{name}\", which I made", because,
                           {**habit, "automation": item_id})
            return idea
        if not self._only_does(config, habit["entity"]):
            return None  # it does other things too: stopping it then would stop those as well
        idea = f"adapt:automation:{item_id}:{habit['to']}"
        self.ideas.add(idea, "adapt_automation",
                       f"Stop the automation \"{name}\" running between {adapt.clock(habit['start'])} and {adapt.clock(habit['end'])}",
                       because, {**habit, "automation": item_id})
        return idea

    def _motion_rule(self, light: str) -> Any:
        rt = self._rt()
        lights = getattr(rt, "motion_lights", None)
        return next((r for r in lights.rules.values() if r.light == light and r.enabled), None) if lights is not None else None

    def _motion_window(self, habit: dict[str, Any]) -> tuple[int, int] | None:
        """This light's quiet times with the new ones added. None if that would lose the ones it already keeps."""
        rule = self._motion_rule(habit["entity"])
        if rule is None:
            return None
        new = (habit["start"], habit["end"])
        if not rule.respect_quiet:
            return new
        if (own := rule.quiet_window()) is not None:
            start, end = own
        else:  # its own times replace the house's quiet hours, so they have to take those in
            from .speech import DEFAULT_QUIET_END, DEFAULT_QUIET_START, _parse_time

            start = _parse_time(self.options.get("quiet_start"), DEFAULT_QUIET_START)
            end = _parse_time(self.options.get("quiet_end"), DEFAULT_QUIET_END)
            if start == end:
                return new
        have = (start.hour * 60 + start.minute, end.hour * 60 + end.minute)
        both = adapt.join(have, new)
        return None if both is None or both == have else both

    async def _automation(self, name: str) -> tuple[dict[str, Any] | None, str | None]:
        """An automation from Home Assistant's editor, by the name the ledger knows it by."""
        from .automation_review import async_read, resolve

        try:
            item_id = resolve(self.hass, name).attributes.get("id")
            config = await async_read(self.hass, item_id) if item_id else None
        except Exception:  # noqa: BLE001 - two of that name, or an unreadable file
            return None, None
        return (config, item_id) if config is not None and "use_blueprint" not in config else (None, None)

    def _only_does(self, config: dict[str, Any], entity_id: str) -> bool:
        from .skills import referenced_entities, referenced_services

        actions = config.get("actions", config.get("action")) or []
        text = str(actions)
        return (referenced_entities(actions) == {entity_id} and len(referenced_services(actions)) == 1
                and not any(k in text for k in ("area_id", "device_id", "label_id", "floor_id"))
                and not sensitive(self.hass, entity_id))

    # ----- habits, as automations -------------------------------------------------------------
    async def _drafts(self, brain: Any) -> list[str]:
        """A habit that held up in the weeks before it was learned as well is written out as an automation."""
        from .ask_label import asks_first
        from .never import blocked
        from .skills import CONF_AUTOMATION_BUILDER, async_check_automation, routine_automation

        rt = self._rt()
        learner = getattr(rt, "learner", None)
        if learner is None or not self.options.get(CONF_AUTOMATION_BUILDER):
            return []
        waiting = {i["id"] for i in self.ideas.open if i["kind"] == "draft"}
        keep: list[str] = []
        for routine in sorted(learner.routines.values(), key=lambda r: (r.support, r.seen), reverse=True):
            idea = f"draft:{routine.id}"
            if routine.adopted or routine.declined:
                continue
            if idea in waiting:
                keep.append(idea)
                continue
            if routine.suggested or len(waiting) >= MAX_DRAFTS or not self.ideas.wanted(idea):
                continue
            if (learner.skip and routine.entity_id in learner.skip()) or (
                    learner.feedback is not None and learner.feedback.offers_blocked(routine.entity_id)):
                continue
            if (blocked(self.hass, routine.entity_id) or sensitive(self.hass, routine.entity_id)
                    or asks_first(self.hass, self.options, routine.entity_id)):
                continue
            config = routine_automation(routine)
            if config is None:
                continue
            days, hits = (routine.proof_days, routine.proof_hits) if routine.proven else await self._backtest(brain, learner, routine)
            from .learning import PROVE_DAYS, PROVE_SHARE

            if days < PROVE_DAYS or hits < PROVE_SHARE * days or not (await async_check_automation(self.hass, config))["ok"]:
                continue
            from .rehearse import async_rehearse

            tried = await async_rehearse(self.hass, brain.ledger, config)
            if (not tried["ok"] or not tried["runs"] or tried["against"] > MAX_AGAINST * tried["runs"]
                    or tried["unknown_conditions"]
                    or tried["wanted"] + tried["already"] < PROVE_SHARE * tried["runs"]):
                continue
            said = routine.describe().rstrip(".")
            if self.ideas.add(idea, "draft", f"Make an automation for this: {said[0].lower()}{said[1:]}",
                              f"it happened on {routine.evidence()}, and on {hits} of {days} other days I checked. "
                              f"I rehearsed it: {tried['says']}",
                              {"routine": routine.id, "config": config, "entity": routine.entity_id}):
                routine.suggested = dt_util.utcnow().isoformat()  # so it isn't asked aloud as well
                learner._save()
                waiting.add(idea)
                keep.append(idea)
        return keep

    async def _backtest(self, brain: Any, learner: Any, routine: Any) -> tuple[int, int]:
        """(days it applied to, days it happened) in the ledger from before the fortnight it was learned from."""
        from .learning import _DAYTYPES, PROVE_WINDOW, WINDOW_DAYS

        learned = dt_util.parse_datetime(routine.learned or "")
        if learned is None:
            return 0, 0
        until = dt_util.as_local(learned).date() - timedelta(days=WINDOW_DAYS)
        since = dt_util.utcnow().timestamp() - HISTORY_DAYS * 86400
        rows = await brain.ledger.async_changes(entities=[routine.entity_id], since=since, limit=ROWS)
        first = await brain.ledger.async_first()
        if first is None:
            return 0, 0
        day = dt_util.as_local(dt_util.utc_from_timestamp(max(first, since))).date() + timedelta(days=1)
        changes = [dt_util.as_local(dt_util.utc_from_timestamp(r["ts"])) for r in rows
                   if r["new"] == routine.state and r["old"] not in adapt.DEAD and r["cause"] in ("person", "voice", "device")]
        days = hits = 0
        while day < until:
            if _DAYTYPES.get(routine.days, lambda d: True)(day) and (due := learner.minute_today(routine, day)) is not None:
                days += 1
                hits += any(c.date() == day and abs(c.hour * 60 + c.minute - due) <= PROVE_WINDOW for c in changes)
            day += timedelta(days=1)
        return days, hits

    # ----- drifting from normal ---------------------------------------------------------------
    async def _drift(self, brain: Any) -> list[dict[str, Any]]:
        from homeassistant.helpers import device_registry as dr, entity_registry as er

        now = dt_util.utcnow().timestamp()
        since = now - drift.WEEKS * 7 * drift.DAY
        offset = dt_util.now().utcoffset().total_seconds()
        first = await brain.ledger.async_first()
        if first is None:
            return []
        db = brain.db
        offline = await db.call(lambda conn: db.went_offline(conn, since))
        counts = await db.call(lambda conn: db.daily_counts(conn, since, ["sensor", "binary_sensor"], offset))
        ents, devs = er.async_get(self.hass), dr.async_get(self.hass)
        drops = [(ts, entry.device_id) for ts, e in offline if (entry := ents.async_get(e)) is not None and entry.device_id]
        days: dict[str, dict[int, int]] = {}
        for entity_id, day, n in counts:
            entry = ents.async_get(entity_id)
            if entry is None or not entry.device_id or entry.entity_category or entry.hidden_by:
                continue  # a sensor on a real device; not a template or a setting
            days.setdefault(entity_id, {})[day] = n

        def fine(entity_id: str) -> bool:
            st = self.hass.states.get(entity_id)
            return st is not None and st.state not in adapt.DEAD

        quiet, chatty = drift.sensors(days, int((now + offset) // drift.DAY), int((max(first, since) + offset) // drift.DAY), fine)
        out: list[dict[str, Any]] = []
        for item in drift.dropping(drops, now, max(first, since)):
            device = devs.async_get(item["device"])
            if device is None or device.disabled_by:
                continue
            name = device.name_by_user or device.name or item["device"]
            usual = "not at all" if not item["usual"] else f"about {item['usual']:g} a week"
            out.append({"kind": "wear", "name": f"{name} drifting", "device": name, "device_id": item["device"],
                        "text": f"{name} has started dropping offline: {item['times']} times this week, {usual} in the {item['weeks']} weeks before"})
        for item in quiet:
            entry = ents.async_get(item["entity"])
            name = self.hass.states.get(item["entity"]).name
            out.append({"kind": "wear", "name": f"{name} gone quiet", "entity_id": item["entity"], "device_id": entry.device_id,
                        "text": f"{name} says it's online but hasn't changed for {item['days']} days, and it used to change every day"})
        for item in chatty:
            entry = ents.async_get(item["entity"])
            st = self.hass.states.get(item["entity"])
            if st is None:
                continue
            out.append({"kind": "wear", "name": f"{st.name} chattering", "entity_id": item["entity"], "device_id": entry.device_id,
                        "text": f"{st.name} is changing about {item['now']} times a day, and it used to be about {item['usual']}"})
        return out[:6]

    def issues(self) -> list[dict[str, Any]]:
        """For House health."""
        return list(self._drifting) if self.enabled else []

    # ----- did it help? -----------------------------------------------------------------------
    def _judge(self, acts: list[dict[str, Any]], *, history_complete: bool = True,
               manual_on: list[dict[str, Any]] | None = None) -> None:
        now = dt_util.utcnow()
        for item in self.ideas.done:
            when = dt_util.parse_datetime(item.get("time") or "")
            if item.get("outcome") or item["kind"] not in KINDS or when is None or now - when < JUDGE_AFTER:
                continue
            data = item["data"]
            if item["kind"] == "adapt_motion":
                outcome, why = self._judge_motion(item, acts, when, history_complete, manual_on)
                self.ideas.settle(item, outcome, why)
                continue
            since = [a for a in acts if a["ts"] > when.timestamp()]
            if item["kind"] == "draft":
                mine = [a for a in since if a["entity"] == data["entity"] and a["who"] == data["config"]["alias"]]
                if len(mine) < adapt.MIN_DAYS:
                    continue  # it hasn't done enough yet to tell
            elif item["kind"] == "adapt_stop":
                outcome, why = self._judge_stop(item, when, manual_on)
                self.ideas.settle(item, outcome, why)
                continue
            else:
                mine = [a for a in since if a["entity"] == data["entity"] and a["who"] == data["who"] and a["to"] == data["to"]]
            back = sum(a["put_back"] for a in mine)
            ok = back * 4 <= len(mine) if item["kind"] == "draft" else back * 2 <= data["times"] / 2
            self.ideas.settle(item, "helped" if ok else "did not help",
                              f"put back {back} time{'s' if back != 1 else ''} since"
                              + ("" if item["kind"] == "draft" else f", {data['times']} in the fortnight before"))

    def _judge_stop(self, item: dict[str, Any], when: datetime,
                     manual_on: list[dict[str, Any]] | None) -> tuple[str, str]:
        """A disabled automation's empty action history is not proof of benefit or continuous disablement."""
        unknown = ("unverified", "Not enough verified evidence to judge the stopped automation")
        binding = (item.get("undo") or {}).get("stop_source")
        state, current = self._stop_source(item["data"].get("automation"))
        if (not binding or binding != current or state is None
                or state.last_changed > dt_util.utcnow()
                or state.attributes.get("restored") or state.attributes.get("assumed_state")):
            return unknown
        if state.state == "off":
            return "unverified", "The automation is currently off; its effect is unverified"
        if state.state != "on":
            return unknown
        # Do not mistake a restart, replacement, attribute refresh, or another
        # automation's command for a deliberate reversal of this approved change.
        # The existing ledger read contains signed off-to-on transitions only.
        changed = state.last_changed.timestamp()
        deadline = (when + JUDGE_AFTER).timestamp()
        if when.timestamp() < changed <= deadline and any(
                row["entity"] == state.entity_id and abs(row["ts"] - changed) <= 1
                for row in (manual_on or [])):
            return "did not help", "A recorded enable reversed the approved stop"
        return "unverified", "The automation is currently on; its effect is unverified"

    def _judge_motion(self, item: dict[str, Any], acts: list[dict[str, Any]], when: datetime,
                      history_complete: bool, manual_on: list[dict[str, Any]] | None) -> tuple[str, str]:
        """Verify recorded opportunities under the exact applied rule, never a quiet/empty ledger alone."""
        unknown = ("unverified", "Not enough verified motion-light evidence")
        data, undo = item["data"], item.get("undo") or {}
        rule = self._motion_rule(data["entity"])
        scope = undo.get("proof_scope")
        rt = self._rt()
        if (rule is None or not scope or rule.id != undo.get("rule")
                or rt.motion_lights.adaptation_scope(rule) != scope):
            return unknown
        start, end = data.get("start"), data.get("end")
        if not all(type(x) is int and 0 <= x < adapt.DAY for x in (start, end)) or start == end:
            return unknown
        deadline = when + JUDGE_AFTER
        opportunities, actual_on = [], []
        for row in rt.timeline.items:
            proof = row.get("motion_proof")
            if row["kind"] != "light" or not isinstance(proof, dict) or proof.get("scope") != scope:
                continue
            observed = dt_util.parse_datetime(row.get("time") or "")
            if observed is None or not when < observed <= deadline:
                continue
            ts = observed.timestamp()
            if not adapt.inside(adapt._minute(ts), start, end):
                continue  # not the original problem window, even if the new quiet times are wider
            if proof.get("kind") == "quiet":
                opportunities.append(ts)
            elif proof.get("kind") == "on":
                actual_on.append(ts)
        reversals = {a["ts"] for a in acts if a["put_back"] and a["entity"] == data["entity"]
                     and a["cause"] == "sentient" and a["who"] == MOTION and a["to"] == "on"
                     and when.timestamp() < a["ts"] <= deadline.timestamp() - adapt.WITHIN
                     and any(-1 <= a["ts"] - ts <= 30 for ts in actual_on)}
        # Someone deliberately switching the same light back on immediately
        # after a verified suppression is also contrary evidence. Do not guess
        # at unsigned device changes or another automation's actions.
        reversals.update(r["ts"] for r in (manual_on or []) if r["entity"] == data["entity"]
                         and when.timestamp() < r["ts"] <= deadline.timestamp()
                         and any(0 <= r["ts"] - ts <= adapt.WITHIN for ts in opportunities))
        days = len({adapt._night(ts) for ts in opportunities})
        if len({adapt._night(ts) for ts in reversals}) >= 2 and len(reversals) * 4 > data["times"]:
            return "did not help", f"Motion-light change reversed on {len({adapt._night(ts) for ts in reversals})} observed days"
        if history_complete and manual_on is not None and not reversals and days >= adapt.MIN_DAYS:
            return "helped", f"Quiet-time opportunities observed on {days} days, with no matching recorded reversals"
        return unknown

    # ----- a yes, and a "put that back" -------------------------------------------------------
    def _off(self) -> dict[str, Any] | None:
        return None if self.enabled else {"error": "The background thinker is switched off"}

    async def _do_motion(self, data: dict[str, Any]) -> dict[str, Any]:
        if off := self._off():
            return off
        rule = self._motion_rule(data["entity"])
        if rule is None:
            return {"error": "That motion light has gone or is switched off"}
        window = self._motion_window(data)
        if window is None:
            return {"error": "Its quiet times have changed since, so I left them"}
        undo = {"rule": rule.id, "respect_quiet": rule.respect_quiet, "quiet_start": rule.quiet_start, "quiet_end": rule.quiet_end}
        new = {"respect_quiet": True, "quiet_start": adapt.clock(window[0]), "quiet_end": adapt.clock(window[1])}
        lights = self._rt().motion_lights
        applied = lights.upsert({"id": rule.id, **new})
        return {"undo": {**undo, "set": new, "proof_scope": lights.adaptation_scope(applied)}}

    async def _undo_motion(self, undo: dict[str, Any]) -> dict[str, Any]:
        lights = self._rt().motion_lights
        rule = lights.rules.get(undo["rule"])
        if rule is None or any(getattr(rule, k) != v for k, v in undo["set"].items()):
            return {"error": "That motion light has been changed since, so I left it alone"}
        lights.upsert({"id": rule.id, **{k: undo[k] for k in ("respect_quiet", "quiet_start", "quiet_end")}})
        return {"done": True}

    async def _do_condition(self, data: dict[str, Any]) -> dict[str, Any]:
        if off := self._off():
            return off
        config, item_id = await self._automation(data["who"])
        if config is None or item_id != data["automation"] or not self._only_does(config, data["entity"]):
            return {"error": "That automation has changed since, so I left it alone"}
        conditions = config.get("conditions", config.get("condition")) or []
        conditions = conditions if isinstance(conditions, list) else [conditions]
        return await async_change_automation(self.hass, item_id, config, {"conditions": [
            *conditions, {"condition": "time", "after": f"{adapt.clock(data['end'])}:00", "before": f"{adapt.clock(data['start'])}:00"}]})

    async def _undo_automation(self, undo: dict[str, Any]) -> dict[str, Any]:
        return await async_put_back_automation(self.hass, undo)

    def _automation_entity(self, item_id: str) -> str | None:
        return next((s.entity_id for s in self.hass.states.async_all("automation") if s.attributes.get("id") == item_id), None)

    def _stop_source(self, item_id: str | None) -> tuple[Any, list | None]:
        """Resolve one exact automation and bind its registry identity, not just a reusable alias."""
        try:
            from homeassistant.helpers import entity_registry as er

            if not item_id:
                return None, None
            states = [s for s in self.hass.states.async_all("automation") if s.attributes.get("id") == item_id]
            if len(states) != 1:
                return None, None
            state = states[0]
            entry = er.async_get(self.hass).async_get(state.entity_id)
            binding = [entry.id, entry.unique_id, entry.platform, entry.config_entry_id] if entry and not entry.disabled_by else None
            return state, binding
        except Exception:  # noqa: BLE001 - missing proof must not prevent the approved change
            _LOGGER.debug("Stopped automation source could not be verified", exc_info=True)
            return None, None

    async def _switch(self, item_id: str, on: bool) -> bool:
        from .own import own_context

        entity_id = self._automation_entity(item_id)
        if entity_id is None:
            return False
        await self.hass.services.async_call("automation", "turn_on" if on else "turn_off", {"entity_id": entity_id},
                                            blocking=True, context=own_context(self.hass, "an idea someone said yes to"))
        st = self.hass.states.get(entity_id)
        return st is not None and st.state == ("on" if on else "off")

    async def _do_stop(self, data: dict[str, Any]) -> dict[str, Any]:
        if off := self._off():
            return off
        before, source = self._stop_source(data["automation"])
        if not await self._switch(data["automation"], False):
            return {"error": "I couldn't switch that automation off"}
        after, current = self._stop_source(data["automation"])
        verified = (source and source == current and before is not None and before.state == "on"
                    and after is not None and after.state == "off"
                    and not any(s.attributes.get("restored") or s.attributes.get("assumed_state") for s in (before, after)))
        return {"undo": {"automation": data["automation"], **({"stop_source": source} if verified else {})}}

    async def _undo_stop(self, undo: dict[str, Any]) -> dict[str, Any]:
        return {"done": True} if await self._switch(undo["automation"], True) else {"error": "I couldn't switch it back on"}

    async def _do_draft(self, data: dict[str, Any]) -> dict[str, Any]:
        from .skills import CONF_AUTOMATION_BUILDER, async_check_automation, async_save_automation

        if off := self._off():
            return off
        if not self.options.get(CONF_AUTOMATION_BUILDER):
            return {"error": "Building automations is switched off (Settings → Extra skills)"}
        learner = self._rt().learner
        routine = learner.routines.get(data["routine"])
        if routine is not None and routine.adopted:
            return {"error": "I already do that as a learned routine"}
        checked = await async_check_automation(self.hass, data["config"])
        if not checked["ok"]:
            return {"error": " ".join(checked["problems"])}
        saved = await async_save_automation(self.hass, data["config"])
        if not saved.get("saved"):
            return {"error": saved.get("error") or "It couldn't be saved"}
        learner.dismiss(data["routine"], penalise=False)  # the automation does it now: never offered as a routine too
        return {"undo": {"automation": saved["id"]}, **({"note": saved["note"]} if saved.get("note") else {})}

    async def _undo_draft(self, undo: dict[str, Any]) -> dict[str, Any]:
        # switched off, not deleted: it's a real automation now, and may have been edited since
        return {"done": True} if await self._switch(undo["automation"], False) else {"error": "I couldn't switch it off"}

    def summary(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "last": self.last, "waiting": len(self.ideas.listing()), **self.ideas.results()}
