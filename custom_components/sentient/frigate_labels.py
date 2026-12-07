"""Current labels from Frigate's tracked-object snapshots, never recognition guesses."""
from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
import json
import logging
import re
from typing import Any

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import EVENT_MODE_CHANGED
from .numeric import finite_float

CONF_FRIGATE_LABELS = "frigate_live_labels"
FRESH_SECONDS = 180
FUTURE_SECONDS = 5
MAX_TRACKS = 256
MAX_PAYLOAD = 64_000
_VEHICLES = frozenset(("car", "truck", "bus", "motorcycle", "van"))
_PREFIX = re.compile(r"[A-Za-z0-9_./-]{1,160}\Z")
_LOGGER = logging.getLogger(__name__)


def _text(value, limit):
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    if not value or len(value) > limit or not value.isprintable():
        return None
    return value


def frigate_sources(hass: HomeAssistant) -> dict[str, str]:
    """Map a uniquely configured MQTT prefix to its loaded HA Frigate config entry."""
    sources = {}
    frigate_data = hass.data.get("frigate") or {}
    for entry in hass.config_entries.async_loaded_entries("frigate"):
        data = frigate_data.get(entry.entry_id) or {}
        config = data.get("config") or {}
        mqtt_config = config.get("mqtt") or {}
        if mqtt_config.get("enabled") is False:
            continue
        # The Frigate HA integration stores the actual server prefix in runtime config.
        value = mqtt_config.get("topic_prefix") or entry.options.get("mqtt_topic_prefix") or entry.data.get("topic_prefix")
        if isinstance(value, str) and _PREFIX.fullmatch(value) and not value.startswith(("/", "$")) and not value.endswith("/"):
            sources[entry.entry_id] = value
    counts = Counter(sources.values())
    return {prefix: entry for entry, prefix in sources.items() if counts[prefix] == 1}


def _frigate_camera(hass: HomeAssistant, entity_id: str):
    """Resolve by registry identity; never infer a Frigate camera from its friendly name."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None or entry.disabled_by is not None or entry.platform != "frigate" or entry.domain != "camera":
        return None
    _, separator, name = entry.unique_id.partition(":camera:")
    if not separator or not name:
        return None
    return entry.config_entry_id, name


@dataclass
class _Track:
    frame: float
    kind: str
    label: str | None
    plate: str | None


class FrigateLabels:
    """A small in-memory set of recently active, independently identified tracks."""

    def __init__(self, hass: HomeAssistant, is_guest: Callable[[], bool]) -> None:
        self.hass = hass
        self._is_guest = is_guest
        self.options: dict[str, Any] = {}
        self._sources: dict[str, str] = {}
        self._tracks: dict[tuple[str, str, str], _Track] = {}
        self._finished: dict[tuple[str, str, str], float] = {}
        self._online: dict[str, bool] = {}
        self._cutoff = float("-inf")
        self._source_cutoff: dict[str, float] = {}
        self._unsubs: list[Callable[[], None]] = []
        self._watchers: list[Callable[[], None]] = []
        self._subscribing: asyncio.Task | None = None
        self._generation = 0

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_FRIGATE_LABELS))

    @callback
    def configure(self, options: dict[str, Any]) -> None:
        self.options = options
        if not self.enabled:
            self.async_stop()
            return
        if not self._watchers:
            self._watchers = [
                async_dispatcher_connect(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._entry_changed),
                self.hass.bus.async_listen(EVENT_MODE_CHANGED, self._mode_changed),
                async_track_time_interval(self.hass, self._expire, timedelta(seconds=30)),
            ]
        self._refresh_sources()

    @callback
    def _entry_changed(self, _change, entry) -> None:
        if entry.domain in ("mqtt", "frigate"):
            self._refresh_sources()

    @callback
    def _mode_changed(self, event) -> None:
        if "guest_mode" in event.data:
            self.clear()

    @callback
    def _refresh_sources(self) -> None:
        sources = frigate_sources(self.hass) if self.hass.config_entries.async_entries("mqtt") else {}
        if sources == self._sources and (not sources or self._unsubs or self._subscribing):
            return
        self._reset_sources()
        self._sources = sources
        if sources:
            self._subscribing = self.hass.async_create_background_task(
                self._subscribe(self._generation, sources), "sentient Frigate live labels", eager_start=False,
            )

    @callback
    def _reset_sources(self) -> None:
        self._generation += 1
        if self._subscribing is not None:
            self._subscribing.cancel()
            self._subscribing = None
        while self._unsubs:
            self._unsubs.pop()()
        self._sources = {}
        self._online.clear()
        self._source_cutoff.clear()
        self.clear()

    @callback
    def async_stop(self) -> None:
        self._reset_sources()
        while self._watchers:
            self._watchers.pop()()

    async def _subscribe(self, generation: int, sources: dict[str, str]) -> None:
        from homeassistant.components import mqtt

        @callback
        def broker_changed(_connected):
            if generation == self._generation:
                self._online.clear()
                self.clear()

        try:
            if not await mqtt.async_wait_for_mqtt_client(self.hass) or generation != self._generation:
                return
            self._unsubs.append(mqtt.async_subscribe_connection_status(self.hass, broker_changed))
            for prefix, source in sources.items():
                def bind(topic_source, topic_suffix):
                    @callback
                    def receive(message):
                        if generation == self._generation:
                            self._receive(topic_source, topic_suffix, message.payload, message.retain)
                    return receive

                for suffix in ("available", "events"):
                    unsub = await mqtt.async_subscribe(self.hass, f"{prefix}/{suffix}", bind(source, suffix))
                    if generation != self._generation:
                        unsub()
                        return
                    self._unsubs.append(unsub)
        except Exception as err:  # noqa: BLE001 - optional observer must not break Sentient
            if generation == self._generation:
                while self._unsubs:
                    self._unsubs.pop()()
            _LOGGER.debug("Frigate live labels subscriptions unavailable: %s", type(err).__name__)
        finally:
            if self._subscribing is asyncio.current_task():
                self._subscribing = None

    @callback
    def clear(self) -> int:
        count = len(self._tracks)
        self._tracks.clear()
        self._finished.clear()
        self._cutoff = dt_util.utcnow().timestamp()
        return count

    @callback
    def _expire(self, now) -> None:
        cutoff = now.timestamp() - FRESH_SECONDS
        for key in [k for k, track in self._tracks.items() if track.frame <= cutoff]:
            self._tracks.pop(key)
        for key in [k for k, ended in self._finished.items() if ended <= cutoff]:
            self._finished.pop(key)

    @callback
    def _receive(self, source: str, suffix: str, payload: str, retained: bool = False) -> None:
        if not self.enabled or self._is_guest():
            return
        now = dt_util.utcnow()
        timestamp = now.timestamp()
        self._expire(now)
        if suffix == "available":
            if payload not in ("online", "offline", "stopped"):
                return
            self._online[source] = payload == "online"
            # A non-retained reconnect, or loss of a source, invalidates only its own tracks.
            if not retained or payload != "online":
                for key in [k for k in self._tracks if k[0] == source]:
                    self._tracks.pop(key)
                self._source_cutoff[source] = timestamp
            return
        if suffix != "events" or retained or self._online.get(source) is False:
            return
        if not isinstance(payload, str) or len(payload) > MAX_PAYLOAD:
            return
        try:
            data = json.loads(payload)
        except (ValueError, RecursionError):
            return
        if not isinstance(data, dict) or data.get("type") not in ("new", "update", "end"):
            return
        after = data.get("after")
        if not isinstance(after, dict):
            return
        camera, track_id = _text(after.get("camera"), 120), _text(after.get("id"), 120)
        if not camera or not track_id or camera != after["camera"] or track_id != after["id"]:
            return
        key = (source, camera, track_id)
        frame = finite_float(after.get("frame_time"))
        is_end = data["type"] == "end" or after.get("end_time") is not None
        # A parked vehicle's last processed frame can predate the end notification.
        stamp = (finite_float(after.get("end_time")) or frame) if is_end else frame
        if (stamp is None or stamp > timestamp + FUTURE_SECONDS
                or stamp <= max(timestamp - FRESH_SECONDS, self._cutoff, self._source_cutoff.get(source, float("-inf")))):
            return
        if is_end:
            self._tracks.pop(key, None)
            self._finished[key] = timestamp
            if len(self._finished) > MAX_TRACKS:
                self._finished.pop(next(iter(self._finished)))
            return
        if frame is None or key in self._finished or after.get("false_positive") is not False:
            return
        kind = _text(after.get("label"), 64)
        if kind is None:
            return
        old = self._tracks.get(key)
        if old and (frame < old.frame or kind != old.kind):
            return
        label = after.get("sub_label")
        if isinstance(label, list) and len(label) == 2:  # current tracked-object form: [label, score]
            label = label[0]
        label = _text(label, 96)
        plate = _text(after.get("recognized_license_plate"), 32) if kind in _VEHICLES else None
        # Frigate can publish enrichment for the exact same frame. Fill missing fields,
        # but don't replace existing values or extend freshness for an equal-frame replay.
        if old and frame == old.frame:
            old.label = old.label or label
            old.plate = old.plate or plate
            return
        # An ordinary tracking update without enrichment must not erase a previously accepted label.
        self._tracks[key] = _Track(frame, kind, label or (old.label if old else None),
                                   plate or (old.plate if old else None))
        if len(self._tracks) > MAX_TRACKS:
            self._tracks.pop(min(self._tracks, key=lambda track: self._tracks[track].frame))

    def report(self, user) -> dict[str, Any]:
        """Local, explicit administrator view; not a detection history or an AI input."""
        if not self.enabled or self._is_guest() or not user.is_admin or not user.is_active:
            return {"enabled": False}
        self._expire(dt_util.utcnow())
        live_sources = set(frigate_sources(self.hass).values()) & set(self._sources.values())
        omitted = set(self.options.get("ignore_cameras") or ())
        out = []
        for state in self.hass.states.async_all("camera"):
            if state.entity_id in omitted or state.state in ("unknown", "unavailable") or state.attributes.get("restored"):
                continue
            identity = _frigate_camera(self.hass, state.entity_id)
            if identity is None or identity[0] not in live_sources:
                continue
            try:
                if not (user.permissions.check_entity(state.entity_id, POLICY_READ)
                        and async_should_expose(self.hass, "conversation", state.entity_id)):
                    continue
            except (KeyError, ValueError, RuntimeError):
                continue
            matches = sorted((track for key, track in self._tracks.items() if key[:2] == identity),
                             key=lambda track: track.frame, reverse=True)
            out.append({"camera": state.entity_id, "name": state.name,
                        "tracks": [{"kind": track.kind, "label": track.label, "plate": track.plate, "frame": track.frame}
                                   for track in matches if track.label or track.plate]})
        return {"enabled": True, "cameras": out}
