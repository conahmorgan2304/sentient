"""Reading the room: how to answer, from what's going on around the person. No AI, plain rules.

* something is playing where they are: one short sentence, so it isn't talked over;
* they're getting through several short requests in a row: keep up, don't chat;
* Sentient asked something last time and was left without an answer: it knows, so it can pick that up when it fits
  (never an offer to switch something, and never as agreement).

**Softer replies at night.** The night volume was only ever used for announcements: an answer at 2am came out at the
daytime level. While it's quiet hours or the house is asleep, a speaker someone talks to is turned down to the night
volume for its answer and put back when it has finished, unless somebody changed the volume meanwhile. What it was is
kept in storage until then, so a restart in between doesn't leave a speaker quiet.

Settings → Conversations: "Read the room" and "Softer replies at night" (both on by default; the second needs a night
volume). Off: nothing is added, and speakers keep their own volume.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_NIGHT_VOLUME, DOMAIN

_LOGGER = logging.getLogger(__name__)

CONF_READ_ROOM = "read_the_room"  # also Settings keys (config_flow, websocket GROUPS)
CONF_SOFT_REPLIES = "soft_night_replies"
DEFAULT = True
BRISK = timedelta(minutes=2)
BRISK_TURNS, BRISK_WORDS = 3, 8
LEFT_FROM, LEFT_UNTIL = timedelta(minutes=5), timedelta(hours=3)
SAME_LEVEL = 0.03  # speakers round


def lines(hass: HomeAssistant, rt: Any, options: dict[str, Any], room: str | None, device_id: str | None,
          conversation_id: str | None, asked: str) -> list[str]:
    """What the moment asks of the next answer (at most three short lines)."""
    if not options.get(CONF_READ_ROOM, DEFAULT) or not asked:
        return []
    from .delivery import playing_nearby
    from .voice_volume import speaker_of

    out = []
    speaker = speaker_of(hass, None, device_id)
    if speaker and playing_nearby(hass, [speaker]):
        out.append("Something is playing where they are: answer in one short sentence unless they ask for more.")
    if not room:
        return out
    now = dt_util.utcnow()
    here = [ep for ep in rt.conversations.recent(hours=4, limit=20) if ep.get("room") == room]
    quick = [turn for ep in here for turn in ep["turns"] if turn["who"] == "them" and len(turn["text"].split()) <= BRISK_WORDS
             and (at := _at(turn)) and now - at <= BRISK]
    if len(quick) >= BRISK_TURNS:
        out.append("They're getting through several things quickly: a few words each, no extra thoughts or questions.")
    elif not rt.sleep.asleep and not rt.conversations.answered_already(conversation_id) and (left := _left_open(here, conversation_id)):
        when, question = left
        out.append(f"At {dt_util.as_local(when):%H:%M} in this room you asked \"{question}\" and got no answer. If what they say now "
                   "is about that, pick it up from there; otherwise don't bring it up. Silence wasn't a yes.")
    return out


def _at(turn: dict[str, Any]):
    return dt_util.parse_datetime(str(turn.get("at") or ""))


def _left_open(here: list[dict[str, Any]], conversation_id: str | None):
    """The question that ended the last conversation in this room, if it was a plain one and nobody answered it."""
    from .reliability import actionable_offer
    from .security_offers import SECURITY_OFFER, sentences

    last = next((ep for ep in here if ep["id"] != (conversation_id or "")[-10:]), None)
    if last is None or not last["turns"] or last["turns"][-1]["who"] != "me":
        return None
    at, parts = _at(last["turns"][-1]), sentences(last["turns"][-1]["text"])
    question = parts[-1].strip() if parts else ""
    if (at is None or not LEFT_FROM <= dt_util.utcnow() - at <= LEFT_UNTIL or not question.endswith("?")
            or actionable_offer(question) or SECURITY_OFFER.search(question)):
        return None
    return at, question[:160]


class SoftReplies:
    """Turns a speaker down for its answer at night, and back up afterwards."""

    def __init__(self, hass: HomeAssistant, entry_id: str, rt: Any) -> None:
        self.hass, self.rt = hass, rt
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry_id}.soft_replies", private=True)
        self._was: dict[str, dict[str, Any]] = {}  # speaker -> its volume control, the level it had and the one set
        self._unsub = None

    async def async_start(self) -> None:
        data = await self._store.async_load()
        self._was = {k: v for k, v in (data or {}).items() if isinstance(v, dict) and {"control", "before", "set"} <= set(v)}
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed, event_filter=_satellite)
        for speaker in list(self._was):  # restarted in the middle of an answer
            state = self.hass.states.get(speaker)
            if state is not None and state.state == "idle":
                await self._put_back(speaker)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None

    def _night_level(self, speaker: str) -> float | None:
        options = self.rt.options
        night = options.get(CONF_NIGHT_VOLUME)
        if not night or not options.get(CONF_SOFT_REPLIES, DEFAULT):
            return None
        if not (self.rt.speech.quiet_hours_now() or self.rt.sleep.asleep):
            return None
        own = self.rt.profiles.volume(speaker) if getattr(self.rt, "profiles", None) is not None else None
        return min(float(night) / 100, own) if own else float(night) / 100

    @callback
    def _changed(self, event: Event) -> None:
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if new is None or (old is not None and old.state == new.state):
            return
        speaker = new.entity_id
        if new.state == "processing" and speaker not in self._was and (level := self._night_level(speaker)) is not None:
            self.hass.async_create_task(self._soften(speaker, level), eager_start=True)
        elif new.state == "idle" and speaker in self._was:
            self.hass.async_create_task(self._put_back(speaker), eager_start=True)

    async def _soften(self, speaker: str, level: float) -> None:
        from .ask_label import asks_first
        from .delivery import _level, _set, playing_nearby, volume_control
        from .never import blocked

        control = volume_control(self.hass, speaker)
        before = _level(self.hass, control) if control else None
        if before is None or before <= level + SAME_LEVEL or blocked(self.hass, control[1]) or asks_first(
                self.hass, self.rt.options, control[1]) or playing_nearby(self.hass, [speaker]):
            return  # with music on, this is the music's volume too
        self._was[speaker] = {"control": list(control), "before": before, "set": level}
        await self._store.async_save(self._was)  # before the change: a restart must be able to undo it
        try:
            await _set(self.hass, control, level)
        except Exception as err:  # noqa: BLE001 - the answer matters more than how loud it is
            _LOGGER.debug("Couldn't turn %s down for its answer: %s", speaker, err)
        state = self.hass.states.get(speaker)
        if state is not None and state.state == "idle":  # it finished while the volume was still changing
            await self._put_back(speaker)

    @callback
    def chosen(self, speaker: str) -> None:
        """Someone asked this speaker for a volume: that's the one it keeps."""
        if self._was.pop(speaker, None) is not None:
            self._store.async_delay_save(lambda: self._was, 0)

    async def _put_back(self, speaker: str) -> None:
        from .delivery import _level, _set

        was = self._was.pop(speaker, None)
        if was is None:
            return
        control = tuple(was["control"])
        now = _level(self.hass, control)
        try:
            if now is not None and abs(now - was["set"]) <= SAME_LEVEL:  # nobody chose another level meanwhile
                await _set(self.hass, control, was["before"])
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Couldn't put the volume of %s back to %d%%: %s", speaker, round(was["before"] * 100), err)
        await self._store.async_save(self._was)


@callback
def _satellite(data: Any) -> bool:
    return str(data.get("entity_id", "")).startswith("assist_satellite.")
