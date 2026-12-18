"""Small, non-media evidence shared by the Timeline and immediate voice follow-ups."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re

from homeassistant.util import dt as dt_util

CROP_FRESH = "A fresh snapshot was checked inside the drawn outline."
CROP_CACHED = "The answer came from an earlier cropped snapshot, not a new one."
CROP_FAILED = "I couldn't get a cropped snapshot. No full camera frame was sent."
CROP_NO_ANSWER = "A cropped snapshot was prepared, but it didn't give a usable answer."
SPEECH_ACCEPTED = "The speaker accepted the announcement. Playback wasn't verified."
SPEECH_VERIFIED = "The speaker confirmed playback."
SPEECH_UNCONFIRMED = "Speaker delivery wasn't confirmed."
SPEECH_PARTIAL = "Only some speakers accepted the announcement. Playback wasn't verified on all speakers."
SPEECH_QUEUED = "The announcement was queued. Playback wasn't verified."
NOT_AVAILABLE = "I don't have evidence I can share for that request."
DRIVE_CHECK = "Driveway check"

_QUERY = re.compile(
    r"(?:how do you know(?: that| about the (?:drive|driveway|announcement))?"
    r"|how did you check the (?:drive|driveway)"
    r"|can you verify (?:the|that) announcement"
    r"|skąd to wiesz|skad to wiesz)[?.!]*", re.IGNORECASE,
)


def evidence_question(text: str) -> bool:
    return bool(_QUERY.fullmatch(" ".join((text or "").split())))


def speech_evidence(outcome: dict) -> str | None:
    """The same summaries are used in the Timeline and on a spoken follow-up."""
    receipts = outcome.get("deliveries") or []
    if outcome.get("spoken") == "queued":
        return SPEECH_QUEUED
    if not receipts:
        if outcome.get("reason") in ("delivery_timeout", "delivery_failed"):
            return SPEECH_UNCONFIRMED
        # Not every legacy delivery backend reports receipts. Never infer playback.
        return SPEECH_ACCEPTED if outcome.get("spoken") is True else None
    accepted = [r for r in receipts if r.get("status") == "accepted"]
    if not accepted:
        return SPEECH_UNCONFIRMED
    if len(accepted) != len(receipts):
        return SPEECH_PARTIAL
    if all(r.get("playback") == "verified" for r in accepted):
        return SPEECH_VERIFIED
    return SPEECH_ACCEPTED


def privacy_stamp(rt) -> tuple[int, int]:
    speech = getattr(rt, "speech", None)
    return (getattr(speech, "_privacy_generation", 0), getattr(speech, "_guest_generation", 0))


def log_drive(rt, sentence: str, stamp: tuple[int, int]) -> None:
    if (rt is not None and privacy_stamp(rt) == stamp
            and not getattr(getattr(rt, "speech", None), "guest_mode", False)
            and (timeline := getattr(rt, "timeline", None)) is not None):
        timeline.add("drive_check", DRIVE_CHECK, evidence_detail=sentence)


@dataclass(frozen=True, slots=True)
class RequestEvidence:
    kind: str
    sentence: str
    entities: tuple[str, ...]
    stamp: tuple[int, int]
    at: datetime


def remember(rt, device_id: str | None, kind: str, sentence: str | None,
             entities: tuple[str, ...], stamp: tuple[int, int]) -> None:
    """Retain only status and device scope in the current voice session, not the image or message."""
    from .sessions import current_session
    from .voice_id import private_history

    session = current_session.get()
    if (not sentence or not entities or session is None or not session.running or session.closed
            or session.forgotten or privacy_stamp(rt) != stamp or private_history(rt, device_id)):
        return
    # Several requests in one turn are not one thing that a bare "how do you know?" can explain.
    if session.request_evidence is not None:
        session.request_evidence = RequestEvidence("", NOT_AVAILABLE, (), stamp, dt_util.utcnow())
    else:
        session.request_evidence = RequestEvidence(kind, sentence, entities, stamp, dt_util.utcnow())


async def explanation(hass, rt, session, user_input, language: str | None) -> str | None:
    """Explain the previous request in this exact session, without another model call."""
    from . import phrases
    from .llm_api import _entity_read_permission, _exposed
    from .voice_id import private_history

    if not evidence_question(user_input.text):
        return None
    saved = session.request_evidence
    # A generic follow-up about some other subject still uses the ordinary explanation path.
    asked = (user_input.text or "").casefold()
    kind = "drive" if any(w in asked for w in ("drive", "driveway")) else "speech" if "announcement" in asked else None
    if saved is None and kind is None:
        return None

    def usable():
        if saved is not None and saved.kind == "camera_history":
            from .door_history import history_origin

            if (not rt.security_events.tracking
                    or not history_origin(rt.options, user_input.context, user_input.device_id,
                                          user_input.satellite_id, hass=hass)):
                return False
        return (saved is not None and saved is session.request_evidence and any(session.owner)
                and not session.closed and not session.forgotten and saved.stamp == privacy_stamp(rt)
                and not private_history(rt, user_input.device_id) and bool(saved.entities)
                and (kind is None or kind == saved.kind)
                and 0 <= (dt_util.utcnow() - saved.at).total_seconds() <= rt.sessions.seconds)

    await phrases.async_load(hass, language)
    if not usable():
        return phrases.label(NOT_AVAILABLE, language)
    readable = await _entity_read_permission(hass, user_input.context)
    if not usable() or not all(readable(eid) and (saved.kind == "speech" or _exposed(hass, eid))
                              for eid in saved.entities):
        return phrases.label(NOT_AVAILABLE, language)
    return phrases.label(saved.sentence, language)
