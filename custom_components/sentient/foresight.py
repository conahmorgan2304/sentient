"""Foresight: one look at tomorrow each evening, and a heads-up only when it's worth it.

At a set time (19:30 by default), Sentient gathers tomorrow's calendar events, tomorrow's weather,
alarms and reminders due tomorrow, and asks the AI one thing: is there anything the household should
know or do tonight? ("Frost forecast — the car will need defrosting before the 8:40 appointment.")
Usually there's nothing, and nothing is said. Said where people are; if nobody's about, it's passed
on when someone turns up. Never with guests in.
"""

from __future__ import annotations

import asyncio
import json
import re
from datetime import date, datetime, timedelta
import logging
from pathlib import Path
from typing import Any, Callable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .language import write_in
from .request_evidence import privacy_stamp
from .storage import RecoveryStore
from .ai import AIUnavailable, async_generate
from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_BRIEFING_CALENDARS,
    CONF_BRIEFING_WEATHER,
    CONF_FORESIGHT,
    CONF_FORESIGHT_TIME,
    CONF_HOUSE_RULES,
    DEFAULT_FORESIGHT_TIME,
    DOMAIN,
    personality_line,
)

_LOGGER = logging.getLogger(__name__)



def plain_heads_up(facts: dict[str, Any]) -> str:
    """Tomorrow without the AI: only frost and an early start are worth a word."""
    out: list[str] = []
    weather = facts.get("weather") or {}
    try:
        low = float(weather.get("templow"))
        if weather.get("temperature_unit") == "°F":
            low = (low - 32) * 5 / 9
    except (TypeError, ValueError):
        low = None
    if low is not None and low <= 1:
        out.append("Frost's forecast for tomorrow morning, so the car may need defrosting"
                   + (f" and the water in {facts['animals_living_outside_now'][0].rsplit(' ', 1)[0]} may freeze." if facts.get("animals_living_outside_now") else "."))
    early = [e for e in facts.get("calendar") or [] if e[:2].isdigit() and e[:5] < "09:30"]
    if early:
        when, _, what = early[0].partition(" ")
        out.append(f"Early start tomorrow: {what or 'something'} at {when}.")
    return " ".join(out)

def _simple_weather_shape(facts, recent, rules, language, celsius):
    """Closed weather-only comparison; the model cannot invent another hazard."""
    from .local_shapes import LocalShape
    from .numeric import finite_float
    from .local_shapes import LocalShape

    if (set(facts) != {"tomorrow", "weather"} or celsius is None
            or language.casefold() not in {"en", "english", "british english", "american english"}):
        return None
    weather = facts["weather"]
    if weather.get("condition") not in {"cloudy", "partlycloudy", "sunny", "clear-night"}:
        return None
    # Avoid interpreting unknown units or other weather risks in this narrow
    # contract. The full evidence prompt remains available for mixed cases.
    for field, limit in (("wind_speed", 10), ("precipitation", 0), ("precipitation_probability", 20)):
        if field in weather:
            value = finite_float(weather[field])
            if value is None or not 0 <= value <= limit:
                return None
    if "temperature" in weather:
        high = finite_float(weather["temperature"])
        if high is None:
            return None
        if weather.get("temperature_unit") == "°F":
            high = (high - 32) * 5 / 9
        if high >= 25 or high < celsius:
            return None

    # Only make an exact already-warned flag for an explicit, unambiguous
    # prior warning. Unknown or unrelated previous speech uses the full prompt.
    earlier = [text for text in recent if isinstance(text, str) and re.search(
        r"\b(?:frost|freezing|defrost|below zero|subzero|icy|ice)\b", text, re.I)]
    warned = False
    if earlier:
        warned = any(re.search(r"\btomorrow\b", text, re.I)
                     and re.search(r"\b(?:forecast|expected)\b", text, re.I)
                     and "?" not in text
                     and not re.search(r"\b(?:no|not|never|unlikely|cancelled|won['’]t)\b", text, re.I) for text in earlier)
        if not warned:
            return None
    elif recent:
        return None  # absence of a literal frost word is not certainty about earlier speech
    risk = celsius <= 0
    source = {"forecast_min_celsius": celsius, "freezing_risk": risk, "warning_already_given": warned}
    instructions = (
        "Report a new freezing risk only when freezing_risk is true AND warning_already_given is false. "
        "If either condition fails, report_frost is false. These fields are independently sourced. "
        "No other weather hazard or action can be selected. Follow any house rules. "
        + json.dumps({**source, "house_rules": rules}, ensure_ascii=False, separators=(",", ":"))
    )
    structure = {"report_frost": {"description": "True only for an unreported freezing risk",
                                  "required": True, "selector": {"boolean": {}}}}

    def decode(value):
        if (not isinstance(value, dict) or set(value) != {"report_frost"}
                or type(value["report_frost"]) is not bool):
            return None
        report = value["report_frost"]
        if report and (not risk or warned):
            return None  # independently false, not a valid quiet/positive comparison
        return {"speak": report, "message": "Freezing temperatures are forecast tomorrow." if report else ""}

    return LocalShape(instructions, structure, decode)


def local_foresight_shape(facts, recent, rules, language, personality):
    """Complete source-bound prompt for the local comparison, not a live alert."""
    from .local_shapes import LocalShape
    from .numeric import finite_float

    weather = facts.get("weather") or {}
    unit = weather.get("temperature_unit")
    raw_minimum = weather.get("templow")
    minimum = None if isinstance(raw_minimum, bool) else finite_float(raw_minimum)
    typed = {}
    celsius = None
    if minimum is not None and unit in ("°C", "°F"):
        celsius = minimum if unit == "°C" else (minimum - 32) * 5 / 9
        typed = {"forecast_min_celsius": round(celsius, 2),
                 "minimum_at_or_below_freezing": celsius <= 0}
    narrow = _simple_weather_shape(facts, recent, rules, language, celsius)
    if narrow is not None:
        return narrow
    source = {"facts": facts, "verified_weather_fields": typed,
              "previous_announcements": recent, "house_rules": rules}
    structure = {
        "speak": {"description": "A NEW actionable preparation worth saying tonight", "required": True,
                  "selector": {"boolean": {}}},
        "message": {"description": "At most two grounded sentences, empty when speak is false",
                    "required": True, "selector": {"text": {}}},
    }
    instructions = (
        "Decide whether tomorrow needs a NEW useful heads-up tonight. Ordinary weather is quiet. "
        "Check explicit appointments, alarms, rain, wind, freezing, heat and animal evidence only if listed. "
        "Read forecast, earlier announcements and already scheduled alarms as separate sources; do not repeat "
        "a warning or reminder already given. No invented people, animals, actions, units or weather. "
        "If nothing new, speak=false and message empty; otherwise use at most two short sentences in "
        f"{language}. Follow house rules. No greetings or names. {personality}\n"
        + json.dumps(source, ensure_ascii=False, separators=(",", ":"))
    )

    def decode(value):
        if not isinstance(value, dict) or set(value) != {"speak", "message"} or type(value["speak"]) is not bool:
            return None
        message = value["message"]
        if not isinstance(message, str) or bool(message.strip()) != value["speak"]:
            return None
        return value

    return LocalShape(instructions, structure, decode)


class Foresight:
    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any], rt_getter: Callable[[], Any]) -> None:
        self.hass = hass
        self.options = options
        self._rt = rt_getter
        self._unsub = None
        self._schedule_store = RecoveryStore(hass, 1, f"{DOMAIN}.{entry_id}.foresight_schedule",
                                             private=True, atomic_writes=True)
        self._scheduled_day: date | None = None
        self._schedule_ready = False
        self._scheduled_task: asyncio.Task | None = None
        self._stopped = False
        self.last: dict[str, Any] | None = None
        self._trial_epoch = 0

    async def async_start(self) -> None:
        self._stopped = False
        await self._load_schedule()
        self._unsub = async_track_time_change(self.hass, self._tick, second=10)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        if self._scheduled_task is not None and not self._scheduled_task.done():
            self._scheduled_task.cancel()
        if self._unsub:
            self._unsub()
            self._unsub = None

    async def _load_schedule(self) -> None:
        self._schedule_ready = False
        self._scheduled_day = None

        def existed():
            path = Path(self._schedule_store.path)
            return path.exists() or any(path.parent.glob(path.name + ".corrupt.*"))

        try:
            had_marker = await self.hass.async_add_executor_job(existed)
            data = await self._schedule_store.async_load()
            if data is None and not had_marker:
                self._schedule_ready = True
            elif isinstance(data, dict) and isinstance(data.get("day"), str):
                day = date.fromisoformat(data["day"])
                if day.isoformat() == data["day"]:
                    self._scheduled_day, self._schedule_ready = day, True
        except Exception:  # noqa: BLE001 - manual look-ahead remains available
            _LOGGER.warning("Could not read the evening look-ahead schedule marker", exc_info=True)
        if not self._schedule_ready:
            _LOGGER.warning("Evening look-ahead scheduling is unavailable until its schedule marker can be read")

    def _due(self, now: datetime) -> date | None:
        if (self._stopped or not self._schedule_ready or not self.options.get(CONF_FORESIGHT, True)
                or (self._scheduled_task is not None and not self._scheduled_task.done())):
            return None
        local = dt_util.as_local(now)
        at = str(self.options.get(CONF_FORESIGHT_TIME) or DEFAULT_FORESIGHT_TIME)[:5]
        if local.strftime("%H:%M") != at or (self._scheduled_day is not None and self._scheduled_day >= local.date()):
            return None
        return local.date()

    @callback
    def _tick(self, now: datetime) -> None:
        day = self._due(now)
        rt = self._rt()
        if day is None or rt is None or rt.speech.guest_mode:
            return
        self._scheduled_task = self.hass.async_create_background_task(
            self._async_quietly(day, rt, self.options, privacy_stamp(rt)), "sentient_foresight", eager_start=False)

    async def _async_quietly(self, day: date, rt: Any, options: dict[str, Any], stamp: tuple[int, int]) -> None:
        def current():
            return (not self._stopped and self._rt() is rt and self.options is options
                    and rt.options is options and self.options.get(CONF_FORESIGHT, True)
                    and not rt.speech.guest_mode and privacy_stamp(rt) == stamp
                    and dt_util.now().date() == day)

        try:
            at = str(options.get(CONF_FORESIGHT_TIME) or DEFAULT_FORESIGHT_TIME)[:5]
            if not current() or dt_util.now().strftime("%H:%M") != at:
                return
            # A clock correction/repeated hour or restart must not repeat the
            # scheduled paid request. Persist before any provider dispatch.
            self._scheduled_day = day
            try:
                await self._schedule_store.async_save({"day": day.isoformat()})
            except Exception:  # noqa: BLE001 - an uncertain write must not dispatch
                self._schedule_ready = False
                _LOGGER.warning("Could not save the evening look-ahead schedule marker", exc_info=True)
                return
            if current() and dt_util.now().strftime("%H:%M") == at:
                await self.async_look_ahead(scheduled_current=current)
        except Exception as err:  # noqa: BLE001 - a missed evening is no loss
            _LOGGER.debug("Foresight skipped: %s", err)

    async def gather(self) -> dict[str, Any]:
        """Tomorrow, as plain facts."""
        rt = self._rt()
        now = dt_util.now()
        from .calendar_window import event_start, local_midnight, window_events

        start, end = local_midnight(now, 1), local_midnight(now, 2)
        out: dict[str, Any] = {"tomorrow": start.strftime("%A %d %B")}

        events = []
        for cal in self.options.get(CONF_BRIEFING_CALENDARS) or []:
            try:
                resp = await self.hass.services.async_call(
                    "calendar", "get_events",
                    {"entity_id": cal, "start_date_time": start.isoformat(), "end_date_time": end.isoformat()},
                    blocking=True, return_response=True,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Foresight couldn't read %s: %s", cal, err)
                continue
            events.extend(window_events((resp or {}).get(cal, {}).get("events", []), start, end))
        if events:
            events.sort(key=lambda e: dt_util.as_utc(event_start(e["start"])))
            out["calendar"] = []
            for e in events:
                begins = event_start(e["start"])
                when = "all day" if len(str(e["start"])) == 10 else (
                    "ongoing" if begins < start else f"{begins:%H:%M}")
                out["calendar"].append(f"{when} {e.get('summary', '')}".strip())
        weather_id = self.options.get(CONF_BRIEFING_WEATHER) or next(
            (s.entity_id for s in self.hass.states.async_all("weather")), None
        )
        if weather_id:
            try:
                resp = await self.hass.services.async_call(
                    "weather", "get_forecasts", {"entity_id": weather_id, "type": "daily"},
                    blocking=True, return_response=True,
                )
                for f in (resp or {}).get(weather_id, {}).get("forecast", []):
                    when = dt_util.parse_datetime(str(f.get("datetime") or ""))
                    if when and dt_util.as_local(when).date() == start.date():
                        out["weather"] = {
                            k: f.get(k) for k in ("condition", "temperature", "templow", "precipitation_probability",
                                                  "precipitation", "wind_speed") if f.get(k) is not None
                        }
                        state = self.hass.states.get(weather_id)
                        unit = state.attributes.get("temperature_unit") if state is not None else None
                        if unit in ("°C", "°F"):
                            out["weather"]["temperature_unit"] = unit
                        break
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Foresight couldn't read the forecast: %s", err)
        if rt is not None:
            alarms = [a for a in rt.alarms.listing() if a.get("next") and a["on"] and not a.get("silent")
                      and start <= dt_util.as_local(dt_util.parse_datetime(a["next"])) < end + timedelta(hours=-4)]
            if alarms:
                out["alarms_tomorrow"] = [f"{a['time']} {a['name']}" for a in alarms]
            tonight = [a for a in rt.alarms.listing() if a.get("next") and a["on"] and not a.get("silent")
                       and now <= dt_util.as_local(dt_util.parse_datetime(a["next"])) < start]
            if tonight:
                out["already_said_tonight_by_alarms"] = [f"{a['time']} {a['name']}" for a in tonight]
            if animals := rt.animals.readings():
                out["animals_living_outside_now"] = animals
            reminders = [w.what for w in rt.watches.watches if w.kind == "reminder" and start <= dt_util.as_local(w.until_dt) < end]
            if reminders:
                out["reminders_tomorrow"] = reminders
            if getattr(rt, "parcels", None) is not None and (outside := rt.parcels.outside()):
                out["outside_information_now"] = outside
        return out

    @staticmethod
    def _said_today(rt: Any) -> list[str]:
        """19 Nov: a reminder said the bin was due at 19:00, and the look at tomorrow said it again at 19:30."""
        speech = getattr(rt, "speech", None)
        return [t[:200] for t in speech.said_within(8)][:8] if hasattr(speech, "said_within") else []

    async def async_look_ahead(self, speak: bool = True, *,
                               scheduled_current: Callable[[], bool] | None = None) -> dict[str, Any]:
        rt = self._rt()
        if speak and rt.speech.guest_mode:
            return {"skipped": "guest mode"}
        if scheduled_current is not None and not scheduled_current():
            return {"skipped": "schedule changed"}
        self._trial_epoch += 1
        epoch, options, stamp, day = self._trial_epoch, self.options, privacy_stamp(rt), dt_util.now().date()

        def trial_current():
            # This comparison is of the exact captured reference, not a live
            # forecast or action. A newer capture, day, privacy or settings
            # change invalidates it even while the local runner was busy.
            return (not self._stopped and self._rt() is rt and self.options is options
                    and self._trial_epoch == epoch and dt_util.now().date() == day
                    and not rt.speech.guest_mode and privacy_stamp(rt) == stamp)

        facts = await self.gather()
        if scheduled_current is not None and not scheduled_current():
            return {"skipped": "schedule changed"}
        result: dict[str, Any] = {"time": dt_util.utcnow().isoformat(), "facts": facts, "said": None}
        if len(facts) <= 1:
            self.last = result
            return result
        if speak and rt.speech.guest_mode:
            return {"skipped": "guest mode"}
        out = None if speak and rt.speech.quiet_now() else await self._ask_ai(rt, facts, trial_current=trial_current)
        if scheduled_current is not None and not scheduled_current():
            return {"skipped": "schedule changed"}
        if speak and rt.speech.guest_mode:
            return {"skipped": "guest mode"}
        if out is None:
            plain = plain_heads_up(facts)
            out = {"speak": bool(plain), "message": plain}
        message = " ".join(str(out.get("message") or "").split()) if isinstance(out, dict) else ""
        if isinstance(out, dict) and out.get("speak") in (True, "true", "yes") and message:
            result["said"] = message
            rt.timeline.add("mind", message, "a look at tomorrow")
            if speak:
                said = await rt.speech.async_say(message, "normal", None, source="thought:tomorrow")
                if not said.spoken and said.reason not in ("duplicate",):
                    rt.followyou.keep(message, source="thought", hours=3)
        self.last = result
        return result

    async def _ask_ai(self, rt: Any, facts: dict[str, Any], *,
                      trial_current: Callable[[], bool] | None = None) -> dict[str, Any] | None:
        rules = (self.options.get(CONF_HOUSE_RULES) or "").strip()
        # The animal example was previously included for every home. It can
        # prime a forecast model to invent a household's rabbits and hutch.
        # Only the selected, currently readable animal sensors in these facts
        # establish the scope of animal-related weather preparation.
        animal_guidance = (
            "For the animal locations explicitly listed in animals_living_outside_now only, freezing or very hot "
            "weather may warrant checking their water and bedding or shade. Do not invent an animal, species, "
            "number, or imply you have seen animals there. "
            if facts.get("animals_living_outside_now") else
            "There is no grounded animal-weather information in the facts: do not offer animal-related weather "
            "preparation, even hypothetically, or infer household pets from earlier remarks, examples or rules. "
        )
        said_today = self._said_today(rt)
        language = write_in(self.hass, self.options, spoken=True)
        personality = personality_line(self.options)
        data: dict[str, Any] = {
            "task_name": "Sentient: tomorrow",
            "instructions": (
                "It's the evening. From these facts about tomorrow, decide whether the household needs a heads-up "
                "tonight — something to do or prepare (an early appointment, frost so the car will need "
                "defrosting, heavy rain so bring the washing in, a strong wind for the bins, very hot or cold). "
                + animal_guidance
                + "Ordinary weather and ordinary days need nothing: then speak is false. Don't repeat anything an "
                "alarm will already say tonight, or anything already said today (below), even in other words. "
                f"If speaking, at most two short, natural sentences in {language}, "
                "no greetings, no names. " + personality
                + (f"\nAlready said out loud today: {said_today}" if said_today else "")
                + (f"\nHouse rules:\n{rules}" if rules else "") + f"\nFacts: {facts}"
            ),
            "structure": {
                "speak": {"description": "True only if there's something worth saying", "required": True,
                          "selector": {"boolean": {}}},
                "message": {"description": "What to say, or empty", "required": False, "selector": {"text": {}}},
            },
        }
        if ai := self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai
        try:
            if not rt.watches.spend("tomorrow"):
                raise AIUnavailable("today's AI limit is used up")
            from .background_trial import evidence_check

            with evidence_check("tomorrow", None, current=trial_current,
                                local_shape=lambda _prompt, _result: local_foresight_shape(
                                    facts, said_today, rules, language, personality)):
                response = await async_generate(self.hass, data)
            return (response or {}).get("data") or {}
        except AIUnavailable as err:
            _LOGGER.debug("Look at tomorrow in plain rules: %s", err)
            return None
