"""Watches: "keep an eye on X until Y and tell me if Z".

Two kinds, both event-driven:

* **state** — free. Fires when an entity reaches a state or crosses a number
  ("tell me when the washing machine finishes", "...if the bedroom goes above 24").
* **camera** — uses the configured AI task, but only when that camera's own
  motion/object sensors trigger, never on a timer, and with a cooldown.

Watches persist across restarts and expire on their own.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import logging
import re
from typing import TYPE_CHECKING, Any
import uuid

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.const import EVENT_STATE_CHANGED, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_point_in_utc_time, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .language import write_in_line
from .ai import TEXT_JOB_ATTEMPTS, async_generate
from .drive import cars_context
from .numeric import finite_float
from .storage import async_flush_pending
from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_SECOND_OPINION,
    CONF_LOOK_CACHE,
    CONF_CAMERA_PREFILTER,
    DEFAULT_LOOK_CACHE,
    CONF_CAMERA_COOLDOWN,
    CONF_DAILY_AI_LIMIT,
    CONF_REMINDER_DURATION_SECONDS,
    CONF_REMINDER_REPEAT_SECONDS,
    CONF_REPEAT_REMINDERS,
    DEFAULT_CAMERA_COOLDOWN,
    DEFAULT_DAILY_AI_LIMIT,
    DEFAULT_REMINDER_DURATION_SECONDS,
    DEFAULT_REMINDER_REPEAT_SECONDS,
    DOMAIN,
    EVENT_WATCH_CHANGED,
    EVENT_WATCH_FIRED,
    EVENT_WATCH_EXPIRED,
)

if TYPE_CHECKING:
    from .speech import SpeechRouter

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
KIND_STATE = "state"
KIND_SEQUENCE = "sequence"
CONF_SEQUENCE_WATCHES = "sequence_watches"
MAX_SEQUENCE_WATCHES = 20
KIND_CAMERA = "camera"
KIND_REMINDER = "reminder"
LATE_REMINDER = timedelta(minutes=15)  # still say a reminder missed during a restart
DEFAULT_STATE_HOURS = 12
DEFAULT_CAMERA_HOURS = 2
MAX_HOURS = 24 * 7
_TRIGGER_CLASSES = {"motion", "occupancy", "presence"}
PREFILTER_CHANGED = 0.06  # share of the picture that must look different before the AI is asked again
SPOT_RETRY_WINDOW = timedelta(seconds=8)
SPOT_RETRY_TIMEOUT = 5
_IGNORED = {STATE_UNAVAILABLE, STATE_UNKNOWN}
_FRESH_IMAGE = re.compile(
    r"\b(?:now|currently|at the moment|(?:fresh|live|latest|current) (?:image|snapshot|view|feed)|"
    r"(?:look|check) again)\b",
    re.IGNORECASE,
)
CONF_WATCH_ACTIONS = "watch_actions"  # setting: watches and reminders can do things, not just say them

_STOP_REMINDER = re.compile(
    r"(?:please )?(?:stop reminding me|stop waking me|stop (?:the )?(?:repeating |current )?reminders?|"
    r"przestań (?:mi )?przypominać|przestań mnie budzić|nie przypominaj|wyłącz przypomnienie)"
)
_ACKNOWLEDGE_REMINDER = {
    "yes i know", "i know", "i remember", "i understand", "i've taken note", "thanks for the reminder",
    "thank you for the reminder", "już wiem", "tak wiem", "już pamiętam", "już zrozumiałem", "już zrozumiałam",
    "już wstałem", "już wstałam", "dziękuję za przypomnienie",
}


def asks_for_fresh_image(text: str) -> bool:
    """Tell whether the request explicitly asks for a new camera image."""
    return bool(_FRESH_IMAGE.search(text))


def reminder_dismissal(text: str) -> str | None:
    """Recognise a complete stop request or acknowledgement in a voice turn."""
    words = " ".join(re.findall(r"[\w']+", text.casefold().replace("’", "'")))
    if _STOP_REMINDER.fullmatch(words):
        return "stop"
    if words in _ACKNOWLEDGE_REMINDER:
        return "acknowledge"
    return None


@dataclass
class Watch:
    """One thing being kept an eye on."""

    what: str
    kind: str
    entity_id: str
    until: str
    to_state: str | None = None
    above: float | None = None
    below: float | None = None
    question: str | None = None
    look_for: str | None = None
    message: str | None = None
    repeat: bool = False
    priority: str = "normal"
    speaker: str | None = None
    triggers: list[str] = field(default_factory=list)
    spot: str | None = None
    do: list[dict[str, Any]] = field(default_factory=list)  # actions to carry out when it fires ("watches can act")
    only_if: str | None = None  # ...and only if this is in only_if_state when it fires
    only_if_state: str | None = None
    hold_minutes: float | None = None  # the state must last this long ("open for 10 minutes")
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:6])
    created: str = field(default_factory=lambda: dt_util.utcnow().isoformat())
    fired: int = 0
    checks: int = 0
    second_opinions: int = 0
    last_checked: str | None = None
    last_result: str | None = None
    delivery_retries: int = 0
    repeat_seconds: float = DEFAULT_REMINDER_REPEAT_SECONDS
    duration_seconds: float = DEFAULT_REMINDER_DURATION_SECONDS

    sequence: list[str] = field(default_factory=list)
    sequence_seconds: int = 0
    sequence_owner: str | None = None
    sequence_assist: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def until_dt(self) -> datetime:
        return dt_util.parse_datetime(self.until) or dt_util.utcnow()

    @property
    def reminder_deadline(self) -> datetime:
        return self.until_dt + timedelta(seconds=self.duration_seconds)

    @property
    def reminder_interval(self) -> timedelta:
        return timedelta(seconds=min(self.repeat_seconds, self.duration_seconds))

    @property
    def reminder_active(self) -> bool:
        return (self.kind == KIND_REMINDER and self.repeat and self.fired > 0
                and dt_util.utcnow() < self.reminder_deadline)

    def summary(self) -> dict[str, Any]:
        """Friendly view for people and AI: local times, no internals."""
        return {
            "id": self.id,
            "what": self.what,
            "kind": self.kind,
            "until": local_when(self.until_dt),
            "minutes_left": max(0, round((self.until_dt - dt_util.utcnow()).total_seconds() / 60)),
            "times_fired": self.fired,
            "checks": self.checks,
            "second_opinions": self.second_opinions,
            "last_result": self.last_result,
            **({"sequence": self.sequence, "window_seconds": self.sequence_seconds}
               if self.kind == KIND_SEQUENCE else {}),
            **({
                "status": "active" if self.reminder_active else "scheduled",
                "repeat_seconds": self.repeat_seconds,
                "duration_seconds": self.duration_seconds,
                "max_minutes": self.duration_seconds / 60,
            } if self.kind == KIND_REMINDER and self.repeat else {}),
            **({"speaker": self.speaker} if self.kind == KIND_REMINDER and self.speaker else {}),
            **({"then": self.do_words} if self.do else {}),
            **({"only_if": self.only_if_words or f"{self.only_if} is {self.only_if_state or 'on'}"} if self.only_if else {}),
            **({"for_minutes": self.hold_minutes} if self.hold_minutes else {}),
        }

    do_words: str = ""  # the actions in plain words, for the voice and the page
    only_if_words: str = ""  # the condition in plain words ("the back door is open")


_IMAGE_WORDS = re.compile(r"\s*\b(?:in|from|within|on) (?:this|the) (?:current |still |cropped )?"
                          r"(?:image|photo|picture|frame|snapshot)\b", re.I)


def camera_voice(answer: str) -> str:
    """A live look said "I can't see any rabbits in this image" (14 Dec): someone asked about the garden, not a
    picture. Keep the answer scoped to the camera's view, without the image talk."""
    if not answer:
        return answer
    return _IMAGE_WORDS.sub(" on the camera", answer).strip()


_OBJECTS = {"car": "car", "cars": "car", "van": "van", "vans": "van", "person": "person", "people": "person",
            "someone": "person", "anyone": "person", "somebody": "person", "cat": "cat", "cats": "cat", "dog": "dog",
            "dogs": "dog", "fox": "fox", "foxes": "fox", "bike": "bike", "motorbike": "motorbike", "parcel": "parcel",
            "parcels": "parcel", "delivery": "delivery driver", "lorry": "lorry", "truck": "truck"}


def _object_in(text: str | None) -> str | None:
    """'watch for any more cars appearing' -> 'car' (what a camera should look for), or None."""
    for word in re.findall(r"[a-z]+", (text or "").lower()):
        if word in _OBJECTS:
            return _OBJECTS[word]
    return None


def _camera_near(hass: HomeAssistant, entity_id: str) -> str | None:
    """The one camera in the same area as *entity_id* (a drive sensor -> the drive camera), else None."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    ents, devs = er.async_get(hass), dr.async_get(hass)

    def area(eid: str) -> str | None:
        entry = ents.async_get(eid)
        if entry is None:
            return None
        if entry.area_id:
            return entry.area_id
        device = devs.async_get(entry.device_id) if entry.device_id else None
        return device.area_id if device else None

    where = area(entity_id)
    if where is None:
        return None
    found = [st.entity_id for st in hass.states.async_all("camera") if area(st.entity_id) == where]
    return found[0] if len(found) == 1 else None


def local_when(when: datetime) -> str:
    """'5:18pm today', '7:30am tomorrow' or '9am on Friday 23 October', in local time.

    12-hour wording because voice models read it aloud more reliably than 17:18.
    """
    local = dt_util.as_local(when)
    hour = local.hour % 12 or 12
    clock = f"{hour}{'' if local.minute == 0 else f':{local.minute:02d}'}{'am' if local.hour < 12 else 'pm'}"
    days = (local.date() - dt_util.now().date()).days
    if days == 0:
        return f"{clock} today"
    if days == 1:
        return f"{clock} tomorrow"
    if days == -1:
        return f"{clock} yesterday"
    return f"{clock} on {local:%A} {local.day} {local:%B}"


def parse_until(value: str | None, minutes: float | None, default_hours: float) -> datetime:
    """'18:00', '6pm', an ISO time, or N minutes from now -> an aware UTC datetime."""
    now = dt_util.utcnow()
    if minutes:
        return now + timedelta(minutes=min(float(minutes), MAX_HOURS * 60))
    if value:
        text = value.strip().lower().replace(".", ":")
        parsed = dt_util.parse_datetime(text)
        if parsed:
            return dt_util.as_utc(parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_util.get_default_time_zone()))
        m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text)
        if m:
            hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
            if ampm == "pm" and hour < 12:
                hour += 12
            if ampm == "am" and hour == 12:
                hour = 0
            if hour < 24 and minute < 60:
                local_now = dt_util.now()
                target = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if target <= local_now:
                    target += timedelta(days=1)
                return dt_util.as_utc(target)
    return now + timedelta(hours=default_hours)


def resolve_entity(hass: HomeAssistant, text: str, prefer_domain: str | None = None) -> str | None:
    """Entity id, friendly name or area name -> entity id."""
    text = (text or "").strip()
    if not text:
        return None
    if prefer_domain == "camera":
        from .security_voice import camera_named

        if camera := camera_named(hass, text):
            return camera
        # Watch creation still accepts an exact non-camera entity and resolves its nearby camera.
        return text if hass.states.get(text) is not None else None
    if hass.states.get(text) is not None:
        return text
    needle = text.lower().removeprefix("the ").strip()
    states = hass.states.async_all(prefer_domain) if prefer_domain else hass.states.async_all()
    exact = [s for s in states if (s.name or "").lower() == needle]
    if exact:
        return exact[0].entity_id
    words = needle.split()
    partial = [
        s for s in states
        if all(w in f"{(s.name or '').lower()} {s.entity_id}" for w in words)
    ]
    if partial:
        # shortest name is usually the main entity ("Garden" over "Garden HD stream")
        return min(partial, key=lambda s: len(s.name or s.entity_id)).entity_id
    if prefer_domain:
        areas = ar.async_get(hass)
        for area in areas.async_list_areas():
            if area.name.lower() == needle:
                ent_reg = er.async_get(hass)
                for entry in er.async_entries_for_area(ent_reg, area.id):
                    if entry.domain == prefer_domain:
                        return entry.entity_id
    return None


def camera_triggers(hass: HomeAssistant, camera: str, look_for: str | None) -> list[str]:
    """Motion/object sensors on the camera's own device; object-specific ones if they exist."""
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get(camera)
    if entry is None or entry.device_id is None:
        return []
    sensors = []
    for e in er.async_entries_for_device(ent_reg, entry.device_id):
        if e.domain != "binary_sensor" or e.disabled_by:
            continue
        state = hass.states.get(e.entity_id)
        device_class = (state.attributes.get("device_class") if state else None) or e.device_class or e.original_device_class
        if device_class in _TRIGGER_CLASSES:
            sensors.append(e.entity_id)
    if look_for:
        word = look_for.lower().rstrip("s")
        specific = [s for s in sensors if word in s.lower()]
        if specific:
            return specific
    motion = [
        s for s in sensors
        if ((st := hass.states.get(s)) is not None and st.attributes.get("device_class") == "motion")
    ]
    return motion or sensors


@dataclass
class SequenceWindow:
    """Track ordered rising edges; a reporting gap cannot prove absence."""

    deadline: datetime
    privacy_stamp: tuple[int, int]
    steps_seen: int = 1
    observations: list[tuple[str, datetime]] = field(default_factory=list)
    gap: bool = False


class WatchManager:
    """Owns all watches for a Sentient entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], speech: SpeechRouter) -> None:
        self.hass = hass
        self._looks: dict[tuple, tuple[datetime, dict[str, Any]]] = {}  # recent camera answers
        self._cache_generation = 0
        self._stopped = False
        self._prints: dict[str, list[int]] = {}  # check/watch -> thumbnail at its last AI look
        self.skipped = 0  # AI looks saved because the picture hadn't changed
        self.options = options
        self.speech = speech
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.watches")
        self._watches: dict[str, Watch] = {}
        self._busy: set[str] = set()
        self._delivering: dict[str, Watch] = {}  # cancellable one-shot reminders in flight
        self._unsubs: list = []
        self._sequence_windows: dict[str, SequenceWindow] = {}
        self._timers: dict[str, Any] = {}
        self._holds: dict[str, Any] = {}  # watch id -> timer waiting for a state to last
        self._held: set[str] = set()  # repeating watches that already fired for the current stretch
        self.spots: Any = None  # set by the runtime
        self.ai_day: str = dt_util.now().date().isoformat()
        self._ai_checks = 0
        self.gate: Any = None  # the runtime's AIGate: the meter and today's limit
        self.runtime_getter: Any = None  # set by the runtime, for the timeline

    # ----- lifecycle ---------------------------------------------------------------
    async def async_start(self) -> None:
        self._stopped = False
        data = await self._store.async_load() or {}
        changed = False
        for item in data.get("watches", []):
            try:
                watch = Watch(**item)
            except TypeError:
                continue
            # Automatically selected spots were stored as their normalised
            # keys. Follow a legacy key only on its original camera.
            if watch.spot and self.spots is not None and (new := self.spots.renamed.get(watch.spot)):
                if self.spots.spots[new]["camera"] == watch.entity_id:
                    watch.spot = new
                    changed = True
            self._watches[watch.id] = watch
        if data.get("ai_day") == self.ai_day:
            self._ai_checks = int(data.get("ai_checks", 0))
        if changed:
            self._save()
        self.configure_reminders(self.options)
        now = dt_util.utcnow()
        for watch in self.watches:
            if watch.kind != KIND_REMINDER:
                continue
            if watch.until_dt > now:
                self._schedule(watch)
                continue
            deadline = watch.reminder_deadline if watch.repeat else watch.until_dt + LATE_REMINDER
            if now >= deadline:
                self.cancel(watch.id)
            elif watch.reminder_active:
                self._schedule(watch, now + min(deadline - now, watch.reminder_interval))
            else:
                self.hass.async_create_task(self._async_fire(watch, None, None))
        self._expire()
        for watch in [w for w in self._watches.values() if w.kind == KIND_STATE and w.hold_minutes]:
            if (st := self.hass.states.get(watch.entity_id)) is not None and self._state_met(watch, st):
                self._hold(watch)  # it was already so before the restart: count the time again from now
        self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._on_state_changed))
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        self._delivering.clear()
        self.clear_camera_cache()
        while self._unsubs:
            self._unsubs.pop()()
        for unsub in self._timers.values():
            unsub()
        self._timers.clear()
        self._sequence_windows.clear()
        for unsub in self._holds.values():
            unsub()
        self._holds.clear()

    @callback
    def configure_reminders(self, options: dict[str, Any]) -> None:
        self.options = options
        if not options.get(CONF_SEQUENCE_WATCHES, False):
            for watch in self.watches:
                if watch.kind == KIND_SEQUENCE:
                    self.cancel(watch.id)
        if options.get(CONF_REPEAT_REMINDERS, True):
            return
        for watch in self.watches:
            if watch.kind == KIND_REMINDER and watch.repeat:
                if watch.fired:
                    self.cancel(watch.id)
                else:
                    watch.repeat = False
                    self._save()

    async def async_flush(self) -> None:
        await async_flush_pending([self._store])

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {
                "watches": [w.as_dict() for w in self._watches.values()],
                "ai_day": self.ai_day,
                "ai_checks": self._ai_checks,
            },
            2,
        )
        self.hass.bus.async_fire(EVENT_WATCH_CHANGED, {"count": len(self._watches)})

    @property
    def watches(self) -> list[Watch]:
        return sorted(self._watches.values(), key=lambda w: w.until)

    # ----- create / cancel ------------------------------------------------------------
    def add(
        self,
        what: str,
        entity: str,
        *,
        to_state: str | None = None,
        above: float | None = None,
        below: float | None = None,
        question: str | None = None,
        look_for: str | None = None,
        message: str | None = None,
        until: str | None = None,
        minutes: float | None = None,
        repeat: bool = False,
        priority: str = "normal",
        speaker: str | None = None,
        wake_on: str | list[str] | None = None,
        spot: str | None = None,
        do: list[dict[str, Any]] | None = None,
        only_if: str | None = None,
        only_if_state: str | None = None,
        hold_minutes: float | None = None,
        preview: bool = False,
    ) -> Watch:
        # something to look for, with nothing to wait for on a device, is a camera watch: "watch for cars by the
        # gate" named the gate, and the gate sensor was picked instead of the gate camera (21 Nov, three retries)
        is_camera = bool(question) or entity.startswith("camera.") or (
            bool(look_for) and to_state is None and above is None and below is None)
        entity_id = resolve_entity(self.hass, entity, "camera" if is_camera else None) or (
            resolve_entity(self.hass, entity) if is_camera else None
        )
        if entity_id is None:
            raise HomeAssistantError(f"I can't find anything called '{entity}'")
        # 23 Nov: "watch for any more cars appearing next to me" took three retries — first a sensor with nothing to
        # wait for, then a camera with no question. What to look for is in the request itself.
        seen = look_for or _object_in(what)
        if (not entity_id.startswith("camera.") and seen and to_state is None and above is None and below is None
                and (camera := _camera_near(self.hass, entity_id)) is not None):
            entity_id = camera
        kind = KIND_CAMERA if entity_id.startswith("camera.") else KIND_STATE
        if kind == KIND_CAMERA and not question and seen:
            question = f"Can you see a {seen.strip()}?"
        if kind == KIND_CAMERA and not question:
            raise HomeAssistantError("A camera watch needs a question, e.g. 'Are the cats near the rabbit pen?'")
        if kind == KIND_STATE and to_state is None and above is None and below is None:
            raise HomeAssistantError("Say what to wait for: a state, or a number to go above or below")
        triggers: list[str] = []
        if kind == KIND_CAMERA:
            if wake_on:
                for item in [wake_on] if isinstance(wake_on, str) else wake_on:
                    found = resolve_entity(self.hass, item, "binary_sensor")
                    if found is None or not found.startswith("binary_sensor."):
                        raise HomeAssistantError(f"I can't find a sensor called '{item}' to wake on")
                    triggers.append(found)
            else:
                triggers = camera_triggers(self.hass, entity_id, look_for)
        spot_key = None
        if kind == KIND_CAMERA and self.spots is not None:
            if spot:
                spot_key = self.spots.find_exact(spot)
                if not spot_key or self.spots.spots[spot_key]["camera"] != entity_id:
                    raise HomeAssistantError(f"There's no spot called '{spot}' on that camera yet")
            else:
                spot_key = self.spots.find_in(entity_id, f"{what} {question or ''}")
        when = parse_until(until, minutes, DEFAULT_CAMERA_HOURS if kind == KIND_CAMERA else DEFAULT_STATE_HOURS)
        watch = Watch(
            what=" ".join(what.split())[:120] or entity_id,
            kind=kind,
            entity_id=entity_id,
            until=when.isoformat(),
            to_state=to_state,
            above=above,
            below=below,
            question=question,
            look_for=look_for,
            message=message,
            repeat=repeat,
            priority=priority,
            speaker=speaker,
            triggers=triggers,
            spot=spot_key,
            do=list(do or []),
            only_if=only_if,
            only_if_state=only_if_state,
            hold_minutes=hold_minutes if kind == KIND_STATE and hold_minutes and hold_minutes > 0 else None,
        )
        if not preview:
            self.commit_watch(watch)
        return watch

    def add_reminder(
        self,
        message: str,
        *,
        until: str | None = None,
        minutes: float | None = None,
        speaker: str | None = None,
        priority: str = "urgent",
        repeat: bool = False,
        repeat_seconds: float | None = None,
        duration_seconds: float | None = None,
        do: list[dict[str, Any]] | None = None,
        only_if: str | None = None,
        only_if_state: str | None = None,
        preview: bool = False,
    ) -> Watch:
        """Say something at a time. People asked for it, so by default it gets through quiet hours."""
        message = " ".join((message or "").split())
        if not message and not do:
            raise HomeAssistantError("What should I remind you about?")
        if repeat and do:
            raise HomeAssistantError("Only spoken reminders can repeat.")
        if repeat and not self.options.get(CONF_REPEAT_REMINDERS, True):
            raise HomeAssistantError("Repeating spoken reminders are switched off in Settings.")
        if not until and not minutes and repeat and (first := finite_float(repeat_seconds)) and first >= 1:
            minutes = first / 60  # "every two minutes for six minutes": the first one comes after the first interval
        if not until and not minutes:
            raise HomeAssistantError("When should I remind you?")
        when = parse_until(until, minutes, 1)
        interval, duration = DEFAULT_REMINDER_REPEAT_SECONDS, DEFAULT_REMINDER_DURATION_SECONDS
        if repeat:
            interval = finite_float(repeat_seconds if repeat_seconds is not None else
                                    self.options.get(CONF_REMINDER_REPEAT_SECONDS) or DEFAULT_REMINDER_REPEAT_SECONDS)
            duration = finite_float(duration_seconds if duration_seconds is not None else
                                    self.options.get(CONF_REMINDER_DURATION_SECONDS) or DEFAULT_REMINDER_DURATION_SECONDS)
            if interval is None or duration is None or min(interval, duration) < 1:
                raise HomeAssistantError("The repeat interval and duration must each be at least one second.")
            try:
                _ = when + timedelta(seconds=duration)
            except OverflowError as err:
                raise HomeAssistantError("The reminder end time is outside the supported date range.") from err
        watch = Watch(
            what=(message or "a check")[:120], kind=KIND_REMINDER, entity_id="", until=when.isoformat(),
            message=message or None, priority=priority, speaker=speaker, repeat=repeat,
            repeat_seconds=interval, duration_seconds=duration,
            do=list(do or []), only_if=only_if, only_if_state=only_if_state,
        )
        if not preview:
            self.commit_watch(watch)
        return watch

    def commit_watch(self, watch: Watch) -> None:
        """Store and start a watch already prepared by the normal validation path."""
        if watch.kind == KIND_REMINDER and not self.options.get(CONF_REPEAT_REMINDERS, True):
            watch.repeat = False
        self._words(watch)
        self._watches[watch.id] = watch
        if watch.kind == KIND_REMINDER:
            self._schedule(watch)
        elif watch.hold_minutes and (st := self.hass.states.get(watch.entity_id)) is not None and self._state_met(watch, st):
            self._hold(watch)
        self._save()

    def _schedule(self, watch: Watch, when: datetime | None = None) -> None:
        @callback
        def _due(_now: datetime) -> None:
            self._timers.pop(watch.id, None)
            self.hass.async_create_task(self._async_fire(watch, None, None))

        self._timers[watch.id] = async_track_point_in_utc_time(self.hass, _due, when or watch.until_dt)

    def dismiss_reminders(self, reminder_id: str | None = None) -> int:
        """Stop the repeating reminders that are active now, including between announcements."""
        active = [watch.id for watch in self._watches.values()
                  if watch.reminder_active and (reminder_id is None or watch.id == reminder_id)]
        for active_id in active:
            self.cancel(active_id)
        return len(active)

    def cancel(self, id_or_words: str, *, sequence_user=...) -> Watch | None:
        def permitted(watch):
            return (watch.kind != KIND_SEQUENCE or sequence_user is ...
                    or self.sequence_readable(watch, sequence_user))

        watch = self._watches.get(id_or_words) or self._delivering.get(id_or_words)
        if watch is not None and not permitted(watch):
            return None
        if watch is None:
            words = set(re.findall(r"[a-z0-9]+", id_or_words.lower())) - {"the", "a", "watch", "watching", "on", "for"}
            best, score = None, 0
            for w in (*self._watches.values(), *self._delivering.values()):
                if not permitted(w):
                    continue
                hay = set(re.findall(r"[a-z0-9]+", f"{w.what} {w.entity_id} {w.look_for or ''}".lower()))
                s = len(words & hay)
                if s > score:
                    best, score = w, s
            watch = best
        if watch is not None:
            self._watches.pop(watch.id, None)
            self._sequence_windows.pop(watch.id, None)
            self._delivering.pop(watch.id, None)
            if (unsub := self._timers.pop(watch.id, None)) is not None:
                unsub()
            if (unsub := self._holds.pop(watch.id, None)) is not None:
                unsub()
            self._save()
        return watch

    @callback
    def _tick(self, _now: datetime) -> None:
        self._expire()

    def _expire(self) -> None:
        now = dt_util.utcnow()
        gone = [w for w in self._watches.values() if w.until_dt <= now and w.kind != KIND_REMINDER]
        for w in gone:
            self._watches.pop(w.id, None)
            self._sequence_windows.pop(w.id, None)
            if (unsub := self._timers.pop(w.id, None)) is not None:
                unsub()
            if (unsub := self._holds.pop(w.id, None)) is not None:
                unsub()
            _LOGGER.debug("Watch expired: %s", w.what)
            if not w.fired and now - w.until_dt < timedelta(minutes=30):  # not one long gone over a restart
                self.hass.bus.async_fire(EVENT_WATCH_EXPIRED, {"id": w.id, "what": w.what, "entity_id": w.entity_id})
        if gone:
            self._save()

    def sequence_readable(self, watch: Watch, user) -> bool:
        if (not user or not user.is_active or not user.is_admin or user.system_generated
                or getattr(self.speech, "guest_mode", False)
                or not all(user.permissions.check_entity(eid, POLICY_READ) for eid in watch.sequence)):
            return False
        if watch.sequence_assist:
            from .llm_api import _exposed

            return all(_exposed(self.hass, eid) for eid in watch.sequence)
        return True

    def add_sequence(self, what: str, sequence: list[str], seconds: int, hours: int,
                     *, user=None, assist=False) -> Watch:
        """Watch for a missing final rising edge after the other edges occurred."""
        if getattr(self.speech, "guest_mode", False) or not self.options.get(CONF_SEQUENCE_WATCHES, False):
            raise HomeAssistantError("Sequence watches are off in Sentient settings.")
        if not (1 <= len(what.strip()) <= 120 and 2 <= len(sequence) <= 5
                and len(set(sequence)) == len(sequence)
                and 10 <= seconds <= 3600 and 1 <= hours <= 24):
            raise HomeAssistantError("Use 2 to 5 distinct sensors, a 10 to 3600 second window and up to 24 hours.")
        if any(not eid.startswith("binary_sensor.") or self.hass.states.get(eid) is None for eid in sequence):
            raise HomeAssistantError("All sequence steps must be existing binary sensors.")
        if sum(w.kind == KIND_SEQUENCE for w in self.watches) >= MAX_SEQUENCE_WATCHES:
            raise HomeAssistantError("Cancel a sequence watch before adding another.")
        watch = Watch(what=what.strip(), kind=KIND_SEQUENCE, entity_id=sequence[0],
                      until=(dt_util.utcnow() + timedelta(hours=hours)).isoformat(),
                      sequence=list(sequence), sequence_seconds=seconds, repeat=True,
                      sequence_owner=user.id if user else None, sequence_assist=assist)
        if (assist or user is not None) and not self.sequence_readable(watch, user):
            raise HomeAssistantError("Sequence sensors are not readable for this administrator.")
        self.commit_watch(watch)
        return watch

    @callback
    def _sequence_edge(self, watch: Watch, entity_id: str, old: State | None,
                       new: State | None, now: datetime) -> None:
        from .request_evidence import privacy_stamp

        if entity_id not in watch.sequence or now >= watch.until_dt:
            return
        window = self._sequence_windows.get(watch.id)
        # A restored/assumed value, or recovery from one, cannot establish
        # the ordered off-to-on observation the watch requires.
        old_reported = self._reported(old) and old.state in {STATE_ON, "off"}
        new_reported = self._reported(new) and new.state in {STATE_ON, "off"}
        edge = old_reported and old.state == "off" and new_reported and new.state == STATE_ON
        if window is None:
            if not edge or entity_id != watch.sequence[0]:
                return
            deadline = now + timedelta(seconds=watch.sequence_seconds)
            if deadline >= watch.until_dt:
                return
            window = SequenceWindow(deadline, privacy_stamp(self.runtime), gap=any(
                not self._reported(st := self.hass.states.get(eid)) or st.state not in {"on", "off"}
                for eid in watch.sequence
            ))
            window.observations.append((entity_id, now))
            self._sequence_windows[watch.id] = window

            @callback
            def due(_now: datetime) -> None:
                if self._sequence_windows.get(watch.id) is not window:
                    return
                self._timers.pop(watch.id, None)
                self._sequence_windows.pop(watch.id, None)
                if window.steps_seen != len(watch.sequence) - 1:
                    return
                self.hass.async_create_task(self._finish_sequence(watch, window))

            self._timers[watch.id] = async_track_point_in_utc_time(self.hass, due, deadline)
            return
        if now >= window.deadline:
            return
        if not old_reported or not new_reported:
            window.gap = True
        if edge and entity_id == watch.sequence[window.steps_seen]:
            window.steps_seen += 1
            window.observations.append((entity_id, now))
            if window.steps_seen == len(watch.sequence):
                self._sequence_windows.pop(watch.id, None)
                if (unsub := self._timers.pop(watch.id, None)) is not None:
                    unsub()

    async def _finish_sequence(self, watch: Watch, window: SequenceWindow) -> None:
        from .request_evidence import privacy_stamp

        user = await self.hass.auth.async_get_user(watch.sequence_owner) if watch.sequence_owner else None
        if (self._stopped or self._watches.get(watch.id) is not watch or watch.until_dt <= dt_util.utcnow()
                or getattr(self.speech, "guest_mode", False)
                or privacy_stamp(self.runtime) != window.privacy_stamp
                or not self.options.get(CONF_SEQUENCE_WATCHES, False)):
            return
        if watch.sequence_owner and not self.sequence_readable(watch, user):
            self.cancel(watch.id)
            return
        if watch.sequence_assist and not watch.sequence_owner:
            return
        message = (f"{watch.what}: I couldn't verify the last step because a sensor stopped reporting."
                   if window.gap else
                   f"{watch.what}: I saw the earlier steps but did not record the last step "
                   f"in order within {watch.sequence_seconds} seconds.")
        watch.last_result = message
        if (timeline := getattr(self.runtime, "timeline", None)) is not None:
            times = ", ".join(f"{dt_util.as_local(stamp):%H:%M:%S}" for _, stamp in window.observations)
            timeline.add("watch", watch.what, f"{message} Earlier steps recorded at {times}.")
        await self._async_fire(watch, message, None)

    # ----- reacting ------------------------------------------------------------------
    @callback
    def _on_state_changed(self, event: Event[EventStateChangedData]) -> None:
        if not self._watches:
            return
        new = event.data["new_state"]
        if self.options.get(CONF_SEQUENCE_WATCHES, False) and not getattr(self.speech, "guest_mode", False):
            for watch in self.watches:
                if watch.kind == KIND_SEQUENCE and 2 <= len(watch.sequence) <= 5:
                    self._sequence_edge(watch, event.data["entity_id"], event.data["old_state"],
                                        new, event.time_fired)
        # A gap breaks a continuous observation, even if the sensor comes back
        # reporting the same value before the original timer expires.
        old = event.data["old_state"]
        entity_id = event.data["entity_id"]
        reported = self._reported(new)
        for watch in list(self._watches.values()):
            if watch.kind == KIND_STATE and watch.entity_id == entity_id:
                met = reported and self._state_met(watch, new)
                if watch.hold_minutes:
                    if not met:
                        # Only an observed contrary value re-arms an already
                        # fired repeating watch: a gap isn't proof of a new stretch.
                        if reported:
                            self._held.discard(watch.id)
                        if (unsub := self._holds.pop(watch.id, None)) is not None:
                            unsub()  # the duration is no longer verifiable
                    elif watch.id not in self._holds and watch.id not in self._held:
                        self._hold(watch)
                elif met and not (old is not None and self._state_met(watch, old)):
                    self.hass.async_create_task(self._async_fire(watch, None, new))
            elif new is not None and watch.kind == KIND_CAMERA and entity_id in watch.triggers and new.state == STATE_ON:
                if old is None or old.state != STATE_ON:
                    self.hass.async_create_task(self._async_check_camera(watch))

    @staticmethod
    def _reported(state: State | None) -> bool:
        """A current reported value, rather than missing or restored evidence."""
        return (state is not None and state.state not in _IGNORED
                and not state.attributes.get("restored") and not state.attributes.get("assumed_state"))

    @staticmethod
    def _state_met(watch: Watch, state: State) -> bool:
        if not WatchManager._reported(state):
            return False
        if watch.to_state is not None:
            return state.state.lower() == watch.to_state.lower()
        from .numeric import finite_float

        value = finite_float(state.state)
        if value is None:
            return False
        if watch.above is not None and value <= watch.above:
            return False
        if watch.below is not None and value >= watch.below:
            return False
        return True

    def _hold(self, watch: Watch) -> None:
        @callback
        def _held(_now: datetime) -> None:
            self._holds.pop(watch.id, None)
            state = self.hass.states.get(watch.entity_id)
            if state is not None and self._state_met(watch, state):
                self._held.add(watch.id)  # once per stretch, however often the device reports in meanwhile
                self.hass.async_create_task(self._async_fire(watch, None, state))

        if (unsub := self._holds.pop(watch.id, None)) is not None:
            unsub()
        self._holds[watch.id] = async_track_point_in_utc_time(
            self.hass, _held, dt_util.utcnow() + timedelta(minutes=float(watch.hold_minutes or 0)))

    def _words(self, watch: Watch) -> None:
        from .acting import state_phrase, thing, words

        if watch.do:
            watch.do_words = words(self.hass, watch.do)
        if watch.only_if:
            watch.only_if_words = f"{thing(self.hass, watch.only_if)} is {state_phrase(self.hass, watch.only_if, watch.only_if_state or 'on')}"

    def _condition(self, watch: Watch) -> bool | None:
        """Is the watch's condition met: True, False, or None when it can't be told (missing or not reporting)."""
        if not watch.only_if:
            return True
        from .rules import state_word

        state = self.hass.states.get(watch.only_if)
        if not self._reported(state):
            return None
        want = state_word(watch.only_if_state or "on")
        return state.state.lower() == want.lower()

    def _condition_met(self, watch: Watch) -> bool:
        return self._condition(watch) is True

    @property
    def runtime(self) -> Any:
        try:
            return self.runtime_getter() if self.runtime_getter is not None else None
        except AttributeError:  # not finished starting
            return None

    @property
    def acting(self) -> bool:
        return bool(self.options.get(CONF_WATCH_ACTIONS, False))

    async def _async_act(self, watch: Watch) -> tuple[str, bool]:
        """Carry out the action and return its report and whether it completed."""
        if not self.acting:
            return "I didn't do the rest, because watches that act are switched off in Settings.", False
        from .acting import async_carry_out

        generation, options = self._cache_generation, self.options
        privacy = getattr(self.speech, "_privacy_generation", 0)
        def valid():
            return (not self._stopped and self.acting and self.options is options
                    and generation == self._cache_generation
                    and privacy == getattr(self.speech, "_privacy_generation", 0))
        outcome = await async_carry_out(self.hass, watch.do, f"watch: {watch.what}", before_run=valid)
        if (rt := getattr(self, "runtime", None)) is not None and getattr(rt, "timeline", None) is not None:
            rt.timeline.add("watch", f"Watch acted: {watch.what}", outcome["said"])
        return outcome["said"], not outcome["not_done"]

    def _cooldown(self) -> timedelta:
        return timedelta(seconds=float(self.options.get(CONF_CAMERA_COOLDOWN, DEFAULT_CAMERA_COOLDOWN)))

    async def _async_check_camera(self, watch: Watch) -> None:
        if self._stopped or watch.id in self._busy or self._watches.get(watch.id) is not watch:
            return
        if watch.until_dt <= dt_util.utcnow():
            self._expire()
            return
        last = dt_util.parse_datetime(watch.last_checked) if watch.last_checked else None
        if last and dt_util.utcnow() - last < self._cooldown():
            return
        generation, options = self._cache_generation, self.options
        def current():
            return (generation == self._cache_generation and self.options is options
                    and self._watches.get(watch.id) is watch and watch.until_dt > dt_util.utcnow())
        prefilter_key = f"watch:{watch.id}"
        evaluated = False
        self._busy.add(watch.id)
        try:
            if self._budget_blocked():
                watch.last_result = "skipped: daily AI limit reached"
                self._save()
                return
            # give the camera a moment so the subject is in frame
            await asyncio.sleep(1)
            if not current():
                return
            same = await self.unchanged(prefilter_key, watch.entity_id, watch.spot)
            if not current():
                return
            if same:
                evaluated = True
                watch.last_result = "skipped: the picture hasn't changed"
                self._save()
                return
            attachment = await self._attachment(watch.entity_id, watch.spot)
            if not current():
                return
            if not self.spend("watches"):
                watch.last_result = "skipped: daily AI limit reached"
                self._save()
                return
            watch.last_checked = dt_util.utcnow().isoformat()
            watch.checks += 1
            watch.last_result = "unknown: no current result"
            self._save()
            answer, description, unsure = await self._async_ask(watch, None, attachment)
            if not current():
                return
            second = self.options.get(CONF_SECOND_OPINION)
            if unsure and second and second != self.options.get(CONF_AI_TASK_ENTITY) and self.spend("watches"):
                watch.second_opinions += 1
                answer, description, unsure = await self._async_ask(watch, second, attachment)
            if not current():
                return
            if unsure:
                watch.last_result = "unknown: the picture is unclear"
                self._save()
                return
            evaluated = True
            watch.last_result = description or ("yes" if answer else "no")
            self._save()
            if answer:
                await self._async_fire(watch, description, None)
        except HomeAssistantError as err:
            if not current():
                return
            _LOGGER.warning("Camera watch '%s' could not check: %s", watch.what, err)
            watch.last_result = f"error: {err}"
            self._save()
        finally:
            if not evaluated:
                self._prints.pop(prefilter_key, None)
            self._busy.discard(watch.id)

    def _budget_blocked(self) -> bool:
        if self.gate is not None:
            return self.gate.capped or self.gate.over_budget("watches")
        if dt_util.now().date().isoformat() != self.ai_day:
            return False
        return self._ai_checks >= int(self.options.get(CONF_DAILY_AI_LIMIT, DEFAULT_DAILY_AI_LIMIT))

    async def _async_ask(self, watch: Watch, ai_entity: str | None = None, attachment: dict | None = None) -> tuple[bool, str | None, bool]:
        generation, options = self._cache_generation, self.options
        data: dict[str, Any] = {
            "task_name": f"Sentient watch: {watch.what}"[:100],
            "instructions": (
                f"You are checking a home camera image. Question: {watch.question} "
                "Answer true only if the image clearly shows it. If true, add one short, natural "
                "sentence suitable for speaking aloud, without camera names, IDs or times."
                + cars_context(self.options, watch.question or "")
            ),
            "structure": {
                "answer": {"description": "True if the image clearly shows it", "required": True,
                           "selector": {"boolean": {}}},
                "description": {"description": "One short spoken sentence, or empty", "required": False,
                                "selector": {"text": {}}},
                "unsure": {"description": "True if the picture is too dark, blurry or ambiguous to be sure",
                           "required": False, "selector": {"boolean": {}}},
            },
            "attachments": [attachment if attachment is not None else await self._attachment(watch.entity_id, watch.spot)],
        }
        if (generation != self._cache_generation or self.options is not options
                or self._watches.get(watch.id) is not watch or watch.until_dt <= dt_util.utcnow()):
            raise HomeAssistantError('Camera watch changed while preparing; no AI request was sent')
        if ai_entity := ai_entity or self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai_entity
        data["instructions"] += write_in_line(self.hass, self.options, spoken=True)
        response = await async_generate(self.hass, data)
        result = response.get("data") if isinstance(response, dict) else None
        if isinstance(result, str):  # tolerate only an unambiguous legacy yes/no, never arbitrary prose
            word = result.strip().lower().rstrip(".! ")
            if word in {"yes", "true", "no", "false"}:
                return word in {"yes", "true"}, None, False
        if (not isinstance(result, dict) or type(result.get("answer")) is not bool
                or type(result.get("unsure", False)) is not bool
                or not isinstance(result.get("description", ""), (str, type(None)))):
            raise HomeAssistantError("Invalid camera AI result; nothing was announced")
        return result["answer"], (result.get("description") or "").strip() or None, result.get("unsure", False)

    @property
    def ai_checks_today(self) -> int:
        return self.gate.used if self.gate is not None else self._ai_checks

    def spend(self, purpose: str = "camera", force: bool = False) -> bool:
        """Count one background AI check; False once today's limit is used up (never when forced)."""
        if self.gate is not None:
            return self.gate.spend(purpose, force)
        today = dt_util.now().date().isoformat()
        if today != self.ai_day:
            self.ai_day, self._ai_checks = today, 0
        limit = int(self.options.get(CONF_DAILY_AI_LIMIT, DEFAULT_DAILY_AI_LIMIT))
        if self._ai_checks >= limit:
            return False
        self._ai_checks += 1
        return True

    def clear_camera_cache(self):
        self._cache_generation += 1
        self._looks.clear()
        self._prints.clear()

    async def unchanged(self, key: str, camera: str, spot: str | None) -> bool:
        """The picture (or the spot) looks just as it did at this check's last AI look — no need to ask again.

        A quick local comparison of tiny thumbnails, ignoring overall brightness. Off in the settings, or
        no picture to compare: always look.
        """
        if not self.options.get(CONF_CAMERA_PREFILTER, True) or self.spots is None:
            return False
        from .spots import _key, changed_share

        generation, options = self._cache_generation, self.options
        fingerprint = await self.spots.async_fingerprint(camera, _key(spot) if spot else None, whole=True)
        if generation != self._cache_generation or self.options is not options:
            return False
        if fingerprint is None:
            return False
        before = self._prints.get(key)
        if before is not None and changed_share(fingerprint, before) < PREFILTER_CHANGED:
            self.skipped += 1
            return True
        self._prints.pop(key, None)
        self._prints[key] = fingerprint
        while len(self._prints) > 200:
            self._prints.pop(next(iter(self._prints)))
        return False

    async def _attachment(self, camera: str, spot: str | None) -> dict[str, str]:
        if self.spots is None:
            if spot:
                from .spots import SpotUnavailable

                raise SpotUnavailable("That spot isn't drawn on this camera any more, so I couldn't check it.")
            from .camwake import async_wake

            await async_wake(self.hass, self.options, camera)
            return {"media_content_id": f"media-source://camera/{camera}", "media_content_type": "image/jpeg"}
        key = None if spot is None else (self.spots.find_exact(spot) or "")
        return await self.spots.async_attachment(camera, key)

    async def async_look(self, camera: str, question: str, spot: str | None = None, *,
                         readable=None, target_entity: str | None = None, fresh: bool = False,
                         receipt=None, allowed=None, language=None, vehicle_owner: str | None = None) -> dict[str, Any]:
        """One on-demand look through a camera: 'what's going on in the garden?'.

        A spot named in the question (or by another name for it — "the drive", "the driveway")
        decides the camera, whatever camera was asked for: it's the one that can see it.
        """
        generation, options = self._cache_generation, self.options
        spot_key = None
        if target_entity is None and self.spots is not None:
            spot_key = (self.spots.find_exact(spot) if spot else
                        self.spots.find_any(question) or self.spots.find_any(camera))
        if target_entity is not None:
            entity_id = target_entity
        elif spot_key:
            entity_id = self.spots.spots[spot_key]["camera"]
            spot = self.spots.spots[spot_key]["name"]
        else:
            entity_id = resolve_entity(self.hass, camera, "camera") or resolve_entity(self.hass, camera)
        if entity_id is None or not entity_id.startswith("camera."):
            raise HomeAssistantError(f"I can't find a camera called '{camera}'")
        if readable is not None and not readable(entity_id):
            raise HomeAssistantError("That camera is not available to this conversation")
        from .camera_reply import (CAMERA_CACHED, CAMERA_FRESH, CAMERA_NO_ANSWER, fresh_since,
                                   missing_interpretation, observation, spot_answer_value)
        from .drive import (VEHICLE_CLARIFY, VEHICLE_NOT_VERIFIED, asks_for_vehicle_owner, known_cars, saved_driver, vehicle_answer,
                            vehicle_observation, vehicle_task)
        from .request_evidence import (CROP_CACHED, CROP_FAILED, CROP_FRESH, CROP_NO_ANSWER, log_drive, privacy_stamp)
        from .spots import SpotUnavailable, _key, outline_of

        look_spot = spot or (self.spots.find_in(entity_id, question) if self.spots else None)
        drawn = outline_of(self.spots.get(entity_id, look_spot)) if self.spots is not None and look_spot else ()
        rt = self.runtime
        stamp = privacy_stamp(rt)
        drive = getattr(rt, "drive", None)
        drive_spot = drive.spot() if drive is not None else None
        configured_drive = bool(look_spot and drive_spot and drive_spot["camera"] == entity_id
                                and _key(drive_spot["name"]) == _key(look_spot))
        is_drive = bool(look_spot and (_key(look_spot) in ("drive", "driveway") or configured_drive))

        from homeassistant.helpers import entity_registry
        from .frigate_source import camera_source, origin

        registry = entity_registry.async_get(self.hass)
        registered = registry.async_get(entity_id)
        registry_id = registered.id if registered is not None else None
        source = origin(camera_source(self.hass, entity_id))

        def current():
            entry = registry.async_get(entity_id)
            return (generation == self._cache_generation and self.options is options and privacy_stamp(rt) == stamp
                    and (allowed is None or allowed())
                    and (readable is None or readable(entity_id))
                    and (state := self.hass.states.get(entity_id)) is not None and state.state != STATE_UNAVAILABLE
                    and (entry.id if entry is not None else None) == registry_id
                    and origin(camera_source(self.hass, entity_id)) == source
                    and (not look_spot or outline_of(self.spots.get(entity_id, look_spot)
                                                     if self.spots is not None else None) == drawn))

        def record(sentence):
            if receipt is not None:
                receipt.proof = sentence
            if not current() or rt is None or self.speech.guest_mode:
                return
            if is_drive:
                log_drive(rt, sentence, stamp)

        if receipt is not None:
            receipt.bind(entity_id, current, crop=bool(look_spot))
            if is_drive:
                receipt.kind = "drive"
        if not current():
            raise HomeAssistantError("Camera access or settings changed; please ask again")

        if vehicle_owner is None and look_spot and asks_for_vehicle_owner(question):
            # Complex or rephrased ownership questions have no exact local owner binding.
            vehicle_owner = ""
        driver = None
        if vehicle_owner is not None:
            if not drawn:
                record(CROP_FAILED)
                return {"error": CROP_FAILED}
            if (driver := saved_driver(options, vehicle_owner)) is None:
                if receipt is not None:
                    receipt.proof = VEHICLE_CLARIFY
                return {"clarification": VEHICLE_CLARIFY}
            if configured_drive and not asks_for_fresh_image(question) and (row := drive.recent_vehicle_record()):
                answer = vehicle_answer(row["cars"], row.get("description") or "", driver, known_cars(options))
                if answer != VEHICLE_NOT_VERIFIED:
                    if receipt is not None:
                        receipt.answer, receipt.answer_label = answer, True
                        receipt.current = lambda: current() and drive.recent_vehicle_record() is row
                    record(CROP_CACHED)
                    return {"answer": answer, "source": "cached camera interpretation", "spot": look_spot}

        if language and language.lower().split("-")[0] != "en":
            from .language import language_name

            # Keep interpretations in different speech languages out of each other's cache.
            question = f"{question} Reply in {language_name(language)}."
        # Bind an earlier observation to the exact source and privacy generation, not just a reusable entity name.
        # A redrawn spot never reuses an answer about the old outline.
        key = (entity_id, registry_id, source, stamp, spot or "", " ".join(question.lower().split()).strip(" ?.!"), drawn)
        minutes = float(self.options.get(CONF_LOOK_CACHE, DEFAULT_LOOK_CACHE) or 0)
        if (driver is None and not (fresh or asks_for_fresh_image(question)) and minutes > 0
                and (hit := self._looks.get(key)) and timedelta(0) <= dt_util.utcnow() - hit[0] < timedelta(minutes=minutes)
                and (answer := observation(hit[1].get("answer")))):
            if receipt is not None:
                receipt.current = lambda: current() and timedelta(0) <= dt_util.utcnow() - hit[0] < timedelta(minutes=minutes)
                receipt.answer = answer
            record(CROP_CACHED if look_spot else CAMERA_CACHED)
            return {**hit[1], "source": "cached camera interpretation",
                    "seen_minutes_ago": round((dt_util.utcnow() - hit[0]).total_seconds() / 60, 1)}
        requested_at = dt_util.utcnow()
        try:
            attachment = await self._attachment(entity_id, look_spot)
            if look_spot and not str(attachment.get("media_content_id", "")).startswith(
                    "media-source://media_source/local/sentient/"):
                raise SpotUnavailable("I couldn't get a picture limited to that spot, so I couldn't check it.")
        except SpotUnavailable:
            record(CROP_FAILED)
            raise
        data: dict[str, Any] = {
            "task_name": f"Sentient look: {question}"[:100],
            "instructions": (
                f"Look at this home camera image and answer: {question} "
                "Answer a specific question directly. For a general check, use up to three short spoken "
                "sentences: first what the view shows and how it looks (whether a gate or door in it is open or shut, "
                "vehicles, bins, a light on), then who or what is about. That nobody is there is worth saying, but it's "
                "never the whole answer to a general check. Describe any plainly visible people, animals, vehicles or relevant objects, "
                "where they are in the view, and what activity is visible. Give counts and distinguishing "
                "details only when clear. Mention darkness, blur or an obstruction if it limits the answer. "
                "A still image cannot establish intent, direction of travel or continued presence. "
                "Describe parcels only by visible details; do not infer contents, recipient, "
                "or a connection to any appointment or reminder. No camera names, IDs or timestamps. "
                "If one particular thing was asked about and the image is readable but it is not visible, reply with only one sentence: "
                "\"I can't see <what was asked about> from this camera right now.\" Do not infer it is absent "
                "from the whole area. Speak as someone looking "
                "through the camera: never say 'image', 'photo', 'picture' or 'frame'. "
                "If the image cannot substantiate an observation, reply with just UNCONFIRMED. "
                "Do not guess why the feed or image might be missing."
                + (" Only assess objects inside the drawn outline; everything outside it is blacked out. "
                   "Never infer an owner or identity from appearance." if look_spot else "")
                + (" Only the saved outdoor driveway is relevant. Report visible vehicles, their colour and body type. "
                   "A tight crop may show just an exterior bonnet, windscreen, roof or body panel: if recognisable "
                   "as part of an outdoor vehicle, describe that visible part, even if the whole vehicle or surrounding "
                   "driveway is outside the outline. Say when the full count, colour or body type cannot be determined. "
                   "Do not treat the solid black masking around the outline as darkness or an obstruction. "
                   "Never infer a vehicle's make, model or owner from saved household information. If no reliable outdoor "
                   "observation is possible, or the view actually shows a car interior, reply UNCONFIRMED."
                   if is_drive else "" if look_spot else cars_context(self.options, question))
            ),
            "attachments": [attachment],
        }
        if driver is not None:
            data = {"task_name": "Sentient look: vehicles in the drawn area", "attachments": [attachment], **vehicle_task()}
        elif look_spot:
            # Some vision providers return empty free text with a valid cropped
            # attachment. A single explicit response field gives the same question
            # a dependable output shape without another image or model request.
            data["structure"] = {"answer": {
                "description": "A brief visual observation answering the question using only the drawn area, or UNCONFIRMED.",
                "required": True, "selector": {"text": {}},
            }}
        if ai_entity := self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai_entity
        if not current():
            raise HomeAssistantError('Camera request changed while preparing; please ask again')
        no_answer = CROP_NO_ANSWER if look_spot else CAMERA_NO_ANSWER
        if receipt is not None:
            receipt.proof = no_answer
        self.spend("question", force=True)  # someone asked, so always look; it still counts towards today's total
        self._save()
        attempts: list[str | None] = []
        attempt_token = TEXT_JOB_ATTEMPTS.set(attempts) if look_spot else None
        try:
            if look_spot or receipt is not None:
                response = await async_generate(self.hass, data, retry_busy=False)
            else:
                response = await async_generate(self.hass, data)
            result = response.get("data") if isinstance(response, dict) else None
            if look_spot and driver is None:
                result = spot_answer_value(result)
            if (look_spot and len(attempts) <= 1 and missing_interpretation(result, structured=driver is not None)
                    and current() and timedelta(0) <= dt_util.utcnow() - requested_at <= SPOT_RETRY_WINDOW):
                # The first call gave no interpretation. Retry the existing attachment just once,
                # without a camera fetch, wider view, busy retry or provider failover.
                self.spend("question", force=True)
                self._save()
                retry_data = data
                if is_drive and driver is None:
                    # An empty structured field may be a provider formatting failure,
                    # not a poor view. Change only the output format, never the image.
                    retry_data = {key: value for key, value in data.items() if key != "structure"}
                    retry_data["instructions"] += " Return just the brief spoken observation as plain text."
                response = await async_generate(self.hass, retry_data, timeout=SPOT_RETRY_TIMEOUT,
                                                retry_busy=False, isolated_provider=True)
                result = response.get("data") if isinstance(response, dict) else None
                if driver is None:
                    result = spot_answer_value(result)
        except HomeAssistantError:
            record(no_answer)
            raise
        finally:
            if attempt_token is not None:
                TEXT_JOB_ATTEMPTS.reset(attempt_token)
        if not current():
            raise HomeAssistantError('Camera request was invalidated; please ask again')
        answer = ""
        if fresh_since(requested_at):
            if driver is None:
                answer = camera_voice(observation(result))
            elif (vehicles := vehicle_observation(result)) is not None:
                answer = vehicle_answer(*vehicles, driver, known_cars(options))
        if is_drive and re.search(r"\b(?:steering wheel|car interior|interior of (?:a|the) car|belonging to|owned by)\b", answer, re.I):
            answer = ""  # an interior or inferred owner isn't driveway evidence
        if not answer:
            record(no_answer)
            return {"error": no_answer}
        if receipt is not None:
            receipt.answer, receipt.answer_label = answer, driver is not None
            receipt.current = lambda: current() and fresh_since(requested_at)
        state = self.hass.states.get(entity_id)
        out = {"camera": state.name, "answer": answer,
               "source": "interpretation of a newly requested camera image",
               "image_requested_at": requested_at.isoformat()}
        if look_spot:
            out["spot"] = look_spot
        record(CROP_FRESH if look_spot else CAMERA_FRESH)
        if driver is None:
            now = dt_util.utcnow()
            self._looks = {k: v for k, v in self._looks.items() if now - v[0] < timedelta(minutes=30)}
            self._looks[key] = (requested_at, out)
        return out

    async def _async_fire(self, watch: Watch, description: str | None, state: State | None) -> None:
        if self._stopped or self._watches.get(watch.id) is not watch:
            return
        repeating_reminder = watch.kind == KIND_REMINDER and watch.repeat
        if repeating_reminder and dt_util.utcnow() >= watch.reminder_deadline:
            self.cancel(watch.id)
            return
        if repeating_reminder and watch.fired:
            await self._async_repeat_reminder(watch)
            return
        if watch.kind != KIND_REMINDER and watch.until_dt <= dt_util.utcnow():
            self._expire()
            return
        condition = self._condition(watch) if watch.only_if else True
        if condition is not True:
            # "at 11, if the back door's still open…": it isn't (or it can't be told), so nothing is done — and
            # nothing is retried. A sensor that isn't reporting is never taken to mean "not met".
            one_shot = not watch.repeat or watch.kind == KIND_REMINDER
            if one_shot:
                self._watches.pop(watch.id, None)
                self._save()
            rt = getattr(self, "runtime", None)
            timeline = getattr(rt, "timeline", None) if rt is not None else None
            if condition is False:
                if timeline is not None:
                    timeline.add("watch", f"Checked: {watch.what}", "the condition wasn't met, so nothing was done")
                return
            sensor = self.hass.states.get(watch.only_if)
            name = sensor.name if sensor is not None else watch.only_if
            if timeline is not None:
                timeline.add("watch", f"Couldn't check: {watch.what}",
                             f"{name} wasn't reporting, so nothing was done")
            if one_shot:
                # said once, through the watch's own priority, speaker and quiet-hours rules
                words = watch.only_if_words or f"{name} is {watch.only_if_state or 'on'}"
                message = (f"I couldn't check whether {words}, because {name} isn't reporting"
                           + (", so I didn't do anything." if watch.do else "."))
                await self.speech.async_say(message, watch.priority, self._targets(watch),
                                            source=f"watch:{watch.what}")
            return
        watch.fired += 1
        if not watch.repeat:
            self._watches.pop(watch.id, None)
            self._held.discard(watch.id)
        self._save()
        acted, completed = await self._async_act(watch) if watch.do else ("", True)
        if not completed:
            # The saved message can contain a prediction that the action worked.
            observation = description or (self._default_message(watch, state) if state is not None else "")
            message = f"{observation} {acted}".strip()
        elif watch.do and not watch.message and not description:
            message = acted  # what it did is the news
        else:
            message = watch.message or description or self._default_message(watch, state)
            if acted:
                message = f"{message.rstrip()} {acted}".strip()
        if not message:
            return
        self.hass.bus.async_fire(
            EVENT_WATCH_FIRED, {"id": watch.id, "what": watch.what, "message": message, "entity_id": watch.entity_id,
                                "kind": watch.kind}
        )
        if repeating_reminder:
            await self._async_repeat_reminder(watch, first=True)
            return
        kind = "reminder" if watch.kind == KIND_REMINDER else "watch"
        pure_reminder = watch.kind == KIND_REMINDER and not watch.do
        if pure_reminder:
            self._delivering[watch.id] = watch
        try:
            result = await self.speech.async_say(message, watch.priority, self._targets(watch), source=f"{kind}:{watch.what}")
        finally:
            still_current = self._delivering.pop(watch.id, None) is watch
        if (pure_reminder and still_current and not self._stopped
                and result is not None and not result.spoken and watch.delivery_retries < 2
                and (result.reason == "no_speaker" or (
                    result.reason == "delivery_failed" and result.deliveries
                    and all(not r.get("dispatched", True) for r in result.deliveries)))):
            # Retry only a pure reminder that was definitely not dispatched.
            # Never replay an associated action or an uncertain speaker request.
            watch.delivery_retries += 1
            watch.until = (dt_util.utcnow() + timedelta(minutes=2)).isoformat()
            self._watches[watch.id] = watch
            self._schedule(watch)
            self._save()

    def _targets(self, watch: Watch) -> list[str] | None:
        if watch.speaker and (found := self.speech.find_speaker(watch.speaker)):
            return [found]
        return None

    async def _async_repeat_reminder(self, watch: Watch, *, first: bool = False) -> None:
        started = dt_util.utcnow()
        deadline = watch.reminder_deadline

        def current() -> bool:
            return (not self._stopped and self._watches.get(watch.id) is watch
                    and dt_util.utcnow() < deadline)

        try:
            await self.speech.async_say(
                watch.message or watch.what, watch.priority, self._targets(watch), source=f"reminder:{watch.what}",
                reminder_repeat=not first, reminder_active=current,
            )
        finally:
            if not self._stopped and self._watches.get(watch.id) is watch:
                now = dt_util.utcnow()
                if now >= deadline:
                    self.cancel(watch.id)
                else:
                    wait = max(timedelta(), watch.reminder_interval - (now - started))
                    self._schedule(watch, now + min(deadline - now, wait))

    def _default_message(self, watch: Watch, state: State | None) -> str:
        if state is not None:
            unit = state.attributes.get("unit_of_measurement") or ""
            return f"{state.name} is now {state.state}{(' ' + unit) if unit else ''}."
        return f"Heads up: {watch.what}."
