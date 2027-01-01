"""The house model: how each room warms and cools, what each device costs to run, and what's normal here.

Learned every night from Home Assistant's own long-term statistics and the thermostats' history (four weeks), with
no AI, no polling and nothing to set up. Three parts:

* **rooms** — how fast each room loses heat and how fast the heating warms it (``thermal.py``). A room is only used
  once its forecasts beat "it stays as it is" on days they had not seen; until then it says what it is waiting for;
* **devices** — from the Energy dashboard: what each uses on an average day, what it draws while it runs, and what
  that costs at the price in Settings;
* **normal** — the usual daily value and spread of the house's readings (temperatures, humidity, air, energy), so
  "is that normal?" has a real answer and a reading drifting away can be noticed.

Everything that uses it asks through ``room()``, ``device()`` and ``normal()``, which give None when there isn't
enough evidence. It changes nothing in the house.

Switch: Settings → Memory & learning → House model (off by default). Switched off, nothing is read or learned and the
page's card goes; what it had learned is kept for when it is switched back on.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from statistics import mean, median
from typing import Any

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import thermal
from .const import CONF_OUTDOOR_AREAS, DOMAIN
from .numeric import finite_float
from .temperature import ha_unit

_LOGGER = logging.getLogger(__name__)

CONF_HOUSE_MODEL = "house_model"
CONF_HEATING_KW = "heating_burn_kw"  # what the main heating uses while it's on, when there is no meter for it
DAYS = 28
FIT_VERSION = 2  # refit existing room models once when the validated form changes
STALE = timedelta(hours=26)
HOUR = 3600
DEAD = ("unknown", "unavailable")
NORMAL_CLASSES = ("temperature", "humidity", "carbon_dioxide", "pm25", "power")
MAX_NORMAL = 250
MIN_DAYS = 7  # days before "usual" means anything
SPREAD = 4.0  # this many typical spreads away is unusual
# the smallest difference worth calling unusual, however steady the reading usually is
LEAST = {"temperature": 1.5, "humidity": 8.0, "carbon_dioxide": 250.0, "pm25": 10.0, "power": 15.0, "energy": 0.3}
RUNNING_SHARE = 0.1  # an hour whose peak is over this share of the device's highest: it ran
STANDBY_WATTS = 5.0
HEATING_MODES = ("heat", "heat_cool", "auto")


def hour_of(when: datetime | float | None) -> int | None:
    """Whole hours since 1970 (statistics rows give seconds; states give a time)."""
    if isinstance(when, datetime):
        return int(when.timestamp() // HOUR)
    number = finite_float(when)
    return None if number is None else int(number // HOUR)


def calling(state: State) -> bool | None:
    """Is this thermostat asking for heat? Its own word when it reports one, else set above what it reads."""
    if state.state in DEAD:
        return None
    if state.state not in HEATING_MODES:
        return False
    if isinstance(action := state.attributes.get("hvac_action"), str):
        return action in ("heating", "preheating")
    target, here = finite_float(state.attributes.get("temperature")), finite_float(state.attributes.get("current_temperature"))
    return None if target is None or here is None else target > here


def hourly(states: list[State], value: Callable[[State], float | None], end: datetime) -> thermal.Series:
    """Time-weighted hourly averages from recorded states. An hour with a hole in it is left out."""
    total: dict[int, float] = {}
    covered: dict[int, float] = {}
    for state, after in zip(states, [*states[1:], None]):
        amount = value(state)
        begin = state.last_updated.timestamp()
        until = (after.last_updated if after is not None else end).timestamp()
        while amount is not None and begin < until:
            hour = int(begin // HOUR)
            stop = min(until, (hour + 1) * HOUR)
            total[hour] = total.get(hour, 0.0) + amount * (stop - begin)
            covered[hour] = covered.get(hour, 0.0) + stop - begin
            begin = stop
    return {h: total[h] / covered[h] for h in total if covered[h] >= HOUR * 0.99}


def usual(values: list[float], kind: str) -> dict[str, Any] | None:
    """The usual value and the band that is normal for it, or None with too few days."""
    if len(values) < MIN_DAYS:
        return None
    middle = median(values)
    spread = 1.4826 * median(abs(v - middle) for v in values)
    room = max(SPREAD * spread, LEAST.get(kind, 0.0), 0.05 * abs(middle))
    return {"usual": round(middle, 3), "low": round(middle - room, 3), "high": round(middle + room, 3), "days": len(values)}


def running_watts(peaks: list[float]) -> float | None:
    """What a device draws while it runs, from the highest reading of each hour."""
    top = max(peaks, default=0.0)
    if top < STANDBY_WATTS:
        return None
    return round(median(p for p in peaks if p >= max(STANDBY_WATTS, top * RUNNING_SHARE)), 1)


class HouseModel:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.house_model")
        self.rooms: dict[str, dict[str, Any]] = {}  # area id -> {"model", "why", "own"}
        self.zones: dict[str, dict[str, Any]] = {}  # thermostat -> the same, for the air it measures itself
        self.devices: dict[str, dict[str, Any]] = {}  # energy statistic -> name, a day's use, watts while running
        self.usuals: dict[str, dict[str, Any]] = {}  # sensor -> its usual value, the normal band and yesterday
        self.heating_kw: float | None = None  # measured by the heating's own meter
        self.learned_at: str | None = None
        self._fit_version = 0
        self.problem: str | None = None
        self._unsubs: list[Callable[[], None]] = []
        self._stopped = False
        self._learning = False
        self._nightly_busy = False
        self.predictions = []

    @property
    def enabled(self) -> bool:
        return bool(self.options.get(CONF_HOUSE_MODEL))

    async def async_start(self) -> None:
        self._stopped = False
        data = await self._store.async_load() or {}
        for name in ("rooms", "zones", "devices", "usuals"):
            setattr(self, name, dict(data.get(name) or {}))
        self.heating_kw, self.learned_at = data.get("heating_kw"), data.get("learned_at")
        self._fit_version = data.get("fit_version", 0)
        from .house_scenario import valid_saved_prediction

        saved = data.get("predictions")
        self.predictions = [row for row in saved[-10:] if valid_saved_prediction(row)
                            ] if self.enabled and self.options.get("house_scenarios") and isinstance(saved, list) else []
        if saved and saved != self.predictions:
            self.save_predictions()
        self._unsubs.append(async_track_time_change(self.hass, self._nightly, hour=4, minute=20, second=0))
        last = dt_util.parse_datetime(self.learned_at) if self.learned_at else None
        if self._fit_version != FIT_VERSION or last is None or dt_util.utcnow() - last > STALE:
            from homeassistant.helpers.start import async_at_started

            self._unsubs.append(async_at_started(self.hass, self._nightly))

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _nightly(self, _now: Any) -> None:
        if self.enabled and not self._stopped:
            self.hass.async_create_background_task(self._async_nightly(), "sentient_house_model")

    async def _async_nightly(self) -> None:
        """Keep explicit forecast follow-ups within the existing learning cycle."""
        if self._nightly_busy or self._learning or self._stopped or not self.enabled:
            return
        self._nightly_busy = True
        try:
            await self.async_learn()
            from .house_scenario import reconcile
            from .request_evidence import privacy_stamp

            rt = self._rt()
            if rt is None or not self.predictions:
                return
            options, stamp = self.options, privacy_stamp(rt)

            def current():
                return (not self._stopped and self.enabled and self.options is options
                        and self.options.get("house_scenarios") and self._rt() is rt
                        and privacy_stamp(rt) == stamp and not rt.speech.guest_mode)

            if current():
                await reconcile(self.hass, rt, current)
        except Exception:  # noqa: BLE001 -- never let a failed follow-up prevent the next night's learning
            _LOGGER.debug("Sentient could not check saved house forecasts", exc_info=True)
        finally:
            self._nightly_busy = False

    # ----- which sensors ------------------------------------------------------------------------------------
    def main_heating(self) -> list[str]:
        """The thermostats Settings calls the heating, else the only one there is."""
        chosen = [e for e in self.options.get("heating_entities") or [] if e.startswith("climate.")]
        if chosen:
            return chosen
        every = [s.entity_id for s in self.hass.states.async_all("climate") if "current_temperature" in s.attributes]
        return every if len(every) == 1 else []

    def room_sensors(self) -> dict[str, list[str]]:
        """area -> its temperature sensors: the one chosen for the area in Home Assistant, else every one that
        measures the room (never a chip's, a tablet's or an appliance's own)."""
        from .glance import GADGET_DOMAINS, _chip
        from .presence import area_of

        outdoor = set(self.options.get(CONF_OUTDOOR_AREAS) or [])
        entities = er.async_get(self.hass)
        gadgets = {e.device_id for e in entities.entities.values() if e.device_id and e.domain in GADGET_DOMAINS}
        out: dict[str, list[str]] = {}
        for area in ar.async_get(self.hass).async_list_areas():
            chosen = getattr(area, "temperature_entity_id", None)
            if chosen and area.id not in outdoor and self.hass.states.get(chosen) is not None:
                out[area.id] = [chosen]
        chosen_areas = set(out)
        for st in self.hass.states.async_all("sensor"):
            if st.attributes.get("device_class") != "temperature" or _chip(st):
                continue
            entry = entities.async_get(st.entity_id)
            if entry is None or entry.entity_category is not None or entry.hidden_by or entry.device_id in gadgets:
                continue
            area = area_of(self.hass, st.entity_id)
            if area and area not in outdoor and area not in chosen_areas:
                out.setdefault(area, []).append(st.entity_id)
        return out

    def outside_sensor(self) -> str | None:
        """A sensor for the air outside: one whose name says so."""
        found = [s for s in self.hass.states.async_all("sensor") if s.attributes.get("device_class") == "temperature"
                 and any(w in f"{s.entity_id} {s.name}".lower() for w in ("outside", "outdoor"))]
        return min(found, key=lambda s: len(s.entity_id)).entity_id if found else None

    def weather(self) -> str | None:
        chosen = self.options.get("briefing_weather")
        if chosen and self.hass.states.get(chosen) is not None:
            return chosen
        return next((s.entity_id for s in self.hass.states.async_all("weather") if s.attributes.get("temperature") is not None), None)

    def outside_now(self) -> float | None:
        if (sensor := self.outside_sensor()) and (st := self.hass.states.get(sensor)) and (v := finite_float(st.state)) is not None:
            return v
        st = self.hass.states.get(self.weather() or "")
        return finite_float(st.attributes.get("temperature")) if st else None

    # ----- learning -----------------------------------------------------------------------------------------
    def has_learned_evidence(self) -> bool:
        """A useful fit, measured device/reading or measured heating power."""
        return bool(any(item.get("model") for item in (*self.rooms.values(), *self.zones.values()))
                    or self.devices or self.usuals or self.heating_kw is not None)

    async def async_learn(self) -> dict[str, Any]:
        """Read four weeks and learn from them. Nothing already learned is lost when the history can't be read."""
        if self._learning or self._stopped or not self.enabled:
            return self.report()
        if "recorder" not in self.hass.config.components:
            self.problem = "Home Assistant's history isn't available"
            return self.report()
        self._learning = True
        options = self.options
        try:
            from .energy import _devices, _prefs

            energy = _devices(await _prefs(self.hass), self.hass)
            found = await self._async_read(energy)
            learned = await self.hass.async_add_executor_job(self._work_out, found)
            if self._stopped or not self.enabled or self.options is not options:
                return self.report()  # settings changed meanwhile: the next run uses them
            self.rooms, self.zones, self.usuals = learned["rooms"], learned["zones"], learned["usuals"]
            self.devices, self.heating_kw = learned["devices"], learned["heating_kw"]
            self.learned_at, self.problem = dt_util.utcnow().isoformat(), None
            self._fit_version = FIT_VERSION
            await self._store.async_save(self._saved())
            if self.has_learned_evidence() and not self._stopped and self.enabled and self.options is options:
                if usage := getattr(self._rt(), "usage", None):
                    usage.hit("house_model")  # successful local learning, not a page refresh
        except Exception:  # noqa: BLE001 - what was learned before still stands
            _LOGGER.warning("Sentient's house model couldn't read the house's history", exc_info=True)
            self.problem = "the house's history couldn't be read last time"
        finally:
            self._learning = False
        return self.report()

    def _saved(self):
        return {"rooms": self.rooms, "zones": self.zones, "devices": self.devices,
                "usuals": self.usuals, "heating_kw": self.heating_kw, "learned_at": self.learned_at,
                "fit_version": self._fit_version,
                **({"predictions": self.predictions} if self.options.get("house_scenarios") else {})}

    def save_predictions(self):
        self._store.async_delay_save(self._saved, 1)

    def clear_predictions(self):
        if self.predictions:
            self.predictions = []
            self.save_predictions()

    async def _async_read(self, energy: dict[str, str]) -> dict[str, Any]:
        """Everything the sums need, read on the recorder's own thread."""
        from homeassistant.components.recorder import get_instance, history
        from homeassistant.components.recorder.statistics import statistics_during_period

        now = dt_util.utcnow()
        until = now.replace(minute=0, second=0, microsecond=0)
        midnight = dt_util.start_of_local_day()
        since = dt_util.as_utc(midnight - timedelta(days=DAYS))
        rooms = self.room_sensors()
        outside, weather = self.outside_sensor(), self.weather()
        heaters = [s.entity_id for s in self.hass.states.async_all("climate") if "current_temperature" in s.attributes]
        power = {stat: sensor for stat in energy if (sensor := self._power_sensor(stat))}
        meter = self.options.get("heating_energy_sensor")
        temps = {e for sensors in rooms.values() for e in sensors} | ({outside} if outside else set())
        totals = {*energy, *([meter] if meter else [])}
        kinds = {s.entity_id: s.attributes["device_class"] for s in self.hass.states.async_all("sensor")
                 if s.attributes.get("device_class") in NORMAL_CLASSES and s.attributes.get("state_class") == "measurement"}
        for stat in energy:
            kinds[stat] = "energy"
        kinds = dict(sorted(kinds.items(), key=lambda kv: (kv[1] != "energy", kv[0]))[:MAX_NORMAL])
        units = {"temperature": ha_unit(self.hass), "energy": "kWh", "power": "W"}
        # weather has no statistics, so its history is only read when there is no sensor outside
        tracked = [*heaters, *([weather] if weather and not outside else [])]

        def read() -> dict[str, Any]:
            def rows(ids: set[str], period: str, what: set[str], end: datetime) -> dict[str, list[dict[str, Any]]]:
                return statistics_during_period(self.hass, since, end, ids, period, units, what) if ids else {}

            return {
                "hours": rows(temps, "hour", {"mean"}, until), "used": rows(totals, "hour", {"change"}, until),
                "peaks": rows(set(power.values()), "hour", {"max"}, until),
                # up to a second before midnight: asked by the day, Home Assistant includes the whole day the end falls in
                "days": rows(set(kinds), "day", {"mean", "change"}, dt_util.as_utc(midnight) - timedelta(seconds=1)),
                "states": history.get_significant_states(self.hass, since, now, tracked, significant_changes_only=False,
                                                         minimal_response=False) if tracked else {},
            }

        found = await get_instance(self.hass).async_add_executor_job(read)
        from .presence import area_of

        return {**found, "rooms": rooms, "outside": outside, "weather": weather, "heaters": heaters, "energy": energy,
                "power": power, "meter": meter, "kinds": kinds, "main": self.main_heating(), "now": now,
                "heater_areas": {e: area_of(self.hass, e) for e in heaters}}

    def _power_sensor(self, stat: str) -> str | None:
        """The live power reading an energy total is made from, or the one on the same device."""
        st = self.hass.states.get(stat)
        if st is None:
            return None
        source = st.attributes.get("source")
        if isinstance(source, str) and (src := self.hass.states.get(source)) and src.attributes.get("device_class") == "power":
            return source
        entities = er.async_get(self.hass)
        entry = entities.async_get(stat)
        if entry is None or not entry.device_id:
            return None
        same = [e.entity_id for e in er.async_entries_for_device(entities, entry.device_id)
                if (s := self.hass.states.get(e.entity_id)) and s.attributes.get("device_class") == "power"]
        return same[0] if len(same) == 1 else None

    def _work_out(self, found: dict[str, Any]) -> dict[str, Any]:
        """The sums (off the event loop; touches nothing but what it was given)."""
        def series(rows: list[dict[str, Any]] | None, key: str) -> thermal.Series:
            return {h: v for r in rows or [] if (h := hour_of(r.get("start"))) is not None and (v := finite_float(r.get(key))) is not None}

        now, states = found["now"], found["states"]
        outside = series(found["hours"].get(found["outside"]), "mean") if found["outside"] else hourly(
            states.get(found["weather"], []), lambda s: None if s.state in DEAD else finite_float(s.attributes.get("temperature")), now)
        asks = {e: hourly(states.get(e, []), lambda s: None if (c := calling(s)) is None else float(c), now) for e in found["heaters"]}
        main = [asks[e] for e in found["main"] if e in asks]
        # with several main thermostats, the heating is on when any of them asks
        heat = {h: max(s[h] for s in main) for h in set.intersection(*(set(s) for s in main))} if main else {}

        def fit(temps: thermal.Series, on: thermal.Series, own: thermal.Series | None = None, *,
                daily_patterns: bool = False) -> dict[str, Any]:
            if not outside:
                return {"model": None, "why": "there is no temperature for outside"}
            if not on:
                return {"model": None, "why": "no main heating is chosen, or it has no history yet"}
            model, why = thermal.learn(temps, outside, on, own, daily_patterns=daily_patterns)
            return {"model": model.dump() if model else None, "why": why}

        rooms = {}
        for area, sensors in found["rooms"].items():
            each = [s for e in sensors if (s := series(found["hours"].get(e), "mean"))]
            temps = {h: mean(s[h] for s in each) for h in set.intersection(*(set(s) for s in each))} if each else {}
            own = next((e for e in found["heaters"] if found["heater_areas"].get(e) == area and e not in found["main"]), None)
            rooms[area] = {**fit(temps, heat, asks.get(own) if own else None, daily_patterns=True), "own": own}
        zones = {e: fit(hourly(states.get(e, []), lambda s: None if s.state in DEAD else finite_float(s.attributes.get("current_temperature")), now),
                        asks[e]) for e in found["heaters"]}

        devices = {}
        for stat, name in found["energy"].items():
            used = series(found["used"].get(stat), "change")
            days: dict[str, float] = {}
            for hour, change in used.items():
                if change >= 0:  # a meter that was reset isn't use
                    day = dt_util.as_local(dt_util.utc_from_timestamp(hour * HOUR)).date().isoformat()
                    days[day] = days.get(day, 0.0) + change
            days.pop(dt_util.as_local(now).date().isoformat(), None)  # today isn't over
            days.pop(min(days), None) if days else None  # nor may the first day it was measured be whole
            if days:
                devices[stat] = {"name": name, "kwh_a_day": round(mean(days.values()), 3), "days": len(days),
                                 "most": round(max(days.values()), 3),
                                 "watts": running_watts(list(series(found["peaks"].get(found["power"].get(stat)), "max").values()))}
        kw = None
        if found["meter"] and heat:
            burnt = series(found["used"].get(found["meter"]), "change")
            both = [h for h in burnt if h in heat and burnt[h] >= 0]
            if (hours_on := sum(heat[h] for h in both)) >= thermal.MIN_HEATED:
                kw = round(sum(burnt[h] for h in both) / hours_on, 3)
        usuals = {}
        for sensor, kind in found["kinds"].items():
            values = [v for r in found["days"].get(sensor, []) if (v := finite_float(r.get("change" if kind == "energy" else "mean"))) is not None
                      and (kind != "energy" or v >= 0)]
            if len(values) > MIN_DAYS and (band := usual(values[:-1], kind)):
                usuals[sensor] = {**band, "kind": kind, "latest": round(values[-1], 3)}
        return {"rooms": rooms, "zones": zones, "devices": devices, "usuals": usuals, "heating_kw": kw}

    # ----- asking -------------------------------------------------------------------------------------------
    @staticmethod
    def _model(item: dict[str, Any] | None) -> thermal.Room | None:
        return thermal.Room(**item["model"]) if item and item.get("model") else None

    def room(self, area_id: str) -> thermal.Room | None:
        """How a room warms and cools, or None while it is still learning."""
        return self._model(self.rooms.get(area_id)) if self.enabled else None

    def zone(self, entity_id: str) -> thermal.Room | None:
        """The same for the air a thermostat measures itself."""
        return self._model(self.zones.get(entity_id)) if self.enabled else None

    def device(self, entity: str) -> dict[str, Any] | None:
        """What a device uses and costs: by its energy total, anything else on the same device, or its name."""
        if not self.enabled:
            return None
        if (stat := entity if entity in self.devices else self._energy_of(entity)) is None:
            return None
        item = self.devices[stat]
        price = self.price()
        out = {"energy": stat, **item}
        if item["watts"]:
            out["hours_a_day"] = round(item["kwh_a_day"] * 1000 / item["watts"], 1)
        if price is not None:
            out["cost_a_day"] = round(item["kwh_a_day"] * price, 2)
            if item["watts"]:
                out["cost_an_hour"] = round(item["watts"] / 1000 * price, 3)
        return out

    def _energy_of(self, entity: str) -> str | None:
        entities = er.async_get(self.hass)
        entry = entities.async_get(entity)
        if entry is not None and entry.device_id:
            same = [s for s in self.devices if (e := entities.async_get(s)) and e.device_id == entry.device_id]
            if len(same) == 1:
                return same[0]
        st = self.hass.states.get(entity)
        device = dr.async_get(self.hass).async_get(entry.device_id) if entry and entry.device_id else None
        names = {" ".join(n.casefold().removeprefix("the ").split()) for n in
                 (entity, st.name if st else None, (device.name_by_user or device.name) if device else None) if n}
        same = [s for s, d in self.devices.items() if " ".join(d["name"].casefold().split()) in names]
        return same[0] if len(same) == 1 else None

    def normal(self, entity_id: str) -> dict[str, Any] | None:
        """A sensor's usual daily value, the band that is normal and the last full day, or None."""
        return self.usuals.get(entity_id) if self.enabled else None

    def unusual(self) -> list[dict[str, Any]]:
        """Readings whose last full day was well outside what's normal for them, furthest out first."""
        out = []
        for sensor, u in self.usuals.items() if self.enabled else ():
            if u["low"] <= u["latest"] <= u["high"] or (st := self.hass.states.get(sensor)) is None:
                continue
            width = (u["high"] - u["low"]) / 2 or 1
            out.append({"sensor": sensor, "name": st.name, "usual": u["usual"], "latest": u["latest"], "kind": u["kind"],
                        "unit": st.attributes.get("unit_of_measurement"), "times": round(abs(u["latest"] - u["usual"]) / width, 1)})
        return sorted(out, key=lambda i: -i["times"])

    def price(self) -> float | None:
        """Electricity, in pounds (or the house's currency) a kilowatt-hour."""
        from .energy import _price

        rate = _price(self.hass)
        return rate / 100 if rate else None

    def heating_cost_an_hour(self, entity_id: str) -> tuple[float | None, str]:
        """(cost of an hour of this heating on, how that is known). None when there is nothing to go on."""
        if entity_id in self.main_heating():
            price = finite_float(self.options.get("heating_energy_price_kwh"))
            if not price:
                return None, "no price per kWh is set for the heating"
            if self.heating_kw:
                return self.heating_kw * price, "measured by the heating's meter"
            if kw := finite_float(self.options.get(CONF_HEATING_KW)):
                return kw * price, "an estimate from the heating's power set in Settings"
            return None, "the heating has no meter, and its power isn't set"
        item = self.device(entity_id)
        if item and item.get("cost_an_hour") is not None:
            return item["cost_an_hour"], "measured"
        return None, "it has no energy reading, or no electricity price is set"

    def report(self) -> dict[str, Any]:
        """Everything it knows, for the page and the voice."""
        areas = ar.async_get(self.hass)
        rooms = []
        for area_id, item in self.rooms.items():
            if (area := areas.async_get_area(area_id)) is None:
                continue
            row: dict[str, Any] = {"room": area.name, "area_id": area_id, "learned": bool(item.get("model")), "why": item.get("why")}
            if model := self._model(item):
                row.update(warms_an_hour=round(model.gain, 1), loses_a_tenth=round(model.loss * 10, 2),
                           off_by=round(model.error, 1), checked=model.checks)
                if model.own_gain:
                    row["own_heater_warms_an_hour"] = round(model.own_gain, 1)
            rooms.append(row)
        rooms.sort(key=lambda r: (not r["learned"], r["room"]))
        devices = [d for stat in self.devices if (d := self.device(stat))]
        return {"on": self.enabled, "learned_at": self.learned_at, "problem": self.problem, "learning": self._learning,
                "rooms": rooms, "devices": sorted(devices, key=lambda d: -d["kwh_a_day"]), "unusual": self.unusual()[:8],
                "readings_known": len(self.usuals)}
