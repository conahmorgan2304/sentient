"""Learn-only voice reflexes. This module observes, and has no action dispatch path.

21 Dec (1.80.6): a reflex is learned from what the AI actually did, not only from wording Sentient's own
command parser already understands. Before, a turn was watched only when `local_commands.request` could name the
device, and with "Simple commands without the AI" on (the default) those requests never reach the AI, so nothing
was ever learned (live: 0 learned after two days). What's learned is now kept over restarts.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import re
import time
from typing import NamedTuple

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers import device_registry as dr, entity_registry as er, intent
from homeassistant.helpers.storage import Store

from . import local_commands
from .const import DOMAIN
from .followups import classify
from .sessions import UNDO, normalise
from .voice_id import private_history

CONF_REFLEXES = "shadow_reflexes"
DEFAULT = True
# An arbitrary switch can be a gate relay, alarm or safety-critical appliance.
DOMAINS = frozenset({"light", "fan"})
MAX_WORDS = 14
MAX_KEYS = 96
CORRECTION_WINDOW = 120.0
EXPIRY = 7 * 86400.0
SAVE_DELAY = 10
COUNT_LIMIT = 999_999
# Lifetime aggregate counts since the learning setting was cleared. No
# per-turn records, words, target IDs, rooms, user IDs or timestamps here.
OUTCOMES = ("no_room", "not_candidate", "corrected", "preflight",
            "no_action", "unsupported", "unverified", "verified")
# What the AI may look at while doing it; anything else in the turn makes it a different kind of request.
READ_ONLY_TOOLS = frozenset({"GetLiveContext", "GetDateTime", "sentient_session", "sentient_devices"})
# Aggregate only the first disqualifying observation, never tool names, targets or utterances.
DETAILS = ("local_known_off", "busy", "question_or_length", "negated_or_combined", "not_off_request",
           "provider_fallback", "provider_repeated", "unsupported_tool", "multiple_tools",
           "unsupported_service", "invalid_target", "wrong_target", "multiple_dispatches",
           "wrapper_mismatch", "additional_state_change")
CONTROL_TOOLS = frozenset({"sentient_control", "HassTurnOff"})
_QUESTION = re.compile(r"(?:what|when|which|how|why|who|where|is|are|was|were|did|do|does|has|have|(?:can|could) you tell)\b", re.I)
# "Could you switch the lamp off?" is a request, even when the speech-to-text adds a question mark.
_POLITE = re.compile(r"(?:please\s+)?(?:can|could|would|will)\s+you\b", re.I)
# Learn only an off-shaped immediate request, not arbitrary model actions
# following conversational words, negation or compound requests.
_NEGATED_OR_COMBINED = re.compile(r"\b(?:not|never|don't|dont|do not|and|or|then|after|before|unless|until|if|while|both|all|it|this|that)\b", re.I)
_OFF_SHAPE = re.compile(r"(?:kill|extinguish) [\w .'-]+|(?:turn|switch|shut|put) (?:off [\w .'-]+|[\w .'-]+ off)|lights? out(?: [\w .'-]+)?", re.I)
_KILL = re.compile(r"kill (?P<target>[\w .'-]{1,80})", re.I)
_GENERIC_TARGET = r"(?:(?:the|my|our) )?(?:light|lights|lamp|lamps|fan|fans)(?: (?:in|at|by|near) [\w .'-]+)?"
_UNBOUND_OFF = re.compile(
    rf"(?:kill|extinguish|turn off|switch off|shut off|put off) {_GENERIC_TARGET}|"
    rf"(?:turn|switch|shut|put) {_GENERIC_TARGET} off|lights? out(?: (?:in|at|by|near) [\w .'-]+)?", re.I,
)


def _unbound_scope(hass, text: str, room: str) -> tuple[str, str | None]:
    """Keep explicitly named device kind and uniquely identified room as evidence constraints."""
    from .room_heating_history import _named_area
    from .voice_locale import clean

    plain = local_commands.plainly(text).casefold().strip(" .!?")
    # Called only for the bounded generic grammar above; use its leading
    # device noun, not an incidental noun in the location description.
    noun = re.search(r"\b(light|lights|lamp|lamps|fan|fans)\b", plain)
    domain = "fan" if noun and noun.group(1).startswith("fan") else "light"
    location = re.search(r"\b(?:in|at) (.+)$", plain)
    if location:
        place = clean(location.group(1).removesuffix(" off")).removeprefix("the ")
        if place == "here":
            return domain, room
        if area := _named_area(hass, place):
            return domain, area.id
    return domain, None


def _now() -> float:
    return time.time()  # wall clock: learned reflexes are kept over restarts


def candidate(text) -> bool:
    """First syntactic gate; candidate_detail also requires an immediate off-shaped request."""
    from .focus import future_device_request

    if not isinstance(text, str) or not text.strip() or len(text) > 120 or len(text.split()) > MAX_WORDS:
        return False
    text = text.strip()
    return (("?" not in text or bool(_POLITE.match(text))) and not _QUESTION.match(text)
            and not future_device_request(text))


def candidate_detail(text) -> str | None:
    if not isinstance(text, str) or len(text) > 120 or len(text.split()) > MAX_WORDS:
        return "question_or_length"
    if _QUESTION.match(text.strip()) and not re.match(r"do not\b", text.strip(), re.I):
        return "question_or_length"
    plain = local_commands.plainly(text).casefold().replace("’", "'").strip(" .!?")
    if _NEGATED_OR_COMBINED.search(plain) or any(mark in plain for mark in (";", "?", "!", ",")):
        return "negated_or_combined"
    from .focus import future_device_request

    # The generic scheduler grammar only recognises conventional verbs;
    # force its time check for slang such as "kill ... in five minutes".
    if not candidate(text) or future_device_request("turn off " + plain):
        return "question_or_length"
    if not _OFF_SHAPE.fullmatch(plain):
        return "not_off_request"
    return None


def room_of(hass, request) -> str | None:
    if not (request.device_id and request.satellite_id):
        return None
    device = dr.async_get(hass).async_get(request.device_id)
    return device.area_id if device is not None else None


def allowed_turn(rt, request) -> bool:
    return (rt.options.get(CONF_REFLEXES, DEFAULT)
            and (request.language or "en").lower().split("-")[0] == "en"
            and not private_history(rt, request.device_id, satellite_id=request.satellite_id))


def safe_target(hass, rt, target) -> bool:
    # A wrapper/group or a private target must not become a learned device,
    # even if the original provider succeeded in controlling it.
    from .presence import area_of
    from .room_heating_history import _private_area
    from .door_history import WRAPPERS

    entry = er.async_get(hass).async_get(target)
    device = dr.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    state = hass.states.get(target)
    if (state is None or (entry and (entry.disabled_by or entry.hidden_by or entry.platform in WRAPPERS))
            or _private_area(rt, area_of(hass, target)) or (device and _private_area(rt, device.area_id))
            or any(state.attributes.get(key) for key in ("entity_id", "group_members", "is_group", "restored", "assumed_state"))):
        return False
    return True


async def allowed_action(hass, rt, request, target) -> bool:
    if target.partition(".")[0] not in DOMAINS or not allowed_turn(rt, request):
        return False
    if user_id := request.context.user_id:
        user = await hass.auth.async_get_user(user_id)
        if user is None or not user.is_active or not user.permissions.check_entity(target, POLICY_READ):
            return False
    if not safe_target(hass, rt, target):
        return False
    action = [{"entity_id": target, "action": "turn_off"}]
    try:
        await rt.control.validate(action, request.context)
    except (ValueError, TypeError, KeyError):
        return False
    return allowed_turn(rt, request) and safe_target(hass, rt, target) and not rt.control.needs_confirmation(action)


def request_target(hass, text: str) -> str | None:
    # Handle a small number of ordinary alternatives while delegating exact name, aliases and
    # ambiguity checks to the same resolver the local command path uses.
    if not isinstance(text, str) or len(text) > 120 or len(text.split()) > MAX_WORDS:
        return None
    probe = local_commands.plainly(text)
    if (kill := _KILL.fullmatch(probe.strip(" .!?"))) is not None:
        probe = f"turn off {kill['target']}"
    else:
        probe = re.sub(r"^shut\b", "turn", probe, count=1, flags=re.I)
    if (named := local_commands.request(hass, probe)) is not None and named[1] == "off":
        if named[0].partition(".")[0] in DOMAINS:
            return named[0]
    return None


class Receipt(NamedTuple):
    target: str
    at: float
    source: str | None = None


@dataclass
class Observation:
    key: tuple[str, str]
    target: str | None  # known up front when the words name the device; otherwise what the AI switched off
    would_match: bool
    epoch: int
    learned_target: str | None = None
    learned_source: str | None = None
    initial_source: str | None = None
    source: str | None = None
    source_for: Callable[[str | None], str | None] | None = None
    expected_domain: str | None = None
    expected_area: str | None = None
    provider_rounds: int = 0
    tools_seen: int = 0
    unexpected: bool = False
    detail: str | None = None
    dispatch_id: str | None = None
    wrapper_id: str | None = None
    wrapper_target: str | None = None
    confirmed: bool = False
    counted: bool = False

    def reject(self, detail: str) -> None:
        self.unexpected = True
        if self.detail is None:
            self.detail = detail

    def provider(self, *, main: bool) -> None:
        self.provider_rounds += 1
        if not main or self.provider_rounds != 1:
            self.reject("provider_fallback" if not main else "provider_repeated")

    def tool_result(self, name: str, *, native_state_read: bool = False) -> None:
        if name in READ_ONLY_TOOLS or (name == "HassGetState" and native_state_read):
            return
        self.tools_seen += 1
        if self.tools_seen != 1 or name not in CONTROL_TOOLS:
            self.reject("multiple_tools" if self.tools_seen != 1 else "unsupported_tool")

    def dispatched(self, event) -> None:
        domain = event.data.get("domain")
        data = event.data.get("service_data")
        entity = data.get("entity_id") if isinstance(data, dict) else None
        if isinstance(entity, list) and len(entity) == 1:
            entity = entity[0]
        if self.dispatch_id is not None:
            self.reject("multiple_dispatches")
            return
        if event.data.get("service") != "turn_off" or domain not in ("homeassistant", *DOMAINS):
            self.reject("unsupported_service")
            return
        if (not isinstance(data, dict) or set(data) != {"entity_id"}
                or not isinstance(entity, str) or entity.partition(".")[0] not in DOMAINS):
            self.reject("invalid_target")
            return
        if ((self.target is not None and entity != self.target)
                or (self.expected_domain is not None and entity.partition(".")[0] != self.expected_domain)):
            self.reject("wrong_target")
            return
        # HassTurnOff calls homeassistant.turn_off, which forwards to the
        # domain's service under the same context. Only the single exact
        # leaf call counts as a dispatch; the wrapper alone proves nothing.
        if domain == "homeassistant":
            if self.wrapper_id is not None:
                self.reject("multiple_dispatches")
                return
            self.wrapper_id, self.wrapper_target = event.context.id, entity
            return
        if (domain != entity.partition(".")[0]
                or (self.wrapper_id is not None and
                    (self.wrapper_id != event.context.id or self.wrapper_target != entity))):
            self.reject("wrapper_mismatch")
            return
        source = self.source_for(entity) if self.source_for is not None else None
        if self.target is not None and self.initial_source != source:
            self.reject("wrong_target")
            return
        self.target = entity
        self.source = source
        self.dispatch_id = event.context.id

    def changed(self, event) -> None:
        if not self.dispatch_id or event.context.id != self.dispatch_id:
            return
        if event.data.get("entity_id") != self.target:
            self.reject("additional_state_change")  # another result from this same call (e.g. an exposed group)
            return
        old, new = event.data["old_state"], event.data["new_state"]
        if old is not None and new is not None and old.state == "on" and new.state == "off":
            self.confirmed = True

    @property
    def verified(self) -> bool:
        return self.target is not None and self.provider_rounds == 1 and not self.unexpected and self.confirmed


class Reflexes:
    """Bounded learning. Learned reflexes (room, a hash of the words, the device and when) are kept in Home
    Assistant's storage so a restart doesn't undo them; nothing leaves the host and no words are kept.
    A registry-backed receipt also carries a fingerprint of the observed device identity and area."""

    def __init__(self, hass=None, entry_id: str | None = None) -> None:
        self.pending: OrderedDict[tuple[str, str], Receipt] = OrderedDict()
        self.learned: OrderedDict[tuple[str, str], Receipt] = OrderedDict()
        self.recent: OrderedDict[str, tuple[tuple[str, str], float]] = OrderedDict()
        self.would_match = self.agreed = self.epoch = 0
        self.eligibility = dict.fromkeys(OUTCOMES, 0)
        self.details = dict.fromkeys(DETAILS, 0)
        self._store = Store(hass, 1, f"{DOMAIN}.{entry_id}.reflexes") if hass is not None and entry_id else None
        self._hass = hass
        self._cancel_maturation = None

    def _source(self, target: str | None) -> str | None:
        """Entity IDs can be reused. Bind learning to the actual registry identity and room."""
        if target is None or self._hass is None:
            return None
        entry = er.async_get(self._hass).async_get(target)
        if entry is None:
            return None  # existing unregistered entities remain learn-only
        device = dr.async_get(self._hass).async_get(entry.device_id) if entry.device_id else None
        identity = (entry.id, entry.unique_id, entry.platform, entry.config_entry_id, entry.device_id,
                    entry.area_id, str(entry.disabled_by or ""), str(entry.hidden_by or ""),
                    device.area_id if device else None, str(device.disabled_by or "") if device else "")
        return hashlib.sha256(repr(identity).encode()).hexdigest()

    async def async_load(self) -> None:
        if self._store is None:
            return
        data = await self._store.async_load() or {}
        now = _now()
        for row in (data.get("learned") or [])[-MAX_KEYS:]:
            try:
                key, target, at = (str(row["room"]), str(row["key"])), str(row["target"]), float(row["at"])
            except (KeyError, TypeError, ValueError):
                continue
            if target.partition(".")[0] in DOMAINS and 0 <= now - at < EXPIRY:
                source = row.get("source")
                if source is not None and not isinstance(source, str):
                    continue
                self.learned[key] = Receipt(target, at, source)
        self.would_match = int(data.get("would_match") or 0)
        self.agreed = int(data.get("agreed") or 0)
        for counts, result in ((data.get("eligibility"), self.eligibility), (data.get("details"), self.details)):
            if isinstance(counts, dict):
                for reason in result:
                    value = counts.get(reason)
                    if type(value) is int and value >= 0:
                        result[reason] = min(value, COUNT_LIMIT)

    def _data(self) -> dict:
        return {"learned": [{"room": k[0], "key": k[1], "target": v.target, "at": v.at,
                              **({"source": v.source} if v.source is not None else {})}
                             for k, v in self.learned.items()],
                "would_match": self.would_match, "agreed": self.agreed, "eligibility": dict(self.eligibility), "details": dict(self.details)}

    def _save(self, delay: float = SAVE_DELAY) -> None:
        if self._store is not None:
            self._store.async_delay_save(self._data, delay)

    def _cancel_timer(self) -> None:
        if self._cancel_maturation is not None:
            self._cancel_maturation()
            self._cancel_maturation = None

    def _arm_maturation(self) -> None:
        self._cancel_timer()
        if self._store is None or not self.pending:
            return
        due = min(row.at for row in self.pending.values()) + CORRECTION_WINDOW
        self._cancel_maturation = async_call_later(self._hass, max(0, due - _now()), self._mature)

    @callback
    def _mature(self, _when) -> None:
        self._cancel_maturation = None
        self._advance(_now())
        self._arm_maturation()

    def async_stop(self) -> None:
        self._cancel_timer()
        self._advance(_now())
        self._save(0)

    def clear(self) -> None:
        self._cancel_timer()
        self.pending.clear()
        self.learned.clear()
        self.recent.clear()
        self.would_match = self.agreed = 0
        self.eligibility = dict.fromkeys(OUTCOMES, 0)
        self.details = dict.fromkeys(DETAILS, 0)
        self.epoch += 1
        self._save(0)  # switched off, guest mode or a privacy clear: nothing learned is kept

    @staticmethod
    def _keep(rows, key, value) -> None:
        rows[key] = value
        rows.move_to_end(key)
        while len(rows) > MAX_KEYS:
            rows.popitem(last=False)

    def _advance(self, now: float) -> None:
        changed = False
        for key, row in list(self.pending.items()):
            if self._source(row.target) != row.source:
                self.pending.pop(key, None)
                continue
            if now - row.at >= CORRECTION_WINDOW:
                self.pending.pop(key, None)
                if now - row.at < EXPIRY:
                    self._keep(self.learned, key, row)
                    changed = True
        for key, row in list(self.learned.items()):
            # A legacy row without a fingerprint must be relearned if its
            # target now has a registered identity. Do not award agreement
            # on the strength of an unproved migration.
            if now - row.at >= EXPIRY or self._source(row.target) != row.source:
                self.learned.pop(key, None)
                changed = True
        for room, (_, at) in list(self.recent.items()):
            if now - at > CORRECTION_WINDOW:
                self.recent.pop(room, None)
        if changed:
            self._save()

    def pause(self, room: str) -> None:
        if (recent := self.recent.pop(room, None)) is not None and _now() - recent[1] <= CORRECTION_WINDOW:
            self.pending.pop(recent[0], None)
            self._arm_maturation()
            if self.learned.pop(recent[0], None) is not None:
                self._save()
        self.epoch += 1  # a late receipt from an overlapping turn cannot re-learn this correction

    def start(self, room: str, text: str, target: str | None = None) -> Observation:
        self._advance(_now())
        words = " ".join(normalise(text).casefold().rstrip(".!?").split())
        key = (room, hashlib.sha256(words.encode()).hexdigest())
        learned = self.learned.get(key)
        return Observation(key, target, learned is not None, self.epoch,
                           learned_target=learned.target if learned is not None else None,
                           learned_source=learned.source if learned is not None else None,
                           initial_source=self._source(target), source_for=self._source)

    def count(self, reason: str, *, detail: str | None = None) -> None:
        changed = False
        if reason in self.eligibility and self.eligibility[reason] < COUNT_LIMIT:
            self.eligibility[reason] += 1
            changed = True
        if detail in self.details and self.details[detail] < COUNT_LIMIT:
            self.details[detail] += 1
            changed = True
        if changed:
            self._save()

    def finish(self, turn: Observation, *, verified: bool, preflight_rejected=False) -> None:
        if turn.epoch != self.epoch or turn.provider_rounds == 0 or turn.counted:
            return
        turn.counted = True
        if verified and turn.source != self._source(turn.target):
            turn.reject("wrong_target")
            verified = False
        # One terminal outcome per observed turn, independent of the match
        # statistics. A receipt is not a learned reflex during the correction window.
        reason = ("verified" if verified else "unsupported" if turn.unexpected else
                  "no_action" if turn.dispatch_id is None else "preflight" if preflight_rejected else "unverified")
        self.count(reason, detail=turn.detail)
        same = verified and turn.target == turn.learned_target and turn.source == turn.learned_source
        if turn.would_match:
            self.would_match += 1
            self.agreed += int(same)
        if verified:
            now = _now()
            self._keep(self.recent, turn.key[0], (turn.key, now))
            if turn.would_match and not same:
                self.learned.pop(turn.key, None)  # the reflex would have switched off the wrong thing
            self._keep(self.learned if same else self.pending, turn.key, Receipt(turn.target, now, turn.source))
            self._arm_maturation()
        if turn.would_match or verified:
            self._save()

    def summary(self) -> dict:
        self._advance(_now())
        return {"learned": len(self.learned), "would_match": self.would_match, "agreed": self.agreed,
                "pending": len(self.pending), "eligibility": dict(self.eligibility), "details": dict(self.details)}


def of(rt) -> Reflexes:
    shadow = getattr(rt, "reflexes", None)
    if shadow is None:
        rt.reflexes = shadow = Reflexes()
    return shadow


async def async_start(hass, rt, request, *, fresh: bool) -> Observation | None:
    if not allowed_turn(rt, request):
        return None
    shadow = of(rt)
    if not (room := room_of(hass, request)):
        shadow.count("no_room")
        return None
    if classify(request.text) in ("adjustment", "correction") or UNDO.fullmatch(request.text.strip()):
        shadow.count("corrected")
        shadow.pause(room)
        return None
    detail = "busy" if not fresh else candidate_detail(request.text)
    if detail is not None:
        shadow.count("not_candidate", detail=detail)
        return None
    options, epoch = rt.options, shadow.epoch
    # Words that name one light or fan say up front what to expect. Other immediate off-shaped lighting/fan
    # wording is shadow-observed from the single device the AI switched off, with the same receipt checks.
    rejected = False
    target = request_target(hass, request.text)
    if target is None and not _UNBOUND_OFF.fullmatch(local_commands.plainly(request.text).strip(" .!?")):
        shadow.count("not_candidate", detail="not_off_request")
        return None
    if target is not None:
        state = hass.states.get(target)
        rejected = state is None or state.state != "on" or not await allowed_action(hass, rt, request, target)
    if (rt.options is not options or shadow.epoch != epoch or not allowed_turn(rt, request)
            or room_of(hass, request) != room or request_target(hass, request.text) != target):
        return None
    if rejected:
        shadow.count("preflight")
        return None
    observation = shadow.start(room, request.text, target)
    if target is None:
        observation.expected_domain, observation.expected_area = _unbound_scope(hass, request.text, room)
    return observation


def local_handled(hass, rt, request, jobs) -> None:
    if (allowed_turn(rt, request) and room_of(hass, request) and len(jobs) == 1
            and jobs[0].kind == "power" and jobs[0].value == "off"
            and jobs[0].entity_id.partition(".")[0] in DOMAINS and safe_target(hass, rt, jobs[0].entity_id)):
        of(rt).count("local", detail="local_known_off")


def corrected(rt, request, observation: Observation, *, options, unchanged: bool) -> None:
    shadow = of(rt)
    # A late response cannot consume the correction window of a newer
    # observation after privacy, configuration or another correction changed
    # the learning epoch.
    if (not unchanged or rt.options is not options or observation.epoch != shadow.epoch
            or not allowed_turn(rt, request)):
        return
    if not observation.counted and observation.provider_rounds:
        observation.counted = True
        shadow.count("corrected")
    shadow.pause(observation.key[0])


async def async_finish(hass, rt, request, result, observation: Observation, *, options, unchanged: bool) -> None:
    if not unchanged or rt.options is not options or not allowed_turn(rt, request):
        return
    from .presence import area_of

    if (observation.target is not None and observation.expected_area is not None
            and area_of(hass, observation.target) != observation.expected_area):
        observation.reject("wrong_target")
    state = hass.states.get(observation.target) if observation.target else None
    confirmed = bool(observation.verified and state is not None and state.state == "off"
                     and not result.continue_conversation and result.response.response_type != intent.IntentResponseType.ERROR)
    permitted = await allowed_action(hass, rt, request, observation.target) if confirmed else False
    if (observation.target is not None and observation.expected_area is not None
            and area_of(hass, observation.target) != observation.expected_area):
        observation.reject("wrong_target")
        confirmed = False
    if rt.options is options and room_of(hass, request) == observation.key[0] and allowed_turn(rt, request):
        of(rt).finish(observation, verified=confirmed and permitted, preflight_rejected=confirmed and not permitted)
