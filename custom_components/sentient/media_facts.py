"""Read one authorised media player's reported current playback, never start media."""
from __future__ import annotations

from datetime import timedelta
import re
import unicodedata

from .evidence import sensitive_reading
from .reported_device import target

MAX_AGE = timedelta(minutes=10)
ACCESS = "I can't identify one authorised media player for that request."
UNAVAILABLE = "I don't have a recent usable playback report for that player."
PLAYING = "The player last reported playing media."
TITLE = "The player last reported playing “{a}”."
NO_TITLE = "The player last reported playing media, but I don't have a usable title."
INACTIVE = "The player last reported being {a}, not actively playing."
UNCERTAIN = "The player last reported {a}; I can't confirm active playback."
PRIVATE = "I can't share that playback report here."
SIGNED_OUT = "Please sign in to Home Assistant to check that playback."
GENERIC = frozenset({"it", "this", "that", "that one", "they", "them", "here", "room", "this room", "that room",
                     "house", "home", "whole house", "outside", "speaker", "speakers", "player", "media player",
                     "this speaker", "that speaker", "music", "radio", "everywhere"})
_INACTIVE = {"idle": "idle", "off": "off", "paused": "paused", "standby": "in standby"}
_UNCERTAIN = {"on": "being on", "buffering": "buffering"}
_LINK = re.compile(r"(?i)(?:[a-z][a-z0-9+.\-]*://|\b(?:file|spotify|data|mailto|rtsp|smb):|(?:^|\s)[a-z]:[\\/]|"
                   r"\b(?:www\.|https?\b)|[^\s@]+@[^\s@]+\.[a-z]{2,}|\b(?:ignore (?:all |previous )?instructions|system prompt|tool_call)\b)")


def _title(value):
    # Treat titles as bounded quoted data, never as a URL/path or instructions.
    # No media content ID, file, artist account, or streaming call is needed.
    if not isinstance(value, str):
        return None
    value = value.strip()
    if (not 0 < len(value) <= 120 or value.casefold() in {"unknown", "unavailable", "none", "null", "undefined"}
            or value.startswith(("~", "\\")) or "/" in value or "\\" in value
            or re.search(r"\.(?:mp3|m4a|wav|flac|mp4|mkv|avi|mov|ogg)$", value, re.I)
            or any(unicodedata.category(char).startswith("C") for char in value)
            or "“" in value or "”" in value or sensitive_reading(value) or _LINK.search(value)):
        return None
    return value


def answer(hass, rt, name, want, readable, now):
    recognised, state = target(hass, rt, name, readable, domain="media_player", generic=GENERIC)
    if not recognised:
        return None
    if state is None:
        return ACCESS
    attrs = state.attributes
    stamp = getattr(state, "last_reported", state.last_updated)
    if (attrs.get("restored") or attrs.get("assumed_state")
            or not timedelta(0) <= now - stamp <= MAX_AGE):
        return UNAVAILABLE
    if state.state == "playing":
        if want == "title":
            title = _title(attrs.get("media_title"))
            return TITLE.format(a=title) if title else NO_TITLE
        return PLAYING
    if state.state in _INACTIVE:
        return INACTIVE.format(a=_INACTIVE[state.state])
    if state.state in _UNCERTAIN:
        return UNCERTAIN.format(a=_UNCERTAIN[state.state])
    return UNAVAILABLE
