"""Match an opt-in Kiosk Satellite Voice Match event to a local Assist turn."""

from dataclasses import dataclass
from time import monotonic

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .numeric import finite_float

KEY = "sentient_ground_control"
VOICE_EVENT = "esphome.kiosk_satellite_voice"
SPEAKER_EVENT = "esphome.kiosk_satellite_speaker"
MAX_TURN_AGE = 45
MAX_MATCH_AGE = 20
MIN_SCORE = 0.70
CONF_MEMORY_MIN_SCORE = "ground_control_memory_min_score"


def _minimum_score(value: object, default: float = MIN_SCORE) -> float:
    score = finite_float(value) if type(value) in (str, int, float) else None
    return score if score is not None and 0 <= score <= 1 else default


def default_memory_min_score(options: dict) -> float:
    """Keep a previously configured stricter minimum until a memory score is set."""
    return max(MIN_SCORE, _minimum_score(options.get("ground_control_min_score")))


@dataclass(frozen=True)
class GroundControlMatch:
    speaker_id: str
    display_name: str
    share_name: bool
    identity_only: bool = False


@dataclass
class KioskTurn:
    started: float
    observed: float | None = None
    match: GroundControlMatch | None = None
    identity_match: GroundControlMatch | None = None


class GroundControl:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.devices: set[str] = set()
        self.turns: dict[str, KioskTurn] = {}
        self.share_name = False
        self.min_score = MIN_SCORE
        self.memory_min_score = MIN_SCORE
        self.allow_wake_word = False
        self._unsubs = []

    @callback
    def configure(self, options: dict) -> None:
        self.stop()
        if options.get("ground_control"):
            self.devices = set(options.get("ground_control_devices") or ())
            self.share_name = bool(options.get("ground_control_share_name"))
            self.min_score = _minimum_score(options.get("ground_control_min_score"))
            self.memory_min_score = default_memory_min_score(options)
            if options.get("ground_control_personal_memories"):
                self.memory_min_score = _minimum_score(options.get(CONF_MEMORY_MIN_SCORE), self.memory_min_score)
            self.allow_wake_word = bool(options.get("ground_control_allow_wake_word"))
            if self.devices:
                self._unsubs = [
                    self.hass.bus.async_listen(VOICE_EVENT, self.voice_event),
                    self.hass.bus.async_listen(SPEAKER_EVENT, self.speaker_event),
                ]

    @callback
    def stop(self) -> None:
        for unsubscribe in self._unsubs:
            unsubscribe()
        self._unsubs.clear()
        self.devices.clear()
        self.turns.clear()

    @callback
    def voice_event(self, event: Event) -> None:
        device = event.data.get("device_id")
        if not isinstance(device, str) or device not in self.devices:
            return
        kind = event.data.get("event_type")
        if kind == "started":
            self.turns.pop(device, None)
            if event.data.get("reason") == "voice":
                self.turns[device] = KioskTurn(monotonic())
        elif kind == "ended":
            self.turns.pop(device, None)

    @callback
    def speaker_event(self, event: Event) -> None:
        device = event.data.get("device_id")
        turn = self.turns.get(device) if isinstance(device, str) else None
        now = monotonic()
        if turn is None or now - turn.started > MAX_TURN_AGE:
            return
        # Multiple reports in one kiosk interaction cannot be correlated with individual follow-ups.
        if turn.observed is not None:
            turn.match = None
            turn.identity_match = None
            return
        turn.observed = now
        raw_score = event.data.get("score")
        score = finite_float(raw_score) if type(raw_score) in (str, int, float) else None
        person_id = event.data.get("person")
        method = event.data.get("by")
        if (event.data.get("event_type") != "recognized"
                or not (method == "voice" or (method == "wake_word" and self.allow_wake_word))
                or score is None or not 0 <= score <= 1
                or not isinstance(person_id, str) or not person_id.startswith("person.")):
            return
        use_speaker = method == "voice" and score >= self.memory_min_score
        answer_identity = score >= self.min_score
        if not (use_speaker or answer_identity):
            return
        person = self.hass.states.get(person_id)
        if person is not None and sum(
            other.name.casefold() == person.name.casefold() for other in self.hass.states.async_all("person")
        ) == 1:
            if use_speaker:
                turn.match = GroundControlMatch(person_id, person.name, self.share_name)
            if answer_identity:
                turn.identity_match = (
                    turn.match if use_speaker and score >= MIN_SCORE
                    else GroundControlMatch(person_id, person.name, False, identity_only=True)
                )

    @callback
    def take(self, request, *, identity_check: bool = False) -> GroundControlMatch | None:
        satellite = getattr(request, "satellite_id", None)
        if not satellite:
            return None
        device = getattr(request, "device_id", None)
        entity = er.async_get(self.hass).async_get(satellite)
        if entity is not None and (not device or entity.device_id == device):
            device = entity.device_id
        elif entity is not None:
            return None
        if device not in self.devices:
            return None
        turn = self.turns.pop(device, None)
        if (turn is None or turn.observed is None or monotonic() - turn.observed > MAX_MATCH_AGE
                or monotonic() - turn.started > MAX_TURN_AGE):
            return None
        return turn.identity_match if identity_check else turn.match
