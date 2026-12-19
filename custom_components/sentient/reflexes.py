"""Learn-only voice reflexes. This module observes, and has no action dispatch path."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import re
import time

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.helpers import device_registry as dr, intent

from . import local_commands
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


def room_of(hass, request) -> str | None:
    if not (request.device_id and request.satellite_id):
        return None
    device = dr.async_get(hass).async_get(request.device_id)
    return device.area_id if device is not None else None


def allowed_turn(rt, request) -> bool:
    return (rt.options.get(CONF_REFLEXES, DEFAULT)
            and (request.language or "en").lower().split("-")[0] == "en"
            and not private_history(rt, request.device_id, satellite_id=request.satellite_id))


async def allowed_action(hass, rt, request, target) -> bool:
    if target.partition(".")[0] not in DOMAINS or not allowed_turn(rt, request):
        return False
    if user_id := request.context.user_id:
        user = await hass.auth.async_get_user(user_id)
        if user is None or not user.is_active or not user.permissions.check_entity(target, POLICY_READ):
            return False
    action = [{"entity_id": target, "action": "turn_off"}]
    try:
        await rt.control.validate(action, request.context)
    except (ValueError, TypeError, KeyError):
        return False
    return allowed_turn(rt, request) and not rt.control.needs_confirmation(action)


def request_target(hass, text: str) -> str | None:
    # Handle one ordinary alternative while delegating exact name, aliases and
    # ambiguity checks to the same resolver the local command path uses.
    if not isinstance(text, str) or len(text) > 120 or len(text.split()) > MAX_WORDS:
        return None
    probe = re.sub(r"\bshut\b", "turn", text, count=1, flags=re.I)
    if (named := local_commands.request(hass, probe)) is not None and named[1] == "off":
        if named[0].partition(".")[0] in DOMAINS:
            return named[0]
    return None


@dataclass
class Observation:
    key: tuple[str, str]
    target: str
    would_match: bool
    epoch: int
    provider_rounds: int = 0
    tools_seen: int = 0
    unexpected: bool = False
    dispatch_id: str | None = None
    confirmed: bool = False

    def provider(self, *, main: bool) -> None:
        self.provider_rounds += 1
        if not main or self.provider_rounds != 1:
            self.unexpected = True

    def tool_result(self, name: str) -> None:
        self.tools_seen += 1
        if self.tools_seen != 1 or name not in ("sentient_control", "HassTurnOff"):
            self.unexpected = True

    def dispatched(self, event) -> None:
        domain, _, _ = self.target.partition(".")
        data = event.data.get("service_data")
        if (self.dispatch_id is not None or event.data.get("domain") != domain
                or event.data.get("service") != "turn_off" or not isinstance(data, dict)
                or set(data) != {"entity_id"} or data["entity_id"] not in (self.target, [self.target])):
            self.unexpected = True
            return
        self.dispatch_id = event.context.id

    def changed(self, event) -> None:
        if not self.dispatch_id or event.context.id != self.dispatch_id:
            return
        if event.data.get("entity_id") != self.target:
            self.unexpected = True  # another result from this same call (e.g. an exposed group)
            return
        old, new = event.data["old_state"], event.data["new_state"]
        if old is not None and new is not None and old.state == "on" and new.state == "off":
            self.confirmed = True

    @property
    def verified(self) -> bool:
        return self.provider_rounds == 1 and not self.unexpected and self.confirmed


class Reflexes:
    """Bounded in-memory learning. No voice excerpts, learned device actions or identities leave the host."""

    def __init__(self) -> None:
        self.pending: OrderedDict[tuple[str, str], tuple[str, float]] = OrderedDict()
        self.learned: OrderedDict[tuple[str, str], tuple[str, float]] = OrderedDict()
        self.recent: OrderedDict[str, tuple[tuple[str, str], float]] = OrderedDict()
        self.would_match = self.agreed = self.epoch = 0

    def clear(self) -> None:
        self.pending.clear()
        self.learned.clear()
        self.recent.clear()
        self.would_match = self.agreed = 0
        self.epoch += 1

    @staticmethod
    def _keep(rows, key, value) -> None:
        rows[key] = value
        rows.move_to_end(key)
        while len(rows) > MAX_KEYS:
            rows.popitem(last=False)

    def _advance(self, now: float) -> None:
        for key, (target, at) in list(self.pending.items()):
            if now - at >= CORRECTION_WINDOW:
                self.pending.pop(key, None)
                if now - at < EXPIRY:
                    self._keep(self.learned, key, (target, at))
        for key, (_, at) in list(self.learned.items()):
            if now - at >= EXPIRY:
                self.learned.pop(key, None)
        for room, (_, at) in list(self.recent.items()):
            if now - at > CORRECTION_WINDOW:
                self.recent.pop(room, None)

    def pause(self, room: str) -> None:
        if (recent := self.recent.pop(room, None)) is not None and time.monotonic() - recent[1] <= CORRECTION_WINDOW:
            self.pending.pop(recent[0], None)
            self.learned.pop(recent[0], None)
        self.epoch += 1  # a late receipt from an overlapping turn cannot re-learn this correction

    def start(self, room: str, text: str, target: str) -> Observation:
        self._advance(time.monotonic())
        words = " ".join(normalise(text).casefold().rstrip(".!?").split())
        key = (room, hashlib.sha256(words.encode()).hexdigest())
        learned = self.learned.get(key)
        return Observation(key, target, learned is not None and learned[0] == target, self.epoch)

    def finish(self, turn: Observation, *, verified: bool) -> None:
        if turn.epoch != self.epoch or turn.provider_rounds == 0:
            return
        if turn.would_match:
            self.would_match += 1
            self.agreed += int(verified)
        if verified:
            now = time.monotonic()
            self._keep(self.recent, turn.key[0], (turn.key, now))
            target = self.learned if turn.would_match else self.pending
            self._keep(target, turn.key, (turn.target, now))

    def summary(self) -> dict[str, int]:
        self._advance(time.monotonic())
        return {"learned": len(self.learned), "would_match": self.would_match, "agreed": self.agreed}


def of(rt) -> Reflexes:
    shadow = getattr(rt, "reflexes", None)
    if shadow is None:
        rt.reflexes = shadow = Reflexes()
    return shadow


async def async_start(hass, rt, request, *, fresh: bool) -> Observation | None:
    if not allowed_turn(rt, request) or not (room := room_of(hass, request)):
        return None
    if classify(request.text) in ("adjustment", "correction") or UNDO.fullmatch(request.text.strip()):
        if (shadow := getattr(rt, "reflexes", None)) is not None:
            shadow.pause(room)
        return None
    if not fresh or not (target := request_target(hass, request.text)):
        return None
    state = hass.states.get(target)
    options = rt.options
    if state is None or state.state != "on" or not await allowed_action(hass, rt, request, target):
        return None
    if rt.options is not options or room_of(hass, request) != room or request_target(hass, request.text) != target:
        return None
    return of(rt).start(room, request.text, target)


async def async_finish(hass, rt, request, result, observation: Observation, *, options, unchanged: bool) -> None:
    if not unchanged or rt.options is not options or not allowed_turn(rt, request):
        return
    state = hass.states.get(observation.target)
    verified = bool(observation.verified and state is not None and state.state == "off"
                    and not result.continue_conversation and result.response.response_type != intent.IntentResponseType.ERROR
                    and await allowed_action(hass, rt, request, observation.target))
    if rt.options is options and room_of(hass, request) == observation.key[0] and allowed_turn(rt, request):
        of(rt).finish(observation, verified=verified)
