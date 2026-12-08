"""Settings that point at things that aren't there.

Sentient's settings name lots of entities: the doorbell, the cameras' person sensors, the speakers,
the phone, the AI. If one is deleted or has been dead for a while, the feature that relies on it
quietly stops. This finds them so House health can say so, in words that name the setting.
"""

from __future__ import annotations

from datetime import timedelta
import re
from typing import Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_BINS_CALENDAR,
    CONF_BUSY_ENTITIES,
    CONF_CAMSEC,
    CONF_CAMSEC_ENTRIES,
    CONF_CAMSEC_INSIDE,
    CONF_CAMSEC_SENSORS,
    CONF_CHAT_AGENT,
    CONF_CLIP_CAMERAS,
    CONF_DEFAULT_SPEAKER,
    CONF_DOOR_CAMERA,
    CONF_DOOR_TRIGGERS,
    CONF_DOORSTEP_SENSORS,
    CONF_DRIVE_CAMERA,
    CONF_DRIVE_TRIGGERS,
    CONF_FACE_SENSOR,
    CONF_FALLBACK_SPEAKERS,
    CONF_HEALTH_IGNORE,
    CONF_INSIDE_SENSORS,
    CONF_LEARN_ENTITIES,
    CONF_NIGHT_WATCH_SPEAKERS,
    CONF_NOTIFY_TARGETS,
    CONF_PHONE_APPS,
    CONF_SPEAKERS,
    CONF_TTS_ENTITY,
    CONF_VOICE_AGENT,
    CONF_ZONE_DOOR_SENSORS,
)

from .health import OFFLINE_AFTER
from .sessions import CONF_INCIDENTS

ENTITY_ID = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
DEAD_FOR = timedelta(hours=1)  # unavailable this long (a blip or a restart isn't news)

# what each setting is called, for the sentence; the ones a feature stops working without
LABELS: dict[str, str] = {
    CONF_DOOR_CAMERA: "door camera", CONF_DOOR_TRIGGERS: "doorbell", CONF_DOORSTEP_SENSORS: "doorstep sensors",
    CONF_ZONE_DOOR_SENSORS: "front door sensor", CONF_DRIVE_CAMERA: "drive camera", CONF_DRIVE_TRIGGERS: "drive sensors",
    CONF_FACE_SENSOR: "face sensor", CONF_CLIP_CAMERAS: "clip cameras", CONF_CAMSEC_SENSORS: "camera security sensors",
    CONF_CAMSEC_INSIDE: "camera security inside sensors", CONF_CAMSEC_ENTRIES: "camera security entries",
    CONF_SPEAKERS: "speakers", CONF_FALLBACK_SPEAKERS: "backup speakers", CONF_DEFAULT_SPEAKER: "default speaker",
    CONF_NIGHT_WATCH_SPEAKERS: "night-watch speakers", CONF_NOTIFY_TARGETS: "phone notifications",
    CONF_PHONE_APPS: "phone app", CONF_AI_TASK_ENTITY: "AI task", CONF_VOICE_AGENT: "voice agent",
    CONF_CHAT_AGENT: "chat agent", CONF_TTS_ENTITY: "voice (TTS)", CONF_BINS_CALENDAR: "bins calendar",
    CONF_INSIDE_SENSORS: "inside sensors", CONF_BUSY_ENTITIES: "busy signal", CONF_LEARN_ENTITIES: "habit learning",
}
# lists where a thing switched off at the wall for a while is normal: only report it once it is gone for good
ONLY_WHEN_GONE = {CONF_LEARN_ENTITIES}
# An entity can vanish for a while without being gone: during a restart, or while its integration reloads (ZHA,
# Alexa Media, Sentient itself after a settings save). It counts as gone only once it has been missing this long.
MISSING_FOR = timedelta(minutes=15)
MISSING_KEY = "sentient_wiring_missing"


def _integration_starting(hass: HomeAssistant, eid: str) -> bool:
    """Its integration is known but not running yet (setting up, retrying, reloading): not 'gone'."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import entity_registry as er

    entry = er.async_get(hass).async_get(eid)
    if entry is None or entry.disabled_by is not None or not entry.config_entry_id:
        return False
    config = hass.config_entries.async_get_entry(entry.config_entry_id)
    return config is not None and config.state is not ConfigEntryState.LOADED


def _integration_changing(hass: HomeAssistant, eid: str) -> bool:
    """Its integration is being set up, unloaded or reloaded right now. A setup that failed or is waiting to
    retry is not 'changing': its devices really are gone until someone looks."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.helpers import entity_registry as er

    entry = er.async_get(hass).async_get(eid)
    if entry is None or entry.disabled_by is not None or not entry.config_entry_id:
        return False
    config = hass.config_entries.async_get_entry(entry.config_entry_id)
    return config is not None and config.state in (
        ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS, ConfigEntryState.NOT_LOADED)


def _ids(value: Any) -> list[str]:
    items = [value] if isinstance(value, str) else list(value) if isinstance(value, (list, tuple, set)) else []
    return [i for i in items if isinstance(i, str) and ENTITY_ID.match(i)]


def broken(hass: HomeAssistant, options: dict[str, Any], *, ignore: set[str] | None = None) -> list[dict[str, Any]]:
    """Chosen entities that no longer exist, or that have been unavailable for a while."""
    if ignore is None:
        ignore = set(options.get(CONF_HEALTH_IGNORE) or [])
    now = dt_util.utcnow()
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    missing: dict[str, Any] = hass.data.setdefault(MISSING_KEY, {})
    still_missing: set[str] = set()
    entry_monitoring = options.get(CONF_CAMSEC) or options.get(CONF_INCIDENTS)
    for key, label in LABELS.items():
        deadline = OFFLINE_AFTER if entry_monitoring and key == CONF_CAMSEC_ENTRIES else DEAD_FOR
        for eid in _ids(options.get(key)):
            if eid in ignore or (key, eid) in seen:
                continue
            seen.add((key, eid))
            domain, object_id = eid.split(".", 1)
            st = hass.states.get(eid)
            if st is None:
                if domain == "notify" and hass.services.has_service("notify", object_id):
                    continue  # an old-style notify action, not an entity
                if _integration_starting(hass, eid):
                    continue
                still_missing.add(eid)
                if now - missing.setdefault(eid, now) < MISSING_FOR:
                    continue
                out.append({"kind": "wiring", "name": eid, "entity_id": eid, "setting": label, "gone": True})
            elif st.state == STATE_UNAVAILABLE and ((st.attributes.get("restored") and not _integration_changing(hass, eid))
                                                    or (key not in ONLY_WHEN_GONE and now - st.last_changed > deadline)):
                # "restored" means the integration no longer provides it at all (and every restart resets
                # last_changed, so a long-dead entity would otherwise never look old enough) - unless that
                # integration is part way through loading or reloading (live 7 Dec: reloading Sentient phoned
                # "Sentinel With backup ... has been unavailable for a while" 0.2 s after its own voice agent went)
                out.append({"kind": "wiring", "name": st.name or eid, "entity_id": eid, "setting": label,
                            "gone": False, "since": st.last_changed.isoformat()})
    for eid in set(missing) - still_missing:
        missing.pop(eid, None)  # back (or no longer chosen): the clock starts again if it vanishes later
    return out


def unexposed_cameras(hass: HomeAssistant, rt: Any, ignore: set[str] | None = None) -> list[dict[str, Any]]:
    """Cameras Sentient keeps a record of that Assist can't see: the voice's camera questions all fail on them.

    15 Nov: none of the house's cameras were exposed to Assist, so every "has anyone been to the rabbits?" failed
    and nothing said why. House health names each one so it can be exposed (or the camera taken out of the record).
    """
    events = getattr(rt, "security_events", None)
    if events is None or not getattr(events, "tracking", False):
        return []
    from homeassistant.components.homeassistant.exposed_entities import async_should_expose

    ignore = ignore or set()
    out = []
    for name in sorted(events.cameras()):
        eid = f"camera.{name}"
        if eid in ignore or (st := hass.states.get(eid)) is None:
            continue
        try:
            shown = async_should_expose(hass, "conversation", eid)
        except Exception:  # noqa: BLE001 - can't tell: don't claim it's hidden
            continue
        if not shown:
            out.append({"kind": "hidden_camera", "name": st.name or eid, "entity_id": eid,
                        "text": f"{st.name or eid} isn't exposed to Assist, so the voice can't look back on what it saw"})
    return out
