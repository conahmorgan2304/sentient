"""Turn-scoped camera evidence. The conversation model's prose is not a receipt."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
import re

from homeassistant.util import dt as dt_util

from . import phrases
from .request_evidence import CROP_CACHED, CROP_FAILED, CROP_FRESH

CAMERA_FAILED = "I couldn't check that camera."
CAMERA_NO_ANSWER = "The camera check didn't return a usable observation."
CAMERA_FRESH = "The answer came from the interpretation of a newly requested camera image."
CAMERA_CACHED = "The answer came from an earlier camera image."
CAMERA_CHANGED = "I couldn't verify the camera evidence for this request."
CACHE_PREFIX = "This observation comes from an earlier camera image. "
_MAX_FRESH = timedelta(minutes=1)
_NO_OBSERVATION = re.compile(
    r"^(?:unconfirmed|unknown|unavailable|n/?a)\b|"
    r"^(?:none|null)[ .!?]*$|^no (?:usable )?(?:answer|interpretation|observation)\b|"
    r"^(?:sorry[, ]+)?(?:i (?:can(?:not|'t)|could(?: not|n't)|am unable to)|as an ai)\b|"
    r"^no (?:camera )?(?:feed|stream|image|snapshot|picture) (?:is |was )?(?:available|provided|supplied|attached)\b|"
    r"^(?:the )?(?:camera|feed|stream|image|snapshot) (?:is |was |seems |appears )?(?:not (?:available|connected)|"
    r"offline|disconnected|unavailable|failed)\b",
    re.I,
)


# A scoped negative is a visual observation, not a failure to access the
# image. Accept only a single clause about visible objects in the delivered
# still; "I can't see the image" and explanations of failures stay rejected.
_SCOPED_NEGATIVE = re.compile(
    r"i (?:can't|cannot|couldn't|could not) (?:see|spot) any "
    r"(?:[a-z]+ ){0,3}(?:people|persons?|visitors?|animals?|rabbits?|cats?|dogs?|birds?|"
    r"vehicles?|cars?|vans?|bicycles?|parcels?|packages?) "
    r"(?:in|on) (?:this|the) (?:cropped )?(?:image|snapshot|frame|view)[.!]?",
    re.I,
)


# The live look's own instruction (WatchManager.async_look) asks for this sentence when
# the view is readable but the thing asked about isn't in it. On 17 Dec "Check on the
# rabbits" got "I can't see them from this camera right now." back, this filter threw
# it away, and Sentient said the cropped snapshot gave no usable answer.
_NOT_IN_VIEW = re.compile(
    r"i (?:can't|cannot|couldn't|could not) (?:see|spot) "
    r"(?P<thing>them|it|anyone|anybody|(?:any|the|your|my|our|a|an) (?:[a-z'-]+ ){0,3}[a-z'-]+)"
    r"(?P<where> (?:in|inside|by|near|around|at) (?:the |their |its )?(?:[a-z'-]+ )?[a-z'-]+)?"
    r" (?:from|on|through) (?:this|the) camera(?: right now| at the moment| just now)?[.!]?",
    re.I,
)
# Words that make the sentence about the camera or the picture, not about what's in view.
_NOT_A_THING = frozenset((
    "anything", "camera", "clearly", "detail", "details", "feed", "footage", "frame", "image", "images",
    "much", "photo", "picture", "snapshot", "stream", "video", "view", "well",
))


def _not_in_view(plain: str) -> bool:
    if (found := _NOT_IN_VIEW.fullmatch(plain)) is None:
        return False
    words = re.findall(r"[a-z]+", (found["thing"] + " " + (found["where"] or "")).lower())
    return not _NOT_A_THING.intersection(words)


def observation(value: object) -> str:
    """Reject empty, non-text and unsupported replies to the image request."""
    if not isinstance(value, str):
        return ""
    answer = " ".join(value.split())
    plain = answer.replace("’", "'")
    return answer if len(answer) <= 1500 and any(c.isalnum() for c in answer) and (
        not _NO_OBSERVATION.match(plain) or _SCOPED_NEGATIVE.fullmatch(plain) or _not_in_view(plain)
    ) else ""


def spot_answer_value(value: object) -> object:
    """Read the one structured observation field, or a legacy provider's plain text.

    Never turn a boolean, nested object or conflicting extra fields into evidence.
    """
    if isinstance(value, dict):
        return value["answer"] if set(value) == {"answer"} else None
    return value


def missing_interpretation(value: object, *, structured: bool = False) -> bool:
    """Only missing output warrants a retry. An unreadable view already has an answer."""
    if structured:
        return value is None or value == {} or isinstance(value, str) and not value.strip()
    return not isinstance(value, str) or not any(c.isalnum() for c in value)


@dataclass
class CameraCheck:
    """An in-memory receipt held only during the current Assist turn."""
    camera: str | None = None
    current: Callable[[], bool] | None = None
    kind: str = "camera"
    proof: str = CAMERA_FAILED
    answer: str = ""
    answer_label: bool = False
    spot_name: str | None = None
    spot_order: int | None = None

    def usable(self) -> bool:
        return self.current is None or self.current()

    def text(self, *, disclose: bool = True, language=None) -> str:
        if not disclose or not self.usable():
            return phrases.label(CAMERA_CHANGED, language)
        answer = phrases.label(self.answer, language) if self.answer_label else self.answer
        if self.proof in (CROP_CACHED, CAMERA_CACHED):
            if answer:
                return phrases.label(CACHE_PREFIX, language) + answer
            return phrases.label(CAMERA_NO_ANSWER, language)
        if self.proof in (CROP_FRESH, CAMERA_FRESH):
            return answer or phrases.label(CAMERA_NO_ANSWER, language)
        return phrases.label(self.proof, language)

    def bind(self, camera, current, *, crop=False):
        self.camera, self.current = camera, current
        self.proof = CROP_FAILED if crop else CAMERA_FAILED


def fresh_since(requested_at):
    return timedelta(0) <= dt_util.utcnow() - requested_at <= _MAX_FRESH


def mark_voice_check():
    """Hold any later streamed provider words once a camera read starts."""
    from .conversation_quality import TURN

    if (turn := TURN.get(None)) is not None:
        turn["camera_checked"] = True


async def verified_reply(hass, rt, incoming, checks, language=None):
    """Recheck the camera scope at speech time, after the conversational provider has finished."""
    from .llm_api import _entity_read_permission, _exposed
    from .drive import VEHICLE_CLARIFY
    from .request_evidence import privacy_stamp, remember
    from .voice_id import private_history

    stamp = privacy_stamp(rt)
    await phrases.async_load(hass, language)
    readable = await _entity_read_permission(hass, incoming.context)
    private = private_history(rt, incoming.device_id, satellite_id=incoming.satellite_id) or privacy_stamp(rt) != stamp
    replies = []
    # Parallel tool calls may start in a different order from the question.
    # Keep each multi-spot observation bound to its own name and question order.
    for check in sorted(checks, key=lambda r: r.spot_order if r.spot_order is not None else len(checks)):
        allowed = not private and (check.camera is None or readable(check.camera) and _exposed(hass, check.camera))
        text = check.text(disclose=allowed, language=language)
        if check.spot_name and allowed and check.usable():
            text = f"{check.spot_name}: {text}"
        if allowed and check.camera and check.usable() and len(checks) == 1 and check.proof != VEHICLE_CLARIFY:
            remember(rt, incoming.device_id, check.kind, check.proof, (check.camera,), stamp)
        if text not in replies:
            replies.append(text)
    return " ".join(replies)


def camera_wording(text: str) -> bool:
    """Hold streamed prose for explicitly visual requests until their check finishes."""
    return bool(re.search(r"\b(?:camera|viewfinder|driveway|doorbell image|snapshot)\b", text, re.I)
                or re.search(r"\b(?:what can you see|what is visible|check the drive)\b", text, re.I))

def camera_clarification(text: str) -> bool:
    return bool(re.fullmatch(r"(?:(?:which|what) camera(?: (?:should|would|do|did) [^?]+)?|"
                             r"could you (?:name|specify) the camera)\?", text.strip(), re.I))


def explicit_image_request(text: str, spots=None) -> bool:
    """A direct inspection needs a live-look receipt even when the model chose history."""
    from .clarification import _camera_request, multi_camera_targets, rabbit_now
    from .spot_questions import mentioned, spot_request

    if multi_camera_targets(text) or rabbit_now(text):
        return True
    target, _ = _camera_request(text, "en")
    if target and (target in ("drive", "driveway", "camera") or target.endswith((" camera", " drive", " driveway"))):
        return True
    # Only an exact name or alias, never "check the battery at the gate".
    if target and spots is not None and spots.find_exact(target):
        return True
    if spot_request(text, spots) is not None:
        return True
    if mentioned(text, spots) and re.match(
            r"^(?:describe|can you see|do you see|is there|are there|what (?:is visible|can you see|do you see))\b",
            text.strip(), re.I):
        return True
    return bool(re.match(r"^(?:can you see|(?:is|are) there|what (?:is visible|can you see|do you see))\b"
                         r"[^?]*\b(?:camera|snapshot)\b", text.strip(), re.I))
