"""Sentient's own switches by voice: "is curiosity on?", "turn off the camera pop-ups".

Every on/off setting on the Settings page can be found by its name and read out. Changing one is read back first
("Turn off Camera pop-ups on tablets? It's on now.") and only happens after a yes, within two minutes, and the change
goes on the timeline. It's saved the same way the Settings page saves, a second after the voice has answered, so the
reply isn't cut short by the settings reload.

Settings that protect the house or someone's privacy (critical alerts, camera security, the night watch, unlocking
and scripts by voice, what's shared outside the house, who can see the page) can only be changed on the Settings page.
So can the ones that are always on and the ones that follow another switch. Guests can't change anything, and
neither can an unsigned speaker or a signed-in person who is not an administrator. No AI beyond the voice's own turn.

There's a switch in Settings (Voice → Conversations, on by default).
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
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

# Feature gates that grant persistent execution authority, establish another
# voice endpoint, expose retained camera/phone information, or permit private
# information to be sent/retained. They require the Settings page; an existing
# enabled feature and its individually authorised actions are unaffected.
PAGE_ONLY_AUTHORITY = frozenset({
    "automation_builder", "automation_review", "rules", "watch_actions", "goal_plans",
    "voice_speed_restart", "offers_from_now_on", "earned_freedom",
    "memory_semantic_enabled", "telegram_questions_speak", "alexa_skill",
    "event_clips", "clip_watch", "clip_second_look", "clip_cover", "clip_keep", "rewind_voice",
    "personal_find_phone", "personal_zones", "personal_departure",
})
_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_SKIP = {"the", "a", "an", "is", "are", "on", "off", "turn", "switch", "setting", "settings", "option", "feature",
         "sentient", "my", "your", "please", "can", "you", "of", "for", "to", "it", "that", "this"}

READ_ON = "Turn on {a}? It's off now."
READ_OFF = "Turn off {a}? It's on now."
QUEUED = "The setting change is queued, not saved yet."
ADMIN = "Administrator access is required"
CANCELLED = "Cancelled. No action was taken."
PAGE_ONLY = "Change this setting on the Settings page."
CHANGED = "Things have changed since I asked. No action was taken; please ask again."


@dataclass(slots=True)
class Offer:
    scope: tuple
    turn: int
    context_id: str
    key: str
    value: bool
    options: dict
    stamp: tuple
    expires: float
    read_back: str
    presented: bool = False


def switches(*, read_authority: bool = False) -> list[str]:
    """Voice-editable switches; signed-in administrators can also read protected gates."""

    from .const import FIXED_SETTINGS
    from .websocket import GROUPS, _all_fields

    fields = _all_fields()
    keys = [k for g in GROUPS for k in g[4]]
    return [k for k in dict.fromkeys(keys)
            if k in fields and isinstance(fields[k][1], selector.BooleanSelector)
            and k not in FIXED_SETTINGS and k not in NOT_BY_VOICE
            and (read_authority or k not in PAGE_ONLY_AUTHORITY)]


def _words(text: str) -> set[str]:
    return {w for w in (m.casefold() for m in _WORD.findall(text or "")) if w not in _SKIP}


async def async_labels(hass: HomeAssistant, language: str = "en") -> dict[str, str]:
    from .websocket import _labels

    labels, _helpers, _texts = await _labels(hass, language)
    return labels


def is_on(options: dict[str, Any], key: str) -> bool:
    from .websocket import _with_defaults

    return bool(_with_defaults(options).get(key))


async def async_find(hass: HomeAssistant, options: dict[str, Any], words: str, *,
                     read_authority: bool = False) -> list[dict[str, Any]]:
    """The switches whose name (or key) shares the most words with what was asked, best first."""
    labels = await async_labels(hass)
    asked = _words(words)
    scored = []
    for key in switches(read_authority=read_authority):
        name = labels.get(key) or key.replace("_", " ")
        have = _words(name) | _words(key.replace("_", " "))
        score = len(asked & have)
        if score:
            scored.append((-score, len(have), key, name))
    scored.sort()
    return [{"setting": key, "name": name, "on": is_on(options, key),
             **({"changeable_by_voice": False} if key in PAGE_ONLY_AUTHORITY else {})}
            for _s, _n, key, name in scored[:MAX_FOUND]]


def _scope(llm_context):
    """Chat turn, authenticated principal and physical origin; no inferred identity."""
    from .conversation_quality import TURN
    from .outside import _turn

    context = llm_context.context
    turn = _turn()
    meta = TURN.get(None) or {}
    if (not turn or not turn[0] or turn[1] < 1 or context is None or not context.user_id
            or not context.id or meta.get("synthetic")):
        return None
    return (turn[0], context.user_id, llm_context.device_id, meta.get("history_satellite")), turn[1], context.id, turn[2]


def _private(rt, scope):
    from .voice_id import private_history

    return private_history(rt, scope[2], satellite_id=scope[3])


def _unchanged(entry, rt, proposal):
    from homeassistant.config_entries import ConfigEntryState
    from .request_evidence import privacy_stamp

    options = {**entry.data, **entry.options}
    return bool(entry.state is ConfigEntryState.LOADED and entry.runtime_data is rt
                and options == proposal.options and privacy_stamp(rt) == proposal.stamp
                and options.get(CONF_VOICE_SETTINGS, DEFAULT) and rt.options.get(CONF_VOICE_SETTINGS, DEFAULT)
                and proposal.key in switches()
                and not _private(rt, proposal.scope))


def _presented(offer):
    """For a direct HA conversation agent, verify the previous assistant read-back."""
    if offer.presented:
        return True
    from homeassistant.components.conversation.chat_log import current_chat_log

    chat = current_chat_log.get()
    if chat is None:
        return False
    seen_user = 0
    for message in chat.content:
        if message.role == "user":
            seen_user += 1
        elif seen_user == offer.turn and message.role == "assistant":
            if offer.read_back.casefold() in str(getattr(message, "content", "") or "").casefold():
                return True
    return False


def receipt(template, *, proposal=None, key=None, waiting=False):
    """Final speech must not claim a setting was changed before its deferred save."""
    from .conversation_quality import TURN

    meta = TURN.get(None)
    if meta is None:
        return
    previous = meta.get("voice_setting_receipt")
    # A repeated model call must not replace the valid read-back/queued receipt
    # with its same-turn refusal or another speculative success.
    if previous and (previous["template"] == QUEUED or previous.get("waiting") and template in (CANCELLED, CHANGED)):
        return
    meta["voice_setting_receipt"] = {"template": template, "proposal": proposal, "key": key, "waiting": waiting}


async def spoken(hass, data, language):
    from . import phrases

    await phrases.async_load(hass, language)
    template = phrases.label(data["template"], language)
    if key := data.get("key"):
        lang = (language or "en").lower().replace("_", "-")
        lang = lang if lang in ("pt-br", "zh-hant") else lang.split("-")[0]
        name = (await async_labels(hass, lang)).get(key) or key.replace("_", " ")
        return template.format(a=name)
    return template


async def change(hass, rt, entry, llm_context, key, want, name, confirmed):
    """A read-back is single-use and only a later authentic yes may consume it."""
    from .request_evidence import privacy_stamp
    from .sessions import YES, normalise
    from .voice_locale import answer
    from .focus import current_request

    scoped = _scope(llm_context)
    user_id = getattr(llm_context.context, "user_id", None)
    user = await hass.auth.async_get_user(user_id) if user_id else None
    if not (scoped and user and user.is_active and user.is_admin) or _private(rt, scoped[0]):
        receipt(ADMIN)
        return {"error": "Sign in as a Home Assistant administrator to change Sentient's settings; guest/private requests cannot change them.",
                "reason": "not_allowed"}
    scope, number, context_id, text = scoped
    options = {**entry.data, **entry.options}
    if not options.get(CONF_VOICE_SETTINGS, DEFAULT) or key not in switches():
        receipt(CANCELLED)
        return {"error": "That setting can't be changed by voice."}
    pending = rt.voice_setting_offers
    now = time.monotonic()
    for expired in [owner for owner, item in pending.items() if item.expires <= now]:
        pending.pop(expired, None)
    previous = pending.get(scope)
    if is_on(options, key) == want:
        pending.pop(scope, None)
        return {"setting": key, "name": name, "on": want, "note": f"It's already {'on' if want else 'off'}; nothing to change."}
    if confirmed:
        # The same-turn model retry is not a yes, but keep the original offer
        # so a real later user response can still approve it.
        if previous is not None and (number == previous.turn or context_id == previous.context_id):
            receipt(CANCELLED)
            return {"error": "The next user turn must confirm the read-back; no change was made."}
        previous = pending.pop(scope, None)
        actual = current_request.get() or text

        def yes(value):
            return bool(YES.fullmatch(normalise(value)) or answer(value, llm_context.language) == "yes")

        if not (previous and number == previous.turn + 1 and previous.key == key and previous.value == want
                and _presented(previous) and yes(text) and yes(actual) and _unchanged(entry, rt, previous)):
            receipt(CHANGED)
            return {"error": "No matching approval from the next user turn; read the setting back and wait for their yes."}
        schedule_save(hass, entry, rt, previous, name)
        receipt(QUEUED)
        return {"status": "queued", "setting": key, "name": name, "requested_on": want,
                "note": QUEUED + " Don't say it was saved or applied."}
    template = READ_ON if want else READ_OFF
    stamp = privacy_stamp(rt)
    snapshot = deepcopy(options)
    read_back = await spoken(hass, {"template": template, "key": key}, llm_context.language or "en")
    proposal = Offer(scope, number, context_id, key, want, snapshot, stamp,
                     now + OFFER_FOR, read_back)
    if not _unchanged(entry, rt, proposal):
        receipt(CHANGED)
        return {"error": "Settings changed while preparing the read-back; ask again."}
    pending[scope] = proposal
    while len(pending) > 100:
        pending.pop(next(iter(pending)))
    receipt(template, proposal=proposal, key=key, waiting=True)
    return {"read_back": read_back, "next": "Read this back exactly. Only after a clear yes in the next user turn, "
            "call again with the same setting and turn and confirmed true."}


@callback
def schedule_save(hass: HomeAssistant, entry: Any, rt: Any, proposal: Offer, name: str) -> None:
    """Queue one approved save; recheck authority and original options at execution."""
    async def _save(_now: Any) -> None:
        from .const import fixed_settings
        from .settings_history import changed_by

        user = await hass.auth.async_get_user(proposal.scope[1])
        if (not user or not user.is_active or not user.is_admin
                or hass.config_entries.async_get_entry(entry.entry_id) is not entry
                or not _unchanged(entry, rt, proposal)
                or time.monotonic() >= proposal.expires):
            return
        key, value = proposal.key, proposal.value
        options = {**entry.data, **entry.options, key: value}
        options.update(fixed_settings(options))
        with changed_by("voice"):
            saved = hass.config_entries.async_update_entry(entry, options=options)
        if saved and entry.options.get(key) is value:
            # Keep the two existing catalogue templates explicit so the
            # timeline translator can render each actual state correctly.
            if value:
                rt.timeline.add("voice", f"{name}: turned on by voice", "Sentient setting changed by voice")
            else:
                rt.timeline.add("voice", f"{name}: turned off by voice", "Sentient setting changed by voice")

    async_call_later(hass, SAVE_AFTER, _save)
