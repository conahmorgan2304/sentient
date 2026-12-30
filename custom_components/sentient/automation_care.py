"""Look after the automation changes people ask Sentient for.

Before the yes: does this pull against one that's already there, or repeat it? After it: what was replaced is kept so it
can be put back exactly ("put that change back"), and a week later the Timeline compares retained trace metadata and observed triggers,
without pretending to know whether any device command worked. Plain rules throughout. Locks, alarms, scripts and commands can't be reached: the check in
`skills.async_check_automation` refuses those before any of this.

Settings → Automations: "Look after automation changes" (on by default). Off: no clash check, no trial of an edit, no undo
copy and no look back. Copies already kept stay until they're used or age out with the other ideas.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from copy import deepcopy
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config import AUTOMATION_CONFIG_PATH
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

CONF_AUTOMATION_CARE = "automation_care"
DEFAULT = True
KINDS = ("automation_edit", "automation_new")
LOOK_BACK = timedelta(days=7)
NEAR = 30  # minutes apart, at most, for two automations at set times to be pulling against each other
_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_LEAVES = {"turn_on": "on", "turn_off": "off", "open_cover": "open", "close_cover": "closed"}
_SAY = {"on": "turns {} on", "off": "turns {} off", "open": "opens {}", "closed": "closes {}"}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [] if value is None else [value]


def _either(config: dict[str, Any], new: str, old: str) -> list[Any]:
    return _list(config.get(new, config.get(old)))


def leaves(hass: HomeAssistant, value: Any) -> dict[str, set[str]]:
    """entity -> the states an automation's actions could leave it in, whichever branch they're in."""
    out: dict[str, set[str]] = {}
    if isinstance(value, list):
        for item in value:
            for entity, wants in leaves(hass, item).items():
                out.setdefault(entity, set()).update(wants)
        return out
    if not isinstance(value, dict):
        return out
    service = value.get("action", value.get("service"))
    if isinstance(service, str) and (want := _LEAVES.get(service.split(".")[-1])):
        sources = [s for s in (value.get("target"), value.get("data"), value) if isinstance(s, dict)]
        for entity in {e for s in sources for e in _targets(hass, s, service.split(".")[0])}:
            out.setdefault(entity, set()).add(want)
        return out
    return leaves(hass, [v for v in value.values() if isinstance(v, (dict, list))])


def _targets(hass: HomeAssistant, source: dict[str, Any], domain: str) -> set[str]:
    registry = entity_registry.async_get(hass)
    named = {e for e in _list(source.get("entity_id")) if isinstance(e, str) and "." in e}
    from .presence import area_of

    for area in _list(source.get("area_id")):
        named |= {s.entity_id for s in hass.states.async_all(domain) if area_of(hass, s.entity_id) == area}
    for device in _list(source.get("device_id")):
        named |= {e.entity_id for e in entity_registry.async_entries_for_device(registry, device) if e.domain == domain}
    for entity in list(named):  # a group stands for what's in it
        state = hass.states.get(entity)
        members = state.attributes.get("entity_id") if state else None
        if isinstance(members, (list, tuple)):
            named |= {m for m in members if isinstance(m, str)}
    return named


def _days(config: dict[str, Any]) -> set[str]:
    days = set(_DAYS)
    for condition in _either(config, "conditions", "condition"):
        if isinstance(condition, dict) and condition.get("condition") == "time" and condition.get("weekday"):
            days &= set(_list(condition["weekday"]))
    return days


def _starts(hass: HomeAssistant, config: dict[str, Any]) -> tuple[set[int], set[tuple[str, str, str]]]:
    """(minutes of the day it starts at, the changes that start it)."""
    from .rehearse import CannotRehearse, _clock, _seconds, _sun

    minutes: set[int] = set()
    changes: set[tuple[str, str, str]] = set()
    for trigger in _either(config, "triggers", "trigger"):
        if not isinstance(trigger, dict):
            continue
        kind = trigger.get("trigger", trigger.get("platform"))
        try:
            if kind == "time":
                minutes |= {at.hour * 60 + at.minute for at in map(_clock, _list(trigger.get("at")))}
            elif kind == "sun" and (when := _sun(hass, trigger.get("event"), dt_util.now().date())) is not None:
                local = dt_util.as_local(dt_util.utc_from_timestamp(when + _seconds(trigger.get("offset") or 0)))
                minutes.add(local.hour * 60 + local.minute)
        except (CannotRehearse, TypeError, ValueError):
            continue  # a time kept in a helper: can't be compared
        if kind == "state":
            changes |= {(str(e), str(to), str(trigger.get("for") or "")) for e in _list(trigger.get("entity_id"))
                        for to in _list(trigger.get("to")) or [""]}
    return minutes, changes


def clashes(hass: HomeAssistant, config: dict[str, Any], others: Iterable[dict[str, Any]], skip: str | None = None) -> list[str]:
    """In words, each automation that would undo what this one does (or already does it) at about the same time."""
    mine, days = leaves(hass, _either(config, "actions", "action")), _days(config)
    minutes, changes = _starts(hass, config)
    found = []
    for other in others:
        if not isinstance(other, dict) or other.get("id") == skip or "use_blueprint" in other or not days & _days(other):
            continue
        shared = {e: wants for e, wants in leaves(hass, _either(other, "actions", "action")).items() if e in mine}
        if not shared:
            continue
        their_minutes, their_changes = _starts(hass, other)
        together = [(min(abs(a - b), 1440 - abs(a - b)), b) for a in minutes for b in their_minutes]
        near = min(together, default=None)
        if changes & their_changes:
            when = "at the same moment"
        elif near is not None and near[0] <= NEAR:
            when = f"at {near[1] // 60:02d}:{near[1] % 60:02d}"
        else:
            continue
        name = other.get("alias") or "An automation with no name"
        against = next((e for e, wants in shared.items() if len(wants) == 1 and len(mine[e]) == 1 and wants != mine[e]), None)
        same = {e: w for e, w in mine.items()} == {e: w for e, w in shared.items()}
        if against is None and not same:
            continue
        entity = against or next(iter(shared))
        state = hass.states.get(entity)
        does = _SAY[next(iter(shared[entity]))].format(f"the {(state.name if state else entity).lower()}")
        found.append(f"“{name}” already {does} {when}." if against is None else f"“{name}” {does} {when}, so they'd pull against each other.")
    return found[:3]


class AutomationCare:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], ideas: Any, rt_getter: Callable[[], Any]) -> None:
        self.hass, self._options, self.ideas, self._rt = hass, options, ideas, rt_getter
        self._unsub: list[Callable[[], None]] = []
        from .automation_effects import Observations

        self._effects = Observations()
        ideas.handle("automation_edit", self._never, self._put_back)
        ideas.handle("automation_new", self._never, self._take_away)

    @property
    def enabled(self) -> bool:
        rt = self._rt()
        return bool((rt.options if rt is not None else self._options).get(CONF_AUTOMATION_CARE, DEFAULT))

    @callback
    def async_start(self) -> None:
        self._unsub = [self.hass.bus.async_listen("automation_triggered", self._ran),
                       self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._state_report),
                       async_track_time_interval(self.hass, self.async_look_back, timedelta(hours=6))]

    @callback
    def async_stop(self) -> None:
        self._effects.clear()
        while self._unsub:
            self._unsub.pop()()

    @staticmethod
    async def _never(_data: dict[str, Any]) -> dict[str, Any]:
        return {"error": "These are made when they're asked for"}

    # ----- before the yes ---------------------------------------------------------------------
    async def async_preview(self, config: dict[str, Any], item_id: str | None = None, *, original=None, permit=None) -> dict[str, Any]:
        """What to say with the read-back: a clash, and how it would have gone lately."""
        if not self.enabled:
            return {}
        from .automation_review import _load
        from .dependency_impact import compare

        out: dict[str, Any] = {}
        rows = None
        try:
            rows = await self.hass.async_add_executor_job(_load, self.hass.config.path(AUTOMATION_CONFIG_PATH))
            off = {s.attributes.get("id") for s in self.hass.states.async_all("automation") if s.state == "off"}
            if found := clashes(self.hass, config, [r for r in rows if isinstance(r, dict) and r.get("id") not in off], item_id):
                out = {"clash": " ".join(found), "say_clash": "Name this clash before asking for the yes."}
        except Exception:  # noqa: BLE001 - the check is a help, not a gate
            _LOGGER.debug("Sentient: couldn't compare an automation with the others", exc_info=True)
            out = {"clash_unchecked": "The other automations couldn't be read or compared completely."}
        if rows is not None:
            try:
                out["dependency_impact"] = compare(self.hass, config, rows, item_id)
                out["say_dependency_impact"] = ("Mention relevant shared references or changed references before asking for the yes. "
                                                "Say the limits if evidence is incomplete; shared references are not proven clashes.")
            except Exception:  # noqa: BLE001 - never prevent the existing preview from returning
                _LOGGER.debug("Sentient: couldn't map automation dependencies", exc_info=True)
        if "dependency_impact" not in out:
            out["dependency_unchecked"] = "The dependency preview could not be completed. Do not claim there are no other dependencies."
        from .rehearse import async_paired_rehearse, async_rehearse

        if original is not None:
            from .automation_review import _find
            from .skills import automation_fingerprint

            if (rows is None or item_id is None or permit is None
                    or (current := _find(rows, item_id)) is None
                    or automation_fingerprint(current) != automation_fingerprint(original)):
                paired = {"status": "unverified", "reason": "The exact original editor revision could not be confirmed."}
            else:
                paired = await async_paired_rehearse(
                    self.hass, getattr(getattr(self._rt(), "brain", None), "ledger", None), original, config, permit)
            if paired["status"] != "observed_hypotheticals":
                return {**out, "paired_rehearsal": paired, "not_rehearsed": paired["reason"]}
            return {**out, "paired_rehearsal": paired,
                    "rehearsal": paired["limits"],
                    "say_rehearsal": ("Compare the original and proposed hypothetical runs, blocked and unknown conditions and "
                                      "unclear outcomes from the shared historical sample in one short sentence. Do not claim a "
                                      "real run, device success or certified improvement.")}
        tried = await async_rehearse(self.hass, getattr(getattr(self._rt(), "brain", None), "ledger", None), config)
        return {**out, **({"rehearsal": tried["says"], "say_rehearsal": "Say this in one short sentence with the read-back."}
                          if tried["ok"] else {"not_rehearsed": tried["why"]})}

    # ----- after it ---------------------------------------------------------------------------
    async def async_before_edit(self, item_id: str, fingerprint: str) -> dict[str, Any] | None:
        """Read a bounded pre-edit sample, after confirmation and without executing anything."""
        from .automation_receipt import sample, unknown
        from .automation_review import async_read
        from .skills import automation_fingerprint

        rt = self._rt()
        if not self.enabled or rt is None or rt.speech.guest_mode:
            return None
        generation = (getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))
        end = dt_util.utcnow()
        start = end - LOOK_BACK
        try:
            config = await async_read(self.hass, item_id)
            if config is None or automation_fingerprint(config) != fingerprint:
                return unknown("the earlier editor fingerprint could not be confirmed", start, end)
        except Exception:  # noqa: BLE001 - read-only evidence must not block an approved edit
            return unknown("the earlier editor fingerprint could not be checked", start, end)
        if (not self.enabled or self._rt() is not rt or rt.speech.guest_mode
                or generation != (getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))):
            return None
        return {**sample(self.hass, item_id, start, end), "editor_fingerprint": fingerprint,
                "per_trace_revision_verified": False}

    def changed(self, item_id: str, alias: str, before: dict[str, Any], after: dict[str, Any],
                baseline: dict[str, Any] | None = None) -> dict[str, Any] | None:
        from .skills import automation_fingerprint
        from .automation_effects import prepare

        if self.enabled:
            for item in self._waiting():
                if item["data"].get("automation") == item_id:
                    item["outcome"] = "it was changed again"  # the week starts over with this one
            self.ideas.record("automation_edit", f"Changed the automation “{alias}”",
                              {"automation": item_id, "ran": 0, "trace_review": {"before": baseline,
                               "device_evidence": prepare(self.hass, self._rt(), after)}},
                              {"automation": item_id, "config": deepcopy(before),
                               "fingerprint": automation_fingerprint({"id": item_id, **after})})
            return self.ideas.done[-1]
        return None

    def activated(self, item: dict[str, Any] | None, activation: dict[str, Any]) -> None:
        """Keep the reload receipt; acceptance alone is not proof of running successfully."""
        if item is not None and any(current is item for current in self.ideas.done):
            review = item["data"]["trace_review"]
            review["loaded"] = activation.get("loaded") is True
            review["review_from"] = dt_util.utcnow().isoformat()
            self.ideas._save()

    def made(self, item_id: str | None, alias: str, after: dict[str, Any],
             activation: dict[str, Any] | None = None) -> None:
        from .skills import automation_fingerprint
        from .automation_effects import prepare

        if self.enabled and item_id:
            self.ideas.record("automation_new", f"Made the automation “{alias}”",
                              {"automation": item_id, "ran": 0, "trace_review": {"before": None,
                               "device_evidence": prepare(self.hass, self._rt(), after)}},
                              {"automation": item_id, "fingerprint": automation_fingerprint({"id": item_id, **after})})
            self.activated(self.ideas.done[-1], activation or {})

    async def _put_back(self, undo: dict[str, Any]) -> dict[str, Any]:
        from .self_repair import async_put_back_automation

        return await async_put_back_automation(self.hass, undo)

    async def _take_away(self, undo: dict[str, Any]) -> dict[str, Any]:
        from .automation_review import async_remove

        await async_remove(self.hass, undo["automation"], undo["fingerprint"])
        await self.hass.services.async_call("automation", "reload", {}, blocking=True)
        registry = entity_registry.async_get(self.hass)
        if entity := registry.async_get_entity_id("automation", "automation", undo["automation"]):
            registry.async_remove(entity)
        return {"done": True}

    # ----- a week later -----------------------------------------------------------------------
    def _waiting(self) -> list[dict[str, Any]]:
        return [d for d in self.ideas.done if d["kind"] in KINDS and d.get("outcome") is None]

    @callback
    def _ran(self, event: Event) -> None:
        rt = self._rt()
        if not self.enabled or rt is None or rt.speech.guest_mode:
            return
        waiting = self._waiting()
        if not waiting:
            return
        state = self.hass.states.get(event.data.get("entity_id") or "")
        item_id = state.attributes.get("id") if state else None
        for item in waiting:
            data = item["data"]
            if item_id is None or data.get("automation") != item_id:
                continue
            review = data.get("trace_review") or {}
            start = dt_util.parse_datetime(review.get("review_from") or "")
            if (review.get("loaded") is True and start is not None
                    and start <= event.time_fired < start + LOOK_BACK):
                data["ran"] = data.get("ran", 0) + 1
                if (effects := review.get("device_evidence")) is not None:
                    from .automation_receipt import unique_loaded

                    try:
                        if unique_loaded(self.hass, item_id):
                            self._effects.begin(self.hass, rt, item, event, effects, start + LOOK_BACK)
                    except Exception:  # noqa: BLE001 - never lose existing trigger accounting
                        _LOGGER.debug("Could not observe automation device targets", exc_info=True)
                self.ideas._save()

    @callback
    def _state_report(self, event: Event) -> None:
        # Most HA state events belong to unrelated devices. Do not scan ideas
        # or resolve registry permissions unless their exact run context is pending.
        if (new := event.data.get("new_state")) is None or new.context.id not in self._effects.pending:
            return
        rt = self._rt()
        if not self.enabled or rt is None or rt.speech.guest_mode:
            self._effects.clear()
            return
        try:
            if self._effects.observe(self.hass, rt, event, self._waiting()):
                self.ideas._save()
        except Exception:  # noqa: BLE001 - state observation is optional
            _LOGGER.debug("Could not verify automation device report", exc_info=True)

    async def async_look_back(self, _now: datetime | None = None) -> None:
        """Report retained observations a week on, not assumed successful device actions."""
        from .automation_receipt import describe, sample, unique_loaded, unknown
        from . import automation_effects
        from .automation_review import async_read
        from .skills import automation_fingerprint

        rt = self._rt()
        if not self.enabled or rt is None or rt.speech.guest_mode:
            return
        generation = (getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))
        now = dt_util.utcnow()
        for item in self._waiting():
            made = dt_util.parse_datetime(item["time"])
            data = item["data"]
            review = data.get("trace_review")
            start = dt_util.parse_datetime((review or {}).get("review_from") or "") or made
            if made is None or start is None or now - start < LOOK_BACK:
                continue
            end = start + LOOK_BACK
            identity = data.get("automation")
            fingerprint = (item.get("undo") or {}).get("fingerprint")
            matched = False
            if review is None or review.get("loaded") is not True:
                after = unknown("the approved automation's reload was not verified", start, end)
            elif not isinstance(identity, str) or not unique_loaded(self.hass, identity):
                after = unknown("automation missing or ambiguous", start, end)
            else:
                try:
                    config = await async_read(self.hass, identity)
                    matched = bool(config is not None and fingerprint and automation_fingerprint(config) == fingerprint)
                except Exception:  # noqa: BLE001 - missing editor evidence is unknown, not success
                    config = None
                if not matched:
                    after = unknown("the current editor fingerprint differs or could not be checked", start, end)
                else:
                    after = sample(self.hass, identity, start, end)
            # The item could have been edited, undone, disabled or forgotten while
            # the file was being read. Never restore a stale result.
            if (not self.enabled or self._rt() is not rt or rt.speech.guest_mode
                    or generation != (getattr(rt.speech, "_privacy_generation", 0), getattr(rt.speech, "_guest_generation", 0))
                    or not any(current is item for current in self._waiting())):
                continue
            if review is None:
                review = data["trace_review"] = {"before": None}
            review.update(after=after, editor_fingerprint_verified=matched,
                          approved_fingerprint=fingerprint,
                          per_trace_revision_verified=False, checked=now.isoformat())
            prior = review.get("before")
            trigger_count = data.get("ran", 0) if review.get("loaded") is True and matched else None
            outcome = (f"Trigger events observed by Sentient: {trigger_count}; " if trigger_count is not None
                       else "trigger coverage not verified; ")
            effects = review.get("device_evidence")
            observed = automation_effects.summary(effects, bool(matched and effects and automation_effects.current(self.hass, rt, effects)))
            review["device_result"] = observed
            outcome += (f"before: {describe(prior)}; after: {describe(after)}. "
                        "Only retained traces are counted. A finished trace does not establish that devices changed; "
                        "individual trace configuration revisions and complete week coverage are unverified.")
            outcome += " " + automation_effects.describe(observed)
            item["outcome"] = outcome
            self.ideas._note(f"A week on: {item['change'][0].lower()}{item['change'][1:]}", outcome)
            self.ideas._save()
