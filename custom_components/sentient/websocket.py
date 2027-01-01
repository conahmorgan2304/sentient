"""Websocket commands behind the sidebar page's Settings tab.

The page draws Home Assistant's own form (the same pickers as the options
flow) from the schema sent here, so every setting has one definition: the
schemas in config_flow.py.
"""

from __future__ import annotations

import logging
import re
import functools
import inspect
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.util import dt as dt_util
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import selector
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations

from .games import KINDS
from .const import CONF_UPDATE_CHECKER
from .const import CONF_ALEXA_TTS_ONLY
from .const import CONF_LIVE_VOICE_CHECK, CONF_SPEECH_DELIVERY_HISTORY
from .config_flow import _briefing_schema, _speech_schema, night_temperature_range
from .temperature import CELSIUS, FAHRENHEIT, STORED_IN_CELSIUS, display_unit, settings_in_unit, settings_to_celsius
from .ground_control import CONF_MEMORY_MIN_SCORE, default_memory_min_score
from .followups import CONF_CONTEXTUAL_FOLLOWUPS
from .const import CONF_RECOVERY
from .household_tasks import CONF_BEDTIME, CONF_BEDTIME_LIGHTS, CONF_BEDTIME_CONTACTS
from .incidents import CONF_COVERAGE
from .frigate_health import CONF_FRIGATE_HEALTH
from .frigate_labels import CONF_FRIGATE_LABELS
from .topics import CONF_ROOM_HANDOFF
from .alert_screens import CONF_CLEAR_ALERTS
from .popups import CONF_POPUPS, CONF_POPUP_SECONDS
from .show_answers import CONF_SHOW_ANSWERS
from .sessions import CONF_SESSIONS, CONF_SESSION_SECONDS, CONF_GUARDED, CONF_UNDO, CONF_EVIDENCE, CONF_INCIDENTS
from .security_events import (CONF_EVENT_EVIDENCE, CONF_EVENT_CONTEXT, CONF_EVENT_FEEDBACK, CONF_EVENT_ZONES,
                              CONF_HIDDEN_ZONES, FEEDBACK)
from .clip_analysis import CONF_SHARED_CLIPS
from .health import health_ignore_devices, merge_health_ignores

from .const import (
    CONF_COMFORT_TEMP,
    CONF_CAMSEC,
    CONF_CAMSEC_DESCRIBE,
    CONF_CAMSEC_ENTRIES,
    CONF_ENTRY_INVESTIGATION_CONTACT,
    CONF_ENTRY_INVESTIGATION_CAMERA,
    CONF_CAMSEC_INSIDE,
    CONF_CAMSEC_SENSORS,
    CONF_PERSONALITY,
    CONF_PERSONALITY_NOTES,
    CONF_STYLE_FEEDBACK,
    CONF_SUGGESTIONS,
    CONF_FRESH_PAGES,
    CONF_WHATS_NEW,
    CONF_SIMPLE,
    CONF_EVENT_CLIPS,
    CONF_KNOWN_CARS,
    CONF_RELEVANT_MEMORIES,
    CONF_RULES,
    CONF_RULE_OUTCOMES,
    CONF_TIDY,
    CONF_FACES,
    CONF_FACE_PEOPLE,
    CONF_FACE_TEACH,
    CONF_FACE_CAMERAS,
    CONF_FACE_FORGET_HOURS,
    CONF_CLIP_WATCH,
    CONF_REWIND_VOICE,
    CONF_CLIP_CAMERAS,
    CONF_CLIP_SCOPE,
    CONF_CLIP_WHEN,
    CONF_CLIP_NOTIFY,
    CONF_CLIP_SOURCE,
    CONF_CLIP_WHOSE,
    CONF_CLIP_LOOKS,
    CONF_CLIP_SECOND_LOOK,
    CONF_CLIP_COVER,
    CONF_DOOR_ALERT_DETAILS,
    CONF_CLIP_DAYS,
    CONF_CLIP_KEEP,
    CONF_BUDGET_CLIPS,
    CONF_FACE_TEACH_CAMERAS,
    CONF_BACKUP_AI,
    CONF_SMART_AI,
    CONF_PHONE_BUTTONS,
    CONF_TELEGRAM_QUESTIONS,
    CONF_TELEGRAM_QUESTIONS_SPEAK,
    CONF_TELEGRAM_QUESTIONS_PERSON,
    CONF_TELEGRAM_QUESTIONS_WHEN,
    CONF_TELEGRAM_QUESTIONS_TO,
    CONF_TELEGRAM_QUESTION_KINDS,
    CONF_PHONE_APPS,
    CONF_BINS_CHECK,
    CONF_BINS_SPOT,
    CONF_BINS_CALENDAR,
    CONF_BINS_TIME,
    CONF_BATTERY_FORECAST,
    CONF_HEALTH_IGNORE_DEVICES,
    CONF_AUTO_BACKUP,
    CONF_NEVER_ENTITIES,
    CONF_SELF_CHECK,
    CONF_LEARN_CORRECTIONS,
    CONF_NORMAL_DAY,
    CONF_THOUGHTS,
    CONF_SHARE_LEARNING,
    CONF_SELF_ADJUST,
    CONF_PROPOSALS,
    CONF_PRIVACY_LOG,
    CONF_MANUALS,
    CONF_MANUALS_FOLDER,
    CONF_MANUALS_LOCAL,
    CONF_GOALS,
    CONF_BOOKS,
    CONF_BOOKS_FOLDER,
    CONF_GAMES,
    CONF_VOICE_ID,
    CONF_VOICE_ID_UNKNOWN,
    CONF_READING_TTS,
    CONF_READING_VOICE,
    CONF_READ_AHEAD,
    CONF_RECIPES,
    CONF_RECIPES_FOLDER,
    CONF_RECIPES_LIST,
    CONF_TANDOOR_URL,
    CONF_TANDOOR_TOKEN,
    CONF_BACKUP_KEEP,
    CONF_SELF_TEST,
    CONF_SELF_TEST_HOUSEHOLD,
    CONF_RAIN,
    CONF_RAIN_ENTITIES,
    CONF_HUTCH_CHECK,
    CONF_HUTCH_SPOT,
    CONF_CAT_WATCH,
    CONF_CAT_SENSORS,
    CONF_CAT_LOUD,
    CONF_CONFIRM,
    CONF_STYLE_NOTES,
    MAX_STYLE_NOTES,
    CONF_WARM_BY_WEEKDAYS,
    CONF_WARM_BY_WEEKENDS,
    CONF_HEATING_ENTITIES,
    CONF_ROOM_HEATING_HISTORY,
    CONF_HEATING_LIMIT,
    CONF_HEATING_NIGHT_TEMP,
    CONF_HEATING_REVERT,
    CONF_HEATING_REVERT_DAY,
    CONF_HEATING_REVERT_NIGHT,
    CONF_PARTY_EXCLUDE,
    CONF_PARTY_LIGHTS,
    CONF_PARTY_MINUTES,
    CONF_PARTY_SHOW,
    CONF_PARTY_SOUND,
    CONF_PARTY_SOUND_SWITCH,
    CONF_PARTY_STYLE,
    CONF_PARTY_WHOLE_HOUSE,
    CONF_INSIDE_SENSORS,
    CONF_NIGHT_WATCH,
    CONF_NIGHT_WATCH_ANNOUNCE,
    CONF_NIGHT_WATCH_ENTITIES,
    CONF_NIGHT_WATCH_SPEAKERS,
    CONF_HEATING_SCHEDULE, CONF_HEATING_SCENARIOS, CONF_HEATING_SCENARIO_TARGETS,
    CONF_HEATING_GRAPH,
    CONF_ROOMS_VIEW,
    CONF_OUTDOOR_AREAS,
    CONF_KNOWLEDGE,
    CONF_DAY_CHART,
    CONF_PREHEAT,
    CONF_WEEKLY_REPORT,
    CONF_AI_TASK_ENTITY,
    CONF_SECOND_OPINION,
    CONF_NOTIFY_TARGETS,
    CONF_CHIME,
    CONF_DIGEST_TIME,
    CONF_MORNING_BRIEFING,
    CONF_MORNING_BRIEFING_AREAS,
    CONF_MORNING_BRIEFING_TRACKER,
    CONF_WELCOME,
    CONF_SPEAK_VOLUME,
    CONF_NIGHT_VOLUME,
    CONF_DUCK_MEDIA,
    CONF_ROOM_VOLUME,
    CONF_FULL_VOLUME_SPEAKERS,
    CONF_TTS_ENTITY,
    CONF_REMEMBER_LANGUAGE_PHRASES,
    CONF_ACTION_RECOVERY,
    CONF_SPECIFIC_CLARIFICATION,
    CONF_STREAM_VOICE,
    CONF_QUIET_POWER,
    CONF_VOICE_TIMING_DIAGNOSTICS,
    CONF_RELIABILITY_LOG,
    CONF_VOICE_CASE_REPLAY,
    CONF_HYBRID_AI_ROUTING,
    CONF_HOUSE_SCENARIOS,
    CONF_SPATIAL_OCCUPANCY,
    CONF_SPATIAL_SENSORS,
    CONF_LOCAL_VISUAL_STATES,
    CONF_LOCAL_VISUAL_SOURCES,
    CONF_VISUAL_EVIDENCE_SEARCH,
    CONF_NATIVE_HOUSEHOLD,
    CONF_HYBRID_AI_USE_CANDIDATE,
    CONF_UNIFIED_EVIDENCE,
    CONF_EVIDENCE_INVESTIGATION,
    CONF_AUTOMATIC_LANGUAGE,
    CONF_VOICE_LANGUAGE,
    CONF_SPEAK_HOUSE_LANGUAGE,
    CONF_STRICT_SPEECH_LANGUAGE,
    CONF_MEDIA_SPEAKERS,
    CONF_MEDIA_IMPORTANT_ONLY,
    CONF_SLEEP,
    CONF_SLEEP_MINUTES,
    CONF_SLEEP_IGNORE,
    CONF_BEDTIME_ROUTINES,
    CONF_SLEEP_ACTIONS,
    CONF_WAKE_ACTIONS,
    CONF_FORESIGHT,
    CONF_FORESIGHT_TIME,
    CONF_FOLLOW_YOU,
    CONF_FOLLOW_MINUTES,
    CONF_DRIVE_CAMERA,
    CONF_DRIVE_SPOT,
    CONF_DRIVE_TRIGGERS,
    CONF_CAMERA_WAKE,
    CONF_CAMERA_WAKE_CAMERAS,
    CONF_CAMERA_WAKE_SECONDS,
    CONF_CONVERSATIONS,
    CONF_FOLLOW_UPS,
    CONF_CURIOSITY,
    CONF_REFLECTION,
    CONF_REFLECTION_TIME,
    CONF_CRITICAL,
    CONF_ENERGY,
    CONF_TASK_INBOX,
    CONF_BACKGROUND_INVESTIGATIONS,
    CONF_UTILITY,
    CONF_UTILITY_LEAK,
    CONF_UTILITY_METERS,
    CONF_UTILITY_FLOWS,
    CONF_LEFT_OPEN_MINUTES,
    CONF_LEFT_OPEN_IGNORE,
    CONF_PERIMETER_IGNORE,
    CONF_LEAVING_CHECK,
    CONF_ENERGY_PRICE,
    CONF_ENERGY_CURRENCY,
    CONF_PRICE_ENTITY,
    CONF_SEARCH_HINTS,
    CONF_REMARK_REPEAT_HOURS,
    CONF_WEB_SEARCH,
    CONF_SEARXNG_URL,
    CONF_ALEXA_SKILL,
    CONF_ALEXA_WAIT,
    CONF_ALEXA_LATE,
    CONF_CRITICAL_IGNORE,
    CONF_CRITICAL_EXTRA,
    CONF_WELCOME_MIN_AWAY,
    CONF_WELCOME_PEOPLE,
    CONF_WELCOME_UNTIL,
    CONF_NOTIFY_WHEN,
    CONF_ALL_OCCUPIED,
    CONF_ANNOUNCE_VISITORS,
    CONF_BANNED_WORDS,
    CONF_BATTERY_THRESHOLD,
    CONF_BRIEFING_CALENDARS,
    CONF_BRIEFING_SECTIONS,
    CONF_BRIEFING_SYSTEM,
    CONF_OUTSIDE_INFO,
    CONF_PARCEL_TRACKERS,
    CONF_BRIEFING_TIME,
    CONF_BRIEFING_TODO,
    CONF_BRIEFING_WEATHER,
    CONF_BRIEFINGS,
    CONF_CAMERA_COOLDOWN,
    CONF_CHAT_AGENT,
    CONF_VOICE_AGENT,
    CONF_BACKUP_AGENT,
    CONF_ANIMAL_SENSORS,
    CONF_AWAY_LIGHTS_ON,
    CONF_AWAY_PEOPLE,
    CONF_HOLIDAY,
    CONF_HOLIDAY_END_ON_RETURN,
    CONF_HOLIDAY_FROST,
    CONF_HOLIDAY_THERMOSTATS,
    CONF_AWAY_LIGHTS,
    CONF_AWAY_AFTER,
    CONF_SCREEN,
    CONF_SCREEN_ACTIONS,
    CONF_SCREEN_CLEAR_ACTIONS,
    CONF_ANIMAL_LOW,
    CONF_TEMPERATURE_UNIT,
    CONF_ANIMAL_HIGH,
    CONF_CHATTINESS,
    CONF_TALK_STYLE,
    CONF_CARRY_ON_MINUTES,
    CONF_FOCUSED_TOOLS,
    CONF_ASK_LATER,
    CONF_PUT_RIGHT,
    CONF_MUSIC,
    CONF_MUSIC_TRANSFER,
    CONF_DAILY_AI_LIMIT,
    CONF_APPLIANCES,
    CONF_APPLIANCE_ANNOUNCE,
    CONF_APPLIANCE_WATTS,
    CONF_APPLIANCE_THRESHOLDS,
    CONF_DEFAULT_SPEAKER,
    CONF_DOOR_CAMERA,
    CONF_DOOR_TRIGGERS,
    CONF_FACE_SENSOR,
    CONF_DOORSTEP_SENSORS,
    CONF_ZONE_DOOR_SENSORS,
    CONF_ZONE_VISITS,
    CONF_FALLBACK_SPEAKERS,
    CONF_HEALTH_IGNORE,
    CONF_HIDE_SUBSTREAMS,
    CONF_IGNORE_CAMERAS,
    CONF_HOUSE_RULES,
    CONF_LEARN_ENTITIES,
    CONF_LEARN_ANCHORS,
    CONF_TRUST_COVERS,
    CONF_TRUST_HEATING,
    CONF_TRUST_LIGHTS,
    CONF_TRUST_SWITCHES,
    CONF_OFFER_TOGETHER,
    CONF_MOTION_WINDOW,
    CONF_NOTICE_ENTITIES,
    CONF_GROUPED_NOTICING,
    CONF_PARCEL_ALERTS,
    CONF_PASS_THROUGH_AREAS,
    CONF_PERSONA,
    CONF_REPEAT_REMINDERS,
    CONF_REMINDER_REPEAT_SECONDS,
    CONF_REMINDER_DURATION_SECONDS,
    CONF_PROMPT_MEMORIES,
    CONF_PROMPT_RECENT,
    CONF_LOOK_CACHE,
    CONF_CAMERA_PREFILTER,
    CONF_BUDGET_DRIVE,
    CONF_BUDGET_NOTICING,
    CONF_BUDGET_CAMERAS,
    CONF_ROUTINE_EVIDENCE,
    CONF_QUIET_END,
    CONF_BUSY_ENTITIES,
    CONF_QUIET_START,
    CONF_DASHBOARD,
    CONF_DASHBOARD_ALARM,
    CONF_DASHBOARD_ROOM_TEMPERATURES,
    CONF_DASHBOARD_TALK,
    CONF_DASHBOARD_GROUPS,
    CONF_DASHBOARD_TILES,
    CONF_DASHBOARD_HOUSE,
    CONF_DASHBOARD_HOUSE_CAMERAS,
    CONF_DASHBOARD_HOUSE_GROUND,
    CONF_DASHBOARD_HOUSE_POWER,
    CONF_DASHBOARD_HOUSE_REPLAY,
    CONF_DASHBOARD_HOUSE_SUN,
    CONF_DASHBOARD_HOUSE_SOLID,
    CONF_DASHBOARD_HOUSE_WORKING,
    CONF_DASHBOARD_HOUSE_PLAN,
    HOUSE_PARTS,
    CONF_PAGE_ADMIN_ONLY,
    CONF_SIDEBAR,
    CONF_VOICE_SCRIPTS,
    CONF_LOCAL_COMPOSITION,
    CONF_VOICE_UNLOCK,
    CONF_SPEAKERS,
    CONF_SUGGEST_ROUTINES,
    CONF_LINK_TRIGGERS,
    CONF_SUPPRESS_ENTITIES,
    CONF_SUPPRESS_SECONDS,
    DEFAULT_PERSONA,
    DOMAIN,
    MEMORY_CATEGORIES,
)

_LOGGER = logging.getLogger(__name__)

# (id, title, icon, blurb, keys) — the order the Settings tab shows them in
GROUPS: list[tuple[str, str, str, str, list[str]]] = [
    ("voice", "Voice", "mdi:account-voice", "Name, speakers and how it talks.", [
        CONF_PERSONA, CONF_SPEAKERS, CONF_DEFAULT_SPEAKER, CONF_FALLBACK_SPEAKERS, CONF_CHIME, CONF_SPEAK_VOLUME,
        CONF_NIGHT_VOLUME, CONF_DUCK_MEDIA, CONF_ALEXA_TTS_ONLY, CONF_ROOM_VOLUME, CONF_FULL_VOLUME_SPEAKERS, CONF_MEDIA_SPEAKERS, CONF_MEDIA_IMPORTANT_ONLY, CONF_TTS_ENTITY, "house_language_text", CONF_SPEAK_HOUSE_LANGUAGE, CONF_STRICT_SPEECH_LANGUAGE, CONF_AUTOMATIC_LANGUAGE, CONF_REMEMBER_LANGUAGE_PHRASES, CONF_STREAM_VOICE, "prompt_cache_order", CONF_QUIET_POWER, CONF_VOICE_TIMING_DIAGNOSTICS, CONF_RELIABILITY_LOG, CONF_VOICE_CASE_REPLAY, CONF_UNIFIED_EVIDENCE, CONF_EVIDENCE_INVESTIGATION, CONF_NATIVE_HOUSEHOLD, CONF_SPECIFIC_CLARIFICATION, CONF_ACTION_RECOVERY, "recheck_unconfirmed", CONF_VOICE_LANGUAGE, CONF_FOLLOW_YOU, CONF_FOLLOW_MINUTES, CONF_ALL_OCCUPIED, "room_tracking", "room_trackers",
        CONF_ENTRY_INVESTIGATION_CONTACT, CONF_ENTRY_INVESTIGATION_CAMERA,
        CONF_PERSONALITY, CONF_PERSONALITY_NOTES, "pronounce_names", "pronunciations", "say_numbers_as_words", CONF_STYLE_FEEDBACK, CONF_STYLE_NOTES, CONF_CHATTINESS, CONF_TALK_STYLE, CONF_CARRY_ON_MINUTES, CONF_FOCUSED_TOOLS, CONF_ASK_LATER, CONF_PUT_RIGHT, CONF_MUSIC, CONF_MUSIC_TRANSFER, "music_alexa", "music_alexa_service", CONF_BANNED_WORDS, CONF_HOUSE_RULES, "no_security_offers", CONF_CONFIRM, "ask_first_by_label", "ask_first_label",
        CONF_LIVE_VOICE_CHECK, CONF_SPEECH_DELIVERY_HISTORY, "speech_failure_notification", CONF_SESSIONS, CONF_ROOM_HANDOFF, CONF_CONTEXTUAL_FOLLOWUPS, "recent_followup_context", "conversation_cues", "vary_replies", "behaviour_explanations", "current_house_context", "moment_awareness", "room_memory", "know_people", "instant_answers", "carry_between_rooms", "read_the_room", "soft_night_replies", "voice_self_check", "fact_check", "household_facts", "where_is", "local_commands", "instant_command_kinds", "voice_settings", "mishear_guard", "voice_run_health", "voice_slow_seconds", "history_from_speakers", "capability_awareness", "house_context_entities", "house_context_updates", CONF_RECOVERY, CONF_SESSION_SECONDS, CONF_GUARDED, CONF_LOCAL_COMPOSITION, "routine_verify", CONF_VOICE_UNLOCK, CONF_VOICE_SCRIPTS, CONF_UNDO, CONF_EVIDENCE,
    ]),
    ("quiet", "Quiet & rooms", "mdi:weather-night", "When to keep it down, knowing when the house has gone to bed and woken up, and how rooms are worked out.", [
        CONF_QUIET_START, CONF_QUIET_END, CONF_BUSY_ENTITIES, CONF_SLEEP, CONF_SLEEP_MINUTES, CONF_SLEEP_IGNORE, CONF_BEDTIME_ROUTINES, CONF_SLEEP_ACTIONS,
        CONF_WAKE_ACTIONS, "morning_alarms", "alarm_sensors", "alarm_ring", "alarm_actions", CONF_MOTION_WINDOW, CONF_PASS_THROUGH_AREAS, CONF_ROOMS_VIEW, CONF_OUTDOOR_AREAS, "floor_presence", "floor_hold_minutes",
        CONF_SUPPRESS_ENTITIES, CONF_SUPPRESS_SECONDS,
        CONF_BEDTIME, CONF_BEDTIME_LIGHTS, CONF_BEDTIME_CONTACTS,
    ]),
    ("never", "Never touch", "mdi:hand-back-left-off-outline", "Devices Sentient must never switch, dim or change by itself — not in rules, routines, offers, auto-off, away or motion lights, light shows, the heating or by voice. It can still read them and talk about them.", [
        CONF_NEVER_ENTITIES,
    ]),
    ("briefing", "Briefings", "mdi:text-box-outline", "What a briefing covers and when.", [
        CONF_BRIEFINGS, CONF_BRIEFING_SECTIONS, CONF_BRIEFING_WEATHER, CONF_BRIEFING_TODO,
        CONF_BRIEFING_CALENDARS, CONF_BRIEFING_SYSTEM, CONF_OUTSIDE_INFO, CONF_PARCEL_TRACKERS, CONF_BRIEFING_TIME, CONF_MORNING_BRIEFING, CONF_MORNING_BRIEFING_AREAS, CONF_MORNING_BRIEFING_TRACKER, "morning_briefing_quiet", CONF_DIGEST_TIME,
    ]),
    ("noticing", "Noticing & learning", "mdi:radar", "What it watches for and learns from.", [
        CONF_NOTICE_ENTITIES, CONF_GROUPED_NOTICING, CONF_REMARK_REPEAT_HOURS, CONF_LEARN_ENTITIES, CONF_LEARN_ANCHORS, CONF_OFFER_TOGETHER, CONF_LINK_TRIGGERS, CONF_SUGGEST_ROUTINES, "prove_routines", "routine_fading", CONF_ROUTINE_EVIDENCE, CONF_WELCOME, CONF_WELCOME_PEOPLE, CONF_WELCOME_MIN_AWAY, CONF_WELCOME_UNTIL,
        CONF_INSIDE_SENSORS, CONF_WEEKLY_REPORT, CONF_DAY_CHART,
    ]),
    ("nightwatch", "Night watch", "mdi:shield-moon-outline", "Doors and gates opening at times they never normally do, with nobody up.", [
        CONF_NIGHT_WATCH, CONF_NIGHT_WATCH_ENTITIES, CONF_NIGHT_WATCH_ANNOUNCE, CONF_NIGHT_WATCH_SPEAKERS,
    ]),
    ("camsec", "Camera security", "mdi:cctv", "People on the cameras: their route from one to the next, someone in the garden without the gate opening, anyone about at night.", [
        CONF_CAMSEC, CONF_LOCAL_VISUAL_STATES, CONF_LOCAL_VISUAL_SOURCES, CONF_VISUAL_EVIDENCE_SEARCH, CONF_CAMSEC_SENSORS, CONF_CAMSEC_INSIDE, CONF_CAMSEC_ENTRIES, CONF_CAMSEC_DESCRIBE, "camera_security_lingering", "camera_security_lingering_minutes", "security_reasoning",
        CONF_EVENT_EVIDENCE, CONF_EVENT_ZONES, CONF_HIDDEN_ZONES, CONF_EVENT_CONTEXT, CONF_EVENT_FEEDBACK, CONF_COVERAGE,
        CONF_FRIGATE_HEALTH, CONF_FRIGATE_LABELS,
    ]),
    ("heating", "Heating", "mdi:radiator", "Switches for the heating features. The thermostats, night temperature, comfort temperature, time limits and warm-by times, and the heating schedule, are on the House tab.", [
        CONF_ROOM_HEATING_HISTORY, CONF_PREHEAT, CONF_HEATING_SCHEDULE, CONF_HEATING_SCENARIOS, CONF_HEATING_SCENARIO_TARGETS, CONF_HEATING_GRAPH, CONF_HEATING_REVERT, "warming_check", "window_heating", "window_heating_minutes",
        "heating_energy_sensor", "heating_measurement_date", "heating_energy_price_kwh", "heating_burn_kw", CONF_TASK_INBOX, CONF_BACKGROUND_INVESTIGATIONS,
    ]),
    ("heating_zones", "Heating zones", "mdi:radiator", "Which thermostats Sentient looks after, the comfort temperature, the time limit and when the house should be warm by. Shown on the House tab.", [
        CONF_HEATING_ENTITIES, CONF_HEATING_NIGHT_TEMP, CONF_HEATING_REVERT_DAY, CONF_HEATING_REVERT_NIGHT, CONF_HEATING_LIMIT, CONF_COMFORT_TEMP, CONF_WARM_BY_WEEKDAYS, CONF_WARM_BY_WEEKENDS,
    ]),
    ("door", "Doorbell & AI looks", "mdi:doorbell-video", "Doorbell log, parcels, faces, and which AI looks at pictures.", [
        CONF_DOOR_CAMERA, CONF_DOOR_TRIGGERS, CONF_FACE_SENSOR, CONF_FACES, CONF_FACE_PEOPLE, CONF_FACE_TEACH, CONF_FACE_TEACH_CAMERAS, CONF_FACE_CAMERAS, CONF_FACE_FORGET_HOURS, CONF_ANNOUNCE_VISITORS, CONF_PARCEL_ALERTS, CONF_DOORSTEP_SENSORS, CONF_ZONE_VISITS, CONF_ZONE_DOOR_SENSORS,
        CONF_AI_TASK_ENTITY, CONF_BACKUP_AI, CONF_SECOND_OPINION, CONF_SMART_AI, "ai_routing_enabled", "ai_routing_background_trial", "ai_routing_local_fault_drafts", "ai_routing_background_trial_daily_limit", CONF_HYBRID_AI_ROUTING, CONF_HYBRID_AI_USE_CANDIDATE, "ai_routing_alternative",
        "ai_routing_low_thinking_entity", "ai_routing_low_thinking_hint",
        "ai_routing_primary_cost", "ai_routing_alternative_cost", "ai_routing_max_p95_ms", CONF_EVENT_CLIPS, CONF_CAMERA_COOLDOWN, CONF_LOOK_CACHE, CONF_CAMERA_PREFILTER,
    ]),
    ("clips", "Event clips", "mdi:filmstrip-box-multiple", "Watches Frigate's recorded clips from chosen cameras and writes down what happened — on the timeline, the Sentient page and for the voice. Never spoken. The clip is deleted once watched.", [
        CONF_CLIP_WATCH, CONF_REWIND_VOICE, CONF_CLIP_CAMERAS, CONF_CLIP_SCOPE, CONF_CLIP_WHEN, CONF_CLIP_NOTIFY, CONF_CLIP_SOURCE, CONF_CLIP_SECOND_LOOK, CONF_CLIP_COVER, CONF_CLIP_WHOSE, CONF_CLIP_LOOKS,
        CONF_BUDGET_CLIPS, CONF_CLIP_DAYS, CONF_CLIP_KEEP, CONF_SHARED_CLIPS,
    ]),
    ("phone", "Phone notifications", "mdi:cellphone-message", "What also goes to people's phones.", [
        CONF_NOTIFY_TARGETS, CONF_NOTIFY_WHEN, CONF_DOOR_ALERT_DETAILS, CONF_PHONE_BUTTONS, CONF_PHONE_APPS,
        CONF_TELEGRAM_QUESTIONS, CONF_TELEGRAM_QUESTIONS_TO, CONF_TELEGRAM_QUESTION_KINDS, CONF_TELEGRAM_QUESTIONS_WHEN, CONF_TELEGRAM_QUESTIONS_PERSON, CONF_TELEGRAM_QUESTIONS_SPEAK,
    ]),
    ("safety", "Safety & security", "mdi:shield-home", "Smoke, CO, gas and leaks; doors left open; a check when everyone goes out, and \"make sure everything's ready for tonight\".", [
        CONF_INCIDENTS, "incident_front", "cognitive_shadow", "cognitive_route_learning", "cognitive_route_second_contact", "cognitive_decides", "cognitive_quiet_heads_up", "autooff_respect_recent_voice", CONF_CRITICAL, CONF_CRITICAL_EXTRA, CONF_CRITICAL_IGNORE, CONF_LEFT_OPEN_MINUTES, CONF_LEFT_OPEN_IGNORE, CONF_LEAVING_CHECK, CONF_PERIMETER_IGNORE,
        "ready_tonight", "ready_tonight_lights", "ready_tonight_follow",
    ]),
    ("party", "Light shows", "mdi:party-popper", "Disco, Halloween, Christmas and more: lights put on a show, can follow the music, then go back exactly as they were.", [
        CONF_PARTY_WHOLE_HOUSE, CONF_PARTY_LIGHTS, CONF_PARTY_EXCLUDE, CONF_PARTY_STYLE, CONF_PARTY_MINUTES,
        CONF_PARTY_SOUND, CONF_PARTY_SOUND_SWITCH, CONF_PARTY_SHOW,
    ]),
    ("mind", "Mind", "mdi:head-lightbulb-outline", "Remembering conversations, checking back on things, asking about what it can't explain, thinking over the day each night, a look at tomorrow each evening — and how many AI calls it may make a day.", [
        CONF_CONVERSATIONS, CONF_FOLLOW_UPS, CONF_CURIOSITY, CONF_REFLECTION, CONF_REFLECTION_TIME, CONF_FORESIGHT, CONF_FORESIGHT_TIME,
        CONF_SELF_TEST, CONF_SELF_TEST_HOUSEHOLD, CONF_DAILY_AI_LIMIT, CONF_BUDGET_DRIVE, CONF_BUDGET_NOTICING, CONF_BUDGET_CAMERAS, CONF_PROMPT_RECENT, CONF_RULES, CONF_RULE_OUTCOMES,
        CONF_SELF_CHECK, CONF_SELF_ADJUST, CONF_LEARN_CORRECTIONS, CONF_NORMAL_DAY, CONF_THOUGHTS, CONF_SHARE_LEARNING, CONF_KNOWLEDGE, CONF_PROPOSALS, "background_thinker", "house_model", CONF_HOUSE_SCENARIOS, "life_memory", "goal_plans", "learn_skills", "teach_by_showing", "keep_corrections", "learn_levels", "write_ups", "self_repair", "offline_cases", CONF_PRIVACY_LOG, "feature_quiet_days", CONF_GOALS,
    ]),
    ("updates", "Updates", "mdi:update", "Check for Sentient releases; installation stays under your control.", [CONF_UPDATE_CHECKER]),
    ("voicebackup", "Voice backup", "mdi:lifebuoy", "If the AI voice agent fails or times out, the same request goes to a backup agent so simple things still work. Point your Assist pipeline at the “with backup” agent to use it.", [
        CONF_VOICE_AGENT, CONF_BACKUP_AGENT, "offline_answers", "work_offline",
        "home_speech", "speech_hears", "speech_hears_backup", "speech_speaks", "speech_speaks_backup", "speech_speaks_backup_voice",
    ]),
    ("screen", "Tablet screen", "mdi:tablet-dashboard", "What the Sentient screen card shows: alerts with the camera, notices, a morning card and the house at a glance. Actions can wake a tablet and switch it to that page.", [
        CONF_SCREEN, CONF_SHOW_ANSWERS, CONF_POPUPS, CONF_POPUP_SECONDS, CONF_CLEAR_ALERTS, CONF_SCREEN_ACTIONS, CONF_SCREEN_CLEAR_ACTIONS,
    ]),
    ("animals", "Animals", "mdi:rabbit", "Animals that live outside: a word when their hutch, kennel or coop gets too cold or too hot, frost warnings the evening before, a look at the hutch at dusk, and a watch for cats by it at night.", [
        CONF_ANIMAL_SENSORS, CONF_ANIMAL_LOW, CONF_ANIMAL_HIGH, CONF_TEMPERATURE_UNIT, CONF_HUTCH_CHECK, CONF_HUTCH_SPOT, CONF_CAT_WATCH, CONF_CAT_SENSORS, CONF_CAT_LOUD,
    ]),
    ("appliances", "Appliances", "mdi:washing-machine", "How long things normally run: says when one's finished, or seems stuck — in plain words, no AI.", [
        CONF_APPLIANCES, CONF_APPLIANCE_ANNOUNCE, CONF_APPLIANCE_WATTS, CONF_APPLIANCE_THRESHOLDS,
    ]),
    ("drive", "The drive", "mdi:car", "Which cars are on the drive, from a camera spot — one AI look when activity settles.", [
        CONF_DRIVE_SPOT, CONF_DRIVE_CAMERA, CONF_DRIVE_TRIGGERS, CONF_KNOWN_CARS,
    ]),
    ("tidiness", "Tidy checks", "mdi:broom", "Cameras that notice when the house needs a tidy: when a room goes quiet, at set times, or when you ask \u201cis the house tidy?\u201d. Choose the cameras and spots on the Security tab (Camera set-up \u203a Tidy checks). One AI look per check; pictures go to your AI.", [
        CONF_TIDY,
    ]),
    ("camwake", "Sleepy cameras", "mdi:camera-timer", "Battery cameras and others that go into standby show an old or black picture until they wake, so the AI would answer from it (\u201cthe drive is empty\u201d). Add actions that wake them \u2014 pressing a wake or refresh button, turning on a stream, running a script; {{ camera }} is the camera being looked at \u2014 and Sentient runs them first and waits for a fresh picture. Each camera is woken at most once a minute. No actions: off.", [
        CONF_CAMERA_WAKE, CONF_CAMERA_WAKE_CAMERAS, CONF_CAMERA_WAKE_SECONDS,
    ]),
    ("trust", "What the house does by itself", "mdi:hand-okay", "For things the house decides to do on its own — routines you've let it take over and warming the heating before you're up — whether it just does them, says so first, or asks. Garage doors and gates always ask; locks and the alarm are never done by the house.", [
        CONF_TRUST_LIGHTS, CONF_TRUST_SWITCHES, CONF_TRUST_COVERS, CONF_TRUST_HEATING, "earned_freedom",
        "offers_from_now_on",
    ]),
    ("away", "Away lights & holiday", "mdi:home-export-outline", "When everyone's out after dark, the lights copy how they were used at the same time last week, a few minutes either way, so the house looks lived in. Holiday mode adds: nothing said out loud but safety alerts (it goes to the phones, with visitors), chosen thermostats down to frost protection, and everything back to normal when you're home.", [
        CONF_AWAY_LIGHTS_ON, CONF_AWAY_PEOPLE, CONF_AWAY_LIGHTS, CONF_AWAY_AFTER,
        CONF_HOLIDAY, CONF_HOLIDAY_THERMOSTATS, CONF_HOLIDAY_FROST, CONF_HOLIDAY_END_ON_RETURN,
    ]),
    ("bins", "Bins check", "mdi:delete-variant", "The evening before collection (from the bin calendar), one camera look at where the bins go out — said only if they aren't out yet.", [
        CONF_BINS_CHECK, CONF_BINS_CALENDAR, CONF_BINS_SPOT, CONF_BINS_TIME,
    ]),
    ("rain", "Rain warnings", "mdi:weather-pouring", "A word when rain's due within the hour and a window or door is left open. Reads the hourly forecast — no AI.", [
        CONF_RAIN, CONF_RAIN_ENTITIES,
    ]),
    ("air", "Air coach", "mdi:air-filter", "A word when a room you're in has been stuffy or dusty for ten minutes and no window there is open. Reads the house's own air sensors as they report — no AI. The dashboard's Thermal page shows each room's carbon dioxide.", [
        "air_coach", "air_sensors", "air_co2_limit", "air_pm25_limit",
    ]),
    ("search", "Web search", "mdi:web", "Questions about the world outside the house. Best with the Voice Satellite LLM Tools companion (web, images, YouTube on the tablets); or Sentient's own voice-only search through your SearXNG.", [
        CONF_SEARCH_HINTS, CONF_WEB_SEARCH, CONF_SEARXNG_URL,
    ]),
    ("alexa", "Ask through Alexa", "mdi:amazon-alexa", "Ask the house brain from any Echo with an Alexa skill: point the skill at the \u201cFor Alexa\u201d agent. It knows which Echo was spoken to, keeps answers short, and if the AI needs longer than Alexa waits, says the answer on that Echo when it's ready.", [
        CONF_ALEXA_SKILL, CONF_ALEXA_WAIT, CONF_ALEXA_LATE,
    ]),
    ("manuals", "Manuals & documents", "mdi:book-open-page-variant-outline", "Answers from your own documents: put appliance manuals, warranties and receipts (PDFs or photos) in a folder of Home Assistant's media, named after what they're for, and ask \u201cwhat filter does the air purifier need?\u201d. One AI call per question: with Read PDFs page by page on, only the few pages that matter are sent, and the answer says which page it's on.", [
        CONF_MANUALS, CONF_MANUALS_FOLDER, CONF_MANUALS_LOCAL, "manuals_pages", "manuals_local_ocr",
    ]),
    ("games", "Story games", "mdi:dice-multiple-outline", "Voice-led story games the whole house can play, such as an escape-the-house adventure with the assistants as game master; start from a ready-made template and fill in your own names and rooms, or write your own. Each game keeps its own saved memory (where the players are, what they carry, what they found and chose) that carries on between sessions and between assistants, and is shown to a voice only while that game is being played. The game master can also read the house's ordinary memory, never change it. Switching this off hides this page and the game tools; your saved games are kept, not cleared, and are there again when you switch it back on.", [
        CONF_GAMES,
    ]),
    ("voiceid", "Voice recognition", "mdi:account-voice", "Know who is speaking. With the Sentient Voice Recognition add-on, the assistants can tell which enrolled person spoke and greet them by name, and treat \u201cremember that I\u2026\u201d as being about them. It is a good guess from the voice, never proof, so it never allows anything that asks for confirmation. Without the add-on, this page shows where to get it.", [
        CONF_VOICE_ID, CONF_VOICE_ID_UNKNOWN, "speaker_memories",
    ]),
    ("profiles", "People profiles", "mdi:account-group-outline", "Keep each person's memories and preferences theirs. Add people and see what's kept for them on the Mind tab, under People.", [
        "people_profiles",
    ]),
    ("reading", "Books & recipes", "mdi:book-open-variant", "Ebooks and your own stories read aloud straight through until stopped or paused (the wake word pauses), audiobooks played, and each speaker keeps its own place. Pick a reading voice to give stories a different text-to-speech voice from the usual one, and use TRY THE VOICE to hear it first. Recipes come from a folder, Mealie or Tandoor, with a step-by-step cooking mode. Works on any speaker \u2014 but Echos (Alexa) cut long speech short, can't play the house's own audio files and only have Alexa's voice, so on an Echo a book comes one passage per request through the Alexa skill and audiobooks need another speaker. Recipes work fine on Echos.", [
        CONF_BOOKS, CONF_BOOKS_FOLDER, CONF_READING_TTS, CONF_READING_VOICE, CONF_READ_AHEAD, CONF_RECIPES, CONF_RECIPES_FOLDER, CONF_RECIPES_LIST, CONF_TANDOOR_URL, CONF_TANDOOR_TOKEN,
    ]),
    ("energy", "Energy", "mdi:lightning-bolt", "Electricity use from the Energy dashboard's devices — and, with a time-of-use tariff, a nudge to run the washing machine or dishwasher when it's cheapest. Also the water, gas and heat meters: what the house used today, and a word when the water looks like a leak.", [
        CONF_ENERGY, CONF_ENERGY_PRICE, CONF_ENERGY_CURRENCY, CONF_PRICE_ENTITY,
        CONF_UTILITY, CONF_UTILITY_LEAK, CONF_UTILITY_METERS, CONF_UTILITY_FLOWS,
    ]),
    ("health", "House health", "mdi:home-heart", "What counts as a problem.", [
        CONF_BATTERY_THRESHOLD, CONF_BATTERY_FORECAST, CONF_HEALTH_IGNORE, CONF_HIDE_SUBSTREAMS, CONF_IGNORE_CAMERAS, "health_duplicates", "health_score",
    ]),
    ("autobackup", "Weekly backup", "mdi:calendar-sync-outline", "Every Sunday night, the same backup as the download button, saved in Home Assistant's config folder (so Home Assistant's own backups have it too). The newest few are kept; restore one from Backup.", [
        CONF_AUTO_BACKUP, CONF_BACKUP_KEEP,
    ]),
    ("memory", "Memory & learning", "mdi:database-clock-outline", "The house ledger of every change and what caused it, what's usual when, beliefs it tests each night, learning from how people react, and saving AI calls. Kept in Sentient's own database; nothing leaves the house.", [
        "house_ledger", "activity_entries", "unexplained_changes", "unexplained_entities", "expectations", "surprise_gating", "situations",
        "beliefs", "learn_reactions", "ai_case_memory", "memory_tags", "memory_upkeep", "watch_actions", "sequence_watches",
        CONF_REPEAT_REMINDERS, CONF_REMINDER_REPEAT_SECONDS, CONF_REMINDER_DURATION_SECONDS,
        "memory_time", "who_where", "tap_presence", "big_plans", "self_grading", "memory_semantic_enabled", "memory_semantic_url", "memory_semantic_model", "voice_speed_watchdog", "voice_speed_restart", "incident_stages",
    ]),
    ("warnings", "Weather warnings", "mdi:weather-lightning-rainy", "Official weather and flood warnings for your country, from its own weather service. Severe ones are said once; the rest go on the timeline.", [
        "weather_warnings", "warnings_country", "warnings_region", "warnings_speak",
    ]),
    ("personal", "Personal assistance", "mdi:account-clock-outline",
     "Use Ground Control speaker matches, find your phone, get zone and departure reminders, or connect another app to your private memories.", [
        "ground_control", "ground_control_devices", "ground_control_min_score", "ground_control_allow_wake_word",
        "ground_control_share_name", "ground_control_personal_memories", CONF_MEMORY_MIN_SCORE,
        "personal_phones", "personal_find_phone", "personal_phone_rooms", "personal_android_timer_phones",
        "personal_android_alarm_volume", "personal_zones", "personal_zone_people", "personal_departure",
        "departure_person", "departure_calendar", "departure_destination", "departure_travel", "departure_buffer",
        "departure_phone", "departure_weather", "departure_routine", "personal_memory_api", "personal_memory_limit",
        "shared_memory_api",
        "telegram_enabled", "telegram_contacts",
    ]),
    ("skills", "Extra skills", "mdi:puzzle-outline", "Reading email through Home Assistant's IMAP integration, calendar clashes, a security check of your setup, making automations from plain English, and shopping and to-do lists by voice.", [
        "email_read", "calendar_clashes", "security_audit", "automation_builder", "automation_review", "automation_care", "voice_lists",
    ]),
    ("page", "This page", "mdi:monitor-dashboard", "The sidebar page and its Ask box.", [
        CONF_SIDEBAR, CONF_PAGE_ADMIN_ONLY, CONF_DASHBOARD, CONF_DASHBOARD_ALARM, CONF_DASHBOARD_ROOM_TEMPERATURES, CONF_DASHBOARD_TALK, CONF_DASHBOARD_HOUSE, CONF_DASHBOARD_HOUSE_CAMERAS, CONF_DASHBOARD_HOUSE_WORKING, CONF_DASHBOARD_HOUSE_REPLAY, CONF_DASHBOARD_HOUSE_GROUND,
        CONF_DASHBOARD_HOUSE_POWER, CONF_DASHBOARD_HOUSE_SUN, CONF_DASHBOARD_HOUSE_SOLID, *HOUSE_PARTS.values(), CONF_SPATIAL_OCCUPANCY, CONF_SPATIAL_SENSORS, "custom_pages", CONF_SUGGESTIONS, CONF_WHATS_NEW, CONF_FRESH_PAGES, CONF_SIMPLE, CONF_CHAT_AGENT, CONF_PROMPT_MEMORIES, CONF_RELEVANT_MEMORIES,
    ]),
]


def _all_fields(temperature_unit: str = CELSIUS) -> dict[str, tuple[Any, Any]]:
    """Every setting: key -> (voluptuous marker, selector), defaults not tied to current values."""
    fields: dict[str, tuple[Any, Any]] = {
        CONF_PERSONA: (vol.Required(CONF_PERSONA, default=DEFAULT_PERSONA), selector.TextSelector())
    }
    for schema in (_speech_schema({}, temperature_unit=temperature_unit), _briefing_schema({})):
        for marker, value in schema.schema.items():
            fields[str(marker)] = (marker, value)
    return fields


def group_schema(group_id: str, temperature_unit: str = CELSIUS) -> vol.Schema:
    from .const import FIXED_SETTINGS

    keys = next(g[4] for g in GROUPS if g[0] == group_id)
    fields = _all_fields(temperature_unit)
    return vol.Schema({fields[k][0]: fields[k][1] for k in keys if k in fields and k not in FIXED_SETTINGS})


def _serialize(schema: vol.Schema) -> list[dict[str, Any]]:
    """The schema as the frontend's form wants it (selectors only, so no extra library needed)."""
    out = []
    for marker, value in schema.schema.items():
        field: dict[str, Any] = {"name": str(marker), "required": isinstance(marker, vol.Required)}
        if marker.default is not vol.UNDEFINED:
            field["default"] = marker.default()
        field.update(cv.custom_serializer(value))
        out.append(field)
    return out


def page_access(func):
    """Read-only page commands: refuse non-administrators when the page is set to administrators only."""
    def _refused(hass, connection, msg) -> bool:
        entry = _entry(hass)
        if entry is not None and _current(entry).get(CONF_PAGE_ADMIN_ONLY) and not connection.user.is_admin:
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Only administrators can use the Sentient page")
            return True
        return False

    if inspect.iscoroutinefunction(func):
        @functools.wraps(func)
        async def wrapper(hass, connection, msg):
            if not _refused(hass, connection, msg):
                await func(hass, connection, msg)
    else:
        @functools.wraps(func)
        def wrapper(hass, connection, msg):
            if not _refused(hass, connection, msg):
                func(hass, connection, msg)
    return wrapper


@websocket_api.websocket_command({vol.Required("type"): "sentient/health/ignore", vol.Required("device_id"): str})
@websocket_api.require_admin
@callback
def ws_health_ignore(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """"Stop flagging this": the device goes on House health's ignore list (undo in Settings → House health).

    One entity represents the device in the selector. Keep the device ID so other settings selections
    and older exclusions retain their existing scope."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    from .health import PRIMARY_DOMAINS

    entry = _entry(hass)
    device = dr.async_get(hass).async_get(msg["device_id"])
    if entry is None or device is None:
        connection.send_error(msg["id"], "not_found", "That device is no longer in Home Assistant")
        return
    ents = [e for e in er.async_entries_for_device(er.async_get(hass), device.id) if not e.disabled_by]
    if not ents:
        connection.send_error(msg["id"], "no_entities", "That device has nothing House health can ignore")
        return
    options = _current(entry)
    current = list(options.get(CONF_HEALTH_IGNORE) or [])
    devices = health_ignore_devices(options)
    if device.id not in devices:
        # Reuse a selection for this device if there is one; otherwise prefer its main entity.
        pick = min(ents, key=lambda e: (e.entity_id not in current, e.entity_category is not None,
                                        e.domain not in PRIMARY_DOMAINS, e.entity_id))
        devices[device.id] = pick.entity_id
        if pick.entity_id not in current:
            current.append(pick.entity_id)
        hass.config_entries.async_update_entry(entry, options={
            **options, CONF_HEALTH_IGNORE: current, CONF_HEALTH_IGNORE_DEVICES: devices,
        })
    ignored = [e.entity_id for e in ents if e.entity_id in current]
    connection.send_result(msg["id"], {"device": device.name_by_user or device.name, "ignored": ignored,
                                       CONF_HEALTH_IGNORE: current})


@websocket_api.websocket_command({vol.Required("type"): "sentient/voice/prompt", vol.Optional("device_id"): str,
                                  vol.Optional("text"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_voice_prompt(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What the voice is given to read for a turn from this device (admin only; for checking size and content).
    With ``text``, the turn is built as if those words had just been said, so only the tools they'd get are counted."""
    from homeassistant.core import Context
    from homeassistant.helpers import llm

    from .focus import current_request
    from .llm_api import tool_chars

    ctx = llm.LLMContext(platform="sentient_preview", context=Context(), language="en", assistant=None,
                         device_id=msg.get("device_id"))
    token = current_request.set(msg.get("text") or None)
    try:
        api = await llm.async_get_api(hass, DOMAIN, ctx)
    finally:
        current_request.reset(token)
    prompt = api.api_prompt
    blocks: dict[str, int] = {}
    head = "start"
    for line in prompt.splitlines():
        if line.endswith(":") and len(line) < 140 or line.startswith(("Current house context", "Right now", "Earlier in the")):
            head = line[:60]
        blocks[head] = blocks.get(head, 0) + len(line) + 1
    biggest = sorted(blocks.items(), key=lambda kv: -kv[1])[:12]
    connection.send_result(msg["id"], {"chars": len(prompt), "tools": len(api.tools), "tool_chars": tool_chars(api.tools),
                                       "tool_names": sorted(t.name for t in api.tools),
                                       "biggest": [{"part": k, "chars": v} for k, v in biggest], "prompt": prompt})


@websocket_api.websocket_command({vol.Required("type"): "sentient/health/dismiss", vol.Required("key"): str})
@websocket_api.require_admin
@callback
def ws_health_dismiss(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Clear one House health problem ("kind:name") until it goes away by itself; it shows again if it comes back."""
    entry = _entry(hass)
    if entry is None or not entry.runtime_data.health.dismiss(msg["key"]):
        connection.send_error(msg["id"], "not_found", "That problem has already gone")
        return
    connection.send_result(msg["id"], {"dismissed": msg["key"]})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/heating/programme/save", vol.Optional("programme_id"): str,
    vol.Required("programme"): dict,
})
@websocket_api.require_admin
@callback
def ws_heating_programme_save(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Add or change a heating programme: heaters, days and on/off periods."""
    from .heating_schedule import clean_programme, programme_conflict

    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    try:
        data = clean_programme(rt.options, msg["programme"], hass)
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    if pid := msg.get("programme_id"):
        if pid not in rt.heat_prog.items.items:
            connection.send_error(msg["id"], "not_found", "That heating programme no longer exists")
            return
        data["id"] = pid
    if why := programme_conflict(data, rt.heat_prog.programmes()):
        connection.send_error(msg["id"], "conflict", why)
        return
    connection.send_result(msg["id"], rt.heat_prog.items.upsert(data))


@websocket_api.websocket_command({vol.Required("type"): "sentient/heating/programme/delete", vol.Required("programme_id"): str})
@websocket_api.require_admin
@callback
def ws_heating_programme_delete(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    ok = bool(entry and entry.runtime_data.heat_prog.items.remove(msg["programme_id"]))
    connection.send_result(msg["id"], {"removed": ok})


@websocket_api.websocket_command({vol.Required("type"): "sentient/today"})
@page_access
@callback
def ws_today(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The overview's TODAY card: weather, who's home, what's next (alarms, reminders, bins), heating."""
    from .heating_schedule import enabled as sched_on, next_change, night_temp

    entry = _entry(hass)
    if entry is None:
        connection.send_result(msg["id"], {})
        return
    rt = entry.runtime_data
    opts = rt.options
    out: dict[str, Any] = {}
    if (w := hass.states.get(str(opts.get("briefing_weather") or ""))) is not None and w.state not in ("unavailable", "unknown"):
        out["weather"] = {"condition": w.state, "temp": w.attributes.get("temperature"), "unit": w.attributes.get("temperature_unit"),
                          "humidity": w.attributes.get("humidity"), "wind": w.attributes.get("wind_speed")}
    people = []
    trackers = list(opts.get("welcome_people") or [])  # a phone chosen for welcome home is better evidence than a person who never leaves
    for st in hass.states.async_all("person"):
        mine = [t for t in st.attributes.get("device_trackers") or [] if t in trackers]
        where = hass.states.get(mine[0]).state if mine and hass.states.get(mine[0]) is not None else st.state
        people.append({"name": st.name, "home": where == "home", "where": where})
    if not people:
        for eid in opts.get("welcome_people") or []:
            if (st := hass.states.get(eid)) is not None:
                people.append({"name": st.name, "home": st.state == "home", "where": st.state})
    out["people"] = people
    now = dt_util.utcnow()
    soon = []
    for a in rt.alarms.listing():
        if a["on"] and a["next"] and (dt_util.parse_datetime(a["next"]) - now).total_seconds() < 36 * 3600:
            soon.append({"when": a["next"], "what": a["name"], "kind": "routine" if a["silent"] else "alarm"})
    if (cal := hass.states.get(str(opts.get("bins_calendar") or ""))) is not None and cal.attributes.get("start_time"):
        start = dt_util.parse_datetime(str(cal.attributes["start_time"])) or None
        if start is not None:
            start = dt_util.as_utc(start if start.tzinfo else start.replace(tzinfo=dt_util.get_default_time_zone()))
            if (start - now).total_seconds() < 3 * 86400:
                soon.append({"when": start.isoformat(), "what": str(cal.attributes.get("message") or "Bins"), "kind": "bins"})
    for w in list(getattr(rt.watches, "_watches", {}).values()):
        try:
            if w.reminder_active:
                continue
            soon.append({"when": w.until_dt.isoformat(), "what": w.what, "kind": "watch"})
        except Exception:  # noqa: BLE001 - a malformed watch shouldn't hide the rest
            continue
    out["soon"] = sorted(soon, key=lambda x: x["when"])[:8]
    zones = []
    for eid in rt.heating.entities:
        if (st := hass.states.get(eid)) is not None:
            zones.append({"name": st.name, "now": st.attributes.get("current_temperature"), "target": st.attributes.get("temperature"),
                          "state": st.state, "action": st.attributes.get("hvac_action")})
    progs = rt.heat_prog.programmes() if getattr(rt, "heat_prog", None) is not None else []
    nxt = next_change(progs, dt_util.now()) if sched_on(opts) else None
    out["heating"] = {"zones": zones, "next": {**nxt, "night": night_temp(opts, hass)} if nxt else None}
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({vol.Required("type"): "sentient/health/disable_copy", vol.Required("device_id"): str})
@websocket_api.require_admin
@callback
def ws_health_disable_copy(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Disable an empty duplicate device (House health's "listed twice"). Only a device with no entities, so nothing
    that works can be switched off this way; Home Assistant keeps it disabled, even when its integration reloads."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    devs = dr.async_get(hass)
    device = devs.async_get(msg["device_id"])
    if device is None:
        connection.send_error(msg["id"], "not_found", "No such device")
        return
    if [e for e in er.async_entries_for_device(er.async_get(hass), device.id) if not e.disabled_by]:
        connection.send_error(msg["id"], "has_entities", "That device has entities, so it isn't an empty copy")
        return
    devs.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    entry = _entry(hass)
    if entry is not None:
        entry.runtime_data.health.async_check()
    connection.send_result(msg["id"], {"disabled": device.name_by_user or device.name})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/ai/routing/calibrate",
    vol.Optional("action", default="status"): vol.In(["status", "run", "reset_jobs", "fixture_status", "fixture_run"]),
    vol.Optional("provider", default="alternative"): vol.In(["primary", "alternative"]),
    vol.Optional("fixture_id"): vol.All(str, vol.Length(min=1, max=40)),
    vol.Optional("brief", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_ai_routing_calibrate(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """One explicitly requested generic AI Task probe, never household context.

    This generates billable calls, so no automatic looping or background run.
    Service success alone is not a measure of answer correctness.
    """
    from time import monotonic
    from .const import CONF_AI_TASK_ENTITY
    from .model_routing import low_thinking_job, stats

    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    if rt.speech.guest_mode:
        connection.send_error(msg["id"], "private", "AI calibration unavailable in guest mode")
        return
    ai = rt.ai
    ai.expire_routing_observations()
    current = rt.options
    primary = current.get(CONF_AI_TASK_ENTITY)
    secondary = current.get("ai_routing_alternative")
    if (current.get("ai_routing_enabled") is not True
            or not isinstance(primary, str) or not isinstance(secondary, str)
            or not primary.startswith("ai_task.") or not secondary.startswith("ai_task.")):
        connection.send_error(msg["id"], "not_configured", "Set up both AI routing providers first")
        return

    if msg["action"] in ("fixture_status", "fixture_run"):
        # Explicit, synthetic rehearsal of one known local Ollama candidate.
        # No automatic loop, paid reference, production observations or tools.
        if msg["provider"] != "alternative":
            connection.send_error(msg["id"], "invalid_target", "Fixtures use only the configured local alternative")
            return
        lab = ai.background_trial.fixture_lab
        if msg["action"] == "fixture_run":
            result = await lab.async_run(rt, msg.get("fixture_id"))
            if result["status"] in ("unknown_fixture", "local_candidate_required",
                                    "local_candidate_unavailable", "private", "budget"):
                messages = {
                    "unknown_fixture": "Select a known synthetic fixture",
                    "local_candidate_required": "Configure and enable a zero-estimate local Ollama trial candidate",
                    "local_candidate_unavailable": "The configured local candidate is unavailable",
                    "private": "Synthetic rehearsal is unavailable in this mode",
                    "budget": "Sentient's configured AI budget is exhausted",
                }
                connection.send_error(msg["id"], result["status"], messages[result["status"]])
                return
            connection.send_result(msg["id"], {"fixture_run": result, "fixture_lab": lab.report()})
        else:
            connection.send_result(msg["id"], {"fixture_lab": lab.report()})
        return

    target = primary if msg["provider"] == "primary" else secondary
    if msg["action"] == "reset_jobs":
        if msg["provider"] != "alternative":
            connection.send_error(msg["id"], "invalid_target", "Only alternative job penalties can be reset")
            return
        # Explicit administrator-initiated recovery only: no background billable calls.
        # The alternative must still satisfy normal overall reliability and budget guards.
        ai._observed_by_family = {key: rows for key, rows in ai._observed_by_family.items()
                                  if key[0] != secondary}
        ai._save()
    if msg["action"] == "run":
        if (state := hass.states.get(target)) is None or state.state == "unavailable":
            connection.send_error(msg["id"], "unavailable", "Selected AI Task provider is unavailable")
            return
        if getattr(ai, "_routing_alternative_busy", False):
            connection.send_error(msg["id"], "busy", "Wait for the background alternative job to finish")
            return
        now = monotonic()
        if (getattr(ai, "_routing_calibrating", False)
                or now - getattr(ai, "_last_routing_calibration", -1000) < 30):
            connection.send_error(msg["id"], "rate_limited", "Only one calibration call every 30 seconds")
            return
        if not ai.spend("routing_calibration"):
            connection.send_error(msg["id"], "budget", "Sentient's daily AI limit is exhausted")
            return
        ai._routing_calibrating = True
        ai._last_routing_calibration = now
        try:
            # Fixed harmless text, no user facts, camera footage or history.
            job = {"entity_id": target, "task_name": "Sentient routing calibration",
                   "instructions": "Reply with the word READY. This is a harmless service availability check."}
            generation = ai._generation
            ready = False
            try:
                response = await ai.async_call(job, timeout=12, retry_busy=False, isolated_provider=True)
                ready = isinstance(response.get("data"), str) and response["data"].strip().upper().rstrip(".") == "READY"
            except Exception:  # noqa: BLE001 - a failed probe is a failed sample, not a cloud outage
                pass
            if ai._generation == generation and ai.options is current:
                ai._record_outcome(job, ready, round((monotonic() - now) * 1000),
                                   low_thinking=low_thinking_job(current, job) is not job)
        finally:
            ai._routing_calibrating = False

    observed = getattr(ai, "_observed_by_entity", {})
    summary = {
        "primary": stats(list(observed.get(primary) or [])),
        "alternative": stats(list(observed.get(secondary) or [])),
        "provider_tested": msg["provider"] if msg["action"] == "run" else None,
    }
    if msg["brief"]:  # for running the 20 checks one after another without the whole report each time
        connection.send_result(msg["id"], summary)
        return
    connection.send_result(msg["id"], {
        **summary,
        "by_kind_of_job": ai._family_report() if hasattr(ai, "_family_report") else [],
        "background_trial": ai.background_trial.report(),
        "routing_usage": ai.routing_usage.report(),
        "manual_calls_only": True,
        "job_penalties_reset": msg["action"] == "reset_jobs",
        "estimated_prices_only": True,
        "note": "Tests may be billable. 20 samples per provider are needed; quality and real charges must be reviewed separately.",
    })


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/ai/background_review",
    vol.Optional("action", default="status"): vol.In(("status", "arm", "cancel", "accept", "reject", "unsure")),
    vol.Optional("token"): vol.All(str, vol.Length(max=32)),
})
@websocket_api.require_admin
@callback
def ws_ai_background_review(hass, connection, msg):
    """No request to either provider; only an expiring review of an existing trial."""
    from .background_trial import profile

    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    review = rt.ai.background_trial.review
    if rt.speech.guest_mode or not profile(rt.options):
        review.clear_pending()
        connection.send_error(msg["id"], "private", "Enable the background trial outside guest mode")
        return
    user = connection.user.id
    action = msg["action"]
    if action != "status":
        if not review.act(user, action, msg.get("token")):
            connection.send_error(msg["id"], "stale", "Review is unavailable or already reviewed")
            return
        rt.ai._save()
    connection.send_result(msg["id"], review.report(user))


@websocket_api.websocket_command({vol.Required("type"): "sentient/heating/energy_comparison"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_heating_energy_comparison(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    if entry.runtime_data.speech.guest_mode:
        connection.send_error(msg["id"], "private", "Energy comparison is private")
        return
    result = await entry.runtime_data.heating.async_energy_comparison()
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/tasks/inbox",
    vol.Optional("operation", default="list"): vol.In(("list", "start", "cancel", "dismiss", "investigate", "background", "resume")),
    vol.Optional("question"): vol.In(("availability", "availability_history", "electricity")),
    vol.Optional("subject"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Optional("hours", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=12)),
    vol.Optional("room"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Optional("receipt_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_task_inbox(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from homeassistant.exceptions import HomeAssistantError

    entry = _entry(hass)
    user = await hass.auth.async_get_user(connection.user.id)
    if not user or not user.is_admin or not user.is_active or user.system_generated:
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Only administrators can use the task inbox")
        return
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    try:
        inbox = entry.runtime_data.task_inbox
        receipts = await inbox.async_change(user.id, msg["operation"], msg.get("receipt_id"), room=msg.get("room"),
                                            question=msg.get("question"), subject=msg.get("subject"), hours=msg["hours"], user=user)
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "unavailable", str(err))
        return
    except OSError:
        connection.send_error(msg["id"], "storage_unavailable", "Couldn't save the task receipt")
        return
    result = {"receipts": receipts, "prerequisite": inbox.prerequisite() if inbox.visible() else None}
    if inbox.visible() and entry.runtime_data.options.get("room_heating_history"):
        result["morning_investigation"] = True
    if inbox.visible() and inbox.investigations_on():
        result["background_investigations"] = True
    connection.send_result(msg["id"], result)


_LEARNING_SECONDS = 60


def _mind_learning(entry) -> dict[str, Any]:
    """The learning and review measures, worked out at most once a minute however often the page asks."""
    import time

    from .sensor import mind_learning

    rt = entry.runtime_data
    cache = getattr(rt, "_mind_learning_cache", None)
    now = time.monotonic()
    if cache is None or now - cache[0] >= _LEARNING_SECONDS or cache[1] != rt.speech.guest_mode:
        cache = (now, rt.speech.guest_mode, mind_learning(rt))
        rt._mind_learning_cache = cache
    return cache[2]


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/mind/details",
    vol.Optional("snapshot_only"): bool,
})
@page_access
@callback
def ws_mind_details(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Fetch detailed diagnostics without publishing transcripts in sensor updates."""
    from homeassistant.auth.permissions.const import POLICY_READ
    from homeassistant.helpers import entity_registry as er

    entry = _entry(hass)
    if entry is None:
        connection.send_result(msg["id"], {})
        return
    mind_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_mind")
    if not connection.user.is_admin and (not mind_id or not connection.user.permissions.check_entity(mind_id, POLICY_READ)):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "You cannot read the Mind sensor")
        return
    rt = entry.runtime_data
    if msg.get("snapshot_only"):
        snapshot = next((event for event in rt.security_events.recent()
                         if event.get("snapshot") and not event.get("parked")), None)
        connection.send_result(msg["id"], {"security_events": [
            {key: snapshot[key] for key in ("id", "camera", "label", "start", "has_snapshot", "snapshot")}
        ] if snapshot else []})
        return
    from .sensor import mind_authority, mind_reliability, mind_self_test

    details = {
        "security_incidents": rt.incidents.recent(),
        "security_events": rt.security_events.recent(),
        "security_visits": rt.security_events.visits(),
        "security_event_feedback_summary": rt.security_events.feedback_summary(),
        # 1.73: taken off the Mind sensor, which keeps only the totals cards show
        "self_test": mind_self_test(rt),
        "reliability": mind_reliability(rt),
        "cognitive_authority": mind_authority(rt),
        # 1.75: every speaker run timed end to end (counts and timings only)
        "voice_runs": rt.voice_runs.summary() if rt.voice_runs is not None else {},
        # 1.78: each feature's badge (working, quiet, new, a problem, off) with its use and AI jobs this week
        "features": rt.usage.health(rt.ai) if getattr(rt, "usage", None) is not None else {},
    }
    if rt.speech.guest_mode or not connection.user.is_admin:
        connection.send_result(msg["id"], details)
        return
    from .announcement_routing import listing as announcement_rules

    connection.send_result(msg["id"], {**details, **_mind_learning(entry),
        "battery_planning": rt.watchdog.battery_planning() if rt.options.get(CONF_BATTERY_FORECAST, True) else {},
        "dropout_planning": rt.watchdog.dropout_planning() if rt.options.get("offline_cases", True) else {},
        "route_learning_enabled": bool(rt.options.get(CONF_INCIDENTS) and rt.options.get("cognitive_route_learning")),
        "announcement_room_rules": announcement_rules(hass, rt.announcements.items, rt.options),
        "recent_conversations": [rt.conversations.describe(e) for e in rt.conversations.recent(hours=12, limit=5)],
        "speech_deliveries": list(rt.speech.deliveries) if rt.options.get(CONF_SPEECH_DELIVERY_HISTORY, True) else [],
        "voice_timings": rt.ai.voice_timings.describe() if rt.options.get("voice_timing_diagnostics") else [],
        "voice_sessions": rt.sessions.describe(),
        "conversation_diagnostics": rt.sessions.memory.diagnostics(),
        "self_test": rt.selftest.summary(),
        **({"voice_replay": rt.reliability.replay_summary()} if rt.reliability.replay_enabled else {}),
        **({"hybrid_ai": rt.ai.hybrid.report()} if rt.options.get(CONF_HYBRID_AI_ROUTING) else {}),
    })


@websocket_api.websocket_command({vol.Required("type"): "sentient/brain"})
@page_access
@websocket_api.async_response
async def ws_brain(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The Mind tab's HOW I'M LEARNING card: prediction, outcome and independence scores, beliefs, the ledger."""
    entry = _entry(hass)
    brain = getattr(entry.runtime_data, "brain", None) if entry is not None else None
    if brain is None:
        connection.send_result(msg["id"], {"on": False})
        return
    status = await brain.async_status()
    if entry.runtime_data.speech.guest_mode:
        status = {k: v for k, v in status.items() if k not in (
            "situations", "situation_book", "beliefs", "voice", "by_themselves", "trust",
        )}
        status["prediction"] = {k: v for k, v in status["prediction"].items() if k != "surprises"}
    if not connection.user.is_admin or entry.runtime_data.speech.guest_mode:
        status.pop("forward_openings", None)
    if connection.user.is_admin and (rules := getattr(entry.runtime_data, "rules", None)) is not None:
        if (outcomes := rules.outcomes.summary()) is not None:
            status["rule_outcomes"] = outcomes
    warnings = getattr(entry.runtime_data, "warnings", None)
    feedback = getattr(entry.runtime_data, "feedback", None)
    connection.send_result(msg["id"], {"on": True, **status, "warnings": warnings.listing() if warnings is not None else None,
                                       "corrections": feedback.stuck() if feedback is not None else None,
                                       "freedom": entry.runtime_data.freedom.listing() if entry.runtime_data.freedom is not None else [],
                                       "levels": entry.runtime_data.tastes.summary()
                                       if entry.runtime_data.tastes is not None and not entry.runtime_data.speech.guest_mode else [],
                                       "skills": entry.runtime_data.skill_maker.summary()
                                       if entry.runtime_data.skill_maker is not None and not entry.runtime_data.speech.guest_mode else {}})


@websocket_api.websocket_command({vol.Required("type"): "sentient/brain/clear",
                                  vol.Required("what"): vol.In(["ledger", "learning"])})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_brain_clear(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    brain = getattr(entry.runtime_data, "brain", None) if entry is not None else None
    if brain is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient's memory database isn't running")
        return
    await brain.async_clear(msg["what"])
    connection.send_result(msg["id"], {"cleared": msg["what"]})


@websocket_api.websocket_command({vol.Required("type"): "sentient/house_model"})
@page_access
@callback
def ws_house_model(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What the house model has learned (house_model.py), for the Mind page's card."""
    entry = _entry(hass)
    model = getattr(entry.runtime_data, "house_model", None) if entry is not None else None
    if model is None or not model.enabled or entry.runtime_data.speech.guest_mode:
        connection.send_result(msg["id"], {"on": False})
        return
    from .energy import currency

    report = {**model.report(), "symbol": currency(hass)[1]}
    if connection.user.is_admin and entry.runtime_data.options.get(CONF_HOUSE_SCENARIOS):
        from .house_scenario import available, predictions

        report["scenario_inputs"] = available(hass, entry.runtime_data)
        report["predictions"] = predictions(entry.runtime_data)
    connection.send_result(msg["id"], report)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/house/scenario",
    vol.Optional("scenario", default="heating_off"): vol.In(("heating_off", "open_window", "delay_heating", "appliance_overlap")),
    vol.Optional("hours", default=3): vol.All(vol.Coerce(int), vol.Range(min=1, max=8)),
    vol.Optional("delay_minutes"): vol.All(vol.Coerce(int), vol.Range(min=0, max=180)),
    vol.Optional("loss_increase"): vol.All(vol.Coerce(int), vol.Range(min=10, max=200)),
    vol.Optional("room"): vol.All(str, vol.Length(max=80)),
    vol.Optional("loads"): vol.All([vol.All(str, vol.Length(max=100))], vol.Length(min=2, max=2)),
    vol.Optional("record", default=False): bool,
    vol.Optional("prediction"): vol.All(str, vol.Length(min=32, max=32)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_house_scenario(hass, connection, msg):
    from . import house_scenario
    from .request_evidence import privacy_stamp

    entry = _entry(hass)
    rt = entry.runtime_data if entry is not None else None
    if not rt or rt.speech.guest_mode or not rt.house_model.enabled or not rt.options.get(CONF_HOUSE_SCENARIOS):
        connection.send_error(msg["id"], "unavailable", "House scenarios are turned off or private")
        return
    options, stamp = rt.options, privacy_stamp(rt)

    def current():
        return (_entry(hass) is entry and rt.options is options and privacy_stamp(rt) == stamp
                and not rt.speech.guest_mode and connection.user.is_admin and connection.user.is_active)

    if key := msg.get("prediction"):
        error = await house_scenario.observe(hass, rt, key, current)
        if not current():
            connection.send_error(msg["id"], "unavailable", "House scenarios are private")
            return
        result = {"error": error} if error else {}
    else:
        result = house_scenario.simulate(hass, rt, msg)
        if "error" not in result and current():
            rt.usage.hit("house_model")
        if msg["record"] and "error" not in result:
            if not house_scenario.record(hass, rt, result, msg.get("room")):
                result["record_warning"] = "Choose a learned room with one to four available temperature sensors to save a baseline."
    connection.send_result(msg["id"], {**result, "predictions": house_scenario.predictions(rt)})


@websocket_api.websocket_command({vol.Required("type"): "sentient/glance"})
@page_access
@callback
def ws_glance(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Rooms at a glance for the House tab, and the overview's around-the-house numbers."""
    from .glance import rooms, summary

    entry = _entry(hass)
    if entry is None or not entry.runtime_data.options.get(CONF_ROOMS_VIEW, True):
        connection.send_result(msg["id"], {"on": False, "rooms": [], "summary": None})
        return
    rt = entry.runtime_data
    try:
        likely = rt.tracker.best_area()
    except Exception:  # noqa: BLE001 - the tiles still show without the best guess
        likely = None
    sleep = getattr(rt, "sleep", None)
    restless = {r["entity_id"] for r in sleep.never_rests()} if sleep is not None else set()
    rows = rooms(hass, likely, restless, set(rt.options.get(CONF_OUTDOOR_AREAS) or []), rt.tracker.ended)
    connection.send_result(msg["id"], {"on": True, "rooms": rows, "summary": summary(rows)})


@websocket_api.websocket_command({vol.Required("type"): "sentient/day"})
@page_access
@callback
def ws_day(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The overview's THE DAY SO FAR chart: today's timeline counted by the hour."""
    from .glance import day

    entry = _entry(hass)
    if entry is None or not entry.runtime_data.options.get(CONF_DAY_CHART, True):
        connection.send_result(msg["id"], {"on": False})
        return
    now = dt_util.utcnow()
    hours_today = dt_util.as_local(now).hour + 1
    items = entry.runtime_data.timeline.since(hours_today, None, 1000)
    connection.send_result(msg["id"], {"on": True, **day(items, now)})


@websocket_api.websocket_command({vol.Required("type"): "sentient/memory/review"})
@page_access
@callback
def ws_memory_review(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Memories to look at: ones that contradict each other, or say the same thing twice."""
    entry = _entry(hass)
    pairs = entry.runtime_data.memory.review() if entry is not None and not entry.runtime_data.speech.guest_mode else []
    if pairs:
        ids = {m.id for m in _may_list(hass, entry, connection)}
        pairs = [p for p in pairs if set(p["pair"].split("|")) <= ids]
    connection.send_result(msg["id"], {"pairs": pairs})


@websocket_api.websocket_command({vol.Required("type"): "sentient/memory/resolve", vol.Required("pair"): str,
                                  vol.Optional("keep"): vol.Any(str, None)})
@websocket_api.require_admin
@callback
def ws_memory_resolve(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    ok = bool(entry is not None and entry.runtime_data.memory.resolve(msg["pair"], msg.get("keep")))
    connection.send_result(msg["id"], {"ok": ok})


@websocket_api.websocket_command({vol.Required("type"): "sentient/notice/unwatch", vol.Required("entity_id"): str})
@websocket_api.require_admin
@callback
def ws_notice_unwatch(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Stop noticing one thing (from the Mind page's 'I keep deciding this isn't worth saying')."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    options = _current(entry)
    watched = list(options.get(CONF_NOTICE_ENTITIES) or [])
    if msg["entity_id"] in watched:
        watched.remove(msg["entity_id"])
        hass.config_entries.async_update_entry(entry, options={**options, CONF_NOTICE_ENTITIES: watched})
    connection.send_result(msg["id"], {"notice_entities": watched})


@websocket_api.websocket_command({vol.Required("type"): "sentient/inner"})
@page_access
@callback
def ws_inner(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What it's thinking: lessons from corrections, an unusual day, and how well it guesses the next room."""
    entry = _entry(hass)
    if entry is not None and entry.runtime_data.speech.guest_mode:
        connection.send_result(msg["id"], {"learn": False, "day": False, "thoughts_on": False})
        return
    inner = getattr(entry.runtime_data, "inner", None) if entry is not None else None
    out = dict(inner.summary()) if inner is not None else {"learn": False, "day": False, "thoughts_on": False}
    if entry is not None and entry.runtime_data.options.get(CONF_KNOWLEDGE, True):
        from .glance import knows

        try:
            out["knows"] = knows(entry.runtime_data)
        except Exception:  # noqa: BLE001 - the rest of the Mind tab still loads
            _LOGGER.debug("Sentient couldn't sum up what it knows", exc_info=True)
            out["knows"] = []
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({vol.Required("type"): "sentient/inner/dismiss", vol.Required("key"): str})
@websocket_api.require_admin
@callback
def ws_inner_dismiss(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    inner = getattr(entry.runtime_data, "inner", None) if entry is not None else None
    connection.send_result(msg["id"], {"ok": bool(inner and inner.dismiss(msg["key"]))})


@websocket_api.websocket_command({vol.Required("type"): "sentient/cameras"})
@page_access
@callback
def ws_cameras(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The real cameras (not sub-streams, screenshots or a tablet's own camera), with today's detections."""
    from .cameras import cameras as house_cameras, hidden as hidden_cameras

    entry = _entry(hass)
    if entry is None:
        connection.send_result(msg["id"], {"cameras": [], "hidden": 0})
        return
    options = entry.runtime_data.options
    incidents = getattr(entry.runtime_data, "incidents", None)
    start = dt_util.start_of_local_day()
    seen: dict[str, int] = {}
    for item in getattr(incidents, "items", []) if incidents is not None else []:
        for ev in item.get("evidence", []):
            when = dt_util.parse_datetime(ev.get("time") or "")
            if ev.get("kind") == "event" and when is not None and when >= start:
                seen[ev["source"]] = seen.get(ev["source"], 0) + 1
    rows = [{"entity_id": st.entity_id, "name": st.name, "state": st.state, "today": seen.get(st.entity_id, 0)}
            for st in house_cameras(hass, options)]
    result = {"cameras": rows, "hidden": len(hidden_cameras(hass, options))}
    if options.get(CONF_LOCAL_VISUAL_STATES) and not entry.runtime_data.speech.guest_mode:
        from homeassistant.auth.permissions.const import POLICY_READ

        from .visual_states import list_states

        result["visual_states"] = list_states(hass, entry.runtime_data,
            lambda entity: connection.user.permissions.check_entity(entity, POLICY_READ))
    if options.get(CONF_VISUAL_EVIDENCE_SEARCH) and connection.user.is_admin and not entry.runtime_data.speech.guest_mode:
        from .visual_search import cameras

        result["visual_search"] = cameras(hass, entry.runtime_data, connection.user)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/visual_states/review",
    vol.Required("source"): vol.All(str, vol.Length(max=64)),
    vol.Required("observation"): vol.All(str, vol.Length(max=48)),
    vol.Required("actual"): vol.In(("open", "closed", "out", "in", "present", "absent")),
})
@websocket_api.require_admin
@callback
def ws_visual_review(hass, connection, msg):
    from homeassistant.auth.permissions.const import POLICY_READ

    from .visual_states import list_states, review

    entry = _entry(hass)

    def allowed(entity):
        return connection.user.permissions.check_entity(entity, POLICY_READ)

    if not entry or not review(hass, entry.runtime_data, allowed, msg["source"], msg["observation"], msg["actual"]):
        connection.send_error(msg["id"], "unavailable", "That visual observation cannot be reviewed")
        return
    connection.send_result(msg["id"], list_states(hass, entry.runtime_data, allowed))


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/visual_evidence/search",
    vol.Required("camera"): cv.entity_id,
    vol.Required("object"): vol.In(("package", "bicycle", "car", "cat", "dog", "truck")),
    vol.Optional("scene"): vol.All(str, vol.Length(min=1, max=160)),
    vol.Optional("hours", default=24): vol.All(vol.Coerce(int), vol.Range(min=1, max=72)),
    vol.Optional("event"): vol.All(str, vol.Length(max=160)),
    vol.Optional("observed_at"): vol.All(str, vol.Length(max=48)),
    vol.Optional("proof"): vol.All(str, vol.Length(min=1, max=80)),
    vol.Optional("confirmed", default=False): bool,
    vol.Optional("ios", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_visual_search(hass, connection, msg):
    from .visual_search import async_read

    entry = _entry(hass)
    if not entry or entry.runtime_data.speech.guest_mode:
        connection.send_error(msg["id"], "unavailable", "Visual search is unavailable")
        return
    rt = entry.runtime_data
    result = await async_read(hass, rt, connection.user, msg, lambda: _entry(hass) is entry and entry.runtime_data is rt)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/heating"})
@page_access
@callback
def ws_heating(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The heating zones now, what has been learned about them, and the heating schedule — for the House tab."""
    from .heating_schedule import bounds, describe, enabled, night_temp

    entry = _entry(hass)
    if entry is None:
        connection.send_result(msg["id"], {"zones": [], "schedule_on": False, "schedules": []})
        return
    rt = entry.runtime_data
    report = rt.heating.report()
    zones = []
    for eid, plan in zip(rt.heating.entities, report["zones"]):
        st = hass.states.get(eid)
        zones.append({"entity_id": eid, "name": plan["name"], "state": st.state if st else "unavailable",
                      "now": plan.get("now"), "target": st.attributes.get("temperature") if st else None,
                      "action": st.attributes.get("hvac_action") if st else None,
                      "warms_per_hour": plan.get("warms_per_hour"), "comfortable_at": plan.get("comfortable_at")})
    schedules = []
    for item in rt.lists["alarms"].listing():
        if not item.get("heating"):
            continue
        nxt = next((a["next"] for a in rt.alarms.listing() if a["id"] == item["id"]), None)
        schedules.append({"id": item["id"], "name": item["name"], "time": str(item.get("time"))[:5], "days": item.get("days") or [],
                          "enabled": item.get("enabled", True), "entity_id": item["heating"].get("entity_id"),
                          "temperature": item["heating"].get("temperature"), "what": describe(hass, item["heating"]), "next": nxt})
    schedules.sort(key=lambda x: x["time"])
    from .heating_schedule import next_change, programme_conflict, wanted_on

    progs = rt.heat_prog.programmes() if getattr(rt, "heat_prog", None) is not None else []
    now = dt_util.now()
    for z in zones:
        p = wanted_on(progs, z["entity_id"], now) if enabled(rt.options) else None
        z["scheduled"] = {"on": True, "until": p["off"], "temp": p["temp"]} if p else {"on": False}
    from .heating_schedule import suggest

    suggested = [] if progs else suggest(list(rt.heating.entities), dict(rt.heating.wake or {}), dict(rt.heating.zones or {}), hass)
    connection.send_result(msg["id"], {
        "suggested": suggested,
        "programmes": sorted(progs, key=lambda p: p["name"].lower()),
        "conflicts": {p["id"]: why for p in progs if (why := programme_conflict(p, progs))},
        "next": ({**nxt, "night": night_temp(rt.options, hass)} if (nxt := next_change(progs, now)) else None) if enabled(rt.options) else None,
        "zones": zones, "warming_now": report["warming_now"], "usually_up": report["usually_up"], "warm_by": report["warm_by"],
        "schedule_on": enabled(rt.options), "scenario_mode": bool(rt.options.get(CONF_HEATING_SCENARIOS)), "schedules": schedules, "min": bounds(hass)[0], "max": bounds(hass)[1],
        "night": night_temp(rt.options, hass),
        "graph": bool(rt.options.get(CONF_HEATING_GRAPH, True)),
        "ran": dict(getattr(rt.heat_prog, "ran", {}) or {}) if getattr(rt, "heat_prog", None) is not None else {},
        "ticking": getattr(rt.heat_prog, "last_tick", None) if getattr(rt, "heat_prog", None) is not None else None,
        "admin": connection.user.is_admin,
        # the energy comparison button only once a heating kWh meter and a date are chosen
        "energy_comparison": bool(rt.options.get("heating_energy_sensor") and rt.options.get("heating_measurement_date")),
        "task_inbox": bool(connection.user.is_admin and not rt.speech.guest_mode and rt.options.get(CONF_TASK_INBOX)),
    })


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/heating/save",
    vol.Optional("item_id"): str,
    vol.Required("entity_id"): str,
    vol.Required("time"): str,
    vol.Optional("days", default=[]): [vol.In(["mon", "tue", "wed", "thu", "fri", "sat", "sun"])],
    vol.Optional("temperature"): vol.Any(None, vol.Coerce(float)),
    vol.Optional("enabled", default=True): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_heating_save(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .heating_schedule import describe, enabled, heating_actions

    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d(:00)?", msg["time"]):
        connection.send_error(msg["id"], "invalid", "That isn't a time")
        return
    spec = {"entity_id": msg["entity_id"], "temperature": msg.get("temperature")}
    at = msg["time"][:5]
    days = [d for d in ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] if d in msg["days"]]
    alarms = rt.lists["alarms"]
    async with alarms.write_lock:
        if not enabled(rt.options):
            connection.send_error(msg["id"], "off", "Heating schedules are switched off in Settings → Heating")
            return
        actions, why = heating_actions(hass, rt.options, spec)
        if why:
            connection.send_error(msg["id"], "invalid", why)
            return
        item = {"name": f"Heating: {describe(hass, spec)} at {at}", "time": f"{at}:00", "days": days,
                "enabled": msg["enabled"], "silent": True, "made_by": "page", "heating": spec, "actions": actions}
        if item_id := msg.get("item_id"):
            if not alarms.items.get(item_id, {}).get("heating"):
                connection.send_error(msg["id"], "not_found", "That heating time is gone")
                return
            item["id"] = item_id
        try:
            await alarms.async_commit(lambda: alarms.upsert(item))
        except OSError:
            connection.send_error(msg["id"], "storage_error", "The schedule could not be saved.")
            return
    connection.send_result(msg["id"], {"saved": item["name"]})


@websocket_api.websocket_command({vol.Required("type"): "sentient/clips"})
@page_access
@callback
def ws_clips(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The clips watched as they happened (newest first) — for the Sentient page."""
    entry = _entry(hass)
    cw = getattr(entry.runtime_data, "clipwatch", None) if entry else None
    if cw is None:
        connection.send_result(msg["id"], {"on": False, "items": []})
        return
    connection.send_result(msg["id"], {"on": cw.enabled, "via": cw.via, "skipped": cw.skipped,
                                       "items": cw.page_items()})


def _current(entry) -> dict[str, Any]:
    return {**entry.data, **entry.options}


def _entry(hass: HomeAssistant):
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0] if entries else None


def _with_defaults(current: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for key, (marker, _sel) in _all_fields().items():
        if key in current and current[key] is not None:
            data[key] = current[key]
        elif marker.default is not vol.UNDEFINED:
            data[key] = marker.default()
    if current.get(CONF_MEMORY_MIN_SCORE) is None:
        data[CONF_MEMORY_MIN_SCORE] = default_memory_min_score(current)
    return data


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/proposal", vol.Required("proposal"): str, vol.Required("accept"): bool}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_proposal(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Yes or no to a suggestion: a settings change from the self-check, or one of the thinker's or self-repair's ideas
    (nothing changes without a yes)."""
    entry = _entry(hass)
    if entry is None or getattr(entry.runtime_data, "proposals", None) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    ideas = getattr(entry.runtime_data, "ideas", None)
    if ideas is not None and any(i["id"] == msg["proposal"] for i in ideas.open):
        result = await ideas.async_answer(msg["proposal"], msg["accept"])
    else:
        result = entry.runtime_data.proposals.answer(msg["proposal"], msg["accept"])
    if "error" in result:
        connection.send_error(msg["id"], "gone", result["error"])
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/privacy", vol.Optional("days", default=7): vol.All(vol.Coerce(float), vol.Range(min=1, max=14))})
@websocket_api.require_admin
@callback
def ws_privacy(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What has left the house, by feature (metadata only)."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], entry.runtime_data.ai.sent_summary(msg["days"]))


@websocket_api.websocket_command({vol.Required("type"): "sentient/privacy/forget", vol.Optional("hours", default=48): vol.All(vol.Coerce(float), vol.Range(min=1, max=168))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_privacy_forget(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Forget everything Sentient kept from the last few hours."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .privacy import async_forget_recent

    connection.send_result(msg["id"], {"forgot": await async_forget_recent(entry.runtime_data, msg["hours"]), "hours": msg["hours"]})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/security/route_review",
    vol.Required("action"): vol.In(["scan", "confirm", "reject", "correct", "undo", "clear"]),
    vol.Optional("id_or_token"): vol.All(str, vol.Length(max=128)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_route_review(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    result = await rt.incidents.routes.command(hass, rt, connection.user.id, msg["action"], msg.get("id_or_token"))
    if result.get("error"):
        connection.send_error(msg["id"], "not_available", result["error"])
    else:
        connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/security/incident/review",
    vol.Required("incident_id"): str,
    vol.Required("outcome"): vol.In(["household", "visitor", "concerning", "false_detection", "unresolved", "clear"]),
})
@websocket_api.require_admin
@callback
def ws_incident_review(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    if rt.speech.guest_mode:
        connection.send_error(msg["id"], "private", "Review unavailable in guest mode")
        return
    result = rt.incidents.review(msg["incident_id"], msg["outcome"])
    if result.get("error"):
        connection.send_error(msg["id"], "invalid", result["error"])
        return
    events = getattr(rt, "security_events", None)
    if events is not None:
        result = {**result, "events_marked": events.from_incident_review(rt.incidents, msg["incident_id"], msg["outcome"])}
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/security/event/feedback",
                                  vol.Required("event_id"): str, vol.Required("value"): vol.In(FEEDBACK),
                                  vol.Optional("event_ids"): vol.All([str], vol.Length(max=50))})
@websocket_api.require_admin
@callback
def ws_security_event_feedback(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    result = entry.runtime_data.security_events.feedback(msg["event_id"], msg["value"], msg.get("event_ids") or ())
    if result.get("error"):
        connection.send_error(msg["id"], "not_available", result["error"])
    else:
        connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/sleep/forget"})
@websocket_api.require_admin
@callback
def ws_sleep_forget(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Forget the learned bedtimes and getting-up times; it starts learning again tonight."""
    entry = _entry(hass)
    if entry is None or getattr(entry.runtime_data, "sleep", None) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    dropped = entry.runtime_data.sleep.forget_nights()
    entry.runtime_data.timeline.add("mind", "Forgot the learned bedtimes", f"{dropped} nights; learning again from tonight")
    connection.send_result(msg["id"], {"forgotten": dropped})


@websocket_api.websocket_command({vol.Required("type"): "sentient/writeups"})
@websocket_api.require_admin
@callback
def ws_writeups(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Faults written up with their evidence and a suggested change (writeups.py)."""
    entry = _entry(hass)
    writeups = getattr(entry.runtime_data, "writeups", None) if entry is not None else None
    connection.send_result(msg["id"], {"on": bool(writeups and writeups.enabled),
                                       "items": writeups.listing() if writeups and writeups.enabled else []})


@websocket_api.websocket_command({vol.Required("type"): "sentient/writeups/dismiss", vol.Required("item"): vol.All(str, vol.Length(max=40))})
@websocket_api.require_admin
@callback
def ws_writeups_dismiss(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    writeups = getattr(entry.runtime_data, "writeups", None) if entry is not None else None
    if (writeups is None or not writeups.enabled or entry.runtime_data.speech.guest_mode
            or not entry.runtime_data.reliability.enabled or not writeups.dismiss(msg["item"])):
        connection.send_error(msg["id"], "not_found", "That write-up has gone")
        return
    connection.send_result(msg["id"], {"dismissed": True})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/reliability/review",
    vol.Required("case"): vol.All(str, vol.Length(max=40)),
    vol.Required("verdict"): vol.In(("confirmed", "false_alarm")),
})
@websocket_api.require_admin
@callback
def ws_reliability_review(hass, connection, msg):
    entry = _entry(hass)
    rt = entry.runtime_data if entry is not None else None
    if not rt or rt.speech.guest_mode or not rt.reliability.review_case(msg["case"], msg["verdict"]):
        connection.send_error(msg["id"], "unavailable", "This voice case is unavailable")
        return
    connection.send_result(msg["id"], rt.reliability.replay_summary())


@websocket_api.websocket_command({vol.Required("type"): "sentient/reliability/clear"})
@websocket_api.require_admin
@callback
def ws_reliability_clear(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Forget the voice's noted mistakes (the reliability log on the Mind page)."""
    entry = _entry(hass)
    if entry is None or getattr(entry.runtime_data, "reliability", None) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    entry.runtime_data.reliability.clear()
    if entry.runtime_data.writeups is not None:
        entry.runtime_data.writeups.clear()  # they quote the same turns
    connection.send_result(msg["id"], {"cleared": True})


@websocket_api.websocket_command({vol.Required("type"): "sentient/security/zone/hide",
                                  vol.Required("camera"): vol.All(str, vol.Length(min=1, max=160)),
                                  vol.Required("zone"): vol.All(str, vol.Length(min=1, max=100)),
                                  vol.Optional("hide", default=True): bool})
@websocket_api.require_admin
@callback
def ws_security_zone_hide(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Stop listing movement that's only in one zone of a camera (or list it again). Frigate isn't changed."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    if "/" in msg["camera"]:
        connection.send_error(msg["id"], "invalid", "Not a camera name")
        return
    key = f"{msg['camera'].removeprefix('camera.')}/{msg['zone']}"
    options = {**entry.data, **entry.options}
    hidden = [z for z in options.get(CONF_HIDDEN_ZONES) or [] if isinstance(z, str) and z != key]
    if msg["hide"]:
        hidden.append(key)
    hass.config_entries.async_update_entry(entry, options={**options, CONF_HIDDEN_ZONES: hidden[-50:]})
    connection.send_result(msg["id"], {"hidden": hidden[-50:], "detector_settings_changed": False})


@websocket_api.websocket_command({vol.Required("type"): "sentient/pages"})
@callback
def ws_pages(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Which page files are being served, for an open page to compare with the ones it started with (sentient-fresh.js)."""
    entry, pages = _entry(hass), hass.data.get(DOMAIN, {}).get("pages")
    if entry is None or not pages or hass.state is not CoreState.running:
        connection.send_result(msg["id"], {"wait": True})  # still starting: ask again
    else:
        connection.send_result(msg["id"], {"on": bool(_current(entry).get(CONF_FRESH_PAGES, True)), "pages": pages})


_SCREEN_NAMES = vol.All([vol.All(str, vol.Length(max=100))], vol.Length(max=5))


@websocket_api.websocket_command({vol.Required("type"): "sentient/show/subscribe", vol.Required("names"): _SCREEN_NAMES,
                                  vol.Required("ids"): _SCREEN_NAMES, vol.Required("wall"): bool, vol.Required("visible"): bool})
@callback
def ws_show_subscribe(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """A page that can show what Sentient is saying (sentient-show.js), and which device it's open on."""
    from .show_answers import connect

    connect(hass, connection, msg)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): "sentient/show/seen", vol.Required("visible"): bool,
                                  vol.Required("touch"): bool})
@callback
def ws_show_seen(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .show_answers import seen

    seen(hass, connection, msg["visible"], msg["touch"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): "sentient/whats_new"})
@page_access
@callback
def ws_whats_new(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None or getattr(entry.runtime_data, "whats_new", None) is None:
        connection.send_result(msg["id"], {"releases": []})
        return
    connection.send_result(msg["id"], entry.runtime_data.whats_new.listing())


@websocket_api.websocket_command({vol.Required("type"): "sentient/whats_new/seen"})
@websocket_api.require_admin
@callback
def ws_whats_new_seen(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is not None and getattr(entry.runtime_data, "whats_new", None) is not None:
        entry.runtime_data.whats_new.mark_seen()
    connection.send_result(msg["id"], {"seen": True})


@websocket_api.websocket_command({vol.Required("type"): "sentient/export/readable"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_export_readable(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Memories, routines, lists and settings as readable text (secrets and addresses left out)."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .readable import async_labels, build

    text = build(hass, entry.runtime_data, entry.title, await async_labels(hass))
    connection.send_result(msg["id"], {"text": text})


@websocket_api.websocket_command({vol.Required("type"): "sentient/usage"})
@websocket_api.require_admin
@callback
def ws_usage(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Which optional features are used this month, on but never used, or off."""
    entry = _entry(hass)
    if entry is None or getattr(entry.runtime_data, "usage", None) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], entry.runtime_data.usage.report())


@callback
def async_register(hass: HomeAssistant) -> None:
    from .account_memory import ws_account_memory, ws_shared_memory

    websocket_api.async_register_command(hass, ws_account_memory)
    websocket_api.async_register_command(hass, ws_shared_memory)
    for command in (ws_people, ws_people_save, ws_people_delete, ws_people_memory):
        websocket_api.async_register_command(hass, command)
    websocket_api.async_register_command(hass, ws_dashboard)
    websocket_api.async_register_command(hass, ws_dashboard_save_groups)
    websocket_api.async_register_command(hass, ws_dashboard_save_tiles)
    websocket_api.async_register_command(hass, ws_dashboard_save_house)
    websocket_api.async_register_command(hass, ws_dashboard_house_history)
    websocket_api.async_register_command(hass, ws_incident_review)
    websocket_api.async_register_command(hass, ws_route_review)
    websocket_api.async_register_command(hass, ws_security_event_feedback)
    websocket_api.async_register_command(hass, ws_security_zone_hide)
    websocket_api.async_register_command(hass, ws_reliability_clear)
    websocket_api.async_register_command(hass, ws_reliability_review)
    websocket_api.async_register_command(hass, ws_sleep_forget)
    websocket_api.async_register_command(hass, ws_games)
    websocket_api.async_register_command(hass, ws_health_ignore)
    websocket_api.async_register_command(hass, ws_health_dismiss)
    websocket_api.async_register_command(hass, ws_voice_prompt)
    websocket_api.async_register_command(hass, ws_games_edit)
    websocket_api.async_register_command(hass, ws_proposal)
    websocket_api.async_register_command(hass, ws_usage)
    websocket_api.async_register_command(hass, ws_export_readable)
    websocket_api.async_register_command(hass, ws_pages)
    websocket_api.async_register_command(hass, ws_show_subscribe)
    websocket_api.async_register_command(hass, ws_show_seen)
    websocket_api.async_register_command(hass, ws_whats_new)
    websocket_api.async_register_command(hass, ws_whats_new_seen)
    websocket_api.async_register_command(hass, ws_privacy)
    websocket_api.async_register_command(hass, ws_privacy_forget)
    websocket_api.async_register_command(hass, ws_voice_check)
    websocket_api.async_register_command(hass, ws_update_check)
    websocket_api.async_register_command(hass, ws_get_settings)
    websocket_api.async_register_command(hass, ws_clips)
    websocket_api.async_register_command(hass, ws_heating)
    websocket_api.async_register_command(hass, ws_heating_energy_comparison)
    websocket_api.async_register_command(hass, ws_task_inbox)
    websocket_api.async_register_command(hass, ws_ai_routing_calibrate)
    websocket_api.async_register_command(hass, ws_ai_background_review)
    websocket_api.async_register_command(hass, ws_replay_export)
    websocket_api.async_register_command(hass, ws_heating_save)
    websocket_api.async_register_command(hass, ws_cameras)
    websocket_api.async_register_command(hass, ws_visual_review)
    websocket_api.async_register_command(hass, ws_visual_search)
    websocket_api.async_register_command(hass, ws_inner)
    websocket_api.async_register_command(hass, ws_notice_unwatch)
    websocket_api.async_register_command(hass, ws_memory_review)
    websocket_api.async_register_command(hass, ws_house_model)
    websocket_api.async_register_command(hass, ws_house_scenario)
    websocket_api.async_register_command(hass, ws_house_occupancy)
    websocket_api.async_register_command(hass, ws_memory_resolve)
    websocket_api.async_register_command(hass, ws_today)
    websocket_api.async_register_command(hass, ws_glance)
    websocket_api.async_register_command(hass, ws_mind_details)
    websocket_api.async_register_command(hass, ws_brain)
    websocket_api.async_register_command(hass, ws_health_disable_copy)
    websocket_api.async_register_command(hass, ws_brain_clear)
    websocket_api.async_register_command(hass, ws_day)
    websocket_api.async_register_command(hass, ws_heating_programme_save)
    websocket_api.async_register_command(hass, ws_heating_programme_delete)
    websocket_api.async_register_command(hass, ws_inner_dismiss)
    websocket_api.async_register_command(hass, ws_thumb)
    websocket_api.async_register_command(hass, ws_style)
    websocket_api.async_register_command(hass, ws_backups)
    websocket_api.async_register_command(hass, ws_backup_restore)
    websocket_api.async_register_command(hass, ws_backup_save)
    from .wizard import async_register as _wizard

    _wizard(hass)
    from .suggestions import async_register as _suggestions

    _suggestions(hass)
    websocket_api.async_register_command(hass, ws_layout)
    websocket_api.async_register_command(hass, ws_save_settings)
    websocket_api.async_register_command(hass, ws_settings_history)
    websocket_api.async_register_command(hass, ws_settings_undo)
    websocket_api.async_register_command(hass, ws_update_memory)
    websocket_api.async_register_command(hass, ws_list_memories)
    websocket_api.async_register_command(hass, ws_writeups)
    websocket_api.async_register_command(hass, ws_writeups_dismiss)
    websocket_api.async_register_command(hass, ws_list_spots)
    websocket_api.async_register_command(hass, ws_spot_picture)
    websocket_api.async_register_command(hass, ws_learn_spot)
    websocket_api.async_register_command(hass, ws_set_spot)
    websocket_api.async_register_command(hass, ws_spot_aliases)
    websocket_api.async_register_command(hass, ws_forget_spot)
    websocket_api.async_register_command(hass, ws_look)
    websocket_api.async_register_command(hass, ws_ask_spot)
    websocket_api.async_register_command(hass, ws_motion_list)
    websocket_api.async_register_command(hass, ws_timeline)
    websocket_api.async_register_command(hass, ws_timeline_context)
    websocket_api.async_register_command(hass, ws_digest)
    websocket_api.async_register_command(hass, ws_mutes)
    websocket_api.async_register_command(hass, ws_insights)
    websocket_api.async_register_command(hass, ws_items)
    websocket_api.async_register_command(hass, ws_items_save)
    websocket_api.async_register_command(hass, ws_items_delete)
    websocket_api.async_register_command(hass, ws_items_test)
    websocket_api.async_register_command(hass, ws_announcement_room_preview)
    websocket_api.async_register_command(hass, ws_weekly)
    websocket_api.async_register_command(hass, ws_shortcuts)
    websocket_api.async_register_command(hass, ws_shortcut_save)
    websocket_api.async_register_command(hass, ws_shortcut_delete)
    websocket_api.async_register_command(hass, ws_teach)
    websocket_api.async_register_command(hass, ws_export)
    websocket_api.async_register_command(hass, ws_energy)
    websocket_api.async_register_command(hass, ws_meters)
    websocket_api.async_register_command(hass, ws_security)
    websocket_api.async_register_command(hass, ws_frigate_health)
    websocket_api.async_register_command(hass, ws_frigate_labels)
    websocket_api.async_register_command(hass, ws_house_extras)
    websocket_api.async_register_command(hass, ws_house_note)
    websocket_api.async_register_command(hass, ws_house_note_remove)
    websocket_api.async_register_command(hass, ws_house_say)
    websocket_api.async_register_command(hass, ws_house_why)
    websocket_api.async_register_command(hass, ws_house_story)
    websocket_api.async_register_command(hass, ws_house_voice)
    websocket_api.async_register_command(hass, ws_house_people)
    websocket_api.async_register_command(hass, ws_critical_test)
    websocket_api.async_register_command(hass, ws_reading_try)
    websocket_api.async_register_command(hass, ws_reading_stop)
    websocket_api.async_register_command(hass, ws_doctor)
    websocket_api.async_register_command(hass, ws_capability_map)
    websocket_api.async_register_command(hass, ws_doctor_speakers)
    websocket_api.async_register_command(hass, ws_import)
    websocket_api.async_register_command(hass, ws_motion_save)
    websocket_api.async_register_command(hass, ws_motion_delete)
    websocket_api.async_register_command(hass, ws_motion_night)
    websocket_api.async_register_command(hass, ws_voice_id)
    websocket_api.async_register_command(hass, ws_voice_enrol)
    websocket_api.async_register_command(hass, ws_voice_enrol_cancel)
    websocket_api.async_register_command(hass, ws_voice_details)
    websocket_api.async_register_command(hass, ws_voice_threshold)


async def _labels(hass: HomeAssistant, lang: str) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Field labels, helper lines and dropdown texts from the translations."""
    options = await async_get_translations(hass, lang, "options", {DOMAIN})
    selectors = await async_get_translations(hass, lang, "selector", {DOMAIN})
    prefix = f"component.{DOMAIN}.options.step."
    labels: dict[str, str] = {}
    helpers: dict[str, str] = {}
    for step in ("settings", "briefing"):
        for key in _all_fields():
            if (label := options.get(f"{prefix}{step}.data.{key}")) and key not in labels:
                labels[key] = label
            if (helper := options.get(f"{prefix}{step}.data_description.{key}")) and key not in helpers:
                helpers[key] = helper
    # "chattiness.options.quiet" -> "Quiet", for the form's dropdowns
    texts = {k.removeprefix(f"component.{DOMAIN}.selector."): v for k, v in selectors.items()}
    return labels, helpers, texts


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/house/occupancy",
    vol.Optional("area"): vol.All(str, vol.Length(max=255)),
})
@page_access
@callback
def ws_house_occupancy(hass, connection, msg):
    from homeassistant.auth.permissions.const import POLICY_READ

    from .spatial_occupancy import snapshot

    entry = _entry(hass)
    user = connection.user
    if entry is None or not user.is_active:
        connection.send_result(msg["id"], {"enabled": False})
        return
    connection.send_result(msg["id"], snapshot(
        hass, entry.runtime_data, lambda entity: user.permissions.check_entity(entity, POLICY_READ),
        area_id=msg.get("area"),
    ))


@websocket_api.websocket_command({vol.Required("type"): "sentient/house/extras"})
@page_access
@callback
def ws_house_extras(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The jobs that are due, and what each routine would change, for the 3D house."""
    from homeassistant.auth.permissions.const import POLICY_READ

    from .house_extras import extras

    entry = _entry(hass)
    if entry is None or not _current(entry).get(CONF_DASHBOARD_HOUSE):
        connection.send_result(msg["id"], {})
        return
    connection.send_result(msg["id"], extras(
        hass, entry.runtime_data, lambda entity: connection.user.permissions.check_entity(entity, POLICY_READ)))


def _house_notes(hass: HomeAssistant, connection, msg: dict[str, Any]):
    from .house_extras import wanted

    entry = _entry(hass)
    if (entry is None or not _current(entry).get(CONF_DASHBOARD_HOUSE) or not wanted(_current(entry), "notes")
            or entry.runtime_data.speech.guest_mode):
        connection.send_error(msg["id"], "not_enabled", "Pinned notes are turned off.")
        return None
    return entry.runtime_data


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/house/note",
    vol.Required("text"): vol.All(str, str.strip, vol.Length(min=1, max=200)),
    vol.Required("room"): vol.All(str, vol.Length(min=1, max=40)),
    vol.Optional("area"): vol.All(str, vol.Length(max=255)),
})
@page_access
@callback
def ws_house_note(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .house_extras import pin

    if (rt := _house_notes(hass, connection, msg)) is None:
        return
    try:
        connection.send_result(msg["id"], {"note": pin(rt, msg["text"], msg["room"], msg.get("area"))})
    except ValueError as err:
        connection.send_error(msg["id"], "not_kept", str(err))


@websocket_api.websocket_command({vol.Required("type"): "sentient/house/note/remove", vol.Required("note"): vol.All(str, vol.Length(max=40))})
@page_access
@callback
def ws_house_note_remove(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .house_extras import unpin

    if (rt := _house_notes(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], {"removed": unpin(rt, msg["note"])})


def _room_speech_permitted(connection) -> Callable[[str], bool]:
    from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ

    return lambda entity: all(connection.user.permissions.check_entity(entity, policy)
                              for policy in (POLICY_READ, POLICY_CONTROL))


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/house/say",
    vol.Required("area"): vol.All(str, vol.Length(min=1, max=255)),
    vol.Required("text"): vol.All(str, str.strip, vol.Length(min=1, max=300)),
})
@page_access
@websocket_api.async_response
async def ws_house_say(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Say one message in the selected real area, never another room."""
    from homeassistant.helpers import area_registry as ar
    from .house_extras import room_speech_candidates, wanted

    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    area = msg["area"]
    permitted = _room_speech_permitted(connection)

    def enabled():
        return (entry is _entry(hass) and _current(entry).get(CONF_DASHBOARD)
                and (connection.user.is_admin or not _current(entry).get(CONF_PAGE_ADMIN_ONLY))
                and _current(entry).get(CONF_DASHBOARD_HOUSE) and wanted(_current(entry), "talk")
                and not rt.speech.guest_mode and ar.async_get(hass).async_get_area(area) is not None
                and area not in (_current(entry).get(CONF_OUTDOOR_AREAS) or []))

    if not enabled():
        connection.send_error(msg["id"], "not_enabled", "Room speech is unavailable")
        return

    def candidates():
        return room_speech_candidates(hass, rt, permitted, area=area, live=True) if enabled() else []

    targets = candidates()
    if not targets:
        connection.send_result(msg["id"], {"spoken": False, "reason": "no_speaker", "speakers": []})
        return
    target = targets[0]
    result = await rt.speech.async_say(msg["text"], "urgent", [target], source="service",
                                       strict_targets=True, speaker_allowed=lambda eid: eid in candidates())
    # A service receipt is not audible playback; return only what the page
    # needs and never echo household text or private errors.
    connection.send_result(msg["id"], {"spoken": result.spoken and target in result.speakers,
                                      "reason": result.reason, "speakers": [target] if target in result.speakers else []})


def _house_story(hass: HomeAssistant, connection, msg: dict[str, Any], part: str):
    """The records behind one part of the 3D house, or None once it has been said why not."""
    from .house_extras import wanted

    entry = _entry(hass)
    if entry is None or not _current(entry).get(CONF_DASHBOARD_HOUSE) or not wanted(_current(entry), part):
        connection.send_error(msg["id"], "not_enabled", "That part of the 3D house is turned off.")
        return None
    if entry.runtime_data.speech.guest_mode:
        connection.send_error(msg["id"], "guests", "Not shown while guests are here.")
        return None
    return entry.runtime_data.story


def _readable(connection) -> Callable[[str], bool]:
    from homeassistant.auth.permissions.const import POLICY_READ

    return lambda entity: connection.user.permissions.check_entity(entity, POLICY_READ)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/house/why", vol.Optional("entity"): vol.All(str, vol.Length(max=255)),
    vol.Optional("at"): vol.All(str, vol.Length(max=40)), vol.Optional("said"): vol.All(str, vol.Length(max=40)),
})
@page_access
@websocket_api.async_response
async def ws_house_why(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What was seen, what was done about it and why, for one line that was said or one sensor or camera."""
    if (story := _house_story(hass, connection, msg, "why")) is None:
        return
    can_read, entity = _readable(connection), msg.get("entity")
    if entity and not can_read(entity):
        connection.send_error(msg["id"], "unauthorized", "You can't see that device.")
        return
    at = dt_util.parse_datetime(msg.get("at") or "")
    connection.send_result(msg["id"], await story.why(
        can_read, entity=entity, at=dt_util.as_utc(at) if at else None, said=msg.get("said")))


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/house/story", vol.Optional("period"): vol.All(str, vol.Length(max=20)), vol.Optional("words", default=False): bool,
})
@page_access
@websocket_api.async_response
async def ws_house_story(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What happened, for the 3D house to play back. words: told by the AI, where it can be."""
    from homeassistant.auth.permissions.const import POLICY_READ

    from .house_extras import wanted

    if (story := _house_story(hass, connection, msg, "story")) is None:
        return

    def access() -> bool:
        entry = _entry(hass)
        if entry is None or entry.runtime_data.story is not story or not connection.user.is_active:
            return False
        options = _current(entry)
        return (bool(options.get(CONF_DASHBOARD_HOUSE)) and wanted(options, "story")
                and (connection.user.is_admin or not options.get(CONF_PAGE_ADMIN_ONLY)))

    result = await story.story(_readable(connection), msg.get("period"), msg["words"], access=access,
                               allow_opaque=lambda: connection.user.permissions.access_all_entities(POLICY_READ))
    if result is None:
        connection.send_error(msg["id"], "stale_story", "The story changed. Please open it again.")
        return
    connection.send_result(msg["id"], {**result, "quiet": story.quiet()})


@websocket_api.websocket_command({vol.Required("type"): "sentient/house/voice", vol.Required("text"): vol.All(str, str.strip, vol.Length(min=1, max=600))})
@page_access
@websocket_api.async_response
async def ws_house_voice(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """One line of the story as sound, for the screen that shows it to play itself."""
    if (story := _house_story(hass, connection, msg, "story")) is not None:
        connection.send_result(msg["id"], {"url": await story.voice(msg["text"])})


@websocket_api.websocket_command({vol.Required("type"): "sentient/house/people"})
@page_access
@callback
def ws_house_people(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Where in each camera's picture somebody is, as it changes, for as long as the house view is open."""
    from .live_people import switched_on

    entry = _entry(hass)
    if entry is None or not switched_on(_current(entry)):
        connection.send_error(msg["id"], "not_enabled", "That part of the 3D house is turned off.")
        return
    connection.send_result(msg["id"])
    connection.subscriptions[msg["id"]] = entry.runtime_data.security_events.live.subscribe(
        lambda event: connection.send_message(websocket_api.event_message(msg["id"], event)), _readable(connection))


@websocket_api.websocket_command({vol.Required("type"): "sentient/dashboard"})
@page_access
@callback
def ws_dashboard(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from homeassistant.auth.permissions.const import POLICY_READ

    from .dashboard import dashboard_settings

    if (entry := _entry(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    result = dashboard_settings(
        _current(entry), lambda entity: connection.user.permissions.check_entity(entity, POLICY_READ),
        can_edit=connection.user.is_admin,
    )
    if ((house := result.get("settings", {}).get("house")) is not None
            and entry.runtime_data.options.get(CONF_SPATIAL_OCCUPANCY) and not entry.runtime_data.speech.guest_mode):
        house["occupancy"] = True
    if house and house.get("talk") and not entry.runtime_data.speech.guest_mode:
        from .house_extras import room_speech_candidates

        house["speech_targets"] = room_speech_candidates(hass, entry.runtime_data, _room_speech_permitted(connection))
    if house and house["power"]:  # what electricity costs here, so the view can say what a room is costing
        from . import energy

        code, symbol = energy.currency(hass)
        house["tariff"] = {"price": (energy._price(hass) or 0) / 100, "code": code, "symbol": symbol}
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/dashboard/save_groups",
    vol.Required("section"): vol.In(("lights", "devices")),
    vol.Required("revision"): str,
    vol.Required("groups"): vol.Any(None, [{
        vol.Required("title"): vol.All(str, str.strip, vol.Length(min=1, max=80)),
        vol.Required("entities"): [cv.entity_id],
    }]),
})
@websocket_api.require_admin
@callback
def ws_dashboard_save_groups(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .dashboard import group_revision, validate_groups

    if (entry := _entry(hass)) is None or not (options := _current(entry)).get(CONF_DASHBOARD):
        connection.send_error(msg["id"], "not_enabled", "Enable Sentient Dashboard first.")
        return
    section = msg["section"]
    saved = dict(options.get(CONF_DASHBOARD_GROUPS) or {})
    if msg["revision"] != group_revision(saved.get(section)):
        connection.send_error(msg["id"], "layout_changed", "Someone changed these groups. Reopen the editor and try again.")
        return
    groups = msg["groups"]
    if groups is None:
        saved.pop(section, None)
    else:
        try:
            validate_groups(section, groups)
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_group", str(err))
            return
        saved[section] = groups
    if saved != (options.get(CONF_DASHBOARD_GROUPS) or {}):
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_DASHBOARD_GROUPS: saved})
    connection.send_result(msg["id"], {"revision": group_revision(groups)})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/dashboard/save_tiles",
    vol.Required("revision"): str,
    vol.Required("tiles"): vol.Any(None, [{
        vol.Required("id"): vol.All(str, vol.Length(min=1, max=24)),
        vol.Optional("type", default="builtin"): vol.In(("builtin", "area", "entities")),
        vol.Optional("title"): vol.All(str, str.strip, vol.Length(max=24)),
        vol.Optional("icon"): vol.All(str, vol.Length(max=64)),
        vol.Optional("area"): vol.All(str, str.strip, vol.Length(max=80)),
        vol.Optional("entities"): vol.All([cv.entity_id], vol.Length(max=60)),
    }]),
})
@websocket_api.require_admin
@callback
def ws_dashboard_save_tiles(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .dashboard import group_revision, validate_tiles

    if (entry := _entry(hass)) is None or not (options := _current(entry)).get(CONF_DASHBOARD):
        connection.send_error(msg["id"], "not_enabled", "Enable Sentient Dashboard first.")
        return
    saved = options.get(CONF_DASHBOARD_TILES)
    if msg["revision"] != group_revision(saved if isinstance(saved, list) else None):
        connection.send_error(msg["id"], "layout_changed", "Someone changed these tiles. Reopen the editor and try again.")
        return
    tiles = msg["tiles"]
    if tiles is not None:
        try:
            validate_tiles(tiles)
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_tile", str(err))
            return
    if tiles != saved:
        new = {**entry.options}
        if tiles is None:
            new.pop(CONF_DASHBOARD_TILES, None)
        else:
            new[CONF_DASHBOARD_TILES] = tiles
        hass.config_entries.async_update_entry(entry, options=new)
    connection.send_result(msg["id"], {"revision": group_revision(tiles)})


HOUSE_POINTS = 10


def house_points_store(hass: HomeAssistant, entry_id: str) -> Store:
    return Store(hass, 1, f"{DOMAIN}.{entry_id}.house_points")


async def _keep_house_point(hass: HomeAssistant, entry, plan: dict[str, Any]) -> None:
    store = house_points_store(hass, entry.entry_id)
    points = (await store.async_load() or {}).get("points", [])
    if not points or points[0]["plan"] != plan:
        points = [{"saved_at": dt_util.utcnow().isoformat(), "plan": plan}, *points][:HOUSE_POINTS]
        await store.async_save({"points": points})


@websocket_api.websocket_command({vol.Required("type"): "sentient/dashboard/house_history"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_dashboard_house_history(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The layouts that earlier saves replaced, newest first, for the editor's restore points."""
    entry = _entry(hass)
    points = (await house_points_store(hass, entry.entry_id).async_load() or {}).get("points", []) if entry else []
    connection.send_result(msg["id"], {"points": [
        {**point, "rooms": len(point["plan"].get("rooms", [])), "items": len(point["plan"].get("items", []))}
        for point in points]})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/dashboard/save_house",
    vol.Required("revision"): str,
    vol.Required("plan"): vol.Any(None, dict),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_dashboard_save_house(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Keep the layout drawn in the house view's editor, or forget it (None) and go back to the one made from the rooms."""
    from .dashboard import clean_plan, group_revision

    options = _current(entry) if (entry := _entry(hass)) is not None else {}
    if not (options.get(CONF_DASHBOARD) and options.get(CONF_DASHBOARD_HOUSE)):
        connection.send_error(msg["id"], "not_enabled", "Enable the house view first.")
        return
    saved = options.get(CONF_DASHBOARD_HOUSE_PLAN)
    if msg["revision"] != group_revision(saved):
        connection.send_error(msg["id"], "layout_changed", "Someone changed this layout. Reopen the editor and try again.")
        return
    plan = msg["plan"]
    if plan is not None:
        try:
            plan = clean_plan(plan)
        except ValueError as err:
            connection.send_error(msg["id"], "invalid_layout", str(err))
            return
    if plan != saved:
        if saved:   # the layout being replaced is kept, so a save that turns out wrong can be put back
            await _keep_house_point(hass, entry, saved)
            if msg["revision"] != group_revision(_current(entry).get(CONF_DASHBOARD_HOUSE_PLAN)):
                connection.send_error(msg["id"], "layout_changed", "Someone changed this layout. Reopen the editor and try again.")
                return
        new = {**entry.options}
        if plan is None:
            new.pop(CONF_DASHBOARD_HOUSE_PLAN, None)
        else:
            new[CONF_DASHBOARD_HOUSE_PLAN] = plan
        hass.config_entries.async_update_entry(entry, options=new)
    connection.send_result(msg["id"], {"revision": group_revision(plan)})


@websocket_api.websocket_command({vol.Required("type"): "sentient/settings", vol.Optional("language"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get_settings(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    labels, helpers, selector_texts = await _labels(hass, msg.get("language") or hass.config.language)
    options = _current(entry)
    unit = display_unit(hass, options)
    groups = [
        {
            "id": gid, "title": title, "icon": icon, "blurb": blurb,
            "schema": _serialize(group_schema(gid, unit)),
            **({"sections": SECTIONS[gid]} if gid in SECTIONS else _fine_tune(gid)),
        }
        for gid, title, icon, blurb, _keys in GROUPS
    ]
    _voice_picker(hass, entry, groups)
    from .voice_id import status as voice_id_status

    for group in groups:
        if group["id"] == "heating":
            for field in group["schema"]:
                if field["name"] == CONF_HEATING_SCENARIO_TARGETS:
                    for name, spec in field["selector"]["object"]["fields"].items():
                        spec["label"] = selector_texts.get(f"heating_scenario_row.options.{name}", spec["label"])
        if group["id"] == "appliances":
            for field in group["schema"]:
                if field["name"] == CONF_APPLIANCE_THRESHOLDS:
                    for name, spec in field["selector"]["object"]["fields"].items():
                        spec["label"] = selector_texts.get(f"appliance_threshold_row.options.{name}", spec["label"])
        if group["id"] == "voiceid":
            group["voice_id"] = voice_id_status(hass, options)
            if not group["voice_id"]["installed"]:
                group["schema"] = []  # nothing to set until the add-on is there; the page shows how to get it
    connection.send_result(
        msg["id"],
        {
            "groups": groups,
            "data": settings_in_unit(_with_defaults(options), unit),
            "temperature_unit": unit,
            "night_temperature_range": night_temperature_range(unit),
            "labels": labels,
            "helpers": helpers,
            "selector": selector_texts,
            "categories": MEMORY_CATEGORIES,
            "depends": DEPENDS,
            "depends_any": DEPENDS_ANY,
        },
    )


def _fine_tune(group_id: str) -> dict[str, Any]:
    """A page's main switches open, and the settings that only matter once one is on folded into "Fine-tune".

    19 Nov: about 165 switches took too long to set up. Nothing changes what Sentient does: every setting is still
    there with its value, just folded away until it's wanted.
    """
    names = [str(m) for m in group_schema(group_id).schema]
    tune = [n for n in names if DEPENDS.get(n) in names]
    if len(tune) < 2:
        return {}
    return {"sections": [{"title": "Main", "open": True, "names": [n for n in names if n not in tune]},
                         {"title": "Fine-tune", "open": False, "names": tune}]}


# The longest settings pages fold into sections: (title, the settings in it, open at first). Anything a section
# doesn't list is shown in a last "More" section, so a new setting can never go missing from the page.
SECTIONS: dict[str, list[dict[str, Any]]] = {
    "voice": [
        {"title": "Speakers & volume", "open": True, "names": [
            "persona", "speakers", "default_speaker", "fallback_speakers", "tts_entity", "speak_volume", "night_volume"]},
        {"title": "Rooms", "open": False, "names": [
            "follow_you", "follow_minutes", "all_occupied", "room_tracking", "room_trackers"]},
        {"title": "Sound, Echo speakers & voices", "open": False, "names": [
            "chime", "duck_media", "room_volume", "full_volume_speakers",
            "media_speakers", "media_important_only", "alexa_tts_only"]},
        {"title": "Personality & house rules", "open": False, "names": [
            "personality", "personality_notes", "style_feedback", "style_notes", "chattiness", "conversation_style",
            "banned_words", "house_rules", "no_security_offers", "confirm_kinds", "ask_first_by_label", "ask_first_label", "pronounce_names", "pronunciations",
            "say_numbers_as_words"]},
        {"title": "Conversations", "open": False, "names": [
            "conversation_sessions", CONF_QUIET_POWER, "session_seconds", "carry_on_minutes", "room_conversation_handoff",
            "contextual_followups", "recent_followup_context", "conversation_cues", "vary_replies",
            "moment_awareness", "room_memory", "know_people", "carry_between_rooms", "read_the_room", "soft_night_replies",
            "ask_later", "music", CONF_MUSIC_TRANSFER, "music_alexa", "music_alexa_service"]},
        {"title": "Guarded device control", "open": False, "names": [
            "guarded_control", CONF_LOCAL_COMPOSITION, "voice_unlock", "voice_scripts", "voice_undo", "recheck_unconfirmed", "local_commands",
            "instant_command_kinds", "voice_settings"]},
        {"title": "House", "open": False, "names": [
            "current_house_context", "instant_answers", "household_facts", "where_is", "history_from_speakers", "capability_awareness", "house_context_entities", "house_context_updates"]},
        {"title": "Language", "open": False, "names": [
            "house_language_text", "voice_language", "speak_house_language", CONF_STRICT_SPEECH_LANGUAGE, "automatic_language", "remember_language_phrases"]},
        {"title": "Advanced: diagnostics, checks & trials", "open": False, "names": [
            "voice_timing_diagnostics", CONF_VOICE_CASE_REPLAY, "unified_evidence", CONF_EVIDENCE_INVESTIGATION, CONF_NATIVE_HOUSEHOLD, CONF_ENTRY_INVESTIGATION_CONTACT, CONF_ENTRY_INVESTIGATION_CAMERA,
            "focused_tools", "stream_voice_replies", "prompt_cache_order", "conversation_recovery",
            "voice_self_check", "fact_check", "mishear_guard", "voice_run_health", "voice_slow_seconds", "put_right"]},
    ],
    "mind": [
        {"title": "Thinking", "open": True, "names": [
            "conversation_memory", "follow_ups", "reflection", "foresight"]},
        {"title": "Schedule", "open": False, "names": ["reflection_time", "foresight_time"]},
        {"title": "More thinking", "open": False, "names": [
            "curiosity", "thoughts", "normal_day", "knowledge_card", "goals"]},
        {"title": "House model", "open": False, "names": ["house_model", CONF_HOUSE_SCENARIOS, "goal_plans"]},
        {"title": "Learning & suggestions", "open": False, "names": [
            "background_thinker", "life_memory", "learn_skills", "teach_by_showing", "keep_corrections", "learn_levels",
            "learn_corrections", "share_learning", "proposals", "rules", CONF_RULE_OUTCOMES]},
        {"title": "Advanced: AI budget & tuning", "open": False, "names": [
            "daily_ai_limit", "budget_drive", "budget_noticing", "budget_cameras", "prompt_recent"]},
        {"title": "Self-checks & privacy", "open": False, "names": ["self_check", "self_test", "self_test_household", "privacy_log", "feature_quiet_days",
            "write_ups", "self_repair", "offline_cases", "self_adjust"]},
    ],
    "door": [
        {"title": "Doorbell & visitors", "open": True, "names": [
            "door_camera", "door_triggers", "announce_visitors", "parcel_alerts", "doorstep_sensors"]},
        {"title": "Visitors", "open": False, "names": ["zone_visits", "zone_door_sensors"]},
        {"title": "Faces", "open": False, "names": [
            "faces", "face_sensor", "face_people", "face_teach", "face_teach_cameras", "face_cameras", "face_forget_hours"]},
        {"title": "AI looks", "open": False, "names": [
            "ai_task_entity", "backup_ai_task", "second_opinion_ai", "smart_ai_task", "event_clips", "camera_cooldown", "look_cache_minutes",
            "camera_prefilter"]},
        {"title": "Advanced: AI budget & tuning", "open": False, "names": [
            "ai_routing_enabled", "ai_routing_background_trial", "ai_routing_local_fault_drafts", "ai_routing_background_trial_daily_limit", CONF_HYBRID_AI_ROUTING, CONF_HYBRID_AI_USE_CANDIDATE, "ai_routing_alternative",
            "ai_routing_low_thinking_entity", "ai_routing_low_thinking_hint",
            "ai_routing_primary_cost", "ai_routing_alternative_cost", "ai_routing_max_p95_ms"]},
    ],
}


# settings that only mean something while another one is switched on: the page hides them until it is
# (their values are kept, so switching back on brings them back as they were)
def _sections(group_id: str, *folds: tuple[str, list[str]], main: str = "Main") -> list[dict[str, Any]]:
    """Keep everyday settings open, with related choices in named, collapsed sections."""
    keys = next(g[4] for g in GROUPS if g[0] == group_id)
    folded = {k for _, names in folds for k in names}
    return [{"title": main, "open": True, "names": [k for k in keys if k not in folded]},
            *({"title": title, "open": False, "names": [k for k in keys if k in names]} for title, names in folds)]


SECTIONS["memory"] = _sections("memory",
    ("Learning", ["unexplained_changes", "unexplained_entities", "surprise_gating", "ai_case_memory",
                  "incident_stages"]),
    ("People", ["who_where", "tap_presence"]),
    ("Advanced", ["activity_entries", "memory_semantic_enabled", "memory_semantic_url", "memory_semantic_model",
                  "voice_speed_watchdog", "voice_speed_restart", "reminder_repeat_seconds", "reminder_duration_seconds"]))

SECTIONS["page"] = _sections("page",
    ("Dashboard", [CONF_DASHBOARD_ALARM, CONF_DASHBOARD_ROOM_TEMPERATURES, CONF_DASHBOARD_TALK]),
    ("House", [CONF_DASHBOARD_HOUSE_SOLID, CONF_DASHBOARD_HOUSE_WORKING, CONF_DASHBOARD_HOUSE_POWER, CONF_DASHBOARD_HOUSE_SUN,
               *[HOUSE_PARTS[k] for k in ("checks", "troubles", "points", "weather", "humidity", "garden_starter", "seasons", "moods", "closer", "idle", "blinds")]]),
    ("Security", [CONF_DASHBOARD_HOUSE_CAMERAS, CONF_DASHBOARD_HOUSE_GROUND, CONF_DASHBOARD_HOUSE_REPLAY,
                  *[HOUSE_PARTS[k] for k in ("safety", "guests", "story", "paths", "people")]]),
    ("Conversations", [HOUSE_PARTS[k] for k in ("notes", "routines", "talk", "why", "music")]),
    ("Advanced", ["custom_pages", "suggestions", "whats_new", CONF_FRESH_PAGES, CONF_SIMPLE, "relevant_memories",
                  CONF_PROMPT_MEMORIES, CONF_CHAT_AGENT, CONF_SPATIAL_SENSORS]))

SECTIONS["quiet"] = _sections("quiet",
    ("Rooms", [CONF_MOTION_WINDOW, CONF_PASS_THROUGH_AREAS, CONF_ROOMS_VIEW, CONF_OUTDOOR_AREAS,
               "floor_presence", "floor_hold_minutes"]),
    ("Advanced", [CONF_SUPPRESS_ENTITIES, CONF_SUPPRESS_SECONDS]),
    ("House", [CONF_BEDTIME, CONF_BEDTIME_LIGHTS, CONF_BEDTIME_CONTACTS]),
    ("Quiet hours", [CONF_SLEEP_MINUTES, CONF_SLEEP_IGNORE, CONF_BEDTIME_ROUTINES, CONF_SLEEP_ACTIONS,
                     CONF_WAKE_ACTIONS, "alarm_sensors", "alarm_ring", "alarm_actions"]))


DEPENDS: dict[str, str] = {
    # Main engines remain editable: the Sentient hearing/speaking proxies
    # keep using them even with fallback off. Only hide backup-only choices.
    **{k: "home_speech" for k in ("speech_hears_backup", "speech_speaks_backup", "speech_speaks_backup_voice")},
    "instant_command_kinds": "local_commands",
    "voice_slow_seconds": "voice_run_health",
    **{k: "ground_control" for k in ("ground_control_devices", "ground_control_min_score", "ground_control_allow_wake_word",
                                    "ground_control_share_name", "ground_control_personal_memories")},
    CONF_MEMORY_MIN_SCORE: "ground_control_personal_memories",
    "ask_first_label": "ask_first_by_label",
    "goal_plans": "house_model",
    CONF_HOUSE_SCENARIOS: "house_model",
    CONF_SPATIAL_SENSORS: CONF_SPATIAL_OCCUPANCY,
    # These settings describe the 3D house only; no setting is changed by hiding them.
    **{k: CONF_DASHBOARD_HOUSE for k in (CONF_DASHBOARD_HOUSE_CAMERAS, CONF_DASHBOARD_HOUSE_WORKING,
        CONF_DASHBOARD_HOUSE_REPLAY, CONF_DASHBOARD_HOUSE_GROUND, CONF_DASHBOARD_HOUSE_POWER,
        CONF_DASHBOARD_HOUSE_SUN, CONF_DASHBOARD_HOUSE_SOLID, *HOUSE_PARTS.values())},
    **{k: CONF_DASHBOARD for k in (CONF_DASHBOARD_ALARM, CONF_DASHBOARD_ROOM_TEMPERATURES, CONF_DASHBOARD_TALK)},
    **{k: CONF_BOOKS for k in (CONF_BOOKS_FOLDER, CONF_READING_TTS, CONF_READING_VOICE)},
    **{k: CONF_RECIPES for k in (CONF_RECIPES_FOLDER, CONF_RECIPES_LIST, CONF_TANDOOR_URL, CONF_TANDOOR_TOKEN)},
    CONF_LOCAL_VISUAL_SOURCES: CONF_LOCAL_VISUAL_STATES,
    CONF_VISUAL_EVIDENCE_SEARCH: "security_event_evidence",
    CONF_BACKGROUND_INVESTIGATIONS: CONF_TASK_INBOX,
    **{k: "air_coach" for k in ("air_sensors", "air_co2_limit", "air_pm25_limit")},
    "alarm_sensors": "morning_alarms",
    "alarm_ring": "morning_alarms",
    "alarm_actions": "alarm_ring",
    "floor_hold_minutes": "floor_presence",
    "personal_phone_rooms": "personal_find_phone",
    "personal_android_timer_phones": "personal_find_phone",
    "personal_android_alarm_volume": "personal_find_phone",
    "personal_zone_people": "personal_zones",
    "personal_memory_limit": "personal_memory_api",
    "telegram_contacts": "telegram_enabled",
    **{k: CONF_TELEGRAM_QUESTIONS for k in (CONF_TELEGRAM_QUESTIONS_TO, CONF_TELEGRAM_QUESTION_KINDS, CONF_TELEGRAM_QUESTIONS_WHEN, CONF_TELEGRAM_QUESTIONS_PERSON, CONF_TELEGRAM_QUESTIONS_SPEAK)},
    **{k: "personal_departure" for k in ("departure_person", "departure_calendar", "departure_destination",
                                        "departure_travel", "departure_buffer", "departure_phone",
                                        "departure_weather", "departure_routine")},
    CONF_STRICT_SPEECH_LANGUAGE: CONF_SPEAK_HOUSE_LANGUAGE,
    **{k: CONF_CAMSEC for k in ("camera_security_describe", "security_event_evidence", "security_conversation_context",
                                "security_event_feedback", "security_coverage")},
    **{k: "heating_schedule" for k in ("heating_graph", "heating_revert")},
    CONF_HEATING_SCENARIO_TARGETS: CONF_HEATING_SCENARIOS,
    "window_heating_minutes": "window_heating",
    **{k: "ready_tonight" for k in ("ready_tonight_lights", "ready_tonight_follow")},
    "routine_evidence": CONF_SUGGEST_ROUTINES,
    "prove_routines": CONF_SUGGEST_ROUTINES,
    CONF_VOICE_ID_UNKNOWN: CONF_VOICE_ID,
    "speaker_memories": CONF_VOICE_ID,
    # conversation settings that do nothing without conversation sessions, and a few "how often/when" partners
    **{k: CONF_SESSIONS for k in ("session_seconds", "contextual_followups", "conversation_recovery")},
    "recent_followup_context": CONF_CONTEXTUAL_FOLLOWUPS,
    **{k: "current_house_context" for k in ("house_context_entities", "house_context_updates")},
    **{k: CONF_GUARDED for k in (CONF_LOCAL_COMPOSITION, "voice_unlock", "voice_scripts", "voice_undo")},
    "follow_minutes": CONF_FOLLOW_YOU,
    **{k: "house_ledger" for k in ("unexplained_changes", "expectations", "beliefs", "learn_reactions", "situations")},
    "unexplained_entities": "unexplained_changes",
    "room_trackers": "room_tracking",
    "surprise_gating": "expectations",
    "voice_speed_restart": "voice_speed_watchdog",
    "pronunciations": "pronounce_names",
    **{k: "weather_warnings" for k in ("warnings_country", "warnings_region", "warnings_speak")},
    CONF_OUTDOOR_AREAS: CONF_ROOMS_VIEW,
    "conversation_cues": CONF_SESSIONS,
    "music_alexa": CONF_MUSIC,
    CONF_MUSIC_TRANSFER: CONF_MUSIC,
    "music_alexa_service": "music_alexa",
    "manuals_local_text": CONF_MANUALS,
    "manuals_pages": CONF_MANUALS,
    "manuals_local_ocr": CONF_MANUALS,
    **{k: "memory_semantic_enabled" for k in ("memory_semantic_url", "memory_semantic_model")},
    **{k: "ai_routing_enabled" for k in ("ai_routing_background_trial", "ai_routing_local_fault_drafts",
                                           "ai_routing_low_thinking_entity", "ai_routing_low_thinking_hint")},
    "ai_routing_background_trial_daily_limit": "ai_routing_background_trial",
    "cognitive_shadow": CONF_INCIDENTS,
    "cognitive_route_learning": CONF_INCIDENTS,
    "cognitive_route_second_contact": "cognitive_route_learning",
    "incident_front": CONF_INCIDENTS,
    CONF_EVENT_ZONES: CONF_EVENT_EVIDENCE,
    CONF_HIDDEN_ZONES: CONF_EVENT_EVIDENCE,
    "cognitive_decides": CONF_INCIDENTS,
    "cognitive_quiet_heads_up": "cognitive_decides",
    "security_reasoning": CONF_CAMSEC,
    "camera_security_lingering": CONF_CAMSEC,
    "camera_security_lingering_minutes": "camera_security_lingering",
    CONF_VOICE_CASE_REPLAY: CONF_RELIABILITY_LOG,
    CONF_HYBRID_AI_USE_CANDIDATE: CONF_HYBRID_AI_ROUTING,
    CONF_EVIDENCE_INVESTIGATION: CONF_UNIFIED_EVIDENCE,
    CONF_NATIVE_HOUSEHOLD: CONF_UNIFIED_EVIDENCE,
    CONF_ENTRY_INVESTIGATION_CONTACT: CONF_UNIFIED_EVIDENCE,
    CONF_ENTRY_INVESTIGATION_CAMERA: CONF_UNIFIED_EVIDENCE,
    CONF_RULE_OUTCOMES: CONF_RULES,
    "recheck_unconfirmed": CONF_GUARDED,
    CONF_ROOM_HANDOFF: CONF_SESSIONS,
    CONF_BEDTIME_LIGHTS: CONF_BEDTIME,
    CONF_BEDTIME_CONTACTS: CONF_BEDTIME,
    **{k: "sleep_detection" for k in ("sleep_minutes", "sleep_ignore_sensors", "bedtime_routines", "sleep_actions", "wake_actions")},
    "zone_door_sensors": "zone_visits",
    **{k: "faces" for k in ("face_people", "face_cameras", "face_forget_hours")},
    CONF_REWIND_VOICE: CONF_CLIP_WATCH,
    **{k: "clip_watch" for k in ("clip_cameras", "clip_scope", "clip_when", "clip_notify", "clip_source", "clip_second_look", "clip_cover", "clip_whose", "clip_looks", "clip_days", "clip_keep", "budget_clips")},
    **{k: "energy_insight" for k in ("energy_price", "energy_currency")},
    **{k: "utility_insight" for k in ("utility_leak_alerts", "utility_meters", "utility_flow_sensors")},
    "foresight_time": "foresight", "reflection_time": "reflection",
    **{k: "welcome_home" for k in ("welcome_people", "welcome_min_away", "welcome_until")},
    "morning_briefing_areas": "morning_briefing",
    "morning_briefing_quiet": "morning_briefing",
    CONF_MORNING_BRIEFING_TRACKER: CONF_MORNING_BRIEFING,
    **{k: "night_watch" for k in ("night_watch_entities", "night_watch_announce", "night_watch_speakers")},
    "hutch_spot": "hutch_check", **{k: "cat_watch" for k in ("cat_sensors", "cat_loud")},
    CONF_POPUP_SECONDS: CONF_POPUPS,
    **{k: "screen" for k in ("screen_actions", "screen_clear_actions")},
    **{k: "alexa_skill" for k in ("alexa_wait", "alexa_late_answers")},
    "self_adjust": "self_check",
}


# Presentation only: both existing routing features use these same settings.
# The form must consider the unsaved draft, not the switches at the last read.
DEPENDS_ANY: dict[str, list[str]] = {
    key: ["ai_routing_enabled", CONF_HYBRID_AI_ROUTING] for key in (
        "ai_routing_alternative", "ai_routing_primary_cost", "ai_routing_alternative_cost", "ai_routing_max_p95_ms",
    )
}


def _settled_depends(depends: dict[str, str]) -> dict[str, str]:
    """Drop settings that are no longer offered; a setting waiting on a follower waits on the switch it follows."""
    from .const import ALWAYS_ON, FIXED_SETTINGS, FOLLOWS

    out = {}
    for child, parent in depends.items():
        parent = FOLLOWS.get(parent, parent)
        if child not in FIXED_SETTINGS and parent not in ALWAYS_ON:
            out[child] = parent
    return out


DEPENDS = _settled_depends(DEPENDS)


def _voice_picker(hass: HomeAssistant, entry, groups: list[dict[str, Any]]) -> None:
    """The reading voice and the backup's as Home Assistant's own voice picker, following the service chosen above each."""
    from .home_speech import CONF_TTS_BACKUP, CONF_TTS_BACKUP_VOICE, engine as speech_engine, language_for
    from .speech import tts_language

    wanted = hass.config.language
    if "-" not in wanted and hass.config.country:
        wanted = f"{wanted}-{hass.config.country}"
    backup = speech_engine(hass, "tts", _current(entry).get(CONF_TTS_BACKUP))
    backup_language = (language_for(wanted, backup.supported_languages) if backup else None) or hass.config.language

    engine = entry.options.get(CONF_READING_TTS) or entry.data.get(CONF_READING_TTS)
    language = (tts_language(hass, engine) if engine else None) or hass.config.language
    for group in groups:
        for field in group["schema"]:
            if field["name"] == CONF_READING_VOICE:
                field["selector"] = {"tts_voice": {"language": language}}
                field["context"] = {"engineId": CONF_READING_TTS}
            elif field["name"] == CONF_TTS_BACKUP_VOICE:
                field["selector"] = {"tts_voice": {"language": backup_language}}
                field["context"] = {"engineId": CONF_TTS_BACKUP}


@websocket_api.websocket_command({vol.Required("type"): "sentient/doctor"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_doctor(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The setup doctor: what's set up right and what to fix (read-only, no AI)."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .doctor import async_check

    from homeassistant.auth.permissions.const import POLICY_READ

    if not connection.user.is_active:
        connection.send_error(msg["id"], "unauthorized", "This account is not active")
        return
    report = await async_check(hass, entry.runtime_data,
                               lambda entity: connection.user.is_admin and connection.user.is_active
                               and connection.user.permissions.check_entity(entity, POLICY_READ))
    if not connection.user.is_admin or not connection.user.is_active:
        connection.send_error(msg["id"], "unauthorized", "This account is not authorised")
        return
    connection.send_result(msg["id"], report)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/doctor/capability",
    vol.Required("entity_id"): vol.All(str, vol.Length(min=3, max=255), vol.Match(r"^[a-z0-9_]+\.[a-z0-9_]+\Z")),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_capability_map(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """One exact entity and its configured dependencies; no values, writes or model calls."""
    from homeassistant.auth.permissions.const import POLICY_READ

    from . import capability_map
    from .request_evidence import privacy_stamp

    entry = _entry(hass)
    rt = entry.runtime_data if entry is not None else None
    if not rt or rt.speech.guest_mode or not capability_map.enabled(rt) or not connection.user.is_active:
        connection.send_error(msg["id"], "unavailable", "Capability inspection is turned off or private")
        return
    if getattr(rt, "_capability_map_busy", False):
        connection.send_error(msg["id"], "busy", "A capability inspection is already running")
        return
    options, stamp = rt.options, privacy_stamp(rt)

    def current():
        return (_entry(hass) is entry and rt.options is options and capability_map.enabled(rt)
                and privacy_stamp(rt) == stamp and not rt.speech.guest_mode
                and connection.user.is_admin and connection.user.is_active)

    rt._capability_map_busy = True
    try:
        result = await capability_map.async_inspect(
            hass, rt, msg["entity_id"], lambda entity: connection.user.permissions.check_entity(entity, POLICY_READ), current)
    finally:
        rt._capability_map_busy = False
    if result is None or not current():
        connection.send_error(msg["id"], "unavailable", "Capability inspection is turned off or private")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/replay/export",
                                   vol.Optional("hours", default=24): vol.All(vol.Coerce(float), vol.Range(min=1, max=48))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_replay_export(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """A recorded day of this house for the replay benchmark (scripts/replay.py). Read-only, no AI."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .replay import async_export_day

    connection.send_result(msg["id"], await async_export_day(hass, entry.runtime_data, msg["hours"]))


@websocket_api.websocket_command({vol.Required("type"): "sentient/voice_id"})
@websocket_api.require_admin
@callback
def ws_voice_id(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Is Sentient Voice Recognition installed, is it in use, and who was heard last."""
    from .voice_id import status

    entry = _entry(hass)
    connection.send_result(msg["id"], status(hass, _current(entry) if entry is not None else {}))


@websocket_api.websocket_command({vol.Required("type"): "sentient/voice_id/enrol", vol.Required("name"): vol.All(str, vol.Length(min=1, max=40)),
                                  vol.Required("satellite_id"): cv.entity_id, vol.Required("consent"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_voice_enrol(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Open the add-on's "record from a speaker" window. Only works when the add-on is running and the setting is on."""
    from .voice_id import enabled, start_enrolment

    entry = _entry(hass)
    if entry is None or not enabled(hass, _current(entry)):
        connection.send_error(msg["id"], "not_available", "Voice recognition isn't running or isn't switched on.")
        return
    if not msg["consent"]:
        connection.send_error(msg["id"], "consent_required", "Confirm that the person agreed to enrol their voice.")
        return
    try:
        connection.send_result(msg["id"], await start_enrolment(hass, msg["name"], msg["satellite_id"]))
    except Exception as err:  # the add-on explains why (a bad name, a full list)
        connection.send_error(msg["id"], "failed", str(err))


@websocket_api.websocket_command({vol.Required("type"): "sentient/voice_id/enrol_cancel"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_voice_enrol_cancel(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .voice_id import cancel_enrolment

    await cancel_enrolment(hass)
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command({vol.Required("type"): "sentient/voice_id/details"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_voice_details(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Saved voices, engine state and any match-level advice. Empty unless the add-on runs and the setting is on."""
    from .voice_id import RECENT_KEY, advice, details, enabled

    entry = _entry(hass)
    if entry is None or not enabled(hass, _current(entry)):
        connection.send_result(msg["id"], {"available": False})
        return
    detail = await details(hass)
    recent = list(hass.data.get(RECENT_KEY) or [])
    connection.send_result(msg["id"], {"available": True, "detail": detail, "advice": advice(detail, recent)})


@websocket_api.websocket_command({vol.Required("type"): "sentient/voice_id/threshold",
                                  vol.Required("value"): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=0.9))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_voice_threshold(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .voice_id import ENROL_DOMAIN, enabled

    entry = _entry(hass)
    if entry is None or not enabled(hass, _current(entry)):
        connection.send_error(msg["id"], "not_available", "Voice recognition isn't running or isn't switched on.")
        return
    await hass.services.async_call(ENROL_DOMAIN, "set_match_threshold", {"value": msg["value"]}, blocking=True)
    connection.send_result(msg["id"], {})


# ----- people profiles (members.py) ------------------------------------------------------------------------------
async def _people_payload(hass: HomeAssistant, entry, user) -> dict[str, Any]:
    from .voice_id import details, enabled

    rt = entry.runtime_data
    people = rt.members
    if not people.enabled:
        return {"on": False, "admin": user.is_admin, "people": []}
    out = {"on": True, "admin": user.is_admin, "people": people.listing(user.id, user.is_admin)}
    if user.is_admin:
        detail = await details(hass) if enabled(hass, _current(entry)) else None
        voices = (detail or {}).get("profiles") or []
        out.update(
            to_confirm=people.to_confirm(), unclaimed=people.unclaimed(), certainty=people.certainty(),
            # older versions of the add-on don't give a voice's lasting id, so it can't be linked
            voices=[{"id": v["speaker_id"], "name": v["name"]} for v in voices if v.get("speaker_id")],
            voices_need_update=bool(voices) and not any(v.get("speaker_id") for v in voices),
            persons=[{"id": s.entity_id, "name": s.name, "login": bool(s.attributes.get("user_id"))}
                     for s in sorted(hass.states.async_all("person"), key=lambda s: s.name.casefold())],
            faces=await rt.faces.async_known())
    return out


def _people_entry(hass: HomeAssistant, connection, msg: dict[str, Any]):
    """The entry with people profiles switched on, or None with the reason sent."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
    elif not entry.runtime_data.members.enabled:
        connection.send_error(msg["id"], "disabled", "People profiles are switched off in Settings.")
    else:
        return entry
    return None


@websocket_api.websocket_command({vol.Required("type"): "sentient/people"})
@page_access
@websocket_api.async_response
async def ws_people(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The People page: every profile for an administrator, otherwise only this login's own."""
    if (entry := _entry(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], await _people_payload(hass, entry, connection.user))


@websocket_api.websocket_command({vol.Required("type"): "sentient/people/save", vol.Required("person"): {
    vol.Optional("id"): vol.Any(str, None), vol.Required("name"): str, vol.Optional("kind"): vol.In(["adult", "child"]),
    vol.Optional("person"): vol.Any(cv.entity_id, None, ""), vol.Optional("voice_id"): vol.Any(str, None),
    vol.Optional("face"): vol.Any(str, None), vol.Optional("own_login"): bool, vol.Optional("face_photos"): bool,
    vol.Optional("style"): vol.Any(str, None)}, vol.Optional("agreed"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_people_save(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if (entry := _people_entry(hass, connection, msg)) is None:
        return
    data = dict(msg["person"])
    if not data.get("id") and not msg.get("agreed"):
        connection.send_error(msg["id"], "consent_required", "Confirm that this person is here and agrees, or that you're this child's parent.")
        return
    from .voice_id import details

    if data.get("voice_id"):
        saved = {v.get("speaker_id"): v.get("name") for v in ((await details(hass)) or {}).get("profiles") or []}
        data["voice_name"] = saved.get(data["voice_id"])
    try:
        member = entry.runtime_data.members.save(data)
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], {**await _people_payload(hass, entry, connection.user), "saved": member.id})


@websocket_api.websocket_command({vol.Required("type"): "sentient/people/delete", vol.Required("person_id"): str,
                                  vol.Optional("voice"): bool, vol.Optional("photos"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_people_delete(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Delete a person: profile, memories and preferences, and with *voice* and *photos* what other apps hold of them.
    What couldn't be deleted is said, never passed over."""
    if (entry := _people_entry(hass, connection, msg)) is None:
        return
    rt = entry.runtime_data
    member = rt.members.people.get(msg["person_id"])
    if member is None:
        connection.send_error(msg["id"], "not_found", "That profile isn't there any more.")
        return
    failed = []
    if msg.get("voice") and member.voice_id:
        try:
            await hass.services.async_call("sentient_voice_recognition", "delete_speaker", {"speaker_id": member.voice_id}, blocking=True)
        except Exception:  # noqa: BLE001 - stopped or too old for it: said on the page
            failed.append("voice")
    if msg.get("photos") and member.face and not await rt.faces.async_delete_person(member.face):
        failed.append("photos")
    gone = rt.members.remove(member.id)
    await rt.brain.async_sync_memories()  # the search copy goes now, not at the next hourly tidy
    from .storage import async_flush_pending

    try:
        await async_flush_pending([rt.members._store, rt.memory._store, rt.tastes._store])
    except OSError:
        failed.append("disk")
    connection.send_result(msg["id"], {**await _people_payload(hass, entry, connection.user), "gone": gone, "failed": failed})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/people/memory", vol.Required("memory_id"): str,
    vol.Required("action"): vol.In(["move", "level", "edit", "delete"]),
    vol.Optional("to"): vol.Any(str, None), vol.Optional("level"): vol.In(["everyday", "personal", "private"]),
    vol.Optional("text"): str})
@page_access
@websocket_api.async_response
async def ws_people_memory(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Correct, move, mark or delete one memory. An administrator, or an adult with their own; a private one can be
    changed only by its owner, though an administrator can delete it."""
    if (entry := _people_entry(hass, connection, msg)) is None:
        return
    rt = entry.runtime_data
    people, memory = rt.members, rt.memory.get(msg["memory_id"])
    if memory is None:
        connection.send_error(msg["id"], "not_found", "No such memory")
        return
    me, owner, action = people.by_user(connection.user.id), people.owner_of(memory), msg["action"]
    mine = me is not None and me.id == owner and me.kind == "adult"
    if not (mine or connection.user.is_admin) or (memory.level == "private" and not mine and action != "delete"):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Only the person it belongs to can change that.")
        return
    problem = None
    if action == "delete":
        rt.memory.drop([memory.id])
    elif action == "edit":
        if rt.memory.update(memory.id, msg.get("text") or "") is None:
            problem = "A memory can't be empty"
    elif action == "move":
        to = people.people.get(msg["to"]) if msg.get("to") else None
        if msg.get("to") and to is None:
            problem = "That profile isn't there any more."
        else:
            level = "personal" if memory.level == "private" and to is not None and to.id != owner else None
            rt.memory.assign(memory.id, to.id if to else None, to.key if to else None, level)
    elif owner not in people.people or "level" not in msg:
        problem = "Say whose it is first."
    elif msg["level"] == "private" and not mine:
        problem = "Only the person it belongs to can make it private, signed in as themselves."
    else:
        whose = people.people[owner]
        rt.memory.assign(memory.id, whose.id, whose.key, msg["level"])
    if problem:
        connection.send_error(msg["id"], "invalid", problem)
        return
    await rt.brain.async_sync_memories()
    connection.send_result(msg["id"], await _people_payload(hass, entry, connection.user))


SPEAKER_TEST_TIMEOUT = 30
_SPEAKER_SUFFIX = re.compile(r"\s+(?:assist satellite|media player|echo media player|satellite|assist)$", re.I)


def _plain_speaker_name(name: str) -> str:
    """'livingroom speaker Assist satellite' -> 'livingroom speaker': read out, the device type is noise."""
    plain = _SPEAKER_SUFFIX.sub("", " ".join(str(name).split()))
    return plain or str(name)


@websocket_api.websocket_command({vol.Required("type"): "sentient/doctor/speakers"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_doctor_speakers(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Say a short test line on each speaker in turn and report which accepted it."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    results = []
    import asyncio

    for sp in dict.fromkeys(rt.options.get("speakers") or []):
        st = hass.states.get(sp)
        name = _plain_speaker_name(st.name) if st else sp
        row = {"speaker": name, "entity_id": sp, "ok": False}
        if st is None:
            row["error"] = "Speaker no longer exists"
        elif st.state in ("unavailable", "unknown"):
            # live 14 Dec: trying an offline Echo cost 30 s and raised a house-health alert on the phone
            row["error"] = "Speaker is offline, so it wasn't tried."
            row["skipped"] = True
        else:
            try:
                async with asyncio.timeout(SPEAKER_TEST_TIMEOUT):
                    row["ok"] = await rt.speech.async_read_aloud(f"Testing. This is the {name}.", sp)
            except TimeoutError:
                row["error"] = "Speaker test timed out; playback is unconfirmed. No retry was sent."
            except Exception as err:
                row["error"] = (str(err) or type(err).__name__)[:200]
        results.append(row)
    connection.send_result(msg["id"], {"results": results,
        "note": "Acceptance does not independently confirm audibility."})


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/reading/try", vol.Optional("engine"): vol.Any(str, None),
     vol.Optional("voice"): vol.Any(str, None), vol.Optional("speaker"): vol.Any(str, None)}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reading_try(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Hear a line in the reading voice on the default speaker (or the one given)."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    opts = {**entry.data, **entry.options}
    speaker = msg.get("speaker") or opts.get("default_speaker") or next(iter(opts.get("speakers") or []), None)
    if not speaker:
        connection.send_error(msg["id"], "no_speaker", "Choose a default speaker under Speaking first")
        return
    out = await entry.runtime_data.speech.async_try_voice(speaker, msg.get("engine"), msg.get("voice"))
    st = hass.states.get(speaker)
    out["speaker_name"] = st.name if st else speaker
    connection.send_result(msg["id"], out)


def _games(hass: HomeAssistant):
    entry = _entry(hass)
    games = getattr(entry.runtime_data, "games", None) if entry is not None else None
    return games if games is not None and games.enabled else None


@websocket_api.websocket_command({vol.Required("type"): "sentient/games"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_games(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    games = _games(hass)
    if games is None:
        connection.send_result(msg["id"], {"enabled": False, "games": []})
        return
    connection.send_result(msg["id"], {"enabled": True, "games": games.listing(), "kinds": list(KINDS),
                                        "templates": games.template_listing()})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/games/edit",
    vol.Required("op"): vol.In(["save", "delete", "set", "remove", "restart", "start", "stop", "from_template"]),
    vol.Optional("template"): str, vol.Optional("values"): {str: vol.Any(str, None)},
    vol.Optional("game"): str, vol.Optional("name"): str, vol.Optional("setting"): str, vol.Optional("rules"): str,
    vol.Optional("kind"): str, vol.Optional("key"): str, vol.Optional("value"): str, vol.Optional("entry"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_games_edit(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Everything the Games page does to a game and its saved memory."""
    games = _games(hass)
    if games is None:
        connection.send_error(msg["id"], "off", "Story games are switched off in Settings")
        return
    op, gid = msg["op"], msg.get("game") or ""
    try:
        if op == "save":
            games.save_game(msg.get("name", ""), msg.get("setting", ""), msg.get("rules", ""), gid or None)
        elif op == "from_template":
            games.create_from_template(msg.get("template", ""), msg.get("values") or {})
        elif op == "stop":
            games.stop()
        elif gid not in games.games:
            raise ValueError("No such game")
        elif op == "delete":
            games.delete_game(gid)
        elif op == "set":
            games.set_entry(gid, msg.get("kind", "note"), msg.get("key", ""), msg.get("value", ""), msg.get("entry"))
        elif op == "remove":
            games.remove_entry(gid, msg.get("entry") or msg.get("key", ""))
        elif op == "restart":
            games.restart(gid)
        else:
            games.start(gid)
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], {"games": games.listing()})


@websocket_api.websocket_command({vol.Required("type"): "sentient/reading/stop"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reading_stop(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Stop every story being read and silence the speakers: the way out when the voice can't be used."""
    entry = _entry(hass)
    books = getattr(entry.runtime_data, "books", None) if entry is not None else None
    if books is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], await books.async_silence())


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/layout",
    vol.Optional("action", default="get"): vol.In(["get", "save", "reset", "enable"]),
    vol.Optional("layout"): dict,
    vol.Optional("enabled"): bool,
})
@page_access
@websocket_api.async_response
async def ws_layout(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Admin-only layout storage; no Home Assistant cards executed or rendered."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .custom_layout_store import CustomLayoutStore

    store = getattr(entry.runtime_data, "custom_layout", None)
    if store is None:
        store = CustomLayoutStore(hass, entry.entry_id)
        await store.async_load()
        entry.runtime_data.custom_layout = store
    action = msg["action"]
    if action in ("save", "reset", "enable") and not getattr(connection.user, "is_admin", False):
        connection.send_error(msg["id"], "unauthorized", "Administrator access is required")
        return
    if action == "enable":
        # the switch is "Rearrange the Sentient page" in Settings; this sets the same option
        if "enabled" not in msg:
            connection.send_error(msg["id"], "invalid", "Choose enabled true or false")
            return
        hass.config_entries.async_update_entry(entry, options={**entry.data, **entry.options, "custom_pages": msg["enabled"]})
    on = bool(_current(entry).get("custom_pages"))
    if store._enabled != on:
        await store.async_set_enabled(on, user=connection.user if action == "enable" else _SYSTEM)
    if action == "save":
        result = await store.async_save(msg.get("layout"), user=connection.user)
        if not result["accepted"]:
            connection.send_error(msg["id"], "invalid", result["reason"])
            return
    elif action == "reset":
        result = await store.async_reset(user=connection.user)
        if not result["accepted"]:
            connection.send_error(msg["id"], "invalid", result["reason"])
            return
    connection.send_result(msg["id"], store.view(enabled=on))


class _System:
    is_admin = True  # the Settings switch, already saved by an administrator


_SYSTEM = _System()


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/settings/save", vol.Required("group"): str, vol.Required("data"): dict,
     vol.Optional("temperature_unit"): vol.In((CELSIUS, FAHRENHEIT)), vol.Optional("health_ignore_baseline"): [str]}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_settings(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    if msg["group"] not in {g[0] for g in GROUPS}:
        connection.send_error(msg["id"], "unknown_group", "No such settings group")
        return
    options = _current(entry)
    shown_in = msg.get("temperature_unit") or display_unit(hass, options)
    schema = group_schema(msg["group"], shown_in)
    submitted = {k: v for k, v in msg["data"].items() if v is not None and v != ""}
    try:
        clean = settings_to_celsius(schema(submitted), shown_in, options)
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    if CONF_APPLIANCE_THRESHOLDS in msg["data"]:
        from .appliances import configured_thresholds

        if configured_thresholds(clean.get(CONF_APPLIANCE_THRESHOLDS)) is None:
            connection.send_error(msg["id"], "invalid", "Use one valid threshold per power sensor.")
            return
    if {CONF_HEATING_SCENARIOS, CONF_HEATING_SCENARIO_TARGETS} & msg["data"].keys():
        from .heating_scenarios import configuration_valid

        proposed = {**options, **{k: clean.get(k) for k in msg["data"] if k in (CONF_HEATING_SCENARIOS, CONF_HEATING_SCENARIO_TARGETS)}}
        if proposed.get(CONF_HEATING_SCENARIOS) and not configuration_valid(proposed):
            connection.send_error(msg["id"], "invalid", "Use a distinct complete spoken phrase, selected heating zones and one valid temperature per zone.")
            return
    if CONF_PERSONA in clean:
        clean[CONF_PERSONA] = str(clean[CONF_PERSONA]).strip() or DEFAULT_PERSONA
    for marker in schema.schema:
        key = str(marker)
        if key not in msg["data"]:
            continue
        if key == CONF_HEALTH_IGNORE:
            merge_health_ignores(options, msg.get("health_ignore_baseline"), clean.get(key) or [])
        elif key in clean:
            options[key] = clean[key]
        elif key in entry.data:
            options[key] = None  # mask the value saved during first-time setup
        else:
            options.pop(key, None)
    from .const import fixed_settings

    options.update(fixed_settings(options))  # followers move with their switch in the same save
    from .settings_history import changed_by

    with changed_by("settings", connection.user.name, msg["group"]):
        hass.config_entries.async_update_entry(entry, options=options)
    unit = display_unit(hass, options)
    result = {"saved": msg["group"], "data": settings_in_unit(_with_defaults(options), unit),
              "temperature_unit": unit, "night_temperature_range": night_temperature_range(unit)}
    if shown_in != unit:
        fields = _all_fields(unit)
        result["temperature_fields"] = _serialize(vol.Schema(dict(fields[key] for key in STORED_IN_CELSIUS)))
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/settings/history"})
@websocket_api.require_admin
@callback
def ws_settings_history(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The last Settings changes, newest first, each with its values before and after (settings_history.py)."""
    entry = _entry(hass)
    if entry is None or entry.runtime_data.settings_history is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    options = _current(entry)
    from .settings_history import undo_options

    history = entry.runtime_data.settings_history
    items = history.listing()
    connection.send_result(msg["id"], {"items": [
        {**i, "undoable": bool(undo_options(i, options, later=history.later_fields(i["id"]))[1])}
        for i in items]})


@websocket_api.websocket_command({vol.Required("type"): "sentient/settings/undo", vol.Required("change"): int})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_settings_undo(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Put back the values one change replaced, for each field not changed again since."""
    from .const import fixed_settings
    from .settings_history import changed_by, undo_options

    entry = _entry(hass)
    history = entry.runtime_data.settings_history if entry is not None else None
    if history is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    item = history.find(msg["change"])
    if item is None:
        connection.send_error(msg["id"], "not_found", "That change is no longer in the history")
        return
    options, restored, skipped = undo_options(item, _current(entry), set(entry.data), later=history.later_fields(item["id"]))
    if restored:
        options.update(fixed_settings(options))
        with changed_by("undo", connection.user.name):
            hass.config_entries.async_update_entry(entry, options=options)
    connection.send_result(msg["id"], {"restored": restored, "skipped": skipped})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "sentient/memory/update",
        vol.Required("memory_id"): str,
        vol.Required("text"): str,
        vol.Optional("category"): vol.In(MEMORY_CATEGORIES),
        vol.Optional("pinned"): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_update_memory(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    text = msg["text"].strip()
    if not text:
        connection.send_error(msg["id"], "invalid", "A memory can't be empty")
        return
    kept = entry.runtime_data.memory.get(msg["memory_id"])
    if kept is not None and kept.level == "private":
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Only the person it belongs to can change that.")
        return
    item = entry.runtime_data.memory.update(msg["memory_id"], text, msg.get("category"))
    if item is None:
        connection.send_error(msg["id"], "not_found", "No such memory")
        return
    if "pinned" in msg:
        entry.runtime_data.memory.pin(item.id, msg["pinned"])
    connection.send_result(msg["id"], {"id": item.id, "text": item.text, "category": item.category, "pinned": item.pinned})


def _may_list(hass: HomeAssistant, entry, connection) -> list[Any]:
    """The memories this login may see listed: with people profiles on, only an administrator sees other people's."""
    from .members import active

    memory, people = entry.runtime_data.memory, active(hass)
    if people is None or connection.user.is_admin:
        return memory.items
    me = people.by_user(connection.user.id)
    return [m for m in memory.items if (owner := people.owner_of(m)) is None or (me is not None and owner == me.id)]


@websocket_api.websocket_command({vol.Required("type"): "sentient/memories"})
@page_access
@callback
def ws_list_memories(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Everything remembered, newest first (the sensor only carries the latest 50)."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    items = sorted(_may_list(hass, entry, connection), key=lambda m: m.created, reverse=True)
    from .lessons import Finder

    finder = Finder(entry.runtime_data.memory, items)
    again = {m.id: len(finder.repeats(m)) for m in finder.rules}  # corrections given more than once
    connection.send_result(
        msg["id"],
        {
            "items": [{**m.as_dict(), "told_again": again.get(m.id, 0)} for m in items],
            "categories": MEMORY_CATEGORIES,
            "admin": connection.user.is_admin,
        },
    )


# ----- camera spots --------------------------------------------------------------
def _spots_payload(entry) -> dict[str, Any]:
    spots = entry.runtime_data.spots
    return {"spots": [dict(s) for s in spots.spots.values()]}


@websocket_api.websocket_command({vol.Required("type"): "sentient/spots"})
@page_access
@callback
def ws_list_spots(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], _spots_payload(entry))


@websocket_api.websocket_command({vol.Required("type"): "sentient/spots/picture", vol.Required("camera"): cv.entity_id})
@page_access
@websocket_api.async_response
async def ws_spot_picture(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """For a camera with live video only: a frame of it to draw on. No picture means the camera's own is fine."""
    from base64 import b64encode

    from homeassistant.auth.permissions.const import POLICY_READ

    from .stills import NoStillPicture, async_live_picture

    if not connection.user.permissions.check_entity(msg["camera"], POLICY_READ):
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "You can't see that camera")
        return
    try:
        picture = await async_live_picture(hass, msg["camera"])
    except NoStillPicture:
        connection.send_result(msg["id"], {"usable": False, "picture": None})
        return
    connection.send_result(msg["id"], {
        "usable": True, "picture": f"data:image/jpeg;base64,{b64encode(picture).decode()}" if picture else None})


async def _spot_call(hass: HomeAssistant, connection, msg: dict[str, Any], job) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    try:
        result = await job(entry.runtime_data)
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], {**_spots_payload(entry), "result": result})


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/spots/learn", vol.Required("camera"): cv.entity_id, vol.Required("name"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_learn_spot(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    await _spot_call(hass, connection, msg, lambda rt: rt.spots.async_learn(msg["camera"], msg["name"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "sentient/spots/set",
        vol.Required("camera"): cv.entity_id,
        vol.Required("name"): str,
        vol.Required("box"): vol.All([vol.Coerce(float)], vol.Length(min=4, max=4)),
        vol.Optional("points"): [vol.All([vol.Coerce(float)], vol.Length(min=2, max=2))],
        vol.Optional("aliases"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_set_spot(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    async def job(rt):
        return rt.spots.set(msg["camera"], msg["name"], msg["box"], msg.get("points"), msg.get("aliases"))

    await _spot_call(hass, connection, msg, job)


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/spots/aliases", vol.Required("name"): str, vol.Required("aliases"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_spot_aliases(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    async def job(rt):
        return rt.spots.set_aliases(msg["name"], msg["aliases"])

    await _spot_call(hass, connection, msg, job)


@websocket_api.websocket_command({vol.Required("type"): "sentient/spots/forget", vol.Required("name"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_forget_spot(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    async def job(rt):
        return rt.spots.forget(msg["name"])

    await _spot_call(hass, connection, msg, job)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "sentient/look",
        vol.Required("camera"): cv.entity_id,
        vol.Required("question"): str,
        vol.Optional("spot"): str,
    }
)
@websocket_api.require_admin  # sends a camera picture to the AI
@websocket_api.async_response
async def ws_look(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Ask the AI about a camera (or one spot of it) right now."""
    await _spot_call(
        hass, connection, msg, lambda rt: rt.watches.async_look(msg["camera"], msg["question"], msg.get("spot"))
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "sentient/ask_spot",
        vol.Required("text"): str,
        vol.Optional("language", default="en"): str,
        vol.Optional("conversation_id"): vol.Any(str, None),
        vol.Optional("agent_id"): vol.Any(str, None),
    }
)
@websocket_api.require_admin  # sends a camera picture to the AI, as "Ask the camera" does
@websocket_api.async_response
async def ws_ask_spot(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """The page's Ask box: a plain question about a camera spot is answered by looking, whichever agent it uses.

    ``answer`` is None for every other question, which then goes to the agent as before."""
    from .spot_questions import async_answer

    entry = _entry(hass)
    answer = conversation_id = None
    if entry is not None and msg["language"].lower().replace("_", "-").split("-")[0] == "en":
        # Someone signed in as an administrator can already look through it on this page, exposed to Assist or not
        if found := await async_answer(hass, entry.runtime_data, msg["text"], connection.context(msg), None,
                                       msg["language"], needs_exposure=False):
            answer = found[0]
    if answer:
        conversation_id = _keep_exchange(hass, connection.context(msg), msg, answer)
    connection.send_result(msg["id"], {"answer": answer, "conversation_id": conversation_id})


def _keep_exchange(hass: HomeAssistant, context, msg: dict[str, Any], answer: str) -> str | None:
    """Add an answer given without the agent to its conversation, so "what colour is it?" makes sense next."""
    from homeassistant.components import conversation
    from homeassistant.components.conversation.chat_log import AssistantContent, async_get_chat_log

    from .conversation import _chat_session

    asked = conversation.ConversationInput(
        text=msg["text"], context=context, conversation_id=msg.get("conversation_id"), device_id=None,
        satellite_id=None, language=msg["language"], agent_id=msg.get("agent_id") or DOMAIN)
    try:
        with _chat_session(hass, asked) as session, async_get_chat_log(hass, session, asked) as log:
            log.async_add_assistant_content_without_tools(AssistantContent(agent_id=asked.agent_id, content=answer))
            return session.conversation_id
    except Exception:  # noqa: BLE001 - an answer without a history entry is still the right answer
        _LOGGER.debug("Sentient: couldn't add a camera answer to the conversation", exc_info=True)
        return msg.get("conversation_id")


# ----- motion lights ---------------------------------------------------------------
def _motion(hass: HomeAssistant, connection, msg: dict[str, Any]):
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return None
    return entry.runtime_data.motion_lights


@websocket_api.websocket_command({vol.Required("type"): "sentient/motion_lights"})
@page_access
@callback
def ws_motion_list(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if (ml := _motion(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], ml.listing())


@websocket_api.websocket_command(
    {
        vol.Required("type"): "sentient/motion_lights/save",
        vol.Required("rule"): {
            vol.Optional("id"): str,
            vol.Required("light"): cv.entity_id,
            vol.Required("motion"): vol.All(cv.ensure_list, [cv.entity_id]),
            vol.Optional("enabled"): bool,
            vol.Optional("respect_quiet"): bool,
            vol.Optional("protect_voice_override"): bool,
            vol.Optional("wait_longer"): bool,
            vol.Optional("stay_off_by_hand"): bool,
            vol.Optional("quiet_start"): vol.Any(None, str),
            vol.Optional("quiet_end"): vol.Any(None, str),
            vol.Optional("only_dark"): bool,
            vol.Optional("off_after"): vol.Coerce(float),
            vol.Optional("brightness"): vol.Coerce(int),
            vol.Optional("night_brightness"): vol.Coerce(int),
            vol.Optional("lux_sensor"): vol.Any(None, cv.entity_id),
            vol.Optional("lux_below"): vol.Coerce(float),
        },
    }
)
@websocket_api.require_admin
@callback
def ws_motion_save(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if (ml := _motion(hass, connection, msg)) is None:
        return
    try:
        ml.upsert(dict(msg["rule"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], ml.listing())


@websocket_api.websocket_command({vol.Required("type"): "sentient/motion_lights/delete", vol.Required("rule_id"): str})
@websocket_api.require_admin
@callback
def ws_motion_delete(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if (ml := _motion(hass, connection, msg)) is None:
        return
    ml.remove(msg["rule_id"])
    connection.send_result(msg["id"], ml.listing())


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/motion_lights/night", vol.Required("start"): str, vol.Required("end"): str}
)
@websocket_api.require_admin
@callback
def ws_motion_night(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if (ml := _motion(hass, connection, msg)) is None:
        return
    ml.set_night(msg["start"], msg["end"])
    connection.send_result(msg["id"], ml.listing())


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/timeline", vol.Optional("hours", default=48): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=720)),
     vol.Optional("kinds"): [str], vol.Optional("limit", default=300): vol.All(int, vol.Range(min=1, max=1000))}
)
@page_access
@callback
def ws_timeline(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    items = rt.timeline.since(msg["hours"], msg.get("kinds"), msg["limit"])
    can_replay = connection.user.is_admin and not rt.speech.guest_mode
    connection.send_result(msg["id"], {"items": [
        {**{key: value for key, value in item.items() if key != "announcement_route"},
         **({"replay_key": rt.timeline.replay_key(item)} if can_replay else {})} for item in items]})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/timeline/context",
    vol.Exclusive("incident_id", "anchor"): vol.All(str, vol.Length(min=1, max=100)),
    vol.Exclusive("event_id", "anchor"): vol.All(str, vol.Length(min=1, max=100)),
    vol.Exclusive("item_time", "anchor"): vol.All(str, vol.Length(min=1, max=100)),
    vol.Optional("item_key"): vol.All(str, vol.Length(min=64, max=64)),
    vol.Exclusive("receipt_id", "anchor"): vol.All(str, vol.Length(min=1, max=100)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_timeline_context(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Replay around an exact retained record; no live calls, actions or AI."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    if rt.speech.guest_mode:
        connection.send_error(msg["id"], "private", "Replay unavailable in guest mode")
        return
    user = await hass.auth.async_get_user(connection.user.id)
    if (_entry(hass) is not entry or entry.runtime_data is not rt or rt.speech.guest_mode
            or user is None or not user.is_active or not user.is_admin):
        connection.send_error(msg["id"], "private", "Replay unavailable")
        return
    from homeassistant.auth.permissions.const import POLICY_READ

    evidence, camera_evidence = [], []
    anchor = anchor_time = None

    from .incidents import linked_incident_evidence, retained_event_record

    def event_record(event_id, camera=None, *, at=None):
        record = retained_event_record(rt.security_events, event_id, camera, at=at)
        if record and user.permissions.check_entity(record["camera"], POLICY_READ):
            return record
        return None
    if "item_key" in msg and "item_time" not in msg:
        connection.send_error(msg["id"], "invalid", "Choose a timeline record")
        return
    if "incident_id" in msg:
        incident = next((row for row in rt.incidents.items if row.get("id") == msg["incident_id"]), None)
        if not rt.incidents.enabled or incident is None:
            connection.send_error(msg["id"], "not_found", "That incident is no longer available")
            return
        start = dt_util.parse_datetime(incident.get("start") or "")
        end = dt_util.parse_datetime(incident.get("end") or "")
        # The incident store retains at most 50 evidence rows and seven days;
        # never expose private coverage/input metadata or household identity signals.
        if end is None or end.tzinfo is None or end < dt_util.utcnow() - timedelta(days=7):
            connection.send_error(msg["id"], "not_found", "That incident is no longer available")
            return
        evidence = [
            {key: row[key] for key in ("time", "source", "kind", "status", "text") if key in row}
            for row in incident.get("evidence", [])[-50:]
        ]
        evidence.sort(key=lambda row: row.get("time", ""))
        clipwatch = rt.incidents.clipwatch
        unbound = clipwatch.legacy_unbound_incident_keys() if clipwatch is not None else set()
        seen_events = set()
        rows = incident.get("evidence", [])[-50:]
        for _, record in linked_incident_evidence(rt.security_events, rows, unbound):
            if not record or not user.permissions.check_entity(record["camera"], POLICY_READ):
                continue
            key = (record["camera"], record["event_id"])
            if key not in seen_events:
                seen_events.add(key)
                camera_evidence.append({**record, "link": "incident_record"})
    elif "event_id" in msg:
        record = event_record(msg["event_id"])
        if record is None:
            connection.send_error(msg["id"], "not_found", "That event is no longer available")
            return
        start = dt_util.parse_datetime(record["start"])
        end = dt_util.parse_datetime(record["end"]) if record["end"] else start
        camera_evidence.append({**record, "link": "selected_record"})
    elif "receipt_id" in msg:
        anchor = rt.task_inbox.timeline_anchor(msg["receipt_id"], user)
        if anchor is None:
            connection.send_error(msg["id"], "not_found", "That record is no longer available")
            return
        start = end = dt_util.parse_datetime(anchor["time"])
    elif "item_time" in msg:
        anchor_time = msg["item_time"]
        matches = [row for row in rt.timeline.items if anchor_time in (row.get("time"), row.get("last"))
                   and ("item_key" not in msg or rt.timeline.replay_key(row) == msg["item_key"])]
        # A timestamp alone remains supported for older panels only when it
        # selects one record. A changed, replaced or ambiguous row must never
        # quietly open a neighbouring record's replay instead.
        if len(matches) != 1:
            connection.send_error(msg["id"], "not_found", "That record is no longer available")
            return
        anchor = matches[0]
        start = end = dt_util.parse_datetime(anchor_time)
        # A recorded link is a camera/time candidate, not proof the alert and event depict the same person.
        if (anchor.get("event_link") == "camera/time candidate" and isinstance(anchor.get("camera"), str)
                and isinstance(anchor.get("event_id"), str)
                and (record := event_record(anchor["event_id"], anchor["camera"], at=anchor_time))):
            camera_evidence.append({**record, "link": "camera_time_candidate"})
    else:
        connection.send_error(msg["id"], "invalid", "Choose an incident or a timeline record")
        return
    if start is None or end is None or start.tzinfo is None or end.tzinfo is None \
            or end < start or end > dt_util.utcnow():
        connection.send_error(msg["id"], "invalid", "The record has an invalid time")
        return
    result = rt.timeline.context_window(start, end, anchor_item=anchor, anchor_time=anchor_time)
    connection.send_result(msg["id"], {**result, "evidence": evidence, "camera_evidence": camera_evidence})


@websocket_api.websocket_command({vol.Required("type"): "sentient/digest", vol.Optional("hours", default=24): vol.Coerce(float)})
@page_access
@websocket_api.async_response
async def ws_digest(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    try:
        result = await entry.runtime_data.upkeep.async_digest(msg["hours"], owner=connection.user.id)
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/mutes", vol.Optional("remove"): str, vol.Optional("clear"): bool,
    vol.Optional("unlearn"): str, vol.Optional("unlearn_all"): bool,
})
@page_access
@callback
def ws_mutes(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    mutes = entry.runtime_data.mutes
    if any(msg.get(k) for k in ("clear", "remove", "unlearn", "unlearn_all")) and not connection.user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Only an administrator can change what Sentient has learned")
        return
    if msg.get("clear"):
        mutes.remove(None)
    elif msg.get("remove"):
        mutes.remove(msg["remove"])
    feedback = entry.runtime_data.feedback
    if msg.get("unlearn_all"):
        feedback.reset(None)
    elif msg.get("unlearn"):
        feedback.reset(msg["unlearn"])
    connection.send_result(msg["id"], {"mutes": mutes.listing(), "learned": feedback.listing()})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/feedback/thumb", vol.Required("text"): str, vol.Optional("source"): vol.Any(str, None),
    vol.Required("up"): bool,
})
@page_access
@callback
def ws_thumb(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """A thumbs up or down on something it said."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    result = entry.runtime_data.feedback.thumb(msg["text"], msg.get("source"), msg["up"],
                                               sorted(entry.runtime_data.noticer.entities))
    entry.runtime_data.timeline.add(
        "learned", f"{'Thumbs up' if msg['up'] else 'Thumbs down'}: {msg['text'][:120]}",
        ("about " + ", ".join(result["about"])) if result["about"] else None,
    )
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/feedback/style", vol.Required("text"): str, vol.Required("note"): str,
})
@websocket_api.require_admin  # it changes the integration's settings (the style notes)
@callback
def ws_style(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """'Say it differently': a short note on how something should have been said, kept with the personality."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    opts = {**entry.data, **entry.options}
    if not opts.get(CONF_STYLE_FEEDBACK, True):
        connection.send_error(msg["id"], "off", "'Say it differently' is turned off in Sentient's settings")
        return
    note = " ".join(msg["note"].split()).strip(" .")[:120]
    if not note:
        connection.send_error(msg["id"], "invalid", "What should be different?")
        return
    notes = [n.strip() for n in str(opts.get(CONF_STYLE_NOTES) or "").splitlines() if n.strip()]
    notes = [n for n in notes if n.lower() != note.lower()] + [note]
    hass.config_entries.async_update_entry(entry, options={**opts, CONF_STYLE_NOTES: "\n".join(notes[-MAX_STYLE_NOTES:])})
    entry.runtime_data.timeline.add("learned", f"Say it differently: {note}", f"about: {msg['text'][:100]}")
    connection.send_result(msg["id"], {"notes": notes[-MAX_STYLE_NOTES:]})


# ----- named routines -------------------------------------------------------------
@websocket_api.websocket_command({vol.Required("type"): "sentient/shortcuts"})
@page_access
@callback
def ws_shortcuts(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], {"items": entry.runtime_data.shortcuts.listing()})


@websocket_api.websocket_command({vol.Required("type"): "sentient/shortcuts/save", vol.Required("item"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_shortcut_save(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    item = dict(msg["item"])
    try:
        if item.get("actions"):
            from homeassistant.helpers.script import async_validate_actions_config

            await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(item["actions"]))
        before = entry.runtime_data.shortcuts.items.get(item.get("id") or "")
        if before is not None and before.taught and item.get("actions", before.actions) != before.actions:
            item["taught"] = None  # an administrator's own steps now, like any other routine
        entry.runtime_data.shortcuts.upsert(item)
    except (vol.Invalid, ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], {"items": entry.runtime_data.shortcuts.listing()})


@websocket_api.websocket_command({vol.Required("type"): "sentient/shortcuts/delete", vol.Required("item_id"): str})
@websocket_api.require_admin
@callback
def ws_shortcut_delete(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    entry.runtime_data.shortcuts.remove(msg["item_id"])
    connection.send_result(msg["id"], {"items": entry.runtime_data.shortcuts.listing()})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/teach", vol.Optional("action"): vol.In(["start", "finish", "leave_out", "save", "cancel"]),
    vol.Optional("name"): str, vol.Optional("entity"): str,
})
@websocket_api.require_admin
@callback
def ws_teach(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """A routine learned by watching (teach.py): the same lesson as "watch this" by voice."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    teacher, action, error = entry.runtime_data.teacher, msg.get("action"), None
    if action and not teacher.enabled:
        error = "Learning by watching is switched off"
    elif action == "start":
        error = "Guest mode is on" if entry.runtime_data.speech.guest_mode else teacher.start()
    elif action == "cancel":
        teacher.cancel()
    elif action and teacher.lesson is None:
        error = "It isn't watching any more"
    elif action == "finish":
        teacher.finish()
    elif action == "leave_out":
        teacher.leave_out(msg.get("entity") or "")
    elif action == "save":
        error = teacher.propose(msg.get("name") or "") or teacher.save().get("error")
    if error:
        connection.send_error(msg["id"], "invalid", error)
        return
    connection.send_result(msg["id"], {**teacher.summary(), "items": entry.runtime_data.shortcuts.listing()})


# ----- backup ------------------------------------------------------------------------
@websocket_api.websocket_command({vol.Required("type"): "sentient/export"})
@websocket_api.require_admin
@callback
def ws_export(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .backup import export_all

    connection.send_result(msg["id"], export_all(hass, entry))


@websocket_api.websocket_command({vol.Required("type"): "sentient/backups"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backups(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], {"items": await entry.runtime_data.autobackup.async_list(),
                                       "on": bool(entry.runtime_data.options.get("auto_backup"))})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/backups/restore", vol.Required("name"): str,
    vol.Optional("settings", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_restore(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    try:
        result = await entry.runtime_data.autobackup.async_restore(msg["name"], msg["settings"])
    except (OSError, KeyError, TypeError, ValueError) as err:
        connection.send_error(msg["id"], "invalid", f"Couldn't restore that backup ({err})")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/backups/save"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_save(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], {"name": await entry.runtime_data.autobackup.async_save()})


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/import", vol.Required("data"): dict, vol.Optional("settings", default=False): bool}
)
@websocket_api.require_admin
@callback
def ws_import(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .backup import import_all

    try:
        result = import_all(hass, entry, msg["data"], msg["settings"])
    except (KeyError, TypeError, ValueError) as err:
        connection.send_error(msg["id"], "invalid", f"That doesn't look like a Sentient backup ({err})")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/energy"})
@page_access
@websocket_api.async_response
async def ws_energy(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from .energy import async_report

    try:
        connection.send_result(msg["id"], await async_report(hass, None if connection.user.is_admin else _readable(connection)))
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "failed", str(err))


@websocket_api.websocket_command({vol.Required("type"): "sentient/meters"})
@page_access
@websocket_api.async_response
async def ws_meters(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Water, gas and heat: what the meters show today against the same time over the past week."""
    from .meters import async_report

    try:
        connection.send_result(msg["id"], await async_report(hass))
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "failed", str(err))


@websocket_api.websocket_command({vol.Required("type"): "sentient/security"})
@page_access
@callback
def ws_security(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    from homeassistant.auth.permissions.const import POLICY_READ

    from .security import check, overview_ignore

    connection.send_result(msg["id"], check(
        hass, overview_ignore(hass), visible=lambda eid: connection.user.permissions.check_entity(eid, POLICY_READ)
    ))


@websocket_api.websocket_command({vol.Required("type"): "sentient/security/frigate_health"})
@page_access
@callback
def ws_frigate_health(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if (entry := _entry(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    result = {"enabled": False} if rt.speech.guest_mode else rt.frigate_health.report(connection.user)
    if connection.user.is_admin and not rt.speech.guest_mode and rt.frigate_labels.enabled:
        result["live_labels_enabled"] = True
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "sentient/security/frigate_labels"})
@websocket_api.require_admin
@callback
def ws_frigate_labels(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    if (entry := _entry(hass)) is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], entry.runtime_data.frigate_labels.report(connection.user))


@websocket_api.websocket_command({vol.Required("type"): "sentient/critical/test"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_critical_test(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], await entry.runtime_data.critical.async_test())



@websocket_api.websocket_command({vol.Required("type"): "sentient/insights"})
@page_access
@callback
def ws_insights(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """What the house has learned about heating and its doors at night."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not loaded")
        return
    rt = entry.runtime_data
    connection.send_result(msg["id"], {"heating": rt.heating.report(), "night_watch": rt.night_watch.describe(),
                                       "camera_security": rt.camsec.describe()})


@websocket_api.websocket_command({vol.Required("type"): "sentient/weekly"})
@page_access
@callback
def ws_weekly(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Make the weekly 'what I learned' report now (also kept on the timeline)."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not loaded")
        return
    connection.send_result(msg["id"], entry.runtime_data.upkeep.weekly_report())



# ----- offers, announcements, alarms, camera checks ---------------------------------------
def _items_payload(hass: HomeAssistant, entry, kind: str) -> dict[str, Any]:
    from .kinds import KINDS, belongs, store_of, summary

    meta = KINDS[kind]
    rt = entry.runtime_data
    items = [i for i in rt.lists[store_of(kind)].listing() if belongs(kind, i)]
    for item in items:
        if kind == "announce":
            item.pop("room_exclusions", None)
        item["_summary"] = summary(kind, item, hass)
    if store_of(kind) == "alarms":
        nexts = {a["id"]: a["next"] for a in rt.alarms.listing()}
        for item in items:
            item["_next"] = nexts.get(item["id"])
    out = {
        "items": items,
        "meta": {k: meta[k] for k in ("title", "icon", "blurb", "add", "schema", "labels", "defaults")},
    }
    if kind == "schedules":  # learned habits the house was asked to take over
        out["learned"] = [{"id": r.id, "text": r.describe()} for r in rt.learner.all() if getattr(r, "adopted", False)]
    return out


from .kinds import KINDS as _ALL_KINDS  # noqa: E402

_KIND = vol.In(list(_ALL_KINDS))  # every list kind, so a new one never needs adding here


@websocket_api.websocket_command({vol.Required("type"): "sentient/items", vol.Required("kind"): _KIND})
@page_access
@callback
def ws_items(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    connection.send_result(msg["id"], _items_payload(hass, entry, msg["kind"]))


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/items/save", vol.Required("kind"): _KIND, vol.Required("item"): dict}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_items_save(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    item = {k: v for k, v in dict(msg["item"]).items() if not k.startswith("_")}
    try:
        from homeassistant.helpers.script import async_validate_actions_config

        for key in ("actions", "room_actions"):
            if item.get(key):
                await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(item[key]))
        if msg["kind"] == "rules":
            from .rules import safe_actions

            if why := safe_actions(item.get("actions") or []):
                raise ValueError(why)
        from .kinds import store_of

        if store_of(msg["kind"]) == "alarms":
            item["silent"] = msg["kind"] == "schedules"  # alarms speak; automated routines just do things
            item["made_by"] = "page"  # set by an admin on the page: run as set (anything else is checked when it rings)
            item["voice_user_id"] = None
            alarms = entry.runtime_data.lists["alarms"]
            async with alarms.write_lock:
                await alarms.async_commit(lambda: alarms.upsert(item))
        elif msg["kind"] == "announce":
            # Never overwrite a confirmed rule when an already-open Settings form saves.
            item.pop("room_exclusions", None)
            announcements = entry.runtime_data.lists["announce"]
            async with announcements.write_lock:
                announcements.upsert(item)
        else:
            items = entry.runtime_data.lists[store_of(msg["kind"])]
            if msg["kind"] == "offers" and (old := items.items.get(item.get("id") or "")) is not None:
                item = entry.runtime_data.offers.edited(old, item)
            items.upsert(item)
    except OSError:
        connection.send_error(msg["id"], "storage_error", "The schedule could not be saved.")
        return
    except (vol.Invalid, ValueError, HomeAssistantError) as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], _items_payload(hass, entry, msg["kind"]))


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/items/delete", vol.Required("kind"): _KIND, vol.Required("item_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_items_delete(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .kinds import store_of

    kind = store_of(msg["kind"])
    items = entry.runtime_data.lists[kind]
    if kind == "alarms":
        try:
            async with items.write_lock:
                await items.async_commit(lambda: items.remove(msg["item_id"]))
        except OSError:
            connection.send_error(msg["id"], "storage_error", "The schedule could not be deleted.")
            return
    elif kind == "announce":
        async with items.write_lock:
            items.remove(msg["item_id"])
    else:
        items.remove(msg["item_id"])
    connection.send_result(msg["id"], _items_payload(hass, entry, msg["kind"]))


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/announcement_room_preview",
    vol.Required("announcement"): str,
    vol.Required("area"): str,
    vol.Optional("start"): str,
    vol.Optional("end"): str,
})
@websocket_api.require_admin
@callback
def ws_announcement_room_preview(hass, connection, msg):
    """Read historical speaker selections without executing an announcement."""
    from .announcement_routing import HISTORY_DAYS, exclusions, preview, resolve, timed_preview
    from .const import CONF_SPEECH_DELIVERY_HISTORY

    entry = _entry(hass)
    if entry is None or entry.runtime_data.speech.guest_mode:
        connection.send_error(msg["id"], "unavailable", "Announcement room preview is unavailable.")
        return
    rt = entry.runtime_data
    try:
        change = resolve(hass, rt.announcements.items, rt.options, "preview", msg["announcement"], msg["area"])
        if "start" in msg or "end" in msg:
            if "start" not in msg or "end" not in msg:
                raise ValueError("Supply both a start and an end time.")
            if not rt.options.get(CONF_SPEECH_DELIVERY_HISTORY, True):
                raise ValueError("Speech delivery history is off.")
            if change.area_id in exclusions(change.configuration):
                raise ValueError("That room is already excluded from this announcement.")
            result = timed_preview(rt.timeline.items, change.item_id, change.area_id, msg["start"], msg["end"])
            connection.send_result(msg["id"], result)
            return
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    total, affected, uncertain = preview(rt.timeline.items, change.item_id, change.area_id)
    connection.send_result(msg["id"], {"days": HISTORY_DAYS, "recorded": total, "affected": affected,
                                      "uncertain": uncertain, "playback_verified": False})


@websocket_api.websocket_command(
    {vol.Required("type"): "sentient/items/test", vol.Required("kind"): _KIND, vol.Required("item_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_items_test(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Try one now: ask the offer, say the announcement, ring the alarm, run the camera check."""
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    from .kinds import store_of

    rt = entry.runtime_data
    item = rt.lists[store_of(msg["kind"])].items.get(msg["item_id"])
    if item is None:
        connection.send_error(msg["id"], "not_found", "It's gone")
        return
    kind = msg["kind"]
    try:
        if kind == "offers":
            result = await rt.offers.async_ask(item, (item.get("areas") or [None])[0])
        elif kind == "announce":
            result = await rt.announcements.async_announce(item)
        elif kind == "alarms":
            result = await rt.speech.async_say(
                (item.get("message") or "").strip() or f"{item['name']}." + (f" {item['description']}." if item.get("description") else ""),
                "urgent", [s for s in item.get("speakers") or [] if hass.states.get(s)] or None, source="alarm test",
            )
            result = result.as_dict()
        elif kind == "schedules":
            from .shortcuts import async_run_actions

            await async_run_actions(hass, item.get("actions") or [], item["name"])
            result = {"ran": item["name"]}
        elif kind == "autooff":
            on = [e for e in rt.autooff.targets(item) if hass.states.get(e) and hass.states.get(e).state == "on"]
            accepted = await rt.autooff.async_switch_off(item, on, force=True)
            result = {"switched_off": accepted, "note": "Service requests accepted; physical results are not independently verified."}
        elif kind == "tidy":
            result = await rt.tidy.async_check(item, "try", force=True)
        else:
            result = await rt.checks.async_check(item, force=True)
    except Exception as err:  # noqa: BLE001
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], {**_items_payload(hass, entry, kind), "result": result})


@websocket_api.websocket_command({
    vol.Required("type"): "sentient/voice_check",
    vol.Optional("action", default="status"): vol.In(["status", "start", "start_single", "start_question", "start_cancel", "clear", "heard", "not_heard"]),
    vol.Optional("run_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_voice_check(hass: HomeAssistant, connection, msg):
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    rt = entry.runtime_data
    if rt.speech.guest_mode:
        connection.send_error(msg["id"], "private", "Voice checks are unavailable in guest mode")
        return
    if not rt.options.get(CONF_LIVE_VOICE_CHECK, True):
        connection.send_error(msg["id"], "disabled", "Enable Live voice check in Settings → Voice first")
        return
    action = msg["action"]
    try:
        if action in ("start", "start_single", "start_question", "start_cancel"):
            if not rt.options.get(CONF_SESSIONS):
                raise ValueError("Enable Conversation sessions and use the Sentient with backup agent in your voice pipeline")
            await rt.voice_checks.async_start({"start": "conversation", "start_single": "single", "start_question": "question", "start_cancel": "cancel"}[action])
        elif action == "clear":
            rt.voice_checks.stop()
        elif action in ("heard", "not_heard"):
            rt.voice_checks.confirm_heard(msg.get("run_id"), action == "heard")
        connection.send_result(msg["id"], rt.voice_checks.status())
    except ValueError as err:
        connection.send_error(msg["id"], "invalid", str(err))


@websocket_api.websocket_command({vol.Required("type"): "sentient/update_check"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update_check(hass, connection, msg):
    entry = _entry(hass)
    if entry is None:
        connection.send_error(msg["id"], "not_loaded", "Sentient is not set up")
        return
    checker = entry.runtime_data.updates
    if not checker.enabled:
        connection.send_error(msg["id"], "disabled", "Enable the update checker in Settings → Updates first")
        return
    connection.send_result(msg["id"], await checker.async_check())
