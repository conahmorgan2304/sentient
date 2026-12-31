"""House health: what's offline, what's running flat, what wants updating.

A local check every few minutes — no AI. Devices are reported as a whole
("Hallway tablet is offline") rather than entity by entity, and only once
every one of their entities has been unavailable for a while, so a brief
blip doesn't count.
"""

from __future__ import annotations

import re
import hashlib
from datetime import datetime, timedelta
from typing import Any, Callable

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_state_report_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY_THRESHOLD,
    CONF_HEALTH_IGNORE,
    CONF_HEALTH_IGNORE_DEVICES,
    DEFAULT_BATTERY_THRESHOLD,
    DOMAIN,
    EVENT_HEALTH_CHANGED,
    EVENT_HEALTH_SCORE_CHANGED,
)

OFFLINE_AFTER = timedelta(minutes=10)
CHECK_EVERY = timedelta(minutes=5)
LOAD_REFRESH_DELAY = 2
SETTLING = timedelta(minutes=15)  # after starting, a problem not seen yet may only be not read yet
LOOK_BACK = timedelta(days=7)  # an entity that hasn't had a real reading in this long isn't evidence
RECHECK = timedelta(hours=6)
SPEECH_FAILED_FOR = timedelta(hours=6)  # a speaker that failed shows until it works again, or this long
STUCK_ON = timedelta(hours=6)  # a motion sensor "on" this long is stuck
STUCK_QUIET = timedelta(days=3)  # ...or one that's seen nothing this long while others have


# a device is judged by these when it has any: they are what it does, not what it reports about itself
PRIMARY_DOMAINS = frozenset({"fan", "light", "switch", "climate", "cover", "lock", "media_player", "vacuum", "humidifier", "water_heater"})
# players that simply go away when they're switched off: a TV, a player Music Assistant or DLNA found on the network
OFF_IS_GONE = frozenset({"music_assistant", "dlna_dmr", "dlna_dms", "cast", "samsungtv", "webostv", "braviatv", "androidtv",
                         "androidtv_remote", "apple_tv", "roku", "philips_js", "vizio", "panasonic_viera", "kodi", "plex",
                         "jellyfin", "emby", "heos", "yamaha_musiccast"})
_PERSONAL = re.compile(r"\b(phone|iphone|smartphone|mobile|pixel|galaxy|ipad|watch)\b", re.I)


def health_ignore_devices(options: dict[str, Any]) -> dict[str, str]:
    """Read the device-wide exclusions explicitly set with the bell."""
    selected = set(options.get(CONF_HEALTH_IGNORE) or [])
    return {device: entity for device, entity in (options.get(CONF_HEALTH_IGNORE_DEVICES) or {}).items()
            if entity in selected}


def health_ignore_entities(hass: HomeAssistant, options: dict[str, Any]) -> set[str]:
    ignored = set(options.get(CONF_HEALTH_IGNORE) or [])
    if devices := health_ignore_devices(options):
        registry = er.async_get(hass)
        ignored.update(entry.entity_id for device in devices
                       for entry in er.async_entries_for_device(registry, device, include_disabled_entities=True))
    return ignored


def merge_health_ignores(options: dict[str, Any], before: list[str] | None, after: list[str]) -> None:
    """Apply edits to the list the form showed, including when a bell action saved since then."""
    current = options.get(CONF_HEALTH_IGNORE) or []
    devices = health_ignore_devices(options)
    if before is None:  # older clients submit the whole field without a snapshot
        before = [entity for entity in current if entity not in devices.values()]
    removed = set(before) - set(after)
    options[CONF_HEALTH_IGNORE] = list(dict.fromkeys(
        [entity for entity in current if entity not in removed]
        + [entity for entity in after if entity not in before]
    ))
    if CONF_HEALTH_IGNORE_DEVICES in options:
        options[CONF_HEALTH_IGNORE_DEVICES] = {device: entity for device, entity in devices.items()
                                              if entity not in removed}


def _personal_device(hass, state, entry, ent_reg) -> bool:
    """A phone or watch by another app (not only the companion app): named as one, or a device that is tracked."""
    if _PERSONAL.search(f"{state.name} {state.entity_id.split('.', 1)[1].replace('_', ' ')}"):
        return True
    if entry is not None and entry.device_id:
        return any(e.domain == "device_tracker" for e in er.async_entries_for_device(ent_reg, entry.device_id))
    return False


class HouseHealth:
    """Keeps a short list of problems worth knowing about."""

    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any] | None = None) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self.issues: list[dict[str, Any]] = []
        self._raw: list[dict[str, Any]] = []  # before anything cleared by hand is taken out
        self.updates: list[str] = []
        self.score: dict[str, Any] | None = None  # the explained health score, when it's switched on
        self._fired_issues: list[dict[str, Any]] = []
        self._ignored_devices: set[str] = set()
        self._unsub = None
        self._load_sources: tuple[str, ...] = ()
        self._load_unsub = None
        self._load_report_unsub = None
        self._load_reports: tuple[str, ...] = ()
        self._load_pending = None
        self._never: dict[str, datetime] = {}  # entity -> until when it counts as "never has a reading"
        self._checked: dict[str, datetime] = {}  # entity -> when its history was last looked at
        self._went_off: dict[str, datetime] = {}  # entity -> when it last lost a real reading (from history)
        self._checking = False
        # Only current decisive registry readings identify an integration
        # fault; the shared device's arbitrary primary integration does not.
        self._offline_sources: dict[str, tuple[str, tuple[tuple[str, str, str], ...]]] = {}
        self._started = dt_util.utcnow()
        self._seen: set[str] = set()  # problems seen since starting
        # names already reported offline before a restart (from the timeline); those are reported straight away
        self.was_offline_before: Callable[[], set[str]] = lambda: set()
        # problems cleared from the list by hand ("kind:name" -> when). One stays cleared while it carries on; once
        # it has gone away by itself, it shows again if it comes back. "Stop flagging" is the for-good version.
        self.dismissed: dict[str, str] = {}
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.health_dismissed")

    @property
    def all_issues(self) -> list[dict[str, Any]]:
        """Every problem, including ones cleared by hand: a cleared offline device is still offline."""
        return self._raw or self.issues

    def _fault_source(self, device, states) -> str | None:
        """An integration is identifiable only when all decisive readings agree on its source."""
        registry = er.async_get(self.hass)
        listed = getattr(device, "config_entries", None)
        bound = set(listed or ())
        if primary := getattr(device, "config_entry_id", None):
            bound.add(primary)
        sources = set()
        for state in states:
            entry = registry.async_get(state.entity_id)
            if (entry is None or entry.device_id != device.id or entry.disabled_by
                    or state.attributes.get("restored") or state.attributes.get("assumed_state")):
                return None
            source = entry.config_entry_id
            if source is None and len(bound) == 1:
                # Legacy registries may not link every entity explicitly; an
                # unambiguous single integration is the only safe fallback.
                source = next(iter(bound))
            if (source is None or (listed is not None and source not in bound)
                    or self.hass.config_entries.async_get_entry(source) is None):
                return None
            sources.add(source)
        return next(iter(sources)) if len(sources) == 1 else None

    def offline_source(self, device_id: str) -> str | None:
        """Revalidate the evidence from the latest health scan before a repair can use it."""
        if (receipt := self._offline_sources.get(device_id)) is None:
            return None
        expected, signals = receipt
        device = dr.async_get(self.hass).async_get(device_id)
        if device is None or device.disabled_by:
            return None
        registry = er.async_get(self.hass)
        current = []
        for entity_id, registry_id, observed_state in signals:
            entry = registry.async_get(entity_id)
            state = self.hass.states.get(entity_id)
            if (entry is None or entry.id != registry_id or state is None or state.state != observed_state
                    or (observed_state == "off" and state.attributes.get("device_class") != "connectivity")):
                return None
            current.append(state)
        return expected if self._fault_source(device, current) == expected else None

    def _only_a_player(self, registry: er.EntityRegistry, entity_ids: list[str]) -> bool:
        """A TV or network player that is just switched off. One Sentient speaks through still counts."""
        rt = self._rt() if self._rt else None
        speakers = set(getattr(getattr(rt, "speech", None), "speakers", None) or [])
        return bool(entity_ids) and all(
            (entry := registry.async_get(e)) is not None and entry.domain == "media_player"
            and entry.platform in OFF_IS_GONE and e not in speakers for e in entity_ids)

    @staticmethod
    def key(issue: dict[str, Any]) -> str:
        return f"{issue.get('kind')}:{issue.get('name')}"

    @callback
    def async_start(self) -> None:
        self._started = dt_util.utcnow()
        self._unsub = async_track_time_interval(self.hass, self._tick, CHECK_EVERY)
        self.hass.async_create_task(self._async_load(), eager_start=True)

    async def _async_load(self) -> None:
        try:
            self.dismissed = dict((await self._store.async_load() or {}).get("dismissed") or {})
        except Exception:  # noqa: BLE001 - a damaged file: nothing is cleared
            self.dismissed = {}
        self.async_check()

    @callback
    def dismiss(self, key: str) -> bool:
        """Clear one problem from the list (and from what's said about the house) until it goes away by itself."""
        if not any(self.key(i) == key for i in self._raw):
            return False
        self.dismissed[key] = dt_util.utcnow().isoformat()
        self._store.async_delay_save(lambda: {"dismissed": self.dismissed}, 1)
        self.async_check()
        return True

    @callback
    def async_stop(self) -> None:
        self._stop_load_watch()
        if self._unsub:
            self._unsub()
            self._unsub = None

    @callback
    def _stop_load_watch(self) -> None:
        if self._load_unsub is not None:
            self._load_unsub()
            self._load_unsub = None
        if self._load_report_unsub is not None:
            self._load_report_unsub()
            self._load_report_unsub = None
        self._load_reports = ()
        if self._load_pending is not None:
            self._load_pending()
            self._load_pending = None
        self._load_sources = ()

    @callback
    def _sync_load_watch(self) -> None:
        # Discover sources at the existing full check, not on unrelated states.
        from .health_score import host_load_sources

        if self._unsub is None or not self.options.get("health_score"):
            self._stop_load_watch()
            return
        sources = host_load_sources(self.hass)
        if sources == self._load_sources:
            return
        self._stop_load_watch()
        self._load_sources = sources
        if sources:
            self._load_unsub = async_track_state_change_event(self.hass, sources, self._load_changed)

    @callback
    def _sync_load_reports(self) -> None:
        from .health_score import stale_load_sources

        sources = (stale_load_sources(self.hass, self.score, self._load_sources)
                   if self.score is not None and self.options.get("health_score") and self._unsub is not None else ())
        if sources == self._load_reports:
            return
        if self._load_report_unsub is not None:
            self._load_report_unsub()
            self._load_report_unsub = None
        self._load_reports = sources
        if sources:
            self._load_report_unsub = async_track_state_report_event(self.hass, sources, self._load_reported)

    @callback
    def _load_changed(self, event: Event) -> None:
        if self._unsub is None or not self.options.get("health_score") or self.score is None:
            return
        old, new = event.data.get("old_state"), event.data.get("new_state")
        if old is not None and new is not None and old.state == new.state:
            # A report that restores a stale reading can keep the same value.
            if not any("reading is stale" in item for item in self.score.get("not_measured", ())):
                return
        if self._load_pending is None:
            self._load_pending = async_call_later(self.hass, LOAD_REFRESH_DELAY, self._refresh_load)

    @callback
    def _load_reported(self, event: Event) -> None:
        # Same-value reports only matter if a previous full check marked a
        # reading stale. Normally these do not recalculate the score.
        if self.score is not None and any("reading is stale" in item for item in self.score.get("not_measured", ())):
            self._load_changed(event)

    @callback
    def _refresh_load(self, _now: datetime) -> None:
        self._load_pending = None
        if self._unsub is None or not self.options.get("health_score") or self.score is None:
            return
        from .health_score import refresh_load

        # Score-only updates must not awaken offline recovery, Timeline or
        # self-repair. They consume EVENT_HEALTH_CHANGED for real health checks.
        try:
            score = refresh_load(self.hass, self.score, self._load_sources)
        except Exception:  # noqa: BLE001 - optional score does not affect House health checks
            return
        if score != self.score:
            self.score = score
            self._sync_load_reports()
            self.hass.bus.async_fire(EVENT_HEALTH_SCORE_CHANGED)

    @callback
    def _tick(self, _now: datetime) -> None:
        self.async_check()

    @callback
    def async_check(self) -> list[dict[str, Any]]:
        ignore = health_ignore_entities(self.hass, self.options)
        ignored_devices = set(health_ignore_devices(self.options))
        resumed_devices = self._ignored_devices - ignored_devices
        self._ignored_devices = ignored_devices
        from .cameras import hidden as hidden_cameras

        hidden_views = set(hidden_cameras(self.hass, self.options))
        # Hidden views are not evidence of a fault, but must not silence the whole device.
        threshold = float(self.options.get(CONF_BATTERY_THRESHOLD, DEFAULT_BATTERY_THRESHOLD))
        now = dt_util.utcnow()
        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)

        # devices that report a lost connection, or whose every main entity has been unavailable a while
        by_device: dict[str, list] = {}
        links: dict[str, list] = {}
        for entry in ent_reg.entities.values():
            if not entry.device_id or entry.disabled_by or entry.entity_id in hidden_views:
                continue
            if entry.entity_category is None and entry.domain != "update":
                by_device.setdefault(entry.device_id, []).append(entry.entity_id)
            if entry.domain == "binary_sensor":
                links.setdefault(entry.device_id, []).append(entry.entity_id)
        offline = []
        self._offline_sources = {}
        unverified: list[str] = []
        # Reuse this very check for recurrence evidence; do not add another poll or recorder read.
        from .dropout_forecasts import Observation

        rt = self._rt() if self._rt is not None else None
        dog = getattr(rt, "watchdog", None)
        tracking = dog is not None and self.options.get("offline_cases", True)
        guest = bool(getattr(getattr(rt, "speech", None), "guest_mode", False))
        tracked = dog.dropout_forecasts.tracked if tracking and not guest else set()
        observations: dict[str, Observation] = {}
        excluded = set(ignored_devices)
        if tracked:
            excluded.update(device_id for device_id in tracked
                            if (device := dev_reg.async_get(device_id)) is None or device.disabled_by or device_id in ignore)

        def observe(device_id, ids, connections, judged, status, decisive=None):
            if not tracking or guest or (status != "offline" and device_id not in tracked):
                return
            ids = set(ids) | {s.entity_id for s in connections}
            device = dev_reg.async_get(device_id)
            if device is None or device.disabled_by or any(e in ignore for e in ids):
                excluded.add(device_id)
                return
            # A person's phone, watch or tracked mobile device isn't a home-infrastructure fault.
            if any((entry := ent_reg.async_get(state.entity_id)) is not None and entry.platform == "mobile_app"
                   or _personal_device(self.hass, state, entry, ent_reg) for state in judged):
                excluded.add(device_id)
                return
            if decisive is not None and any(state.attributes.get("restored") or state.attributes.get("assumed_state")
                                            for state in decisive):
                return  # an unavailable restored placeholder is not a freshly confirmed outage
            if status == "online" and not any(
                    state.state not in ("unknown", STATE_UNAVAILABLE) and not state.attributes.get("restored")
                    and not state.attributes.get("assumed_state")
                    and timedelta(0) <= now - state.last_reported <= timedelta(hours=1) for state in judged):
                return  # a cached reading is not fresh connectivity evidence
            identity = sorted((entry.id, entry.unique_id, entry.platform, entry.config_entry_id or "")
                              for entity_id in ids if (entry := ent_reg.async_get(entity_id)) is not None)
            if not identity:
                return
            source = hashlib.sha256(repr(identity).encode()).hexdigest()
            observations[device_id] = Observation(source, status, device.name_by_user or device.name or judged[0].name)

        was_offline = {i.get("device_id") for i in self.issues if i["kind"] == "offline"}
        for device_id, entity_ids in by_device.items():
            if device_id in ignored_devices or device_id in ignore or any(e in ignore for e in entity_ids):
                if device_id in tracked:
                    excluded.add(device_id)
                continue
            # entities that are always unavailable (e.g. a "last seen" sensor that never got a value) aren't evidence
            entity_ids = [e for e in entity_ids if not (e in self._never and self._never[e] > now)]
            states = [self.hass.states.get(e) for e in entity_ids]
            states = [s for s in states if s is not None]
            if not states:
                continue
            connections = self._connectivity(links.get(device_id, []))
            link = [s for s in connections if s.state == "off"]
            # what the device is for (its fan, light, lock...) counts for more than a cloud sensor that keeps a value
            main = [e for e in entity_ids if e.split(".", 1)[0] in PRIMARY_DOMAINS]
            main_states = [s for s in states if s.entity_id in main]
            if main_states:
                judged = main_states
                entity_ids = [s.entity_id for s in main_states]
            else:
                judged = states
            if not link and self._only_a_player(ent_reg, [s.entity_id for s in judged]):
                continue
            source_ids = main if main_states else entity_ids
            if link:  # the device says it has lost its connection
                since = max(s.last_changed for s in link)
            elif any(s.state != STATE_UNAVAILABLE for s in judged):
                if device_id in tracked:
                    observe(device_id, source_ids, connections, [*judged, *connections], "online")
                continue
            else:
                since = max(s.last_changed for s in judged)
                # after a restart everything "changed" at start-up: history knows when it really went
                if known := [self._went_off[e] for e in entity_ids if e in self._went_off]:
                    since = min(since, max(known))
            if device_id in tracked:
                observe(device_id, source_ids, connections, [*judged, *connections], "pending", link or judged)
            if not link:
                stale = [e for e in entity_ids if now - self._checked.get(e, datetime.min.replace(tzinfo=now.tzinfo)) > RECHECK]
                if stale:  # look at their history first; reported on a later check if they really went offline
                    unverified.extend(stale)
                    if device_id not in was_offline:  # one already reported stays reported while it's rechecked
                        continue
            device = dev_reg.async_get(device_id)
            if device is None or device.disabled_by:
                continue
            name = device.name_by_user or device.name or entity_ids[0]
            if not link and device_id not in was_offline and name not in self.was_offline_before():
                # just after a restart, integrations are still reconnecting: give each device the usual ten
                # minutes from start-up, unless it was already offline before the restart
                since = max(since, self._started)
            if now - since < OFFLINE_AFTER:
                continue
            offline.append({"kind": "offline", "name": name, "since": since.isoformat(), "device_id": device_id,
                            "via": device.via_device_id})
            observe(device_id, source_ids, connections, [*judged, *connections], "offline", link or judged)
            decisive = link or judged
            if source := self._fault_source(device, decisive):
                self._offline_sources[device_id] = (source, tuple(
                    (s.entity_id, ent_reg.async_get(s.entity_id).id, s.state) for s in decisive))

        if dog is not None:
            dog.observe_dropouts(now, observations, excluded, paused=guest)

        # a hub that's offline takes its devices with it: one line ("Frigate and 12 of its devices")
        hubs = {i["device_id"] for i in offline}
        for item in offline:
            item["with"] = sum(1 for o in offline if o.get("via") == item["device_id"])
        offline = [{k: v for k, v in i.items() if k != "via"} for i in offline if i.get("via") not in hubs]

        # why, when it's clear: the integration isn't running, or many of its devices dropped together
        by_entry: dict[str, list[dict[str, Any]]] = {}
        for item in offline:
            if entry_id := self.offline_source(item["device_id"]):
                by_entry.setdefault(entry_id, []).append(item)
        groups: dict[str, str] = {}  # problem -> the integration it dropped with, when several went together
        for entry_id, items in by_entry.items():
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None:
                continue
            from homeassistant.config_entries import ConfigEntryState

            failing = {ConfigEntryState.SETUP_RETRY: "keeps retrying to connect", ConfigEntryState.SETUP_ERROR: "failed to start",
                       ConfigEntryState.MIGRATION_ERROR: "failed to update"}
            source = source_name(entry)
            if len(items) >= 3:
                groups.update({f"offline:{item['name']}": source for item in items})
            if entry.state in failing:
                why = f"its integration, {source}, {failing[entry.state]}"
            elif len(items) >= 3:  # separate devices (a hub and its own devices are already one line)
                why = f"{sum(1 + (i.get('with') or 0) for i in items)} {source} devices dropped together — probably {source} or the network, not each device"
            else:
                continue
            for item in items:
                item["why"] = why

        if unverified and not self._checking:
            self._checking = True
            self.hass.async_create_task(self._async_verify(unverified), eager_start=False)

        # batteries — one line per device (the lowest reading)
        low_by_device: dict[str, dict[str, Any]] = {}
        for st in self.hass.states.async_all(("sensor", "binary_sensor")):
            if st.entity_id in ignore or st.attributes.get("device_class") != "battery":
                continue
            entry = ent_reg.async_get(st.entity_id)
            if entry is not None and entry.platform == "mobile_app" or _personal_device(self.hass, st, entry, ent_reg):
                continue  # phones and tablets charge every day: not a house problem
            if st.domain == "sensor":
                from .numeric import percentage

                level = percentage(st.state, st.attributes.get("unit_of_measurement", "%"))
                if level is None or level >= threshold:
                    continue
                item = {"kind": "battery", "name": st.name, "level": round(level), "entity_id": st.entity_id}
            elif st.state == "on":
                item = {"kind": "battery", "name": st.name, "level": None, "entity_id": st.entity_id}
            else:
                continue
            entry = ent_reg.async_get(st.entity_id)
            if entry and entry.device_id and entry.device_id in ignore:
                continue
            key = (entry.device_id if entry and entry.device_id else st.entity_id)
            have = low_by_device.get(key)
            if have is None or (item["level"] is not None and (have["level"] is None or item["level"] < have["level"])):
                low_by_device[key] = item
        # a battery sensor that's briefly unavailable (e.g. just after a restart) keeps its last reading
        for old in self.issues:
            if (old["kind"] != "battery" or old["entity_id"] in ignore
                    or any(i["name"] == old["name"] for i in low_by_device.values())):
                continue
            st = self.hass.states.get(old["entity_id"])
            if st is None or st.state in ("unavailable", "unknown"):
                low_by_device[old["entity_id"]] = old
        low = list(low_by_device.values())

        updates = sorted(
            s.name for s in self.hass.states.async_all("update") if s.state == "on" and s.entity_id not in ignore
        )
        issues = (self._self_check(now, ignore) + sorted(offline, key=lambda i: i["since"])
                  + sorted(low, key=lambda i: (i["level"] is None, i["level"] or 0)))
        if self.options.get(CONF_DUPLICATES, True):
            issues += duplicates(self.hass, ignore)
        self._raw = issues
        present = {self.key(i) for i in issues}
        self._seen |= present
        # just after a restart, batteries aren't back and the self-test isn't read yet: that isn't the problem going away.
        # 22 Dec, live: three cleared self-test answers went to the phone again after each of two restarts
        settled = now - self._started >= SETTLING
        if gone := [k for k in self.dismissed if k not in present and (settled or k in self._seen)]:
            for k in gone:
                self.dismissed.pop(k)
            self._store.async_delay_save(lambda: {"dismissed": self.dismissed}, 1)
        issues = [i for i in issues if self.key(i) not in self.dismissed]
        score = None
        self._sync_load_watch()
        if self.options.get("health_score"):
            from .health_score import house_score

            self.issues = issues  # the score counts what's listed now
            try:
                score = house_score(self.hass, self, self.options, now)
            except Exception:  # noqa: BLE001 - the score is an extra: House health carries on without it
                score = None
        if issues != self._fired_issues or updates != self.updates or score != self.score:
            reported = {self.key(i) for i in issues}
            suppressed = []
            if ignored_devices:
                for issue in self._fired_issues:
                    device_id = issue.get("device_id")
                    if not device_id and (entity := ent_reg.async_get(issue.get("entity_id") or "")) is not None:
                        device_id = entity.device_id
                    if device_id in ignored_devices and (key := self.key(issue)) not in reported:
                        suppressed.append(key)
            # cleared by hand isn't "fine again"
            suppressed += [k for i in self._fired_issues if (k := self.key(i)) in self.dismissed and k not in suppressed]
            self.issues = issues
            self.updates = updates
            self.score = score
            self._fired_issues = list(issues)
            self.hass.bus.async_fire(
                EVENT_HEALTH_CHANGED, {
                    "count": len(issues),
                    "problems": {f"{i['kind']}:{i['name']}": line for i, line in zip(issues, self.describe())},
                    "groups": groups,
                    "updates": updates,
                    "suppressed": suppressed,
                    "offline_resumed": [i["name"] for i in issues
                                        if i["kind"] == "offline" and i["device_id"] in resumed_devices],
                }
            )
        self._sync_load_reports()
        return issues

    async def _async_verify(self, entity_ids: list[str]) -> None:
        """Which of these unavailable entities had a real reading in the last week?"""
        now = dt_util.utcnow()
        try:
            if "recorder" in self.hass.config.components:
                from homeassistant.components.recorder import get_instance, history

                rows = await get_instance(self.hass).async_add_executor_job(
                    lambda: history.get_significant_states(
                        self.hass, now - LOOK_BACK, None, entity_ids, significant_changes_only=True, minimal_response=True
                    )
                )
                for e in entity_ids:
                    real, was_real = False, False
                    for st in rows.get(e, []):
                        state = st.state if hasattr(st, "state") else st.get("state")
                        is_real = state not in ("unavailable", "unknown", None)
                        if was_real and not is_real:
                            when = st.last_changed if hasattr(st, "last_changed") else st.get("last_changed")
                            if isinstance(when, (int, float)):
                                when = dt_util.utc_from_timestamp(when)
                            elif isinstance(when, str):
                                when = dt_util.parse_datetime(when)
                            if when is not None:
                                self._went_off[e] = when
                        real, was_real = real or is_real, is_real
                    if real:
                        self._never.pop(e, None)
                    elif rows.get(e):
                        self._never[e] = now + RECHECK
                    else:
                        self._never.pop(e, None)  # absent recorder history is not proof of a never-working device
            for e in entity_ids:
                self._checked[e] = now
        except Exception:  # noqa: BLE001 - fall back to counting them
            for e in entity_ids:
                self._checked[e] = now
        finally:
            self._checking = False
        self.async_check()

    def _connectivity(self, entity_ids: list[str]) -> list:
        """Connectivity sensors among a device's entities (any category)."""
        return [
            st for e in entity_ids
            if e.startswith("binary_sensor.") and (st := self.hass.states.get(e)) is not None
            and st.attributes.get("device_class") == "connectivity"
        ]

    def _self_check(self, now: datetime, ignore: set[str]) -> list[dict[str, Any]]:
        """Sentient's own parts: the AI, the speakers it talks through, and the sensors it relies on."""
        rt = self._rt() if self._rt else None
        if rt is None:
            return []
        out: list[dict[str, Any]] = []
        gate = getattr(rt, "ai", None)
        if gate is not None:
            if gate.failing:
                out.append({"kind": "ai", "name": "The AI", "detail": gate.last_error, "since": gate.last_error_at})
            if gate.capped:
                out.append({"kind": "limit", "name": "AI calls", "level": gate.used, "since": gate.capped_at})
        for label, (when, err) in list(getattr(rt.speech, "failures", {}).items()):
            if now - when < SPEECH_FAILED_FOR:
                out.append({"kind": "speaker", "name": label, "detail": err, "since": when.isoformat()})
        if (dog := getattr(rt, "watchdog", None)) is not None:
            out += [i for i in dog.issues() if i.get("entity_id") not in ignore]
        if (test := getattr(rt, "selftest", None)) is not None:
            out += test.issues()
        if (runs := getattr(rt, "voice_runs", None)) is not None and hasattr(runs, "issues"):
            out += [i for i in runs.issues() if i.get("entity_id") not in ignore]
        # what self-repair can't put right, and devices drifting from their own normal
        devices = set(health_ignore_devices(self.options)) | ignore
        for part in ("self_repair", "thinker"):
            if (found := getattr(rt, part, None)) is not None:
                out += [i for i in found.issues() if i.get("entity_id") not in ignore and i.get("device_id") not in devices]
        from .wiring import broken, unexposed_cameras

        out += broken(self.hass, self.options, ignore=ignore)
        out += unexposed_cameras(self.hass, rt, ignore)
        from .presence import inside_sensors

        sensors = [st for e in inside_sensors(self.hass, self.options)
                   if e not in ignore and (st := self.hass.states.get(e)) is not None and st.state not in ("unavailable", "unknown")]
        lively = any(now - st.last_changed < timedelta(hours=24) for st in sensors)
        for st in sensors:
            quiet = now - st.last_changed
            if st.state == "on" and quiet > STUCK_ON:
                out.append({"kind": "stuck", "name": st.name, "entity_id": st.entity_id, "since": st.last_changed.isoformat(), "on": True})
            elif st.state == "off" and lively and quiet > STUCK_QUIET:
                out.append({"kind": "stuck", "name": st.name, "entity_id": st.entity_id, "since": st.last_changed.isoformat()})
        return out

    def describe(self) -> list[str]:
        out = []
        now = dt_util.utcnow()
        for i in self.issues:
            if i["kind"] in ("wear", "fight", "frozen", "snapshot_failed", "selftest", "duplicate", "hidden_camera", "voice"):
                out.append(i["text"])
            elif i["kind"] == "ai":
                out.append("The AI hasn't answered the last few times — plain words for now")
            elif i["kind"] == "limit":
                out.append("Today's AI calls are used up — plain words until midnight")
            elif i["kind"] == "speaker":
                out.append(f"Couldn't speak on {i['name']}")
            elif i["kind"] == "wiring":
                out.append(f"{i['name']} is chosen in Sentient's settings ({i['setting']}) but "
                           + ("no longer exists" if i.get("gone") else "has been unavailable for a while"))
            elif i["kind"] == "stuck":
                since = dt_util.parse_datetime(i.get("since") or "") or now
                if i.get("on"):
                    out.append(f"{i['name']} has said there's movement for {round((now - since).total_seconds() / 3600)} hours")
                else:
                    out.append(f"{i['name']} hasn't seen anything for {max(1, (now - since).days)} days")
            elif i["kind"] == "offline":
                n = i.get("with") or 0
                out.append(f"{i['name']} is offline" + (f" (and {n} of its device{'s' if n != 1 else ''})" if n else "")
                           + (f" — {i['why']}" if i.get("why") else ""))
            elif i["level"] is not None:
                out.append(f"{i['name']} is at {i['level']}%")
            else:
                out.append(f"{i['name']} is low")
        return out


CONF_DUPLICATES = "health_duplicates"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def source_name(entry: Any) -> str:
    """An integration as it can be said and shown. Some are titled with the account's email address, which is private:
    21 Dec, live, it was in 16 timeline lines about one Alexa outage."""
    title = str(entry.title or "")
    return entry.domain.replace("_", " ").title() if not title or _EMAIL.search(title) else title


def duplicates(hass: HomeAssistant, ignore: set[str] | None = None) -> list[dict[str, Any]]:
    """Devices that appear twice under one name where one copy has nothing in it (a plug added by Tuya Local and
    again, empty, by Tuya's cloud). The empty copy is what confuses things; disabling it keeps it from coming back."""
    ignore = ignore or set()
    ents = er.async_get(hass)
    devs = dr.async_get(hass)
    named: dict[str, list[Any]] = {}
    for item in list(devs.devices):  # newer Home Assistant iterates the devices themselves, older ones their ids
        device = item if hasattr(item, "name_by_user") else devs.async_get(item)
        if device is None or device.disabled_by or device.entry_type is not None:
            continue
        name = (device.name_by_user or device.name or "").strip()
        if name:
            named.setdefault(name.casefold(), []).append(device)
    out = []
    for group in named.values():
        if len(group) < 2:
            continue
        counts = {d.id: len([e for e in er.async_entries_for_device(ents, d.id) if not e.disabled_by]) for d in group}
        if not any(counts.values()):
            continue
        for d in group:
            if counts[d.id] or d.id in ignore:
                continue
            source = ""
            # DeviceEntry.config_entry_id is the way since HA 2026.11; older versions only have config_entries
            entry_id = d.config_entry_id if hasattr(d, "config_entry_id") else next(iter(d.config_entries), None)
            if entry_id and (entry := hass.config_entries.async_get_entry(entry_id)) is not None:
                source = source_name(entry)
            name = d.name_by_user or d.name
            out.append({"kind": "duplicate", "name": name, "device_id": d.id, "duplicate": True,
                        "text": f"{name} is listed twice: the copy from {source or 'another integration'} is empty"})
    return out
