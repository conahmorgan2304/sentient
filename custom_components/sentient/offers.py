"""Offers: the house asks when someone walks in — "fancy a brew?", "shall I put the heating on?".

Each offer (set up on the Settings page) has rooms, times of day, conditions (the kettle hasn't been
used for a while; it's below 18°), a few ways of asking and the actions for a yes. The question
opens the microphone; the voice agent answers through sentient_accept_offer. Saying no counts as
feedback, so an offer that keeps getting turned down is asked less.

One that's accepted five times running, on at least three days, earns one more question: shall it do that from now on,
without asking? Only a yes to that makes it automatic. It then says what it's doing and does it, and switching it
straight back hands the offer back to asking. Never locks, alarms, garage doors or gates, nor a script or anything else
it can't see into, and trust levels and "ask first" labels still make it ask.
"""

from __future__ import annotations

import re

from copy import deepcopy
from datetime import datetime, timedelta
import logging
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import CONF_OFFERS_FROM_NOW_ON
from .items import Items
from .reasons import because
from .numeric import finite_float
from .kinds import in_windows, variant
from .presence import ActivityTracker, area_of
from .shortcuts import async_run_actions

_LOGGER = logging.getLogger(__name__)
ANSWER_FOR = timedelta(minutes=2)
YES_RUN, YES_DAYS = 5, 3  # yeses in a row, on at least this many days, before it asks to stop asking
ASK_AGAIN = timedelta(days=30)  # after a no to that
UNDO_WINDOW = 120  # seconds: put back within this long of doing it by itself hands the offer back
BY_HAND_AFTER = 2  # seconds: a light going back sooner than this is the light settling
LEARNT = ("last", "auto", "yes_run", "yes_days", "auto_asked")  # what it keeps about an offer, not what it does
PLAIN = {"light", "switch", "fan", "climate", "humidifier", "media_player", "input_boolean", "cover"}


_I_CAN = re.compile(r"\b(?:shall|should|can|could) i ([^?.!{}]+)\?|\bi can ([^?.!{}]+)[?.!]", re.I)
_SHALL_I = re.compile(r"\b(?:shall|should|can|could) i ([^?.!]+)[?.!]", re.I)


def agreed(question: str) -> str:
    """What to say after a yes, from the question asked: "Shall I put the kettle on?" -> "Okay, I'll put the kettle on." """
    if found := _SHALL_I.search(question or ""):
        return f"Okay, I'll {found.group(1).strip()}."
    return "Okay, I'll do that now."


def version(offer):
    return deepcopy({k: v for k, v in offer.items() if k not in LEARNT})


def targets_of(actions: Any) -> list[str]:
    """The devices some actions name, or [] if any of them does more than set plain, named devices."""
    found: list[str] = []
    for action in actions if isinstance(actions, list) else []:
        if not isinstance(action, dict) or set(action) - {"action", "service", "target", "data", "metadata", "alias", "enabled"}:
            return []
        target, data = action.get("target") or {}, action.get("data") or {}
        if not isinstance(target, dict) or not isinstance(data, dict) or set(target) - {"entity_id"} or (
                {"area_id", "device_id", "floor_id", "label_id"} & set(data)):
            return []
        ids = target.get("entity_id") or data.get("entity_id") or []
        ids = [ids] if isinstance(ids, str) else ids
        domain = str(action.get("action") or action.get("service") or "").split(".", 1)[0]
        if not ids or not isinstance(ids, list) or domain not in PLAIN | {"homeassistant"} or not all(
                isinstance(e, str) and re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", e) and e.split(".", 1)[0] in PLAIN for e in ids):
            return []
        found += [e for e in ids if e not in found]
    return found


def can_be_automatic(hass: HomeAssistant, actions: Any) -> bool:
    from .self_repair import sensitive

    ids = targets_of(actions)
    return bool(ids) and not any(sensitive(hass, e) for e in ids)


def doing(offer: dict[str, Any]) -> str:
    """What a yes does, in the offer's own words: "put the kettle on"."""
    for line in str(offer.get("questions") or "").splitlines():
        if found := _I_CAN.search(line):
            return (found.group(1) or found.group(2)).strip()
    return f"do “{offer['name']}”"


GAP = timedelta(minutes=5)  # never two offers on top of each other


def reading_attr(st, name: str) -> float | None:
    return finite_float(st.attributes.get(name))


def reading(hass: HomeAssistant, entity_id: str | None) -> float | None:
    st = hass.states.get(entity_id) if entity_id else None
    if st is None:
        return None
    value = st.attributes.get("current_temperature") if st.domain in ("climate", "water_heater") else st.state
    return finite_float(value)


class Offers:
    def __init__(self, hass: HomeAssistant, items: Items, runtime: Callable[[], Any]) -> None:
        self.hass = hass
        self.items = items
        self._rt = runtime
        self._last_any: datetime | None = None
        self._unsub = None
        self._watching: dict[str, Callable[[], None]] = {}  # offer -> stop watching what it did by itself
        self._generation = 0
        self._stopped = False

    @callback
    def async_start(self) -> None:
        self._stopped = False
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        self._generation += 1
        for stop in list(self._watching.values()):
            stop()
        self._watching.clear()
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def _changed(self, event: Event) -> None:
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if new is None or old is None or new.state != "on" or old.state == "on":
            return
        if not ActivityTracker.is_presence(new) or not self.items.items:
            return
        area = area_of(self.hass, new.entity_id)
        if area is None:
            return
        profile = getattr(self._rt(), "profiles", None)
        if profile is not None and not (profile.for_area(area) or {}).get("offers", True):
            return  # this room doesn't take offers
        for offer in self.items.enabled():
            if area in (offer.get("areas") or []) and self.ready(offer):
                run = self.async_do if self.automatic(offer) else self.async_ask
                self.hass.async_create_task(run(offer, area, force=False))
                break

    # ----- from now on ------------------------------------------------------------------------
    @property
    def _learning(self) -> bool:
        return bool(self._rt().options.get(CONF_OFFERS_FROM_NOW_ON, True))

    def automatic(self, offer: dict[str, Any]) -> bool:
        """It was told not to ask, and everything that could still make it ask agrees."""
        trust = getattr(self._rt(), "trust", None)
        return bool(offer.get("auto") and self._learning and can_be_automatic(self.hass, offer.get("actions"))
                    and trust is not None and all(trust.level(e) != "ask" for e in targets_of(offer["actions"])))

    def _earned(self, offer: dict[str, Any]) -> bool:
        """Time to ask whether to stop asking."""
        asked = dt_util.parse_datetime(offer.get("auto_asked") or "")
        return (not offer.get("auto") and int(offer.get("yes_run") or 0) >= YES_RUN and len(offer.get("yes_days") or []) >= YES_DAYS
                and (asked is None or dt_util.utcnow() - asked > ASK_AGAIN) and self.automatic({**offer, "auto": True}))

    def edited(self, old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
        """Saved on the Settings page. A yes was to what it did then: different actions start again."""
        if (new.get("actions") or []) != (old.get("actions") or []):
            return {**new, "auto": False, "yes_run": 0, "yes_days": [], "auto_asked": None}
        return {**new, **{k: old[k] for k in ("yes_run", "yes_days", "auto_asked") if k in old}}  # an old form can't undo these

    def _hand_back(self, offer: dict[str, Any], why: str) -> None:
        self.items.update(offer["id"], auto=False, yes_run=0, yes_days=[])
        self._rt().timeline.add("mind", f"“{offer['name']}”: I'll ask first again", why)

    async def async_do(self, offer: dict[str, Any], area: str | None = None, *, force: bool = False) -> dict[str, Any]:
        """An offer it was told to stop asking about: say so, then do it."""
        rt = self._rt()
        if self._stopped or not self.ready(offer) or self._warm_enough(offer, area):
            return {"error": "That offer is no longer ready"}
        now = dt_util.utcnow()
        self._last_any = now
        self.items.update(offer["id"], last=now.isoformat())
        expected = version(offer)
        with because(f"{self.why(offer, area)}; you said to do it from now on"):
            await rt.speech.async_say(f"I'll {doing(offer)}.", "low", None, source=f"offer:{offer['name']}")
        ids = targets_of(offer["actions"])
        before = {e: self.hass.states.get(e) for e in ids}
        self._watch(offer, before)
        return await self.async_accept(offer["id"], True, expected=expected, allowed=lambda: self.automatic(offer), by_itself=True)

    def _watch(self, offer: dict[str, Any], before: dict[str, Any]) -> None:
        """For two minutes: did anyone put it back?"""
        from .trust import Trust, kind_of

        offer_id, began = offer["id"], dt_util.utcnow()
        looked = {e: Trust._look(st) for e, st in before.items() if st is not None}
        landed: set[str] = set()
        freedom = getattr(self._rt(), "freedom", None)
        kinds = {kind_of(self.hass, e) for e in looked}
        if (stop := self._watching.pop(offer_id, None)) is not None:
            stop()

        def finish() -> None:
            self._watching.pop(offer_id, None)
            unsub_state()
            unsub_timer()

        @callback
        def changed(event: Event) -> None:
            new = event.data.get("new_state")
            if new is None or new.state in ("unknown", "unavailable"):
                return
            if Trust._look(new) != looked[new.entity_id]:
                landed.add(new.entity_id)
                return
            if new.entity_id not in landed or not self._by_hand(new, began):
                return
            finish()
            self._hand_back(offer, f"someone put the {new.name} straight back")
            if freedom is not None:
                freedom.bad(kind_of(self.hass, new.entity_id), f"someone put the {new.name} back")

        @callback
        def stood(_now: datetime) -> None:
            finish()
            if landed and freedom is not None:
                for kind in kinds:
                    freedom.good(kind, "nobody put it back")

        unsub_state = async_track_state_change_event(self.hass, list(looked), changed)
        unsub_timer = async_call_later(self.hass, UNDO_WINDOW, stood)
        self._watching[offer_id] = finish

    def _by_hand(self, state: Any, since: datetime) -> bool:
        """A person did it: known by name or voice or, for a light, at its own switch. A kettle clicks off by itself."""
        ledger = getattr(getattr(self._rt(), "brain", None), "ledger", None)
        cause = ledger.cause_of(state.context)[0] if ledger is not None else "person" if state.context.user_id else "device"
        return cause in ("person", "voice") or (
            cause == "device" and state.domain == "light" and (dt_util.utcnow() - since).total_seconds() >= BY_HAND_AFTER)

    def _warm_enough(self, offer: dict[str, Any], area: str | None) -> bool:
        room = self._room_reading(offer.get("below_entity"), area) if area and not offer.get("value_entity") else None
        return room is not None and offer.get("below") is not None and room >= float(offer["below"])

    def ready(self, offer: dict[str, Any], now: datetime | None = None) -> bool:
        rt = self._rt()
        now = now or dt_util.utcnow()
        local = dt_util.as_local(now)
        speech = rt.speech
        if self._stopped or not offer.get('enabled', True) or speech.guest_mode or speech.hushed() or speech.quiet_now():
            return False
        if self._last_any and now - self._last_any < GAP:
            return False
        if not in_windows(offer.get("times"), local):
            return False
        last = dt_util.parse_datetime(offer.get("last") or "")
        if last and now - last < timedelta(hours=float(offer.get("cooldown_hours") or 0)):
            return False
        if rt.feedback.offers_blocked(f"offer:{offer['id']}"):
            return False
        if idle := offer.get("idle_entity"):
            st = self.hass.states.get(idle)
            minutes = float(offer.get("idle_minutes") or 0)
            if st is None or st.state not in ("off", "standby", "idle") or now - st.last_changed < timedelta(minutes=minutes):
                return False
        if (below_entity := offer.get("below_entity")) and offer.get("below") is not None:
            value = reading(self.hass, below_entity)
            if value is None or value >= float(offer["below"]):
                return False
        if self._already_warming(offer):
            return False  # "shall I put the heating on?" when it's already set to warm up
        return True

    def _already_warming(self, offer: dict[str, Any]) -> bool:
        import json
        import re

        for entity_id in set(re.findall(r"climate\.[a-z0-9_]+", json.dumps(offer.get("actions") or []))):
            st = self.hass.states.get(entity_id)
            if st is None or st.state in ("off", "unavailable", "unknown"):
                continue
            target, current = reading_attr(st, "temperature"), reading_attr(st, "current_temperature")
            if st.attributes.get("hvac_action") == "heating" or (target is not None and current is not None and target > current + 0.3):
                return True
        # it's already set to what saying yes would set it to
        for action in offer.get("actions") or []:
            if not isinstance(action, dict) or str(action.get("action") or action.get("service")) != "climate.set_temperature":
                continue
            wanted = (action.get("data") or {}).get("temperature")
            ids = (action.get("target") or {}).get("entity_id") or (action.get("data") or {}).get("entity_id") or []
            for entity_id in [ids] if isinstance(ids, str) else ids:
                st = self.hass.states.get(entity_id)
                if st is None or st.state in ("off", "unavailable", "unknown") or wanted is None:
                    continue
                target = reading_attr(st, "temperature")
                try:
                    if target is not None and target >= float(wanted):
                        return True
                except (TypeError, ValueError):
                    continue
        return False

    def _room_reading(self, entity_id: str | None, area_id: str) -> float | None:
        """The room's own temperature, when the offer's reading is a thermostat in another room."""
        from .presence import area_of

        if not entity_id or area_of(self.hass, entity_id) == area_id:
            return None
        st = self.hass.states.get(entity_id)
        if st is None or st.domain not in ("climate", "sensor") or (
                st.domain == "sensor" and st.attributes.get("device_class") != "temperature"):
            return None
        a = ar.async_get(self.hass).async_get_area(area_id)
        chosen = getattr(a, "temperature_entity_id", None) if a else None
        found = []
        for sensor in self.hass.states.async_all("sensor"):
            if sensor.attributes.get("device_class") != "temperature":
                continue
            if (chosen and sensor.entity_id == chosen) or (not chosen and area_of(self.hass, sensor.entity_id) == area_id):
                if (value := finite_float(sensor.state)) is not None:
                    found.append(value)
        return found[0] if len(found) == 1 else None

    def _turn_up_instead(self, offer: dict[str, Any], value: float | None) -> str | None:
        """When the heating it would set is already on, ask to turn it up rather than to put it on.

        23 Nov: "It has dropped to 18 degrees in here. Shall I put the heating on?" — the heating was on, holding
        the 18 it was set to. Saying yes still sets the offer's temperature; only the question is put right."""
        for action in offer.get("actions") or []:
            if not isinstance(action, dict) or str(action.get("action") or action.get("service")) != "climate.set_temperature":
                continue
            wanted = finite_float((action.get("data") or {}).get("temperature"))
            ids = (action.get("target") or {}).get("entity_id") or (action.get("data") or {}).get("entity_id") or []
            for entity_id in [ids] if isinstance(ids, str) else ids:
                st = self.hass.states.get(entity_id)
                if st is None or st.state in ("off", "unavailable", "unknown") or wanted is None:
                    continue
                target = reading_attr(st, "temperature")
                now = f"It's {value:g} degrees in here" if value is not None else "It's a bit chilly in here"
                set_to = f", and the heating's on at {target:g}" if target is not None else ", and the heating's on"
                return f"{now}{set_to}. Shall I turn it up to {wanted:g}?"
        return None

    async def async_ask(self, offer: dict[str, Any], area: str | None = None, *, force=True) -> dict[str, Any]:
        rt = self._rt()
        if self._stopped or self.items.items.get(offer['id']) is not offer or (not force and not self.ready(offer)):
            return {'error': 'That offer is no longer ready'}
        generation, options = self._generation, rt.options
        privacy = (getattr(rt.speech, '_privacy_generation', 0), getattr(rt.speech, '_guest_generation', 0))
        expected = version(offer)
        now = dt_util.utcnow()
        until = now + ANSWER_FOR
        consumed = False
        def valid():
            return (not self._stopped and generation == self._generation and rt.options is options
                    and (getattr(rt.speech, '_privacy_generation', 0), getattr(rt.speech, '_guest_generation', 0)) == privacy and not rt.speech.guest_mode
                    and self.items.items.get(offer['id']) is offer and version(offer) == expected
                    and dt_util.utcnow() <= until)
        value = reading(self.hass, offer.get("value_entity") or offer.get("below_entity"))
        room = (self._room_reading(offer.get("below_entity"), area)
                if area and not offer.get("value_entity") else None)
        # live 14 Dec: walking into the living room (18.4) heard "it's 19 degrees in here" from the hallway thermostat
        if not force and self._warm_enough(offer, area):
            return {'error': 'That offer is no longer ready'}  # this room is warm enough: don't offer
        self._last_any = now
        self.items.update(offer["id"], last=now.isoformat())
        if room is not None:
            value = room
        if value is not None:
            value = round(value, 1)
        question = variant(offer.get("questions"), value=f"{value:g}" if value is not None else "") or f"Shall I {offer['name'].lower()}?"
        if (up := self._turn_up_instead(offer, value)) is not None:
            question = up
        from_now_on = not force and self._earned(offer)
        if from_now_on:
            self.items.update(offer["id"], auto_asked=now.isoformat())
            question = f"You've said yes to this {offer['yes_run']} times running. Shall I {doing(offer)} from now on, without asking?"
        targets = None
        if area:
            a = ar.async_get(self.hass).async_get_area(area)
            found = rt.speech.find_speaker(a.name if a else area)
            targets = [found] if found else None
        async def answered(kind: str) -> str:
            nonlocal consumed
            if consumed or not valid():
                return 'That offer is no longer awaiting an answer. Please ask again.'
            consumed = True
            if kind == "yes":
                out = await self.async_accept(offer["id"], True, expected=expected, allowed=valid, allow_disabled=force)
                if from_now_on and out.get("done"):
                    self.items.update(offer["id"], auto=True)
                    rt.timeline.add("mind", f"“{offer['name']}”: I'll do it from now on, without asking", "you said yes")
                    return f"Okay, I'll {doing(offer)} from now on. Switch it straight back if you'd rather I asked."
                # 17 Nov: "Fancy a brew? Shall I put the kettle on?" — "yes" got "Request sent." Say what's happening
                return agreed(question) if out.get("done") else str(out.get("error") or "That didn't work.")
            if kind == "done":  # "it's already on": not a no to the offer itself
                rt.timeline.add("mode", f"Already done: {offer['name']}")
                return "Right, it's already sorted."
            if from_now_on:  # a no to doing it unasked, not to the offer
                rt.timeline.add("mind", f"“{offer['name']}”: I'll keep asking first", "you said no to doing it without asking")
                return "Okay, I'll keep asking."
            await self.async_accept(offer["id"], False)
            return "Okay."

        with because(self.why(offer, area)):
            result = await rt.speech.async_ask(
                question, source=f"offer:{offer['name']}", targets=targets, on_answer=answered,
                extra_prompt="The pending offer is handled by Sentient. If the answer is unclear, ask for yes or no.",
            )
        return result.as_dict()

    def why(self, offer: dict[str, Any], area: str | None) -> str:
        """The plain reasons it asked, for 'why did you offer that?'."""
        bits = []
        if area:
            a = ar.async_get(self.hass).async_get_area(area)
            bits.append(f"someone moved in the {a.name if a else area}")
        below = offer.get("below_entity")
        if offer.get("below") is not None and below and (value := reading(self.hass, below)) is not None:
            bits.append(f"it read {value:g}, below the {float(offer['below']):g} the offer waits for")
        if idle := offer.get("idle_entity"):
            st = self.hass.states.get(idle)
            bits.append(f"{st.name if st else idle} had been idle {float(offer.get('idle_minutes') or 0):g} minutes")
        if offer.get("times"):
            bits.append("it was within the offer's times")
        return f"the '{offer['name']}' offer: " + (", ".join(bits) if bits else "its conditions were met")

    async def async_accept(self, offer_id: str, accept: bool, note: str | None = None, *, expected=None, allowed=None, allow_disabled=False, by_itself=False) -> dict[str, Any]:
        rt = self._rt()
        offer = self.items.find(offer_id)
        if offer is None:
            return {"error": "No offer like that"}
        if not accept:
            from .feedback import DECLINED

            rt.feedback.record(f"offer:{offer['id']}", DECLINED, "said no", "offers")
            self.items.update(offer["id"], yes_run=0, yes_days=[])
            rt.timeline.add("mode", f"Said no to: {offer['name']}")
            return {"offer": offer["name"], "done": False}
        from .never import touches

        expected = version(offer) if expected is None else expected
        generation, options = self._generation, rt.options
        privacy = (getattr(rt.speech, '_privacy_generation', 0), getattr(rt.speech, '_guest_generation', 0))
        actions = deepcopy(offer.get('actions') or [])
        if not actions:
            return {'error': 'That offer has no configured actions'}
        def valid():
            return (not self._stopped and generation == self._generation and rt.options is options
                    and (getattr(rt.speech, '_privacy_generation', 0), getattr(rt.speech, '_guest_generation', 0)) == privacy and not rt.speech.guest_mode
                    and (offer.get('enabled', True) or allow_disabled)
                    and self.items.items.get(offer['id']) is offer and version(offer) == expected
                    and (allowed is None or allowed()) and not touches(self.hass, actions))
        if not valid():
            return {'error': 'That offer changed or is no longer allowed; please ask again'}
        try:
            await async_run_actions(self.hass, actions, offer['name'], context=Context(), before_run=valid)
        except Exception as err:  # noqa: BLE001
            return {"offer": offer["name"], "error": f"It didn't work: {err}"}
        if (self._stopped or generation != self._generation or rt.options is not options
                or (getattr(rt.speech, '_privacy_generation', 0), getattr(rt.speech, '_guest_generation', 0)) != privacy or rt.speech.guest_mode):
            return {'done': None, 'error': 'Actions were started, but the offer context changed. Check the devices before asking again.'}
        if by_itself:
            rt.timeline.add("mode", f"Did: {offer['name']}", "without asking: you said to do it from now on")
            return {"offer": offer["name"], "done": True, "by_itself": True}
        rt.feedback.record(f"offer:{offer['id']}", -1.0, "said yes", "offers")
        today = dt_util.now().date().isoformat()
        self.items.update(offer["id"], yes_run=int(offer.get("yes_run") or 0) + 1,
                          yes_days=[*[d for d in offer.get("yes_days") or [] if d != today], today][-YES_RUN:])
        if (brain := getattr(rt, "brain", None)) is not None:
            brain.went_well()
        rt.timeline.add("mode", f"Yes to: {offer['name']}", note or None)
        return {"offer": offer["name"], "done": True, "note": "The configured actions completed; physical device results are not independently verified."}
