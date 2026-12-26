"""Rain on the way: a word when rain's due within the hour and a window or door is open.

Every ten minutes, while something chosen is open (or any window or door, if none are chosen), the
hourly forecast is read — a plain Home Assistant call, no AI. If rain is due in the next hour: "Rain's
on the way in the next hour, and the bedroom window's open." Never in quiet hours (it's held like any other
remark). Off by default.

It's a warning, so it comes before the rain or not at all: once the weather says it's wet, nothing is said. Something
open for less than ten minutes is someone going in or out. A gate lets no rain in, so gates only count when chosen.
26 Dec, live: eight warnings in a day, seven of them after the rain had started and two of them naming the gate.

Each open window or door is mentioned once: again only when it has been opened again hours later, or after half a day.
What was said is kept over a restart. 21 Dec, live: it was said nine times in one day about the same back door,
because every Home Assistant restart forgot it and three hours was enough to say it again.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
import re
from typing import Any, Callable

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_BRIEFING_WEATHER, CONF_RAIN, CONF_RAIN_ENTITIES, DOMAIN, EVENT_SPOKE
from .security import OPEN_CLASSES
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)

WET = {"rainy", "pouring", "lightning-rainy", "hail", "snowy-rainy", "snowy"}
FORECAST_TIMEOUT = 10
LIKELY = 60  # % chance of rain that counts, when the forecast gives one
AGAIN_AFTER = timedelta(hours=12)  # the same opening, still open
OPEN_FOR = timedelta(minutes=10)  # open this long before it counts: a door used to go in and out isn't left open
SPELL = timedelta(hours=3)  # shut and opened again within this is the same spell of rain, which they've heard about
# "gate" in the languages Sentient speaks, as it turns up in device names and entity ids
_GATE = re.compile(r"(?<![a-z])gates?(?![a-z])|gartentor|hoftor|einfahrtstor|pforte|portail|portillon|\bverja|port[oó]n\b|"
                   r"cancell?[oa]\b|poort\b|\bhek\b|furtka|\bbram[ay]\b|\bbr[aá]n[ak]a?\b|\bbranka|grind(?:en)?\b|"
                   r"l[åa]gen?\b|hageport|portti\b|\bkapu|kertkapu|poart[aă]|port[aã]o\b|bah[cç]e kap[iı]s[iı]|калитк|ворота|"
                   r"хвіртк|πύλη|αυλόπορτα|שער|بوابة|गेट|গেট|대문|門扉|ゲート|大门|院门|大門|院門|cổng|ประตูรั้ว|gerbang", re.I)
SETTLE = timedelta(hours=1)  # another opening soon after: the household has just heard that rain is coming


_RAIN_AND_OPEN = re.compile(r"(?=.*\b(?:rain|snow|wet|storm|shower|hail|pour)\w*)(?=.*\b(?:open|window|door)\w*)", re.I | re.S)


class Rain:
    def __init__(self, hass: HomeAssistant, options: dict[str, Any], rt_getter: Callable[[], Any],
                 entry_id: str | None = None) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self.said: dict[str, str] = {}  # open window or door -> when it was last mentioned
        self._store: Store[dict[str, Any]] | None = Store(hass, 1, f"{DOMAIN}.{entry_id}.rain") if entry_id else None
        self._unsub = self._unsub_spoke = None
        self._generation = 0
        self._stopped = False
        self._lock = asyncio.Lock()

    async def async_start(self) -> None:
        self._stopped = False
        saved = (await self._store.async_load() or {}).get("said") if self._store is not None else None
        if isinstance(saved, dict):
            self.said = {k: v for k, v in saved.items() if isinstance(v, str) and dt_util.parse_datetime(v)}
        self._unsub = async_track_time_interval(self.hass, self._tick, timedelta(minutes=10))
        self._unsub_spoke = self.hass.bus.async_listen(EVENT_SPOKE, self._spoke)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        self._generation += 1
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._unsub_spoke:
            self._unsub_spoke()
            self._unsub_spoke = None

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_RAIN, False))

    @callback
    def _keep(self, said: dict[str, str]) -> None:
        if said != self.said:
            self.said = said
            if self._store is not None:
                self._store.async_delay_save(lambda: {"said": self.said}, 1)

    def _open(self, least: timedelta = OPEN_FOR) -> dict[str, str]:
        """Windows and doors left open, by entity id. One shut hours after it was mentioned is forgotten, so opening
        it again counts."""
        now = dt_util.utcnow()
        chosen = self.options.get(CONF_RAIN_ENTITIES) or []
        states = [self.hass.states.get(e) for e in chosen] if chosen else [
            s for s in self.hass.states.async_all("binary_sensor") if s.attributes.get("device_class") in OPEN_CLASSES
            and not _GATE.search(f"{s.name} {s.entity_id.split('.', 1)[1].replace('_', ' ')}")]
        shut = {s.entity_id for s in states if s is not None and s.state == "off"
                and not ((t := dt_util.parse_datetime(self.said.get(s.entity_id, ""))) and timedelta(0) <= now - t < SPELL)}
        if shut & set(self.said):
            self._keep({k: v for k, v in self.said.items() if k not in shut})
        return {s.entity_id: s.name for s in states
                if s is not None and s.state == "on" and now - s.last_changed >= least}

    def _weather(self) -> str | None:
        return self.options.get(CONF_BRIEFING_WEATHER) or next(
            (s.entity_id for s in self.hass.states.async_all("weather")), None)

    def raining(self) -> bool:
        """Whether the weather already says it's wet: too late for a warning, and anyone can hear it."""
        state = self.hass.states.get(self._weather() or "")
        return state is not None and state.state in WET

    def _unsaid(self, opened: dict[str, str], now: datetime) -> dict[str, str]:
        """The ones not mentioned yet, or not for a long time."""
        return {e: name for e, name in opened.items()
                if (t := dt_util.parse_datetime(self.said.get(e, ""))) is None or not timedelta(0) <= now - t < AGAIN_AFTER}

    def _new(self, opened: dict[str, str], now: datetime) -> bool:
        """Whether any of these is worth a word."""
        times = [t for v in self.said.values() if (t := dt_util.parse_datetime(v)) is not None]
        if any(timedelta(0) <= now - t < SETTLE for t in times):
            return False
        return bool(self._unsaid(opened, now))

    @callback
    def _spoke(self, event: Event) -> None:
        """The briefing or a remark has already put rain and an open window together: that counts as said here too.
        26 Dec, live: the same window in the rain was mentioned three times in a morning, first in the briefing."""
        text = str(event.data.get("message") or "")
        rt = self._rt()
        if event.data.get("source") == "rain" or rt is None or not _RAIN_AND_OPEN.search(text):
            return
        from .guard import _named, _words

        words = _words(text)
        named = [e for e, name in self._open(timedelta(0)).items() if _named(name, words)]
        if named:
            self._keep({**self.said, **dict.fromkeys(named, dt_util.utcnow().isoformat())})
            rt.speech.note_subjects("rain", *(f"open:{e}" for e in named))

    def open_now(self) -> list[str]:
        return list(self._open().values())

    @callback
    def _tick(self, _now: datetime) -> None:
        if self.enabled and self.open_now():  # (also forgets the ones shut since)
            self.hass.async_create_task(self.async_check(), eager_start=False)

    async def async_rain_due(self) -> bool:
        weather_id = self._weather()
        if not weather_id:
            return False
        try:
            async with asyncio.timeout(FORECAST_TIMEOUT):
                resp = await self.hass.services.async_call(
                    "weather", "get_forecasts", {"entity_id": weather_id, "type": "hourly"},
                    blocking=True, return_response=True,
                )
        except Exception as err:  # noqa: BLE001 - no hourly forecast: nothing to say
            _LOGGER.debug("No hourly forecast: %s", err)
            return False
        now = dt_util.utcnow()
        data = resp.get(weather_id) if isinstance(resp, dict) else None
        forecast = data.get('forecast') if isinstance(data, dict) else None
        if not isinstance(forecast, list):
            return False
        for f in forecast:
            if not isinstance(f, dict):
                continue
            when = dt_util.parse_datetime(str(f.get('datetime') or ''))
            if when is None or when.tzinfo is None or not now <= when <= now + timedelta(hours=1):
                continue
            raw = f.get('precipitation_probability')
            chance = finite_float(raw)
            if raw is not None and (chance is None or not 0 <= chance <= 100):
                continue
            if f.get('condition') in WET and (chance is None or chance >= LIKELY):
                return True
            if chance is not None and chance >= 80:
                return True
        return False

    async def async_check(self, force: bool = False) -> dict[str, Any]:
        if self._lock.locked():
            return {'skipped': 'rain check already running'}
        async with self._lock:
            return await self._async_check(force)

    async def _async_check(self, force: bool) -> dict[str, Any]:
        generation, options = self._generation, self.options
        if self._stopped:
            return {'skipped': 'rain checks stopped'}
        if not self.enabled and not force:
            return {"skipped": "rain warnings are off"}
        opened = self.open_now()
        if not opened:
            return {"rain": None, "open": []}
        now = dt_util.utcnow()
        if not force and not self._new(self._open(), now):
            return {"skipped": "already said"}
        if self.raining():
            return {"rain": True, "open": opened, "said": False, "skipped": "it's already raining"}
        if not await self.async_rain_due():
            return {"rain": False, "open": opened}
        if (self._stopped or generation != self._generation or self.options is not options
                or (not force and not self.enabled)):
            return {'skipped': 'rain settings changed while checking'}
        now_open = self._open()
        opened = list(now_open.values())
        if not opened:
            return {'rain': True, 'open': [], 'said': False}
        rt = self._rt()
        if rt is None:
            return {"rain": True, "open": opened}
        # 24 Dec: the same window was named three times in a morning, each time another one was opened
        saying = now_open if force else self._unsaid(now_open, dt_util.utcnow())
        if not saying:
            return {"rain": True, "open": opened, "said": False}  # the new one was shut while the forecast was read
        names = list(saying.values())
        things = names[0] if len(names) == 1 else ", ".join(names[:-1][:3]) + f" and {names[-1]}"
        verb = "is" if len(names) == 1 else "are"
        result = await rt.speech.async_say(
            f"Rain's on the way in the next hour, and the {things.lower()} {verb} open.", "normal", None, source="rain")
        if result.spoken:
            self._keep({**self.said, **dict.fromkeys(saying, dt_util.utcnow().isoformat())})
            rt.speech.note_subjects("rain", *(f"open:{e}" for e in saying))
        return {"rain": True, "open": opened, "said": result.spoken}
