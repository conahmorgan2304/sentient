"""Sentient's own switches by voice: "is curiosity on?", "turn off the camera pop-ups".

Every on/off setting on the Settings page can be found by its name and read out. Changing one is read back first
("Turn off Camera pop-ups on tablets? It's on now.") and only happens after a yes, within two minutes, and the change
goes on the timeline. It's saved the same way the Settings page saves, a second after the voice has answered, so the
reply isn't cut short by the settings reload.

Settings that protect the house or someone's privacy (critical alerts, camera security, the night watch, unlocking
and scripts by voice, what's shared outside the house, who can see the page) can only be changed on the Settings page.
So can the ones that are always on and the ones that follow another switch. Guests can't change anything, and
neither can a signed-in person who isn't an administrator. No AI beyond the voice's own turn.

There's a switch in Settings (Voice → Conversations, on by default).
"""

from __future__ import annotations

import re
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.event import async_call_later

CONF_VOICE_SETTINGS = "voice_settings"
DEFAULT = True
OFFER_FOR = 120  # seconds a read-back stays good for its yes
SAVE_AFTER = 1.0  # seconds: let the voice finish its reply before the settings reload
MAX_FOUND = 6

# Only on the Settings page: safety, security, privacy and anything that reaches outside the house or opens access.
NOT_BY_VOICE = frozenset({
    "critical_alerts", "camera_security", "camera_security_describe", "camera_security_lingering", "night_watch", "night_watch_announce",
    "security_incidents", "security_audit", "security_reasoning", "voice_unlock", "voice_scripts", "guarded_control",
    "ask_first_by_label", "no_security_offers", "page_admin_only", "sidebar_panel", "privacy_log",
    "history_from_speakers", "voice_id", "voice_id_unknown", "share_learning", "share_clip_analysis",
    "personal_memory_api", "shared_memory_api", "ground_control", "ground_control_share_name",
    "ground_control_personal_memories", "ground_control_allow_wake_word", "telegram_enabled", "telegram_questions",
    "web_search", "email_read", "faces", "face_teach", "clip_whose", "update_checker", "auto_backup",
    "voice_settings",
})
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_SKIP = {"the", "a", "an", "is", "are", "on", "off", "turn", "switch", "setting", "settings", "option", "feature",
         "sentient", "my", "your", "please", "can", "you", "of", "for", "to", "it", "that", "this"}

_offered: dict[tuple[str, bool], float] = {}


def switches() -> list[str]:
    """Every on/off setting that can be changed by voice."""
    from .const import FIXED_SETTINGS
    from .websocket import GROUPS, _all_fields

    fields = _all_fields()
    keys = [k for g in GROUPS for k in g[4]]
    return [k for k in dict.fromkeys(keys)
            if k in fields and isinstance(fields[k][1], selector.BooleanSelector)
            and k not in FIXED_SETTINGS and k not in NOT_BY_VOICE]


def _words(text: str) -> set[str]:
    return {w for w in (m.casefold() for m in _WORD.findall(text or "")) if w not in _SKIP}


async def async_labels(hass: HomeAssistant) -> dict[str, str]:
    from .websocket import _labels

    labels, _helpers, _texts = await _labels(hass, "en")
    return labels


def is_on(options: dict[str, Any], key: str) -> bool:
    from .websocket import _with_defaults

    return bool(_with_defaults(options).get(key))


async def async_find(hass: HomeAssistant, options: dict[str, Any], words: str) -> list[dict[str, Any]]:
    """The switches whose name (or key) shares the most words with what was asked, best first."""
    labels = await async_labels(hass)
    asked = _words(words)
    scored = []
    for key in switches():
        name = labels.get(key) or key.replace("_", " ")
        have = _words(name) | _words(key.replace("_", " "))
        score = len(asked & have)
        if score:
            scored.append((-score, len(have), key, name))
    scored.sort()
    return [{"setting": key, "name": name, "on": is_on(options, key)} for _s, _n, key, name in scored[:MAX_FOUND]]


def offer(key: str, value: bool) -> None:
    now = time.monotonic()
    for stale in [k for k, at in _offered.items() if now - at > OFFER_FOR]:
        _offered.pop(stale, None)
    _offered[(key, value)] = now


def offered(key: str, value: bool) -> bool:
    at = _offered.get((key, value))
    return at is not None and time.monotonic() - at <= OFFER_FOR


@callback
def schedule_save(hass: HomeAssistant, entry: Any, key: str, value: bool) -> None:
    """Save as the Settings page does (followers move with their switch), just after the reply."""
    _offered.pop((key, value), None)

    @callback
    def _save(_now: Any) -> None:
        from .const import fixed_settings

        from homeassistant.config_entries import ConfigEntryState

        if entry.state is not ConfigEntryState.LOADED:
            return
        options = {**entry.data, **entry.options, key: value}
        options.update(fixed_settings(options))
        from .settings_history import changed_by

        with changed_by("voice"):
            hass.config_entries.async_update_entry(entry, options=options)

    async_call_later(hass, SAVE_AFTER, _save)
