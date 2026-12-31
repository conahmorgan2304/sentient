"""Shows what Sentient is saying on the nearest screen: the clips of who came, the temperatures behind "why was it cold?".

Every open Home Assistant page tells Sentient which device it's on (sentient-show.js). When an answer has something to
see, the screen nearest to whoever asked gets it, and goes through it as the words are said:

* **Visits** ("who came to the door today?"): each visit's clip, in the order they're told. A camera with no written
  notes still shows when it saw somebody, from its own record.
* **Why it was cold or warm**: the room's temperature, with the open windows and the heating under it. Worked out from
  Home Assistant's own history, and said here too, so that the words and the picture can't disagree.
* **How long, how warm, more than yesterday**: a chart beside the answers from household_facts.py.
* **The AI's own lookups** in the history, the visitor log and the clips: the same pictures, with no extra AI call.

Which screen: the one spoken to, else one in the same room, else one on the same floor, else the only one there is. A
phone or computer only gets a show when its own user asks to be shown. No screen: the answer is as it always was.
Nothing is shown to guests, in private rooms, or on a screen whose user may not see what it was made from. A door alert
closes whatever is showing. Nothing is stored. There's a switch in Settings (Tablet screen, on by default).
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import re
from time import monotonic
from typing import Any

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util

from . import household_facts as facts, room_heating_history as heating
from .const import CONF_HEATING_ENTITIES, CONF_OUTDOOR_AREAS, DOMAIN
from .door_history import history_origin
from .frigate_source import camera_source, origin as source_origin
from .numeric import finite_float
from .offline_cases import entry_ids
from .presence import area_of
from .request_evidence import privacy_stamp
from .temperature import CELSIUS, display_unit, from_celsius, to_celsius
from .visitors import DELIVERY_WORDS, LOWER_FIRST, PARCEL_WORDS
from .voice_id import private_history
from .voice_locale import clean

_LOGGER = logging.getLogger(__name__)

CONF_SHOW_ANSWERS = "show_answers"
DEFAULT = True
SCREENS = f"{DOMAIN}_show_screens"  # in hass.data: open pages stay connected while Sentient itself is reloaded
MAX_SCREENS = 100
IN_USE = 30  # seconds after a touch that another room's tablet is left to whoever is using it
TYPING = 120  # seconds since the last touch that a page still counts as the one the question came from
MOST_VISITS = 5
CLIP_NEAR = timedelta(minutes=3)  # a visit and the camera's clip of it start this close together
MOST_POINTS = 240
WAIT_AI = 25  # seconds a screen waits for the AI's reply to be heard before going ahead
A_CHANGE = 1.0  # degrees C before a night counts as having got colder
A_WHILE = 300  # seconds something has to be open to matter to a room
PEOPLE = {"visitor", "delivery", "suspicious"}
_KIOSKS = {"esphome", "browser_mod", "fully_kiosk"}
_SCREEN_WORDS = re.compile(r"\b(?:wall|tablet|kiosk|screen|panel|display)\b")


# --- the screens ----------------------------------------------------------------------------------------------------

@dataclass(eq=False, slots=True)
class Screen:
    connection: Any
    msg_id: int
    names: set[str]
    ids: set[str]
    wall: bool
    visible: bool
    touched: float  # or opened
    used: float = float("-inf")  # touched, and not only opened

    def send(self, message: dict[str, Any]) -> None:
        self.connection.send_message(websocket_api.event_message(self.msg_id, message))


def _plain(name: str) -> str:
    return re.sub(r"[\W_]+", " ", name.casefold()).strip()


@callback
def connect(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """An open page, ready to be shown things until it closes."""
    screens: list[Screen] = hass.data.setdefault(SCREENS, [])
    screen = Screen(connection, msg["id"], {_plain(n) for n in msg["names"]} - {""}, {i.casefold() for i in msg["ids"]},
                    msg["wall"], msg["visible"], monotonic())
    screens.append(screen)
    del screens[:-MAX_SCREENS]

    @callback
    def gone() -> None:
        if screen in screens:
            screens.remove(screen)

    connection.subscriptions[msg["id"]] = gone


@callback
def seen(hass: HomeAssistant, connection, visible: bool, touch: bool) -> None:
    for screen in hass.data.get(SCREENS, []):
        if screen.connection is connection:
            screen.visible = visible
            if touch:
                screen.touched = screen.used = monotonic()


def _where(hass: HomeAssistant, screen: Screen) -> tuple[set[str], str | None]:
    """(the Home Assistant devices this screen is, its area). Names are only trusted when they fit one device."""
    devices, entities = dr.async_get(hass), er.async_get(hass)
    known, named = [], []
    for item in list(devices.devices):  # newer Home Assistant iterates the devices themselves, older ones their ids
        device = devices.async_get(item) if isinstance(item, str) else item
        if device is None:
            continue
        if screen.ids & {str(part).casefold() for pair in (*device.identifiers, *device.connections) for part in pair[1:]}:
            known.append(device)
        elif screen.names & {_plain(n) for n in (device.name, device.name_by_user) if n}:
            entries = (hass.config_entries.async_get_entry(e) for e in entry_ids(device))
            if any(entry is not None and entry.domain in _KIOSKS for entry in entries) or any(
                    e.domain == "assist_satellite" for e in er.async_entries_for_device(entities, device.id)):
                named.append(device)
    # one tablet can be two devices: the kiosk app's and its browser's
    found = known + (named if len(named) == 1 else [])
    areas = {device.area_id for device in found if device.area_id}
    if not areas and screen.names:
        rooms = {_plain(_SCREEN_WORDS.sub("", name)) for name in screen.names}
        areas = {area.id for area in ar.async_get(hass).async_list_areas() if _plain(area.name) in rooms}
    return {device.id for device in found}, next(iter(areas)) if len(areas) == 1 else None


# --- what was asked -------------------------------------------------------------------------------------------------

_SHOW = re.compile(r"^(?:(?:can|could|will|would) you |please )*show (?:me|us) |^(?:please )?(?:put|bring) up ")
_HOW_IT_GOT = re.compile(r"^how (cold|cool|warm|hot) ((?:the |my |our )?[\w' ]{1,40}?) (?:got|went|was)(?= |$)")
_ON_SCREEN = re.compile(r" (?:up )?on (?:the|this|my) (?:[\w']+ )?(?:tablet|screen)$")
_PLACE = r"(?: (?:to|at|by|in|on|outside|near) (?:the |my |our )?(?P<place>[\w' ]{1,30}?))?"
_WHO = re.compile(r"(?:who|everyone who|everybody who|anyone who|the people who|the person who) "
                  r"(?P<verb>came|was|were|has been|have been|has come|have come|called|rang|visited|turned up|knocked)"
                  rf"(?: (?:round|over|by))?(?: the (?P<bell>bell|doorbell))?{_PLACE}")
_VISITORS = re.compile(r"(?:(?:the|my|our|any|all) )*(?:visitors|callers|visits)(?: we had| we've had)?" + _PLACE)
_VISITORS_OF = re.compile(r"(today|yesterday)'s (visitors|callers|visits)")
_HAPPENED = re.compile(r"what(?: has|'s)? (?:happened|been happening|went on)" + _PLACE)
_WHY = re.compile(r"why (?:was|did|is|were|has) (?:the |my |our )?(?P<name>[\w' ]{1,40}?)(?: been| get| getting| feel| so| too| very| really| that)* "
                  r"(?P<how>cold|colder|freezing|chilly|cool|warm|warmer|hot|hotter|stuffy)(?: (?:in|up in) (?:the |my |our )?(?P<room>[\w' ]{1,40}?))?")
_TEMPS = re.compile(r"(?:(?:the|a) )?(?:chart of |graph of )?(?:the )?(?:temperatures?|temps?) (?:in|of|for) (?:the |my |our )?(?P<name>[\w' ]{1,40}?)")
_TEMPS_OF = re.compile(r"(?:the |my |our )?(?P<name>[\w' ]{1,40}?)(?:'s)? (?:temperatures?|temps?)(?: chart| graph)?")
_DOOR = {None, "door", "front door", "doorstep", "house", "doorbell"}
_HERE = {"here", "in here", "this room", "it in here"}


@dataclass(frozen=True, slots=True)
class Ask:
    kind: str  # visits, happened, why, temps
    window: str
    place: str | None = None
    how: str = ""  # cold or warm
    last: bool = False


def without_show(text: str) -> tuple[str, bool]:
    """(the question, whether they asked to be shown it): "show me who came today" is "who came today"."""
    asked = clean(text)
    plain = _ON_SCREEN.sub("", _SHOW.sub("", asked, count=1))
    # "show me how cold the bedroom got last night" is "how cold did the bedroom get last night"
    return (_HOW_IT_GOT.sub(r"how \1 did \2 get", plain), True) if plain != asked and _SHOW.match(asked) else (asked, False)


def requested(text: str, shown: bool = False) -> Ask | None:
    """A question answered here together with its pictures, or None."""
    asked = _VISITORS_OF.sub(r"\2 \1", re.sub(r"^(?:(?:hey|so|and|ok|okay|tell me|can you tell me) )+", "", clean(text))).replace("who's been", "who has been")
    if not 0 < len(asked) <= 160 or (split := facts._split(asked)) is None:
        return None
    core, when = split
    if (match := _WHO.fullmatch(core)) or shown and (match := _VISITORS.fullmatch(core)):
        words = match.groupdict()
        verb = words.get("verb")
        if verb in ("was", "were", "has been", "have been") and not words["place"]:
            return None  # "who was that?"
        return Ask("visits", when or "today", words["place"], last=verb == "was" and not when)
    if (match := _HAPPENED.fullmatch(core)) and when and match["place"]:
        return Ask("happened", when, match["place"])
    if (match := _WHY.fullmatch(core)) and when:
        name, room = match["name"], match["room"]
        if room and name != "it" or name in ("i", "we", "you", "he", "she", "they"):
            return None
        warm = match["how"] in ("warm", "warmer", "hot", "hotter", "stuffy")
        return Ask("why", when, room or (None if name == "it" else name), "warm" if warm else "cold")
    if shown and when and (match := _TEMPS.fullmatch(core) or _TEMPS_OF.fullmatch(core)):
        return Ask("temps", when, match["name"])
    return None


# --- charts ---------------------------------------------------------------------------------------------------------

def _iso(when: datetime) -> str:
    return dt_util.as_utc(when).isoformat()


def _thin(points: list[tuple[datetime, float]]) -> list[list[Any]]:
    """The shape of the line, small enough to send: every change, or the ends and extremes of each stretch."""
    out: list[tuple[datetime, float]] = []
    for when, value in points:
        if not out or round(value, 1) != out[-1][1]:
            out.append((when, round(value, 1)))
    if len(out) > MOST_POINTS:
        size = -(-len(out) // (MOST_POINTS // 2))
        kept: set[int] = {0, len(out) - 1}
        for i in range(0, len(out), size):
            part = range(i, min(i + size, len(out)))
            kept |= {min(part, key=lambda n: out[n][1]), max(part, key=lambda n: out[n][1])}
        out = [out[i] for i in sorted(kept)]
    return [[_iso(when), value] for when, value in out]


def _complete(rec: facts.Record) -> bool:
    """Only draw state intervals where the entire requested history is known."""
    return not rec.partial and rec.known >= (rec.end - rec.start).total_seconds() - 0.001


def spans(rec: facts.Record) -> list[tuple[datetime, datetime]]:
    """When it was on or open."""
    if not _complete(rec):
        return []
    begin = rec.began or rec.start
    if not rec.changes:
        return [(begin, rec.end)] if rec.seconds else []
    out, since = [], None if rec.changes[0][1] else begin
    for when, on in rec.changes:
        if on:
            since = when
        elif since is not None:
            out.append((since, when))
            since = None
    if since is not None:
        out.append((since, rec.end))
    return out


def _lane(state, rec: facts.Record, name: str | None = None, note: str = "", shift: timedelta = timedelta(0)) -> dict[str, Any]:
    kind = "heat" if state.domain == "climate" else "open" if state.domain in ("binary_sensor", "cover") else "on"
    return {"name": name or state.name, "note": note, "kind": kind, "state": "open" if kind == "open" else "on",
            "spans": [[_iso(a + shift), _iso(b + shift)] for a, b in spans(rec)]}


def _overlap(ranges, start: datetime, end: datetime) -> float:
    return sum(max(0.0, (min(b, end) - max(a, start)).total_seconds()) for a, b in ranges)


def _first(text: str) -> str:
    return text[:1].upper() + text[1:]


# --- the runtime ----------------------------------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Origin:
    """Who asked, and from where."""
    context: Any
    device_id: str | None = None
    satellite_id: str | None = None
    asked: bool = False  # "show me …"


@dataclass(slots=True)
class Show:
    """What goes on the screen, and the entities it was made from: a screen gets it only if its user may see them all."""
    title: str
    steps: list[dict[str, Any]]
    made_from: set[str]
    chart: dict[str, Any] | None = None


class ShowAnswers:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._held = 0.0
        self.shown = 0

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_SHOW_ANSWERS, DEFAULT))

    @callback
    def configure(self, options: dict[str, Any]) -> None:
        self.options = options
        if not self.enabled:
            self.close()

    @callback
    def close(self, hold: float = 0) -> None:
        """Clear every screen: an alert needs it, a guest is here, or it's been switched off."""
        self._held = max(self._held, monotonic() + hold)
        for screen in list(self.hass.data.get(SCREENS, [])):
            screen.send({"close": True})

    def diagnostics(self) -> dict[str, Any]:
        screens = [s for s in self.hass.data.get(SCREENS, []) if s.wall]
        return {"enabled": self.enabled, "shown": self.shown, "wall_screens": len(screens),
                "placed": sum(bool(_where(self.hass, s)[1]) for s in screens)}

    # ----- which screen ------------------------------------------------------------------------------------------
    def _may_ask(self, origin: Origin) -> bool:
        from .selftest import ACTIVE

        rt = self._rt()
        return (self.enabled and rt is not None and self._held <= monotonic() and not ACTIVE.get()
                and not private_history(rt, origin.device_id, satellite_id=origin.satellite_id)
                and history_origin(rt.options, origin.context, origin.device_id, origin.satellite_id, hass=self.hass))

    def speaker(self, origin: Origin) -> str | None:
        """The voice satellite the question came from."""
        if origin.satellite_id or not origin.device_id:
            return origin.satellite_id
        found = [e.entity_id for e in er.async_entries_for_device(er.async_get(self.hass), origin.device_id)
                 if e.domain == "assist_satellite"]
        return found[0] if len(found) == 1 else None

    def screen(self, origin: Origin) -> Screen | None:
        """The nearest screen to whoever asked, or None."""
        screens = [s for s in self.hass.data.get(SCREENS, []) if s.connection.user.is_active]
        if not screens or not self._may_ask(origin):
            return None
        now, satellite = monotonic(), self.speaker(origin)
        if satellite is None:
            mine = [s for s in screens if s.connection.user.id == getattr(origin.context, "user_id", None)
                    and s.visible and now - s.touched <= TYPING]
            latest = max(mine, key=lambda s: s.touched, default=None)
            return latest if latest is not None and (latest.wall or origin.asked) else None
        entities, areas = er.async_get(self.hass), ar.async_get(self.hass)
        entry = entities.async_get(satellite)
        device, area = origin.device_id or (entry.device_id if entry else None), area_of(self.hass, satellite)

        def floor(area_id):
            found = areas.async_get_area(area_id) if area_id else None
            return found.floor_id if found else None

        ranked = []
        walls = [(s, *_where(self.hass, s)) for s in screens if s.wall]
        rt = self._rt()
        for screen, devices, place in walls:
            if device in devices:
                rank = 0
            elif place and heating._private_area(rt, place) or not origin.asked and now - screen.used < IN_USE:
                continue
            elif place and place == area:
                rank = 1
            elif floor(place) and floor(place) == floor(area):
                rank = 2
            elif len({frozenset(d) or s for s, d, _ in walls}) == 1 and not (floor(place) and floor(area)):
                rank = 3
            else:
                continue
            ranked.append((rank, -screen.touched, id(screen), screen))
        return min(ranked)[3] if ranked else None

    @callback
    def send(self, show: Show, origin: Origin, *, wait: int | None = None) -> bool:
        """Put it on the nearest screen now. False when there isn't one that may have it."""
        screen = self.screen(origin)
        if screen is None or not show.steps:
            return False
        permissions = screen.connection.user.permissions
        if not all(permissions.check_entity(entity, POLICY_READ) for entity in show.made_from):
            return False
        message = {"title": show.title, "steps": show.steps}
        if show.chart:
            message["chart"] = show.chart
        if satellite := self.speaker(origin):
            message["satellite"] = satellite
            if wait:
                message["wait"] = wait
        screen.send({"show": message})
        self.shown += 1
        return True

    # ----- answers of its own --------------------------------------------------------------------------------------
    async def async_answer(self, ask: Ask, origin: Origin) -> str | None:
        """Answer and show it, or None: no screen for it, or nothing on record to show, so the usual route answers."""
        if self.screen(origin) is None:
            return None
        rt = self._rt()
        stamp, options = privacy_stamp(rt), rt.options
        readable = await self._readable(origin.context)
        now = dt_util.utcnow()
        win = facts.window(ask.window, now)
        if win is None or now - win.start > facts.LOOKBACK:
            return None
        if ask.kind in ("visits", "happened"):
            show = await self._visits(ask, win, now, origin)
        elif ask.kind == "why":
            show = await self._why(ask, win, now, readable, origin)
        else:
            show = await self._temps(ask, win, now, readable)
        if show is None or privacy_stamp(rt) != stamp or rt.options is not options or not self.send(show, origin):
            return None
        return " ".join(step["text"] for step in show.steps)

    async def _readable(self, context) -> Callable[[str], bool]:
        from .llm_api import _entity_read_permission

        return await _entity_read_permission(self.hass, context)

    # ----- visits ----------------------------------------------------------------------------------------------------
    def _camera(self, place: str | None) -> str | None:
        from .security_voice import camera_named

        rt = self._rt()
        door = rt.visitors.camera
        if (place.removeprefix("the ") if place else None) in _DOOR:
            return door
        return camera_named(self.hass, place)

    def _proxy_source(self, camera: str) -> tuple | None:
        """The tablet's notification proxy does not select a Frigate server."""
        entries = self.hass.config_entries.async_entries("frigate")
        return camera_source(self.hass, camera) if len(entries) == 1 and not entries[0].disabled_by else None

    def _retained_source_matches(self, row, event, camera, source) -> bool:
        """Keep older single-source records only when no retained evidence conflicts."""
        fingerprint = source_origin(source)
        if row.get("origin") is not None:
            return row["origin"] == fingerprint
        rt = self._rt()
        name = rt.clips.camera_name(camera)
        events = getattr(rt, "security_events", None)
        if events is not None and (known := events.items.get(event)) is not None and (
                known.get("camera") != name or known.get("origin") not in (None, fingerprint)):
            return False
        return not any(i.get("event_bound") is True and i.get("event") == event and (
            i.get("camera") != name or i.get("origin") not in (None, fingerprint))
            for i in rt.clipwatch.items)

    def _seen(self, camera: str) -> list[dict[str, Any]]:
        """What the clip watch wrote about this camera, oldest first, with the clip it was about."""
        rt = self._rt()
        name = rt.clips.camera_name(camera)
        from .clipwatch import exact_event_id

        if not (source := self._proxy_source(camera)):
            return []
        return [{**i, "at": at} for i in reversed(rt.clipwatch.items) if i.get("camera") == name
                and (event := exact_event_id(i)) and self._retained_source_matches(i, event, camera, source)
                and (at := dt_util.parse_datetime(i["time"]))]

    def _clip(self, camera: str, at: datetime, used: set[str]) -> str | None:
        """The clip of a visit to the door: the nearest in time that hasn't been given to another visit."""
        rt = self._rt()
        if not (source := self._proxy_source(camera)):
            return None
        near = [(abs(i["at"] - at), i["event"]) for i in self._seen(camera) if abs(i["at"] - at) <= CLIP_NEAR]
        if not near and (events := getattr(rt, "security_events", None)) is not None:
            name = rt.clips.camera_name(camera)
            near = [(gap, row["id"]) for row in events.items.values()
                    if row["camera"] == name and row.get("label") == "person" and (row.get("has_clip") or row.get("has_snapshot"))
                    and self._retained_source_matches(row, row["id"], camera, source) and events.in_scope(row)
                    and (gap := abs(dt_util.utc_from_timestamp(row["start"]) - at)) <= CLIP_NEAR]
        found = next((event for _, event in sorted(near) if event not in used), None)
        if found:
            used.add(found)
        return found

    def visits(self, camera: str, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Each visit to the door on the log, oldest first, with its clip."""
        used: set[str] = set()
        out = []
        for visit in reversed(self._rt().visitors.log):
            at = dt_util.parse_datetime(visit["time"])
            if visit.get("household") or visit.get("kind") == "nobody" or at is None or not start <= at <= end:
                continue
            words = str(visit.get("description") or "somebody").strip().rstrip(".")
            if name := visit.get("name"):
                words = f"it looked like {name}, {_lower(words)}"
            elif visit.get("parcel_left") and not PARCEL_WORDS.search(words) and not DELIVERY_WORDS.search(words):
                words += ", who left a parcel"
            out.append({"at": at, "words": words, "event": self._clip(camera, at, used)})
        return out

    async def _visits(self, ask: Ask, win: facts.Window, now: datetime, origin: Origin) -> Show | None:
        from .security_voice import _camera_readable

        camera = self._camera(ask.place)
        if not camera or not await _camera_readable(self.hass, origin.context, camera) or not self._proxy_source(camera):
            return None
        found = self.visits(camera, win.start, win.end) if ask.kind == "visits" and camera == self._rt().visitors.camera else [
            {"at": i["at"], "words": i["summary"].rstrip("."), "event": i["event"]} for i in self._seen(camera)
            if win.start <= i["at"] <= win.end and (i["kind"] in PEOPLE if ask.kind == "visits" else i["kind"] != "nothing" and i.get("worth"))]
        if not found:
            return await self._sightings(ask, win, now, origin, camera)
        if not any(v["event"] for v in found):
            return None
        total, shown = len(found), found[-1:] if ask.last else found[-MOST_VISITS:]
        steps = [{"at": _iso(v["at"]), "text": f"{_first(_when(v['at'], now, win))}, {_lower(v['words'])}.",
                  "event": v["event"], "camera": camera} for v in shown]
        if not ask.last:
            many = facts._TIMES[total] if total < 11 else str(total)
            thing = "visit" if ask.kind == "visits" else "thing"
            lead = f"{_first(many)} {thing}{'s' * (total != 1)} {win.said}."
            if total > len(shown):
                lead += f" Here are the last {facts._TIMES[len(shown)]}."
            steps[0]["text"] = f"{lead} {steps[0]['text']}"
        return Show(f"{self._title(camera)}, {win.said}", steps, {camera})

    def _title(self, camera: str) -> str:
        state = self.hass.states.get(camera)
        return "At the door" if camera == self._rt().visitors.camera else state.name if state else "Camera"

    async def _sightings(self, ask: Ask, win: facts.Window, now: datetime, origin: Origin, camera: str) -> Show | None:
        """People on a camera nobody writes notes about, from the camera's own record: when, and the clip, but no more."""
        from .security_events import MOST_VISITS_READ, NOT_PERSON
        from .security_voice import _camera_readable, _history_camera_source

        events = getattr(self._rt(), "security_events", None)
        if events is None or not events.tracking or not _history_camera_source(self.hass, events, camera, ask.place):
            return None
        binding = self._proxy_source(camera)
        if binding is None:
            return None
        read, _ = await events.async_activity(camera, win.start.timestamp(), "person", before=win.end.timestamp())
        if not await _camera_readable(self.hass, origin.context, camera) or self._proxy_source(camera) != binding:
            return None
        found = [v for v in reversed(read or []) if (v.get("feedback") or {}).get("value") not in NOT_PERSON]
        if not found:
            return None
        shown, steps = found[-1:] if ask.last else found[-MOST_VISITS:], []
        for visit in shown:
            when = _when(dt_util.utc_from_timestamp(visit["start"]), now, win)
            seen_as = str(visit.get("analysis") or "").strip().rstrip(".")
            text = f"The last person the camera saw was {when}" if ask.last else _first(when)
            steps.append({"at": _iso(dt_util.utc_from_timestamp(visit["start"])), "text": f"{text}{', ' + _lower(seen_as) if seen_as else ''}.",
                          "event": visit.get("snapshot_event_id") or visit["id"], "camera": camera})
        if not ask.last:
            total = len(found)
            lead = f"The camera saw a person {'at least ' if len(read) >= MOST_VISITS_READ else ''}{facts.times(total)} {win.said}."
            if total > len(shown):
                lead += f" Here are the last {facts._TIMES[len(shown)]}."
            steps[0]["text"] = f"{lead} {steps[0]['text']}"
        return Show(f"{self._title(camera)}, {win.said}", steps, {camera})

    # ----- temperatures ------------------------------------------------------------------------------------------------
    async def _readings(self, entity: str, win: facts.Window, unit: str) -> list[tuple[datetime, float]]:
        out = []
        for row in await facts._rows(self.hass, entity, win.start, win.end) or []:
            if entity.startswith("weather."):
                value, raw = finite_float(row.attributes.get("temperature")), row.attributes.get("temperature_unit") or CELSIUS
                value = None if value is None else from_celsius(to_celsius(value, raw), unit)
            else:
                value = facts._reading(row, unit)
            if value is not None:
                out.append((max(row.last_updated, win.start), value))
        return out

    def _sensor(self, area, readable) -> str | None:
        source = heating._room_temperature(self.hass, area, readable)
        return source.entity if source else facts._only_sensor(self.hass, area, readable)

    def _outside(self, readable) -> str | None:
        from .llm_api import _exposed

        model = getattr(self._rt(), "house_model", None)
        found = (model.outside_sensor(), model.weather()) if model is not None else ()
        return next((e for e in found if e and readable(e) and _exposed(self.hass, e)), None)

    async def _room(self, name: str | None, how: str, win: facts.Window, readable, unit: str, origin: Origin):
        """(area, sensor, readings): the room named, the one they're in, or the one that changed the most."""
        rt, areas = self._rt(), ar.async_get(self.hass)
        if name in _HERE:
            satellite = self.speaker(origin)
            area = areas.async_get_area(area_of(self.hass, satellite) or "") if satellite else None
            rooms = [area] if area else []
        elif name and name != "house":
            area = heating._named_area(self.hass, facts._label(name))
            rooms = [area] if area else []
        else:
            outdoor = set(self.options.get(CONF_OUTDOOR_AREAS) or [])
            rooms = [a for a in areas.async_list_areas() if a.id not in outdoor]
        rooms = [(a, sensor) for a in rooms if not heating._private_area(rt, a.id) and (sensor := self._sensor(a, readable))]
        read = await asyncio.gather(*(self._readings(sensor, win, unit) for _, sensor in rooms))
        found = [(a, sensor, points) for (a, sensor), points in zip(rooms, read) if len(points) > 1]
        if not found:
            return None
        return max(found, key=lambda f: abs(_swing(f[2], how)[0][1] - _swing(f[2], how)[1][1]))

    async def _temps(self, ask: Ask, win: facts.Window, now: datetime, readable) -> Show | None:
        unit = display_unit(self.hass, self._rt().options)
        area = heating._named_area(self.hass, facts._label(ask.place))
        if area is None or heating._private_area(self._rt(), area.id) or (sensor := self._sensor(area, readable)) is None:
            return None
        points = await self._readings(sensor, win, unit)
        if len(points) < 2:
            return None
        low, high = min(points, key=lambda p: p[1]), max(points, key=lambda p: p[1])
        steps = [{"text": f"{_first(facts._room(area.name))} was between {facts._figure(low[1], unit)} and {facts._figure(high[1], unit)} {win.said}.", "mark": _mark(high)},
                 {"text": f"It was lowest {_when(low[0], now, win)}.", "mark": _mark(low)}]
        return Show(f"{area.name}, {win.said}", steps, {sensor}, _chart(win, unit, [(area.name, "room", points)], []))

    async def _why(self, ask: Ask, win: facts.Window, now: datetime, readable, origin: Origin) -> Show | None:
        """What the room did, and what was open or off while it did it. It names a likely reason only when one fits."""
        rt, unit = self._rt(), display_unit(self.hass, self._rt().options)
        room = await self._room(ask.place, ask.how, win, readable, unit, origin)
        if room is None:
            return None
        area, sensor, points = room
        begin, end = _swing(points, ask.how)
        the, cold, scale = facts._room(area.name), ask.how == "cold", 1.0 if unit == CELSIUS else 1.8
        made_from, lines, lanes, steps = {sensor}, [(area.name, "room", points)], [], []
        change = abs(end[1] - begin[1]) / scale
        if change < A_CHANGE:
            low, high = min(p[1] for p in points), max(p[1] for p in points)
            said = f"{_first(the)} hardly changed {win.said}: it stayed between {facts._figure(low, unit)} and {facts._figure(high, unit)}."
            steps.append({"text": said, "mark": _mark(end)})
        else:
            said = (f"{_first(the)} {'fell' if cold else 'rose'} from {facts._figure(begin[1], unit)} {_when(begin[0], now, win)} "
                    f"to {facts._figure(end[1], unit)} {_when(end[0], now, win).replace('at ', 'by ', 1)}.")
            steps.append({"text": said, "mark": _mark(end)})
        openings = await self._openings(area, win, readable) if cold else []
        moved = change >= A_CHANGE
        blamed = False
        for state, rec in openings:
            if not _complete(rec):
                made_from.add(state.entity_id)
                steps.append({"text": f"I cannot tell exactly when {facts._the(state.name).lower()} was open; part of the record is missing."})
                continue
            during = _overlap(spans(rec), begin[0], end[0]) if moved else rec.seconds
            if during < A_WHILE:
                continue
            made_from.add(state.entity_id)
            name = facts._the(state.name)
            opened, shut = next((a, b) for a, b in spans(rec) if _overlap([(a, b)], begin[0], end[0]) or not moved)
            whole = opened <= win.start
            since = "the whole time" if whole and shut >= win.end else f"until {_clock(shut)}" if whole else (
                f"from {_clock(opened)}" + ("" if shut >= win.end else f" to {_clock(shut)}"))
            once = len([1 for a, b in spans(rec) if _overlap([(a, b)], begin[0], end[0])]) <= 1
            text = f"{name} was open {since if once else 'for ' + facts.spell(during)}"
            if moved and not blamed:
                text += ", which is the likeliest reason"
                blamed = True
            lanes.append(_lane(state, rec, note=f"open {since}" if once else f"open for {facts.spell(rec.seconds)}"))
            steps.append({"text": f"{text}.", "lane": len(lanes) - 1})
            if len(lanes) == 2:
                break
        if (heater := facts.device(self.hass, rt, "heating", "on", readable)) is not None and (
                rec := await facts.record(self.hass, heater, win.start, win.end)) is not None and _complete(rec):
            made_from.add(heater.entity_id)
            # Central heating's thermostat is often in another room. It's only given as the reason when it's in this one or
            # it's the heating chosen in Settings; a heater somewhere else is only mentioned, by its own name.
            placed = area_of(self.hass, heater.entity_id)
            for_here = placed == area.id or heater.entity_id in (rt.options.get(CONF_HEATING_ENTITIES) or ())
            it = "The heating" if for_here or placed is None else _first(facts._the(heater.name))
            start, finish = (begin[0], end[0]) if moved else (win.start, win.end)
            on = _overlap(spans(rec), start, finish)
            if rec.partial and not on:
                text = None  # it can't be said to have been off
            elif not on:
                text = f"{it} was off while that happened" if moved else f"{it} was off {win.said}"
            else:
                text = f"{it} was on for {facts.spell(on)}{' of that time' if moved else ''}"
            lanes.append(_lane(heater, rec, note="off" if not rec.seconds else f"on for {facts.spell(rec.seconds)}"))
            if text:
                if not blamed and moved and for_here and (cold and not on or not cold and on >= A_WHILE):
                    text += ", which is the likeliest reason"
                    blamed = True
                steps.append({"text": f"{text}.", "lane": len(lanes) - 1})
        # Some thermostats never say when they're firing, so there's no record of on and off. What it was asked for is
        # recorded though, and a setting no higher than the room got to means the heating wasn't called for.
        elif heater is not None and heater.domain == "climate":
            placed = area_of(self.hass, heater.entity_id)
            fall = (begin[0], end[0]) if moved else (win.start, win.end)
            if ((placed == area.id or heater.entity_id in (rt.options.get(CONF_HEATING_ENTITIES) or ()))
                    and (found := await self._settings(heater, win, fall, unit)) is not None):
                during, later = found
                made_from.add(heater.entity_id)
                where = "" if placed in (None, area.id) else f" thermostat in the {ar.async_get(self.hass).async_get_area(placed).name}"
                low, high = facts._figure(min(during), unit), facts._figure(max(during), unit)
                text = f"The heating{where} was set {f'to {low}' if low == high else f'between {low} and {high}'} "
                text += "while that happened" if moved else win.said
                if moved and not blamed and cold and max(during) <= end[1] + 0.5 * scale:
                    text += ", which is the likeliest reason"
                    blamed = True
                steps.append({"text": f"{text}."})
                if later:
                    steps.append({"text": f"It went up to {facts._figure(later[1], unit)} {_when(later[0], now, win)}."})
        if outside := self._outside(readable):
            weather = await self._readings(outside, win, unit)
            if len(weather) > 1:
                made_from.add(outside)
                lines.append(("Outside", "outside", weather))
                extreme = (min if cold else max)(value for _, value in weather)
                steps.append({"text": f"Outside it got {'down' if cold else 'up'} to {facts._figure(extreme, unit)}."})
        if moved and not blamed:
            steps.append({"text": "I can't see a reason in the records." if cold and any(not _complete(r) for _, r in openings) else f"I can't see a reason in the records{': nothing I can read in there was open' if cold else ''}."})
        return Show(f"{area.name}, {win.said}", steps, made_from, _chart(win, unit, lines, lanes))

    async def _settings(self, heater, win: facts.Window, fall, unit: str):
        """(what the thermostat was set to during *fall*, when it was next turned up), or None if that isn't clear."""
        now = self.hass.states.get(heater.entity_id)
        if now is None or now.attributes.get("hvac_action"):
            return None  # it does say when it's firing: the record of that is the thing to go by
        rows = await facts._rows(self.hass, heater.entity_id, win.start, win.end)
        if not rows:
            return None
        try:
            async with asyncio.timeout(facts.TIMEOUT):
                down = await facts.active_recorder(self.hass, heater.entity_id).async_add_executor_job(
                    facts._downtime, self.hass, win.start, win.end)
        except Exception:  # noqa: BLE001 - can't tell what was missed, so don't say
            return None
        if down > facts.HOLE:
            return None  # the setting could have changed while nothing was recording
        start, finish = fall
        held, during, later = None, [], None
        for row in rows:
            attrs = row.attributes
            value = finite_float(attrs.get("temperature"))
            if row.state not in ("heat", "heat_cool", "auto") or attrs.get("restored") or value is None:
                if start <= row.last_updated <= finish and row.state == "off":
                    return None
                continue
            value = from_celsius(to_celsius(value, self.hass.config.units.temperature_unit), unit)
            if row.last_updated <= start:
                held = value
            elif row.last_updated <= finish:
                during.append(value)
            elif later is None and value > max(during or [held if held is not None else value]):
                later = (row.last_updated, value)
        during = ([] if held is None else [held]) + during
        return (during, later) if during else None

    async def _openings(self, area, win: facts.Window, readable):
        """The room's doors and windows that were open for a while, windows first and the longest first."""
        registry, rt = er.async_get(self.hass), self._rt()
        found = [s for s in self.hass.states.async_all("binary_sensor") if s.attributes.get("device_class") in facts.CONTACTS
                 and area_of(self.hass, s.entity_id) == area.id
                 and facts._allowed(self.hass, rt, s, registry.async_get(s.entity_id), readable)]
        recs = await asyncio.gather(*(facts.record(self.hass, s, win.start, win.end) for s in found[:8]))
        out = [(s, r) for s, r in zip(found, recs) if r is not None and (not _complete(r) or r.seconds >= A_WHILE)]
        return sorted(out, key=lambda o: (o[0].attributes.get("device_class") != "window", -o[1].seconds))

    # ----- beside an answer from somewhere else --------------------------------------------------------------------------
    @callback
    def beside_fact(self, question: facts.Question, said: str, origin: Origin, *, wait: int | None = None) -> None:
        """A chart for an answer household_facts.py has just given. The answer never waits for it."""
        if question.kind in ("list", "warmer", "room", "room_range", "humidity_compare", "room_conditions", "thermostat_target", "thermostat_activity", "current_power", "room_air", "motion_last", "light_brightness", "media_report", "named_humidity", "named_current") or question.kind in ("count", "did", "last") and not origin.asked:
            return  # nothing to draw, or one time or number that the words say better
        if self.screen(origin) is not None:
            self._later(lambda: self._fact(question, said, origin), origin, wait)

    @callback
    def beside_lookup(self, tool: str, args: dict[str, Any], found: Any, llm_context) -> None:
        """What the AI has just looked up, on the screen by the time it's said."""
        from .conversation_quality import TURN

        meta = TURN.get(None) or {}
        if meta.get("synthetic") or not isinstance(found, dict) or found.get("error"):
            return
        origin = Origin(llm_context.context, llm_context.device_id, meta.get("history_satellite"), bool(meta.get("show_me")))
        if self.screen(origin) is None:
            return
        if tool == "history":
            temperature = args.get("summary") == "temperature"
            window = facts._split(clean(args.get("period") or "today"))[1]
            change = "open" if "times_it_opened" in found else "on"
            question = (facts.Question("temp_low", facts._label(args["what"]), window=window) if temperature
                        else facts.Question("long", facts._label(args["what"]), change, window))
            self._later(lambda: self._fact(question, None, origin), origin, WAIT_AI)
        elif tool == "visitors":
            self._later(lambda: self._log(origin), origin, WAIT_AI)
        elif tool == "clip" and (binding := self._proxy_source(args["camera"])):
            self._later(lambda: self._clips(args["camera"], found, origin, binding), origin, WAIT_AI)

    def _later(self, make, origin: Origin, wait: int | None) -> None:
        rt = self._rt()
        stamp, options = privacy_stamp(rt), rt.options

        async def run() -> None:
            try:
                show = await make()
            except Exception:  # noqa: BLE001 - the answer has been given; this is only the picture of it
                _LOGGER.debug("Sentient couldn't show an answer", exc_info=True)
                return
            if show is not None and privacy_stamp(rt) == stamp and rt.options is options:
                self.send(show, origin, wait=wait)

        self.hass.async_create_background_task(run(), "sentient show an answer")

    async def _log(self, origin: Origin) -> Show | None:
        now = dt_util.utcnow()
        return await self._visits(Ask("visits", "today"), facts.window("today", now), now, origin)

    async def _clips(self, camera: str, found: dict[str, Any], origin: Origin, binding: tuple) -> Show | None:
        from .security_voice import _camera_readable

        if not await _camera_readable(self.hass, origin.context, camera) or self._proxy_source(camera) != binding:
            return None
        known = {i["event"]: i for i in self._seen(camera)}
        # A saved lookup can finish before the deferred show begins.
        rows = [r for r in found.get("already_watched") or [] if r.get("event_id") in known
                and r.get("what") == known[r["event_id"]].get("summary")][:3]
        if rows:
            steps = [{"event": r["event_id"], "text": r["what"], "camera": camera,
                      "at": _iso(known[r["event_id"]]["at"])} for r in reversed(rows)]
        elif event := found.get("event_id"):
            steps = [{"event": event, "text": str(found.get("what_happened") or ""), "camera": camera}]
        else:
            return None
        state = self.hass.states.get(camera)
        return Show(state.name if state else "Camera", steps, {camera})

    async def _fact(self, q: facts.Question, said: str | None, origin: Origin) -> Show | None:
        rt, now, readable = self._rt(), dt_util.utcnow(), await self._readable(origin.context)
        if said is None:
            said = await facts.async_answer(self.hass, rt, q, origin.context, origin.device_id, origin.satellite_id)
            if said is None:
                return None
        unit = display_unit(self.hass, rt.options)
        if q.kind in facts._TEMPERATURES:
            area = heating._named_area(self.hass, facts._label(q.subject))
            if area is None or heating._private_area(rt, area.id) or (sensor := self._sensor(area, readable)) is None:
                return None
            if q.kind == "temp_at":
                if (at := facts.moment(q, now)) is None:
                    return None
                win = facts.Window(at - timedelta(hours=6), min(now, at + timedelta(hours=6)), "")
            elif (win := facts.window(q.window, now)) is None:
                return None
            points = await self._readings(sensor, win, unit)
            if len(points) < 2:
                return None
            if q.kind == "temp_at":
                spot = (at, [value for when, value in points if when <= at][-1:])
                if not spot[1]:
                    return None
                spot = (at, spot[1][0])
            else:
                spot = (min if q.kind == "temp_low" else max)(points, key=lambda p: p[1])
            title = f"{area.name}, {win.said}".removesuffix(", ")
            return Show(title, [{"text": said, "mark": _mark(spot)}], {sensor}, _chart(win, unit, [(area.name, "room", points)], []))
        state = facts.device(self.hass, rt, q.subject, q.change, readable)
        if state is None:
            return None
        if q.kind in ("more", "longer"):
            return await self._two_days(state, said, now)
        if q.window:
            win = facts.window(q.window, now)
        else:  # how long it's been like that, or when it last was
            rec = await facts.record(self.hass, state, now - facts.LOOKBACK, now)
            times = rec.times(facts._wanted(q.change)) if rec else []
            if not times:
                return None
            back = now - times[-1]
            win = facts.Window(max(now - facts.LOOKBACK, times[-1] - max(back / 5, timedelta(minutes=30))), now, "")
        if win is None or (rec := await facts.record(self.hass, state, win.start, win.end)) is None or not _complete(rec):
            return None
        title = f"{state.name}, {win.said}".removesuffix(", ")
        return Show(title, [{"text": said, "lane": 0}], {state.entity_id}, _chart(win, "", [], [_lane(state, rec, note="part of the record is missing" if rec.partial else "")]))

    async def _two_days(self, state, said: str, now: datetime) -> Show | None:
        today, before = facts.window("today", now), facts.window("yesterday", now)
        if today is None or before is None:
            return None
        a, b = await asyncio.gather(*(facts.record(self.hass, state, w.start, w.end) for w in (today, before)))
        if a is None or b is None or not _complete(a) or not _complete(b):
            return None
        day = facts.Window(today.start, today.start + timedelta(days=1), "")
        lanes = [_lane(state, a, "Today"), _lane(state, b, "Yesterday", shift=today.start - before.start)]
        return Show(f"{state.name}, today and yesterday", [{"text": said}], {state.entity_id}, _chart(day, "", [], lanes))


def _swing(points: list[tuple[datetime, float]], how: str) -> tuple[tuple[datetime, float], tuple[datetime, float]]:
    """(where the fall or rise began, where it got to): the coldest, and the warmest before it. The other way for warm."""
    sign = 1 if how == "cold" else -1
    best = low = None
    high = points[0]
    for point in points:
        if sign * point[1] >= sign * high[1]:
            high = point
        gap = sign * (high[1] - point[1])
        if best is None or gap > best:
            best, low = gap, (high, point)
    return low


def _when(at: datetime, now: datetime, win: facts.Window) -> str:
    """at 23:10, when the sentence is about last night anyway; otherwise yesterday at 23:10."""
    return f"at {_clock(at)}" if win.said in ("last night", "overnight") else facts._say(at, now, win.said)


def _lower(words: str) -> str:
    first, _, rest = words.partition(" ")
    return f"{first.lower()} {rest}".strip() if first in LOWER_FIRST else words


def _clock(when: datetime) -> str:
    return f"{dt_util.as_local(when):%H:%M}"


def _mark(point: tuple[datetime, float]) -> dict[str, Any]:
    return {"t": _iso(point[0]), "v": round(point[1], 1)}


def _chart(win: facts.Window, unit: str, lines, lanes: list[dict[str, Any]]) -> dict[str, Any]:
    return {"start": _iso(win.start), "end": _iso(win.end), "unit": unit, "lanes": lanes,
            "lines": [{"name": name, "kind": kind, "points": _thin(points)} for name, kind, points in lines]}
