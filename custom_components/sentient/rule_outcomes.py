"""Short, optional observation of an existing rule's one plain state-changing action."""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
import json
import logging

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import CONF_RULE_OUTCOMES, CONF_RULES
from .request_evidence import privacy_stamp

WINDOW_SECONDS = 10
KEEP_DAYS = 14
KEEP_ROWS = 100
MAX_ACTIVE = 20
_LOGGER = logging.getLogger(__name__)
_STATES = {"on", "off"}
_SERVICES = {"turn_on": "on", "turn_off": "off"}
_DOMAINS = {"light", "switch"}
_FIELDS = ("when_entity", "when_to", "after_dark", "times", "only_if", "only_if_state")
_OUTCOMES = {
    "reported_target", "reported_other", "action_error", "other_actor", "unconfirmed", "unavailable", "already_target",
}


@dataclass(frozen=True, slots=True)
class Target:
    entity: str
    domain: str
    service: str
    wanted: str
    revision: str


def target_of(rule):
    """Only an explicit, single on/off entity with a fixed service and no parameters."""
    actions = rule.get("actions") or []
    if len(actions) != 1 or not isinstance(step := actions[0], dict):
        return None
    service = step.get("action") or step.get("service")
    if (set(step) - {"action", "service", "target", "data"} or step.get("data")
            or ("action" in step and "service" in step) or not isinstance(service, str)):
        return None
    domain, _, service = service.partition(".")
    if domain not in _DOMAINS or service not in _SERVICES:
        return None
    target = step.get("target")
    if not isinstance(target, dict) or set(target) != {"entity_id"}:
        return None
    entity = target["entity_id"]
    if isinstance(entity, list) and len(entity) == 1:
        entity = entity[0]
    if (not isinstance(entity, str) or not entity.startswith(domain + ".")
            or not entity.removeprefix(domain + ".").replace("_", "").isalnum()):
        return None
    try:
        raw = json.dumps([entity, service, *(rule.get(field) for field in _FIELDS)], sort_keys=True)
    except (ValueError, TypeError):
        return None
    return Target(entity, domain, service, _SERVICES[service], sha256(raw.encode()).hexdigest()[:24])


def _when(row):
    if not isinstance(row, dict) or not isinstance(raw := row.get("time"), str):
        return None
    try:
        stamp = dt_util.parse_datetime(raw)
    except ValueError:
        return None
    return dt_util.as_utc(stamp) if stamp else None


def retained(rows, now=None):
    """Keep the newest bounded receipt metadata, including when loading older stores."""
    if not isinstance(rows, list):
        return []
    now = now or dt_util.utcnow()
    return [row for row in rows[:KEEP_ROWS]
            if (stamp := _when(row)) is not None and timedelta(0) <= now - stamp <= timedelta(days=KEEP_DAYS)
            and isinstance(row.get("rule"), str) and isinstance(row.get("revision"), str)
            and isinstance(row.get("outcome"), str) and row["outcome"] in _OUTCOMES]


class RuleOutcomes:
    def __init__(self, hass, items, runtime):
        self.hass, self.items, self._rt = hass, items, runtime
        self._active = {}
        self._recent = deque(maxlen=KEEP_ROWS)  # transition keys, in memory only

    def enabled(self):
        rt = self._rt()
        return bool(rt and rt.options.get(CONF_RULES) and rt.options.get(CONF_RULE_OUTCOMES)
                    and not rt.speech.guest_mode)

    def prepare(self, rule, trigger, context):
        if (trigger is None or trigger.state in ("unknown", "unavailable") or not self.enabled()
                or len(self._active) >= MAX_ACTIVE or not (target := target_of(rule))):
            return None
        key = (rule["id"], trigger.context.id, trigger.last_changed)
        if key in self._recent or rule["id"] in self._active:
            return None
        age = dt_util.utcnow() - trigger.last_changed
        if not timedelta(0) <= age <= timedelta(seconds=WINDOW_SECONDS):
            return None
        return _Check(self, rule["id"], target, context, key)

    @callback
    def cancel(self):
        for check in tuple(self._active.values()):
            check.close()
        self._recent.clear()

    @callback
    def remove_deleted(self):
        timeline = self._rt().timeline
        for rule_id, check in tuple(self._active.items()):
            rule = self.items.items.get(rule_id)
            if not rule or not rule.get("enabled", True) or target_of(rule) != check.target:
                check.close()
        timeline.remove_rule_outcomes(lambda row: row.get("rule") not in self.items.items)

    @callback
    def forget(self, since=None, until=None):
        self.cancel()
        if since is None:
            return self._rt().timeline.remove_rule_outcomes(lambda _: True)

        def forgotten(row):
            when = _when(row)
            return when is None or (when >= since and (until is None or when.timestamp() <= until))

        return self._rt().timeline.remove_rule_outcomes(forgotten)

    def summary(self):
        if not self.enabled():
            return None
        rows = retained(self._rt().timeline.rule_outcomes)
        rules = []
        for rule in self.items.enabled():
            target = target_of(rule)
            samples = [r for r in rows if target and r.get("rule") == rule["id"] and r.get("revision") == target.revision]
            rules.append({
                "id": rule["id"], "name": rule["name"], "supported": target is not None,
                "opportunities": sum(r.get("opportunity") is True for r in samples),
                "outcomes": dict(Counter(r["outcome"] for r in samples)),
            })
        return rules


class _Check:
    """Only observes events for the target while this exact rule run is eligible."""
    def __init__(self, owner, rule_id, target, context, key):
        self.owner, self.rule_id, self.target, self.context, self.key = owner, rule_id, target, context, key
        self.hass = owner.hass
        rt = owner._rt()
        self.options, self.stamp = rt.options, privacy_stamp(rt)
        self.started = None
        self.baseline = None
        self.dispatched = False
        self.observed = None
        self.other_calls = deque(maxlen=12)
        self.stop = []

    def current(self):
        rt = self.owner._rt()
        rule = self.owner.items.items.get(self.rule_id)
        return (self.owner.enabled() and rt.options is self.options and privacy_stamp(rt) == self.stamp
                and rule is not None and rule.get("enabled", True) and target_of(rule) == self.target)

    @callback
    def start(self):
        """Called by the existing runner just before the action starts. Always permits the original run."""
        if (not self.current() or self.key in self.owner._recent or self.rule_id in self.owner._active
                or len(self.owner._active) >= MAX_ACTIVE
                or dt_util.utcnow() - self.key[2] > timedelta(seconds=WINDOW_SECONDS)):
            return True
        self.owner._recent.append(self.key)
        self.owner._active[self.rule_id] = self
        self.started = dt_util.utcnow()
        try:
            self.baseline = self._baseline()
            self.stop.append(async_track_state_change_event(self.hass, [self.target.entity], self._reported))
            self.stop.append(self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._called, event_filter=self._targeted))
            self.stop.append(async_call_later(self.hass, WINDOW_SECONDS, self._expired))
        except Exception:  # noqa: BLE001 - failure to observe can never block the rule
            self.close()
            _LOGGER.debug("Couldn't observe a rule outcome", exc_info=True)
        return True

    def _baseline(self):
        state = self.hass.states.get(self.target.entity)
        entry = er.async_get(self.hass).async_get(self.target.entity)
        if (state is None or state.state not in _STATES or state.attributes.get("assumed_state")
                or state.attributes.get("restored") or (entry and entry.platform in {"group", "template", "universal"})
                or any(state.attributes.get(k) for k in ("entity_id", "is_group", "is_hue_group"))):
            return None
        return state.state

    @callback
    def _targeted(self, data):
        if data.get("domain") != self.target.domain or data.get("service") not in (*_SERVICES, "toggle"):
            return False
        entities = (data.get("service_data") or {}).get("entity_id") or ()
        if isinstance(entities, str):
            return entities == self.target.entity
        return isinstance(entities, (list, tuple)) and self.target.entity in entities

    def _within(self, when):
        return timedelta(0) <= when - self.started <= timedelta(seconds=WINDOW_SECONDS)

    @callback
    def _called(self, event):
        if not self._within(event.time_fired):
            return
        if event.context.id == self.context.id:
            if event.data["service"] == self.target.service and not self.dispatched:
                self.dispatched = True
                self.baseline = self._baseline()
        else:
            self.other_calls.append(event.context.id)

    @callback
    def _reported(self, event):
        if not self.dispatched or self.baseline is None or self.baseline == self.target.wanted:
            return
        new, old = event.data["new_state"], event.data["old_state"]
        if not self._within(new.last_changed if new is not None else event.time_fired):
            return
        if (new is None or new.state not in _STATES or new.attributes.get("assumed_state")
                or new.attributes.get("restored")):
            self.observed = "unavailable"
        elif old is None or old.state == new.state or old.state not in _STATES:
            if old is None or old.state not in _STATES:
                self.observed = "unconfirmed"  # reconnect or first report
        elif new.context.id == self.context.id:
            self.observed = "reported_target" if new.state == self.target.wanted else "reported_other"
        elif new.context.user_id or new.context.id in self.other_calls:
            self.observed = "other_actor"
        else:
            self.observed = "unconfirmed"  # many devices report without linking back to the service

    @callback
    def _expired(self, _now):
        self.finish()

    @callback
    def close(self):
        if self.owner._active.get(self.rule_id) is self:
            self.owner._active.pop(self.rule_id)
        while self.stop:
            self.stop.pop()()

    def complete(self):
        if not self.dispatched or self.baseline in (None, self.target.wanted):
            self.finish()

    def finish(self, *, failed=False):
        if self.owner._active.get(self.rule_id) is not self:
            return
        self.close()
        if not self.current() or (not self.dispatched and not failed):
            return
        opportunity = self.baseline is not None and self.baseline != self.target.wanted
        if self.baseline is None:
            outcome = "unavailable"
        elif not opportunity:
            outcome = "already_target"
        else:
            outcome = self.observed or ("action_error" if failed else "unconfirmed")
        self.owner._rt().timeline.add_rule_outcome({
            "rule": self.rule_id, "revision": self.target.revision, "time": self.started.isoformat(),
            "opportunity": opportunity, "outcome": outcome,
        })
