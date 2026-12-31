"""What happened, one moment at a time: for "Why?" on the 3D house, and for the story of your day it plays back.

The records are all there already, in pieces: the timeline (what was said, held back or noticed, and why), the clips that
were watched, and Home Assistant's own history of the doors. This puts the pieces about one event together: what was seen,
what Sentient did about it, and the reason. Nothing is recorded for it, and nothing is made up: a moment with no reason
on record says so.

The story requests primary AI wording only when somebody asks. It keeps recorded delivery and camera evidence verbatim,
and drops other wording when it contradicts a basic check. The optional local comparison cannot serve a story.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .ai import async_generate
from .camsecurity import camera_for
from .const import CONF_AI_TASK_ENTITY, CONF_CAMSEC, CONF_CAMSEC_ENTRIES, CONF_CAMSEC_SENSORS
from .language import spoken_language, write_in
from .local_shapes import LocalShape
from .presence import area_of
from .request_evidence import privacy_stamp
from .sightlines import sightlines

_LOGGER = logging.getLogger(__name__)

LATE = timedelta(seconds=5)  # how far behind a camera can be
ARRIVED = timedelta(seconds=90)  # a door that opens this soon after the last camera saw somebody is where they went
NEAR = timedelta(seconds=150)  # pieces this close together, about the same door or camera, are one moment
LONGEST = timedelta(minutes=10)
MOST = 10  # moments in a story
AWAY = timedelta(minutes=30)  # out for less than this isn't an outing
BACK = timedelta(hours=18)  # an outing that ended longer ago than this is old news
DAY = timedelta(hours=24)
LINE = 260
_CLOCK = re.compile(r"\s*\((?:[01]\d|2[0-3]):[0-5]\d\)\.?$")
_FIGURE = re.compile(r"\d+")
# Absence of observations or phone readings does not establish an empty home.
# A conservative English pattern is deliberately not a semantic certificate.
_EMPTY_HOME = re.compile(
    r"\b(?:nobody|no one|no-one)\s+(?:(?:was|is)\s+)?(?:home|at home|in the house)\b"
    r"|\b(?:the )?(?:house|home)\s+(?:was|is|stood|remained)\s+empty\b"
    r"|\b(?:everyone|everybody)\s+(?:was|is|had gone)\s+out\b", re.I)


def story_wording_prompt(records, language):
    """Use the same instructions for real story moments and the local lab."""
    return (
        "Tell the household what happened, one numbered record at a time. For each record write "
        "one or two short spoken sentences, at most 30 words, warm and plain, in the past tense. "
        "Use first person only for recorded actions by the assistant. Never claim that you opened, closed or locked a door. "
        "Do not identify a person or infer presence or absence from missing evidence. Keep a held or quiet alert distinct "
        "from a spoken one. No invented details, times or numbers; do not repeat the time or greet or sum up. "
        "Example (not a fact): 'A side door opened. I kept quiet' must not become 'I opened the door and told everyone.' "
        f"Write in {language}.\n\n"
        + "\n".join(f"{i}. {line}" for i, line in enumerate(records, 1)))

# "I told the phones and opened the front door": the house taking the credit for a door somebody opened by hand
_CLAIMED = re.compile(
    r"\bI\b(?:(?!\b(?:some(?:one|body)|who|they|he|she|person|people|individuals?)\b)[^.!?])*?"
    r"\b(?:open(?:ed)?|clos(?:e|ed)|shut|(?:un)?lock(?:ed)?)\s+(?:up\s+)?(?:the|your|a|my|it|both)\b", re.I)
# how a camera alert's reason is logged (security_reasoning.py): "said: the alarm is set (the alarm is armed away; ...)"
_WEIGHED = re.compile(r"(?:said(?:: [^(]+)?|kept quiet: (?P<quiet>[^(]+?)) \((?P<notes>.+)\)", re.S)
_REPORTED = re.compile(r"Frigate reported ([^;]+)")
_OPENED = re.compile(r"^(.+?) opened at (?:[01]\d|2[0-3]):[0-5]\d")

type Span = tuple[datetime | None, datetime | None]  # a door that stood open: since when and until when. None: before or after what was read

# what a spoken or held line is worth in the story, by the part of Sentient it came from; the rest is talk, not news
_SAID = {"announce": 70, "camera security": 95, "night_watch": 95, "critical": 100, "visitors": 75, "parcel": 75, "warnings": 50,
         "animals": 55, "left_open": 45, "rain": 45, "watch": 60, "maintenance": 30, "air": 35, "notice": 35, "health": 40, "autooff": 30}
_CLIP = {"suspicious": 90, "visitor": 78, "delivery": 80, "animal": 45, "vehicle": 40, "passer-by": 38, "household": 30}
_ROWS = {"critical": ("alert", 100), "security": ("alert", 92), "visitor": ("visitor", 78), "watch": ("alert", 60), "animal": ("visitor", 50)}


@dataclass(slots=True)
class Moment:
    """One thing that happened, however many parts of Sentient noticed it."""

    at: datetime
    until: datetime
    links: set[str] = field(default_factory=set)
    kind: str = "house"
    score: int = 0
    saw: tuple[int, str] = (0, "")
    did: list[dict[str, Any]] = field(default_factory=list)
    why: str = ""
    camera: str | None = None
    event: str | None = None
    entities: list[str] = field(default_factory=list)
    stops: list[tuple[datetime, str]] = field(default_factory=list)  # the cameras that saw a possible route, with when
    walk: list[str] = field(default_factory=list)  # the same, and the doors that opened on the way: what the 3D house draws
    opened: list[str] = field(default_factory=list)
    words: str = ""  # an alert as it was worded, which "Heads up: ..." repeats
    rows: list[str] = field(default_factory=list)  # the times of its timeline entries
    coverage_gap: bool = False
    event_at: datetime | None = None

    @property
    def clock(self) -> datetime:
        return self.event_at or self.at

    def take(self, other: Moment) -> None:
        self.at, self.until = min(self.at, other.at), max(self.until, other.until)
        self.links |= other.links
        if other.score > self.score:
            self.kind, self.score = other.kind, other.score
        if other.saw[0] > self.saw[0]:
            self.saw = other.saw
        self.did += [row for row in other.did if row not in self.did]
        self.why = self.why or other.why
        self.coverage_gap |= other.coverage_gap
        if other.event or not self.camera:
            self.camera = other.camera or self.camera
        self.event = other.event or self.event
        self.event_at = other.event_at or self.event_at
        for name in ("entities", "stops", "opened", "rows"):
            mine = getattr(self, name)
            mine += [one for one in getattr(other, name) if one not in mine]

    def shown(self) -> dict[str, Any]:
        out = {"at": self.clock.isoformat(), "kind": self.kind, "saw": self.saw[1], "did": self.did, "why": self.why}
        for name in ("camera", "event", "entities", "walk", "opened"):
            if value := getattr(self, name):
                out[name] = value
        return out


_CHANNELS = ("recorded", "quiet", "held", "spoken")


def _hold_note(row: dict[str, Any]) -> str:
    return (row.get("note") or "").removeprefix("held back: ").split(" · ", 1)[0]


def _simple_story(m: Moment) -> tuple[str, str] | None:
    """One recorded observation and at most one speaker outcome, optionally also phoned."""
    if not m.saw[1] or m.stops or m.opened or len(m.rows) > 2:
        return None
    speech = [row for row in m.did if row["kind"] != "phoned"]
    if (len(speech) > 1 or (m.coverage_gap and m.did) or any(row.get("times", 1) > 1 for row in speech)
            or any(row.get("kind") not in {"said", "held", "quiet", "phoned"} for row in m.did)):
        return None
    channel = {"said": "spoken", "held": "held", "quiet": "quiet"}[speech[0]["kind"]] if speech else "recorded"
    if any(row["kind"] == "phoned" for row in m.did):
        channel += "_phone"
    line = Story.plain(m)
    return (channel, line) if len(line) <= LINE else None


def story_local_shape(moments: list[Moment]) -> LocalShape | None:
    """The local shadow classifies recorded delivery; it cannot rewrite the observations."""
    if not 1 <= len(moments) <= MOST:
        return None
    entries = {}
    for i, m in enumerate(moments, 1):
        if (entry := _simple_story(m)) is None:
            return None
        entries[f"moment_{i}"] = entry
    structure = {}
    facts = []
    for i, (key, m) in enumerate(zip(entries, moments, strict=True), 1):
        channel, _ = entries[key]
        speaker = channel.removesuffix("_phone")
        phone = channel.endswith("_phone")
        structure[key] = {"description": f"Speaker outcome for moment {i}; ignore phone delivery",
                          "required": True, "selector": {"select": {"options": list(_CHANNELS)}}}
        structure[f"phone_{i}"] = {"description": f"Was a phone notification recorded for moment {i}?",
                                  "required": True, "selector": {"boolean": {}}}
        status = dict(recorded="no speaker outcome recorded", quiet="kept quiet",
                      held="speaker alert held back", spoken="spoken on a speaker")[speaker]
        facts.append(f"{key} at {dt_util.as_local(m.clock):%H:%M}\n"
                     f"Speaker outcome: {status}.\nPhone notification recorded: {'YES' if phone else 'NO'}.\n"
                     f"Observation: {m.saw[1]}")

    def decode(value):
        if not isinstance(value, dict) or value.keys() != structure.keys():
            return None
        for i, (key, (channel, _)) in enumerate(entries.items(), 1):
            if (value[key] != channel.removesuffix("_phone")
                    or value[f"phone_{i}"] is not channel.endswith("_phone")):
                return None
        return {key: line for key, (_, line) in entries.items()}

    return LocalShape(
        "Classify the recorded speaker outcome for each moment: recorded if none, quiet if kept quiet, "
        "held if held back, spoken if spoken on a speaker. Phone delivery is independent: "
        "phone_N must be false for NO and true only for YES. Never infer delivery from the observation. "
        "A missing camera reading is not an empty home. Return only the requested fields.\n\n"
        + "\n".join(facts), structure, decode)


def _opened(spans: Iterable[Span]) -> list[datetime]:
    return [opened for opened, _ in spans if opened is not None]


def _sentence(text: str) -> str:
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?…" else text + "."


def _why_alerted(why: str) -> str:
    """A camera alert's reason in plain words, in place of the log's "said (Frigate reported person)"."""
    if (weighed := _WEIGHED.fullmatch(why)) is None:
        return why

    def seen(match: re.Match[str]) -> str:
        *rest, last = [f"{'an' if name[0] in 'aeiou' else 'a'} {name.replace('_', ' ')}" for name in match[1].split(", ")]
        return f"the camera reported {', '.join(rest)} and {last}" if rest else f"the camera reported {last}"

    notes = _REPORTED.sub(seen, weighed["notes"])
    quiet = _sentence(weighed["quiet"]) if weighed["quiet"] else ""
    return " ".join(filter(None, [quiet, *(_sentence(note) for note in notes.split("; "))]))


class Story:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], runtime: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = runtime
        self._told: dict[tuple, list[str]] = {}
        self._lock = asyncio.Lock()
        self._generation = 0

    @callback
    def forget(self) -> None:
        """The wording made for moments that have been deleted since goes with them."""
        self._generation += 1
        self._told.clear()

    # ----- what each record is about -----------------------------------------------------------------------------------
    def _announcements(self) -> list[dict[str, Any]]:
        items = getattr(getattr(self._rt(), "announcements", None), "items", None)
        return list(getattr(items, "items", {}).values())

    def ways(self) -> list[str]:
        """The contacts of the doors and gates people come and go by."""
        lines = sightlines(self.options)
        found = [way.sensor for way in lines.ways if way.sensor] if lines else []
        found += list(self.options.get(CONF_CAMSEC_ENTRIES) or [])
        found += [item["skip_entity"] for item in self._announcements() if item.get("skip_entity")]
        return [entity for entity in dict.fromkeys(found) if self.hass.states.get(entity) is not None]

    def _cameras_of(self, entities: Iterable[str]) -> set[str]:
        """The cameras that go with these sensors: their own, or the ones placed to look at that door."""
        found: set[str] = set()
        registry, lines = er.async_get(self.hass), sightlines(self.options)
        for entity in entities:
            if entity.startswith("camera."):
                found.add(entity)
                continue
            if (row := registry.async_get(entity)) and row.device_id:
                cameras = [other.entity_id for other in er.async_entries_for_device(registry, row.device_id) if other.domain == "camera"]
                if len(cameras) == 1:
                    found.add(cameras[0])
            if entity.startswith("binary_sensor.") and (camera := camera_for(self.hass, entity)):
                found.add(camera)
            if lines:
                found |= {camera for camera, view in lines.views.items() if entity in view.sensors}
        return found

    def _named(self, text: str, among: Iterable[str]) -> list[str]:
        low = text.casefold()
        return [entity for entity in among if (st := self.hass.states.get(entity)) is not None
                and re.search(rf"\b{re.escape(st.name.casefold())}\b", low)]

    def _announced(self, name: str) -> dict[str, Any] | None:
        return next((item for item in self._announcements() if str(item.get("name") or "").casefold() == name.casefold()), None)

    @staticmethod
    def _senses(item: dict[str, Any]) -> list[str]:
        return [entity for entity in [item.get("entity"), *(item.get("also_entities") or [])] if entity]

    def _why_announced(self, item: dict[str, Any]) -> str:
        """The rule an announcement follows, in place of "the 'Gate' announcement was due"."""
        names = [st.name for entity in self._senses(item) if (st := self.hass.states.get(entity)) is not None]
        if not names:
            return ""
        why = f"{' or '.join(dict.fromkeys(names))} set off the '{item['name']}' announcement"
        skip = self.hass.states.get(item.get("skip_entity") or "")
        if skip is not None:
            why += f", and {skip.name} hadn't just opened, which would have meant somebody from the house"
        return why

    # ----- reading the timeline ----------------------------------------------------------------------------------------
    def _read(self, row: dict[str, Any]) -> Moment | None:
        when = dt_util.parse_datetime(str(row.get("time") or ""))
        if when is None:
            return None
        kind, text, detail = row.get("kind"), str(row.get("text") or ""), str(row.get("detail") or "")
        m = Moment(when, when, rows=[row["time"]])
        entities = [entity for entity in [*(row.get("entities") or []), row.get("entity_id"), row.get("entity")] if isinstance(entity, str)]
        camera = row.get("camera")
        if isinstance(camera, str) and camera:
            m.camera = camera if camera.startswith("camera.") else f"camera.{camera}"
            m.links.add(m.camera)
        m.why = _why_alerted(str(row.get("why") or ""))
        if kind in ("said", "held"):
            # Phone-only questions share the Timeline's legacy "said" kind.
            phone_only = kind == "said" and detail == "asked on the phones"
            source = str(row.get("source") or "")
            part, _, name = source.partition(":")
            m.score = _SAID.get(part, 0) - (10 if kind == "held" else 0)
            m.kind = "alert" if m.score >= 90 else "said"
            if part == "announce" and (item := self._announced(name)) is not None:
                entities += self._senses(item) + ([item["skip_entity"]] if item.get("skip_entity") else [])
                m.why = self._why_announced(item) or m.why
            elif part in ("rain", "left_open", "night_watch"):
                entities += self._named(text, self.ways())
            elif part == "visitors":
                entities += self._visitor_links()
            did = {"kind": "phoned" if phone_only else kind, "text": text}
            if detail and not phone_only:
                did["where" if kind == "said" else "note"] = detail
            if kind == "said" and not phone_only and row.get("evidence_detail"):
                did["receipt"] = row["evidence_detail"]
            if kind == "held" and row.get("times"):
                did.update(times=row["times"], last=row.get("last"))
            m.did.append(did)
            if row.get("phoned") and not phone_only:
                m.did.append({"kind": "phoned"})
            m.saw = (5, "")
        elif kind == "clip":
            self._read_clip(row, m, text)
        elif kind in _ROWS:
            m.event = str(row["event"]) if row.get("event") else None
            if kind == "visitor":
                entities += self._visitor_links()
                m.camera = m.camera or getattr(getattr(self._rt(), "visitors", None), "camera", None)
            m.kind, m.score = _ROWS[kind]
            if kind == "critical" and text.endswith("has cleared"):
                m.score = 40
            m.saw = (60 if kind == "visitor" else 40, _sentence(_CLOCK.sub("", str(row.get("analysis") or "")) or _CLOCK.sub("", text)))
            m.words = _CLOCK.sub("", text).rstrip(".").casefold()
            if kind in ("critical", "security"):
                entities += self._named(text, self.ways())
            if row.get("analysis"):
                m.saw = (70, _sentence(row["analysis"]))
            if row.get("phoned"):
                m.did.append({"kind": "phoned"})
        elif kind == "noticed" and text.endswith(": not announced"):
            if (item := self._announced(text.removesuffix(": not announced"))) is not None:
                entities += self._senses(item) + ([item["skip_entity"]] if item.get("skip_entity") else [])
            m.kind, m.score = "coming", 25
            m.did.append({"kind": "quiet", "note": detail})
            m.why = m.why or detail
        elif kind == "noticed" and (row.get("passing") == "household" or text.startswith("Someone from the house")):
            entities += self._visitor_links()
            m.kind, m.score, m.saw, m.why = "coming", 28, (20, _sentence(text)), detail
        elif kind == "noticed" and text.startswith("Possible route: "):
            m.kind, m.score = ("coming", 30) if row.get("outward") else ("visitor", 45)  # from inside and out by the gate: no visitor
            m.saw = (15, _sentence(text))
            seen = [(dt_util.parse_datetime(str(stop.get("time") or "")) or when, stop["camera"])
                    for stop in row.get("stops") or [] if isinstance(stop, dict) and stop.get("camera")]
            m.stops = seen
            m.links |= {camera for _, camera in seen}
            m.at = m.until = seen[0][0] if seen else when
            m.why = detail
        elif kind == "noticed" and (named := _OPENED.match(text)):
            entities += self._named(named[1], self.ways())
            m.kind, m.score, m.saw, m.why = "open", 58, (30, _sentence(text)), detail
            m.did.append({"kind": "quiet", "note": detail})
        elif kind == "noticed":
            m.kind, m.score, m.saw = "house", 40 if detail == "unexplained change" else 0, (25, _sentence(text))
            m.why = "" if detail == "unexplained change" else detail
            if detail and detail != "unexplained change":
                m.did.append({"kind": "quiet", "note": detail})
        elif kind == "health" and not row.get("recovered"):
            m.coverage_gap = True
            m.kind, m.score, m.saw = "house", 34, (25, _sentence(text))
        else:
            return None
        m.entities = list(dict.fromkeys(entities))
        cameras = self._cameras_of(m.entities)
        m.links |= set(m.entities) | cameras
        if m.camera is None and len(cameras) == 1:
            m.camera = next(iter(cameras))
        return m

    def _visitor_links(self) -> list[str]:
        visitors = getattr(self._rt(), "visitors", None)
        return sorted({*(getattr(visitors, "triggers", None) or ()), *(getattr(visitors, "doorstep", None) or ()),
                       *filter(None, [getattr(visitors, "camera", None)])}) if visitors else []

    def _read_clip(self, row: dict[str, Any], m: Moment, text: str) -> None:
        m.event = str(row["event"]) if row.get("event") else None
        kept = next((item for item in getattr(getattr(self._rt(), "clipwatch", None), "items", None) or [] if m.event and item.get("event") == m.event), None)
        try:  # Frigate's own id starts with when it began; the entry was written once the clip had been watched
            began = dt_util.utc_from_timestamp(float(str(m.event or "").split("-", 1)[0]))
        except (ValueError, OverflowError, OSError):
            began = dt_util.parse_datetime(str((kept or {}).get("time") or ""))
        if began is not None and timedelta() <= m.at - began < timedelta(minutes=30):
            m.at = m.until = began
            m.event_at = began
        what = (kept or {}).get("kind") or "visitor"
        m.kind = "alert" if what == "suspicious" else "coming" if what == "household" else "visitor"
        m.score = _CLIP.get(what, 60)
        m.saw = (80, _sentence((kept or {}).get("summary") or text.split(" — ", 1)[-1]))

    def _private(self, entity: str) -> bool:
        from .room_heating_history import _private_area

        area = area_of(self.hass, entity)
        return bool(area and _private_area(self._rt(), area))

    @callback
    def moments(self, start: datetime, end: datetime, can_read: Callable[[str], bool], *,
                allow_opaque: bool = True) -> list[Moment]:
        """Everything on record between the two, joined up, oldest first."""
        now = dt_util.utcnow()
        rows = self._rt().timeline.since((now - start).total_seconds() / 3600 + 0.6, None, 2000)
        read = [m for row in reversed(rows) if (m := self._read(row)) is not None and start <= m.at <= end]
        alerts = [m for m in read if m.words]
        for m in read:
            if m.score < 85 or not m.did or m.entities or m.camera or m.words:
                continue
            words = next((row["text"] for row in m.did if row.get("text")), "").casefold()
            words = words.removeprefix("heads up: ").strip().rstrip(".!?")
            matches = [alert for alert in alerts if abs(m.at - alert.at) <= NEAR
                       and alert.words.rstrip(".!?") == words]
            if len(matches) == 1:
                alert = matches[0]
                m.entities = list(alert.entities)
                m.camera = alert.camera
                m.links |= alert.links or {alert.rows[0]}
                alert.links |= m.links
        # Filter both the source and an associated message. A denied camera
        # must not leave behind the same alert as an apparently unscoped quote.
        readable = []
        for m in read:
            scope = {*m.entities, *(camera for _, camera in m.stops), *filter(None, [m.camera])}
            if ((scope or allow_opaque) and all(can_read(entity) and not self._private(entity) for entity in scope)):
                readable.append(m)
        joined: list[Moment] = []
        for m in sorted(readable, key=lambda one: one.at):
            home = next((one for one in reversed(joined) if m.at - one.until <= NEAR and m.at - one.at <= LONGEST
                         and not (m.event and one.event and m.event != one.event) and one.links & m.links), None)
            if home is not None:
                home.take(m)
            else:
                joined.append(m)
        for m in joined:
            self._route(m, {})
        return joined

    def _route(self, m: Moment, openings: dict[str, list[Span]]) -> None:
        """The way they may have come: the cameras in the order they saw somebody, a gate where it opened, and the door they left by
        or went in at. A door counts only when it opens onto the ground the first or the last camera looks at and is nearer to it than
        to the others. It opened as they set off or after the last camera saw them, or it already stood open, or was shut as they left;
        that says which way they went only when two cameras saw them and the last one is where they were seen last."""
        stops: list[tuple[datetime, str]] = []
        for when, camera in sorted(m.stops):  # two zones of one camera are one place
            if all(camera != seen for _, seen in stops):
                stops.append((when, camera))
        lines = sightlines(self.options)
        if stops and lines is not None:
            first, last, ends, through = stops[0], stops[-1], {}, []
            settled = len(stops) > 1 and all(when <= last[0] + LATE for when, camera in m.stops if camera != last[1])  # the way they went is known, and they didn't turn back
            for entity, spans in openings.items():
                gates, closest = [], lines.nearest(entity, [camera for _, camera in stops])
                for when in _opened(spans):
                    before = max((stop for stop in stops if stop[0] <= when), default=first)
                    after = min((stop for stop in stops if stop[0] > when), default=last)
                    kind = lines.doorway(entity, before[1]) or lines.doorway(entity, after[1])
                    if kind == "gate" and first[0] - LATE <= when <= last[0] + LATE:
                        gates.append((when, entity))
                    elif kind == "door" and last[0] - LATE < when <= last[0] + ARRIVED and closest == last[1] and lines.doorway(entity, last[1]):
                        ends["in"] = min(ends.get("in", (when, entity)), (when, entity))
                    elif kind == "door" and first[0] - ARRIVED <= when < first[0] + LATE and closest == first[1] and lines.doorway(entity, first[1]):
                        ends["out"] = max(ends.get("out", (when, entity)), (when, entity))
                through += gates[:1]
                if settled and closest in (first[1], last[1]) and lines.doorway(entity, closest) == "door":
                    end, (when, _) = ("out", first) if closest == first[1] else ("in", last)
                    since = when - ARRIVED if end == "out" else when  # leaving, they may have shut it behind them before a camera saw them
                    if any((opened is None or opened <= when) and (shut is None or since < shut) for opened, shut in spans):
                        ends.setdefault(end, (when, entity))
            stops = sorted([*stops, *through])
            stops = [*filter(None, [ends.get("out")]), *stops, *filter(None, [ends.get("in")])]
        m.walk = [name for _, name in stops]

    # ----- why ---------------------------------------------------------------------------------------------------------
    def uses(self, entity: str) -> list[str]:
        """The parts of Sentient that listen to this sensor or camera."""
        rt, found = self._rt(), []
        for item in self._announcements():
            if entity in self._senses(item):
                found.append(f"the '{item['name']}' announcement" + ("" if item.get("enabled", True) else ", which is switched off"))
            elif entity == item.get("skip_entity"):
                found.append(f"keeping '{item['name']}' quiet when somebody from the house comes or goes")
        if self.options.get(CONF_CAMSEC) and entity in [*(self.options.get(CONF_CAMSEC_SENSORS) or []), *(self.options.get(CONF_CAMSEC_ENTRIES) or [])]:
            found.append("camera security")
        if entity in self._visitor_links():
            found.append("the visitor log")
        night = getattr(rt, "night_watch", None)
        if night is not None and night.enabled and entity in night.entities:
            found.append("the night watch")
        clips = getattr(rt, "clipwatch", None)
        if entity.startswith("camera.") and clips is not None and clips.enabled and entity.removeprefix("camera.") in {c.removeprefix("camera.") for c in clips.cameras()}:
            found.append("clip watching")
        return list(dict.fromkeys(found))

    async def why(self, can_read: Callable[[str], bool], *, entity: str | None = None, at: datetime | None = None,
                  said: str | None = None) -> dict[str, Any]:
        """What was seen, what was done about it and why: for one line that was said, or for one sensor or camera."""
        now = dt_util.utcnow()
        at = at or (dt_util.parse_datetime(said) if said else None) or now
        found: Moment | None = None
        near = self.moments(at - timedelta(minutes=40), min(now, at + timedelta(minutes=20)), can_read)
        if said:
            found = next((m for m in near if said in m.rows), None)
        elif entity:
            mine = {entity} | self._cameras_of([entity])
            about = [m for m in near if m.links & mine]
            found = min(about, key=lambda m: (entity not in m.links, abs(m.clock - at)), default=None)
        if found is not None and found.stops:
            self._route(found, await self._openings(found.at - NEAR, min(now, found.until + LONGEST), can_read))
        out: dict[str, Any] = found.shown() if found is not None else {}
        if entity and (state := self.hass.states.get(entity)) is not None:
            out["name"] = state.name
            out["uses"] = self.uses(entity)
            if state.domain not in ("camera", "binary_sensor", "event", "sensor"):
                from .explain import async_explain

                told = await async_explain(self.hass, self._rt(), entity)
                out |= {"by": told.get("by"), "changed": told.get("changed")}
        return out

    # ----- the story ---------------------------------------------------------------------------------------------------
    async def _outings(self, can_read: Callable[[str], bool], now: datetime) -> list[tuple[datetime, datetime, str]]:
        """The last time each person was out for a while and came back: (left, back, name)."""
        from .household_facts import _rows

        found = []
        for person in self.hass.states.async_all("person"):
            if person.state != "home" or not can_read(person.entity_id):
                continue
            left = None
            for row in await _rows(self.hass, person.entity_id, now - BACK - DAY, now) or []:
                if row.state in ("unknown", "unavailable"):
                    continue  # Home Assistant starting, or a phone that lost its signal: they didn't move
                if row.state != "home":
                    left = left or row.last_updated
                elif left is not None:
                    if row.last_updated - left >= AWAY:
                        found.append((left, row.last_updated, person.name))
                    left = None
        latest: dict[str, tuple[datetime, datetime, str]] = {row[2]: row for row in sorted(found, key=lambda row: row[1])}
        return sorted((row for row in latest.values() if now - row[1] < BACK), key=lambda row: row[1], reverse=True)

    async def periods(self, can_read: Callable[[str], bool]) -> list[dict[str, Any]]:
        """What can be played back: the last time somebody was out, today, last night and yesterday."""
        now = dt_util.utcnow()
        midnight = dt_util.start_of_local_day()
        rows = [{"id": f"out{i}", "kind": "out", "name": name, "start": max(left, back - DAY), "end": back}
                for i, (left, back, name) in enumerate((await self._outings(can_read, now))[:3])]
        rows.append({"id": "today", "kind": "today", "start": midnight, "end": now})
        dawn = midnight + timedelta(hours=7)
        if now > dawn:
            rows.append({"id": "night", "kind": "night", "start": midnight - timedelta(hours=1), "end": dawn})
        rows.append({"id": "yesterday", "kind": "yesterday", "start": dt_util.start_of_local_day(dt_util.now() - DAY), "end": midnight})
        return rows

    async def _openings(self, start: datetime, end: datetime, can_read: Callable[[str], bool]) -> dict[str, list[Span]]:
        """When each door and gate stood open between the two."""
        from .household_facts import record

        ways = [state for entity in self.ways()[:12] if can_read(entity) and not self._private(entity)
                and (state := self.hass.states.get(entity)) is not None and state.domain in ("binary_sensor", "lock", "cover")]
        kept = await asyncio.gather(*(record(self.hass, state, start, end) for state in ways))
        out: dict[str, list[Span]] = {}
        for state, found in zip(ways, kept, strict=True):
            if found is None:
                continue
            spans: list[Span] = []
            since, stood = None, not found.changes[0][1] if found.changes else found.seconds > 0
            for when, opened in found.changes:
                if stood and not opened:
                    spans.append((since, when))
                elif stood:  # it shut while it couldn't be seen, so only that it opened is known
                    spans.append((since, since))
                since, stood = when, opened
            if stood:
                spans.append((since, None))
            if spans:
                out[state.entity_id] = spans
        return out

    async def story(self, can_read: Callable[[str], bool], period: str | None = None, words: bool = False, *,
                    access: Callable[[], bool] = lambda: True,
                    allow_opaque: Callable[[], bool] = lambda: True) -> dict[str, Any] | None:
        rt = self._rt()
        generation, stamp, options, opaque = self._generation, privacy_stamp(rt), rt.options, allow_opaque()
        scope: dict[str, bool] = {}

        def permitted(entity: str) -> bool:
            return can_read(entity) and not self._private(entity)

        def readable(entity: str) -> bool:
            if entity not in scope:
                scope[entity] = permitted(entity)
            return scope[entity]

        def current() -> bool:
            return (self._rt() is rt and rt.options is options and generation == self._generation
                    and stamp == privacy_stamp(rt) and not rt.speech.guest_mode and access()
                    and opaque == allow_opaque() and all(permitted(e) == allowed for e, allowed in scope.items()))

        periods = await self.periods(readable)
        if not current():
            return None
        chosen = next((row for row in periods if row["id"] == period), periods[0])
        start, end = chosen["start"], chosen["end"]
        found = self.moments(start, end, readable, allow_opaque=opaque)
        openings = await self._openings(start, end, readable)
        if not current():
            return None
        counts = {"visitors": sum(1 for m in found if m.kind == "visitor" and m.score >= 70),
                  "spoken": sum(1 for m in found for row in m.did if row["kind"] == "said"),
                  "quiet": sum(1 for m in found for row in m.did if row["kind"] in ("held", "quiet")),
                  "openings": sum(len(_opened(spans)) for spans in openings.values())}
        for m in found:
            if m.stops:
                self._route(m, openings)
        for entity, spans in openings.items():
            if (state := self.hass.states.get(entity)) is None:
                continue
            name, alone = state.name, []
            for when in _opened(spans):
                home = next((m for m in found if entity in m.links and m.at - NEAR <= when <= m.until + NEAR), None)
                if home is None:
                    alone.append(when)
                elif name not in home.opened:
                    home.opened.append(name)
            if alone:
                from .household_facts import times as often

                said = f"{name} opened {often(len(alone))}" + (f", the last time at {dt_util.as_local(alone[-1]):%H:%M}" if len(alone) > 1 else "")
                found.append(Moment(alone[-1], alone[-1], {entity}, "open", 22, (30, _sentence(said)), entities=[entity]))
        ranked = sorted((m for m in found if m.score >= 20), key=lambda m: (-m.score, m.at))
        shown = sorted(self._spread(ranked)[:MOST], key=lambda m: m.clock)
        lines = await self._words(chosen, shown, current) if words and shown else None
        if not current():
            return None
        return {
            "periods": [{**row, "start": row["start"].isoformat(), "end": row["end"].isoformat()} for row in periods],
            "period": chosen["id"], "counts": counts, "more": max(0, len(ranked) - len(shown)), "worded": lines is not None,
            "moments": [{**m.shown(), "say": lines[i] if lines else self.plain(m)} for i, m in enumerate(shown)],
        }

    @staticmethod
    def _spread(ranked: list[Moment]) -> list[Moment]:
        """The same small thing over and over (a door the household uses all day) is told once, not ten times."""
        kept, seen = [], {}
        for m in ranked:
            key = (m.kind, m.camera or ",".join(sorted(m.entities)))
            seen[key] = seen.get(key, 0) + 1
            if m.score >= 60 or seen[key] <= 1:
                kept.append(m)
        return kept

    @staticmethod
    def plain(m: Moment) -> str:
        """The moment in the words that were recorded."""
        parts = [m.saw[1]] if m.saw[1] else []
        if not parts and m.opened and not any(row["kind"] in ("said", "held") for row in m.did):
            parts.append(_sentence(" and ".join(m.opened) + " opened"))
        # Keep channels explicit even when multiple outcomes share a moment.
        for row in m.did:
            kind, text = row["kind"], row.get("text")
            if kind == "said":
                parts.append(f"I said: “{text}”")
                if receipt := row.get("receipt"):
                    parts.append(receipt)
            elif kind == "held":
                # The holiday gate describes the intended route. Only an
                # actual phone marker records that the notification was sent.
                why = _hold_note(row).removesuffix(" (sent to phones instead)")
                parts.append(f"I held the speaker alert{', ' + why if why else ''}: “{text}”")
            elif kind == "quiet":
                note = row.get("note") or ""
                parts.append(_sentence(f"I kept quiet: {note[0].lower()}{note[1:]}") if note else "I kept quiet.")
            elif kind == "phoned":
                parts.append(f"I asked on the phones: “{text}”" if text else "I sent a phone notification.")
        if not parts and m.why:
            parts.append(_sentence(m.why))
        line = " ".join(parts)
        if len(line) <= 600:
            return line
        # Keep brief delivery evidence audible even when a quoted alert is long.
        status = {"said": "I made a speaker announcement.", "held": "I held a speaker alert.",
                  "quiet": "I kept quiet.", "phoned": "I sent a phone notification."}
        summary = " ".join(dict.fromkeys(status[row["kind"]] for row in m.did if row.get("kind") in status))
        if not summary:
            return line[:599].rstrip() + "…"
        room = 598 - len(summary)
        return f"{line[:room].rstrip()}… {summary}"

    def _record(self, m: Moment) -> str:
        """The moment as the AI is given it. A door that opened says so in a sentence of its own, so it can't be read as something
        the house did, and only once: "I kept quiet: front door had just opened" has said it already."""
        told = self.plain(m)
        parts = [f"{dt_util.as_local(m.clock):%H:%M}", told]
        if doors := [name for name in m.opened if not re.search(rf"\b{re.escape(name)}\b[^.!?“]*\bopened\b", told, re.I)]:
            parts.append(f"{' and '.join(doors)} opened around then; it isn't recorded who opened {'it' if len(doors) == 1 else 'them'}, and it wasn't you")
        return " | ".join(parts)

    async def _words(self, period: dict[str, Any], shown: list[Moment], current: Callable[[], bool]) -> list[str] | None:
        """The same moments told as a story, one line each. None when the AI can't: the recorded words are used."""
        language = write_in(self.hass, self.options, spoken=True)
        english = spoken_language(self.hass, self.options) is None
        simple = [_simple_story(m) if english else None for m in shown]
        rt = self._rt()
        if all(simple):
            from .background_fixtures import configured_candidate

            # Complete lines already use the recorded words. Only an existing
            # local paired trial needs a primary reference for this batch.
            from .background_trial import resources_ready

            candidate = configured_candidate(rt.ai)
            if (candidate is None or self.hass.states.get(candidate) is None
                    or self.hass.states.get(candidate).state == "unavailable" or rt.ai.capped
                    or rt.ai._voice_active() or not resources_ready(self.hass, rt)):
                return None
        plain = [self._record(m) for m in shown]
        key = (period["id"], language, *((m.clock, m.event, source) for m, source in zip(shown, plain, strict=True)))
        async with self._lock:
            if not current():
                return None
            if key in self._told:
                return self._told[key]
            if not rt.watches.spend("story"):
                return None
            data: dict[str, Any] = {
                "task_name": "Sentient: the story of the day",
                "instructions": story_wording_prompt(plain, language),
                "structure": {f"moment_{i}": {"description": f"Moment {i}, told in one or two sentences", "required": True, "selector": {"text": {}}}
                              for i in range(1, len(plain) + 1)},
            }
            if ai := self.options.get(CONF_AI_TASK_ENTITY):
                data["entity_id"] = ai
            from .background_trial import evidence_check

            def verifies(value):
                # Only exact source-bound lines earn positive paired evidence.
                certain = True
                for i, (source, entry) in enumerate(zip(plain, simple, strict=True), 1):
                    line = value.get(f"moment_{i}")
                    if not self._passes_line(line, source):
                        return False
                    certain &= entry is not None and " ".join(line.split()) == entry[1]
                return True if certain else None

            try:
                with evidence_check("the story of the day", verifies, current=current,
                                    local_shape=(lambda *_: story_local_shape(shown)) if all(simple) else None):
                    answer = (await async_generate(self.hass, data) or {}).get("data")
            except Exception as err:  # noqa: BLE001 - the recorded words will do
                _LOGGER.debug("The story's wording failed: %s", err)
                return None
            if not current() or not isinstance(answer, dict):
                return None
            lines = []
            for i, (source, m, entry) in enumerate(zip(plain, shown, simple, strict=True), 1):
                if entry is not None:
                    # Protect the exact observation and delivery even if free
                    # prose confused the two. The local trial never serves it.
                    line = entry[1]
                elif english and (m.did or m.event or m.coverage_gap):
                    line = self.plain(m)
                else:
                    line = self._checked(answer.get(f"moment_{i}"), source, m)
                lines.append(line)
            self._told[key] = lines
            while len(self._told) > 6:
                self._told.pop(next(iter(self._told)))
            return lines

    @staticmethod
    def _passes_line(line: Any, source: str) -> bool:
        line = " ".join(line.split()) if isinstance(line, str) else ""
        # Use the same whole-clock guard as daily digests, rather than
        # accepting a time assembled from unrelated individual digits.
        from .upkeep import digest_evidence_check

        return bool(line and len(line) <= LINE and digest_evidence_check([source])(line))

    def _checked(self, line: Any, source: str, m: Moment) -> str:
        if not self._passes_line(line, source):
            return self.plain(m)
        return _sentence(" ".join(line.split()))

    # ----- its voice ---------------------------------------------------------------------------------------------------
    def quiet(self) -> bool:
        """The house is asleep or was told to hush: the story starts with its sound off."""
        return bool(self._rt().speech.quiet_now())

    async def voice(self, text: str) -> str | None:
        """Where the page can play this from, in the voice the house's assistant uses. None: no voice is set up."""
        from homeassistant.components import media_source
        from homeassistant.components.assist_pipeline import async_get_pipeline

        from .speech import tts_media_id

        try:
            pipeline = async_get_pipeline(self.hass)
            if not pipeline.tts_engine:
                return None
            options = {"voice": pipeline.tts_voice} if pipeline.tts_voice else None
            media = tts_media_id(self.hass, text, pipeline.tts_engine, pipeline.tts_language, options)
            return (await media_source.async_resolve_media(self.hass, media, None)).url
        except Exception as err:  # noqa: BLE001 - the words are on the screen either way
            _LOGGER.debug("No voice for the story: %s", err)
            return None
