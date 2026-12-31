"""Optional Frigate event evidence, corrections and short-lived conversation references."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import timedelta
import json
import logging
from math import ceil
from pathlib import Path
import re
import uuid
from weakref import WeakValueDictionary

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.core import callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .camsecurity import FRIGATE_ZONES
from .clipwatch import frigate_prefix
from .faces import frigate_url
from .frigate_source import camera_source, origin, topic_entry
from .lingering import Lingering
from .live_people import LivePeople
from .const import CONF_CAMSEC_SENSORS
from .media import read_media
from .numeric import finite_float

CONF_EVENT_EVIDENCE = "security_event_evidence"
CONF_EVENT_CONTEXT = "security_conversation_context"
CONF_EVENT_FEEDBACK = "security_event_feedback"
CONF_EVENT_ZONES = "security_event_zones"  # "zones": only what entered a zone on a camera that has zones; "all"
CONF_HIDDEN_ZONES = "security_event_hidden_zones"  # "camera/zone": movement only there isn't listed
ZONE_MODES = ("zones", "all")
VISIT_GAP = 60  # seconds between events on one camera that still count as the same visit
HIDE_ZONE_AFTER = 3  # "not a person" corrections in one zone before suggesting it's hidden
NOT_PERSON = ("false_positive", "cat")
MOST_VISITS_READ = 20
# a week of every camera: a busy house logs 300-400 detections a day (live 14 Nov: 57 by 11am), and the voice
# answers "has anyone been in the garden on Monday?" from these. 200 covered only two or three days.
MAX_EVENTS = 3000
FEEDBACK = ("useful", "not_useful", "false_positive", "cat", "clear")
SAFE_ID = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,159}\Z")
_LOGGER = logging.getLogger(__name__)


def safe_id(value):
    return isinstance(value, str) and bool(SAFE_ID.fullmatch(value)) and ".." not in value


def before(value, since):
    when = dt_util.parse_datetime(str(value or ""))
    return when is not None and dt_util.as_utc(when) < since


def normal_event(data, *, retained_only=True):
    if not isinstance(data, dict) or not safe_id(data.get("id")) or not safe_id(data.get("camera")):
        return None
    start = finite_float(data.get("start_time"))
    end = finite_float(data.get("end_time")) if data.get("end_time") else None
    if start is None or start <= 0 or (data.get("end_time") and end is None) or (end is not None and end < start):
        return None
    try:
        when = dt_util.utc_from_timestamp(start)
        if end is not None:
            dt_util.utc_from_timestamp(end)
    except (OverflowError, ValueError, OSError):
        return None
    if ((retained_only and when < dt_util.utcnow() - timedelta(days=7))
            or when > dt_util.utcnow() + timedelta(seconds=30)):
        return None
    zones = data.get("entered_zones") or data.get("zones") or []
    return {"id": data["id"], "camera": data["camera"], "start": start, "end": end,
            "label": str(data.get("label") or "unknown")[:60],
            "zones": [z[:100] for z in zones[:12] if isinstance(z, str)] if isinstance(zones, list) else [],
            "has_snapshot": data.get("has_snapshot") is True, "has_clip": data.get("has_clip") is True,
            **({"false_positive": data["false_positive"]} if type(data.get("false_positive")) is bool else {})}


PARKABLE = {"car", "bicycle", "motorcycle", "boat", "truck", "bus", "van"}


class SecurityEvents:
    def __init__(self, hass, entry_id, options, runtime):
        self.hass, self.options, self.runtime = hass, options, runtime
        self._store = Store(hass, 1, f"sentient.{entry_id}.security_events")
        self.items = {}
        self._snapshot_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
        self._focus = {}
        self._visual_search_proofs = {}  # bounded, short-lived playback confirmation; never persisted
        self._generation = 0
        self._stopped = False
        self._unsub = None
        self._subscribing = None
        self._retention_unsub = None
        self._zone_task = None
        self._zone_entry = None
        self._zoned = set()  # cameras Frigate says have zones
        self.live = LivePeople(options, lambda: bool(getattr(getattr(self.runtime(), "speech", None), "guest_mode", False)))
        self.lingering = Lingering(hass, options, runtime)
        self._zoned_seen = set()  # cameras with a retained event that entered a zone (kept as events arrive)

    def on(self, key):
        return (not self._stopped and bool(self.options.get(key))
                and not getattr(getattr(self.runtime(), "speech", None), "guest_mode", False))

    @property
    def tracking(self):
        return any(self.on(k) for k in (CONF_EVENT_EVIDENCE, CONF_EVENT_CONTEXT, CONF_EVENT_FEEDBACK))

    def stamp(self):
        rt = self.runtime()
        speech = getattr(rt, "speech", None)
        return (self._generation, id(self.options), getattr(speech, "_privacy_generation", 0),
                getattr(speech, "_guest_generation", 0), getattr(speech, "guest_mode", False))

    def invalidate(self):
        self._generation += 1
        self._focus.clear()
        self._visual_search_proofs.clear()
        self.lingering.clear()

    async def async_start(self):
        self._stopped = False
        stored = await self._store.async_load() or {}
        for row in stored.get("items", []) if isinstance(stored, dict) else []:
            if not isinstance(row, dict):
                continue
            event = normal_event({"id": row.get("id"), "camera": row.get("camera"), "start_time": row.get("start"),
                                  "end_time": row.get("end"), "label": row.get("label"), "zones": row.get("zones"),
                                  "has_snapshot": row.get("has_snapshot"), "has_clip": row.get("has_clip"),
                                  "false_positive": row.get("false_positive")})
            if event:
                if row.get("vehicle_moved") is True:
                    event["vehicle_moved"] = True
                if row.get("parked_confirmed") is True:
                    event.update(parked=True, parked_confirmed=True)
                alerts = row.get("alerts")
                if isinstance(alerts, list):
                    event["alerts"] = [deepcopy(a) for a in alerts[-10:] if isinstance(a, dict)
                                       and dt_util.parse_datetime(str(a.get("time", ""))) is not None
                                       and all(isinstance(a.get(k), str) for k in ("sensor", "reason", "text", "link"))]
                if isinstance(row.get("origin"), str) and len(row["origin"]) == 64:
                    event["origin"] = row["origin"]
                for key, field in (("analysis", "summary"), ("feedback", "value"), ("snapshot_analysis", "summary")):
                    value = row.get(key)
                    if (isinstance(value, dict) and isinstance(value.get(field), str)
                            and dt_util.parse_datetime(str(value.get("at", ""))) is not None
                            and (key != "feedback" or value[field] in FEEDBACK)
                            and (key != "snapshot_analysis" or isinstance(value.get("key"), str) and len(value["key"]) == 64)):
                        event[key] = deepcopy(value)
                self.items[event["id"]] = event
                if event["zones"]:
                    self._zoned_seen.add(event["camera"])
        if self._prune():
            self._save()
        self.configure(self.options)
    def _refresh_zones(self):
        if (self.tracking or self.options.get(CONF_CAMSEC_SENSORS)) and self._zone_task is None and not self._stopped:
            self._zone_task = self.hass.async_create_background_task(
                self._async_zoned(), "sentient frigate zones", eager_start=False)

    async def _async_zoned(self):
        """Read camera ownership from the same Frigate server used for evidence."""
        try:
            entry = topic_entry(self.hass, f"{frigate_prefix(self.hass)}/events", "events")
            url = (str(entry.data.get("url") or "").rstrip("/") if entry else
                   frigate_url(self.hass) if len(self.hass.config_entries.async_entries("frigate")) <= 1 else None)
            if not url:
                return
            async with asyncio.timeout(5):
                async with async_get_clientsession(self.hass).get(f"{url}/api/config") as response:
                    config = await response.json() if response.status == 200 else None
            cameras = config.get("cameras") if isinstance(config, dict) else None
            if self._stopped or not isinstance(cameras, dict):
                return
            zones = {}
            zoned = set()
            for name, cam in cameras.items():
                if isinstance(cam, dict) and isinstance(cam.get("zones"), dict) and cam["zones"]:
                    zoned.add(name)
                    for zone in cam["zones"]:
                        zones.setdefault(zone, set()).add(name)
            self._zoned = zoned
            self.live.know(cameras)
            if entry is not None:
                self._zone_entry = entry.entry_id
                self.hass.data.setdefault(FRIGATE_ZONES, {})[entry.entry_id] = zones
        except Exception:  # noqa: BLE001 - missing metadata leaves unverified associations unresolved
            return
        finally:
            if self._zone_task is asyncio.current_task():
                self._zone_task = None

    def hidden_zones(self, camera):
        return {z.split("/", 1)[1] for z in self.options.get(CONF_HIDDEN_ZONES) or []
                if isinstance(z, str) and "/" in z and z.split("/", 1)[0] == camera}

    def zoned(self, camera):
        _, frigate_name = self._frigate_camera(f"camera.{camera}")
        return frigate_name in self._zoned or camera in self._zoned_seen

    def in_scope(self, row):
        """Whether an event belongs on the list: in a zone that isn't hidden, unless the camera has no zones."""
        hidden = self.hidden_zones(row["camera"])
        zones = [z for z in row.get("zones") or [] if z not in hidden]
        if row.get("zones") and not zones:
            return False  # only ever in zones the household hid
        if self.options.get(CONF_EVENT_ZONES, "zones") == "all":
            return True
        return bool(zones) or not self.zoned(row["camera"])

    def configure(self, options):
        self.options = options
        self.live.configure(options)
        self.lingering.configure(options, running=not self._stopped)
        self.invalidate()
        if self._subscribing is not None:
            self._subscribing.cancel()
            self._subscribing = None
        if not self._stopped and (self.items or self.tracking or options.get(CONF_CAMSEC_SENSORS)) and self._retention_unsub is None:
            self._retention_unsub = async_track_time_interval(self.hass, self._expire, timedelta(hours=6))
        elif self._stopped and self._retention_unsub:
            self._retention_unsub()
            self._retention_unsub = None
        self._refresh_zones()
        if not self.tracking:
            if self._unsub:
                self._unsub()
                self._unsub = None
        elif self._unsub is None and self._subscribing is None and self.hass.config_entries.async_entries("mqtt"):
            self._subscribing = self.hass.async_create_background_task(self._subscribe(self.stamp()), "sentient security event evidence", eager_start=False)

    async def _subscribe(self, stamp):
        try:
            from homeassistant.components import mqtt
            if not await mqtt.async_wait_for_mqtt_client(self.hass) or not self.tracking or stamp != self.stamp():
                return
            unsub = await mqtt.async_subscribe(self.hass, f"{frigate_prefix(self.hass)}/events", self._message)
            if not self.tracking or stamp != self.stamp():
                unsub()
                return
            self._unsub = unsub
        except Exception as err:  # noqa: BLE001 - local REST matching remains available
            _LOGGER.debug("Security event subscription unavailable: %s", err)
        finally:
            if self._subscribing is asyncio.current_task():
                self._subscribing = None

    def async_stop(self):
        self._stopped = True
        self.live.stop()
        if self._zone_task is not None:
            self._zone_task.cancel()
            self._zone_task = None
        if self._zone_entry is not None:
            self.hass.data.get(FRIGATE_ZONES, {}).pop(self._zone_entry, None)
            self._zone_entry = None
        self.configure(self.options)

    def cameras(self):
        from .incidents import configured_cameras

        return {camera.removeprefix("camera.") for camera in configured_cameras(self.hass, self.options)}

    def _frigate_camera(self, entity_id):
        """Return the owning Frigate entry and its stable name for a registered camera."""
        entry = er.async_get(self.hass).async_get(entity_id)
        config_id = entry.config_entry_id if entry and entry.platform == "frigate" else None
        if config_id and entry.unique_id.startswith(prefix := f"{config_id}:camera:"):
            config_entry = self.hass.config_entries.async_get_entry(config_id)
            if config_entry and config_entry.domain == "frigate":
                return config_entry, entry.unique_id.removeprefix(prefix)
        return None, entity_id.removeprefix("camera.")

    def _event_camera(self, name, config_entry=None):
        if config_entry is None:
            url = frigate_url(self.hass)
            config_entry = next((e for e in self.hass.config_entries.async_entries("frigate")
                                 if str(e.data.get("url") or "").rstrip("/") == url), None)
        if config_entry:
            registry = er.async_get(self.hass)
            if entity_id := registry.async_get_entity_id("camera", "frigate", f"{config_entry.entry_id}:camera:{name}"):
                return entity_id.removeprefix("camera.")
        return name

    def _prune(self):
        before = set(self.items)
        cutoff = (dt_util.utcnow() - timedelta(days=7)).timestamp()
        rows = sorted((r for r in self.items.values() if r["start"] >= cutoff), key=lambda r: r["start"], reverse=True)[:MAX_EVENTS]
        self.items = {r["id"]: r for r in rows}
        removed = before - self.items.keys()
        if removed and (routes := getattr(getattr(self.runtime(), "incidents", None), "routes", None)) is not None:
            routes.remove_events(removed)
        return bool(removed)

    @callback
    def _expire(self, _now):
        if self._prune():
            self._save()
        self._refresh_zones()

    def _save(self):
        if len(self.items) > MAX_EVENTS:
            self._prune()
        self._store.async_delay_save(lambda: {"items": list(self.items.values())}, 30)  # Home Assistant writes pending saves at shutdown

    @callback
    def _message(self, message):
        if not self.tracking:
            self.lingering.clear()
            return self.live.clear()
        if getattr(message, "retain", False) is True:
            return  # a broker replay is not a fresh observation
        config = topic_entry(self.hass, getattr(message, "topic", None), "events")
        if len(self.hass.config_entries.async_entries("frigate")) > 1 and config is None:
            return
        try:
            payload = json.loads(message.payload)
        except (TypeError, ValueError):
            return
        if isinstance(payload, dict) and payload.get("type") in ("new", "update", "end"):
            after = payload.get("after")
            if len(self.hass.config_entries.async_entries("frigate")) > 1:
                if not isinstance(after, dict) or not isinstance(upstream := after.get("camera"), str):
                    return
                binding = camera_source(self.hass, self._event_camera(upstream, config))
                if not binding or binding[0] != config.entry_id or binding[2] != upstream:
                    return
            recorded = self.ingest(after, config)
            if len(self.hass.config_entries.async_entries("frigate")) <= 1 or recorded:
                self._place({**after, "false_positive": True} if recorded and self._rejected(recorded) else after,
                            payload["type"] == "end" or bool(recorded and recorded["end"] is not None), config)

    def _place(self, data, over, config_entry=None):
        """Pass on where somebody is, unless they are only where the household chose not to hear about people."""
        if not isinstance(data, dict) or data.get("label") != "person" or not safe_id(data.get("id")) or not safe_id(data.get("camera")):
            return
        camera = self._event_camera(data["camera"], config_entry)
        zones, now = ([z for z in data.get(key) or [] if isinstance(z, str)] if isinstance(data.get(key), list) else []
                      for key in ("entered_zones", "current_zones"))
        hidden = self.hidden_zones(camera)
        shown = self.in_scope({"camera": camera, "zones": zones}) and not (now and hidden.issuperset(now))
        self.live.take(data, camera, shown=shown, over=over)
        # In the household's zones now, not only earlier in the event: walking on to the path ends the time spent there.
        inside = set(now) - hidden
        near = shown and (bool(inside) or not self.zoned(camera) or self.options.get(CONF_EVENT_ZONES, "zones") == "all")
        self.lingering.take(data, camera, zones=inside, shown=near, size=self.live.sizes.get(data["camera"]), over=over)

    def ingest(self, data, config_entry=None):
        event = normal_event(data)
        if event:
            upstream = event["camera"]
            entries = self.hass.config_entries.async_entries("frigate")
            if config_entry is None and len(entries) > 1:
                return None  # an unqualified MQTT/clip event cannot identify one of several servers
            event["camera"] = self._event_camera(upstream, config_entry)
            binding = camera_source(self.hass, event["camera"])
            if binding and binding[2] == upstream and (config_entry is None or config_entry.entry_id == binding[0]):
                event["origin"] = origin(binding)
        if event and (existing := self.items.get(event["id"])) and (existing["camera"] != event["camera"] or existing["start"] != event["start"]):
            return None
        if not event or not self.tracking or event["camera"] not in self.cameras():
            return event
        previous = self.items.get(event["id"])
        if previous:
            if previous["camera"] != event["camera"] or previous["start"] != event["start"]:
                return None  # an ID may never be rebound to another event
            if previous.get("origin") and previous.get("origin") != event.get("origin"):
                return None  # even an identical id/time cannot be assigned to another origin
            if previous["end"] is not None and event["end"] is None:
                return deepcopy(previous)  # a late update must not reopen a finished event
            for key in ("alerts", "analysis", "feedback", "snapshot_analysis"):
                if key in previous:
                    event[key] = previous[key]
            for key in ("has_snapshot", "has_clip", "false_positive"):
                if key not in data and key in previous:
                    event[key] = previous[key]
            if any(previous.get(key) != event.get(key) for key in ("start", "end", "label", "zones", "has_snapshot", "origin")):
                event.pop("snapshot_analysis", None)
        if event["label"] in PARKABLE:
            changes = data.get("position_changes")
            moving = type(changes) in (int, float) and changes > 0
            motionless = data.get("motionless_count")
            still = data.get("stationary") is True or (
                changes == 0 and type(motionless) in (int, float) and motionless > 0
            )
            # Keep evidence of travel for this track even if it later parks.
            if moving or (previous or {}).get("vehicle_moved"):
                event["vehicle_moved"] = True
            elif still or ((previous or {}).get("parked") and data.get("stationary") is not False):
                event.update(parked=True, parked_confirmed=True)

        self.items[event["id"]] = event
        if event["zones"]:
            self._zoned_seen.add(event["camera"])
        self._save()
        rt = self.runtime()
        # A parked vehicle can appear as a new object before Frigate has enough samples.
        ready = event["label"] not in PARKABLE or event.get("vehicle_moved") or event["end"] is not None
        if ready and not self._rejected(event) and not event.get("parked") and self.in_scope(event) and self.on(CONF_EVENT_EVIDENCE) and getattr(rt, "incidents", None) is not None:
            rt.incidents.add(f"camera.{event['camera']}", f"Frigate reported {event['label']}", "event",
                             when=dt_util.utc_from_timestamp(event["start"]), event_id=event["id"])
        return deepcopy(event)

    async def async_event(self, camera, event_id):
        """Fetch this exact event, never the latest event in place of it."""
        camera = camera.removeprefix("camera.")
        if self._stopped or not safe_id(event_id) or not safe_id(camera):
            return None
        row = self.items.get(event_id)
        binding = camera_source(self.hass, camera)
        entries = self.hass.config_entries.async_entries("frigate")
        if entries and binding is None:
            return None
        if row and row["camera"] == camera and row["end"] is not None and (not entries or row.get("origin") == origin(binding)):
            return deepcopy(row)
        stamp = self.stamp()
        config_entry, frigate_name = self._frigate_camera(f"camera.{camera}")
        url = str(config_entry.data.get("url") or "").rstrip("/") if config_entry else frigate_url(self.hass)
        if not url:
            return deepcopy(row) if row and row["camera"] == camera else None
        try:
            async with asyncio.timeout(4):
                response = await async_get_clientsession(self.hass).get(f"{url}/api/events/{event_id}")
                data = await response.json() if response.status == 200 else None
        except Exception:  # noqa: BLE001 - absence of media cannot prove absence of a person
            return None
        if self._stopped or stamp != self.stamp() or camera_source(self.hass, camera) != binding:
            return None
        event = normal_event(data)
        if not event or event["id"] != event_id or event["camera"] != frigate_name:
            return None
        return self.ingest(data, config_entry)

    def _match_candidates(self, camera, moment, binding, source_required):
        return [r for r in self.items.values() if r["camera"] == camera and r["label"] == "person"
                and not self._rejected(r) and r["start"] <= moment + 2 and (r["end"] is None or r["end"] >= moment - 2)
                and r["start"] >= moment - 300 and (not source_required or r.get("origin") == origin(binding))]

    def match_current(self, camera, when, recorded):
        """A snapshot result may only describe the same uniquely matched, current source event."""
        if not self.on(CONF_EVENT_EVIDENCE):
            return False
        camera = camera.removeprefix("camera.")
        binding = camera_source(self.hass, camera)
        if not binding or recorded.get("origin") != origin(binding):
            return False
        found = self._match_candidates(camera, when.timestamp(), binding, True)
        return (len(found) == 1 and found[0].get("has_snapshot") is True
                and all(found[0].get(key) == recorded.get(key)
                        for key in ("id", "camera", "start", "origin")))

    async def async_match(self, camera, when):
        if not self.on(CONF_EVENT_EVIDENCE):
            return None
        camera = camera.removeprefix("camera.")
        stamp = self.stamp()
        moment = when.timestamp()
        binding = camera_source(self.hass, camera)
        entries = self.hass.config_entries.async_entries("frigate")
        if entries and not binding:
            return None

        def candidates():
            return self._match_candidates(camera, moment, binding, bool(entries))

        found = candidates()
        if not found:
            config_entry, frigate_name = self._frigate_camera(f"camera.{camera}")
            url = str(config_entry.data.get("url") or "").rstrip("/") if config_entry else frigate_url(self.hass)
        if not found and url:
            try:
                async with asyncio.timeout(3):
                    response = await async_get_clientsession(self.hass).get(f"{url}/api/events", params={
                        "cameras": frigate_name, "after": str(int(moment - 300)), "before": str(int(moment + 3)), "limit": "20"})
                    data = await response.json() if response.status == 200 else []
                if stamp != self.stamp() or not self.on(CONF_EVENT_EVIDENCE) or camera_source(self.hass, camera) != binding:
                    return None
                for event in data if isinstance(data, list) else []:
                    if isinstance(event, dict) and event.get("camera") == frigate_name:
                        self.ingest(event, config_entry)
            except Exception:  # noqa: BLE001 - an MQTT candidate may still arrive
                pass
            found = candidates()
        if not found and self._unsub is not None and stamp == self.stamp():
            # Occupancy may arrive before its tracked object. Keep the original camera and time window.
            await asyncio.sleep(1.5)
            found = candidates()
        return deepcopy(found[0]) if (len(found) == 1 and stamp == self.stamp() and self.on(CONF_EVENT_EVIDENCE)
                                        and camera_source(self.hass, camera) == binding) else None

    def alert(self, event_id, sensor, reason, text, incident_id):
        if not self.on(CONF_EVENT_EVIDENCE) or (row := self.items.get(event_id)) is None:
            return
        alert = {"time": dt_util.utcnow().isoformat(), "sensor": sensor, "reason": reason,
                 "text": text[:600], "incident_id": incident_id, "link": "Unique camera/time candidate; sensor does not supply an event ID."}
        alerts = row.setdefault("alerts", [])
        if not any(a["sensor"] == sensor and a["reason"] == reason for a in alerts):
            alerts.append(alert)
            row["alerts"] = alerts[-10:]
            self._save()

    def snapshot_lock(self, event_id: str) -> asyncio.Lock:
        return self._snapshot_locks.setdefault(event_id, asyncio.Lock())

    async def async_snapshot(self, row):
        """A bounded snapshot from this event ID, for AI enrichment only."""
        if not self.on(CONF_EVENT_EVIDENCE) or not safe_id(row.get("id")):
            return None
        stamp = self.stamp()
        binding = camera_source(self.hass, row["camera"])
        if self.hass.config_entries.async_entries("frigate") and (not binding or row.get("origin") != origin(binding)):
            return None
        config_entry, _ = self._frigate_camera(f"camera.{row['camera']}")
        if config_entry:
            url = str(config_entry.data.get("url") or "").rstrip("/")
        elif len(self.hass.config_entries.async_entries("frigate")) <= 1:
            url = frigate_url(self.hass)
        else:
            return None  # an unmapped camera must not fetch a snapshot from another Frigate instance
        local = (self.hass.config.media_dirs or {}).get("local")
        if not url or not local:
            return None
        try:
            async with asyncio.timeout(4):
                async with async_get_clientsession(self.hass).get(f"{url}/api/events/{row['id']}/snapshot.jpg") as response:
                    body = await read_media(response, 8 * 1024 * 1024) if response.status == 200 else None
            if not body or not body.startswith(b"\xff\xd8") or stamp != self.stamp() or not self.on(CONF_EVENT_EVIDENCE) or camera_source(self.hass, row["camera"]) != binding:
                return None
            name = f"security_event_{uuid.uuid4().hex}.jpg"
            path = Path(local) / "sentient" / name

            def write():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)

            await self.hass.async_add_executor_job(write)
            if stamp != self.stamp() or not self.on(CONF_EVENT_EVIDENCE) or camera_source(self.hass, row["camera"]) != binding:
                await self.hass.async_add_executor_job(lambda: path.unlink(missing_ok=True))
                return None
            return f"media-source://media_source/local/sentient/{name}", path
        except Exception:  # noqa: BLE001
            return None

    def analysis(self, event_id, camera, answer):
        row = self.items.get(event_id)
        if (not self.tracking or not row or row["camera"] != camera.removeprefix("camera.")
                or not isinstance(answer, dict) or not isinstance(answer.get("summary"), str)):
            return
        row["analysis"] = {"summary": answer["summary"][:1200], "status": "inferred",
                           "at": dt_util.utcnow().isoformat()}
        self._save()

    def snapshot_analysis(self, event_id, camera, summary, key):
        row = self.items.get(event_id)
        if (self.on(CONF_EVENT_EVIDENCE) and row and row["camera"] == camera.removeprefix("camera.")
                and row["end"] is not None and row.get("has_snapshot")):
            row["snapshot_analysis"] = {"summary": summary[:800], "status": "inferred",
                                        "key": key, "at": dt_util.utcnow().isoformat()}
            self._save()

    def feedback(self, event_id, value, also=()):
        """A correction on one event, or on every event of a visit (``also``)."""
        if not self.on(CONF_EVENT_FEEDBACK):
            return {"error": "Security event feedback is disabled"}
        self._prune()
        if value not in FEEDBACK or (row := self.items.get(event_id)) is None or row["camera"] not in self.cameras():
            return {"error": "Choose a retained event and a supported correction"}
        ids = [event_id] + [i for i in dict.fromkeys(also or ()) if i != event_id
                            and (other := self.items.get(i)) is not None and other["camera"] == row["camera"]]
        for i in ids:
            if value == "clear":
                self.items[i].pop("feedback", None)
            else:
                self.items[i]["feedback"] = {"value": value, "at": dt_util.utcnow().isoformat(),
                                             "source": "household correction; not independent verification"}
        self._save()
        routes = getattr(getattr(self.runtime(), "incidents", None), "routes", None)
        if routes is not None:
            routes.remove_events(ids)
        reviewed = self._review_incidents(ids, value)
        return {"event_id": event_id, "event_ids": ids, "feedback": row.get("feedback"),
                "incidents_reviewed": reviewed, "changed_detector_settings": False}

    def from_incident_review(self, incidents, incident_id, outcome):
        """An incident reviewed as nothing (or an animal) marks its camera events "not a person", so the zone
        suggestions learn from the incident cards too. Taking the review back takes back only those marks."""
        if not self.on(CONF_EVENT_FEEDBACK):
            return 0
        item = next((i for i in getattr(incidents, "items", []) if i.get("id") == incident_id), None)
        ids = [e["event_id"] for e in (item or {}).get("evidence") or [] if e.get("event_id") in self.items]
        marked = 0
        for event_id in dict.fromkeys(ids):
            row = self.items[event_id]
            given = row.get("feedback") or {}
            if outcome == "false_detection" and not given:
                row["feedback"] = {"value": "false_positive", "at": dt_util.utcnow().isoformat(), "via": "incident",
                                   "source": "household correction; not independent verification"}
                marked += 1
            elif outcome != "false_detection" and given.get("via") == "incident":
                row.pop("feedback", None)
                marked += 1
        if marked:
            self._save()
            if (routes := getattr(incidents, "routes", None)) is not None:
                routes.remove_events(ids)
        return marked

    def _review_incidents(self, ids, value):
        """"Not a person" is a reviewed false detection for an incident made only of these events.

        An incident with anything else in it (a door, another camera's sensor) isn't reviewed from here, and a
        review someone gave on the Mind tab is never replaced. Changing the answer takes back only reviews made here."""
        incidents = getattr(self.runtime(), "incidents", None)
        if incidents is None or not getattr(incidents, "enabled", False):
            return 0
        wanted = set(ids)
        done = 0
        for item in list(getattr(incidents, "items", None) or []):
            evidence = item.get("evidence") or []
            if not evidence or not all(e.get("event_id") in wanted for e in evidence):
                continue
            review = item.get("household_review")
            if review and review.get("via") != "event_feedback":
                continue
            if value in NOT_PERSON:
                if not (review and review.get("label") == "false_detection"):
                    incidents.review(item["id"], "false_detection", via="event_feedback")
                done += 1
            elif review:
                incidents.review(item["id"], "clear")
        return done

    def correction(self, event_id):
        row = self.items.get(event_id)
        if not self.on(CONF_EVENT_FEEDBACK) or not row or row["camera"] not in self.cameras():
            return None
        return deepcopy(row.get("feedback"))

    def _source_current(self, row):
        return not row.get("origin") or row["origin"] == origin(camera_source(self.hass, row["camera"]))

    def forensic_event(self, event_id, camera=None):
        """Read one retained, permitted event without fetching media or changing its review."""
        if not self.on(CONF_EVENT_EVIDENCE) or not safe_id(event_id):
            return None
        row = self.items.get(event_id)
        if (not row or row["camera"] not in self.cameras() or not self.in_scope(row)
                or row["start"] < (dt_util.utcnow() - timedelta(days=7)).timestamp()
                or (camera is not None and camera != f"camera.{row['camera']}")):
            return None
        # A renamed or replaced source must not recover a previous event by its ID alone.
        binding = camera_source(self.hass, row["camera"])
        if self.hass.config_entries.async_entries("frigate") and (
                not binding or not row.get("origin") or row["origin"] != origin(binding)):
            return None
        if not self._source_current(row):
            return None
        feedback = row.get("feedback") if self.on(CONF_EVENT_FEEDBACK) else None
        reviewed = (feedback or {}).get("value")
        detector = row.get("false_positive")
        return {"event_id": event_id, "camera": f"camera.{row['camera']}", "label": row["label"],
                "start": dt_util.utc_from_timestamp(row["start"]).isoformat(),
                "end": dt_util.utc_from_timestamp(row["end"]).isoformat() if row["end"] is not None else None,
                "detector_status": "rejected" if detector is True else "reported" if detector is False else "unknown",
                "review": reviewed if reviewed in FEEDBACK and reviewed != "clear" else None,
                "reviewed_at": feedback.get("at") if reviewed in FEEDBACK and reviewed != "clear" else None}

    def recent(self):
        if not self.tracking:
            return []
        self._prune()
        cameras = self.cameras()
        rows = [row for row in self.items.values() if row["camera"] in cameras and self.in_scope(row) and self._source_current(row)]
        # a parked bike re-found all day mustn't push real sightings off the list
        rows = [r for r in rows if not r.get("parked")] + [r for r in rows if r.get("parked")]
        return [self.describe(row) for row in rows[:12]]

    def visits(self, limit=12):
        """Events on one camera within a minute of each other, as one visit: what was seen, where, and when."""
        if not self.tracking:
            return []
        self._prune()
        cameras = self.cameras()
        rows = sorted((r for r in self.items.values() if r["camera"] in cameras and not r.get("parked")
                       and self.in_scope(r) and self._source_current(r)), key=lambda r: (r["camera"], r["start"]))
        groups = self._visit_groups(rows)
        groups.sort(key=lambda g: g[0]["start"], reverse=True)
        return [{**self._visit(g), "clips": self._clips(g)} for g in groups[:limit]]

    def _clips(self, rows):
        """The visit's clips in the order to play them. Frigate often splits somebody hanging around into several events,
        some at the same time: `last` is how many seconds at a clip's end the ones before it haven't shown."""
        label = "person" if any(r["label"] == "person" for r in rows) else rows[0]["label"]
        clips, covered = [], 0
        for row in sorted((r for r in rows if r["label"] == label and r["end"]), key=lambda r: (r["start"], -r["end"])):
            if row["end"] > covered and (clip := self.describe(row)["clip"]):
                clips.append({"clip": clip, **({"last": round(row["end"] - covered, 1)} if covered > row["start"] else {})})
                covered = row["end"]
        return clips

    @staticmethod
    def _rejected(row):
        """A detector rejection or household correction is not positive evidence. Keep the raw row for review."""
        return (row.get("false_positive") is True or
                (row.get("label") == "person" and (row.get("feedback") or {}).get("value") in NOT_PERSON))

    def activity(self, camera, since, limit=MOST_VISITS_READ, label=None, *, before=None):
        """Retained detections on one camera since a time, most recent visits first."""
        cutoff = (dt_util.utcnow() - timedelta(days=7)).timestamp()
        rows = (r for r in self.items.values() if r["camera"] == camera and not r.get("parked") and self._source_current(r)
                and not self._rejected(r) and r["start"] >= cutoff
                and (since <= r["start"] < before if before is not None else (r["end"] or r["start"]) >= since)
                and (label is None or r["label"].casefold() == label)
                and (not r.get("zones") or set(r["zones"]) - self.hidden_zones(camera)))
        return self._activity_visits(rows, limit, before=before)

    def _activity_visits(self, rows, limit=MOST_VISITS_READ, *, before=None):
        # An event end beyond the requested window cannot establish completion or join
        # later detections to this track. Preserve the original stored record unchanged.
        if before is not None:
            rows = ({**row, "end": None} if row["end"] is not None and row["end"] > before else row for row in rows)
        groups = self._visit_groups(sorted(rows, key=lambda r: r["start"]))
        return [self._visit(g) for g in reversed(groups[-limit:])] if limit else []

    @staticmethod
    def _visit_groups(rows):
        groups = []
        end = 0
        for row in rows:
            boundary = row["end"] or row["start"]
            if groups and groups[-1][0]["camera"] == row["camera"] and row["start"] <= end + VISIT_GAP:
                groups[-1].append(row)
                end = max(end, boundary)
            else:
                groups.append([row])
                end = boundary
        return groups

    async def async_activity(self, camera, since, label, *, before=None):
        """Use retained detections, or check Frigate directly before reporting an empty record."""
        if visits := self.activity(camera.removeprefix("camera."), since, label=label, before=before):
            return visits, "Sentient's retained Frigate events"

        fetched = await self._async_activity_rows(camera, since, label, before=before)
        if fetched is None:
            return None, None
        rows, total, _, _ = fetched
        # A filtered-only result doesn't prove the period had no detections.
        if total and not rows:
            return None, None
        return self._activity_visits(rows, before=before), "Frigate event history"

    async def async_activity_count(self, camera, since, label, *, before):
        """Count exact Frigate event IDs; retained visit summaries cannot establish totals."""
        fetched = await self._async_activity_rows(camera, since, label, before=before)
        if fetched is None:
            return None
        rows, total, excluded, hidden_omission = fetched
        starts = {}
        for row in rows:
            if row["id"] in starts and starts[row["id"]] != row["start"]:
                return None  # a conflicting ID cannot substantiate a count
            starts[row["id"]] = row["start"]
        count = len(set(starts) - excluded)
        if total and not count:
            return None  # filtered-only/edge-only result does not establish absence
        return count, total < 100 and not hidden_omission

    async def _async_activity_rows(self, camera, since, label, *, before):
        """One bounded metadata read, preserving source and correction identity."""
        def source():
            config_entry, name = self._frigate_camera(camera)
            if not config_entry or not safe_id(name):
                return None
            url = str(config_entry.data.get("url") or "").rstrip("/")
            exact = (config_entry.entry_id, url, name)
            return exact if camera_source(self.hass, camera) == exact else None

        binding = source()
        if binding is None:
            return None
        _, url, name = binding
        stamp = self.stamp()
        params = {"cameras": name, "after": str(int(since) - (1 if before is not None else 0)), "limit": "100", "include_thumbnails": "0"}
        if before is not None:
            params["before"] = str(ceil(before))
        if label:
            params["labels"] = label
        try:
            async with asyncio.timeout(4):
                async with async_get_clientsession(self.hass).get(f"{url}/api/events", params=params) as response:
                    data = await response.json() if response.status == 200 else None
        except Exception:  # noqa: BLE001 - timeout, provider or payload error
            return None
        if not isinstance(data, list) or len(data) > 100 or stamp != self.stamp() or source() != binding:
            return None  # even an empty response cannot establish absence on a replacement source
        source_origin = origin(binding)
        rows = []
        excluded = set()
        hidden_omission = False
        seen_starts = {}
        for raw in data:
            event = normal_event(raw)
            if not event or event["camera"] != name or (label and event["label"].casefold() != label):
                return None  # never treat a malformed or mismatched response as an empty record
            if event["id"] in seen_starts and seen_starts[event["id"]] != event["start"]:
                return None  # conflicting starts for one source ID are not a verified record
            seen_starts[event["id"]] = event["start"]
            if before is not None:
                if not since <= event["start"] < before:
                    continue
            elif (event["end"] or event["start"]) < since:
                continue
            if event.get("zones") and not set(event["zones"]) - self.hidden_zones(camera.removeprefix("camera.")):
                hidden_omission = True
                excluded.add(event["id"])
                continue
            # Apply a correction only to the same source, camera, ID and start.
            # A later REST read must not silently resurrect corrected evidence.
            previous = self.items.get(event["id"])
            if (previous and previous["camera"] == camera.removeprefix("camera.")
                    and previous["start"] == event["start"] and previous.get("origin") == source_origin):
                if previous.get("feedback"):
                    event["feedback"] = previous["feedback"]
                if "false_positive" not in event and previous.get("false_positive") is True:
                    event["false_positive"] = True
            if self._rejected(event):
                excluded.add(event["id"])
                continue
            rows.append({**event, "camera": camera.removeprefix("camera."), "origin": source_origin})
        # A duplicate positive row cannot override a rejection or hidden-zone row.
        return [row for row in rows if row["id"] not in excluded], len(data), excluded, hidden_omission

    def _visit(self, rows):
        hidden = self.hidden_zones(rows[0]["camera"])
        best = next((r for r in rows if r["label"] == "person" and r.get("has_snapshot")), None) or next(
            (r for r in rows if r.get("has_snapshot")), rows[0])
        shown = self.describe(best)
        described = next((r for r in rows if r.get("analysis") or r.get("snapshot_analysis")), None)
        ends = [r["end"] for r in rows]
        given = [r["feedback"] for r in rows if r.get("feedback")] if self.on(CONF_EVENT_FEEDBACK) else []
        return {
            "id": rows[0]["id"], "ids": [r["id"] for r in rows], "camera": rows[0]["camera"],
            "start": rows[0]["start"], "end": None if None in ends else max(ends),
            "labels": list(dict.fromkeys(r["label"] for r in rows)),
            "zones": list(dict.fromkeys(z for r in rows for z in r.get("zones") or [] if z not in hidden)),
            "snapshot": shown["snapshot"], "clip": shown["clip"],
            "snapshot_event_id": best["id"] if shown["snapshot"] else None,
            "analysis": self.describe(described).get("analysis") if described else None,
            "description_event_id": described["id"] if described else None,
            "alerts": [a for r in rows for a in r.get("alerts") or []][-10:],
            "feedback": max(given, key=lambda f: f.get("at", "")) if given else None,
            "limits": "Events close together on one camera are shown as one visit; that doesn't prove it was one person.",
        }

    def feedback_summary(self):
        if not self.on(CONF_EVENT_FEEDBACK):
            return []
        self._prune()
        cameras = {}
        configured = self.cameras()
        for row in self.items.values():
            feedback = row.get("feedback", {}).get("value")
            if feedback not in FEEDBACK or feedback == "clear" or row["camera"] not in configured:
                continue
            counts = cameras.setdefault(row["camera"], {"camera": row["camera"], "reviewed": 0,
                "useful": 0, "not_useful": 0, "false_positive": 0, "cat": 0, "person_corrections": 0})
            counts[feedback] += 1
            counts["reviewed"] += 1
            if row["label"] == "person" and feedback in ("cat", "false_positive"):
                counts["person_corrections"] += 1
        zones = {}
        for row in self.items.values():
            if (row.get("feedback") or {}).get("value") in NOT_PERSON and row["label"] == "person" and row["camera"] in configured:
                hidden = self.hidden_zones(row["camera"])
                for zone in row.get("zones") or []:
                    if zone not in hidden:
                        zones[(row["camera"], zone)] = zones.get((row["camera"], zone), 0) + 1
        for counts in cameras.values():
            counts["suggestion"] = ("Review person-detection zones and confidence for this camera. No detector settings have been changed."
                                    if counts["person_corrections"] >= 3 else None)
            counts["limits"] = "Only reviewed events are counted; this is not a measured false-positive rate."
            counts["zones"] = [{"zone": zone, "not_a_person": n} for (camera, zone), n in sorted(zones.items())
                               if camera == counts["camera"] and n >= HIDE_ZONE_AFTER]
        return list(cameras.values())

    def describe(self, row):
        out = deepcopy(row)
        out.pop("origin", None)
        snapshot = out.pop("snapshot_analysis", None)
        if snapshot and not out.get("analysis"):
            out["analysis"] = {k: v for k, v in snapshot.items() if k != "key"}
        if not self.on(CONF_EVENT_FEEDBACK):
            out.pop("feedback", None)
        unique = len(self.hass.config_entries.async_entries("frigate")) <= 1 and self._source_current(row)
        out["snapshot"] = f"/api/frigate/notifications/{row['id']}/thumbnail.jpg" if unique and self.on(CONF_EVENT_EVIDENCE) and row.get("has_snapshot") else None
        out["clip"] = f"/api/frigate/notifications/{row['id']}/clip.mp4" if unique and self.on(CONF_EVENT_EVIDENCE) and row.get("has_clip") else None
        out["limits"] = "Frigate detection and AI inference may be wrong. Nearby camera events do not establish one person's identity or route."
        return out

    def focus(self, owner, event_id=None):
        if not owner or not self.on(CONF_EVENT_CONTEXT):
            return None
        now = dt_util.utcnow()
        self._focus = {k: v for k, v in self._focus.items() if now - v[1] < timedelta(minutes=5) and v[2] == self.stamp()}
        if event_id is not None:
            if len(self._focus) >= 100:
                self._focus.pop(next(iter(self._focus)))
            self._focus[owner] = (event_id, now, self.stamp())
        return self._focus.get(owner, (None,))[0]

    def forget(self, since, until: float | None = None):
        """Forget incidents in an interval; recovery must preserve later events."""
        self.invalidate()

        def outside(value):
            when = dt_util.parse_datetime(str(value or ""))
            return (when is not None and
                    (dt_util.as_utc(when) < since or
                     (until is not None and dt_util.as_utc(when).timestamp() > until)))

        def keep(row):
            start = dt_util.utc_from_timestamp(row["start"])
            return (outside(start) and
                    all(outside(a.get("time")) for a in row.get("alerts", [])) and
                    (not row.get("feedback") or outside(row["feedback"].get("at"))) and
                    (not row.get("analysis") or outside(row["analysis"].get("at"))) and
                    (not row.get("snapshot_analysis") or outside(row["snapshot_analysis"].get("at"))))

        previous_count = len(self.items)
        self.items = {key: row for key, row in self.items.items() if keep(row)}
        self._save()
        return previous_count - len(self.items)
