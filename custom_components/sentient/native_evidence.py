"""Typed Home Assistant sentence templates for local, read-only evidence."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache
import re

from homeassistant.helpers import entity_registry
from homeassistant.util import dt as dt_util

from . import room_heating_history as heating, scoped_history
from .door_history import CONTACT_CLASSES, LOOKBACK
from .investigation import _permission
from .presence import area_of
from .temperature import CELSIUS, FAHRENHEIT, display_unit, from_celsius, to_celsius
from .voice_locale import clean

FOLLOW_TIME = timedelta(minutes=2)
_SENTENCES = {
    "en": {
        "count": ["how many times did [the] {name} {change} {period}", "count {change} reports for [the] {name} {period}",
                  "how many times did [the] {name} {change} on {date}", "how many times did [the] {name} {change} from {start} to {end}"],
        "compare": ["compare {change} reports for [the] {name} today and yesterday"],
        "rooms": ["compare the temperature in [the] {name} and [the] {other}"],
        "follow": ["and {period}"],
    },
    "fr": {
        "count": ["combien de fois {name} (a|s'est) {change} {period}", "combien de fois {name} (a|s'est) {change} le {date}",
                  "combien de fois {name} a {change} du {start} au {end}"],
        "compare": ["compare les {change} de {name} aujourd'hui et hier"],
        "rooms": ["compare la température (de|du) {name} et (de|du) {other}"],
        "follow": ["et {period}"],
    },
}
_PERIODS = {"en": {"today": "today", "yesterday": "yesterday", "in the last hour": "last_hour"},
            "fr": {"aujourd'hui": "today", "hier": "yesterday", "dans la dernière heure": "last_hour"}}
_CHANGES = {"en": {"open": "opened", "close": "closed", "opening": "opened", "closing": "closed",
                   "opening and closing": "both", "open and close": "both"},
            "fr": {"ouvert": "opened", "ouverte": "opened", "fermé": "closed", "fermée": "closed", "ouvertures": "opened", "fermetures": "closed",
                   "ouvertures et fermetures": "both"}}
_MULTIPLE = {"en": re.compile(r"\b(?:and|or|then|not|never)\b"), "fr": re.compile(r"\b(?:et|ou|puis|sauf|pas|jamais)\b")}
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_MONTHS = {
    "en": "january february march april may june july august september october november december".split(),
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split(),
}
_SPOKEN_DATE = re.compile(r"(?:(?P<day>[0-9]{1,2}) (?P<month>[^ ]+)|(?P<month_first>[^ ]+) (?P<day_last>[0-9]{1,2}))"
                          r"(?: (?P<year>[0-9]{4}))?")

_PHRASES = {
    "en": {"private": "That investigation is private for this request.", "access": "Choose one authorised contact for counts or two exact rooms to compare.",
           "date": "Choose a date or date range within the last seven days.", "follow": "Name the contact again so I can check the right one.",
           "pending": "Finish the current request first, then ask again.", "fresh": "I need two fresh, authorised room temperature reports to compare."},
    "fr": {"private": "Cette recherche reste privée pour cette demande.", "access": "Choisissez un capteur autorisé pour les totaux ou deux pièces précises à comparer.",
           "date": "Choisissez une date ou une période dans les sept derniers jours.", "follow": "Nommez à nouveau le capteur pour que je vérifie le bon.",
           "pending": "Terminez la demande actuelle, puis posez de nouveau votre question.", "fresh": "Il me faut deux relevés récents et autorisés pour comparer les températures."},
}


@dataclass(frozen=True, slots=True)
class Request:
    kind: str
    language: str
    subject: str = ""
    change: str = ""
    period: str = ""
    other: str = ""
    first_day: str = ""
    last_day: str = ""


@lru_cache(maxsize=2)
def _patterns(language):
    from hassil import Intents

    return Intents.from_dict({
        "language": language,
        "intents": {kind: {"data": [{"sentences": sentences}]} for kind, sentences in _SENTENCES[language].items()},
        "lists": {**{key: {"wildcard": True} for key in ("name", "other", "date", "start", "end")},
                  "period": {"values": [{"in": text, "out": value} for text, value in _PERIODS[language].items()]},
                  "change": {"values": [{"in": text, "out": value} for text, value in _CHANGES[language].items()]}},
    })


def requested(text, language):
    from hassil import recognize_all

    code = str(language or "").lower().split("-")[0]
    if code not in _SENTENCES or not 0 < len(text) <= 180 or any(char in text for char in ("\n", ";", "!")):
        return None
    matches = set()
    for result in recognize_all(text.replace("’", "'"), _patterns(code)):
        slots = result.entities
        def value(key):
            return str(slots[key].value).strip() if key in slots else ""

        subject, other = (clean(value(key)).removeprefix("the ") for key in ("name", "other"))
        if any(len(name) > 64 or _MULTIPLE[code].search(name) for name in (subject, other)):
            continue
        first, last = value("date") or value("start"), value("date") or value("end")
        if any(day and not (_DATE.fullmatch(day) or _SPOKEN_DATE.fullmatch(clean(day))) for day in (first, last)):
            continue
        matches.add(Request(result.intent.name, code, subject, value("change"), value("period"), other, first, last))
    return next(iter(matches)) if len(matches) == 1 else None


@dataclass(frozen=True, slots=True)
class Followup:
    query: Request
    stamp: tuple[int, int]
    issued: datetime
    target: tuple[str, str | None]


def _local_day(value, language, today):
    if _DATE.fullmatch(value):
        return date.fromisoformat(value)
    if not (match := _SPOKEN_DATE.fullmatch(clean(value))):
        raise ValueError("Unrecognised date")
    month = _MONTHS[language].index(match["month"] or match["month_first"]) + 1
    day = int(match["day"] or match["day_last"])
    if match["year"]:
        return date(int(match["year"]), month, day)
    year = today.year - int((month, day) > (today.month, today.day))
    return date(year, month, day)


def _bounds(query, now):
    if query.period:
        return scoped_history.window_bounds(query.period, now)
    local = dt_util.as_local(now)
    zone, today = local.tzinfo, local.date()
    try:
        first = _local_day(query.first_day, query.language, today)
        last = _local_day(query.last_day, query.language, today)
    except ValueError:
        return None
    if not today - LOOKBACK <= first <= last <= today:
        return None
    start = dt_util.as_utc(datetime.combine(first, time.min, zone))
    end = min(now, dt_util.as_utc(datetime.combine(last + timedelta(days=1), time.min, zone)))
    return (start, end) if start < end and now - start <= LOOKBACK else None


def _counts(receipt, change):
    recorder = receipt["sources"]["recorder"]
    counts = recorder["counts"]
    values = (counts["opened"], counts["closed"]) if change == "both" else (counts[change],)
    coverage = recorder["coverage"]
    gap = (bool(set(coverage["limitations"]) - {"display_limit"})
           or not (recorder["available"] or coverage["quiet_in_records"]))
    return (None if gap and not any(values) else values), gap


_COUNT_LABELS = {
    "en": {"opened": ("opening", "openings"), "closed": ("closing", "closings")},
    "fr": {"opened": ("ouverture", "ouvertures"), "closed": ("fermeture", "fermetures")},
}


def _reported(values, lang, change):
    verb, conjunction = ("Recorder verified", " and ") if lang == "en" else ("Recorder a vérifié", " et ")
    kinds = ("opened", "closed") if change == "both" else (change,)
    counts = [f"{'une' if lang == 'fr' and value == 1 else value} {_COUNT_LABELS[lang][kind][value != 1]}"
              for kind, value in zip(kinds, values)]
    return f"{verb} {conjunction.join(counts)}"


def _times(bounds):
    return [dt_util.as_local(at).strftime("%Y-%m-%d %H:%M %Z") for at in bounds]


def _subject(value, language):
    value = clean(value)
    return re.sub(r"^(?:le |la |les |l')", "", value) if language == "fr" else value.removeprefix("the ")


async def async_answer(hass, rt, incoming, query, expected_target=None):
    phrase = _PHRASES[query.language]
    permit = _permission(hass, rt, incoming, feature="native_household_questions")
    readable, error = await permit()
    if error:
        return phrase["private"], None
    if query.kind == "rooms":
        return _compare_rooms(hass, rt, query, readable), None
    now = dt_util.utcnow()
    if query.kind == "compare":
        local = dt_util.as_local(now)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        windows = ((dt_util.as_utc(midnight), now), (dt_util.as_utc(midnight - timedelta(days=1)),
                                                   dt_util.as_utc(local - timedelta(days=1))))
    elif bounds := _bounds(query, now):
        windows = (bounds,)
    else:
        return phrase["date"], None
    if any(start >= end for start, end in windows):
        return phrase["date"], None
    def label_key(value):
        return _subject(value, query.language)
    contact_options = {"classes": CONTACT_CLASSES | {"window"}, "label_key": label_key}

    def target_binding():
        target = scoped_history.contact_target(hass, label_key(query.subject), **contact_options)
        if target is None or heating._private_area(rt, area_of(hass, target.entity_id)):
            return None
        registry = entity_registry.async_get(hass).async_get(target.entity_id)
        return target.entity_id, registry.id if registry else None

    binding = target_binding()
    if expected_target is not None and binding != expected_target:
        return phrase["follow"], None
    if binding is None or not readable(binding[0]):
        return phrase["access"], None
    receipts = await asyncio.gather(*(scoped_history.collect(
        hass, rt, incoming.context, incoming.device_id, "door", query.subject, query.period or "today",
        satellite_id=incoming.satellite_id, bounds=bounds, contact_options=contact_options
    ) for bounds in windows))
    readable, error = await permit()
    if error:
        return phrase["private"], None
    if any("error" in result for result in receipts) or target_binding() != binding or not readable(binding[0]):
        return phrase["access"], None
    messages = []
    totals = []
    has_gap = False
    for bounds, receipt in zip(windows, receipts):
        values, gap = _counts(receipt, query.change)
        has_gap |= gap
        totals.append(values)
        start, end = _times(bounds)
        if values is None:
            reported = ("Recorder couldn't verify a count" if query.language == "en" else
                        "Recorder n’a pas pu vérifier le total")
        else:
            reported = _reported(values, query.language, query.change)
        messages.append(f"{reported} from {start} to {end}." if query.language == "en" else f"{reported} du {start} au {end}.")
    if has_gap:
        messages.append("Some history is missing or unverified. Reconnects aren't counted." if query.language == "en"
                        else "Une partie de l’historique manque ou reste non vérifiée. Les reconnexions ne sont pas comptées.")
    if query.kind == "compare" and not has_gap and all(values is not None for values in totals):
        kinds = ("opened", "closed") if query.change == "both" else (query.change,)
        differences = zip(kinds, totals[0], totals[1])
        phrases = []
        for kind, today, yesterday in differences:
            change = today - yesterday
            amount = abs(change)
            singular, plural = _COUNT_LABELS[query.language][kind]
            if query.language == "fr":
                total = f"une {singular}" if amount == 1 else f"{amount} {plural}"
                same = "autant d’ouvertures" if kind == "opened" else "autant de fermetures"
                phrases.append(f"{total} de {'plus' if change > 0 else 'moins'}" if change else same)
            else:
                label = singular if amount == 1 else plural
                phrases.append(f"{amount} {'more' if change > 0 else 'fewer'} {label}"
                               if change else f"the same number of {plural}")
        if query.language == "fr":
            messages.append(f"Aujourd’hui, il y a {' et '.join(phrases)}.")
        else:
            messages.append(f"Today has {' and '.join(phrases)}.")
    return " ".join(messages), binding


def _compare_rooms(hass, rt, query, readable):
    from .numeric import finite_float

    now, unit = dt_util.utcnow(), display_unit(hass, rt.options)
    readings = {}

    def label_key(value):
        return _subject(value, query.language)

    for name in (query.subject, query.other):
        area = heating._named_area(hass, label_key(name), label_key=label_key)
        if area is None or area.id in readings or heating._private_area(rt, area.id):
            break
        source = heating._room_temperature(hass, area, readable)
        if source is None:
            break
        state = hass.states.get(source.entity)
        at = getattr(state, "last_reported", state.last_updated)
        raw, raw_unit = finite_float(state.state), state.attributes.get("unit_of_measurement")
        if (raw is None or raw_unit not in (CELSIUS, FAHRENHEIT) or state.attributes.get("restored")
                or state.attributes.get("assumed_state") or not timedelta(0) <= now - at <= heating.WARMING_STALE
                or any(item[3] == source.entity for item in readings.values())):
            break
        readings[area.id] = (area.name, from_celsius(to_celsius(raw, raw_unit), unit), at, source.entity)
    if len(readings) != 2:
        return _PHRASES[query.language]["fresh"]
    (first, a, at_a, _), (second, b, at_b, _) = readings.values()
    at_a, at_b = (dt_util.as_local(at).strftime("%H:%M %Z") for at in (at_a, at_b))
    if query.language == "fr":
        return (f"Les capteurs indiquent {a:.1f}{unit} dans {first} à {at_a} et {b:.1f}{unit} dans {second} à {at_b}. "
                f"L’écart est de {abs(a - b):.1f}{unit}.")
    return (f"The room sensors reported {a:.1f}{unit} in {first} at {at_a} and {b:.1f}{unit} in {second} at {at_b}. "
            f"The difference is {abs(a - b):.1f}{unit}.")
