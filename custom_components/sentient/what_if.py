"""What if? Answers from the house model, with no AI: "what if I turn the heating off now?", "how long to get to 21?",
"what would leaving the heater on all night cost?".

The heating question is run twice through the learned rooms: as things are set now (the heating schedule's changes
included) and with the change. The difference between the two is the answer. The weather ahead comes from the hourly
forecast, else it is taken to stay as it is outside. Every answer carries how far the model has been out when checked,
and says plainly when a room isn't learned yet or a cost isn't known. Nothing is ever switched or set.
"""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.util import dt as dt_util

from . import thermal
from .numeric import finite_float

_LOGGER = logging.getLogger(__name__)
LONGEST = 24.0  # hours ahead: beyond a day the weather and people matter more than the model


async def async_outside(hass: HomeAssistant, model: Any, hours: float) -> tuple[Callable[[float], float] | None, str]:
    """(temperature outside h hours from now, where that comes from)."""
    now_out = model.outside_now()
    if now_out is None:
        return None, "there is no temperature for outside"
    points = [(0.0, now_out)]
    if weather := model.weather():
        try:
            async with asyncio.timeout(10):
                reply = await hass.services.async_call("weather", "get_forecasts", {"entity_id": weather, "type": "hourly"},
                                                       blocking=True, return_response=True)
            now = dt_util.utcnow()
            for item in (reply or {}).get(weather, {}).get("forecast") or []:
                when, temp = dt_util.parse_datetime(str(item.get("datetime") or "")), finite_float(item.get("temperature"))
                if when is None or when.tzinfo is None or temp is None:
                    continue
                ahead = (when - now) / timedelta(hours=1)
                if 0 < ahead <= hours + 1:
                    points.append((ahead, temp))
        except Exception as err:  # noqa: BLE001 - no forecast: it stays as it is
            _LOGGER.debug("No hourly forecast: %s", err)
    points.sort()

    def at(hour: float) -> float:
        for (a, x), (b, y) in zip(points, points[1:]):
            if a <= hour <= b:
                return x + (y - x) * (hour - a) / (b - a) if b > a else y
        return points[-1][1] if hour > points[-1][0] else points[0][1]

    return at, "the hourly forecast" if len(points) > 1 else "taking it to stay as it is outside now"


def as_set(hass: HomeAssistant, rt: Any, heater: str, hours: float) -> Callable[[float], float | None]:
    """What the thermostat will be asked for as things stand: now's setting, then the heating schedule's changes."""
    st = hass.states.get(heater)
    current = finite_float(st.attributes.get("temperature")) if st is not None and st.state != "off" else None
    changes: list[tuple[float, float]] = []
    programmes = getattr(rt, "heat_prog", None)
    if programmes is not None and programmes.covers(heater):
        from .heating_schedule import changes_ahead, night_temp

        now = dt_util.now()
        for change in changes_ahead(programmes.programmes(), now, night_temp(rt.options, hass), hours):
            if change["heater"] != heater:
                continue
            hour, minute = (int(x) for x in change["at"].split(":"))
            when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if when <= now:
                when += timedelta(days=1)
            changes.append(((when - now) / timedelta(hours=1), change["to"]))
    changes.sort()

    def target(hour: float) -> float | None:
        wanted = current
        for at, temp in changes:
            if at <= hour:
                wanted = temp
        return wanted

    return target


def room_temperatures(hass: HomeAssistant, model: Any) -> dict[str, float]:
    """The learned rooms' temperatures now, from the sensors they were learned from."""
    out = {}
    for area, sensors in model.room_sensors().items():
        values = [v for e in sensors if (st := hass.states.get(e)) and (v := finite_float(st.state)) is not None]
        if values and len(values) == len(sensors) and model.room(area) is not None:
            out[area] = sum(values) / len(values)
    return out


def _clock(hours: float) -> str:
    return f"{dt_util.now() + timedelta(hours=hours):%H:%M}"


async def async_heating(hass: HomeAssistant, rt: Any, *, temperature: float | None, hours: float,
                        start_in: float = 0.0, for_hours: float | None = None) -> dict[str, Any]:
    """The main heating at `temperature` (None: off) from `start_in` hours, for `for_hours` (None: to the end)."""
    model = rt.house_model
    heaters = model.main_heating()
    if len(heaters) != 1:
        return {"error": "Choose the main heating in Settings first" if not heaters
                else "There's more than one main heating, so this can't be worked out for the whole house yet"}
    heater = heaters[0]
    zone, st = model.zone(heater), hass.states.get(heater)
    here = finite_float(st.attributes.get("current_temperature")) if st is not None else None
    if zone is None:
        return {"error": f"Still learning how the house warms: {(model.zones.get(heater) or {}).get('why') or 'nothing learned yet'}"}
    if here is None:
        return {"error": "The thermostat isn't reporting a temperature right now"}
    hours = max(1.0, min(LONGEST, hours))
    outside, weather = await async_outside(hass, model, hours)
    if outside is None:
        return {"error": f"Can't work it out: {weather}"}
    usual = as_set(hass, rt, heater, hours)
    end = hours if for_hours is None else start_in + for_hours

    def changed(at: float) -> float | None:
        return temperature if start_in <= at < end else usual(at)

    temps = room_temperatures(hass, model)
    rooms = {a: model.room(a) for a in temps}
    start_hour = dt_util.utcnow().timestamp() / 3600
    now, then = (thermal.look_ahead(zone, rooms, temps, here, outside, plan, hours, start_hour=start_hour)
                 for plan in (usual, changed))
    names = {a.id: a.name for a in ar.async_get(hass).async_list_areas()}
    out: dict[str, Any] = {
        "if": "the heating is off" if temperature is None else f"the heating is set to {temperature:g}",
        "from": _clock(start_in), "until": _clock(end), "looking_ahead_hours": hours,
        "thermostat": {"now": round(here, 1), "at_the_end": round(then["zone"][-1], 1), "as_set_now": round(now["zone"][-1], 1)},
        "rooms": [{"room": names.get(a, a), "now": round(track[0], 1), "at_the_end": round(track[-1], 1),
                   "as_set_now": round(now["rooms"][a][-1], 1), "usually_within_over_3_hours": round(max(0.1, rooms[a].error), 1)}
                  for a, track in then["rooms"].items()],
        "heating_on_hours": round(then["hours_on"], 1), "heating_on_hours_as_set_now": round(now["hours_on"], 1),
        "weather": weather, "estimate": True,
    }
    if temperature is not None and temperature > here:
        reach = thermal.first_at(then["zone"], temperature, True)
        out["reaches_it_at"] = _clock(reach) if reach is not None else f"not within {hours:g} hours"
    cost, known = model.heating_cost_an_hour(heater)
    if cost is None:
        out["cost"] = f"not known: {known}"
    else:
        from .energy import money

        out["cost"] = money(hass, then["hours_on"] * cost)
        out["cost_as_set_now"] = money(hass, now["hours_on"] * cost)
        out["cost_is"] = known
    unlearned = [names.get(a, a) for a, item in model.rooms.items() if not item.get("model")]
    if unlearned:
        out["not_learned_yet"] = unlearned
    return out


def device(hass: HomeAssistant, rt: Any, entity: str, hours: float) -> dict[str, Any]:
    """A device running for so many hours: what it uses and costs."""
    item = rt.house_model.device(entity)
    if item is None:
        return {"error": "That device has no energy reading on the Energy dashboard, so what it uses isn't known"}
    if not item["watts"]:
        return {"error": f"What {item['name']} draws while it runs isn't known", "average_day_kwh": item["kwh_a_day"]}
    from .energy import money

    kwh = item["watts"] / 1000 * hours
    out = {"device": item["name"], "running_watts": item["watts"], "hours": hours, "kwh": round(kwh, 2),
           "average_day_kwh": item["kwh_a_day"], "estimate": True,
           "note": "Running all of that time at its usual power; a thermostat or a cycle inside it would use less."}
    price = rt.house_model.price()
    out["cost"] = money(hass, kwh * price) if price is not None else "not known: no electricity price is set"
    if price is not None:
        out["average_day_cost"] = money(hass, item["kwh_a_day"] * price)
    return out
