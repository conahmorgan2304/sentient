"""Sensors so dashboards and automations can see what Sentient knows and says."""

from __future__ import annotations

from typing import Any

from datetime import timedelta

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE

from .const import CONF_LIVE_VOICE_CHECK, EVENT_MODE_CHANGED
from . import SentientConfigEntry
from .const import DOMAIN, EVENT_CLIP_WATCHED, EVENT_HELD, EVENT_MEMORY_CHANGED, EVENT_HEALTH_CHANGED, EVENT_HEALTH_SCORE_CHANGED, EVENT_NOTICED, EVENT_ROUTINES_CHANGED, EVENT_SPOKE, EVENT_VISITOR, EVENT_WATCH_CHANGED


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SentientConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([MemorySensor(entry), LastSpokenSensor(entry), LikelyRoomSensor(entry), WatchesSensor(entry), RoutinesSensor(entry), VisitorsSensor(entry), HealthSensor(entry), DriveSensor(entry), MindSensor(entry), HouseSensor(entry), ScreenSensor(entry), CameraSummarySensor(entry)])


class _Base(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: SentientConfigEntry, key: str) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Sentient",
            model="Home brain",
            entry_type=DeviceEntryType.SERVICE,
        )


class MemorySensor(_Base):
    """How many things the house remembers, with the list as attributes."""

    _attr_icon = "mdi:brain"
    _attr_native_unit_of_measurement = "memories"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "memories")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hass.bus.async_listen(EVENT_MEMORY_CHANGED, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return len(self._entry.runtime_data.memory.household())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        items = sorted(self._entry.runtime_data.memory.household(), key=lambda m: m.created, reverse=True)
        return {
            "items": [{"id": m.id, "text": m.text, "category": m.category} for m in items[:50]],
            "last_tidy": self._entry.runtime_data.upkeep.last_tidy,
        }


class LastSpokenSensor(_Base, RestoreEntity):
    """The last thing said, plus a short log of what was said or held back."""

    _attr_icon = "mdi:account-voice"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "last_spoken")
        self._value: str | None = None
        self._log: list[dict[str, Any]] = []

    async def async_added_to_hass(self) -> None:
        # what was said survives a restart
        if (last := await self.async_get_last_state()) is not None:
            if last.state not in ("unknown", "unavailable"):
                self._value = last.state
            log = last.attributes.get("log")
            if isinstance(log, list):
                self._log = [i for i in log if isinstance(i, dict)][:20]
        self.async_on_remove(self.hass.bus.async_listen(EVENT_SPOKE, self._spoke))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_HELD, self._held))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_NOTICED, self._noticed))

    @callback
    def _noticed(self, _event: Event) -> None:
        self.async_write_ha_state()

    def _push(self, item: dict[str, Any]) -> None:
        self._log = ([item] + self._log)[:20]

    @callback
    def _spoke(self, event: Event) -> None:
        self._value = event.data["message"][:255]
        self._push({"time": dt_util.now().isoformat(), "said": event.data["message"],
                    "speakers": event.data.get("speakers"), "source": event.data.get("source")})
        self.async_write_ha_state()

    @callback
    def _held(self, event: Event) -> None:
        self._push({"time": dt_util.now().isoformat(), "held": event.data["message"],
                    "reason": event.data.get("reason"), "source": event.data.get("source")})
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        return self._value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"log": self._log, "noticed": list(self._entry.runtime_data.noticer.decisions)[:10]}


class LikelyRoomSensor(_Base):
    """Where Sentient thinks people are, with the score for each room."""

    _attr_icon = "mdi:home-account"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "likely_room")

    async def async_added_to_hass(self) -> None:
        # local arithmetic only, so a gentle refresh to show decay is fine
        self.async_on_remove(
            async_track_time_interval(self.hass, self._tick, timedelta(seconds=30))
        )

    @callback
    def _tick(self, _now) -> None:
        self.async_write_ha_state()

    def _name(self, area_id: str | None) -> str | None:
        if not area_id:
            return None
        area = ar.async_get(self.hass).async_get_area(area_id)
        return area.name if area else area_id

    @property
    def native_value(self) -> str | None:
        rt = self._entry.runtime_data
        speakers = rt.speech.pick_speaker()
        area = rt.tracker.best_area()
        return self._name(area) or (self._name(rt.speech._area_of(speakers[0])) if speakers else None)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rt = self._entry.runtime_data
        scores = sorted(rt.tracker.scores().items(), key=lambda kv: kv[1], reverse=True)
        return {
            "scores": {self._name(a): v for a, v in scores},
            "speaker": (rt.speech.pick_speaker() or [None])[0],
            # where room trackers (Bermuda and the like) put people, and whether that chose the speaker just now
            "room_trackers": _room_trackers(self.hass, rt.options),
            "speaker_from_tracker": bool(getattr(rt.speech, "tracked_route", False)),
            "who_where": _who_where(self.hass, rt),
            "quiet_hours": rt.speech.quiet_now(),
            "persona": rt.options.get("persona") or self._entry.title,
            "ai_checks_today": rt.ai.used,
            "chat_agent": rt.options.get("chat_agent"),
        }


class WatchesSensor(_Base):
    """How many things are being watched, with each one as attributes."""

    _attr_icon = "mdi:eye-outline"
    _attr_native_unit_of_measurement = "watches"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "watches")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hass.bus.async_listen(EVENT_WATCH_CHANGED, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return len(self._entry.runtime_data.watches.watches)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        manager = self._entry.runtime_data.watches
        return {
            "watches": [
                {**w.summary(), "ends": w.until, "entity_id": w.entity_id, "wakes_on": w.triggers, "spot": w.spot}
                for w in manager.watches
            ],
            "ai_checks_today": self._entry.runtime_data.ai.used,
        }


class RoutinesSensor(_Base):
    """Routines learned from history, and which ones the house now does itself."""

    _attr_icon = "mdi:calendar-sync"
    _attr_native_unit_of_measurement = "routines"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "routines")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hass.bus.async_listen(EVENT_ROUTINES_CHANGED, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return len(self._entry.runtime_data.learner.all())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        learner = self._entry.runtime_data.learner
        return {
            "routines": [
                {**r.summary(), "entity_id": r.entity_id, "offered": bool(r.suggested), "declined": r.declined}
                for r in sorted(learner.all(), key=lambda r: (r.adopted, r.support), reverse=True)
            ],
            "deleted": [{"id": k, "routine": v} for k, v in learner.dismissed.items()],
            "last_learned": learner.last_run,
        }


class VisitorsSensor(_Base):
    """Visitors to the door today, with the recent log."""

    _attr_icon = "mdi:doorbell-video"
    _attr_native_unit_of_measurement = "visitors"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "visitors")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hass.bus.async_listen(EVENT_VISITOR, self._changed))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_MODE_CHANGED, self._changed))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return len(self._entry.runtime_data.visitors.today())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"recent": self._entry.runtime_data.visitors.recent(10)}


class CameraSummarySensor(_Base):
    """The newest camera summary (Sentient's own clip look, or Frigate's review summary), with one per camera.

    Unavailable while "Watch clips" is off. In guest mode it shows nothing: summaries describe people."""

    _attr_icon = "mdi:cctv"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "camera_summaries")

    async def async_added_to_hass(self) -> None:
        for event in (EVENT_CLIP_WATCHED, EVENT_MODE_CHANGED):
            self.async_on_remove(self.hass.bus.async_listen(event, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return bool(getattr(self._entry.runtime_data.clipwatch, "enabled", False))

    def _private(self) -> bool:
        return bool(self._entry.runtime_data.speech.guest_mode)

    @property
    def native_value(self) -> str | None:
        if self._private():
            return None
        recent = self._entry.runtime_data.clipwatch.summaries()["recent"]
        return recent[0]["summary"][:255] if recent else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._private():
            return {"guest_mode": True, "latest": {}, "recent": []}
        return self._entry.runtime_data.clipwatch.summaries()


class HealthSensor(_Base):
    """Number of house problems: devices offline and batteries running low."""

    _attr_icon = "mdi:home-heart"
    _attr_native_unit_of_measurement = "problems"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "health")

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hass.bus.async_listen(EVENT_HEALTH_CHANGED, self._changed))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_HEALTH_SCORE_CHANGED, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return len(self._entry.runtime_data.health.issues)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        health = self._entry.runtime_data.health
        out = {"issues": health.issues[:30], "problems": health.describe()[:30], "updates": health.updates}
        if health.score is not None and self._entry.runtime_data.options.get("health_score"):
            out["score"] = health.score
        return out


class DriveSensor(_Base):
    """Cars on the drive, from the AI's last look at the drive spot."""

    _attr_icon = "mdi:car"
    _attr_native_unit_of_measurement = "cars"

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "drive")

    async def async_added_to_hass(self) -> None:
        from .drive import EVENT_DRIVE

        self.async_on_remove(self.hass.bus.async_listen(EVENT_DRIVE, self._changed))

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> int | None:
        return self._entry.runtime_data.drive.describe().get("cars")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self._entry.runtime_data.drive.describe()
        return {"description": d.get("description"), "checked": d.get("checked_at"), "changed": d.get("changed_at"),
                "set_up": self._entry.runtime_data.drive.spot() is not None}


class MindSensor(_Base):
    """What it's thinking: overnight thoughts, questions, follow-ups and conversations today."""

    _attr_icon = "mdi:head-lightbulb-outline"
    _attr_native_unit_of_measurement = "conversations"
    # These live diagnostics do not belong in recorder history.
    _unrecorded_attributes = frozenset({
        "voice_sessions", "conversation_diagnostics", "voice_check", "speech_deliveries", "voice_timings",
        "security_incidents", "recent_conversations", "thoughts", "lessons", "appliances", "ai", "cognitive_shadow", "action_intents", "learning_effectiveness",
        "incident_review_quality", "security_review_quality", "cognitive_authority", "conversation_quality",
        "security_events", "security_visits", "security_event_feedback_summary", "reliability", "self_test",
        "house_language_text", "overnight_learning", "details_revision", "voice_runs", "features",
    })

    # 1.73 (19 Dec): the sensor carries only what cards and dashboards read; the Mind page fetches the rest with
    # sentient/mind/details. It was 21 KB written every minute even when nothing had changed, so every tablet and
    # every card that redraws on it did the work each minute.
    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "mind")
        self._write_cancel = None
        self._write_dirty = False
        self._details_revision = 0

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_track_time_interval(self.hass, self._minute, timedelta(minutes=1)))
        self.async_on_remove(self.hass.bus.async_listen("sentient_voice_session", self._tick))
        self.async_on_remove(self.hass.bus.async_listen("sentient_voice_check", self._tick))
        self.async_on_remove(self.hass.bus.async_listen("sentient_voice_timing", self._tick))
        self.async_on_remove(self.hass.bus.async_listen("sentient_voice_run", self._tick))
        self.async_on_remove(self.hass.bus.async_listen("sentient_update_check", self._tick))
        self.async_on_remove(self.hass.bus.async_listen("sentient_speech_delivery", self._tick))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_MODE_CHANGED, self._mode_changed))

    @callback
    def _mode_changed(self, event) -> None:
        if "guest_mode" in event.data:
            self.async_write_ha_state()

    @callback
    def _tick(self, _now) -> None:
        # Several diagnostic events arrive in one turn; publish just once per burst.
        from homeassistant.helpers.event import async_call_later

        if self._write_cancel is None:
            self._details_revision += 1
            self.async_write_ha_state()
            self._write_cancel = async_call_later(self.hass, 1, self._flush_tick)
        else:
            self._write_dirty = True

    @callback
    def _flush_tick(self, _now) -> None:
        self._write_cancel = None
        if not self._write_dirty:
            return  # a lone event has already been published
        self._write_dirty = False
        self._details_revision += 1
        self.async_write_ha_state()

    async def async_will_remove_from_hass(self) -> None:
        if self._write_cancel is not None:
            self._write_cancel()
            self._write_cancel = None
        self._write_dirty = False
        await super().async_will_remove_from_hass()

    @callback
    def _minute(self, _now) -> None:
        # picks up what changed without an event (AI calls, the self-test, thoughts…); when nothing has, Home
        # Assistant sees the same state and sends nothing to anyone
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return self._entry.runtime_data.conversations.count_today()

    @staticmethod
    def _compact(row, keys):
        return {key: value[:240] if isinstance(value, str) else value
                for key in keys if (value := row.get(key)) is not None or key in row}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rt = self._entry.runtime_data
        last = rt.reflection.last or {}
        curious = rt.curiosity.listing()
        timings = (rt.ai.voice_timings.describe()
                   if rt.options.get("voice_timing_diagnostics") else [])
        guest = rt.speech.guest_mode
        sessions = [] if guest else sorted(rt.sessions.describe(), key=lambda row: row["last_activity"], reverse=True)
        reliability = mind_reliability(rt)
        authority = mind_authority(rt)
        return {
            "house_language_text": bool(rt.options.get("house_language_text", True)),
            "details_revision": self._details_revision,
            "sentient_updates": rt.updates.status(),
            "live_voice_check_enabled": rt.options.get(CONF_LIVE_VOICE_CHECK, True) and not rt.speech.guest_mode,
            "voice_check": None if rt.speech.guest_mode or not rt.options.get(CONF_LIVE_VOICE_CHECK, True) else rt.voice_checks.status(),
            "voice_timing_enabled": bool(rt.options.get("voice_timing_diagnostics")) and not rt.speech.guest_mode,
            "conversation_quality": (_conversation_quality(rt) if rt.options.get("voice_timing_diagnostics")
                                     and not rt.speech.guest_mode else {}),
            # each speaker's usual reply time and runs that heard nothing (Voice Nodes, cards); detail on the Mind page
            "voice_runs": _voice_runs(rt),
            # 1.78: how many features are working, quiet or in trouble (the dashboard's Features ring)
            "features": _features(rt),
            # the totals cards show; each flagged turn is on the Mind page (sentient/mind/details)
            "reliability": {k: v for k, v in reliability.items() if k != "recent"},
            "guest_mode": rt.speech.guest_mode,
            # contact sensors the Security overview leaves out
            "perimeter_ignore": [e for e in rt.options.get("perimeter_ignore") or [] if e.startswith("binary_sensor.")],
            "voice_timings": [] if guest else [
                {"total_ms": row["total_ms"], "slowest_stage": max(row["stages_ms"], key=row["stages_ms"].get, default=None)}
                for row in timings[:10]
            ],
            "voice_sessions": [self._compact(row, ("conversation_id", "state", "topic", "last_activity"))
                               for row in sessions[:5]],
            # the score; each question and the trend are on the Mind page
            "self_test": {k: v for k, v in mind_self_test(rt).items() if k not in ("results", "history")},
            "cognitive_authority": {k: v for k, v in authority.items() if k in AUTHORITY_ON_SENSOR},
            "security_event_feedback_enabled": rt.security_events.on("security_event_feedback"),
            "thoughts": rt.reflection.thoughts_for_display(),
            "learned_overnight": last.get("memories") or [],
            "last_reflection": last.get("time"),
            "wondering": curious["wondering"],
            "asked": curious["asked"],
            "follow_ups": rt.loops.listing(),
            "to_pass_on": [q["text"] for q in rt.followyou.queue if q.get("source") != "thought"],
            "ai": rt.ai.describe(),
            "lessons": [m.text for m in rt.memory.items if m.category == "correction"][-10:],
            "appliances": rt.appliances.listing(),
            "style_feedback": bool(rt.options.get("style_feedback", True)),
            "style_notes": [n.strip() for n in str(rt.options.get("style_notes") or "").splitlines() if n.strip()],
            "talking": {
                "style": rt.options.get("conversation_style", "brief"),
                "carry_on_minutes": rt.options.get("carry_on_minutes", 0),
                "focused_tools": bool(rt.options.get("focused_tools")),
                "ask_later": bool(rt.options.get("ask_later")),
            },
            "self": rt.selfaware.summary(fresh=False) if getattr(rt, "selfaware", None) is not None else None,
            "proposals": [*(rt.proposals.listing() if getattr(rt, "proposals", None) is not None else []),
                          *(rt.ideas.listing() if getattr(rt, "ideas", None) is not None else [])],
            "goals": [*(rt.goal_plans.listing() if getattr(rt, "goal_plans", None) is not None and rt.goal_plans.enabled else []),
                      *(rt.goals.listing() if getattr(rt, "goals", None) is not None and rt.goals.enabled else [])],
            "ask_later": [] if rt.speech.guest_mode or not rt.options.get("ask_later") or rt.threads is None
            else [{"question": t["question"], "about": t["about"], "due": t["due"]} for t in rt.threads.waiting()],
        }


class HouseSensor(_Base):
    """Asleep or awake: when everyone went to bed, and when someone was up."""

    _attr_icon = "mdi:home-heart"
    _attr_device_class = "enum"
    _attr_options = ["awake", "asleep"]

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "house")

    async def async_added_to_hass(self) -> None:
        from .sleep import EVENT_SLEEP

        self.async_on_remove(self.hass.bus.async_listen(EVENT_SLEEP, self._changed))
        for owner in (self._entry.runtime_data.sleep, self._entry.runtime_data.mornings):
            if owner is None:
                continue
            listeners = owner.listeners  # the mornings tell it when a phone's next alarm moves
            listeners.append(self.async_write_ha_state)
            self.async_on_remove(lambda listeners=listeners: listeners.remove(self.async_write_ha_state)
                                 if self.async_write_ha_state in listeners else None)

    @callback
    def _changed(self, _event: Event) -> None:
        self.async_write_ha_state()

    @property
    def icon(self) -> str:
        return "mdi:sleep" if self._entry.runtime_data.sleep.asleep else "mdi:home-heart"

    @property
    def native_value(self) -> str:
        return "asleep" if self._entry.runtime_data.sleep.asleep else "awake"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sleep = self._entry.runtime_data.sleep
        usual = sleep.usual()
        out = {"since": sleep.since, "usual_bedtime": usual["bedtime"], "usual_up": usual["up"],
               "ignoring": [r["name"] for r in sleep.never_rests()]}
        mornings = self._entry.runtime_data.mornings
        if mornings is not None and mornings.enabled:
            from .const import CONF_PREHEAT

            alarm = mornings.next_alarm()
            out["next_alarm"] = alarm.isoformat() if alarm is not None else None
            out["warm_by_alarm"] = bool(alarm is not None and self._entry.runtime_data.options.get(CONF_PREHEAT))
        return out


class ScreenSensor(_Base):
    """What a wall tablet's Sentient screen shows: alert, notice, morning or idle."""

    _attr_icon = "mdi:tablet-dashboard"
    _attr_device_class = "enum"
    _attr_options = ["idle", "morning", "notice", "alert"]

    def __init__(self, entry: SentientConfigEntry) -> None:
        super().__init__(entry, "screen")

    async def async_added_to_hass(self) -> None:
        from .screen import EVENT_SCREEN

        self.async_on_remove(self.hass.bus.async_listen(EVENT_SCREEN, self._changed))
        self.async_on_remove(self.hass.bus.async_listen(EVENT_WATCH_CHANGED, self._changed))
        self.async_on_remove(async_track_time_interval(self.hass, self._changed, timedelta(minutes=5)))

    @callback
    def _changed(self, _event: Any = None) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        return self._entry.runtime_data.screen.mode()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self._entry.runtime_data.screen.describe()
        return {"cards": d["cards"], "morning": d["morning"], "coming_up": d["coming_up"]}

AUTHORITY_ON_SENSOR = ("switched_on", "deciding", "earned", "progress", "why")


def _compact(row: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {key: value[:240] if isinstance(value, str) else value
            for key in keys if (value := row.get(key)) is not None or key in row}


def mind_self_test(rt) -> dict[str, Any]:
    """The last self-test as anyone who can read the Mind sensor may see it: the score, each question and the
    trend, with no answers or tool details (those are for administrators)."""
    if rt.speech.guest_mode:
        return {"enabled": False, "results": [], "history": []}
    summary = rt.selftest.summary()
    return {**summary,
            "results": [_compact(row, ("key", "kind", "question", "right", "expected", "outcome", "ms"))
                        for row in summary.get("results", [])],
            "history": [_compact(row, ("time", "right", "total", "unverified", "failed"))
                        for row in summary.get("history", [])]}


def mind_reliability(rt) -> dict[str, Any]:
    return {"enabled": False} if rt.speech.guest_mode or rt.reliability is None else rt.reliability.summary()


def mind_authority(rt) -> dict[str, Any]:
    if rt.speech.guest_mode or not rt.incidents.enabled:
        return {}
    return {**rt.incidents.authority(), "heads_up": rt.incidents.authority("night_heads_up")}


def mind_learning(rt) -> dict[str, Any]:
    """The learning and review measures (administrators, on the Mind page). They go through every kept camera
    event and review, so they're only worked out when asked for. Aggregates only: no names, pictures, words or ids."""
    if rt.speech.guest_mode:
        return {}
    from .effectiveness import report as learning_report

    cognitive = (rt.incidents.cognitive.summary()
                 if rt.options.get("cognitive_shadow") and rt.options.get("security_incidents")
                 and getattr(rt.incidents, "cognitive", None) else {})
    intents = rt.intents.summary() if getattr(rt, "intents", None) else {}
    timings = rt.ai.voice_timings.describe() if rt.options.get("voice_timing_diagnostics") else []
    last = rt.reflection.last or {}
    return {
        "incident_review_quality": rt.incidents.reviewed_outcomes(),
        "learning_effectiveness": learning_report(cognitive=cognitive, intents=intents, voice_timings=timings,
                                                  selftest_history=getattr(getattr(rt, "writeups", None), "test_history", [])),
        "security_review_quality": (_security_review_quality(rt) if rt.security_events.on("security_event_feedback")
                                    else {}),
        "cognitive_shadow": cognitive,  # never authorises alerts
        "action_intents": intents,
        "overnight_learning": last.get("learning") or {},
    }


def _security_review_quality(rt) -> dict[str, Any]:
    """Only aggregate private correction samples; never export event IDs."""
    from .outcome_learning import reviewed_feedback

    return reviewed_feedback(list(rt.security_events.items.values()))


def _who_where(hass, rt) -> list[dict[str, Any]]:
    from .whereabouts import who_where

    try:
        return who_where(hass, rt)
    except Exception:  # noqa: BLE001 - a best guess is never worth breaking the sensor for
        return []


def _room_trackers(hass, options) -> list[dict[str, Any]]:
    from .room_trackers import describe

    return describe(hass, options)


def _voice_runs(rt) -> dict[str, Any]:
    from .voice_runs import of

    runs = of(rt)
    return runs.compact() if runs is not None else {}


def _features(rt) -> dict[str, int]:
    usage = getattr(rt, "usage", None)
    return usage.health(rt.ai)["totals"] if usage is not None else {}


def _conversation_quality(rt) -> dict[str, Any]:
    from .conversation_quality import of

    summary = of(rt).summary()
    if not rt.options.get("prompt_cache_order", True):
        summary["speed"]["prompt_same"] = None
    return summary
