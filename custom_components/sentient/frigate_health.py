"""Passive Frigate telemetry for configured Sentient security cameras."""
from __future__ import annotations

from datetime import timedelta
import json
import logging

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .clipwatch import frigate_prefix
from .incidents import configured_cameras
from .numeric import finite_float
from .security_events import normal_event

CONF_FRIGATE_HEALTH = "frigate_pipeline_health"
STALE_AFTER = timedelta(minutes=3)
_LOGGER = logging.getLogger(__name__)


def camera_rates_ready(rows):
    """A complete, healthy camera report; an unknown or stalled camera is not spare capacity."""
    if not isinstance(rows, dict) or not rows:
        return False
    for row in rows.values():
        if not isinstance(row, dict):
            return False
        fields = [row.get(key) for key in ("camera_fps", "process_fps", "skipped_fps")]
        if any(type(value) is bool for value in fields):
            return False
        camera, processed, skipped = (finite_float(value) for value in fields)
        if (camera is None or processed is None or skipped is None or camera <= 0
                or processed < camera * 0.8 or not 0 <= skipped <= 0.5):
            return False
    return True


class FrigateHealth:
    def __init__(self, hass, options):
        self.hass = hass
        self.options = options
        self._subscriptions = []
        self._subscribing = None
        self._generation = 0
        self.availability = None
        self.stats_at = None
        self.stats = {}
        self._load_stats = {}
        self.events = {}
        self._mqtt_use_source = None
        self._mqtt_use = {}
        self._mqtt_known = set()
        self._mqtt_available = None

    @callback
    def async_stop(self):
        self._generation += 1
        if self._subscribing is not None:
            self._subscribing.cancel()
            self._subscribing = None
        for unsubscribe in self._subscriptions:
            unsubscribe()
        self._subscriptions.clear()
        self.availability = self.stats_at = None
        self.stats.clear()
        self._load_stats.clear()
        self.events.clear()
        self._mqtt_use_source = None
        self._mqtt_use.clear()
        self._mqtt_known.clear()
        self._mqtt_available = None

    @callback
    def configure(self, options):
        enabled = options.get(CONF_FRIGATE_HEALTH)
        if enabled and (self._subscriptions or self._subscribing):
            self.options = options
            return
        self.async_stop()
        self.options = options
        if enabled and self.hass.config_entries.async_entries("mqtt"):
            self._subscribing = self.hass.async_create_background_task(
                self._subscribe(self._generation), "sentient frigate pipeline health", eager_start=False
            )

    async def _subscribe(self, stamp):
        import asyncio

        from homeassistant.components import mqtt

        prefix = frigate_prefix(self.hass)

        @callback
        def received(message):
            if stamp == self._generation:
                self._received(message, message.topic.removeprefix(f"{prefix}/"))

        try:
            if not await mqtt.async_wait_for_mqtt_client(self.hass) or stamp != self._generation:
                return
            for suffix in ("available", "stats", "events"):
                unsubscribe = await mqtt.async_subscribe(self.hass, f"{prefix}/{suffix}", received)
                if stamp != self._generation:
                    unsubscribe()
                    return
                self._subscriptions.append(unsubscribe)
        except Exception as err:  # noqa: BLE001 - optional telemetry must never stop setup
            if stamp == self._generation:
                for unsubscribe in self._subscriptions:
                    unsubscribe()
                self._subscriptions.clear()
            _LOGGER.debug("Frigate health subscriptions unavailable: %s", err)
        finally:
            if self._subscribing is asyncio.current_task():
                self._subscribing = None

    def _mqtt_only_source(self):
        """An active MQTT subscription with no HA Frigate entry, not a retained broker claim."""
        if (not self.options.get(CONF_FRIGATE_HEALTH) or not self._subscriptions
                or self.hass.config_entries.async_entries("frigate")):
            return None
        entries = self.hass.config_entries.async_entries("mqtt", include_ignore=False, include_disabled=False)
        if len(entries) != 1:
            return None
        entry = entries[0]
        # Do not retain broker credentials or configuration values. An updated
        # or replaced config invalidates prior testimony from that source.
        return (entry.entry_id, entry.modified_at, id(entry.data), id(entry.options), frigate_prefix(self.hass))

    def _mqtt_message_source(self, message, topic):
        source = self._mqtt_only_source()
        if source is None or getattr(message, "topic", None) != f"{source[-1]}/{topic}":
            return None
        if source != self._mqtt_use_source:
            self._mqtt_use_source = source
            self._mqtt_use.clear()
            self._mqtt_known.clear()
            self._mqtt_available = None
        return source

    def _note_mqtt_use(self, camera, occurred):
        # Only currently configured, real camera entities establish use of this
        # feed. Unrelated or stale topics from a previous setup are not proof.
        if self.hass.states.get(camera) is not None:
            self._mqtt_known.add(camera)
            self._mqtt_use[camera] = max(self._mqtt_use.get(camera, occurred), occurred)
            if self._mqtt_available is not None and occurred >= self._mqtt_available[0]:
                self._mqtt_available = None  # newer positive telemetry contradicts an earlier outage report

    def mqtt_only_in_use(self):
        """A previously proven feed on this same active source, even if its telemetry goes stale.

        This is for the background resource guard, not an assertion that an
        offline camera is necessarily faulty. Never latch a retained claim.
        """
        source = self._mqtt_only_source()
        if source is None or source != self._mqtt_use_source:
            return False
        configured = configured_cameras(self.hass, self.options)
        return any(camera in configured and self.hass.states.get(camera) is not None for camera in self._mqtt_known)

    def mqtt_only_availability(self, now=None):
        """None without fresh positive same-source evidence; never infer a camera outage."""
        source = self._mqtt_only_source()
        if source is None or source != self._mqtt_use_source:
            return None
        now = now or dt_util.utcnow()
        configured = configured_cameras(self.hass, self.options)
        live = [stamp for camera, stamp in self._mqtt_use.items() if camera in configured
                and self.hass.states.get(camera) is not None and timedelta(0) <= now - stamp <= STALE_AFTER]
        if not live:
            return None
        if self._mqtt_available is not None:
            reported, value = self._mqtt_available
            if max(live) <= reported and timedelta(0) <= now - reported <= STALE_AFTER:
                if value in ("offline", "stopped"):
                    return value
        return "unknown"  # proven feed use, not proof of current recording or availability

    @callback
    def _received(self, message, topic):
        source = self._mqtt_message_source(message, topic)
        if topic == "available":
            if message.payload in ("online", "offline", "stopped"):
                if source is not None:
                    self._mqtt_available = None if getattr(message, "retain", True) else (dt_util.utcnow(), message.payload)
                self.availability = message.payload
                if self.availability != "online":
                    self.stats_at = None
                    self.stats.clear()
                    self._load_stats.clear()
            return
        if message.retain:
            return
        if topic == "stats":
            self._load_stats = {}
        try:
            data = json.loads(message.payload)
        except (TypeError, ValueError):
            return
        if not isinstance(data, dict):
            return
        cameras = configured_cameras(self.hass, self.options)
        now = dt_util.utcnow()
        if source is not None:
            self._mqtt_known.intersection_update(cameras)
            self._mqtt_use = {camera: stamp for camera, stamp in self._mqtt_use.items()
                              if camera in cameras and timedelta(0) <= now - stamp <= STALE_AFTER}
        if topic == "stats" and isinstance(data.get("cameras"), dict):
            self.stats = {}
            if len(message.payload) <= 524288:
                self._load_stats = {key: data.get(key) for key in ("cameras", "service", "cpu_usages", "gpu_usages")}
            for eid in cameras:
                values = data["cameras"].get(eid.removeprefix("camera."))
                if isinstance(values, dict):
                    self.stats[eid] = {key: rate for key in ("camera_fps", "process_fps", "detection_fps", "skipped_fps")
                                       if (rate := finite_float(values.get(key))) is not None and rate >= 0}
                    if (source is not None and type(values.get("camera_fps")) in (int, float)
                            and type(values.get("process_fps")) in (int, float)
                            and self.stats[eid].get("camera_fps", 0) > 0 and self.stats[eid].get("process_fps", 0) > 0):
                        self._note_mqtt_use(eid, now)
            self.stats_at = now
        elif topic == "events" and data.get("type") in ("new", "update", "end"):
            if (event := normal_event(data.get("after"))) and (eid := f"camera.{event['camera']}") in cameras:
                self.events[eid] = now
                occurred = dt_util.utc_from_timestamp(event["end"] or event["start"])
                if (source is not None and data["after"].get("false_positive") is not True
                        and timedelta(0) <= now - occurred <= STALE_AFTER):
                    self._note_mqtt_use(eid, occurred)

    def load_reading(self):
        """The slowest camera and the highest load in Frigate's last figures."""
        try:
            stats = self._load_stats
            loads = [stats["cpu_usages"]["frigate.full_system"]["cpu"], *(row["gpu"] for row in stats["gpu_usages"].values())]
            loads = [finite_float(str(value).removesuffix("%")) for value in loads]
            if any(value is None or value < 0 for value in loads):
                return None
            cameras = stats["cameras"]
            # Camera monitoring on the dashboard is deliberately scoped, but
            # model dispatch shares resources with *every* Frigate camera.
            return {"at": self.stats_at, "process": min(float(row["process_fps"]) for row in cameras.values()),
                    "load": max(loads), "all_camera_rates_ready": camera_rates_ready(cameras)}
        except (KeyError, TypeError, ValueError, AttributeError):
            return None

    def stats_fresh(self, now=None):
        now = now or dt_util.utcnow()
        return bool(self.availability not in ("offline", "stopped") and self.stats_at
                    and timedelta(0) <= now - self.stats_at <= STALE_AFTER)

    def pipeline_availability(self, now=None):
        if self.availability == "online" and not self.stats_fresh(now):
            return "unknown"
        return self.availability or "unknown"

    def report(self, user):
        if not self.options.get(CONF_FRIGATE_HEALTH):
            return {"enabled": False}
        now = dt_util.utcnow()
        fresh = self.stats_fresh(now)
        cameras = []
        for eid in sorted(configured_cameras(self.hass, self.options)):
            if not user.permissions.check_entity(eid, POLICY_READ):
                continue
            state = self.hass.states.get(eid)
            values = self.stats.get(eid, {}) if fresh else {}
            zero = values.get("camera_fps") == 0 or values.get("process_fps") == 0
            event = self.events.get(eid)
            cameras.append({"camera": eid, "name": state.name if state else eid,
                            "ha_report": state.state if state and not state.attributes.get("restored") else "unknown",
                            "processing": "zero_rate" if zero else "reporting" if values.get("process_fps") else "unknown",
                            "last_event_received": event.isoformat() if event else None, **values})
        return {"enabled": True, "availability": self.pipeline_availability(now),
                "last_reported_availability": self.availability,
                "stats_fresh": fresh, "stats_at": self.stats_at.isoformat() if self.stats_at else None, "cameras": cameras}
