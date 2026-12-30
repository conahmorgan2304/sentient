"""Timeline: one running log of what the house did and noticed.

Fed from Sentient's own events — what was said or held back and why, remarks it
decided against, doorbell visits, watches and reminders going off, motion lights,
and house health changes. Kept across restarts (about the last 2,000 entries, so a week or more) for
the sidebar page and for "what happened while I was out?".
"""

from __future__ import annotations

from collections import Counter, deque
from datetime import datetime, timedelta
from hashlib import sha256
import json
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .announcement_routing import HISTORY_DAYS as ANNOUNCEMENT_HISTORY_DAYS
from .const import (
    DOMAIN,
    EVENT_HEALTH_CHANGED,
    EVENT_HELD,
    EVENT_MODE_CHANGED,
    EVENT_NOTICED,
    EVENT_SPOKE,
    EVENT_VISITOR,
    EVENT_WATCH_FIRED,
)
from .motion_lights import EVENT_MOTION_LIGHT
from .presence import area_of
from .rule_outcomes import KEEP_ROWS as KEEP_RULE_OUTCOMES, retained as retained_rule_outcomes

STORAGE_VERSION = 1
KEEP = 2000
SAME_PASSING = timedelta(minutes=2)  # the door, the gate and the doorbell within this: one person coming or going
KEEP_LIGHTS = 400  # motion lights were over half of the old 400, and pushed the rest out after a day and a half
FULL_DETAIL = timedelta(days=3)  # after this an entry keeps what happened and why, not each speaker's receipts
BULKY = ("evidence_detail", "deliveries")
TOGETHER = 3  # devices of one integration dropping or coming back at once: one line, not one each
EVENT_TIMELINE = f"{DOMAIN}_timeline"
EVENT_TIMELINE_CHANGED = f"{DOMAIN}_timeline_changed"
KINDS = ["said", "held", "noticed", "visitor", "watch", "light", "health", "mode", "digest", "critical", "energy", "meter", "security", "mind", "loop", "drive", "drive_check", "appliance", "animal", "voice", "clip"]


HELD_REASONS = {
    "quiet_hours": "quiet hours", "hushed": "the house was hushed", "guest_mode": "guests were in",
    "said_recently": "said the same not long ago", "duplicate": "just said that", "thumbs_down": "a thumbs-down on these",
    "no_speaker": "no speaker to say it on", "busy": "already saying something", "hourly_limit": "enough said this hour",
    "empty": "nothing to say", "holiday": "holiday mode (sent to phones instead)",
    "room_quiet": "that room's own quiet time",
    "room_excluded": "the announcement's room exclusion left no eligible speaker",
    "language_unavailable": "the selected speech language could not be verified",
    "delivery_timeout": "the speaker didn't answer in time", "delivery_failed": "the speaker couldn't play it",
}


def held_reason(hass: HomeAssistant, reason: str) -> str:
    """Why something wasn't said, in words ("right after another announcement", "quiet hours")."""
    kind, _, what = reason.partition(":")
    if kind == "hushed_by":
        if what == "announcement":
            return "right after another announcement"
        st = hass.states.get(what) if what else None
        return f"right after {st.name if st else what or 'something else'}"
    if kind == "muted":
        return f"muted ({what})" if what else "muted"
    return HELD_REASONS.get(kind, kind.replace("_", " "))


class Timeline:
    """Newest-first list of {time, kind, text, detail}."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.timeline")
        self.items: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self.rule_outcomes: list[dict[str, Any]] = []
        self._visitors_log = None
        self._seen_visit: str | None = None
        self._problems: dict[str, str] | None = None
        self._groups: dict[str, str] = {}  # an offline device -> the integration it dropped with
        self._unsubs: list = []

    async def async_start(self) -> None:
        self._started = dt_util.utcnow()
        data = await self._store.async_load() or {}
        self.items.extend(data.get("items", [])[:KEEP])
        self.rule_outcomes = retained_rule_outcomes(data.get("rule_outcomes") or [])
        if self._prune_announcement_routes():
            self._save()
        self._problems = data.get("problems")
        self._groups = data.get("groups") or {}
        listen = self.hass.bus.async_listen
        self._unsubs += [
            listen(EVENT_SPOKE, self._spoke),
            listen(EVENT_HELD, self._held),
            listen(EVENT_NOTICED, self._noticed),
            listen(EVENT_VISITOR, self._visitor),
            listen(EVENT_WATCH_FIRED, self._watch),
            listen(EVENT_MOTION_LIGHT, self._light),
            listen(EVENT_HEALTH_CHANGED, self._health),
            listen(EVENT_MODE_CHANGED, self._mode),
        ]

    @callback
    def attach_visitors(self, log) -> None:
        self._visitors_log = log
        if log:
            self._seen_visit = log[0].get("time")

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    # ----- recording -----------------------------------------------------------------
    @callback
    def add(self, kind: str, text: str, detail: str | None = None, **extra: Any) -> dict | None:
        if not text:
            return
        item = {"time": dt_util.utcnow().isoformat(), "kind": kind, "text": text}
        if detail:
            item["detail"] = detail
        item.update({k: v for k, v in extra.items() if v is not None})
        self.items.appendleft(item)
        if kind == "light":
            self._drop_old_lights()
        self._save()
        self.hass.bus.async_fire(EVENT_TIMELINE, dict(item))
        return item

    @callback
    def changed(self, *, forgotten: bool = False) -> None:
        """Tell readers to reload corrected records, without delivering a new event."""
        self.hass.bus.async_fire(EVENT_TIMELINE_CHANGED, {"forgotten": forgotten})

    @callback
    def passing(self, text: str, detail: str, *, household: bool = False) -> None:
        """Someone coming or going, told once: the door, the gate and the doorbell all see the same person.
        26 Dec, live: 17 "not announced" lines in a day, some beside the line that already said who it was."""
        now = dt_util.utcnow()
        for item in list(self.items)[:30]:
            when = dt_util.parse_datetime(item.get("time") or "")
            if when is None or now - when > SAME_PASSING:
                break
            if item.get("passing"):
                if household and item["passing"] != "household":  # says more than "not announced"
                    item.update(text=text, detail=detail, passing="household")
                    self._save()
                    self.changed()
                return
        self.add("noticed", text, detail, passing="household" if household else "unsaid")

    @callback
    def mark(self, time: str | dict | None, **fields: Any) -> None:
        """Add details to an item already on the timeline (e.g. that it went to the phones)."""
        for item in self.items:
            if item is time or item.get("time") == time:
                item.update(fields)
                self._save()
                self.changed()
                return

    def _drop_old_lights(self) -> None:
        lights = [n for n, item in enumerate(self.items) if item.get("kind") == "light"]
        for n in reversed(lights[KEEP_LIGHTS:]):
            del self.items[n]

    def _prune_announcement_routes(self) -> bool:
        cutoff = (dt_util.utcnow() - timedelta(days=ANNOUNCEMENT_HISTORY_DAYS)).isoformat()
        removed = False
        slim = (dt_util.utcnow() - FULL_DETAIL).isoformat()
        for item in self.items:
            if item["time"] < slim and any(key in item for key in BULKY):
                for key in BULKY:
                    item.pop(key, None)
                removed = True
            if item["time"] < cutoff and "announcement_route" in item:
                item.pop("announcement_route")
                removed = True
        return removed

    @callback
    def add_rule_outcome(self, row: dict[str, Any]) -> None:
        # Part of the existing local store, without a Timeline event or ledger entry.
        self.rule_outcomes = retained_rule_outcomes([row, *self.rule_outcomes[:KEEP_RULE_OUTCOMES - 1]])
        self._save()

    @callback
    def remove_rule_outcomes(self, remove) -> int:
        keep = [row for row in self.rule_outcomes if not remove(row)]
        gone = len(self.rule_outcomes) - len(keep)
        if gone:
            self.rule_outcomes = keep
            self._save()
        return gone

    @callback
    def _save(self) -> None:
        def snapshot() -> dict:
            self._prune_announcement_routes()
            self.rule_outcomes = retained_rule_outcomes(self.rule_outcomes)
            return {"items": list(self.items), "problems": self._problems, "groups": self._groups,
                    **({"rule_outcomes": self.rule_outcomes} if self.rule_outcomes else {})}

        self._store.async_delay_save(snapshot, 10)

    @callback
    def _spoke(self, event: Event) -> None:
        d = event.data
        if d.get("reminder_repeat"):
            return  # the reminder already has a timeline entry and repeats are for the speakers
        from .request_evidence import speech_evidence

        rooms = []
        for sp in d.get("speakers") or []:
            area = area_of(self.hass, sp)
            area_entry = ar.async_get(self.hass).async_get_area(area) if area else None
            st = self.hass.states.get(sp)
            rooms.append(area_entry.name if area_entry else (st.name if st else sp))
        self.add("said", d.get("written") or d.get("message", ""), ", ".join(rooms) or ("asked on the phones" if d.get("phone") else None), priority=d.get("priority"), source=d.get("source"),
                 deliveries=d.get("deliveries"), why=d.get("why"), question=d.get("question"),
                 evidence_detail=speech_evidence(d) if d.get("deliveries") else None)

    @callback
    def _held(self, event: Event) -> None:
        d = event.data
        from .request_evidence import speech_evidence

        proof = speech_evidence(d) if d.get("deliveries") else None
        why = held_reason(self.hass, str(d.get("reason") or ""))
        # live 17 Nov: one rain warning, held for quiet hours and retried every 10 minutes, was logged 48 times
        # overnight (pushing older entries out of the timeline). The same thing held again for the same reason,
        # with nothing said in between, is one entry: how many times and the latest are kept on it.
        message, reason = d.get("message", ""), d.get("reason")
        since = dt_util.utcnow() - timedelta(hours=12)
        for item in self.items:
            if (dt_util.parse_datetime(item.get("time") or "") or since) < since:
                break
            if item.get("kind") == "said" and item.get("text") == message:
                break
            if item.get("kind") == "held" and item.get("text") == message and item.get("reason") == reason:
                item["times"] = int(item.get("times") or 1) + 1
                item["last"] = dt_util.utcnow().isoformat()
                item["detail"] = (f"held back: {why} · {item['times']} times, "
                                  f"last at {dt_util.as_local(dt_util.utcnow()):%H:%M}" if why else item.get("detail"))
                if proof:
                    item["evidence_detail"] = proof
                self._save()
                self.changed()
                return
        self.add("held", d.get("message", ""), f"held back: {why}" if why else None, reason=d.get("reason"), source=d.get("source"),
                 why=d.get("why"), evidence_detail=proof, **({"priority": d["priority"]} if d.get("priority") else {}))

    @callback
    def _noticed(self, event: Event) -> None:
        d = event.data
        if d.get("result") != "stayed quiet":
            return  # remarks it made show up as "said"; skips are routine
        self.add("noticed", "; ".join(d.get("changes") or []), "noticed, decided it wasn't worth saying", entities=d.get("entities"))

    @callback
    def _visitor(self, _event: Event) -> None:
        log = self._visitors_log
        if not log or log[0].get("time") == self._seen_visit:
            return
        visit = log[0]
        self._seen_visit = visit.get("time")
        if visit.get("household"):
            self.passing("Someone from the house came or went by the front door",
                         "not a visitor: the front door opened as the camera saw them", household=True)
            return
        who = f"{visit['name']} — " if visit.get("name") else ""
        self.add(
            "visitor", f"{who}{visit.get('description') or 'Someone at the door'}", visit.get("kind"),
            parcel=bool(visit.get("parcel_left")) or None, visit_time=visit.get("time"),
        )

    def relabel_household_visit(self, visit: dict) -> bool:
        """A visitor entry that turned out to be someone from the house: changed in place, not left as a visit."""
        if (item := self.visit_entry(visit)) is None:
            return False
        if visit.get("described_by"):
            text, detail = "Someone from the house was at the front door", "not a visitor: recognised on the camera"
        else:
            text = "Someone from the house came or went by the front door"
            detail = "not a visitor: the front door opened as the camera saw them"
        item.update(kind="noticed", text=text, detail=detail, passing="household")
        # Independent passing observations have no shared visit ID. Nearby
        # timestamps alone cannot establish that they concern this household
        # visit, so keep them as separate retained evidence.
        item.pop("phoned", None)
        self._save()
        self.changed()
        return True

    def visit_entry(self, visit: dict) -> dict | None:
        """The timeline's entry for a visit in the door log."""
        stamp = visit.get("time")
        when = dt_util.parse_datetime(stamp or "")
        if when is None or when.tzinfo is None:
            return None
        rows = [item for item in self.items if item.get("kind") == "visitor"]
        exact = [item for item in rows if item.get("visit_time") == stamp]
        if exact:
            return exact[0] if len(exact) == 1 else None
        # Legacy rows had no link to the original visit timestamp. Preserve a
        # unique nearby legacy match only when no other visitor competes; a
        # newer explicitly bound visitor must never take an old one's place.
        nearby = []
        for item in rows:
            t = dt_util.parse_datetime(item.get("time") or "")
            if t is not None and t.tzinfo is not None and abs(t - when) <= timedelta(minutes=2):
                nearby.append(item)
        if len(nearby) == 1 and "visit_time" not in nearby[0]:
            return nearby[0]
        return None

    def describe_visit(self, visit: dict) -> dict | None:
        """More is known about a visit now (Frigate's note, a parcel left): its entry says so."""
        if (item := self.visit_entry(visit)) is None:
            return None
        who = f"{visit['name']} — " if visit.get("name") else ""
        item.update(text=f"{who}{visit.get('description') or item['text']}", detail=visit.get("kind"))
        if visit.get("parcel_left"):
            item["parcel"] = True
        self._save()
        self.changed()
        return item

    @callback
    def _watch(self, event: Event) -> None:
        d = event.data
        self.add("watch", d.get("message") or d.get("what", ""), d.get("what"), reminder=True if d.get("kind") == "reminder" else None)

    @callback
    def _light(self, event: Event) -> None:
        d = event.data
        self.add("light", f"{d.get('name')}: {d.get('what')}", motion_proof=d.get("motion_proof"))

    @callback
    def _mode(self, event: Event) -> None:
        d = event.data
        if "media_speakers" in d:
            self.add("mode", "Echo speakers on" if d["media_speakers"] else "Echo speakers off")
        elif "chime" in d:
            self.add("mode", "Chime on" if d["chime"] else "Chime off")
        elif "guest_mode" in d:
            self.add("mode", "Guest mode on" if d["guest_mode"] else "Guest mode off")
        elif d.get("hush") and d.get("until"):
            until = dt_util.as_local(dt_util.parse_datetime(d["until"]))
            self.add("mode", f"Hushed until {until:%H:%M}")
        elif "hush" in d:
            self.add("mode", "Talking again")

    @callback
    def _health(self, event: Event) -> None:
        now: dict[str, str] = event.data.get("problems") or {}
        suppressed = set(event.data.get("suppressed") or [])
        if self._starting(event):
            # just after a restart sensors are still coming back; don't log anything as recovered
            now = {**{k: v for k, v in (self._problems or {}).items() if k not in suppressed}, **now}
        before, self._problems = self._problems, dict(now)
        groups: dict[str, str] = event.data.get("groups") or {}
        was, self._groups = self._groups, {**{k: v for k, v in self._groups.items() if k in now}, **groups}
        self._save()
        if before is None:
            return  # very first check: nothing to compare with
        # 21 Dec, live: one Alexa outage wrote 16 lines, and 16 more when it was over. Together is one line each way.
        dropped = Counter(groups[k] for k in now if k not in before and k in groups)
        for source, count in dropped.items():
            if count >= TOGETHER:
                self.add("health", f"{count} {source} devices dropped together — probably {source} or the network, not each device")
        back_again = Counter(was[k] for k in before if k not in now and k not in suppressed and k in was)
        for source, count in back_again.items():
            if count >= TOGETHER:
                self.add("health", f"{count} {source} devices are back to normal", recovered=True)
        for key, line in now.items():
            if key not in before and dropped[groups.get(key)] < TOGETHER:
                self.add("health", line)
        for key, line in before.items():
            if key not in now and key not in suppressed and back_again[was.get(key)] < TOGETHER:
                kind, name = key.split(":", 1)
                back = {
                    "offline": f"{name} is back to normal", "battery": f"{name}: battery fine again",
                    "ai": "The AI is answering again", "speaker": f"Speaking on {name} again",
                    "stuck": f"{name} is working again", "limit": None, "wear": None, "fight": None,
                    "frozen": f"{name.removesuffix(' frozen')}'s picture is moving again",
                }.get(kind, f"{name} is fine again")
                if back:
                    self.add("health", back, recovered=True)  # on the timeline; good news doesn't buzz a phone

    def _starting(self, _event: Event) -> bool:
        return dt_util.utcnow() - self._started < timedelta(minutes=12)

    # ----- reading -----------------------------------------------------------------------
    def since(self, hours: float = 24, kinds: list[str] | None = None, limit: int = 100) -> list[dict[str, Any]]:
        cutoff = (dt_util.utcnow() - timedelta(hours=hours)).isoformat()
        # Coalesced holds stay in their original storage position and keep their
        # first timestamp. A recent retry still belongs in a recent history query.
        recent = []
        for item in self.items:
            activity_time = (item.get("last") or item["time"]) if item["kind"] == "held" else item["time"]
            if activity_time >= cutoff and (not kinds or item["kind"] in kinds):
                recent.append((activity_time, item))
        recent.sort(key=lambda record: record[0], reverse=True)
        return [item for _, item in recent[:limit]]

    @staticmethod
    def replay_key(item: dict[str, Any]) -> str:
        """Identify the exact displayed record without adding another store or private data."""
        visible = {key: value for key, value in item.items() if key != "announcement_route"}
        return sha256(json.dumps(visible, sort_keys=True, default=str).encode()).hexdigest()

    def context_window(self, start: datetime, end: datetime, limit: int = 200, *, anchor_item=None,
                       anchor_time=None) -> dict[str, Any]:
        """Read retained records around a moment or incident, never infer unrecorded activity.

        A held remark can have a first and last occurrence; only those two timestamps
        are known, so don't put it in every intervening window.
        """
        before = start - timedelta(minutes=15)
        after = min(end + timedelta(minutes=15), dt_util.utcnow())
        rows = []
        anchor_stamp = anchor_time or (anchor_item or {}).get("time")
        for item in self.items:
            times = [(item.get("time"), "first" if item["kind"] == "held" and item.get("last") else None)]
            if item["kind"] == "held" and item.get("last") and item["last"] != item["time"]:
                times.append((item["last"], "last"))
            for stamp, occurrence in times:
                when = dt_util.parse_datetime(stamp or "")
                if when is None or when.tzinfo is None or not before <= when <= after:
                    continue
                rows.append((when, {
                    "time": stamp, "kind": item["kind"], "text": item["text"],
                    **({"detail": item["detail"]} if item.get("detail") else {}),
                    **({"occurrence": occurrence} if occurrence else {}),
                    **({"anchor": True} if item is anchor_item and stamp == anchor_stamp else {}),
                }))
        # Keep those nearest the selected moment/incident when the store contains
        # too many rows. The caller is told the number omitted, not a clean bill
        # of health for the window.
        count = len(rows)
        rows.sort(key=lambda row: (not row[1].get("anchor"), max(start - row[0], row[0] - end, timedelta(0))))
        rows = sorted(rows[:limit], key=lambda row: row[0])
        return {
            "from": before.isoformat(), "to": after.isoformat(),
            "anchor_start": start.isoformat(), "anchor_end": end.isoformat(),
            "items": [row for _, row in rows], "total": count,
        }
