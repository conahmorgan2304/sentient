"""One conversation, whichever room it's in: "turn it off again" upstairs, about the light from the kitchen.

Each speaker has its own conversation in Home Assistant, so a follow-up said in another room arrived with nothing before
it: the voice asked "turn what off?". Saying the wake word again on the *same* speaker already carried on.

Now a short request that leans on something said before ("and tomorrow?", "turn it off again", "what about upstairs?")
is given the last exchange from the other room, when all of this is true:

* it's the first thing said in this conversation, and nothing in it says what "it" is;
* the other exchange ended in the last few minutes, and it's the only one it could be;
* the voices aren't recognised as two different people, and neither room is private.

Only the words go with it. A question waiting for a yes, a confirmation or permission never does: those stay in the room
where they were asked. No extra AI call. Settings → Conversations: "Carry on from another room" (on by default).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.util import dt as dt_util

CONF_ROAMING = "carry_between_rooms"  # also the Settings key (config_flow, websocket GROUPS)
DEFAULT = True
WITHIN = timedelta(minutes=5)  # Home Assistant itself forgets a conversation after this long
SAME_TURN = timedelta(seconds=30)
MAX_WORDS = 14

_LEANS = re.compile(r"\b(?:it|that|this|them|those|these|one|again|same|instead|too|as well)\b", re.I)
# "it" that isn't anything: the weather, the time, how things are
_NOT_A_THING = re.compile(r"\b(?:what time is it|what day is it|what's it like|how's it going|is it (?:\w+ )?(?:raining|snowing|"
                          r"cold|warm|hot|windy|sunny|dark|late|safe|time|going to)|will it|it's (?:cold|hot|dark|freezing))\b", re.I)


def leans_back(text: str) -> bool:
    """Whether a request can't be understood without what was said before it."""
    from .followups import classify

    text = (text or "").strip().replace("’", "'")
    if not text or len(text.split()) > MAX_WORDS or _NOT_A_THING.search(text):
        return False
    return classify(text) is not None or bool(_LEANS.search(text))


def _when(turn: dict[str, Any]) -> datetime | None:
    return dt_util.parse_datetime(str(turn.get("at") or ""))


def _voice(hass: HomeAssistant, episode: dict[str, Any]) -> str | None:
    """Whose voice the last request in an exchange was matched to, if anyone's."""
    from .voice_id import RECENT_KEY

    asked = next((at for turn in reversed(episode["turns"]) if turn["who"] == "them" and (at := _when(turn))), None)
    for heard in hass.data.get(RECENT_KEY) or ():
        at = dt_util.parse_datetime(str(heard.get("at") or ""))
        if asked and at and heard.get("name") and abs(at - asked) <= SAME_TURN:
            return str(heard["name"]).casefold()
    return None


def _private(hass: HomeAssistant, rt: Any, room: str) -> bool:
    area = ar.async_get(hass).async_get_area_by_name(room)
    profile = rt.profiles.for_area(area.id if area else None) if getattr(rt, "profiles", None) is not None else None
    return bool(profile and profile.get("private"))


def earlier(hass: HomeAssistant, rt: Any, options: dict[str, Any], room: str | None, conversation_id: str | None,
            asked: str) -> dict[str, Any] | None:
    """The exchange in another room that this request carries on, with "same" when the voices match."""
    if not options.get(CONF_ROAMING, DEFAULT) or not room or not leans_back(asked) or _private(hass, rt, room):
        return None
    if rt.conversations.answered_already(conversation_id):
        return None  # this conversation has its own "it"
    from .voice_id import current_speaker, name_of

    now = dt_util.utcnow()
    speaking = (name_of(current_speaker.get()) or "").casefold() or None
    found = []
    for episode in rt.conversations.recent(hours=1, limit=20, exclude=conversation_id):
        last = _when(episode["turns"][-1]) if episode.get("turns") else None
        if last is None or now - last > WITHIN or not any(turn["who"] == "me" for turn in episode["turns"]):
            continue
        if not episode.get("room") or episode["room"] == room:
            continue
        voice = _voice(hass, episode)
        if (speaking and voice and voice != speaking) or _private(hass, rt, episode["room"]):
            continue
        found.append({"episode": episode, "same": bool(speaking and voice == speaking)})
    sure = [one for one in found if one["same"]]
    if sure:
        return sure[0]  # their own last exchange, whatever else was said in the house
    return found[0] if len(found) == 1 else None


def prompt_line(hass: HomeAssistant, rt: Any, options: dict[str, Any], room: str | None, conversation_id: str | None,
                asked: str) -> str | None:
    if (carried := earlier(hass, rt, options, room, conversation_id, asked)) is None:
        return None
    from .conversation_quality import TURN

    if (meta := TURN.get(None)) is not None:
        meta["carried"], meta["carry_kind"] = True, "other_room"
    episode = carried["episode"]
    said = " ".join(f"{'They said' if turn['who'] == 'them' else 'You said'}: \"{turn['text'][:200]}\"."
                    for turn in episode["turns"][-4:])
    who = "The same person" if carried["same"] else "Someone, probably the same person,"
    return (f"{who} was talking to you in the {episode['room']} a moment ago and is now in the {room}. {said} Their request "
            "now seems to carry on from that, so take \"it\", \"that\" or a missing subject from there and don't ask which "
            "one when that makes it clear. \"Here\" means the room they're in now. If it doesn't fit, ask. Nothing you "
            "asked in the other room has been agreed to.")
