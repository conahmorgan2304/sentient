"""Messages that follow people, and closing loops.

**Follow you.** Something said where nobody was about (no one in any speaker's room), or held
back for quiet hours or a hush, is kept for a while. The next time someone turns up in a room
with a speaker, it's passed on there: "Earlier: the parcel came." Each message is passed on
once, and dropped after a set time.

**Closing loops.** Sentient checks back on things instead of forgetting them:
* a follow-up an agent set ("I'll check the living room's warmed up in an hour") — at the time
  it looks at the device and says how it went;
* a watch that ran out without what it was waiting for ("no sign of the post today").
Follow-ups go through the same queue when nobody's about, so they're never lost.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import re
from typing import Any, Callable
import uuid

from homeassistant.const import EVENT_STATE_CHANGED, STATE_ON
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_FOLLOW_MINUTES,
    CONF_FOLLOW_UPS,
    CONF_FOLLOW_YOU,
    CONF_QUIET_END,
    DEFAULT_FOLLOW_MINUTES,
    DEFAULT_QUIET_END,
    DOMAIN,
    EVENT_WATCH_EXPIRED,
    PRIORITY_LOW,
)
from .numeric import finite_float
from .presence import area_of, is_presence

_LOGGER = logging.getLogger(__name__)

SETTLE_SECONDS = 8  # let them get into the room first
MAX_QUEUE = 8
SAY_AT_ONCE = 3
REPEAT_HOURS = 12  # something said out loud this recently isn't passed on again
# things held back that are worth passing on later; everyday remarks aren't
_KEEP_SOURCES = ("watch", "reminder", "followup", "visitor", "door", "security", "parcel", "thought")


def next_quiet_end(now: datetime, quiet_end: str) -> datetime:
    """The next end of quiet hours after now (local)."""
    try:
        h, m, *_ = (int(x) for x in quiet_end.split(":"))
    except ValueError:
        h, m = 8, 0
    end = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return end if end > now else end + timedelta(days=1)


_NUMBER = re.compile(r"[-−]?\d+(?:[.,]\d+)?")


def same_news(a: str, b: str) -> bool:
    """'down to 0 degrees' and 'down to -1 degrees' are the same news with a newer number."""
    return _NUMBER.sub("#", a.lower()).strip() == _NUMBER.sub("#", b.lower()).strip()


def _unoverlap(text: str) -> str:
    """'Overnight, it's down to 0…' said under an 'Overnight:' heading loses its own 'Overnight,'."""
    return re.sub(r"^(overnight|earlier),\s*", "", text, flags=re.I).strip()


def compose(items: list[dict[str, Any]]) -> str:
    """'Earlier: …' for things nobody heard, 'Overnight: …' for things held for quiet hours (nobody was away:
    it was just too early to say them); overnight thoughts said as they are."""
    told = [q for q in items if q.get("source") != "thought"]
    thoughts = [q["text"].rstrip(".!? ") + "." for q in items if q.get("source") == "thought"]
    out = []
    if told:
        quiet = all(q.get("quiet") for q in told)
        said = [(_unoverlap(q["text"]) if quiet else q["text"]).rstrip(".!? ") + "." for q in told]
        said = [s[:1].upper() + s[1:] for s in said]
        # never "while you were away": nobody heard it because nobody was by a speaker, not because they'd gone out
        lead = "Overnight: " if quiet else "Earlier: "
        out.append(lead + " ".join(said))
    if thoughts:
        out.append(("A thought from overnight: " if not told else "And a thought from overnight: ") + " ".join(thoughts))
    return " ".join(out)


class FollowYou:
    """A short queue of messages nobody heard, passed on when someone turns up."""

    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.followyou")
        self.queue: list[dict[str, Any]] = []
        self._unsub = None
        self._pending = None
        self.holding: set[str] = set()  # being said by the briefing right now: not passed on meanwhile

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.queue = data.get("queue", [])
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._pending:
            self._pending()
            self._pending = None

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"queue": self.queue}, 5)

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_FOLLOW_YOU, True))

    # ----- keeping -----------------------------------------------------------------
    @callback
    def unheard(self, text: str, priority: str, source: str | None, held: str | None, *,
                announcement_id: str | None = None) -> None:
        """From the speech router: said where nobody was, or held back for quiet/hush."""
        if not self.enabled or not text or priority == PRIORITY_LOW:
            return
        src = (source or "").lower()
        if src.startswith(("followyou", "critical", "briefing", "welcome", "curious")):
            return
        if held and not src.startswith(_KEEP_SOURCES):
            return  # a passing remark held back at night isn't worth repeating in the morning
        hours = None
        if src == "appliance:finished" and (appliances := getattr(self._rt(), "appliances", None)) is not None:
            hours = appliances.news_hours(text)  # a boiled kettle is old news in a quarter of an hour
        self.keep(text, after_quiet=bool(held), source=source, hours=hours, announcement_id=announcement_id,
                  announcement_urgent=priority == "urgent" and bool(source and source.startswith("announce:")))

    @callback
    def keep(self, text: str, after_quiet: bool = False, source: str | None = None,
             not_before: datetime | None = None, hours: float | None = None, *,
             announcement_id: str | None = None, announcement_urgent: bool = False) -> None:
        now = dt_util.now()
        start = not_before or now
        if after_quiet:
            start = max(start, next_quiet_end(now, self.options.get(CONF_QUIET_END) or DEFAULT_QUIET_END))
        minutes = float(self.options.get(CONF_FOLLOW_MINUTES, DEFAULT_FOLLOW_MINUTES))
        expires = start + (timedelta(hours=hours) if hours else timedelta(minutes=minutes))
        # the same news again (a newer reading, a repeat) replaces the old one rather than being said twice
        self.queue = [q for q in self.queue if not (q.get("source") == source and same_news(q["text"], text))
                      and q["text"].lower() != text.lower()]
        quiet = after_quiet or (not_before is not None and not_before > now)
        self.queue.append({
            "id": uuid.uuid4().hex[:8], "text": text, "source": source, "quiet": quiet,
            "from": dt_util.as_utc(start).isoformat(), "expires": dt_util.as_utc(expires).isoformat(),
            "kept": dt_util.utcnow().isoformat(),
            **({"announcement_id": announcement_id} if announcement_id else {}),
            **({"announcement_urgent": True} if announcement_urgent else {}),
        })
        self.queue = self.queue[-MAX_QUEUE:]
        self._save()

    def _live(self) -> list[dict[str, Any]]:
        now = dt_util.utcnow().isoformat()
        before = len(self.queue)
        self.queue = [q for q in self.queue if q["expires"] > now]
        if len(self.queue) != before:
            self._save()
        return [q for q in self.queue if q["from"] <= now and q["id"] not in self.holding]

    def listing(self) -> list[dict[str, Any]]:
        return [{"text": q["text"], "kept": q["kept"], "expires": q["expires"]} for q in self.queue]

    def take_thoughts(self) -> list[str]:
        """Overnight thoughts due now, taken out of the queue (the briefing says them instead)."""
        live = [q for q in self._live() if q.get("source") == "thought"]
        if live:
            ids = {q["id"] for q in live}
            self.queue = [q for q in self.queue if q["id"] not in ids]
            self._save()
        return [q["text"] for q in live]

    def pending_thoughts(self) -> list[str]:
        return [q["text"] for q in self.pending_thought_items()]

    def pending_thought_items(self) -> list[dict[str, Any]]:
        return [q for q in self._live() if q.get("source") == "thought"]

    # ----- passing on ----------------------------------------------------------------
    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        if not self.queue or self._pending is not None:
            return
        new, old = event.data["new_state"], event.data["old_state"]
        if new is None or new.state != STATE_ON or (old is not None and old.state == STATE_ON):
            return
        rt = self._rt()
        if rt is None or not is_presence(self.hass, new):
            return
        area = area_of(self.hass, new.entity_id)
        speaker = next((s for s in rt.speech.speakers if area and area_of(self.hass, s) == area), None)
        if speaker is None:
            return

        @callback
        def _go(_now) -> None:
            self._pending = None
            self.hass.async_create_task(self.async_pass_on(speaker), eager_start=False)

        self._pending = async_call_later(self.hass, SETTLE_SECONDS, _go)

    async def async_pass_on(self, speaker: str) -> bool:
        rt = self._rt()
        if rt is None or rt.speech.quiet_now() or rt.speech.guest_mode:
            return False
        upkeep = getattr(rt, "upkeep", None)
        if upkeep is not None and upkeep.morning_coming(rt):
            return False  # the morning briefing is about to cover the night; what it doesn't is passed on after
        live = self._live()
        # what's already been said out loud since (the briefing, a remark) isn't passed on again
        from .speech import covered
        said = rt.speech.said_within(REPEAT_HOURS) if hasattr(rt.speech, "said_within") else []
        if said and (stale := {q["id"] for q in live if covered(q["text"], said)}):
            self.queue = [q for q in self.queue if q["id"] not in stale]
            self._save()
            live = [q for q in live if q["id"] not in stale]
        announcements = getattr(rt, "announcements", None)
        routing = {}
        if announcements is not None and any(str(q.get("source") or "").startswith("announce:") for q in live):
            def allowed(row, target):
                return (row.get("announcement_urgent") or announcements.deferred_allows(
                    row.get("source"), row.get("announcement_id"), target))

            live = [q for q in live if allowed(q, speaker)][:SAY_AT_ONCE]
            routing["speaker_allowed"] = lambda target: all(allowed(q, target) for q in live)
        else:
            live = live[:SAY_AT_ONCE]
        if not live:
            return False
        text = compose(live)
        try:
            result = await rt.speech.async_say(text, "normal", [speaker], source="followyou", **routing)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not pass on: %s", err)
            return False
        if result.spoken:
            done = {q["id"] for q in live}
            self.queue = [q for q in self.queue if q["id"] not in done]
            self._save()
        return result.spoken


class Loops:
    """Follow-ups: check back on something later and say how it went."""

    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.loops")
        self.items: dict[str, dict[str, Any]] = {}
        self._timers: dict[str, Callable] = {}
        self._unsub = None

    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.items = {i["id"]: i for i in data.get("items", [])}
        for item in list(self.items.values()):
            self._arm(item)
        self._unsub = self.hass.bus.async_listen(EVENT_WATCH_EXPIRED, self._watch_expired)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        for unsub in self._timers.values():
            unsub()
        self._timers.clear()

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"items": list(self.items.values())}, 2)

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_FOLLOW_UPS, True))

    def add(
        self, minutes: float, about: str, entity: str | None = None, state: str | None = None,
        above: float | None = None, below: float | None = None, if_done: str | None = None,
        if_not: str | None = None, speaker: str | None = None,
    ) -> dict[str, Any]:
        due = dt_util.utcnow() + timedelta(minutes=max(1.0, min(float(minutes), 24 * 60)))
        item = {
            "id": uuid.uuid4().hex[:8], "about": about.strip()[:160], "due": due.isoformat(),
            "entity": entity, "state": state, "above": above, "below": below,
            "if_done": (if_done or "").strip(), "if_not": (if_not or "").strip(), "speaker": speaker,
        }
        self.items[item["id"]] = item
        self._arm(item)
        self._save()
        return self.summary(item)

    def summary(self, item: dict[str, Any]) -> dict[str, Any]:
        due = dt_util.as_local(dt_util.parse_datetime(item["due"]))
        return {"id": item["id"], "about": item["about"], "at": f"{due:%H:%M}"}

    def listing(self) -> list[dict[str, Any]]:
        return [self.summary(i) for i in sorted(self.items.values(), key=lambda i: i["due"])]

    def cancel(self, id_or_words: str) -> dict[str, Any] | None:
        needle = id_or_words.lower()
        item = self.items.get(id_or_words) or next((i for i in self.items.values() if needle in i["about"].lower()), None)
        if item is None:
            return None
        self.items.pop(item["id"], None)
        if unsub := self._timers.pop(item["id"], None):
            unsub()
        self._save()
        return self.summary(item)

    def _arm(self, item: dict[str, Any]) -> None:
        when = dt_util.parse_datetime(item["due"]) or dt_util.utcnow()
        when = max(when, dt_util.utcnow() + timedelta(seconds=5))

        @callback
        def _due(_now) -> None:
            self._timers.pop(item["id"], None)
            self.hass.async_create_task(self.async_check(item["id"]), eager_start=False)

        self._timers[item["id"]] = async_track_point_in_utc_time(self.hass, _due, when)

    def outcome(self, item: dict[str, Any]) -> tuple[str, str]:
        """A spoken reminder, genuine reading, verified condition, or unverified check."""
        entity = item.get("entity")
        if not entity:
            return "reminder", item.get("if_done") or item["about"]
        st = self.hass.states.get(entity)
        unverified = "unverified", f"I couldn't verify {item['about']} from the device's reported state."
        if (st is None or st.state in ("unknown", "unavailable")
                or st.attributes.get("restored") or st.attributes.get("assumed_state")):
            return unverified
        wanted, above, below = item.get("state"), item.get("above"), item.get("below")
        unit = st.attributes.get("unit_of_measurement") or ""
        value = finite_float(st.state)
        if not st.state.strip() or (unit and value is None):
            return unverified
        now = f"{st.name} is {st.state}{(' ' + unit) if unit else ''}"
        if wanted is None and above is None and below is None:
            return "reported", f"{item['about']}: current reading — {now}."
        ok = wanted is None or st.state.lower() == str(wanted).lower()
        if above is not None or below is not None:
            lo, hi = finite_float(above), finite_float(below)
            if value is None or (above is not None and lo is None) or (below is not None and hi is None):
                return unverified
            ok = ok and (lo is None or value >= lo) and (hi is None or value <= hi)
        if ok:
            return "done", item.get("if_done") or f"{item['about']}: done — {now}."
        return "not_done", item.get("if_not") or f"{item['about']}: not yet — {now}."

    async def async_check(self, item_id: str) -> None:
        item = self.items.pop(item_id, None)
        self._save()
        rt = self._rt()
        if item is None or rt is None:
            return
        outcome, text = self.outcome(item)
        detail = {"done": "follow-up · done", "not_done": "follow-up · not done",
                  "unverified": "follow-up · not verified"}.get(outcome, "follow-up")
        rt.timeline.add("loop", text, detail)
        await self.async_tell(text, item.get("speaker"))

    async def async_tell(self, text: str, speaker: str | None = None) -> None:
        """Say it now if that's allowed, else keep it for when someone's about."""
        rt = self._rt()
        if rt is None:
            return
        targets = None
        if speaker and (found := rt.speech.find_speaker(speaker)):
            targets = [found]
        if rt.speech.quiet_now():
            rt.followyou.keep(text, after_quiet=True, source="followup")
            return
        try:
            result = await rt.speech.async_say(text, "normal", targets, source="followup")
        except Exception as err:  # noqa: BLE001 - a speaker gone missing: keep it for later
            _LOGGER.debug("Follow-up not said: %s", err)
            rt.followyou.keep(text, source="followup")
            return
        if not result.spoken and result.reason not in ("duplicate", "quiet_hours", "hushed"):
            rt.followyou.keep(text, source="followup")

    @callback
    def _watch_expired(self, event: Event) -> None:
        """A watch ran out with nothing seen: close the loop rather than go silent."""
        if not self.enabled:
            return
        what = (event.data.get("what") or "").strip().rstrip(".")
        if not what:
            return
        # the watch is often the request itself ("Watch the rabbit pen for an hour"): don't say "watching for Watch…"
        bare = re.sub(r"^(please\s+)?(watch|keep an eye on|keep an eye out for|keep watch on|look out for|check)\s+(for\s+)?",
                      "", what, flags=re.I)
        if bare != what:
            text = f"Nothing came of watching {bare}."
        else:
            text = f"No sign of {what} — I've stopped keeping an eye out." if len(what) < 60 else f"Nothing came of watching for {what}."
        rt = self._rt()
        if rt is not None:
            rt.timeline.add("loop", text, "watch ended")
        self.hass.async_create_task(self.async_tell(text), eager_start=False)
