"""Trust levels: how much the house may do by itself, per kind of device.

For what Sentient decides to do on its own — routines it learned and was told to take over, and warming
the heating before people get up — each kind of device has a level:

* **do** — just do it (as before);
* **tell** — say what it's doing, then do it;
* **ask** — ask first, and only do it on a yes (nothing happens if nobody answers).

Garage doors and gates always ask; locks and the alarm are never done by the house at all. After a run of
yeses, the self-check suggests it stops asking — on the Mind page, changed only on a yes. The other way too:
when people keep putting back what it did on its own (three times, on two different days, in a fortnight), the
self-check suggests one rung more caution. With "Earn its freedom" on (freedom.py) one put-back drops a rung at once
and a good run earns it back; the setting itself, the most it may do, is only ever changed on a yes.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from copy import deepcopy
import logging
from datetime import timedelta
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_TRUST_COVERS, CONF_TRUST_HEATING, CONF_TRUST_LIGHTS, CONF_TRUST_SWITCHES, DOMAIN
from .reasons import because

_LOGGER = logging.getLogger(__name__)
LEVELS = ["do", "tell", "ask"]
KINDS = {"lights": CONF_TRUST_LIGHTS, "switches": CONF_TRUST_SWITCHES, "blinds": CONF_TRUST_COVERS,
         "heating": CONF_TRUST_HEATING}
ALWAYS_ASK = {"garage", "gate", "door"}  # cover device classes
_UNCERTAIN = object()
YES_RUN = 5  # yeses in a row before it offers to stop asking
UNDO_WINDOW = timedelta(minutes=2)  # put back within this long after it acted by itself counts as a reversal
REVERSAL_DAYS = 14
REVERSALS_MIN, REVERSAL_DAYS_MIN = 3, 2  # reversals, on at least this many different days, before it suggests
STEP_DOWN_KINDS = {"lights", "switches", "heating"}  # blinds already ask for doors; locks and the alarm are never done


def kind_of(hass: HomeAssistant, entity_id: str) -> str:
    domain = entity_id.split(".", 1)[0]
    return {"light": "lights", "cover": "blinds", "climate": "heating", "water_heater": "heating"}.get(domain, "switches")


class Trust:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.trust")
        self.yes_run: dict[str, int] = {}
        # kind -> [UTC timestamp, the level it was at] each time someone put back what the house had just done
        self.reversals: dict[str, list[list[Any]]] = {}
        # entity -> what it did by itself at do/tell: kind, level, how it looked before, when, and whether it landed
        self._acted: dict[str, dict[str, Any]] = {}
        self._stopped = False
        self._busy: set[str] = set()
        self._unsub = None
        self._settling: dict[str, Callable[[], None]] = {}  # entity -> the check that nobody put it back
        self.freedom: Any = None  # set by the runtime: what each kind has earned, within what Settings allows

    async def async_start(self) -> None:
        self._stopped = False
        data = await self._store.async_load() or {}
        self.yes_run = dict(data.get("yes_run") or {})
        self.reversals = {k: [[float(r[0]), r[1]] for r in v if isinstance(r, list) and len(r) == 2
                              and isinstance(r[0], (int, float)) and r[1] in LEVELS]
                          for k, v in (data.get("reversals") or {}).items() if k in KINDS and isinstance(v, list)}
        self._trim()
        if self._unsub is None:
            self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed)

    def async_stop(self) -> None:
        self._stopped = True
        self._acted.clear()
        for cancel in self._settling.values():
            cancel()
        self._settling.clear()
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    def _save(self) -> None:
        # an extra key in the same store: no storage version change
        self._store.async_delay_save(lambda: {"yes_run": self.yes_run, "reversals": self.reversals}, 5)

    def _trim(self) -> None:
        cutoff = dt_util.utcnow().timestamp() - REVERSAL_DAYS * 86400
        self.reversals = {k: [r for r in v if r[0] >= cutoff] for k, v in self.reversals.items()}
        self.reversals = {k: v for k, v in self.reversals.items() if v}

    @staticmethod
    def _look(state: Any) -> tuple[Any, ...]:
        """What a person would put back: on/off, and the setpoints for heating (not the room temperature)."""
        a = state.attributes
        return (state.state, a.get("temperature"), a.get("target_temp_low"), a.get("target_temp_high"))

    def _remember_acted(self, entity_id: str, level: str, before: Any) -> None:
        if before is None:
            return
        kind = kind_of(self.hass, entity_id)
        if kind not in STEP_DOWN_KINDS:
            return
        now = self.hass.states.get(entity_id)
        landed = now is not None and self._look(now) != self._look(before)
        self._acted[entity_id] = {"kind": kind, "level": level, "before": self._look(before),
                                  "at": dt_util.utcnow(), "landed": landed}
        if self.freedom is None or not self.freedom.enabled:
            return
        if (cancel := self._settling.pop(entity_id, None)) is not None:
            cancel()
        mine = self._acted[entity_id]

        @callback
        def _stood(_now: Any) -> None:
            """Two minutes on and nobody put it back: a good one."""
            self._settling.pop(entity_id, None)
            if self._acted.get(entity_id) is mine and mine["landed"]:
                self._acted.pop(entity_id, None)
                self.freedom.good(kind, "nobody put it back")

        self._settling[entity_id] = async_call_later(self.hass, UNDO_WINDOW.total_seconds() + 1, _stood)

    @callback
    def _changed(self, event: Event) -> None:
        """Someone put back what the house had just done by itself: one reversal for that kind."""
        entity_id = event.data.get("entity_id")
        acted = self._acted.get(entity_id) if entity_id else None
        if acted is None or self._stopped:
            return
        if dt_util.utcnow() - acted["at"] > UNDO_WINDOW:
            self._acted.pop(entity_id, None)
            return
        new = event.data.get("new_state")
        if new is None or new.state in ("unknown", "unavailable"):
            return
        if self._look(new) != acted["before"]:
            acted["landed"] = True  # what it did has shown up
            return
        if not acted["landed"]:
            return  # nothing had changed yet: an attribute update, not a reversal
        context = event.context
        from .own import is_own

        self._acted.pop(entity_id, None)
        if context.parent_id is not None or is_own(self.hass, context):
            return  # an automation, a script or the house itself: not a person undoing it
        self.reversals.setdefault(acted["kind"], []).append([dt_util.utcnow().timestamp(), acted["level"]])
        self._trim()
        self._save()
        if self.freedom is not None:
            self.freedom.bad(acted["kind"], f"someone put the {new.name} back")

    def answered_step_down(self, kind: str) -> None:
        """The suggestion was answered (or the level changed): start counting afresh for that kind."""
        if self.reversals.pop(kind, None) is not None:
            self._save()

    def level(self, entity_id: str) -> str:
        st = self.hass.states.get(entity_id)
        if entity_id.startswith("cover.") and st is not None and st.attributes.get("device_class") in ALWAYS_ASK:
            return "ask"
        from .ask_label import asks_first

        if asks_first(self.hass, self.options, entity_id):
            return "ask"  # labelled "ask first" in Home Assistant
        kind = kind_of(self.hass, entity_id)
        if self.freedom is not None:
            return self.freedom.level(kind)
        value = self.options.get(KINDS[kind], "do")
        return value if value in LEVELS else "do"

    async def async_act(self, entity_id: str, doing: str, asking: str, run: Callable[[], Awaitable[Any]],
                        why: str, *, valid: Callable[[], bool] | None = None,
                        state_matches: Callable[[Any, Any], bool] | None = None) -> str:
        """Submit a current action using its configured trust level; a submission is not physical verification."""
        from .never import blocked
        rt = self._rt()
        if rt is None:
            return "not asked"
        level = self.level(entity_id)
        options, values = self.options, deepcopy(self.options)
        speech = rt.speech
        stamp = (getattr(speech, '_privacy_generation', 0), getattr(speech, '_guest_generation', 0))
        before = self.hass.states.get(entity_id)
        expires, consumed = dt_util.utcnow() + timedelta(minutes=2), False
        def policy_current():
            return (not self._stopped and self._rt() is rt and self.options is options and self.options == values
                    and stamp == (getattr(speech, '_privacy_generation', 0), getattr(speech, '_guest_generation', 0)))
        def current():
            state = self.hass.states.get(entity_id)
            return (policy_current() and dt_util.utcnow() < expires and self.level(entity_id) == level
                    and entity_id.split('.', 1)[0] not in ('lock', 'alarm_control_panel')
                    and not blocked(self.hass, entity_id) and before is not None and state is not None
                    and state.state not in ('unknown', 'unavailable')
                    and (state_matches(before, state) if state_matches else
                         state.state == before.state and state.attributes == before.attributes)
                    and (valid is None or valid()))
        async def submit():
            if entity_id in self._busy or not current():
                return False
            self._busy.add(entity_id)
            try:
                return await run() is not False
            except Exception as err:
                _LOGGER.warning('Background action for %s did not finish; no retry: %s', entity_id, err)
                return _UNCERTAIN
            finally:
                self._busy.discard(entity_id)
        if not current():
            return "not asked"
        if level == "do":
            sent = await submit()
            if sent is True:
                self._remember_acted(entity_id, level, before)
            return "unconfirmed" if sent is _UNCERTAIN else "done" if sent else "not asked"
        if level == "tell":
            with because(why):
                await speech.async_say(f"{doing}.", "low", None, source="trust")
            sent = await submit()
            if sent is True:
                self._remember_acted(entity_id, level, before)
            return "unconfirmed" if sent is _UNCERTAIN else "done" if sent else "not asked"
        kind = kind_of(self.hass, entity_id)
        async def answered(answer: str) -> str:
            nonlocal consumed
            if consumed:
                return "That answer has already been handled. No further action was taken."
            consumed = True
            if not current():
                return "Things have changed since I asked. No action was taken; please ask again."
            if answer == "yes":
                sent = await submit()
                if sent is _UNCERTAIN:
                    return "The request did not finish. I cannot confirm whether it happened, and I haven't retried it. Please check the device."
                if not sent:
                    return "Things have changed since I asked. No action was taken; please ask again."
                if policy_current():
                    self.yes_run[kind] = self.yes_run.get(kind, 0) + 1
                    self._save()
                    if self.freedom is not None:
                        self.freedom.good(kind, "you said yes")
                return "Request sent."
            self.yes_run[kind] = 0
            self._save()
            if answer == "no" and self.freedom is not None:
                self.freedom.no(kind)
            return "Okay, I'll leave it." if answer == "no" else "Right, it's already sorted."
        with because(why):
            result = await speech.async_ask(asking, source="trust", on_answer=answered,
                extra_prompt="If they say yes, do exactly that and nothing else; if no, leave it.")
        if not policy_current():
            return "not asked"
        if not result.spoken:
            rt.timeline.add("mode", f"Didn't {asking[9:].rstrip('?')}" if asking.startswith("Shall I ") else f"Didn't: {asking}",
                            "set to ask first, and couldn't ask")
            return "not asked"
        return "asked"

    def findings(self) -> list[dict[str, Any]]:
        """Kinds it asks about that always get a yes — for the self-check's suggestions."""
        out = []
        for kind, n in self.yes_run.items():
            if n >= YES_RUN and self.options.get(KINDS.get(kind, ""), "do") == "ask":
                out.append({"kind": "trust", "about": kind,
                            "text": f"You've said yes the last {n} times I asked before doing something with the {kind}"})
        self._trim()
        for kind, found in self.reversals.items():
            level = self.options.get(KINDS.get(kind, ""), "do")
            if self.freedom is not None and self.freedom.enabled:
                break  # it has already dropped back by itself
            if kind not in STEP_DOWN_KINDS or level not in ("do", "tell"):
                continue  # already asks: nothing more cautious to suggest
            times = [r[0] for r in found if r[1] == level]  # only what was put back at the level it's at now
            days = {dt_util.as_local(dt_util.utc_from_timestamp(t)).date() for t in times}
            if len(times) >= REVERSALS_MIN and len(days) >= REVERSAL_DAYS_MIN:
                more = LEVELS[LEVELS.index(level) + 1]  # one rung only, never two
                out.append({"kind": "trust_down", "about": kind, "suggest": more,
                            "evidence": {"reversals": len(times), "days": len(days)},
                            "text": (f"What I did by myself with the {kind} was put back {len(times)} times on "
                                     f"{len(days)} different days in the last fortnight")})
        return out
