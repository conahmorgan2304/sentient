"""People profiles: whose memory is whose, how sure Sentient is about who's asking, and what that allows. No AI.

One profile for each person who lives here, made on the People page with them present and agreeing. A memory belongs to
a profile by a lasting id, so renaming a person or their saved voice never loses it.

**How sure** (worked out afresh for every request):

* **sure** — a strong voice match backed up by their phone in the same room or by a clear lead over the next saved
  voice; a login only they use; or they said yes when asked. Their everyday and personal memories, and saving as theirs.
* **probably** — an ordinary match, one kept from a moment ago, a login others might use, or only their phone in the
  room. Everyday things only; it asks "Is that you, Alex?" before anything personal, and before saving or forgetting.
* **not sure** — nobody matched, Alexa, a private room, or guest mode. Household facts only.

**Three kinds of memory**: *everyday* (usual levels, likes), *personal* (only for its owner, when they ask) and
*private* (never spoken, never given to an AI, shown only to the person signed in as its owner).

A child's profile learns nothing by itself; adults add to it, and only an adult Sentient is sure of can change it by
voice. Guests have no profile and nothing is saved for them. Being sure never unlocks anything, changes the alarm or
skips a confirmation: nothing outside memories and preferences reads these levels.

Off (the default): memories and voices work as they did before profiles, except that private ones stay private.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
import logging
import re
from statistics import median
from typing import Any
import uuid

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

CONF_PEOPLE_PROFILES = "people_profiles"
KEY = f"{DOMAIN}_members"  # hass.data: the running store, for code that only has hass
ADULT, CHILD = "adult", "child"
SURE, PROBABLY, UNSURE = "sure", "probably", "unsure"
EVERYDAY, PERSONAL, PRIVATE = "everyday", "personal", "private"
LEVELS = (EVERYDAY, PERSONAL, PRIVATE)
STRONG = 0.75  # a voice match this close can count towards being sure (the page shows a week of real scores to judge it by)
CLEAR_LEAD = 0.20  # this far ahead of the next saved voice, the match can't easily be the other person
ASK_FOR = 120  # seconds "Is that you?" waits for its answer
KEEP_YES = 300  # seconds a yes (or a no) holds on the speaker it was said to
SCORES_KEPT, SCORE_DAYS = 400, 7
MOST_PEOPLE = 12
# the voice couldn't be compared at all, so it says nothing about who it was (a voice that was compared and didn't match does)
NOT_JUDGED = {"insufficient_speech", "recognition_busy", "engine_unavailable", "no_profiles", "unsupported_audio"}

_YES = re.compile(r"^(?:(?:yes|yeah|yep|yup|aye|correct)\b.{0,40}|it is|it'?s me.{0,20}|that'?s (?:me|right).{0,20}|speaking)[.! ]*$", re.I)
_NO = re.compile(r"^(?:(?:no|nope|nah)\b.{0,60}|it'?s not.{0,40}|not me)[.! ]*$", re.I)


@dataclass
class Member:
    """One person's profile. Links are all optional; a phone comes with the Home Assistant person it belongs to."""

    name: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    kind: str = ADULT
    person: str | None = None  # person.… in Home Assistant: its login and its tracked phone
    voice_id: str | None = None  # the saved voice's lasting id in Sentient Voice Recognition
    voice_name: str | None = None  # what that voice is called there, for what was saved under it
    face: str | None = None  # their name in Frigate's face library
    own_login: bool = False  # nobody else uses this person's Home Assistant login (no shared tablet signed in as them)
    face_photos: bool = False  # their Frigate face photo may go to the AI with a clip, to tell who it is
    style: str = ""  # how they like being spoken to
    created: str = field(default_factory=lambda: dt_util.now().isoformat())

    @property
    def key(self) -> str:
        """The name their things were saved under before profiles, so switching profiles off leaves them where they were."""
        return (self.voice_name or self.name).strip().casefold()


@dataclass(frozen=True)
class Turn:
    """Who this request is from, as far as can be told."""

    member: Member | None
    level: str
    why: str
    strong: bool = False
    where: str | None = None  # the speaker, login or conversation it came through
    resumed: bool = False  # they've just answered "Is that you?": what they asked before it can go ahead

    @property
    def sure(self) -> bool:
        return self.member is not None and self.level == SURE


NOBODY = Turn(None, UNSURE, "nobody could be told apart")
CURRENT: ContextVar[Turn | None] = ContextVar("sentient_member_turn", default=None)
PERSONAL_TURN: ContextVar[dict[str, bool] | None] = ContextVar("sentient_personal_turn", default=None)  # set while answering


def active(hass: HomeAssistant) -> "Members | None":
    """The profiles, when they're switched on."""
    members = hass.data.get(KEY)
    return members if members is not None and members.enabled else None


def ask_line(name: str) -> str:
    return f"Is that you, {name}?"


class Members:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt: Callable[[], Any]) -> None:
        self.hass, self.options, self._rt = hass, options, rt
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.people", private=True)
        self.people: dict[str, Member] = {}
        self.scores: list[dict[str, Any]] = []  # how sure each request was: no names, no words, a week at most
        self._asked: dict[str, tuple[str, float]] = {}  # where -> (who was asked about, when)
        self._answers: dict[str, tuple[str, bool, float]] = {}  # where -> (who, yes or no, when)
        self._private_to: dict[str, str | None] = {}  # conversation -> whose personal things came up in it

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_PEOPLE_PROFILES))

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        known = set(Member.__dataclass_fields__)
        for row in data.get("people") or []:
            if isinstance(row, dict) and row.get("id") and row.get("name"):
                member = Member(**{k: v for k, v in row.items() if k in known})
                self.people[member.id] = member
        self.scores = [r for r in data.get("scores") or [] if isinstance(r, dict) and "t" in r][-SCORES_KEPT:]
        self.hass.data[KEY] = self
        self.configure(self.options)

    def configure(self, options: dict[str, Any]) -> None:
        self.options = options
        if (rt := self._rt()) is not None:
            rt.memory.profiles_on = self.enabled
        if not self.enabled:
            self._asked.clear()
            self._answers.clear()
            if self.scores:  # only kept to judge the levels by; the profiles themselves stay
                self.scores = []
                self._save()

    @callback
    def async_stop(self) -> None:
        if self.hass.data.get(KEY) is self:
            self.hass.data.pop(KEY)

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"people": [asdict(m) for m in self.people.values()], "scores": self.scores}, 5)

    def forget(self, since: float, until: float | None = None) -> None:
        """"Forget the last two days" takes the scores from then too. Profiles were made by a person, so they stay."""
        self.scores = [r for r in self.scores if r["t"] < since or (until is not None and r["t"] > until)]
        self._answers.clear()
        self._asked.clear()
        self._save()

    # ----- who is asking ----------------------------------------------------------------------------------------
    def _by_voice(self, speaker: Any) -> Member | None:
        if speaker_id := getattr(speaker, "speaker_id", None):
            return next((m for m in self.people.values() if m.voice_id == speaker_id and m.kind == ADULT), None)
        return None

    def _by_person(self, entity_id: str | None) -> Member | None:
        return next((m for m in self.people.values() if entity_id and m.person == entity_id), None)

    def by_user(self, user_id: str | None) -> Member | None:
        """The profile whose Home Assistant person has this login."""
        if not user_id:
            return None
        return next((m for m in self.people.values() if m.person and (st := self.hass.states.get(m.person)) is not None
                     and st.attributes.get("user_id") == user_id), None)

    def _phone_here(self, area_id: str | None) -> Member | None:
        """Whose phone is the only tracked phone in the room, when it belongs to somebody with a profile."""
        from .people import _phone_in_room

        name = _phone_in_room(self.hass, self.options, area_id)
        return next((m for m in self.people.values() if name and m.person
                     and (st := self.hass.states.get(m.person)) is not None and st.name == name), None)

    def _judge(self, *, speaker: Any, user_id: str | None, area_id: str | None) -> Turn:
        from .voice_id import UNKNOWN_SPEAKER, name_of

        heard = speaker is not None and speaker is not UNKNOWN_SPEAKER
        reason = getattr(speaker, "reason", None) if heard else None
        phone = self._phone_here(area_id)
        if heard and name_of(speaker) is not None:
            if not getattr(speaker, "share_name", False):
                return Turn(None, UNSURE, "sharing matched names is off in Voice Recognition")
            if (member := self._by_voice(speaker)) is None:
                return Turn(None, UNSURE, "that voice isn't linked to a profile")
            score, lead = (finite_float(getattr(speaker, k, None)) for k in ("similarity", "lead"))
            if reason == "matched" and score is not None and score >= STRONG:
                if phone is member:
                    return Turn(member, SURE, "a strong voice match, and their phone is in the room", strong=True)
                if lead is not None and lead >= CLEAR_LEAD:
                    return Turn(member, SURE, "a strong voice match, well ahead of anyone else's", strong=True)
                return Turn(member, PROBABLY, "a strong voice match with nothing else to back it up", strong=True)
            if reason == "carried_over":
                return Turn(member, PROBABLY, "their voice was matched here a moment ago")
            return Turn(member, PROBABLY, "a voice match, not a strong one")
        if speaker is UNKNOWN_SPEAKER or (heard and reason not in NOT_JUDGED):
            return Turn(None, UNSURE, "the voice wasn't matched")  # says more than a phone nearby or who's signed in
        if (member := self.by_user(user_id)) is not None:
            if member.own_login:
                return Turn(member, SURE, "signed in on a login only they use", strong=True)
            return Turn(member, PROBABLY, "signed in as them, on a login others might use")
        if phone is not None:
            return Turn(phone, PROBABLY, "theirs is the only tracked phone in the room")
        return NOBODY

    def turn(self, *, speaker: Any, user_id: str | None = None, area_id: str | None = None, where: str | None = None,
             text: str = "", language: str | None = None, withheld: bool = False) -> Turn:
        """Who this is from. *where*: the speaker or login it came through, for an answer to "Is that you?".
        *withheld*: Alexa, a private room or guest mode, where nobody is told apart."""
        now = dt_util.utcnow().timestamp()
        if withheld:
            self._asked.pop(where or "", None)
            return Turn(None, UNSURE, "nobody is told apart in guest mode, in a private room or through Alexa")
        found = replace(self._judge(speaker=speaker, user_id=user_id, area_id=area_id), where=where)
        asked = self._asked.pop(where, None) if where else None
        if asked and found.member is None and getattr(speaker, "reason", None) == "carried_over":
            # Voice Recognition 0.5.1 holds back the name of a voice carried over to a "yes". Being asked "Is that you?"
            # already needed the name to be shared, so here, and only here, whose voice it was still counts.
            if (member := self._by_voice(speaker)) is not None and member.id == asked[0]:
                found = Turn(member, PROBABLY, "their voice was matched here a moment ago", where=where)
        resumed = False
        if asked and now - asked[1] <= ASK_FOR and asked[0] in self.people:
            said = " ".join(text.replace("’", "'").split())
            # a yes only counts for the person asked about, and not from a voice heard to be somebody else's
            same = found.member is not None and found.member.id == asked[0]
            from .voice_locale import answer as yes_or_no

            heard = "no" if _NO.match(said) else "yes" if _YES.match(said) else yes_or_no(said, language) if language else None
            if heard == "no":
                self._answers[where] = (asked[0], False, now)
            elif heard == "yes" and same:
                self._answers[where] = (asked[0], True, now)
                resumed = True
        answer = self._answers.get(where) if where else None
        if answer and now - answer[2] > KEEP_YES:
            del self._answers[where]
            answer = None
        if answer and found.member is not None and found.level != SURE and found.member.id == answer[0]:
            if answer[1]:
                found = Turn(found.member, SURE, "they said yes when asked", where=where, resumed=resumed)
            else:
                found = Turn(None, UNSURE, "they said it isn't them", where=where)
        return found

    def note(self, turn: Turn, speaker: Any) -> None:
        """Keep how sure this was, so the level can be judged on a week of real scores."""
        now = dt_util.utcnow().timestamp()
        score = finite_float(getattr(speaker, "similarity", None))
        self.scores = [r for r in self.scores if r["t"] >= now - SCORE_DAYS * 86400][-(SCORES_KEPT - 1):]
        self.scores.append({"t": now, "level": turn.level, "score": None if score is None else round(score, 3),
                            "reason": getattr(speaker, "reason", None)})
        self._save()

    def ask(self, turn: Turn) -> str:
        """Hold "Is that you?" open on this speaker and return the question."""
        if turn.where:
            self._asked[turn.where] = (turn.member.id, dt_util.utcnow().timestamp())
        return ask_line(turn.member.name)

    def mark_personal(self, turn: Turn | None = None) -> None:
        """Something personal came up in this conversation: it stays out of the record every voice can look back
        through, and nobody else can carry it on."""
        if (seen := PERSONAL_TURN.get()) is not None:
            seen["used"] = True
        try:
            from homeassistant.components.conversation.chat_log import current_chat_log

            log = current_chat_log.get()
        except ImportError:
            log = None
        if log is not None:
            self.keep_apart(log.conversation_id, turn or CURRENT.get() or NOBODY)

    def keep_apart(self, conversation_id: str | None, turn: Turn) -> None:
        if not conversation_id:
            return
        self._private_to[conversation_id] = turn.member.id if turn.member else None
        for old in list(self._private_to)[:-200]:
            del self._private_to[old]
        if (rt := self._rt()) is not None and getattr(rt, "conversations", None) is not None:
            rt.conversations.keep_out(conversation_id)

    def somebody_elses(self, conversation_id: str | None, turn: Turn) -> bool:
        """A conversation somebody else's personal things came up in, or one this person can't be tied to."""
        if not conversation_id or conversation_id not in self._private_to:
            return False
        whose = self._private_to[conversation_id]
        return whose is not None and (turn.member is None or turn.member.id != whose)

    def for_context(self, llm_context: Any) -> Turn:
        """The turn being answered; worked out from the login or the room when another agent is using Sentient's tools."""
        if (turn := CURRENT.get()) is not None:
            return turn
        from .focus import via_alexa
        from .voice_id import current_speaker

        rt = self._rt()
        device_id = getattr(llm_context, "device_id", None)
        context = getattr(llm_context, "context", None)
        profile = rt.profiles.for_device(device_id) if rt is not None and rt.profiles is not None else None
        return self.turn(
            speaker=current_speaker.get(), user_id=context.user_id if context else None, area_id=self.area_of(device_id),
            where=device_id or (context.user_id if context else None),
            withheld=bool(rt is None or rt.speech.guest_mode or via_alexa.get() or (profile or {}).get("private")))

    def area_of(self, device_id: str | None) -> str | None:
        from homeassistant.helpers import device_registry as dr

        device = dr.async_get(self.hass).async_get(device_id) if device_id else None
        return device.area_id if device else None

    # ----- what that lets them have -----------------------------------------------------------------------------
    def owner_of(self, memory: Any) -> str | None:
        """Whose a memory is: a profile's id, "?" for somebody without one, None for the household's."""
        if memory.person:
            return memory.person if memory.person in self.people else "?"
        if memory.settled:
            return None
        from .voice_id import known_people, owner_of

        # said before profiles: filed under a name, or worded "Alex: ..."
        names = {n: m.id for m in self.people.values() for n in (m.key, m.name.casefold())}
        name = (memory.owner or "").strip().casefold() or owner_of(memory.text, known_people(self.hass) | set(names))
        return names.get(name, "?") if name else None

    def may_have(self, memory: Any, turn: Turn) -> bool:
        if memory.level == PRIVATE:
            return False
        if (owner := self.owner_of(memory)) is None:
            return True
        if turn.member is None or turn.level == UNSURE:
            return False
        mine = owner == turn.member.id
        theirs = turn.member.kind == ADULT and owner in self.people and self.people[owner].kind == CHILD
        return (mine or theirs) and (turn.level == SURE or memory.level == EVERYDAY)

    def scope(self, memories: Iterable[Any], turn: Turn | None = None) -> list[Any]:
        """What this person may be told: their own first, then the household's. Never anybody else's."""
        turn = turn or CURRENT.get() or NOBODY
        allowed = [m for m in memories if self.may_have(m, turn)]
        return sorted(allowed, key=lambda m: self.owner_of(m) is None)

    def held_back(self, memories: Iterable[Any], turn: Turn) -> bool:
        """Whether being sure it's them would give them more of *memories*."""
        if turn.member is None or turn.level != PROBABLY:
            return False
        sure = Turn(turn.member, SURE, "")
        return any(self.may_have(m, sure) and not self.may_have(m, turn) for m in memories)

    def may_send_face(self, name: str) -> bool:
        """Whether this Frigate face may go to the AI with a clip: only when its person's profile says so."""
        return any(m.face and m.face.casefold() == name.casefold() and m.face_photos for m in self.people.values())

    def has_face(self, name: str) -> bool:
        """Whether somebody's profile is linked to this Frigate face, so it may be put to them (never a child's)."""
        return any(m.face and m.face.casefold() == name.casefold() for m in self.people.values())

    def names_a_child(self, text: str) -> Member | None:
        return next((m for m in self.people.values() if m.kind == CHILD and _names(text, m.name)), None)

    def prompt_lines(self, turn: Turn) -> list[str]:
        if turn.member is None or turn.level == UNSURE:
            return ["It isn't known who's talking: don't guess a name, and don't bring up anything about one person's "
                    "likes, plans or memories. If they ask for something about themselves, say you can't tell who's asking."]
        name = turn.member.name
        style = [f"How {name} likes being spoken to: {turn.member.style}"] if turn.member.style else []
        never = "It never allows anything that needs a confirmation, and if they say they're someone else, believe them."
        if turn.level == SURE:
            again = " They've just confirmed that: carry on with what they asked before you asked." if turn.resumed else ""
            return [f"This is {name} ({turn.why}).{again} Treat what they say about themselves as about {name}. Bring up "
                    f"personal things only when they ask about them. {never}", *style]
        return [f"This is probably {name} ({turn.why}), not certainly. Nothing personal of theirs is given to you until it's "
                f"certain: if they ask about themselves or want something about them remembered or forgotten, use the memory "
                f"tool as usual; it says when to ask \"{ask_line(name)}\" first, and then ask exactly that. {never}", *style]

    async def async_send_link(self, member: Member) -> bool:
        """Point their own phone at their private notes. Only the link goes: a notification passes through Google or
        Apple on its way, so the notes themselves never do."""
        from homeassistant.helpers import device_registry as dr, entity_registry as er
        from homeassistant.util import slugify

        from .const import PANEL_URL_PATH
        from .phrases import async_written

        state = self.hass.states.get(member.person) if member.person else None
        registry, sent = er.async_get(self.hass), False
        for tracker in (state.attributes.get("device_trackers") or ()) if state is not None else ():
            entry = registry.async_get(tracker)
            if entry is None or entry.platform != "mobile_app" or not entry.device_id:
                continue
            device = dr.async_get(self.hass).async_get(entry.device_id)
            for name in dict.fromkeys(slugify(n) for n in ((device.name, device.name_by_user) if device else ()) if n):
                if not self.hass.services.has_service("notify", f"mobile_app_{name}"):
                    continue
                link = f"/{PANEL_URL_PATH}/mind"
                try:
                    await self.hass.services.async_call("notify", f"mobile_app_{name}", {
                        "title": "Sentient", "message": await async_written(self.hass, self.options, "Your private notes are on the People page."),
                        "data": {"url": link, "clickAction": link, "tag": "sentient-people"}}, blocking=True)
                    sent = True
                except Exception:  # noqa: BLE001 - a phone that's gone: the page still has them
                    _LOGGER.debug("Couldn't send the People page link", exc_info=True)
                break
        return sent

    # ----- profiles ---------------------------------------------------------------------------------------------
    def save(self, data: dict[str, Any]) -> Member:
        """Make or change a profile. Raises ValueError with what's wrong, in plain words."""
        name = " ".join(str(data.get("name") or "").split())[:40]
        if not name:
            raise ValueError("Give the profile a name.")
        member = self.people.get(data["id"]) if data.get("id") else None
        if data.get("id") and member is None:
            raise ValueError("That profile isn't there any more.")
        others = [m for m in self.people.values() if m is not member]
        if any(m.name.casefold() == name.casefold() for m in others):
            raise ValueError("Somebody already has a profile with that name.")
        if member is None and len(others) >= MOST_PEOPLE:
            raise ValueError(f"There can be up to {MOST_PEOPLE} profiles.")
        kind = CHILD if data.get("kind") == CHILD else ADULT
        links = {k: data.get(k) or None for k in ("person", "voice_id", "face")}
        if kind == CHILD:  # a child is never told apart by voice or face
            links["voice_id"] = links["face"] = None
        for k, what in (("person", "Home Assistant person"), ("voice_id", "voice"), ("face", "face")):
            if links[k] and any(getattr(m, k) == links[k] for m in others):
                raise ValueError(f"That {what} is already linked to somebody else.")
        fresh = member is None
        if fresh:
            member = Member(name=name)
            self.people[member.id] = member
        before = {member.key, member.name.casefold()} if not fresh else set()
        member.name, member.kind = name, kind
        if links["voice_id"] != member.voice_id:
            member.voice_name = None
        member.person, member.voice_id, member.face = links["person"], links["voice_id"], links["face"]
        if member.voice_id and data.get("voice_name"):
            member.voice_name = str(data["voice_name"])[:40]
        member.own_login = bool(data.get("own_login")) and member.person is not None
        member.face_photos = bool(data.get("face_photos")) and member.face is not None
        member.style = " ".join(str(data.get("style") or "").split())[:200]
        self._claim(member, before)
        self._save()
        return member

    def _claim(self, member: Member, before: set[str]) -> None:
        """Tie what was saved under their name to the profile, and keep it under the name they have now."""
        rt = self._rt()
        if rt is None:
            return
        from .voice_id import owner_of

        names = {member.key, member.name.casefold()}
        rt.memory.claim(member.id, member.key, lambda m: (m.owner or "").strip().casefold() in names or (
            not m.owner and owner_of(m.text, names) is not None))
        if rt.tastes is not None:
            rt.tastes.rename((before | names) - {member.key}, member.key)

    def voice_renamed(self, speaker: Any) -> None:
        """A saved voice was renamed in Voice Recognition: the link holds, and the name kept with it follows."""
        name = getattr(speaker, "display_name", None)
        if (member := self._by_voice(speaker)) is None or not name or member.voice_name == name:
            return
        before = {member.key}
        member.voice_name = name
        self._claim(member, before)
        self._save()

    def remove(self, member_id: str) -> dict[str, int] | None:
        """Delete a profile with its memories and preferences, from everything kept now. Backups aren't touched."""
        if (member := self.people.get(member_id)) is None:
            return None
        rt = self._rt()
        gone = {"memories": 0, "preferences": 0}
        if rt is not None:
            gone["memories"] = rt.memory.drop([m.id for m in rt.memory.all_items if self.owner_of(m) == member_id])
            if rt.tastes is not None:
                gone["preferences"] = rt.tastes.drop({member.key, member.name.casefold()})
        del self.people[member_id]
        self._asked = {k: v for k, v in self._asked.items() if v[0] != member_id}
        self._answers = {k: v for k, v in self._answers.items() if v[0] != member_id}
        if (turn := CURRENT.get()) is not None and turn.member is member:
            CURRENT.set(NOBODY)
        self._save()
        return gone

    # ----- the People page --------------------------------------------------------------------------------------
    def to_confirm(self) -> list[dict[str, Any]]:
        """Household memories that name somebody with a profile, for a person to say whose they are."""
        rt = self._rt()
        out = []
        for m in rt.memory.items if rt is not None else []:
            if m.settled or m.category == "correction" or self.owner_of(m) is not None:
                continue
            named = [p for p in self.people.values() if _names(m.text, p.name)]
            if len(named) == 1:
                out.append({**m.as_dict(), "suggest": named[0].id})
        return sorted(out, key=lambda m: m["created"], reverse=True)

    def certainty(self) -> dict[str, Any]:
        oldest = dt_util.utcnow().timestamp() - SCORE_DAYS * 86400
        rows = [r for r in self.scores if r["t"] >= oldest]
        scores = [r["score"] for r in rows if r.get("score") is not None and r.get("reason") == "matched"]
        return {"requests": len(rows), "levels": {k: sum(r["level"] == k for r in rows) for k in (SURE, PROBABLY, UNSURE)},
                "matched": len(scores), "middle": round(median(scores), 2) if scores else None,
                "strong": sum(s >= STRONG for s in scores), "strong_from": STRONG}

    def listing(self, user_id: str | None, admin: bool) -> list[dict[str, Any]]:
        """Each profile with everything held for it. Somebody else's private notes are only counted, even for an
        administrator; without administrator rights a person sees their own profile alone."""
        rt = self._rt()
        me = self.by_user(user_id)
        out = []
        for member in sorted(self.people.values(), key=lambda m: (m.kind, m.name.casefold())):
            mine = me is member
            if not (admin or mine):
                continue
            held = [m for m in rt.memory.all_items if self.owner_of(m) == member.id] if rt is not None else []
            readable = [m for m in held if m.level != PRIVATE or mine]
            out.append({**asdict(member), "mine": mine, "hidden": len(held) - len(readable),
                        "memories": [m.as_dict() for m in sorted(readable, key=lambda m: m.created, reverse=True)],
                        "usual": rt.tastes.held_for(member.key) if rt is not None and rt.tastes is not None else [],
                        "login": bool(member.person and (st := self.hass.states.get(member.person)) is not None
                                      and st.attributes.get("user_id"))})
        return out

    def unclaimed(self) -> list[dict[str, Any]]:
        """Memories kept for somebody who has no profile (now): given to nobody until they're moved or deleted."""
        rt = self._rt()
        return [m.as_dict() for m in rt.memory.items if self.owner_of(m) == "?"] if rt is not None else []

    # ----- backup -----------------------------------------------------------------------------------------------
    def export(self) -> list[dict[str, Any]]:
        return [asdict(m) for m in self.people.values()]

    def restore(self, rows: Iterable[Any]) -> int:
        """Add the profiles a backup has and this house doesn't."""
        added = 0
        for row in rows:
            if (not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"] or row["id"] in self.people
                    or not isinstance(row.get("name"), str)):
                continue
            wanted = {k: v for k, v in row.items() if k in Member.__dataclass_fields__ and k != "id"}
            try:
                member = self.save(wanted)
            except ValueError:
                continue
            self.people.pop(member.id)  # under the id its memories carry
            claimed = member.id
            member.id = row["id"]
            if isinstance(row.get("created"), str):
                member.created = row["created"]
            self.people[member.id] = member
            if (rt := self._rt()) is not None:
                rt.memory.claim(member.id, member.key, lambda m, old=claimed: m.person == old)
            added += 1
        return added


def _names(text: str, name: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(name)}(?:['’]s)?(?!\w)", text or "", re.I))
