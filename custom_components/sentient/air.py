"""Air coach: one word when a room's air gets stuffy or dusty while someone is in it.

The house's own carbon dioxide and PM2.5 sensors are read as they report (no polling, no AI). When a reading
stays at or over its limit for ten minutes, someone is in that room, no window or door there is open and it isn't
quiet hours, Sentient says once: "The living room is getting stuffy: carbon dioxide is at 1450. Ten minutes with a
window open would freshen it." That is one word per stuffy spell: it isn't said again for that room until
the reading has come back down well under the limit (the room has been aired), and never twice within three hours.
It never opens anything or switches a purifier on by itself.

Many cheap air boxes have no carbon dioxide sensor: they report their fumes (VOC) reading plus the 400 of fresh air as
"carbon dioxide". That is worked out from the pairs of readings, and then the remark is about fumes and quotes no
number. 26 Dec, live: "carbon dioxide is at 4607" while someone was cooking. Air that gets far worse in the same spell
is worth one more, stronger word.

Settings → Heating → Air coach: on or off (off by default), which sensors (every carbon dioxide and PM2.5 sensor
in a room when none are chosen), and the two limits. The dashboard's Thermal page shows each room's carbon dioxide
on its tile, amber when it is over the limit. ``check_now`` with ``air`` says what each room's air is doing and
why nothing was said.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hashlib import sha256
import logging
import re
from typing import Any, Callable

from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.helpers.event import async_call_later

from homeassistant.util import dt as dt_util

from .numeric import finite_float
from .presence import area_of
from .reasons import because
from .request_evidence import privacy_stamp
from .security import OPEN_CLASSES

_LOGGER = logging.getLogger(__name__)

CONF_AIR = "air_coach"
CONF_AIR_SENSORS = "air_sensors"
CONF_CO2_LIMIT = "air_co2_limit"
CONF_PM25_LIMIT = "air_pm25_limit"
DEFAULT_CO2 = 1200  # ppm: where most guidance says a room is getting stuffy
DEFAULT_PM25 = 35  # µg/m³: the 24-hour level most guidance calls unhealthy for sensitive people
KINDS = {"carbon_dioxide": "co2", "pm25": "pm25"}
KIND_NAMES = {"co2": "carbon dioxide", "pm25": "fine dust"}
HOLD = timedelta(minutes=10)  # over the limit this long before it counts (a breath on the sensor doesn't)
AGAIN_AFTER = timedelta(hours=3)
# "air purifier" in the languages Sentient speaks, as it turns up in device names and entity ids
_PURIFIER = re.compile(r"purif|luftreinig|luftrens|luftren|ilmanpuhdist|luchtreinig|oczyszczacz|čisti[čc]k|cisticka|"
                       r"légtiszt|legtiszt|очист|очищ|καθαριστ|hava temizle|lọc không khí|pembersih udara|空気清浄|"
                       r"공기청정|공기 청정|空气净化|空氣清淨|空氣淨化|净化器|ฟอกอากาศ|מטהר|منقي|تنقية|প্রশোধক|বিশোধক|शोधक|प्यूरीफायर", re.I)
STRONG = 2.5  # this many times the limit: stronger words, even if the milder ones have been said
STRONG_HOLD = timedelta(minutes=3)
FUMES = ("volatile_organic_compounds", "volatile_organic_compounds_parts")
FRESH = (350.0, 450.0)  # what such a device adds to its fumes reading: the carbon dioxide of outdoor air
FUMES_COUNT = 300.0  # below this a real carbon dioxide sensor in fresh air could differ by the same amount
CLEAR = 0.85  # back under this share of the limit: the room has been aired, so it may be said again


@dataclass
class Reading:
    entity_id: str
    kind: str  # co2 | pm25
    area: str | None
    value: float
    high_since: datetime | None = None
    said_at: datetime | None = None
    spell_said: bool = False  # said during this spell; cleared once the room has been aired
    strong_since: datetime | None = None
    strong_said: bool = False  # the stronger words were used during this spell
    pairs: deque = field(default_factory=lambda: deque(maxlen=20))  # did it match the fumes sensor plus fresh air?


def fumes_match_values(value: float, fumes: float | None) -> bool | None:
    """The existing numeric proxy clue, without making any claim of direct sensing."""
    return FRESH[0] <= value - fumes <= FRESH[1] if fumes is not None and fumes >= FUMES_COUNT else None


def _fumes_match(hass: HomeAssistant, entity_id: str, value: float) -> bool | None:
    """Whether a carbon dioxide reading is just the same device's fumes reading plus fresh air; None if it can't be told."""
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None or not entry.device_id:
        return None
    for other in er.async_entries_for_device(registry, entry.device_id):
        state = hass.states.get(other.entity_id)
        if state is not None and state.attributes.get("device_class") in FUMES:
            match = fumes_match_values(value, finite_float(state.state))
            if match is not None:
                return match
    return None


def worked_out(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether this "carbon dioxide" is only worked out from a fumes sensor, going by what both say now."""
    state = hass.states.get(entity_id)
    if state is None or KINDS.get(state.attributes.get("device_class")) != "co2":
        return False
    value = finite_float(state.state)
    return value is not None and bool(_fumes_match(hass, entity_id, value))


class AirCoach:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self.readings: dict[str, Reading] = {}
        self.said: list[dict[str, Any]] = []  # the last few nudges (time, room, kind, value), for the Mind page
        self._unsub = None
        self._timers: dict[str, Callable[[], None]] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_AIR))

    @staticmethod
    def limits(options: dict[str, Any]) -> dict[str, float]:
        out = {}
        for kind, key, default in (("co2", CONF_CO2_LIMIT, DEFAULT_CO2), ("pm25", CONF_PM25_LIMIT, DEFAULT_PM25)):
            value = finite_float(options.get(key, default))
            out[kind] = value if value is not None and value > 0 else float(default)
        return out

    def limit(self, kind: str) -> float:
        return self.limits(self.options)[kind]

    def sensors(self) -> dict[str, str]:
        """entity_id -> kind: the chosen sensors, else every carbon dioxide and PM2.5 sensor."""
        chosen = self.options.get(CONF_AIR_SENSORS) or []
        states = [self.hass.states.get(e) for e in chosen] if chosen else self.hass.states.async_all("sensor")
        out = {}
        for state in states:
            if state is not None and (kind := KINDS.get(state.attributes.get("device_class"))):
                out[state.entity_id] = kind
        return out

    async def async_start(self) -> None:
        self._unsub = self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._changed, event_filter=self._wanted)
        for entity_id, kind in self.sensors().items():
            self._read(entity_id, kind)

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        for cancel in self._timers.values():
            cancel()
        self._timers.clear()
        self.readings.clear()

    @callback
    def _wanted(self, data: dict[str, Any]) -> bool:
        entity_id = data["entity_id"]
        if not entity_id.startswith("sensor.") or not self.enabled:
            return False  # switched off since it started: nothing is read
        chosen = self.options.get(CONF_AIR_SENSORS) or []
        if chosen:
            return entity_id in chosen
        new = data.get("new_state")
        return entity_id in self.readings or (new is not None and new.attributes.get("device_class") in KINDS)

    @callback
    def _changed(self, event: Event) -> None:
        new = event.data.get("new_state")
        kind = KINDS.get(new.attributes.get("device_class")) if new is not None else None
        if kind is None:
            self.readings.pop(event.data["entity_id"], None)
            return
        self._read(event.data["entity_id"], kind)

    @callback
    def _read(self, entity_id: str, kind: str) -> None:
        state = self.hass.states.get(entity_id)
        value = finite_float(state.state) if state is not None else None
        if value is None or value < 0:
            return  # unavailable or nonsense: keep the last good reading's clock, but don't move it
        reading = self.readings.get(entity_id)
        if reading is None:
            reading = self.readings[entity_id] = Reading(entity_id, kind, area_of(self.hass, entity_id), value)
        reading.value = value
        self._pair(reading)
        limit = self.limit(kind)
        now = dt_util.utcnow()
        if value < limit * STRONG:
            reading.strong_since = None
        elif reading.strong_since is None:
            reading.strong_since = now
            if reading.high_since is not None and now - reading.high_since >= HOLD:
                self._later(entity_id, STRONG_HOLD)
        if value >= limit:
            if reading.high_since is None:
                reading.high_since = now
                self._later(entity_id, HOLD)
            elif now - reading.high_since >= HOLD:
                self._consider(reading)
        else:
            reading.high_since = None
            if value < limit * CLEAR:
                reading.spell_said = reading.strong_said = False  # aired: the next spell may be mentioned

    @callback
    def _pair(self, reading: Reading) -> None:
        if reading.kind == "co2" and (match := _fumes_match(self.hass, reading.entity_id, reading.value)) is not None:
            reading.pairs.append(match)

    def fumes(self, reading: Reading) -> bool:
        """Is this "carbon dioxide" really the fumes sensor? Most of the pairs decide: the two never report at once."""
        return bool(reading.pairs) and sum(reading.pairs) * 2 >= len(reading.pairs)

    def strong(self, reading: Reading, now: datetime) -> bool:
        return reading.kind == "co2" and reading.strong_since is not None and now - reading.strong_since >= STRONG_HOLD

    def _later(self, entity_id: str, delay: timedelta) -> None:
        """Look again once the reading has been high for long enough, even if the sensor goes quiet."""
        if cancel := self._timers.pop(entity_id, None):
            cancel()

        @callback
        def _again(_now) -> None:
            self._timers.pop(entity_id, None)
            reading = self.readings.get(entity_id)
            if reading is not None and reading.high_since is not None:
                self._pair(reading)  # both have settled by now
                if reading.strong_since is not None and dt_util.utcnow() - reading.strong_since < STRONG_HOLD:
                    self._later(entity_id, STRONG_HOLD)  # it has only just got this bad: look once more
                self._consider(reading)

        self._timers[entity_id] = async_call_later(self.hass, delay.total_seconds() + 1, _again)

    def _room_name(self, area: str | None) -> str | None:
        entry = ar.async_get(self.hass).async_get_area(area) if area else None
        return entry.name if entry else None

    def _open_in(self, area: str) -> bool:
        for state in self.hass.states.async_all("binary_sensor"):
            if (state.state == "on" and state.attributes.get("device_class") in OPEN_CLASSES
                    and area_of(self.hass, state.entity_id) == area):
                return True
        return False

    def _purifier(self, area: str | None) -> str | None:
        """"on" or "off" for an air purifier in that room, None when there isn't one."""
        found = None
        registry = er.async_get(self.hass)
        for domain in ("fan", "switch", "humidifier", "climate"):
            for state in self.hass.states.async_all(domain):
                if state.state in ("unavailable", "unknown") or not _PURIFIER.search(f"{state.name} {state.entity_id}"):
                    continue
                entry = registry.async_get(state.entity_id)
                if (entry is not None and entry.entity_category is not None) or area_of(self.hass, state.entity_id) != area:
                    continue  # its display light or child lock isn't it running
                if state.state != "off":
                    return "on"
                found = "off"
        return found

    def _someone_in(self, area: str) -> bool:
        rt = self._rt()
        tracker = getattr(rt, "tracker", None)
        return bool(tracker is not None and area in tracker.occupied_areas())

    def _cooldown_scope(self, reading: Reading, strong: bool) -> str | None:
        """Bind a delivered warning to the same registry source, room, threshold and severity."""
        entry = er.async_get(self.hass).async_get(reading.entity_id)
        if entry is None or entry.disabled_by or not reading.area:
            return None  # a source we cannot identify must not suppress a future warning
        cfg = self.hass.config_entries.async_get_entry(entry.config_entry_id) if entry.config_entry_id else None
        source = (entry.id, entry.platform, entry.unique_id, entry.device_id, entry.config_entry_id,
                  getattr(cfg, "modified_at", None), reading.area, reading.kind, self.limit(reading.kind), strong)
        return "air:" + sha256(repr(source).encode()).hexdigest()

    def _delivered_recently(self, reading: Reading, now: datetime, room: list[Reading]) -> bool:
        speech = getattr(self._rt(), "speech", None)
        if speech is None:
            return False
        # Only evidence of the stronger warning can suppress another strong
        # warning. A weaker remark before a restart must not hide worsening air.
        severities = (True,) if self.strong(reading, now) else (False, True)
        return any(speech.cooldown_recent(scope, AGAIN_AFTER) for other in room for strong in severities
                   if (scope := self._cooldown_scope(other, strong)) is not None)

    def why_not(self, reading: Reading, now: datetime | None = None) -> str | None:
        """Why this high reading isn't worth a word now, or None when it is."""
        now = now or dt_util.utcnow()
        if not self.enabled:
            return "the air coach is off"
        if reading.high_since is None or now - reading.high_since < HOLD:
            return "not high for long enough"
        same_room = [other for other in self.readings.values() if other.area == reading.area]
        # far worse than when it was mentioned: one stronger word, whatever was said before
        worse = (self.strong(reading, now) and any(other.spell_said for other in same_room)
                 and not any(other.strong_said for other in same_room))
        if any(other.spell_said for other in same_room) and not worse:
            return "already said, and the room hasn't been aired since"
        if not worse and (any(other.said_at is not None and now - other.said_at < AGAIN_AFTER for other in same_room)
                          or self._delivered_recently(reading, now, same_room)):
            return "said in the last three hours"
        if not reading.area or not self._room_name(reading.area):
            return "the sensor isn't in a room"
        if self._open_in(reading.area):
            return "a window or door there is already open"
        if not self._someone_in(reading.area):
            return "nobody is in that room"
        rt = self._rt()
        if not worse and rt is not None and rt.speech.subject_said(f"air:{reading.area}", AGAIN_AFTER):
            return "another remark has already mentioned the air there"
        if rt is not None and getattr(getattr(rt, "sleep", None), "asleep", False):
            return "the house is asleep"
        speech = getattr(rt, "speech", None)
        if speech is not None and speech.quiet_now():
            return "it's quiet hours"
        return None

    def sentence(self, reading: Reading) -> str:
        # Plain numbers (no thousands comma) and the room as a slot, so phrases.py can say it in the house's language.
        room = (self._room_name(reading.area) or "room").lower().removeprefix("the ")
        strong = self.strong(reading, dt_util.utcnow())
        if reading.kind == "co2" and self.fumes(reading):
            if strong:
                return f"There are a lot of fumes in the {room}. Open a window, and check what's causing them."
            return f"There are fumes building up in the {room}. Ten minutes with a window open would clear them."
        if reading.kind == "co2" and strong:
            return (f"The {room} really needs fresh air: carbon dioxide is very high, at {round(reading.value)}. "
                    "Please open a window now.")
        if reading.kind == "co2":
            return (f"The {room} is getting stuffy: carbon dioxide is at {round(reading.value)}. "
                    "Ten minutes with a window open would freshen it.")
        dust = f"There's a lot of dust or smoke in the {room}: fine particles are at {round(reading.value)}. "
        purifier = self._purifier(reading.area)
        if purifier == "on":  # 25 Dec, live: suggested three times in an afternoon while it was already running
            return dust + "The purifier's already on, so an open window would help most."
        if purifier is None:
            return dust + "An open window would clear it."
        return dust + "An open window or the purifier would clear it."

    @callback
    def _consider(self, reading: Reading) -> None:
        if self.why_not(reading) is None:
            reading.said_at = dt_util.utcnow()  # once, even if the speaker is busy
            reading.spell_said = True
            reading.strong_said = self.strong(reading, reading.said_at)
            self.hass.async_create_task(self._async_say(reading), eager_start=False)

    async def _async_say(self, reading: Reading) -> None:
        rt = self._rt()
        if rt is None:
            return
        text = self.sentence(reading)
        strong = self.strong(reading, dt_util.utcnow())
        scope = self._cooldown_scope(reading, strong)
        when = reading.said_at or dt_util.utcnow()
        stamp = privacy_stamp(rt)
        name = "fumes" if self.fumes(reading) else KIND_NAMES[reading.kind]
        with because(f"the {(self._room_name(reading.area) or 'room').lower()}'s {name} had been over "
                     f"{round(self.limit(reading.kind)):,} for ten minutes with someone in there"):
            result = await rt.speech.async_say(text, "normal", None, source="air")
        if result.spoken:
            rt.speech.note_subjects(f"air:{reading.area}")
            if (scope is not None and self._rt() is rt and privacy_stamp(rt) == stamp and not rt.speech.guest_mode
                    and self._cooldown_scope(reading, strong) == scope):
                # Only accepted deliveries survive a restart. The in-memory
                # spell still follows its existing rules until recovery.
                rt.speech.note_cooldown(scope, when)
        self.said = ([{"time": dt_util.utcnow().isoformat(), "area": reading.area, "kind": reading.kind,
                       "value": round(reading.value), "spoken": bool(result.spoken)}] + self.said)[:10]

    def status(self) -> dict[str, Any]:
        """What each air sensor reads now and, when it is over its limit, why nothing has been said (check_now)."""
        now = dt_util.utcnow()
        rows = []
        for entity_id, kind in self.sensors().items():
            state = self.hass.states.get(entity_id)
            value = finite_float(state.state) if state is not None else None
            reading = self.readings.get(entity_id) or Reading(entity_id, kind, area_of(self.hass, entity_id), value or 0)
            limit = self.limit(kind)
            row: dict[str, Any] = {"sensor": entity_id, "room": self._room_name(reading.area), "kind": kind,
                                   "value": None if value is None else round(value), "limit": round(limit)}
            if self.fumes(reading):
                row["worked_out_from_fumes"] = True  # no carbon dioxide sensor in it: see the top of this file
            if value is not None and value >= limit:
                row["why_not"] = self.why_not(reading, now) or "about to say so"
            rows.append(row)
        rows.sort(key=lambda row: (row["room"] or "~", row["kind"]))
        return {"on": self.enabled, "sensors": rows, "said": list(self.said)}
