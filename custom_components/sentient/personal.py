"""Private Companion notifications for zone transitions, phone finding and departures."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, replace
from datetime import timedelta
from hashlib import sha256
import logging
from time import monotonic
from uuid import uuid4

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.components.zone import condition
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_interval
from homeassistant.util import dt as dt_util, slugify

from .calendar_window import event_start
from .numeric import finite_float
from .room_trackers import _area_for
from .storage import RecoveryStore

_LOGGER = logging.getLogger(__name__)
_INVALID = {STATE_UNKNOWN, STATE_UNAVAILABLE}
MAX_REMINDERS = 30


def person_for_account(hass: HomeAssistant, user_id: str | None) -> State | None:
    """Find the unique Person linked to a signed-in Home Assistant account."""
    if not user_id:
        return None
    matches = [state for state in hass.states.async_all("person") if state.attributes.get("user_id") == user_id]
    return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True)
class Phone:
    entity_id: str
    label: str
    device_id: str | None
    name: str
    android: bool
    config_entry_id: str


@dataclass(frozen=True)
class ZoneReminder:
    id: str
    user_id: str
    person: str
    zone: str
    phone: str
    message: str
    trigger: str = "enter"
    shared: bool = False
    subject_user_id: str | None = None


class PersonalAssistance:
    def __init__(self, hass: HomeAssistant, entry_id: str, runtime) -> None:
        self.hass = hass
        self.runtime = runtime
        self.store = RecoveryStore(hass, 1, f"sentient.{entry_id}.personal", atomic_writes=True, private=True)
        self.reminders: dict[str, ZoneReminder] = {}
        self.departures: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._ring_times: dict[str, float] = {}
        self.ring_offers: dict[str, float] = {}  # user id -> when their phone was just found (a yes may ring it)
        self._unsub_zone = None
        self._unsub_departure = None
        self._departure_running = False
        self._calendar_cache = None
        self._stopped = False

    @property
    def options(self):
        return self.runtime.options

    async def async_load(self) -> None:
        data = await self.store.async_load() or {}
        self.reminders = {row["id"]: ZoneReminder(**row) for row in data.get("reminders", [])}
        self.departures = data.get("departures", {})
        self.configure()

    @callback
    def configure(self) -> None:
        self.stop()
        self._stopped = False
        self._listen_zones()
        if self.options.get("personal_departure"):
            self._unsub_departure = async_track_time_interval(
                self.hass, self._check_departure, timedelta(minutes=1)
            )

    @callback
    def stop(self) -> None:
        self._stopped = True
        if self._unsub_zone:
            self._unsub_zone()
            self._unsub_zone = None
        if self._unsub_departure:
            self._unsub_departure()
            self._unsub_departure = None
        self._calendar_cache = None

    @callback
    def _listen_zones(self) -> None:
        if self._unsub_zone:
            self._unsub_zone()
            self._unsub_zone = None
        people = {r.person for r in self.reminders.values()}
        if people and not self._stopped and self.options.get("personal_zones"):
            self._unsub_zone = async_track_state_change_event(self.hass, people, self._zone_changed)

    async def _save(self, reminders, departures) -> None:
        try:
            await self.store.async_save({
                "reminders": [asdict(reminder) for reminder in reminders.values()],
                "departures": departures,
            })
        except OSError as err:
            raise HomeAssistantError("Sentient could not save personal assistance data.") from err
        self.reminders, self.departures = reminders, departures
        self._listen_zones()

    def _phones(self, user) -> list[Phone]:
        registry = er.async_get(self.hass)
        result = []
        for entity_id in self.options.get("personal_phones") or []:
            entry = registry.async_get(entity_id)
            if entry is None or entry.platform != "mobile_app" or entry.disabled:
                continue
            registration = self.hass.config_entries.async_get_entry(entry.config_entry_id)
            state = self.hass.states.get(entity_id)
            if (registration is None or not state or state.state == STATE_UNAVAILABLE
                    or registration.data.get("user_id") != user.id
                    or not user.permissions.check_entity(entity_id, POLICY_CONTROL)):
                continue
            name = registration.data.get("device_name") or ""
            system = str(registration.data.get("os_name") or "").casefold()
            if system in {"ios", "android"}:
                result.append(Phone(entity_id, state.name, entry.device_id, name, system == "android", registration.entry_id))
        return result

    def _phone(self, user, phone_name: str | None) -> Phone:
        phones = self._phones(user)
        if phone_name:
            wanted = phone_name.strip().casefold()
            phones = [p for p in phones if wanted in {p.name.casefold(), p.label.casefold(), p.entity_id}]
        if len(phones) != 1:
            if phones:
                raise HomeAssistantError("Which of your phones? " + ", ".join(p.name for p in phones))
            raise HomeAssistantError("No matching Companion phone is enabled for this account.")
        return phones[0]

    async def _user(self, user_id: str | None, enabled: str):
        user = await self.hass.auth.async_get_user(user_id) if user_id else None
        if not user or not user.is_active or user.system_generated:
            raise HomeAssistantError("Use Assist while signed in to your Home Assistant account.")
        if self._stopped or not self.options.get(enabled) or self.runtime.speech.guest_mode:
            raise HomeAssistantError("This personal assistance feature is unavailable.")
        return user

    def _zone(self, user, name: str) -> State:
        wanted = name.strip().casefold()
        matches = [s for s in self.hass.states.async_all("zone")
                   if wanted in {s.entity_id, s.object_id.replace("_", " "), s.name.casefold()}
                   and user.permissions.check_entity(s.entity_id, POLICY_READ)]
        if len(matches) != 1:
            raise HomeAssistantError("Name one Home Assistant zone you can access.")
        return matches[0]

    def _subject(self, user, name: str | None) -> State:
        own = person_for_account(self.hass, user.id)
        if not name:
            if own is None or not user.permissions.check_entity(own.entity_id, POLICY_READ):
                raise HomeAssistantError("Link this account to a Home Assistant Person with a GPS tracker.")
            return own
        wanted = name.strip().casefold()
        matches = [state for state in self.hass.states.async_all("person")
                   if wanted in {state.entity_id, state.object_id.replace("_", " "), state.name.casefold()}
                   and (state == own or state.entity_id in (self.options.get("personal_zone_people") or []))
                   and user.permissions.check_entity(state.entity_id, POLICY_READ)]
        if len(matches) != 1:
            raise HomeAssistantError("Name one Home Assistant Person enabled for shared location reminders.")
        return matches[0]

    @staticmethod
    def _reminder_details(reminder: ZoneReminder) -> dict:
        return {"id": reminder.id, "zone": reminder.zone, "person": reminder.person, "trigger": reminder.trigger,
                "delivery": "private_phone", "expires": None}

    async def async_add(self, user_id: str | None, zone: str, message: str | None, phone: str | None,
                        *, trigger: str = "enter", subject: str | None = None) -> dict:
        user = await self._user(user_id, "personal_zones")
        if trigger not in {"enter", "leave"}:
            raise HomeAssistantError("Choose arrival or departure for this location reminder.")
        async with self._lock:
            await self._user(user.id, "personal_zones")
            person = self._subject(user, subject)
            target = self._phone(user, phone)
            location = self._zone(user, zone)
            text = (message or "").strip()
            if not text and subject:
                transition = "arrived at" if trigger == "enter" else "left"
                text = f"{person.name} {transition} {location.name}."
            if not text or len(text) > 300:
                raise HomeAssistantError("Use a reminder between 1 and 300 characters.")
            subject_user_id = person.attributes.get("user_id")
            shared = subject_user_id != user.id
            reminder = ZoneReminder(
                uuid4().hex[:12], user.id, person.entity_id, location.entity_id, target.entity_id, text,
                trigger, shared, subject_user_id if shared else None,
            )
            details = {**self._reminder_details(reminder), "zone": location.name, "phone": target.name}
            for old in self.reminders.values():
                if replace(old, id=reminder.id) == reminder:
                    return {**details, "id": old.id, "already_saved": True}
            if sum(r.user_id == user.id for r in self.reminders.values()) >= MAX_REMINDERS:
                raise HomeAssistantError("Cancel an existing zone reminder before adding another.")
            await self._save({**self.reminders, reminder.id: reminder}, self.departures)
        return {**details, "saved": True}

    async def async_list(self, user_id: str | None) -> dict:
        user = await self._user(user_id, "personal_zones")
        return {"reminders": [{**self._reminder_details(r), "message": r.message, "phone": r.phone}
                              for r in self.reminders.values() if r.user_id == user.id]}

    async def async_cancel(self, user_id: str | None, reminder_id: str) -> dict:
        user = await self._user(user_id, "personal_zones")
        async with self._lock:
            await self._user(user.id, "personal_zones")
            if not (reminder := self.reminders.get(reminder_id)) or reminder.user_id != user.id:
                raise HomeAssistantError("No matching zone reminder is saved for this account.")
            await self._save({k: r for k, r in self.reminders.items() if k != reminder_id}, self.departures)
        return {"cancelled": True}

    def _can_deliver(self, user, reminder: ZoneReminder) -> bool:
        person = self.hass.states.get(reminder.person)
        if person is None or not all(user.permissions.check_entity(entity, POLICY_READ)
                                     for entity in (reminder.person, reminder.zone)):
            return False
        if not reminder.shared:
            return person_for_account(self.hass, user.id) == person
        return (reminder.person in (self.options.get("personal_zone_people") or [])
                and person.attributes.get("user_id") == reminder.subject_user_id)

    async def _zone_changed(self, event: Event) -> None:
        before, after = event.data.get("old_state"), event.data.get("new_state")
        if (not before or not after or before.state in _INVALID or after.state in _INVALID
                or not all(isinstance(s.attributes.get(key), (float, int))
                           for s in (before, after) for key in ("latitude", "longitude"))):
            return
        for reminder in list(self.reminders.values()):
            if reminder.person != after.entity_id or not (zone := self.hass.states.get(reminder.zone)):
                continue
            # Home Assistant checks the actual zone radius and GPS accuracy, including overlapping zones.
            old_inside = condition.zone(self.hass, zone, before)
            new_inside = condition.zone(self.hass, zone, after)
            if old_inside == new_inside or reminder.trigger != ("enter" if new_inside else "leave"):
                continue
            async with self._lock:
                if reminder.id not in self.reminders:
                    continue
                try:
                    user = await self._user(reminder.user_id, "personal_zones")
                    subject_user_id = reminder.subject_user_id if reminder.shared else user.id
                    if (before.attributes.get("user_id") != subject_user_id
                            or after.attributes.get("user_id") != subject_user_id
                            or not self._can_deliver(user, reminder)):
                        continue
                    self._phone(user, reminder.phone)
                    if self._stopped or not self.options.get("personal_zones"):
                        return
                    await self._save({k: r for k, r in self.reminders.items() if k != reminder.id}, self.departures)
                except HomeAssistantError:
                    continue
                # Consume before dispatch so a restart or an ambiguous push failure cannot send it twice.
                try:
                    user = await self._user(user.id, "personal_zones")
                    if self._can_deliver(user, reminder):
                        await self._notify(self._phone(user, reminder.phone), "Sentient reminder", reminder.message, user.id)
                except HomeAssistantError:
                    _LOGGER.warning("Could not dispatch a Sentient location notification")

    async def _notify(self, phone: Phone, title: str, message: str, user_id: str) -> None:
        await self.hass.services.async_call(
            "notify", "send_message", {"title": title, "message": message},
            target={"entity_id": phone.entity_id}, context=Context(user_id=user_id), blocking=True,
        )

    def _ring_service(self, phone: Phone) -> str:
        name = slugify(phone.name)
        service = "mobile_app_" + name
        matches = [entry for entry in self.hass.config_entries.async_loaded_entries("mobile_app")
                   if slugify(entry.data.get("device_name") or "") == name]
        if (len(matches) != 1 or matches[0].entry_id != phone.config_entry_id
                or not self.hass.services.has_service("notify", service)):
            raise HomeAssistantError("A unique Companion notification action is required to ring this phone.")
        return service

    def _alarm_volume(self, phone: Phone, user) -> State | None:
        entry = self.hass.config_entries.async_get_entry(phone.config_entry_id)
        if entry is None or not (webhook_id := entry.data.get("webhook_id")):
            return None
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id("sensor", "mobile_app", f"{webhook_id}_volume_level_alarm")
        if entity_id and user.permissions.check_entity(entity_id, POLICY_READ):
            return self.hass.states.get(entity_id)
        return None

    async def _ring_android_timer(self, phone: Phone, user, service: str, context: Context) -> None:
        async def send(message: str, **data) -> None:
            await self.hass.services.async_call(
                "notify", service, {"message": message, "data": {"ttl": 0, "priority": "high", **data}},
                context=context, blocking=True,
            )

        percent = finite_float(self.options.get("personal_android_alarm_volume"))
        volume = self._alarm_volume(phone, user) if percent is not None else None
        previous = finite_float(volume.state) if volume else None
        minimum = finite_float(volume.attributes.get("min")) if volume else None
        maximum = finite_float(volume.attributes.get("max")) if volume else None
        raised = False
        try:
            if (percent is not None and 1 <= percent <= 100 and volume and previous is not None
                    and minimum is not None and maximum is not None and 0 <= minimum <= previous <= maximum
                    and maximum >= 1):
                level = max(1, int(minimum), round(maximum * percent / 100))
                if level > previous:
                    raised = True
                    await send("command_volume_level", media_stream="alarm_stream", command=level)
            await send(
                "command_activity", intent_action="android.intent.action.SET_TIMER",
                intent_extras="android.intent.extra.alarm.LENGTH:1,android.intent.extra.alarm.SKIP_UI:true,"
                              "android.intent.extra.alarm.MESSAGE:Sentient Find My Phone",
            )
        finally:
            if raised:
                async def restore(_now) -> None:
                    try:
                        entry = self.hass.config_entries.async_get_entry(phone.config_entry_id)
                        if (entry is None or entry.data.get("user_id") != user.id
                                or self._ring_service(phone) != service):
                            return
                        current = self.hass.states.get(volume.entity_id)
                        if current is not None and finite_float(current.state) in {previous, level}:
                            await send("command_volume_level", media_stream="alarm_stream", command=int(previous))
                    except HomeAssistantError:
                        _LOGGER.warning("Could not restore the Companion phone's alarm volume")

                async_call_later(self.hass, 6, restore)

    async def async_phone(self, user_id: str | None, name: str | None, ring: bool, *, context: Context) -> dict:
        user = await self._user(user_id, "personal_find_phone")
        phone = self._phone(user, name)
        registry = er.async_get(self.hass)
        room = None
        explicit = {
            key.strip(): value.strip() for line in (self.options.get("personal_phone_rooms") or "").splitlines()
            if "=" in line for key, value in [line.split("=", 1)]
        }
        trackers = self.options.get("room_trackers") or []
        for sensor_id in (trackers if self.options.get("room_tracking") else []):
            state = self.hass.states.get(sensor_id)
            tracker = registry.async_get(sensor_id)
            matches = (explicit.get(phone.entity_id) == sensor_id if phone.entity_id in explicit else
                       bool(tracker and phone.device_id and tracker.device_id == phone.device_id))
            if matches and state and state.state.casefold() not in {
                "unknown", "unavailable", "not_home", "not_home_area", "away", "none", "", "home"
            } and user.permissions.check_entity(sensor_id, POLICY_READ) and (area_id := _area_for(self.hass, state)):
                from homeassistant.helpers import area_registry as ar

                if area := ar.async_get(self.hass).async_get_area(area_id):
                    room = area.name
                    break
        result = {"phone": phone.name, "room": room}
        if not ring:
            return result
        service = self._ring_service(phone)
        now = monotonic()
        if now - self._ring_times.get(phone.entity_id, float("-inf")) < 30:
            raise HomeAssistantError("A ring was already requested for this phone in the last 30 seconds.")
        self._ring_times[phone.entity_id] = now
        if phone.android and phone.entity_id in (self.options.get("personal_android_timer_phones") or []):
            await self._ring_android_timer(phone, user, service, context)
            return {**result, "ring_requested": True, "method": "android_timer"}
        data = ({"ttl": 0, "priority": "high", "channel": "alarm_stream"} if phone.android else
                {"push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}}})
        await self.hass.services.async_call(
            "notify", service, {"message": "Sentient is helping you find this phone.", "data": data},
            context=context, blocking=True,
        )
        return {**result, "ring_requested": True}

    async def _check_departure(self, now) -> None:
        if self._departure_running or self._stopped or self.runtime.speech.guest_mode:
            return
        self._departure_running = True
        try:
            await self._departure(now)
        except HomeAssistantError:
            _LOGGER.debug("Sentient departure check could not finish")
        finally:
            self._departure_running = False

    async def _departure(self, now) -> None:
        opts = self.options
        person = self.hass.states.get(opts.get("departure_person") or "")
        travel = self.hass.states.get(opts.get("departure_travel") or "")
        calendar = opts.get("departure_calendar")
        destination = (opts.get("departure_destination") or "").strip().casefold()
        routine_id = opts.get("departure_routine")
        routine = self.hass.states.get(routine_id) if routine_id else None
        if (not person or person.state != "home" or not calendar or not destination
                or not travel or (routine_id and (not routine or routine.state != "on"))):
            return
        if travel.attributes.get(ATTR_UNIT_OF_MEASUREMENT) != "min":
            return
        minutes = finite_float(travel.state)
        if minutes is None or not 0 < minutes <= 240:
            return
        user = await self._user(person.attributes.get("user_id"), "personal_departure")
        if (person_for_account(self.hass, user.id) != person
                or not all(user.permissions.check_entity(e, POLICY_READ)
                           for e in (calendar, travel.entity_id, person.entity_id) if e)):
            return
        phone = self._phone(user, opts.get("departure_phone"))
        horizon = minutes + (opts.get("departure_buffer", 10) or 0)
        cache = self._calendar_cache
        if cache is None or now >= cache[0]:
            response = await self.hass.services.async_call(
                "calendar", "get_events", {"start_date_time": now.isoformat(),
                                          "end_date_time": (now + timedelta(hours=5, minutes=10)).isoformat()},
                target={"entity_id": calendar}, context=Context(user_id=user.id), blocking=True, return_response=True,
            )
            if opts is not self.options or self._stopped:
                return
            from .calendar_window import window_events

            events = window_events((response or {}).get(calendar, {}).get("events"), now, now + timedelta(hours=5, minutes=10))
            self._calendar_cache = (now + timedelta(minutes=10), events)
        else:
            events = cache[1]
        for event in events:
            location = event.get("location")
            start = event.get("start")
            if (not isinstance(location, str) or location.strip().casefold() != destination
                    or not isinstance(start, str) or len(start) <= 10):
                continue
            begins = event_start(start)
            if begins is None:
                continue
            begins = dt_util.as_utc(begins)
            if not now < begins <= now + timedelta(minutes=horizon):
                continue
            title = str(event.get("summary") or "your appointment")[:120]
            key = sha256(f"{user.id}|{calendar}|{location.casefold()}|{begins.isoformat()}|{title}".encode()).hexdigest()
            async with self._lock:
                if opts is not self.options or self._stopped or self.runtime.speech.guest_mode:
                    return
                if key in self.departures:
                    continue
                todays = {k: value for k, value in self.departures.items() if value >= now.isoformat()}
                await self._save(self.reminders, {**todays, key: dt_util.as_utc(begins).isoformat()})
            weather_id = opts.get("departure_weather")
            weather = (self.hass.states.get(weather_id)
                       if weather_id and user.permissions.check_entity(weather_id, POLICY_READ) else None)
            detail = f"Leave now for {title}. The drive is about {round(minutes)} minutes."
            if weather and weather.state not in _INVALID:
                detail += f" Current weather is {weather.state.replace('-', ' ')}."
            current_person = self.hass.states.get(person.entity_id)
            if opts is not self.options or not current_person or current_person.state != "home":
                return
            await self._user(user.id, "personal_departure")
            await self._notify(self._phone(user, phone.entity_id), "Sentient departure reminder", detail, user.id)
            return
