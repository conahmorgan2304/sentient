"""Camera security: people on the cameras, followed from one to the next.

From the cameras' own person sensors (Frigate's "person occupancy", for example) — no AI unless
you ask for a description:

* journeys: detections close in time form a possible route, not proof of one person's journey. By day only coming in from
  outside, or going out through a gate that opened, is worth a line;
* boundary: a person is reported inside after a known quiet period, with no recent entry opening recorded;
* at night: a person reported in quiet hours with no recent indoor activity detected;
* loitering: someone staying on a camera for minutes on end in quiet hours (at any hour with "Alert if somebody hangs about",
  which adds up the whole visit: lingering.py);
* away: a person reported inside the boundary while everyone is out, at any hour.

Those three are alerts: on the timeline, to phones, and — in quiet hours, if night watch says
alerts out loud — on the night-watch speakers. Optionally one AI look describes who it is. By day, with someone home
and up and the alarm off, that look comes first for a person reported inside the boundary, when Frigate has a recorded
event for it: if nobody is in that event's own picture it is noted on the timeline without an alert. A picture taken
later can't show who was there before, so it never holds an alert back, nor does one that can't be checked.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import re
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.exceptions import HomeAssistantError
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .language import write_in_line
from .ai import async_generate
from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_SMART_AI,
    CONF_CAMSEC,
    CONF_CAMSEC_DESCRIBE,
    CONF_CAMSEC_ENTRIES,
    CONF_CAMSEC_INSIDE,
    CONF_CAMSEC_SENSORS,
    CONF_NIGHT_WATCH_ANNOUNCE,
    CONF_NIGHT_WATCH_SPEAKERS,
)
from .sightlines import sightlines

_LOGGER = logging.getLogger(__name__)
LATER_EMPTY = "No person was visible in the later snapshot; the earlier sensor detection is unverified."

JOURNEY_GAP = timedelta(minutes=3)  # detections closer than this are one journey
EMPTY_BEFORE = timedelta(minutes=10)  # the garden must have been empty this long…
LATE = timedelta(seconds=5)  # how far behind a camera can be
ENTRY_WINDOW = timedelta(minutes=5)  # …and no way in used in this long, for "over the fence"
AWAY_SETTLE = timedelta(minutes=5)  # everyone has been out this long: not someone just leaving
LOITER = timedelta(minutes=4)
REPEAT = timedelta(minutes=10)
CHECK_FIRST = 25  # seconds the picture check may hold a daytime alert back; no answer by then and the alert goes
FRIGATE_ZONES = "sentient_frigate_camera_zones"


def camera_for(hass: HomeAssistant, sensor: str) -> str | None:
    """Use a unique device/name match; an ambiguous view cannot check this sensor."""
    def normal(value: str) -> str:
        return " ".join(re.sub(r"[_\W]+", " ", value.casefold()).split())

    source = sensor.split(".", 1)[-1]
    source = re.sub(r"_(?:person_occupancy|occupancy|person)$", "", source)
    names = {normal(source), normal(place(hass, sensor))} - {""}

    def unique(candidates: list[str]) -> str | None:
        matched = [eid for eid in candidates if normal(eid.split(".", 1)[-1]) in names
                   or ((st := hass.states.get(eid)) is not None and normal(st.name) in names)]
        return matched[0] if len(matched) == 1 else None

    from .cameras import inventory

    reg = er.async_get(hass)
    entry = reg.async_get(sensor)
    if entry and entry.device_id:
        candidates = [e.entity_id for e in er.async_entries_for_device(reg, entry.device_id)
                      if e.domain == "camera" and not e.disabled_by]
        if candidates:
            if len(candidates) == 1:
                return candidates[0]
            exact = unique(candidates)
            if exact is not None:
                return exact
            preferred = [row["entity_id"] for row in inventory(hass, {}) if not row["extra"]
                         and row["entity_id"] in candidates]
            return preferred[0] if len(preferred) == 1 else None
        if entry.platform == "frigate":
            # Frigate gives zones their own device, under the server rather than the camera.
            # The registry identifier survives entity and device display-name changes.
            device = dr.async_get(hass).async_get(entry.device_id)
            config_id = entry.config_entry_id
            by_zone = hass.data.get(FRIGATE_ZONES, {}).get(config_id, {})
            if device is not None:
                prefix = f"{config_id}:"
                zones = {ident.removeprefix(prefix).casefold() for domain, ident in device.identifiers
                         if domain == "frigate" and ident.startswith(prefix)}
                known_zones = [zone for zone in by_zone if zone.casefold() in zones]
                if known_zones:
                    names = set().union(*(by_zone[zone] for zone in known_zones))
                    if len(names) != 1:
                        return None
                    uid = f"{config_id}:camera:{next(iter(names))}"
                    entity_id = reg.async_get_entity_id("camera", "frigate", uid)
                    camera = reg.async_get(entity_id) if entity_id else None
                    return entity_id if camera and not camera.disabled_by and camera.config_entry_id == config_id else None
            return None  # a Frigate zone without authoritative metadata may match an unrelated camera by name
    # Without a shared device, duplicate friendly names remain ambiguous.
    return unique([cam.entity_id for cam in hass.states.async_all("camera")])


def place(hass: HomeAssistant, sensor: str) -> str:
    st = hass.states.get(sensor)
    name = (st.name if st else sensor) or sensor
    for tail in (" person occupancy", " occupancy", " person"):
        if name.lower().endswith(tail):
            name = name[: -len(tail)]
    return name.strip() or sensor


class CameraSecurity:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], runtime: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = runtime
        self._journey: list[tuple[datetime, str]] = []
        self._journey_timer = None
        self._loiter_timers: dict[str, Any] = {}
        self._last_alert: dict[str, datetime] = {}
        self._pending_alert_keys: dict[str, tuple] = {}
        self._journey_stamp: tuple | None = None
        self.journeys: list[dict[str, Any]] = []
        self._last_route: tuple[str, datetime] | None = None
        self._unsub = None
        self._stopped = False
        self._generation = 0
        self._tasks: set[asyncio.Task] = set()
        self._said: dict[str, list[datetime]] = {}  # when each sensor's alert was last said out loud

    def _stamp(self) -> tuple:
        rt = self._rt()
        speech = getattr(rt, "speech", None)
        return (self._generation, id(self.options), getattr(speech, "_privacy_generation", 0),
                getattr(speech, "_guest_generation", 0), getattr(speech, "guest_mode", False),
                getattr(getattr(rt, "ai", None), "_generation", 0))

    def _valid(self, stamp: tuple, sensor: str | None = None) -> bool:
        return (not self._stopped and bool(self.options.get(CONF_CAMSEC)) and stamp == self._stamp()
                and (sensor is None or sensor in self.sensors))

    @callback
    def clear(self) -> None:
        """Invalidate queued work and transient observations without publishing them."""
        self._generation += 1
        for task in list(self._tasks):
            task.cancel()
        for timer in self._loiter_timers.values():
            timer()
        self._loiter_timers.clear()
        if self._journey_timer:
            self._journey_timer()
            self._journey_timer = None
        self._journey.clear()
        self.journeys.clear()
        self._last_route = None
        self._last_alert.clear()
        self._pending_alert_keys.clear()

    @property
    def sensors(self) -> list[str]:
        return list(self.options.get(CONF_CAMSEC_SENSORS) or [])

    @callback
    def async_start(self) -> None:
        self._stopped = False
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        self.clear()
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def _changed(self, event: Event) -> None:
        if not self._valid(self._stamp()):
            return
        entity_id = event.data.get("entity_id")
        if entity_id not in self.sensors:
            return
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if new is None or old is None or old.state in ("unavailable", "unknown"):
            return
        if new.state == "on" and old.state != "on":
            inside = self.options.get(CONF_CAMSEC_INSIDE) or []
            readings = [old if s == entity_id else self.hass.states.get(s) for s in inside]
            empty = bool(readings) and all(st is not None and st.state == "off"
                and new.last_changed - st.last_changed >= EMPTY_BEFORE for st in readings)
            self._seen(entity_id, new.last_changed, empty)
        elif new.state != "on" and (t := self._loiter_timers.pop(entity_id, None)):
            t()

    # ----- someone seen ----------------------------------------------------------------
    @callback
    def _seen(self, sensor: str, when: datetime, was_empty: bool = False) -> None:
        stamp = self._stamp()
        if not self._valid(stamp, sensor):
            return
        rt = self._rt()
        inside = set(self.options.get(CONF_CAMSEC_INSIDE) or [])
        if self._journey_stamp != stamp:
            self._journey.clear()
            self._journey_stamp = stamp
        # journey
        if self._journey and when - self._journey[-1][0] > JOURNEY_GAP:
            self._end_journey()
        if not self._journey or self._journey[-1][1] != sensor:
            self._journey.append((when, sensor))
        if self._journey_timer:
            self._journey_timer()
        @callback
        def _done(_now: datetime) -> None:
            self._journey_timer = None
            if self._valid(stamp):
                self._end_journey()
            else:
                self._journey.clear()

        self._journey_timer = async_call_later(self.hass, JOURNEY_GAP.total_seconds(), _done)
        # loitering, in quiet hours
        if rt.speech.quiet_hours_now() and sensor not in self._loiter_timers:
            @callback
            def _still(_now: datetime, s: str = sensor) -> None:
                self._loiter_timers.pop(s, None)
                st = self.hass.states.get(s)
                if (self._valid(stamp, s) and rt.speech.quiet_hours_now() and st is not None
                        and st.state == "on" and not self._lingered(s) and rt.night_watch.someone_inside(dt_util.utcnow()) is None):
                    self._alert(s, f"A person has been reported by the {place(self.hass, s).lower()} for a few minutes", "loitering")

            self._loiter_timers[sensor] = async_call_later(self.hass, LOITER.total_seconds(), _still)
        # over the fence
        if sensor in inside:
            entries = {e: self.hass.states.get(e) for e in self.options.get(CONF_CAMSEC_ENTRIES) or []}
            used = {e for e, st in entries.items() if st is None or st.state != "off" or when - st.last_changed <= ENTRY_WINDOW}
            lines, camera = sightlines(self.options), camera_for(self.hass, sensor)
            # a door that can't lead there explains nothing (the front door, for somebody in a back garden with its gate shut)
            elsewhere = {e for e in used if entries[e] is not None and entries[e].state in ("on", "off") and lines is not None
                         and camera is not None and not lines.explains(e, camera, self._opened(when) - {e})}
            if was_empty and entries and used == elsewhere:
                message = f"A person was reported in the {place(self.hass, sensor).lower()}, with no recent entry opening recorded"
                if used:
                    message = f"A person was reported in the {place(self.hass, sensor).lower()}, and no door or gate that leads there had opened"
                self._alert(sensor, message, "fence")
                return
        # inside the boundary while everyone is out, at any hour
        away = getattr(rt, "away", None)
        if sensor in inside and away is not None and away.everyone_away() and away.away_since is not None \
                and when - away.away_since >= AWAY_SETTLE:
            self._alert(sensor, f"A person was reported in the {place(self.hass, sensor).lower()} while everyone is out", "away")
            return
        # anyone at night with the house asleep
        if rt.speech.quiet_hours_now() and rt.night_watch.someone_inside(when) is None:
            self._alert(sensor, f"A person was reported by the {place(self.hass, sensor).lower()}, with no recent indoor activity detected", "night")

    def _lingered(self, sensor: str) -> bool:
        lingering = getattr(getattr(self._rt(), "security_events", None), "lingering", None)
        return lingering is not None and lingering.alerted_lately(sensor, REPEAT.total_seconds())

    @callback
    def lingering(self, sensor: str, text: str) -> None:
        """Somebody has hung about for as long as the household chose (lingering.py has weighed it)."""
        self._alert(sensor, text, "lingering")

    @callback
    def _end_journey(self) -> None:
        if self._journey_timer:
            self._journey_timer()
            self._journey_timer = None
        journey, self._journey = self._journey, []
        if not self._valid(self._stamp()):
            return
        for leg in self._legs(journey):
            self._route(leg)

    def _legs(self, journey: list[tuple[datetime, str]]) -> list[list[tuple[datetime, str]]]:
        """One list for each person it could be: the layout says whether somebody could have walked from one camera to the
        next in that time. Without it, everything seen close together is one trip, as before."""
        lines = sightlines(self.options)
        if lines is None:
            return [journey]
        legs: list[list[tuple[datetime, str]]] = []
        for when, sensor in journey:
            camera, opened = camera_for(self.hass, sensor), self._opened(when)
            for leg in sorted(legs, key=lambda leg: leg[-1][0], reverse=True):
                before = camera_for(self.hass, leg[-1][1])
                if not camera or not before or lines.could_walk(before, camera, (when - leg[-1][0]).total_seconds(), opened):
                    leg.append((when, sensor))
                    break
            else:
                legs.append([(when, sensor)])
        return legs

    @callback
    def _route(self, journey: list[tuple[datetime, str]]) -> None:
        first: dict[str, datetime] = {}  # each place once, in the order first reached
        for when, s in journey:
            first.setdefault(s, when)
        stops = list(first)
        if len(stops) < 2:
            return
        inside = set(self.options.get(CONF_CAMSEC_INSIDE) or [])
        rt = self._rt()
        outward = stops[0] in inside and self._went_out(first, inside)
        if not rt.speech.quiet_hours_now():
            # in the day, people passing outside or pottering in the garden aren't news: only someone
            # coming in from outside to inside the boundary, or going out by its gate, is worth a line
            if not inside or not any(s in inside for s in stops):
                return
            if stops[0] in inside and not outward:
                return
        names = [place(self.hass, s) for s in stops]
        route = " → ".join(names[:6]) + (" → …" if len(names) > 6 else "")
        now = dt_util.utcnow()
        if (last := self._last_route) and last[0] == route and now - last[1] < timedelta(minutes=20):
            return  # the same trip again: once is enough
        self._last_route = (route, now)
        self.journeys = [{"time": journey[0][0].isoformat(), "route": route}, *self.journeys][:30]
        rt.timeline.add("noticed", f"Possible route: {route}", "Detections close in time, not proof of one person", evidence="inferred", outward=outward or None,
                        stops=[{"camera": camera, "time": when.isoformat()} for s, when in first.items() if (camera := camera_for(self.hass, s))])

    def _went_out(self, first: dict[str, datetime], inside: set[str]) -> bool:
        """Somebody seen inside the boundary walked towards its gate, the gate opened, and then they were seen outside. A camera that
        also watches the street sees people pass while somebody is in the garden, so without a layout that knows the gate, or
        with one that was left standing open, it stays a guess and isn't logged."""
        lines, seen = sightlines(self.options), [(s in inside, camera) for s in first if (camera := camera_for(self.hass, s))]
        within = [camera for home, camera in seen if home]
        if lines is None or not within or [home for home, _ in seen] != [True] * len(within) + [False] * (len(seen) - len(within)):
            return False  # back inside after that: who went where isn't clear
        begun = next(iter(first.values()))
        for way in lines.ways:
            state = self.hass.states.get(way.sensor) if way.gate and way.sensor else None
            if (state is not None and state.state not in ("unknown", "unavailable") and state.last_changed >= begun - LATE
                    and lines.doorway(way.sensor, within[-1]) == "gate" and lines.nearest(way.sensor, reversed(within)) == within[-1]):
                return len(within) < len(seen)
        return False

    # ----- alerting ------------------------------------------------------------------------
    @callback
    def _alert(self, sensor: str, text: str, why: str) -> None:
        stamp = self._stamp()
        when = dt_util.utcnow()
        if not self._valid(stamp, sensor):
            return
        incidents = getattr(self._rt(), "incidents", None)
        incident_id = None
        if incidents is not None and incidents.enabled:
            should_alert, incident_id = incidents.alert(sensor, text, why)
            if not should_alert:
                return
        else:
            now = dt_util.utcnow()
            key = f"{why}:{sensor}"
            if key in self._pending_alert_keys or ((last := self._last_alert.get(key)) and now - last < REPEAT):
                return
            self._pending_alert_keys[key] = stamp
        started = False

        async def deliver() -> None:
            nonlocal started
            started = True
            await self._async_alert(sensor, text, incident_id, why, stamp, when)

        def done(task: asyncio.Task) -> None:
            self._tasks.discard(task)
            if not started:
                # A task cancelled before its first turn cannot run its own finally block.
                if incident_id is not None:
                    from .incidents import ALERT_LEVELS
                    incidents.finish_alert(incident_id, ALERT_LEVELS.get(why, 1), False)
                else:
                    key = f"{why}:{sensor}"
                    if self._pending_alert_keys.get(key) == stamp:
                        self._pending_alert_keys.pop(key, None)

        task = self.hass.async_create_task(deliver(), eager_start=False)
        self._tasks.add(task)
        task.add_done_callback(done)

    async def _async_alert(self, sensor: str, text: str, incident_id: str | None = None, reason: str = "night",
                           stamp: tuple | None = None, when: datetime | None = None) -> None:
        stamp = self._stamp() if stamp is None else stamp
        rt = self._rt()
        from .incidents import ALERT_LEVELS
        incidents = getattr(rt, "incidents", None)
        accepted = False
        try:
            if not self._valid(stamp, sensor):
                return
            when = when or dt_util.utcnow()
            local = dt_util.as_local(when)
            camera = camera_for(self.hass, sensor)
            looked = None
            if camera and self._calm(rt, reason):
                looked = await self._look_first(rt, camera, stamp, sensor, when)
                if not self._valid(stamp, sensor):
                    return
                if (looked is not None and looked[2].get("_snapshot_used") is True
                        and not rt.security_events.match_current(camera, when, looked[2])):
                    # Keep the sensor report; a stale result must not suppress it or trigger a second paid look.
                    looked = (None, None, looked[2])
                if (looked is not None and looked[0] is False and looked[2].get("_snapshot_used") is True
                        and self._calm(rt, reason)):
                    # Not an alert, and not counted as one: the next person reported there is looked at again.
                    rt.timeline.add("noticed", f"{text} ({local:%H:%M}).",
                                    "Nobody was visible in the picture, so no alert was sent.",
                                    incident_id=incident_id, evidence="inferred", camera=camera)
                    return
                if looked is not None and looked[0] is False:  # the event's own picture couldn't be had: a later one was used
                    looked = (False, LATER_EMPTY, looked[2])
            weighed = self._weigh(rt, sensor, camera, reason, when or dt_util.utcnow())
            detail = "camera security" + (f" \u00b7 {weighed['verdict']} ({weighed['explanation']})" if weighed else "")
            item = rt.timeline.add("security", f"{text} ({local:%H:%M}).", detail,
                                   alert=True, incident_id=incident_id, evidence="inferred", camera=camera,
                                   reasoning=weighed, decision=(weighed or {}).get("decision"),
                                   why=f"{weighed['verdict']} ({weighed['explanation']})" if weighed else None,
                                   analysis=looked[1] if looked else None)
            accepted = True
            speech = None
            quiet = (incidents.quiet_heads_up(incident_id, reason) if incidents is not None and incident_id is not None
                     and hasattr(incidents, "quiet_heads_up") else None)
            if quiet and item is not None:
                rt.timeline.mark(item, heads_up=quiet)
            if quiet is None and rt.speech.quiet_hours_now() and self.options.get(CONF_NIGHT_WATCH_ANNOUNCE) and (weighed is None or weighed["announce"]):
                self._said.setdefault(sensor, []).append(when or dt_util.utcnow())
                speakers = [s for s in self.options.get(CONF_NIGHT_WATCH_SPEAKERS) or [] if self.hass.states.get(s)] or None
                speech = rt.speech.async_say(f"Heads up: {text[0].lower()}{text[1:]}.",
                                            "urgent", speakers, source="camera security")
            review = self._enrich_alert(rt, item, sensor, camera, text, reason, incident_id, stamp, when, looked)
            if speech is not None:
                await asyncio.gather(speech, review)
            else:
                await review
        finally:
            if incident_id is not None and incidents is not None:
                incidents.finish_alert(incident_id, ALERT_LEVELS.get(reason, 1), accepted and self._valid(stamp, sensor))
            elif incident_id is None:
                key = f"{reason}:{sensor}"
                if self._pending_alert_keys.get(key) == stamp:
                    self._pending_alert_keys.pop(key, None)
                if accepted and self._valid(stamp, sensor):
                    self._last_alert[key] = dt_util.utcnow()

    def _calm(self, rt, reason: str) -> bool:
        """May the picture be checked before anyone is alerted? Only for someone reported inside the boundary by day, with
        somebody known to be home and up and the alarm off. At night, with everyone out, loitering or the alarm set,
        the alert goes at once, as it does whenever any of this can't be told."""
        if reason != "fence" or not self.options.get(CONF_CAMSEC_DESCRIBE) or rt.speech.quiet_hours_now():
            return False
        if getattr(getattr(rt, "sleep", None), "asleep", False):
            return False
        away = getattr(rt, "away", None)
        people = away.people() if away is not None else []
        if not any((st := self.hass.states.get(p)) is not None and st.state == "home" for p in people):
            return False
        alarms = self.hass.states.async_all("alarm_control_panel")
        return bool(alarms) and all(st.state == "disarmed" for st in alarms)

    async def _look_first(self, rt, camera: str, stamp: tuple, sensor: str,
                          when: datetime | None) -> tuple[bool | None, str | None, dict] | None:
        """(is anyone in the picture, what they look like, the recorded event it came from), or None when there is no
        recorded event to go by or it couldn't be checked in time: the alert then goes at once."""
        from .security_events import CONF_EVENT_EVIDENCE

        try:
            async with asyncio.timeout(CHECK_FIRST):
                events = getattr(rt, "security_events", None)
                event = await events.async_match(camera, when or dt_util.utcnow()) \
                    if events is not None and events.on(CONF_EVENT_EVIDENCE) else None
                if event is None or not self._valid(stamp, sensor) or not rt.watches.spend("security"):
                    return None
                return *(await self._describe(camera, lambda: self._valid(stamp, sensor), event)), event
        except Exception as err:  # noqa: BLE001 - an unchecked picture never holds an alert back
            _LOGGER.debug("The picture couldn't be checked first: %s", err)
            return None

    def _weigh(self, rt, sensor: str, camera: str | None, reason: str, when: datetime) -> dict[str, Any] | None:
        """The rest of the house's evidence for this alert (setting "security_reasoning"); None when off."""
        from .security_reasoning import ARMED, CONF_SECURITY_REASONING, REPEAT_WINDOW, weigh

        if not self.options.get(CONF_SECURITY_REASONING):
            return None
        alarms = [st.state for st in self.hass.states.async_all("alarm_control_panel")]
        alarm = next((state for state in alarms if state in ARMED), next(iter(alarms), None))
        entries, elsewhere = [], []
        lines, opened = sightlines(self.options), self._opened(when)
        for entity_id in self.options.get(CONF_CAMSEC_ENTRIES) or []:
            st = self.hass.states.get(entity_id)
            if st is not None and st.state not in ("unknown", "unavailable"):
                fits = lines is None or camera is None or lines.explains(entity_id, camera, opened - {entity_id})
                (entries if fits else elsewhere).append((st.name, (when - st.last_changed).total_seconds()))
        night_watch = getattr(rt, "night_watch", None)
        indoor = bool(night_watch is not None and night_watch.someone_inside(when) is not None)
        away = getattr(rt, "away", None)
        everyone_away = bool(away is not None and away.everyone_away())
        recent = [t for t in self._said.get(sensor, []) if (when - t).total_seconds() <= REPEAT_WINDOW]
        self._said[sensor] = recent
        labels = []
        events = getattr(rt, "security_events", None)
        name = (camera or "").removeprefix("camera.")
        for event in (getattr(events, "items", {}) or {}).values() if name else ():
            start = event.get("start")
            if event.get("camera") == name and isinstance(start, (int, float)) and abs(when.timestamp() - start) <= 120:
                labels.append(str(event.get("label")))
        return weigh(reason=reason, alarm_state=alarm, entries_opened=entries, indoor_activity=indoor,
                     everyone_away=everyone_away, repeats=len(recent), frigate_labels=labels, elsewhere=elsewhere)

    def _opened(self, when: datetime) -> set[str]:
        """The doors and gates that were open about then: a shut one can't be walked through."""
        found = set()
        lines = sightlines(self.options)
        for way in lines.ways if lines else ():
            st = self.hass.states.get(way.sensor) if way.sensor else None
            if st is not None and (st.state not in ("off", "closed") or when - st.last_changed <= ENTRY_WINDOW):
                found.add(way.sensor)  # one that can't be read may be open too
        return found

    def _covers(self, camera: str) -> str:
        lines = sightlines(self.options)
        what = lines.covers(camera) if lines else ""
        return f" The household's plan says this camera covers: {what}. Use those names for places you can see." if what else ""

    async def _enrich_alert(self, rt, item, sensor, camera, text, reason, incident_id, stamp, when,
                            looked: tuple[bool | None, str | None, dict] | None = None):
        from .security_events import CONF_EVENT_EVIDENCE

        if not camera or not self._valid(stamp, sensor):
            return
        events = getattr(rt, "security_events", None)
        event_mode = events is not None and events.on(CONF_EVENT_EVIDENCE)
        # A recorded picture checked before the alert belongs to that one
        # event. A second asynchronous match could select a different event.
        recorded = looked[2] if looked is not None else None
        if recorded and recorded.get("_snapshot_used"):
            event = recorded if event_mode and events.match_current(camera, when, recorded) else None
        else:
            event = await events.async_match(camera, when) if event_mode else None
        if not self._valid(stamp, sensor):
            return
        if event is not None:
            events.alert(event["id"], sensor, reason, text, incident_id)
            rt.timeline.mark(item, event_id=event["id"], event_link="camera/time candidate")
        clips = getattr(rt, "clips", None)
        if clips is not None and clips.enabled and (event or not event_mode):
            self.hass.async_create_background_task(
                clips.async_after_alert(camera, text, clips._stamp(), event["id"]) if event
                else clips.async_after_alert(camera, text, clips._stamp()), "sentient_clip"
            )
        if looked is not None:  # looked at before the alert went: what was seen is already on it
            seen, detail, recorded = looked
            if event is not None and event is recorded and detail and seen is True and recorded.get("_snapshot_used"):
                events.analysis(event["id"], camera, {"summary": detail})
            return
        if self.options.get(CONF_CAMSEC_DESCRIBE) and rt.watches.spend("security"):
            if event is not None:
                seen, detail = await self._describe(camera, lambda: self._valid(stamp, sensor), event)
            else:
                seen, detail = await self._describe(camera, lambda: self._valid(stamp, sensor))
            if event and event.get("_snapshot_used") and not events.match_current(camera, when, event):
                return  # the alert already went; do not add stale image evidence
            if seen is False:
                detail = ("No person was visible in the matched event snapshot; the sensor detection is unverified."
                          if event and event.get("_snapshot_used") else
                          LATER_EMPTY)
            if detail and self._valid(stamp, sensor):
                rt.timeline.mark(item, analysis=detail)
                notifier = getattr(rt, "notifier", None)
                if notifier is not None and hasattr(notifier, "follow_up"):
                    notifier.follow_up(item, f"Checked the picture: {detail}")
                if event and event.get("_snapshot_used") and seen is True:
                    events.analysis(event["id"], camera, {"summary": detail})

    async def _describe(self, camera: str, current: Callable[[], bool] | None = None,
                        event: dict | None = None) -> tuple[bool | None, str | None]:
        """(is anyone actually there, one sentence on them). (None, None) if the AI couldn't look."""
        from .camwake import async_wake

        snapshot = None
        if event is not None:
            snapshot = await self._rt().security_events.async_snapshot(event)
            event["_snapshot_used"] = snapshot is not None
            if current is not None and not current():
                if snapshot:
                    await self.hass.async_add_executor_job(lambda: snapshot[1].unlink(missing_ok=True))
                return None, None
        if snapshot is None:
            try:
                await async_wake(self.hass, self.options, camera)
            except HomeAssistantError:
                return None, None  # retain the sensor alert; an unchecked image cannot dismiss it
        if current is not None and not current():
            if snapshot:
                await self.hass.async_add_executor_job(lambda: snapshot[1].unlink(missing_ok=True))
            return None, None
        data: dict[str, Any] = {
            "task_name": "Sentient: who's there",
            "instructions": ("This is a recorded snapshot from a Frigate event matched by camera and time, not a live view. "
                             "Describe visible actions in the past tense; do not claim continued presence. " if snapshot else
                             "A home security sensor reported a person earlier. This is a later snapshot, which cannot disprove that detection. ") + "If any people are visible, "
                            "describe their number if clear, their location, and any clear clothing, carried objects "
                            "or activity, in up to two short sentences. Never infer identity or intent. "
                            "Mention poor visibility if it limits your description." + self._covers(camera),
            "structure": {
                "person": {"description": "Is a person actually visible?", "required": True,
                           "selector": {"boolean": {}}},
                "description": {"description": "Visible details only; empty if nobody is visible", "required": False,
                                "selector": {"text": {}}},
            },
            "attachments": [{"media_content_id": snapshot[0] if snapshot else f"media-source://camera/{camera}", "media_content_type": "image/jpeg"}],
        }
        if ai := self.options.get(CONF_SMART_AI) or self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai
        try:
            data["instructions"] += write_in_line(self.hass, self.options, spoken=True)
            response = await async_generate(self.hass, data)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("No description: %s", err)
            return None, None
        finally:
            if snapshot:
                await self.hass.async_add_executor_job(lambda: snapshot[1].unlink(missing_ok=True))
        result = (response or {}).get("data")
        if not isinstance(result, dict):
            return None, None
        person = result.get("person")
        seen = person if type(person) is bool else None
        description = result.get("description")
        text = " ".join(description.split())[:600] if isinstance(description, str) else ""
        return seen, (text if seen is True and text else None)

    def describe(self) -> dict[str, Any]:
        return {
            "on": bool(self.options.get(CONF_CAMSEC)),
            "cameras": [place(self.hass, s) for s in self.sensors],
            "inside_the_boundary": [place(self.hass, s) for s in self.options.get(CONF_CAMSEC_INSIDE) or []],
            "recent_journeys": self.journeys[:8],
            **({"hanging_about": lingering.describe()} if (lingering := getattr(
                getattr(self._rt(), "security_events", None), "lingering", None)) is not None and lingering.on else {}),
        }
