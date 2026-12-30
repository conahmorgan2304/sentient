"""A made-up house with two and a half days of recorded history, and questions whose answers are known.

Used by the scored question test. It goes through Home Assistant's own Recorder, so nothing here is a mocked result.
Asked on Friday at 20:00 (test-house time); "yesterday" is Thursday.
"""
from __future__ import annotations

from datetime import datetime
import re

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

BACK, FRONT, WINDOW = "binary_sensor.back_door", "binary_sensor.front_door", "binary_sensor.kitchen_window"
HALL, KITCHEN, KETTLE, PURIFIER = "light.hallway_light", "light.kitchen_light", "switch.kettle", "switch.air_purifier"
HEATING = "climate.heating"
BED_TEMP, KIT_TEMP, LIV_TEMP = "sensor.bedroom_temperature", "sensor.kitchen_temperature", "sensor.living_room_temperature"
NAMES = {BACK: "Back Door", FRONT: "Front Door", WINDOW: "Kitchen Window", HALL: "Hallway Light", KITCHEN: "Kitchen Light",
         KETTLE: "Kettle", PURIFIER: "Air Purifier", HEATING: "Heating", BED_TEMP: "Bedroom temperature",
         KIT_TEMP: "Kitchen temperature", LIV_TEMP: "Living room temperature"}
ROOMS = {"Bedroom": BED_TEMP, "Kitchen": KIT_TEMP, "Living room": LIV_TEMP}

# (day, time, entity, state). Day 16 is the start, 17 yesterday, 18 today.
EVENTS = [
    *((16, "12:01", e, "off") for e in (BACK, FRONT, WINDOW, HALL, KITCHEN, KETTLE, PURIFIER)),
    (16, "12:01", HEATING, "idle"), (16, "12:01", BED_TEMP, 18), (16, "12:01", KIT_TEMP, 18), (16, "12:01", LIV_TEMP, 18),
    (17, "06:30", HEATING, "heating"), (17, "07:10", KETTLE, "on"), (17, "07:14", KETTLE, "off"),
    (17, "07:40", BACK, "on"), (17, "07:42", BACK, "off"), (17, "08:00", HEATING, "idle"),
    (17, "08:05", FRONT, "on"), (17, "08:06", FRONT, "off"), (17, "09:00", PURIFIER, "on"),
    (17, "13:00", PURIFIER, "off"), (17, "14:00", KIT_TEMP, 19), (17, "21:30", KIT_TEMP, 18.5), (17, "15:00", BED_TEMP, 19), (17, "17:00", HEATING, "heating"),
    (17, "17:30", FRONT, "on"), (17, "17:31", FRONT, "off"), (17, "18:00", HALL, "on"),
    (17, "19:00", HEATING, "idle"), (17, "21:00", BACK, "on"), (17, "21:05", BACK, "off"),
    (17, "22:30", HALL, "off"), (17, "23:00", BED_TEMP, 17.5), (17, "23:55", BED_TEMP, 17),
    (18, "03:00", BED_TEMP, 15.5), (18, "06:00", BED_TEMP, 16), (18, "06:15", HEATING, "heating"),
    (18, "07:05", KETTLE, "on"), (18, "07:09", KETTLE, "off"), (18, "07:50", BACK, "on"), (18, "07:52", BACK, "off"),
    (18, "08:10", FRONT, "on"), (18, "08:11", FRONT, "off"), (18, "08:45", HEATING, "idle"), (18, "09:00", BED_TEMP, 18),
    (18, "10:30", KETTLE, "on"), (18, "10:34", KETTLE, "off"), (18, "11:00", WINDOW, "on"),
    (18, "12:10", BACK, "on"), (18, "12:15", BACK, "off"), (18, "14:00", PURIFIER, "on"),
    (18, "15:20", KETTLE, "on"), (18, "15:24", KETTLE, "off"), (18, "16:00", PURIFIER, "off"),
    (18, "16:30", HALL, "on"), (18, "16:40", BACK, "on"), (18, "16:45", BACK, "off"),
    (18, "17:15", HEATING, "heating"), (18, "18:00", KITCHEN, "on"), (18, "19:10", HALL, "off"),
    (18, "19:55", BED_TEMP, 19.5), (18, "19:55", KIT_TEMP, 21), (18, "19:55", LIV_TEMP, 20.2),
]


def at(day: int, clock: str) -> datetime:
    hour, minute = map(int, clock.split(":"))
    return dt_util.as_utc(datetime(2026, 12, day, hour, minute, tzinfo=dt_util.get_default_time_zone()))


def put(hass, entity: str, value, **extra) -> None:
    attrs = {"friendly_name": NAMES[entity], **extra}
    if entity in (BACK, FRONT, WINDOW):
        attrs["device_class"] = "window" if entity == WINDOW else "door"
    if entity == HEATING:
        attrs.update(hvac_action=value, current_temperature=18, temperature=20)
        value = "heat"
    if entity in ROOMS.values():
        attrs.update(device_class="temperature", unit_of_measurement="°C")
    hass.states.async_set(entity, str(value), attrs)


async def live_through(hass, freezer, events=EVENTS, until=(18, "20:00")) -> None:
    """Put the house together, then let the days happen."""
    areas, entities = area_registry.async_get(hass), entity_registry.async_get(hass)
    for room, sensor in ROOMS.items():
        area = areas.async_get_or_create(room)
        domain, object_id = sensor.split(".")
        entry = entities.async_get_or_create(domain, "test", object_id, suggested_object_id=object_id, original_name=NAMES[sensor])
        entities.async_update_entity(entry.entity_id, area_id=area.id)
    for day, clock, entity, value in events:
        freezer.move_to(at(day, clock))
        put(hass, entity, value)
        async_expose_entity(hass, "conversation", entity, True)
    freezer.move_to(at(*until))
    await async_wait_recording_done(hass)
    # The scored questions include current back-door state. An unchanged
    # report (not an opening/closing) makes that known-current fixture
    # truthful under the conservative contact freshness rule. Dedicated
    # contact tests separately cover old, unverified event-driven reports.
    for sensor in (*ROOMS.values(), BACK):  # reporting right up to now
        state = hass.states.get(sensor)
        hass.states.async_set(sensor, state.state, state.attributes, force_update=sensor != BACK)
        if sensor == BACK:
            refreshed = hass.states.get(sensor)
            assert refreshed.last_changed == state.last_changed  # not a fabricated transition
            assert refreshed.last_reported == dt_util.utcnow()
    await async_wait_recording_done(hass)


# question -> every pattern the answer must contain
KNOWN = {
    "How many times did the back door open today?": [r"three|\b3\b"],
    "How many times has the back door opened today?": [r"three|\b3\b"],
    "How many times did the back door open last night?": [r"\bonce\b|\bone\b|\b1\b"],
    "How many times did the back door open this week?": [r"five|\b5\b"],
    "How many times did the back door open between 9 and 5?": [r"twice|\b2\b"],
    "How many times did the back door open this morning?": [r"\bonce\b|\bone\b|\b1\b"],
    "How many times did the back door open this afternoon?": [r"twice|\b2\b"],
    "How many times did the back door open in the last 5 hours?": [r"\bonce\b|\bone\b|\b1\b"],
    "How many times has the back door been opened since 3pm?": [r"\bonce\b|\bone\b|\b1\b"],
    "How many times did the front door open yesterday?": [r"twice|\b2\b"],
    "How many times has the front door been opened today?": [r"\bonce\b|\bone\b|\b1\b"],
    "How many times has the kettle been on today?": [r"three|\b3\b"],
    "How many times has the heating come on today?": [r"twice|\b2\b"],
    "When did the back door last open?": [r"16:40"],
    "When was the back door last opened?": [r"16:40"],
    "When did the back door close?": [r"16:45"],
    "When did the front door last open?": [r"08:10"],
    "When did the kitchen window open?": [r"11:00"],
    "When did the heating come on?": [r"17:15"],
    "When did the heating go off this morning?": [r"08:45"],
    "What time did the hallway light go off?": [r"19:10"],
    "When did the kettle last come on?": [r"15:20"],
    "When was the kettle last used?": [r"15:20"],
    "Has the front door been opened today?": [r"\byes\b", r"08:10|\bonce\b"],
    "Did the back door open yesterday?": [r"\byes\b", r"twice|\b2\b"],
    "Did the front door open this afternoon?": [r"\bno\b"],
    "How long has the kitchen window been open?": [r"nine hours|9 hours"],
    "How long was the heating on today?": [r"5 hours", r"15 minutes"],
    "How long was the heating on yesterday?": [r"3 hours", r"30 minutes"],
    "How long was the air purifier on today?": [r"2 hours"],
    "How long was the air purifier on yesterday?": [r"4 hours"],
    "How long was the hallway light on yesterday?": [r"4 hours", r"30 minutes"],
    "How long was the back door open today?": [r"12 minutes"],
    "Was the back door opened more than yesterday?": [r"\byes\b", r"three|\b3\b", r"twice|\b2\b"],
    "Was the heating on longer today than yesterday?": [r"\byes\b", r"5 hours", r"3 hours"],
    "Compare back door openings today and yesterday": [r"three|\b3\b", r"twice|\b2\b"],
    "Is the bedroom warmer than the kitchen?": [r"\bno\b", r"19\.5", r"21"],
    "Which room is the coldest?": [r"bedroom", r"19\.5"],
    "Which room is warmest right now?": [r"kitchen", r"21"],
    "What was the temperature in the bedroom at midnight?": [r"\b17\b"],
    "How cold did the bedroom get last night?": [r"15\.5"],
    "How warm did the bedroom get yesterday?": [r"\b19\b"],
    "What was the lowest temperature in the bedroom today?": [r"15\.5"],
    "Which lights are on?": [r"kitchen light"],
    "Did I leave any lights on?": [r"\byes\b", r"kitchen light"],
    "How many lights are on?": [r"\bone\b|\b1\b"],
    "Are any windows open?": [r"\byes\b", r"kitchen window"],
    "Which doors are open?": [r"\bno(?:ne)?\b"],
    "Is the back door still open?": [r"\bno\b"],
    "What's the temperature in the kitchen?": [r"\b21\b"],
}
# The same kinds of question put differently. Written after the first version, which got 26 of these 40 right.
REWORDED = {
    "How often did the back door open today?": [r"three"],
    "How many times was the front door opened yesterday?": [r"twice"],
    "How many times did we use the kettle today?": [r"three"],
    "How many times was the kettle switched on yesterday?": [r"once"],
    "When did the front door last get opened?": [r"08:10"],
    "What time did the back door last open?": [r"16:40"],
    "When was the last time the back door was opened?": [r"16:40"],
    "When did the heating last turn off?": [r"08:45"],
    "What time did the heating come on this morning?": [r"06:15"],
    "What time did the heating go off yesterday?": [r"19:00"],
    "Did the heating come on this morning?": [r"yes"],
    "Did anyone open the front door this afternoon?": [r"\bno\b"],
    "Has the back door been open today?": [r"yes"],
    "How long has the heating been on?": [r"2 hours"],
    "How long has the heating been on today?": [r"5 hours"],
    "How long did the heating run for yesterday?": [r"3 hours"],
    "How many hours was the heating on yesterday?": [r"3 hours"],
    "How long has the hallway light been off?": [r"50 minutes"],
    "How long was the kitchen window open for today?": [r"9 hours"],
    "Has the heating been on more than yesterday?": [r"yes", r"5 hours"],
    "Did the back door open more times today than yesterday?": [r"yes"],
    "Which is warmer, the bedroom or the kitchen?": [r"kitchen is warmer"],
    "Is the kitchen colder than the living room?": [r"\bno\b"],
    "What's the warmest room in the house?": [r"kitchen"],
    "Which room's the coldest at the moment?": [r"bedroom"],
    "How cold did it get in the bedroom last night?": [r"15\.5"],
    "What was the coldest it got in the bedroom today?": [r"15\.5"],
    "How warm was the bedroom at 3pm yesterday?": [r"\b19\b"],
    "What temperature was the bedroom at 6am?": [r"\b16\b"],
    "What lights are on right now?": [r"kitchen light"],
    "Have I left any windows open?": [r"kitchen window"],
    "Is there any window open?": [r"kitchen window"],
    "Are all the doors shut?": [r"yes"],
    "Are all the lights off?": [r"\bno\b"],
    "How many windows are open?": [r"\bone\b"],
    "Was the front door opened on Thursday?": [r"yes"],
    "How many times did the back door open over the last two days?": [r"five|four|\b[45]\b"],
    "What time was the front door opened this morning?": [r"08:10"],
}
# Not something the records alone can answer: the AI has to be asked, never a canned refusal
PASS_ON = [
    "Who opened the back door?", "Why did the heating go off?", "How many times did the shed door open today?",
    "How many times did the back door open in March?", "When did Sam leave?", "Why is the kitchen cold?",
    "When did the back door open and who was there?", "What used the most electricity today?",
    "How many times did the back door open while I was out?", "How long was the shed heater on today?",
]
# (first question, follow-up, patterns the second answer must contain)
FOLLOW_UPS = [
    ("How many times did the back door open today?", "And yesterday?", [r"twice|\b2\b"]),
    ("How many times did the back door open today?", "What about yesterday?", [r"twice|\b2\b"]),
    ("How many times did the back door open today?", "And the front door?", [r"\bonce\b|\b1\b", r"front door"]),
    ("How many times did the back door open today?", "What about the front door?", [r"\bonce\b|\b1\b", r"front door"]),
    ("How many times did the back door open today?", "How about this morning?", [r"\bonce\b|\b1\b"]),
    ("How many times did the back door open today?", "When was the last time?", [r"16:40"]),
    ("How many times did the back door open today?", "Is that more than yesterday?", [r"\byes\b", r"twice|\b2\b"]),
    ("How long was the heating on today?", "And yesterday?", [r"3 hours", r"30 minutes"]),
    ("How long was the heating on yesterday?", "And today?", [r"5 hours", r"15 minutes"]),
    ("How long was the heating on today?", "What about the air purifier?", [r"2 hours", r"purifier"]),
    ("How long was the heating on today?", "Is that longer than yesterday?", [r"\byes\b", r"3 hours"]),
    ("When did the back door last open?", "And the front door?", [r"08:10"]),
    ("When did the back door last open?", "When did it close?", [r"16:45"]),
    ("When did the heating come on?", "And when did it go off this morning?", [r"08:45"]),
    ("How cold did the bedroom get last night?", "And today?", [r"15\.5"]),
    ("How warm did the bedroom get yesterday?", "And the kitchen?", [r"\b19\b", r"kitchen"]),
    ("Has the front door been opened today?", "What about the back door?", [r"\byes\b", r"three|\b3\b|16:40"]),
    ("How many times has the kettle been on today?", "And yesterday?", [r"\bonce\b|\b1\b"]),
    ("How many times did the front door open yesterday?", "And today?", [r"\bonce\b|\b1\b"]),
    ("When was the kettle last used?", "How many times has it been on today?", [r"three|\b3\b"]),
]


REFUSED = re.compile(r"i can only|please sign in|choose one|private|couldn't|which device|finish the current", re.I)


def right(said: str, patterns: list[str]) -> bool:
    return not REFUSED.search(said) and all(re.search(p, said, re.I) for p in patterns)
