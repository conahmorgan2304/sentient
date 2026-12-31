"""Sentient — an evolving AI brain for Home Assistant."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import timedelta
import logging
from pathlib import Path
import time
from typing import Any, Callable

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import llm
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from .const import CONF_ASK_LATER, CONF_SPEECH_DELIVERY_HISTORY, CONF_AI_TASK_ENTITY, PRIORITY_URGENT
from .voice_checks import VoiceChecks
from .updates import UpdateChecker
from .sessions import Sessions
from .control import Control
from .incidents import Incidents
from .evidence import Evidence
from .ai import AIGate
from .animals import Animals
from .away import Away
from .watchdog import Watchdog
from .guard import Guard
from .screen import Screen
from .appliances import Appliances
from .const import (
    DOMAIN,
    EVENT_MODE_CHANGED,
    PARTY_STYLES,
    MEMORY_CATEGORIES,
    PRIORITIES,
    SERVICE_ADOPT,
    SERVICE_FORGET_ROUTINE,
    SERVICE_ASK,
    SERVICE_BRIEFING,
    SERVICE_CANCEL_WATCH,
    SERVICE_DISMISS_REMINDERS,
    SERVICE_FORGET,
    SERVICE_LEARN,
    SERVICE_REMIND,
    SERVICE_REMEMBER,
    SERVICE_SAY,
    SERVICE_TIDY,
    SERVICE_WATCH,
    STATIC_URL,
    FRONTEND_URL,
    PANEL_URL_PATH,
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
    CONF_DASHBOARD_HOUSE_WORKING,
    CONF_DASHBOARD_HOUSE_PLAN,
    HOUSE_PARTS,
    CONF_HEALTH_IGNORE,
    CONF_HEALTH_IGNORE_DEVICES,
    CONF_PAGE_ADMIN_ONLY,
    CONF_SIDEBAR,
    DEFAULT_SIDEBAR,
    CONF_PERSONA,
)
from .llm_api import SentientAPI
from .memory import MemoryStore
from .presence import ActivityTracker
from .learning import Learner
from .notice import Noticer
from .upkeep import Upkeep, gather_briefing
from .health import HouseHealth
from .spots import Spots
from .motion_lights import MotionLights
from .timeline import Timeline
from .notifier import Notifier
from .welcome import Welcome
from .mutes import Mutes
from .critical import CriticalAlerts
from .shortcuts import Shortcuts
from .left_open import LeftOpen
from .visitors import Visitors
from .feedback import Feedback
from .heating import Heating
from .nightwatch import NightWatch
from .followthrough import FollowThrough
from .items import Items
from .kinds import KINDS
from .offers import Offers
from .announce import Announcements
from .alarms import Alarms
from .checks import CameraChecks
from .camsecurity import CameraSecurity
from .party import Party
from .followyou import FollowYou, Loops
from .conversations import Conversations
from .curiosity import Curiosity
from .reflection import Reflection
from .drive import Drive
from .autooff import AutoOff
from .foresight import Foresight
from .sleep import Sleep
from .watches import WatchManager
from .speech import SpeechRouter

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.CONVERSATION, Platform.SENSOR, Platform.STT, Platform.SWITCH, Platform.TTS]


def _platforms(options: dict[str, Any]) -> list[Platform]:
    """Speech-to-text and text-to-speech are only loaded once an engine for them is chosen (home_speech.py)."""
    from .home_speech import CONF_STT, CONF_TTS

    unused = {Platform.STT} if not options.get(CONF_STT) else set()
    if not options.get(CONF_TTS):
        unused.add(Platform.TTS)
    return [platform for platform in PLATFORMS if platform not in unused]


async def _async_set_platforms(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Load what the settings now call for, and take away what they no longer do."""
    runtime = entry.runtime_data
    wanted = set(_platforms(runtime.options))
    if gone := runtime.platforms - wanted:
        await hass.config_entries.async_unload_platforms(entry, gone)
        runtime.platforms -= gone
    if new := wanted - runtime.platforms:
        runtime.platforms |= new  # first, so a second save meanwhile doesn't load them twice
        await hass.config_entries.async_forward_entry_setups(entry, new)


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class SentientRuntime:
    """Everything a loaded Sentient entry owns."""

    options: dict[str, Any]
    evidence: Any
    house_context: Any
    sessions: Any
    updates: Any
    voice_checks: Any
    control: Any
    household_tasks: Any
    incidents: Any
    security_events: Any
    frigate_health: Any
    frigate_labels: Any
    clip_analysis: Any
    memory: MemoryStore
    speech: SpeechRouter
    tracker: ActivityTracker
    watches: WatchManager
    noticer: Noticer
    learner: Learner
    upkeep: Upkeep
    visitors: Visitors
    spots: Spots
    health: HouseHealth
    motion_lights: MotionLights
    timeline: Timeline
    notifier: Notifier
    welcome: Welcome
    mutes: Mutes
    critical: CriticalAlerts
    shortcuts: Shortcuts
    left_open: LeftOpen
    feedback: Feedback
    suggestions: Any
    heating: Heating
    night_watch: NightWatch
    followthrough: FollowThrough
    lists: dict[str, Items]
    offers: Offers
    announcements: Announcements
    alarms: Alarms
    checks: CameraChecks
    camsec: CameraSecurity
    party: Party
    followyou: FollowYou
    loops: Loops
    conversations: Conversations
    curiosity: Curiosity
    reflection: Reflection
    drive: Drive
    autooff: AutoOff
    foresight: Foresight
    sleep: Sleep
    ai: AIGate
    appliances: Appliances
    animals: Animals
    away: Away
    selftest: Any
    rain: Any
    pets: Any
    autobackup: Any
    bins: Any
    faces: Any
    rules: Any
    clips: Any
    clipwatch: Any
    watchdog: Watchdog
    screen: Screen
    threads: Any = None  # things to ask about later
    popups: Any = None  # camera pop-ups on the wall tablets
    alert_screens: Any = None  # tablets a restart left on a door alert
    show_answers: Any = None  # clips and charts on the nearest screen beside an answer
    selfaware: Any = None  # what it can do now, and how its behaviour is going down
    heat_prog: Any = None  # the heating schedule: programmes of on/off periods for chosen heaters
    inner: Any = None  # corrections it learns from, an unusual day, next-room guesses and its thoughts
    proposals: Any = None  # settings changes it would make, waiting for a yes
    reliability: Any = None  # where the voice went wrong, turn by turn (Mind page)
    holiday: Any = None  # holiday mode
    trust: Any = None  # do, say-then-do or ask first, by kind of device
    profiles: Any = None  # room profiles
    parcels: Any = None  # outside information and parcels on their way
    maintenance: Any = None  # filters, descaling and services due by use
    cheap_power: Any = None  # cheap-electricity suggestions
    music: Any = None  # music by asking (made when first used)
    whats_new: Any = None  # what's new after an update
    usage: Any = None  # which features are used
    air: Any = None  # the air coach (air.py)
    mornings: Any = None  # mornings that follow the phones' alarms (mornings.py)
    own: Any = None  # what the house itself switched (so nothing mistakes it for a person)
    alarm_confirmations: dict = field(default_factory=dict)
    pronouncer: Any = None  # names said as they're pronounced, on their way to the voice
    personal: Any = None
    account_memory: Any = None
    ground_control: Any = None
    voice_setting_offers: dict = field(default_factory=dict)  # one read-back per authenticated conversation
    automation_pending: dict = field(default_factory=dict)  # automations read back, waiting for a yes in a later turn
    telegram_pending: dict = field(default_factory=dict)
    outside_read: dict = field(default_factory=dict)  # conversation -> the turn outside text was last read in
    dormant: set = field(default_factory=set)  # optional parts not started because they're switched off
    platforms: set = field(default_factory=set)  # what is loaded now, which Settings can change (_async_set_platforms)
    startup: dict = field(default_factory=dict)  # how long start-up took (for diagnostics)
    goals: Any = None  # goals over days or weeks
    goal_plans: Any = None  # goals it works at itself: warm within a limit, ready by a time (goal_plans.py)
    life: Any = None  # one line a day for each device, kept for years (life.py)
    house_model: Any = None  # how the rooms warm and cool, what devices cost, what's normal (house_model.py)
    meters: Any = None  # water, gas and heat meters, and the leak watch (meters.py)
    books: Any = None  # audiobooks and ebooks with bookmarks
    games: Any = None  # story games with their own memory
    tidy: Any = None  # tidy checks: cameras that notice mess
    brain: Any = None  # the database, house ledger, expectations, beliefs and learning (brain.py)
    window_heat: Any = None  # an open window turns its room's heater down (window_heating.py)
    soft_replies: Any = None  # quieter answers at night (manner.py)
    voice_runs: Any = None  # every speaker run timed end to end (voice_runs.py)
    settings_history: Any = None  # every Settings change, with undo (settings_history.py)
    reflexes: Any = None  # learn-only voice reflexes, kept over restarts (reflexes.py)
    tonight: Any = None  # "make sure everything's ready for tonight" (tonight.py)
    warnings: Any = None  # official weather and flood warnings
    inbox: Any = None  # read-only email from Home Assistant's IMAP integration
    recipes: Any = None  # recipes and cooking mode
    focus: Any = None  # focused voice tools
    freedom: Any = None  # how much each type of job may do without asking (freedom.py)
    skill_maker: Any = None  # skills it builds for itself when asked (learned_skills.py)
    members: Any = None  # people profiles: whose memory is whose, and how sure it is who's asking (members.py)
    tastes: Any = None  # the brightness and temperature people usually choose (tastes.py)
    writeups: Any = None  # faults written up with a suggested change (writeups.py)
    automation_care: Any = None  # undo, clash check and a look back for automation changes asked for (automation_care.py)
    offline_cases: Any = None  # why a device keeps going offline, looked into over days (offline_cases.py)
    teacher: Any = None  # a routine learned by watching somebody do it (teach.py)
    ideas: Any = None  # what the thinker and self-repair would do, waiting for a yes (ideas.py)
    self_repair: Any = None  # faults with a safe remedy, checked afterwards (self_repair.py)
    story: Any = None  # what happened, moment by moment: "Why?" and the story of the day (story.py)
    thinker: Any = None  # what it does with a quiet house (thinker.py)


type SentientConfigEntry = ConfigEntry[SentientRuntime]


SAY_SCHEMA = vol.Schema(
    {
        vol.Required("message"): cv.string,
        vol.Optional("priority", default="normal"): vol.In(PRIORITIES),
        vol.Optional("speaker"): vol.Any(cv.entity_ids, cv.string),
    }
)
REMEMBER_SCHEMA = vol.Schema(
    {
        vol.Required("text"): cv.string,
        vol.Optional("category", default="fact"): vol.In(MEMORY_CATEGORIES),
    }
)
FORGET_SCHEMA = vol.Schema({vol.Required("what"): cv.string})
WATCH_SCHEMA = vol.Schema(
    {
        vol.Required("what"): cv.string,
        vol.Required("entity"): cv.string,
        vol.Optional("to_state"): cv.string,
        vol.Optional("above"): vol.Coerce(float),
        vol.Optional("below"): vol.Coerce(float),
        vol.Optional("question"): cv.string,
        vol.Optional("look_for"): cv.string,
        vol.Optional("message"): cv.string,
        vol.Optional("until"): cv.string,
        vol.Optional("minutes"): vol.Coerce(float),
        vol.Optional("repeat", default=False): cv.boolean,
        vol.Optional("priority", default="normal"): vol.In(PRIORITIES),
        vol.Optional("speaker"): cv.string,
        vol.Optional("wake_on"): vol.Any(cv.entity_ids, cv.string),
        vol.Optional("spot"): cv.string,
    }
)
ASK_SCHEMA = vol.Schema(
    {
        vol.Required("question"): cv.string,
        vol.Optional("priority", default="normal"): vol.In(PRIORITIES),
        vol.Optional("speaker"): cv.string,
        vol.Optional("extra_prompt"): cv.string,
        vol.Optional("preannounce"): cv.boolean,
    }
)
REMIND_SCHEMA = vol.Schema(
    {
        vol.Required("message"): cv.string,
        vol.Optional("at"): cv.string,
        vol.Optional("minutes"): vol.Coerce(float),
        vol.Optional("speaker"): cv.string,
        vol.Optional("priority", default="urgent"): vol.In(PRIORITIES),
        vol.Optional("repeat", default=False): cv.boolean,
        vol.Optional("repeat_seconds"): vol.All(vol.Coerce(float), vol.Range(min=1)),
        vol.Optional("duration_seconds"): vol.All(vol.Coerce(float), vol.Range(min=1)),
    }
)
CANCEL_WATCH_SCHEMA = vol.Schema({vol.Required("what"): cv.string})
PARTY_SCHEMA = vol.Schema(
    {
        vol.Optional("on", default=True): cv.boolean,
        vol.Optional("style"): vol.In(PARTY_STYLES),
        vol.Optional("minutes"): vol.Coerce(float),
        vol.Optional("area"): cv.string,
        vol.Optional("lights"): cv.entity_ids,
    }
)


def _entry_options(entry: ConfigEntry) -> dict[str, Any]:
    return {**entry.data, **entry.options}


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove retired settings: WhatsApp's stored phone numbers, then pose detection's token, results and pictures."""
    if entry.version != 1:
        return False
    if entry.minor_version < 2:
        removed = {"whatsapp_enabled", "whatsapp_contacts", "whatsapp_message_script", "whatsapp_call_script"}
        hass.config_entries.async_update_entry(
            entry, minor_version=2, data={key: value for key, value in entry.data.items() if key not in removed},
            options={key: value for key, value in entry.options.items() if key not in removed},
        )
    if entry.minor_version < 3:
        from homeassistant.helpers.storage import Store

        await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.body_checks").async_remove()
        hass.config_entries.async_update_entry(
            entry, minor_version=3, options={key: value for key, value in entry.options.items() if not key.startswith("pose_")},
        )
    return True


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register the LLM API, services and the logo once."""
    hass.data.setdefault(DOMAIN, {})
    if getattr(hass, "http", None) is not None:
        from pathlib import Path

        from homeassistant.components.http import StaticPathConfig

        from .static import FrontendFiles, fingerprint

        try:
            await hass.http.async_register_static_paths(
                [
                    StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "brand"), True),
                ]
            )
            hass.http.register_view(FrontendFiles(hass))
        except RuntimeError:  # already registered (e.g. after a reload)
            pass
    hass.data[DOMAIN]["unregister_api"] = llm.async_register_api(hass, SentientAPI(hass))
    from .voice_api import GuardedAPI

    hass.data[DOMAIN]["unregister_guarded_api"] = llm.async_register_api(hass, GuardedAPI(hass))
    _register_services(hass)
    from .websocket import async_register as _register_websocket

    _register_websocket(hass)
    if "frontend" in hass.config.components and getattr(hass, "http", None) is not None:
        # dashboard cards, ready for any dashboard (custom:sentient-hub-card, custom:sentient-shows-card)
        from homeassistant.components.frontend import add_extra_js_url
        from homeassistant.loader import async_get_integration

        version = (await async_get_integration(hass, DOMAIN)).version
        # each card's address only changes when that card's file does, so a browser's saved copy of
        # the page keeps working across updates that don't touch the cards
        tags = await hass.async_add_executor_job(_card_tags, (*CARDS, SHOW))
        base = FRONTEND_URL
        # 0.80.1–0.83.0 also copied the cards into config/www/sentient: that folder is the user's, so take
        # back only the copies Sentient put there (and the folder, if that leaves it empty)
        await hass.async_add_executor_job(_remove_old_card_copies, Path(hass.config.path("www")))
        # loads with every page, with the fingerprint of the files it was opened with, so that a page left open
        # can tell that there has been an update and load itself again
        pages = hass.data[DOMAIN]["pages"] = await hass.async_add_executor_job(fingerprint)
        add_extra_js_url(hass, f"{base}/{FRESH}.js?v={pages}")
        add_extra_js_url(hass, f"{base}/{SHOW}.js?v={tags.get(SHOW, version)}")
        for card in CARDS:
            add_extra_js_url(hass, f"{base}/{card}.js?v={tags.get(card, version)}")

        # also as dashboard resources: an app or browser holding an old copy of the page loads those
        # with the dashboard, so the cards are never "not found" after an update
        async def _resources(_event=None) -> None:
            try:
                await async_register_card_resources(hass, version, tags, base)
            except Exception as err:  # noqa: BLE001 - the extra JS above still works in most places
                _LOGGER.debug("Couldn't add the cards as dashboard resources: %s", err)

        if hass.is_running:
            hass.async_create_task(_resources())
        else:
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _resources)
    return True


def scheduled_by_alarm(alarms: list[dict[str, Any]], entity_id: str, state: str, minute: int, within: int = 60) -> bool:
    """One of Sentient's own enabled, repeating alarms already switches this entity to this state at about this
    time (the heated blanket off at 23:00) — so the house switching it isn't a habit to learn or offer."""
    service = {"on": "turn_on", "off": "turn_off", "open": "open_cover", "closed": "close_cover"}.get(state)
    for alarm in alarms:
        if not alarm.get("enabled", True) or not alarm.get("days"):
            continue
        try:
            hh, mm = (int(x) for x in str(alarm.get("time") or "").split(":")[:2])
        except ValueError:
            continue
        gap = abs(hh * 60 + mm - minute)
        if min(gap, 1440 - gap) > within:
            continue
        for action in alarm.get("actions") or []:
            name = str(action.get("action") or action.get("service") or "")
            targets = (action.get("target") or {}).get("entity_id") or (action.get("data") or {}).get("entity_id") or []
            targets = [targets] if isinstance(targets, str) else list(targets)
            if entity_id in targets and service and name.endswith("." + service):
                return True
    return False


LEGACY_CARDS = ("sentient-shows-card", "sentient-hub-card", "sentient-screen-card")
HOUSE_CARD_RESOURCE = "sentient-dashboard-card"  # only the element definitions load; the 3D renderer is lazy
CARDS = (*LEGACY_CARDS, HOUSE_CARD_RESOURCE)
FRESH = "sentient-fresh"
SHOW = "sentient-show"  # what's being said, on the nearest screen (show_answers.py)
LOCAL_CARDS_URL = "/local/sentient"  # where 0.80.1–0.83.0 put copies of the cards; resources there move back


def _remove_old_card_copies(www: Path) -> list[str]:
    """Delete the card copies older versions left in config/www/sentient — only Sentient's own card files."""
    folder = www / "sentient"
    removed: list[str] = []
    if not folder.is_dir():
        return removed
    for card in LEGACY_CARDS:
        target = folder / f"{card}.js"
        try:
            if target.is_file() and f'customElements.define("{card}"' in target.read_text(errors="ignore"):
                target.unlink()
                removed.append(target.name)
        except OSError:
            pass
    try:
        if removed and not any(folder.iterdir()):
            folder.rmdir()
    except OSError:
        pass
    return removed


def _card_tags(cards: tuple[str, ...] = CARDS) -> dict[str, str]:
    """A short fingerprint of each file, for its address."""
    import hashlib
    from pathlib import Path

    out = {}
    for card in cards:
        try:
            out[card] = hashlib.md5((Path(__file__).parent / "frontend" / f"{card}.js").read_bytes()).hexdigest()[:10]  # noqa: S324
        except OSError:
            pass
    return out


async def async_register_card_resources(hass: HomeAssistant, version: str, tags: dict[str, str] | None = None,
                                        base: str = FRONTEND_URL) -> list[str]:
    """Make sure each card is a module resource on the dashboards, at this version."""
    try:
        from homeassistant.components.lovelace.const import LOVELACE_DATA
    except ImportError:
        return []
    data = hass.data.get(LOVELACE_DATA)
    resources = getattr(data, "resources", None)
    if resources is None or not hasattr(resources, "async_create_item"):
        return []  # YAML-mode resources: nothing we can add
    if not getattr(resources, "loaded", True):
        await resources.async_load()
        resources.loaded = True
    done = []
    for card in CARDS:
        # The dashboard was never copied into www by Sentient. Keep an owner’s
        # existing manual local resource untouched, and don't register twice.
        if card == HOUSE_CARD_RESOURCE and base == LOCAL_CARDS_URL:
            continue
        url = f"{base}/{card}.js?v={(tags or {}).get(card, version)}"
        # either address: one from before the cards moved to /local is updated in place
        paths = {f"{FRONTEND_URL}/{card}.js", f"{LOCAL_CARDS_URL}/{card}.js"}
        if card == HOUSE_CARD_RESOURCE:
            local = f"{LOCAL_CARDS_URL}/{card}.js"
            paths.discard(local)
            if any(str(r.get("url", "")).split("?")[0] == local for r in resources.async_items()):
                continue
        mine = [r for r in resources.async_items() if str(r.get("url", "")).split("?")[0] in paths]
        if not mine:
            await resources.async_create_item({"res_type": "module", "url": url})
            done.append(url)
            continue
        for extra in mine[1:]:
            await resources.async_delete_item(extra["id"])
        if mine[0].get("url") != url:
            await resources.async_update_item(mine[0]["id"], {"res_type": "module", "url": url})
            done.append(url)
    return done


# optional parts that only start when switched on (and start the moment they are, without a restart)
DORMANT_WHEN_OFF: dict[str, Callable[[dict[str, Any]], bool]] = {
    "books": lambda o: bool(o.get("books")),
    "games": lambda o: bool(o.get("games")),
    "recipes": lambda o: bool(o.get("recipes")),
    "goals": lambda o: bool(o.get("goals")),
    "life": lambda o: bool(o.get("life_memory")),
    "house_model": lambda o: bool(o.get("house_model")),
    "goal_plans": lambda o: bool(o.get("goal_plans") and o.get("house_model")),
    "clipwatch": lambda o: bool(o.get("clip_watch")),
    "faces": lambda o: bool(o.get("faces") or o.get("face_teach") or float(o.get("face_forget_hours") or 0) > 0),
    "rain": lambda o: bool(o.get("rain_warnings")),
    "air": lambda o: bool(o.get("air_coach")),
    "mornings": lambda o: bool(o.get("morning_alarms")),
    "parcels": lambda o: bool(o.get("outside_info") or o.get("parcel_trackers")),
    "cheap_power": lambda o: bool(o.get("price_entity")),
    "tidy": lambda o: bool(o.get("tidy_checks")),
}


async def async_setup_entry(hass: HomeAssistant, entry: SentientConfigEntry) -> bool:
    started_at = time.monotonic()
    from .const import fixed_settings

    if fix := fixed_settings(_entry_options(entry)):
        # no longer switches: the always-on ones are turned on for any house that had one off (or never set), and
        # the ones that follow another switch are set to match it
        hass.config_entries.async_update_entry(entry, options={**entry.options, **fix})
    options = _entry_options(entry)
    memory = MemoryStore(hass, entry.entry_id)
    await memory.async_load()
    memory.use_tags = bool(_entry_options(entry).get("memory_tags"))
    memory.time_aware = bool(_entry_options(entry).get("memory_time"))
    from .own import OwnActions

    own = OwnActions(hass, entry.entry_id)  # first, so everything after can mark what it does as the house's own
    await own.async_start()
    entry.async_on_unload(own.async_stop)
    timeline = Timeline(hass, entry.entry_id)
    await timeline.async_start()
    entry.async_on_unload(timeline.async_stop)
    notifier = Notifier(hass, options)
    notifier.async_start()
    entry.async_on_unload(notifier.async_stop)
    tracker = ActivityTracker(hass, options)
    await tracker.async_start()
    entry.async_on_unload(tracker.async_stop)
    speech = SpeechRouter(hass, options, tracker)
    await speech.async_load_remarks(entry.entry_id)
    await speech.async_load_deliveries(entry.entry_id)
    ai = AIGate(hass, entry.entry_id, options)
    await ai.async_start()
    watches = WatchManager(hass, entry.entry_id, options, speech)
    watches.gate = ai
    spots = Spots(hass, entry.entry_id, options)
    await spots.async_load()
    watches.spots = spots
    await watches.async_start()
    entry.async_on_unload(watches.async_stop)
    feedback = Feedback(hass, entry.entry_id)
    await feedback.async_load()
    if not options.get("local_visual_states"):
        feedback.clear_visual_reviews()
    entry.async_on_unload(feedback.async_stop)
    from .suggestions import Suggestions

    suggestions = Suggestions(hass, entry.entry_id)
    await suggestions.async_load()
    noticer = Noticer(hass, options, speech, memory, watches)
    noticer.feedback = feedback
    noticer.timeline = timeline
    ai.recovery_listeners.append(noticer.ai_recovered)
    noticer.async_start()
    entry.async_on_unload(noticer.async_stop)
    learner = Learner(hass, entry.entry_id, options, speech, tracker)
    learner.feedback = feedback
    await learner.async_start()
    entry.async_on_unload(learner.async_stop)
    upkeep = Upkeep(hass, lambda: entry.runtime_data)
    health = HouseHealth(hass, options, lambda: getattr(entry, "runtime_data", None))
    health.was_offline_before = lambda: {k.split(":", 1)[1] for k in (timeline._problems or {}) if k.startswith("offline:")}
    health.async_start()
    entry.async_on_unload(health.async_stop)
    visitors = Visitors(hass, entry.entry_id, options, speech, watches)
    await visitors.async_start()
    entry.async_on_unload(visitors.async_stop)
    timeline.attach_visitors(visitors.log)
    motion_lights = MotionLights(hass, entry.entry_id, speech)
    await motion_lights.async_load()
    motion_lights.async_start()
    entry.async_on_unload(motion_lights.async_stop)
    learner.skip = lambda: motion_lights.managed_lights
    mutes = Mutes(hass, entry.entry_id)
    await mutes.async_load()
    speech.mutes = mutes
    mutes.feedback = feedback
    critical = CriticalAlerts(hass, options, lambda: entry.runtime_data)
    left_open = LeftOpen(hass, options, lambda: entry.runtime_data)
    shortcuts = Shortcuts(hass, entry.entry_id)
    await shortcuts.async_load()
    heating = Heating(hass, entry.entry_id, options, timeline)
    heating.learner = learner
    await heating.async_start()
    entry.async_on_unload(heating.async_stop)
    night_watch = NightWatch(hass, options, lambda: entry.runtime_data)
    lists = {kind: Items(hass, entry.entry_id, kind, KINDS[kind]["defaults"]) for kind in KINDS if "view_of" not in KINDS[kind]}
    for items in lists.values():
        await items.async_load()
    get_rt = lambda: entry.runtime_data  # noqa: E731
    watches.runtime_getter = get_rt
    offers = Offers(hass, lists["offers"], get_rt)
    announcements = Announcements(hass, lists["announce"], get_rt)
    alarms = Alarms(hass, lists["alarms"], get_rt)
    from .heating_schedule import HeatingProgrammes

    prog_items = Items(hass, entry.entry_id, "heating_programmes", {"enabled": True, "heaters": [], "days": [], "periods": []})
    await prog_items.async_load()
    heat_prog = HeatingProgrammes(hass, prog_items, get_rt, entry.entry_id)
    heating.scheduled = heat_prog.covers
    heating.schedule_target = heat_prog.target_now
    heating.schedule_hours = heat_prog.hold_hours
    from .mornings import Mornings

    mornings = Mornings(hass, options, entry.entry_id, get_rt)
    heating.alarm_minute = mornings.alarm_minute
    checks = CameraChecks(hass, lists["checks"], get_rt)
    from .tidy import TidyChecks

    tidy = TidyChecks(hass, lists["tidy"], options, get_rt)
    autooff = AutoOff(hass, lists["autooff"], get_rt)
    from .rules import Rules

    rules = Rules(hass, lists["rules"], get_rt)
    camsec = CameraSecurity(hass, options, get_rt)
    party = Party(hass, entry.entry_id, options, get_rt)
    followthrough = FollowThrough(hass, speech, timeline)
    followthrough.async_start()
    entry.async_on_unload(followthrough.async_stop)
    followyou = FollowYou(hass, entry.entry_id, options, get_rt)
    loops = Loops(hass, entry.entry_id, options, get_rt)
    conversations = Conversations(hass, entry.entry_id, options)
    from .conversations import SENTIENT_ACTIONS
    from .reliability import Reliability

    reliability = Reliability(hass, entry.entry_id, options)
    reliability.actions = frozenset(SENTIENT_ACTIONS)
    conversations.reliability = reliability
    curiosity = Curiosity(hass, entry.entry_id, options, get_rt)
    reflection = Reflection(hass, entry.entry_id, options, get_rt)
    drive = Drive(hass, entry.entry_id, options, get_rt)
    foresight = Foresight(hass, entry.entry_id, options, get_rt)
    sleep = Sleep(hass, entry.entry_id, options, get_rt)
    learner.woke_on = sleep.woke_on
    appliances = Appliances(hass, entry.entry_id, options, get_rt)
    animals = Animals(hass, options, get_rt)
    away = Away(hass, entry.entry_id, options, get_rt)
    from .pets import Pets
    from .rain import Rain
    from .selftest import SelfTest

    selftest = SelfTest(hass, entry.entry_id, options, get_rt)
    rain = Rain(hass, options, get_rt, entry.entry_id)
    from .air import AirCoach

    air = AirCoach(hass, options, get_rt)
    pets = Pets(hass, options, get_rt)
    from .backup import AutoBackup

    autobackup = AutoBackup(hass, entry, options)
    from .bins import Bins

    bins = Bins(hass, options, get_rt)
    from .faces import Faces

    faces = Faces(hass, entry.entry_id, options, get_rt)
    from .clips import Clips

    clips = Clips(hass, options, get_rt)
    from .clipwatch import ClipWatch

    clipwatch = ClipWatch(hass, entry.entry_id, options, get_rt)
    visitors.frigate_describes = lambda: clipwatch.describes(visitors.camera)  # walk-ups described by Frigate's summary
    from .security_events import SecurityEvents
    from .clip_analysis import ClipAnalysis

    from .frigate_health import FrigateHealth
    from .frigate_labels import FrigateLabels

    security_events = SecurityEvents(hass, entry.entry_id, options, get_rt)
    frigate_health = FrigateHealth(hass, options)
    frigate_labels = FrigateLabels(hass, lambda: speech.guest_mode)
    clip_analysis = ClipAnalysis(get_rt)
    def _house_did() -> dict[str, set[int]]:  # away lights, and everything else the house switched itself
        out = {k: set(v) for k, v in own.times().items()}
        for entity, stamps in away.times().items():
            out.setdefault(entity, set()).update(stamps)
        return out

    learner.extra_automated = _house_did
    learner.covered = lambda entity, state, minute: scheduled_by_alarm(lists["alarms"].listing(), entity, state, minute)
    watchdog = Watchdog(hass, entry.entry_id, options, get_rt)
    screen = Screen(hass, options, get_rt)
    conversations.timeline = timeline
    guard = Guard(hass)
    guard.async_start()
    entry.async_on_unload(guard.async_stop)
    conversations.guard = guard
    notifier.on_snooze = lambda what, delay: watches.add_reminder(what, minutes=delay.total_seconds() / 60)
    appliances.async_listen()
    entry.async_on_unload(appliances.async_stop)
    noticer.skip = appliances.handles  # appliances and the rest of their device are handled locally
    shortcuts.on_run = sleep.routine_ran
    speech.on_unheard = followyou.unheard
    welcome = Welcome(hass, options, lambda: entry.runtime_data, entry.entry_id)
    await welcome.async_load()
    from .comings import Comings

    comings = Comings(hass, entry.entry_id)
    await comings.async_start()
    entry.async_on_unload(comings.async_stop)
    evidence = Evidence(hass, entry.entry_id, options)
    await evidence.async_start()
    entry.async_on_unload(evidence.async_stop)
    updates = UpdateChecker(hass)
    await updates.async_start(options)
    entry.async_on_unload(updates.stop)
    voice_checks = VoiceChecks(hass, options)
    entry.async_on_unload(voice_checks.stop)
    sessions = Sessions(options)
    await sessions.memory.async_load(hass, entry.entry_id, options)
    entry.async_on_unload(lambda: sessions.stop(clear_memory=False))
    incidents = Incidents(hass, entry.entry_id, options)
    incidents.on_authority = lambda text: timeline.add("mind", text, "cognitive core")
    incidents.faces = faces  # a face Frigate named is evidence of who it was, for the core's judgement
    incidents.clipwatch = clipwatch
    await incidents.async_start()
    entry.async_on_unload(incidents.async_stop)
    from .focus import Focus
    from .threads import Threads

    threads = Threads(hass, entry.entry_id)
    await threads.async_load()
    from .goals import Goals
    from .selfaware import SelfAware

    selfaware = SelfAware(hass, options, get_rt)
    from .innerlife import InnerLife

    inner = InnerLife(hass, entry.entry_id, options, get_rt)
    from .usage import Usage

    usage = Usage(hass, entry.entry_id, options, get_rt)
    from .whatsnew import WhatsNew

    whats_new = WhatsNew(hass, entry.entry_id, options)
    from .tariff import CheapPower

    cheap_power = CheapPower(hass, entry.entry_id, options, get_rt)
    from .maintenance import Maintenance

    maintenance = Maintenance(hass, lists["maintenance"], get_rt)
    from .world import Parcels

    parcels = Parcels(hass, entry.entry_id, options, get_rt)
    visitors.expecting = lambda: parcels.trackers != [] and parcels.expecting_today
    visitors.on_household = timeline.relabel_household_visit  # a doorstep "visitor" who was someone going out

    def door_described(visit: dict, line: str) -> None:
        notifier.door_update(timeline.describe_visit(visit), line, visit.get("kind"))

    visitors.on_described = door_described
    visitors.on_visit = lambda camera, text: incidents.add(camera, text, "visit", evidence="observed")  # bell/zone visits join the security timeline
    from .rooms import RoomProfiles

    profiles = RoomProfiles(hass, lists["rooms"])
    speech.profiles = profiles
    speech.phone = notifier
    notifier.on_sent = lambda when, title: timeline.mark(when, phoned=title)
    from .trust import Trust

    trust = Trust(hass, entry.entry_id, options, get_rt)
    learner.trust = trust
    learner.wonder = lambda q, **kw: (  # only asked when curiosity is on: otherwise it would sit unasked for good
        entry.runtime_data.curiosity.wonder(q, **kw)
        if getattr(entry.runtime_data, "curiosity", None) is not None and entry.runtime_data.curiosity.enabled else False)
    heating.trust = trust
    from .holiday import Holiday

    holiday = Holiday(hass, entry.entry_id, options, get_rt)
    speech.holiday = holiday
    notifier.holiday = holiday
    notifier.away = away
    from .proposals import Proposals

    proposals = Proposals(hass, entry, get_rt)
    await proposals.async_start()
    goals = Goals(hass, entry.entry_id, options, get_rt)
    from .meters import MeterWatch

    meters = MeterWatch(hass, entry.entry_id, options, get_rt)
    await meters.async_start()
    entry.async_on_unload(meters.async_stop)
    from .books import Books
    from .recipes import Recipes

    books = Books(hass, entry.entry_id, options, get_rt)
    recipes = Recipes(hass, entry.entry_id, options, get_rt)
    from .games import Games

    games = Games(hass, entry.entry_id, options, get_rt)
    from .house_context import HouseContext

    house_context = HouseContext(hass, lambda: entry.runtime_data)
    from .household_tasks import HouseholdTasks

    control = Control(hass, options, timeline)
    control.cognitive = incidents.cognitive  # shared, read-only comparisons; never action authority
    from .action_intents import ActionIntentMonitor

    intents = ActionIntentMonitor()
    control.intents = intents
    motion_lights.intents = intents
    autooff.intents = intents
    shortcuts.intents = intents
    shortcuts.verify = lambda: bool(entry.runtime_data.options.get("routine_verify", True))
    entry.runtime_data = SentientRuntime(
        house_context=house_context, evidence=evidence, sessions=sessions, updates=updates, voice_checks=voice_checks, control=control, household_tasks=HouseholdTasks(hass, control), incidents=incidents, security_events=security_events, frigate_health=frigate_health, frigate_labels=frigate_labels, clip_analysis=clip_analysis,
        options=options, memory=memory, speech=speech, tracker=tracker, watches=watches,
        noticer=noticer, learner=learner, upkeep=upkeep, visitors=visitors, spots=spots, health=health,
        motion_lights=motion_lights, timeline=timeline, notifier=notifier, welcome=welcome, mutes=mutes, critical=critical, shortcuts=shortcuts, left_open=left_open,
        feedback=feedback, heating=heating, night_watch=night_watch, followthrough=followthrough,
        lists=lists, offers=offers, announcements=announcements, alarms=alarms, checks=checks, camsec=camsec,
        party=party, followyou=followyou, loops=loops, conversations=conversations, curiosity=curiosity,
        reflection=reflection, drive=drive, autooff=autooff, foresight=foresight, sleep=sleep,
        ai=ai, appliances=appliances, animals=animals, watchdog=watchdog, screen=screen, away=away, suggestions=suggestions,
        selftest=selftest, rain=rain, air=air, mornings=mornings, pets=pets, autobackup=autobackup, bins=bins, faces=faces, rules=rules, clips=clips, clipwatch=clipwatch,
        threads=threads, focus=Focus(), selfaware=selfaware, inner=inner, heat_prog=heat_prog, proposals=proposals, holiday=holiday, trust=trust, profiles=profiles, parcels=parcels, maintenance=maintenance, cheap_power=cheap_power, whats_new=whats_new, usage=usage, own=own, goals=goals, books=books, games=games, recipes=recipes, tidy=tidy,
        meters=meters,
        reliability=reliability,
    )
    entry.runtime_data.intents = intents
    from .const import CONF_DOOR_CAMERA
    from .popups import Popups

    entry.runtime_data.popups = popups = Popups(hass, options, get_rt)
    visitors.on_ring = lambda trigger: popups.ring(trigger, popups.options.get(CONF_DOOR_CAMERA))
    from .alert_screens import AlertScreens

    entry.runtime_data.alert_screens = alert_screens = AlertScreens(hass, entry.entry_id, options, get_rt)
    entry.async_on_unload(alert_screens.async_stop)
    await alert_screens.async_start()
    from .show_answers import ShowAnswers

    entry.runtime_data.show_answers = ShowAnswers(hass, options, get_rt)
    from .account_memory import AccountMemory
    from .ground_control import KEY as GROUND_CONTROL_KEY, GroundControl
    from .personal import PersonalAssistance
    from .task_inbox import TaskInbox

    runtime = entry.runtime_data
    runtime.task_inbox = TaskInbox(hass, entry)
    await runtime.task_inbox.async_load()
    entry.async_on_unload(runtime.task_inbox.stop)
    runtime.account_memory = AccountMemory(hass, entry.entry_id, runtime)
    entry.async_on_unload(runtime.account_memory.stop)
    runtime.personal = PersonalAssistance(hass, entry.entry_id, runtime)
    await runtime.personal.async_load()
    entry.async_on_unload(runtime.personal.stop)
    runtime.ground_control = hass.data[GROUND_CONTROL_KEY] = GroundControl(hass)
    runtime.ground_control.configure(options)

    @callback
    def stop_ground_control() -> None:
        runtime.ground_control.stop()
        hass.data.pop(GROUND_CONTROL_KEY, None)

    entry.async_on_unload(stop_ground_control)
    house_context.configure()
    await security_events.async_start()
    entry.async_on_unload(security_events.async_stop)
    entry.async_on_unload(clip_analysis.clear)
    entry.runtime_data.control.on_result = house_context.track
    entry.async_on_unload(house_context.stop)
    frigate_health.configure(options)
    entry.async_on_unload(frigate_health.async_stop)
    frigate_labels.configure(options)
    entry.async_on_unload(frigate_labels.async_stop)
    # things that listen for events and use the runtime start only once it exists (an event during set-up
    # would otherwise find no runtime_data)
    for engine in (upkeep, critical, left_open, welcome):
        engine.async_start()
        entry.async_on_unload(engine.async_stop)
    from . import voice_id as _voice_id

    entry.async_on_unload(hass.bus.async_listen(_voice_id.EVENT_TURN, lambda event: _voice_id.record_turn(hass, event, {**entry.data, **entry.options})))
    from .conversation_quality import ConversationQuality

    quality = ConversationQuality(hass, entry.entry_id)  # kept over restarts (Mind tab: how conversations go)
    await quality.async_load(bool(options.get("voice_timing_diagnostics")))
    entry.runtime_data.conversation_quality = quality
    entry.async_on_unload(quality.async_stop)
    from .settings_history import SettingsHistory

    history = SettingsHistory(hass, entry.entry_id)  # every Settings change, with undo (settings_history.py)
    await history.async_load()
    entry.runtime_data.settings_history = history
    from .reflexes import Reflexes

    shadow = Reflexes(hass, entry.entry_id)  # learn-only voice reflexes, kept over restarts (reflexes.py)
    await shadow.async_load()
    entry.runtime_data.reflexes = shadow
    entry.async_on_unload(shadow.async_stop)
    from .voice_runs import VoiceRuns

    # every speaker run timed end to end from Home Assistant's own debug runs (Mind page, Voice Nodes, House health)
    voice_runs = VoiceRuns(hass, entry.entry_id, lambda: entry.runtime_data.options,
                           lambda: bool(getattr(entry.runtime_data.speech, "guest_mode", False)))
    await voice_runs.async_load()
    entry.runtime_data.voice_runs = voice_runs
    voice_runs.async_start()
    entry.async_on_unload(voice_runs.async_stop)
    from .manner import SoftReplies

    soft_replies = SoftReplies(hass, entry.entry_id, entry.runtime_data)
    entry.runtime_data.soft_replies = soft_replies
    await soft_replies.async_start()
    entry.async_on_unload(soft_replies.async_stop)
    from .window_heating import WindowHeating

    window_heat = WindowHeating(hass, entry.entry_id, options, get_rt)
    entry.runtime_data.window_heat = window_heat
    from .house_model import HouseModel

    house_model = HouseModel(hass, entry.entry_id, options, get_rt)
    entry.runtime_data.house_model = house_model
    from .life import Life

    life = entry.runtime_data.life = Life(hass, options, get_rt)
    from .goal_plans import GoalPlans

    goal_plans = GoalPlans(hass, entry.entry_id, options, get_rt)
    entry.runtime_data.goal_plans = goal_plans
    from .tonight import Tonight

    entry.runtime_data.tonight = Tonight(hass, options, get_rt, entry.entry_id)
    await entry.runtime_data.tonight.async_load()
    entry.async_on_unload(entry.runtime_data.tonight.async_stop)
    from .ideas import Ideas
    from .self_repair import SelfRepair
    from .thinker import Thinker

    ideas = entry.runtime_data.ideas = Ideas(hass, entry.entry_id, get_rt)
    await ideas.async_load()
    from .freedom import Freedom

    freedom = entry.runtime_data.freedom = Freedom(hass, entry.entry_id, options, get_rt)
    await freedom.async_load()
    ideas.freedom = trust.freedom = freedom
    from .automation_care import AutomationCare

    entry.runtime_data.automation_care = AutomationCare(hass, options, ideas, get_rt)
    entry.runtime_data.automation_care.async_start()
    entry.async_on_unload(entry.runtime_data.automation_care.async_stop)
    from .learned_skills import SkillMaker

    skill_maker = entry.runtime_data.skill_maker = SkillMaker(hass, entry.entry_id, options, ideas, shortcuts, get_rt)
    await skill_maker.async_load()
    entry.async_on_unload(skill_maker.async_stop)
    from .teach import Teacher

    entry.runtime_data.teacher = Teacher(hass, options, shortcuts, get_rt)
    entry.async_on_unload(entry.runtime_data.teacher.async_stop)
    from .tastes import Tastes

    tastes = entry.runtime_data.tastes = Tastes(hass, entry.entry_id, options, get_rt)
    await tastes.async_load()
    entry.async_on_unload(tastes.async_stop)
    from .members import Members

    people = entry.runtime_data.members = Members(hass, entry.entry_id, options, get_rt)
    await people.async_load()
    entry.async_on_unload(people.async_stop)
    from .writeups import WriteUps

    from .offline_cases import OfflineCases
    from .story import Story

    entry.runtime_data.story = Story(hass, options, get_rt)
    offline_cases = entry.runtime_data.offline_cases = OfflineCases(hass, entry.entry_id, options, ideas, get_rt)
    await offline_cases.async_start()
    entry.async_on_unload(offline_cases.async_stop)
    entry.runtime_data.writeups = WriteUps(hass, entry.entry_id, options, get_rt)
    await entry.runtime_data.writeups.async_load()
    self_repair = entry.runtime_data.self_repair = SelfRepair(hass, entry.entry_id, options, ideas, get_rt)
    thinker = entry.runtime_data.thinker = Thinker(hass, options, ideas, get_rt)
    engines = {"self_repair": self_repair, "thinker": thinker, "followyou": followyou, "loops": loops, "conversations": conversations, "reliability": reliability, "curiosity": curiosity,
               "reflection": reflection, "drive": drive, "foresight": foresight, "sleep": sleep, "appliances": appliances,
               "animals": animals, "watchdog": watchdog, "screen": screen, "away": away, "selftest": selftest, "rain": rain, "air": air, "mornings": mornings,
               "pets": pets, "autobackup": autobackup, "bins": bins, "faces": faces, "clipwatch": clipwatch,
               "selfaware": selfaware, "inner": inner, "heat_prog": heat_prog, "goals": goals, "books": books, "games": games, "recipes": recipes, "holiday": holiday, "trust": trust,
               "parcels": parcels, "maintenance": maintenance, "cheap_power": cheap_power, "whats_new": whats_new, "usage": usage,
               "window_heat": window_heat, "tidy": tidy, "house_model": house_model, "goal_plans": goal_plans, "life": life}
    timings: dict[str, float] = {}
    for name, engine in engines.items():
        if name in DORMANT_WHEN_OFF and not DORMANT_WHEN_OFF[name](options):
            entry.runtime_data.dormant.add(name)  # switched off: not started (it starts when switched on)
            continue
        began = time.monotonic()
        await engine.async_start()
        if engine is not appliances:
            entry.async_on_unload(engine.async_stop)
        timings[name] = time.monotonic() - began
    await party.async_start()
    entry.async_on_unload(party.async_stop)
    night_watch.async_start()
    entry.async_on_unload(night_watch.async_stop)
    for engine in (offers, announcements, alarms, checks, camsec, autooff, rules):
        engine.async_start()
        entry.async_on_unload(engine.async_stop)
    from .grading import SelfGrading

    grading = SelfGrading(hass, lambda: entry.runtime_data)  # checks the setting itself each night
    grading.async_start()
    entry.async_on_unload(grading.async_stop)
    setattr(entry.runtime_data, "grading", grading)
    from .pronounce import Pronouncer

    from .language import spoken_language

    pronouncer = Pronouncer(lambda: entry.runtime_data.options, lambda: [m.text for m in entry.runtime_data.memory.items],
                            lambda: spoken_language(hass, entry.runtime_data.options))
    entry.runtime_data.pronouncer = pronouncer
    entry.runtime_data.speech.pronounce = pronouncer
    from .brain import Brain
    from .skills import Inbox
    from .warnings_feed import Warnings

    brain = Brain(hass, entry.entry_id, options, lambda: getattr(entry, "runtime_data", None))  # None once unloaded, as during a reload
    entry.runtime_data.brain = brain
    try:
        await brain.async_start()
        entry.runtime_data.ai.cases = brain
        entry.runtime_data.noticer.brain = brain
        entry.async_on_unload(brain.async_stop)
    except Exception:  # noqa: BLE001 - the brain is an addition: Sentient still works without it
        _LOGGER.warning("Sentient's memory database could not start", exc_info=True)
        entry.runtime_data.brain = None
    entry.runtime_data.warnings = Warnings(hass, options, lambda: entry.runtime_data, entry.entry_id)
    entry.runtime_data.warnings.configure(options)
    entry.async_on_unload(entry.runtime_data.warnings.stop)
    entry.runtime_data.inbox = Inbox(hass, options)
    entry.runtime_data.inbox.configure(options)
    entry.async_on_unload(entry.runtime_data.inbox.stop)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    from homeassistant.helpers.start import async_at_started

    @callback
    def _read_manuals(_hass: HomeAssistant) -> None:
        _manual_pages(hass, entry.runtime_data, entry.runtime_data.options)

    entry.async_on_unload(async_at_started(hass, _read_manuals))
    await _async_register_panel(hass, entry)
    from .dashboard import async_register_dashboard, unregister_dashboard

    await async_register_dashboard(hass, entry)
    entry.async_on_unload(lambda: unregister_dashboard(hass, entry))
    await _async_set_platforms(hass, entry)
    entry.runtime_data.startup = {
        "seconds": round(time.monotonic() - started_at, 2),
        "slowest_parts": {k: round(v, 2) for k, v in sorted(timings.items(), key=lambda kv: -kv[1])[:5]},
        "not_started_while_off": sorted(entry.runtime_data.dormant),
    }
    if hass.data.get(PENDING_URGENT):
        entry.async_create_background_task(hass, _async_replay_pending(hass, entry.runtime_data), "sentient held speech")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SentientConfigEntry) -> bool:
    from homeassistant.util.file import WriteError

    from .language import clear_translations
    from .camwake import clear as clear_camera_wakes
    from .live_frame import clear as clear_live_frames
    from .llm_api import OPENINGS_KEY

    runtime = entry.runtime_data
    # A checked write can fail. Keep the entry usable, and let a later unload
    # retry the pending write instead of dropping watch or camera outline data.
    try:
        await runtime.spots.async_flush()
        await runtime.watches.async_flush()
        await runtime.speech.async_flush_deliveries()
        await runtime.sessions.memory.async_flush()
        await runtime.ai.async_flush()
    except (OSError, WriteError):
        _LOGGER.warning("Sentient could not save pending settings or watch data; keeping the integration loaded")
        return False

    if not await hass.config_entries.async_unload_platforms(entry, runtime.platforms):
        return False

    clear_camera_wakes(hass)
    clear_live_frames(hass)
    hass.data.pop(OPENINGS_KEY, None)
    runtime.ai.invalidate_requests()
    runtime.ai.clear_repair()
    runtime.watches.clear_camera_cache()
    runtime.task_inbox.stop()
    try:
        await runtime.task_inbox.async_flush()
    except OSError:
        _LOGGER.warning("Sentient could not save task inbox receipts before unload")
    clear_translations(runtime.ai, keep_pack=bool(runtime.options.get("remember_language_phrases")))
    runtime.control.clear_recovery()
    runtime.household_tasks.clear()
    return True


async def _async_register_panel(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Sentient's own sidebar page — part of the integration, not an editable dashboard."""
    options = _entry_options(entry)
    if not options.get(CONF_SIDEBAR, DEFAULT_SIDEBAR) or "frontend" not in hass.config.components:
        return
    from homeassistant.components import frontend, panel_custom

    from .static import page_address

    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name="sentient-panel",
        module_url=page_address(hass, "sentient-panel"),
        sidebar_title=options.get(CONF_PERSONA) or entry.title,
        sidebar_icon="mdi:brain",
        require_admin=bool(options.get(CONF_PAGE_ADMIN_ONLY)),
        config={},
    )
    entry.async_on_unload(lambda: frontend.async_remove_panel(hass, PANEL_URL_PATH))


def _manual_pages(hass: HomeAssistant, rt: Any, options: dict[str, Any]) -> None:
    """Manuals read page by page: catch up in the background when on, and clear what was read when off."""
    brain = getattr(rt, "brain", None)
    if brain is None or not getattr(brain, "started", False):
        return
    from . import manuals, pages

    if options.get("manuals") and options.get(pages.CONF_MANUALS_PAGES, True):
        hass.async_create_background_task(manuals.async_sync(hass, rt), "sentient manual pages")
    else:
        hass.async_add_executor_job(pages.clear, brain.db)


async def _async_options_updated(hass: HomeAssistant, entry: SentientConfigEntry) -> None:
    from .const import fixed_settings

    if fix := fixed_settings(_entry_options(entry)):
        # a switch with followers changed (or an old backup was restored): store the followers too; this listener
        # runs again with the finished options
        hass.config_entries.async_update_entry(entry, options={**entry.options, **fix})
        return
    options = _entry_options(entry)
    old = entry.runtime_data.options
    changed = {k for k in old.keys() | options.keys() if old.get(k) != options.get(k)}
    if not changed:
        return  # a no-op save must not interrupt active work
    if (history := entry.runtime_data.settings_history) is not None:
        try:
            if history.record(old, options, changed) is not None:
                await history.async_save()  # before any reload below starts a new runtime that loads it
        except Exception:  # noqa: BLE001 - keeping a record must never stop a setting from taking effect
            _LOGGER.debug("Sentient: settings change not recorded", exc_info=True)
    if changed <= {CONF_HEALTH_IGNORE, CONF_HEALTH_IGNORE_DEVICES}:
        for key in changed:
            if key in options:
                old[key] = options[key]
            else:
                old.pop(key, None)
        entry.runtime_data.health.async_check()
        return
    from .dashboard import CHANGE_EVENT, async_register_dashboard

    if changed & {CONF_DASHBOARD, CONF_PAGE_ADMIN_ONLY}:
        await async_register_dashboard(hass, entry)
    if options.get(CONF_DASHBOARD) or old.get(CONF_DASHBOARD):
        hass.bus.async_fire(CHANGE_EVENT)
    if changed <= {CONF_DASHBOARD, CONF_DASHBOARD_ALARM, CONF_DASHBOARD_ROOM_TEMPERATURES, CONF_DASHBOARD_TALK, CONF_DASHBOARD_GROUPS, CONF_DASHBOARD_TILES,
                   CONF_DASHBOARD_HOUSE, CONF_DASHBOARD_HOUSE_CAMERAS, CONF_DASHBOARD_HOUSE_WORKING, CONF_DASHBOARD_HOUSE_REPLAY,
                   CONF_DASHBOARD_HOUSE_GROUND, CONF_DASHBOARD_HOUSE_POWER, CONF_DASHBOARD_HOUSE_SUN, CONF_DASHBOARD_HOUSE_PLAN, *HOUSE_PARTS.values()}:
        old.update({k: options[k] for k in changed if k in options})
        for k in changed - options.keys():
            old.pop(k, None)
        entry.runtime_data.security_events.live.configure(old)  # nobody is followed on the house once it, or that part of it, is off
        return
    # Sidebar visibility changes do not affect voice permissions, camera analysis or AI tasks.
    if changed <= {CONF_SIDEBAR, CONF_PAGE_ADMIN_ONLY}:
        old.update({k: options[k] for k in changed if k in options})
        for k in changed - options.keys():
            old.pop(k, None)
        if "frontend" in hass.config.components:
            from homeassistant.components import frontend

            if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
                frontend.async_remove_panel(hass, PANEL_URL_PATH)
            await _async_register_panel(hass, entry)
        return
    from .language import clear_translations

    from .language import selected_language

    from .camwake import clear as clear_camera_wakes

    clear_camera_wakes(hass)
    entry.runtime_data.ai.invalidate_requests()
    entry.runtime_data.watches.clear_camera_cache()
    old = entry.runtime_data.options
    if old.get(CONF_AI_TASK_ENTITY) != options.get(CONF_AI_TASK_ENTITY):
        entry.runtime_data.ai.reset_provider_health()
    from .model_routing import routing_profile

    if routing_profile(old) != routing_profile(options):
        entry.runtime_data.ai.clear_routing_observations()
    from .background_trial import profile as background_profile

    if background_profile(old) != background_profile(options):
        entry.runtime_data.ai.background_trial.clear()
        entry.runtime_data.ai._save()
    keep_pack = (all(options.get(k) for k in ('remember_language_phrases', 'automatic_language', 'speak_house_language'))
                 and selected_language(hass, old) == selected_language(hass, options)
                 and old.get('ai_task_entity') == options.get('ai_task_entity'))
    clear_translations(entry.runtime_data.ai, keep_pack=keep_pack)
    entry.runtime_data.control.clear_recovery()
    entry.runtime_data.household_tasks.clear()
    if not options.get("hybrid_ai_routing") and entry.runtime_data.ai.hybrid.samples:
        entry.runtime_data.ai.hybrid.clear()
        entry.runtime_data.ai._save()
    if not options.get("voice_timing_diagnostics"):
        entry.runtime_data.ai.voice_timings.clear()
    if not options.get("voice_timing_diagnostics") and (quality := getattr(entry.runtime_data, "conversation_quality", None)):
        quality.clear()  # "Show voice timings" off: the saved conversation counts go too
    if not options.get("voice_run_health", True) and (runs := getattr(entry.runtime_data, "voice_runs", None)):
        runs.clear()  # "Time every speaker run" off: what was kept goes
    from .reflexes import CONF_REFLEXES, DEFAULT as REFLEXES_DEFAULT

    if not options.get(CONF_REFLEXES, REFLEXES_DEFAULT) and (shadow := getattr(entry.runtime_data, "reflexes", None)):
        shadow.clear()
    entry.runtime_data.voice_checks.stop()
    entry.runtime_data.followthrough.clear()
    entry.runtime_data.camsec.clear()
    entry.runtime_data.clipwatch.invalidate()
    entry.runtime_data.clips.invalidate()
    entry.runtime_data.clip_analysis.clear()
    entry.runtime_data.sessions.stop()  # settings changes invalidate pending authorisations
    entry.runtime_data.alarm_confirmations.clear()
    entry.runtime_data.notifier.invalidate_questions()
    entry.runtime_data.speech._questions.clear()
    entry.runtime_data.speech._asked.clear()
    entry.runtime_data.speech.settings_changed()
    entry.runtime_data.options = options
    from .const import CONF_RULE_OUTCOMES, CONF_RULES, CONF_TASK_INBOX

    if changed & {CONF_TASK_INBOX, "heating_energy_sensor", "heating_measurement_date"}:
        entry.runtime_data.task_inbox.clear()
        try:
            await entry.runtime_data.task_inbox.async_flush()
        except OSError:
            _LOGGER.warning("Sentient could not clear task inbox receipts on disk")

    if changed & {"local_visual_states", "local_visual_sources"}:
        entry.runtime_data.feedback.clear_visual_reviews()
    inbox = entry.runtime_data.task_inbox
    if not inbox.investigations_on() and inbox.clear_investigations():
        try:
            await inbox.async_flush()
        except OSError:
            _LOGGER.warning("Sentient could not clear background investigation receipts on disk")

    if changed & {CONF_RULE_OUTCOMES, CONF_RULES}:
        entry.runtime_data.rules.outcomes.cancel()
    entry.runtime_data.automation_pending.clear()
    entry.runtime_data.telegram_pending.clear()
    entry.runtime_data.personal.configure()
    entry.runtime_data.ground_control.configure(options)
    entry.runtime_data.memory.use_tags = bool(options.get("memory_tags"))
    entry.runtime_data.memory.time_aware = bool(options.get("memory_time"))
    if not options.get("memory_time") and entry.runtime_data.reflection.days:
        entry.runtime_data.reflection.options = options
        entry.runtime_data.reflection._keep(entry.runtime_data.reflection.last or {})  # switched off: stories deleted
    _manual_pages(hass, entry.runtime_data, options)
    entry.runtime_data.security_events.configure(options)
    entry.runtime_data.incidents.configure(options)
    entry.runtime_data.house_context.configure()
    entry.runtime_data.updates.configure(options)
    entry.runtime_data.voice_checks.options = options
    if not options.get(CONF_ASK_LATER):
        entry.runtime_data.threads.clear()  # switched off: nothing is kept to ask later
    if not options.get("privacy_log", True):
        entry.runtime_data.ai.forget_sent()  # switched off: the record of what left the house goes too
    if not options.get(CONF_SPEECH_DELIVERY_HISTORY, True):
        entry.runtime_data.speech.deliveries.clear()
    entry.runtime_data.speech.options = options
    entry.runtime_data.tracker.options = options
    entry.runtime_data.watches.configure_reminders(options)
    entry.runtime_data.noticer.options = options
    entry.runtime_data.learner.options = options
    entry.runtime_data.visitors.configure(options)
    entry.runtime_data.popups.options = options
    await entry.runtime_data.alert_screens.async_configure(options)
    entry.runtime_data.show_answers.configure(options)
    entry.runtime_data.spots.options = options
    entry.runtime_data.health.options = options
    entry.runtime_data.watchdog.options = options
    entry.runtime_data.notifier.options = options
    entry.runtime_data.welcome.options = options
    entry.runtime_data.critical.options = options
    entry.runtime_data.left_open.options = options
    entry.runtime_data.heating.options = options
    entry.runtime_data.night_watch.options = options
    entry.runtime_data.camsec.options = options
    entry.runtime_data.party.options = options
    entry.runtime_data.reliability.update_options(options)
    for name in ("sessions", "control", "evidence", "followyou", "loops", "conversations", "curiosity", "reflection", "drive", "foresight", "sleep", "ai", "appliances", "animals", "watchdog", "screen", "away", "selftest", "rain", "air", "mornings", "pets", "autobackup", "bins", "faces", "clips", "clipwatch", "selfaware", "inner", "goals", "books", "games", "recipes", "holiday", "trust", "parcels", "cheap_power", "whats_new", "usage", "window_heat", "tonight", "tidy", "meters", "house_model", "goal_plans", "life", "story"):
        getattr(entry.runtime_data, name).options = options
    if not options.get("house_scenarios") or not entry.runtime_data.house_model.enabled:
        entry.runtime_data.house_model.clear_predictions()
    entry.runtime_data.ai._save()  # persist generic-pack opt-in/out after options have changed
    if not options.get(CONF_SPEECH_DELIVERY_HISTORY, True):
        await entry.runtime_data.speech.async_flush_deliveries()
    await entry.runtime_data.sessions.memory.async_flush()
    if entry.runtime_data.options is options:
        await entry.runtime_data.sessions.memory.async_load(hass, entry.entry_id, options)
    if not entry.runtime_data.holiday.enabled:
        await entry.runtime_data.holiday.async_end("disabled in settings")
    if entry.runtime_data.window_heat is not None and not entry.runtime_data.window_heat.enabled:
        await entry.runtime_data.window_heat.async_disable()
    await entry.runtime_data.goal_plans.async_configure()
    entry.runtime_data.freedom.options = options
    entry.runtime_data.members.configure(options)
    for name in ("self_repair", "thinker", "skill_maker", "tastes", "writeups", "offline_cases", "teacher"):
        part = getattr(entry.runtime_data, name)
        part.options = options
        part.configure()  # switched off: what it had waiting goes
    entry.runtime_data.drive.async_setup_triggers()
    for name in sorted(entry.runtime_data.dormant):  # switched on just now: start it without a restart
        if DORMANT_WHEN_OFF[name](options):
            engine = getattr(entry.runtime_data, name)
            await engine.async_start()
            entry.async_on_unload(engine.async_stop)
            entry.runtime_data.dormant.discard(name)
    entry.runtime_data.frigate_health.configure(options)
    entry.runtime_data.frigate_labels.configure(options)
    if (brain := entry.runtime_data.brain) is not None:
        brain.options = options
        await brain.async_apply()
        if not options.get("ai_case_memory", True):
            brain.case_clear()
    if entry.runtime_data.warnings is not None:
        entry.runtime_data.warnings.configure(options)
    if entry.runtime_data.inbox is not None:
        entry.runtime_data.inbox.configure(options)
    hass.bus.async_fire(EVENT_MODE_CHANGED, {"options": True})  # switches refresh what they show
    await _async_set_platforms(hass, entry)
    entry.runtime_data.welcome.async_start()
    entry.runtime_data.health.async_check()
    if changed & {CONF_SIDEBAR, CONF_PAGE_ADMIN_ONLY, CONF_PERSONA} and "frontend" in hass.config.components:
        from homeassistant.components import frontend

        if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
            frontend.async_remove_panel(hass, PANEL_URL_PATH)
        await _async_register_panel(hass, entry)


def _runtime(hass: HomeAssistant) -> SentientRuntime:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("Sentient is not set up")
    return entries[0].runtime_data


PENDING_URGENT = f"{DOMAIN}_pending_urgent"
PENDING_KEEP = 5  # urgent messages kept while Sentient starts or reloads (newest kept)
PENDING_MAX_AGE = timedelta(minutes=5)


async def _async_say_from_service(rt: SentientRuntime, data: dict[str, Any]) -> Any:
    speaker = data.get("speaker")
    targets: list[str] | None = None
    if isinstance(speaker, list):
        targets = speaker
    elif isinstance(speaker, str) and speaker:
        found = rt.speech.find_speaker(speaker)
        targets = [found] if found else None
    return await rt.speech.async_say(data["message"], data["priority"], targets, source="service")


async def _async_replay_pending(hass: HomeAssistant, rt: SentientRuntime) -> None:
    """Urgent messages asked for while Sentient was starting or reloading: said now, in order, unless stale."""
    pending = hass.data.pop(PENDING_URGENT, None)
    if not pending:
        return
    now = dt_util.utcnow()
    for at, data in list(pending):
        if now - at > PENDING_MAX_AGE:
            continue  # too old to be useful now
        try:
            await _async_say_from_service(rt, data)
        except Exception:  # noqa: BLE001 - one bad message mustn't stop the rest
            _LOGGER.warning("A message held during start-up could not be said", exc_info=True)


def _register_services(hass: HomeAssistant) -> None:
    async def say(call: ServiceCall) -> ServiceResponse:
        if not hass.config_entries.async_loaded_entries(DOMAIN) and call.data.get("priority") == PRIORITY_URGENT \
                and hass.config_entries.async_entries(DOMAIN):
            # starting or reloading: an urgent message (a doorbell, a gate) is kept and said once ready
            pending = hass.data.setdefault(PENDING_URGENT, deque(maxlen=PENDING_KEEP))
            pending.append((dt_util.utcnow(), dict(call.data)))
            return {"spoken": False, "reason": "held_until_ready", "message": call.data["message"], "speakers": []}
        result = await _async_say_from_service(_runtime(hass), call.data)
        return result.as_dict()

    async def remember(call: ServiceCall) -> ServiceResponse:
        memory = _runtime(hass).memory.add(call.data["text"], call.data["category"], source="service")
        return {"saved": memory.text, "id": memory.id}

    async def forget(call: ServiceCall) -> ServiceResponse:
        memory = _runtime(hass).memory
        what = call.data["what"]  # by its id from a page; by wording, never one person's own
        removed = memory.forget(what, memory.items if memory.get(what) else memory.household())
        return {"forgotten": removed.text if removed else None}

    async def watch(call: ServiceCall) -> ServiceResponse:
        data = dict(call.data)
        created = _runtime(hass).watches.add(data.pop("what"), data.pop("entity"), **data)
        return created.summary()

    async def watch_sequence(call: ServiceCall) -> ServiceResponse:
        data = call.data
        user_id = call.context.user_id
        user = await hass.auth.async_get_user(user_id) if user_id else None
        if user_id and user is None:
            raise ServiceValidationError("The sequence watch owner is no longer available.")
        return _runtime(hass).watches.add_sequence(
            data["what"], data["sequence"], data["seconds"], data["hours"], user=user,
        ).summary()

    async def adopt_routine(call: ServiceCall) -> ServiceResponse:
        learner = _runtime(hass).learner
        routine = learner.adopt(call.data["routine"], call.data["adopt"]) if "adopt" in call.data else None
        if routine is None and "adopt" not in call.data:
            found = learner._find(call.data["routine"])
            routine = learner.adopt(found.id, not found.adopted) if found else None
        if routine is None:
            raise ServiceValidationError("No learned routine matches that")
        return {"routine": routine.describe(), "house_does_it": routine.adopted}

    async def forget_routine(call: ServiceCall) -> ServiceResponse:
        learner = _runtime(hass).learner
        if call.data.get("restore"):
            back = learner.undismiss(call.data.get("routine") or None)
            return {"restored": back, "note": "They can be learned again from the next nightly check."}
        item = learner.dismiss(call.data.get("routine") or "")
        if item is None:
            raise ServiceValidationError("No learned routine matches that")
        return {"deleted": item.describe()}

    async def briefing(call: ServiceCall) -> ServiceResponse:
        rt = _runtime(hass)
        # The service can run internally (scheduled automation) or be called
        # by a signed-in HA user. Never give a limited account opaque household
        # history or let it trigger an unrestricted household announcement.
        user_id = call.context.user_id
        user = await hass.auth.async_get_user(user_id) if user_id else None
        if user_id and (user is None or not user.is_active):
            raise ServiceValidationError("The briefing requester is no longer available.")
        restricted = user is not None and not user.is_admin
        if call.data.get("speak", True):
            if restricted:
                raise ServiceValidationError("A household-wide spoken briefing requires an administrator. Ask your voice assistant instead.")
            return await rt.upkeep.async_speak_briefing(call.data.get("priority", "normal"))
        if restricted:
            from homeassistant.auth.permissions.const import POLICY_READ

            return await gather_briefing(hass, rt, readable=lambda eid: user.is_active and user.permissions.check_entity(eid, POLICY_READ),
                                         include_history=False)
        return await gather_briefing(hass, rt)

    async def tidy(call: ServiceCall) -> ServiceResponse:
        return await _runtime(hass).upkeep.async_tidy()

    async def learn(call: ServiceCall) -> ServiceResponse:
        rt = _runtime(hass)
        await rt.learner.async_learn()
        heating = await rt.heating.async_learn()
        await rt.night_watch.async_learn()
        return {
            "routines": [r.summary() for r in rt.learner.all()],
            "heating": heating,
            "night_watch": rt.night_watch.describe(),
        }

    async def weekly_report(call: ServiceCall) -> ServiceResponse:
        return _runtime(hass).upkeep.weekly_report()

    async def party(call: ServiceCall) -> ServiceResponse:
        rt = _runtime(hass)
        if not call.data["on"]:
            return await rt.party.async_end()
        lights = call.data.get("lights") or (rt.party.lights_for(call.data["area"]) if call.data.get("area") else None)
        if call.data.get("area") and not lights:
            return {"error": f"No lights found in {call.data['area']}"}
        return await rt.party.async_party(call.data.get("style"), call.data.get("minutes"), lights)

    async def ask(call: ServiceCall) -> ServiceResponse:
        rt = _runtime(hass)
        targets = None
        if speaker := call.data.get("speaker"):
            found = rt.speech.find_speaker(speaker)
            targets = [found] if found else None
        result = await rt.speech.async_ask(
            call.data["question"], call.data["priority"], targets, source="service",
            extra_prompt=call.data.get("extra_prompt"), preannounce=call.data.get("preannounce"),
        )
        return result.as_dict()

    async def remind(call: ServiceCall) -> ServiceResponse:
        created = _runtime(hass).watches.add_reminder(
            call.data["message"], until=call.data.get("at"), minutes=call.data.get("minutes"),
            speaker=call.data.get("speaker"), priority=call.data["priority"],
            repeat=call.data["repeat"], repeat_seconds=call.data.get("repeat_seconds"),
            duration_seconds=call.data.get("duration_seconds"),
        )
        return created.summary()

    async def dismiss_reminders(call: ServiceCall) -> ServiceResponse:
        return {"dismissed": _runtime(hass).watches.dismiss_reminders(call.data.get("reminder_id"))}

    async def cancel_watch(call: ServiceCall) -> ServiceResponse:
        removed = _runtime(hass).watches.cancel(call.data["what"])
        return {"cancelled": removed.what if removed else None}

    hass.services.async_register(
        DOMAIN, SERVICE_WATCH, watch, schema=WATCH_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    async_register_admin_service(
        hass, DOMAIN, "watch_sequence", watch_sequence,
        schema=vol.Schema({
            vol.Required("what"): cv.string,
            vol.Required("sequence"): vol.All([cv.entity_id], vol.Length(min=2, max=5)),
            vol.Required("seconds"): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600)),
            vol.Optional("hours", default=12): vol.All(vol.Coerce(int), vol.Range(min=1, max=24)),
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_BRIEFING, briefing,
        schema=vol.Schema({
            vol.Optional("speak", default=True): cv.boolean,
            vol.Optional("priority", default="normal"): vol.In(PRIORITIES),
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    # admin only: rewrites the memory store
    async_register_admin_service(hass, DOMAIN, SERVICE_TIDY, tidy, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(
        DOMAIN, SERVICE_ADOPT, adopt_routine,
        schema=vol.Schema({vol.Required("routine"): cv.string, vol.Optional("adopt"): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_FORGET_ROUTINE, forget_routine,
        schema=vol.Schema({vol.Optional("routine"): cv.string, vol.Optional("restore", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, "weekly_report", weekly_report, supports_response=SupportsResponse.OPTIONAL)
    async_register_admin_service(
        hass, DOMAIN, "party", party, schema=PARTY_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    async_register_admin_service(hass, DOMAIN, SERVICE_LEARN, learn, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(
        DOMAIN, SERVICE_ASK, ask, schema=ASK_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REMIND, remind, schema=REMIND_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_DISMISS_REMINDERS, dismiss_reminders,
        schema=vol.Schema({vol.Optional("reminder_id"): cv.string}), supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_CANCEL_WATCH, cancel_watch, schema=CANCEL_WATCH_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SAY, say, schema=SAY_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    async_register_admin_service(
        hass, DOMAIN, SERVICE_REMEMBER, remember, schema=REMEMBER_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    async def reflect(call: ServiceCall) -> ServiceResponse:
        return await _runtime(hass).reflection.async_reflect()

    async def grade_answers(call: ServiceCall) -> ServiceResponse:
        from .grading import async_grade

        return await async_grade(hass, _runtime(hass), float(call.data.get("hours", 24)))

    async def house_asleep(call: ServiceCall) -> ServiceResponse:
        return await _runtime(hass).sleep.async_set(call.data["asleep"], "set by hand")

    hass.services.async_register(
        DOMAIN, "set_asleep", house_asleep, schema=vol.Schema({vol.Required("asleep"): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def show_on_screen(call: ServiceCall) -> ServiceResponse:
        return _runtime(hass).screen.show(
            call.data["message"], "service", alert=call.data.get("alert", False), camera=call.data.get("camera"),
            minutes=call.data.get("minutes"),
        )

    async def clear_screen(call: ServiceCall) -> None:
        _runtime(hass).screen.dismiss(call.data.get("card_id"))

    async def reserve_tablet_camera(call: ServiceCall) -> None:
        rt = _runtime(hass)
        rt.show_answers.close(hold=call.data["seconds"])
        await rt.alert_screens.async_reserved(call.data["tablets"], call.data["seconds"])  # before the page changes
        await rt.popups.async_reserve(call.data["tablets"], call.data["seconds"])

    async_register_admin_service(
        hass, DOMAIN, "reserve_tablet_camera", reserve_tablet_camera,
        schema=vol.Schema({
            vol.Required("tablets"): vol.All(cv.ensure_list, [cv.string], vol.Length(min=1, max=32)),
            vol.Required("seconds"): vol.All(vol.Coerce(int), vol.Range(min=1, max=600)),
        }),
    )

    async def morning_card(call: ServiceCall) -> ServiceResponse:
        rt = _runtime(hass)
        rt.screen.morning = None
        return await rt.screen.async_morning() or {}

    hass.services.async_register(
        DOMAIN, "show_on_screen", show_on_screen, supports_response=SupportsResponse.OPTIONAL,
        schema=vol.Schema({vol.Required("message"): cv.string, vol.Optional("camera"): cv.entity_id,
                           vol.Optional("minutes"): vol.Coerce(float), vol.Optional("alert"): cv.boolean}),
    )
    hass.services.async_register(DOMAIN, "clear_screen", clear_screen,
                                 schema=vol.Schema({vol.Optional("card_id"): cv.string}))
    hass.services.async_register(DOMAIN, "morning_card", morning_card, supports_response=SupportsResponse.OPTIONAL)

    async def check_now(call: ServiceCall) -> ServiceResponse:
        """Run one of the optional checks straight away (works even when its schedule is off)."""
        rt, what = _runtime(hass), call.data["what"]
        if what == "self_test":
            return await rt.selftest.async_run(force=True)
        if what == "rain":
            return await rt.rain.async_check(force=True)
        if what == "air":
            return rt.air.status()
        if what == "hutch":
            return await rt.pets.async_hutch(force=True)
        if what == "bins":
            return await rt.bins.async_check(force=True)
        if what == "faces_forget":
            # deletes from Frigate's face library: only when face recognition is on and forgetting has a time set
            from .const import CONF_FACE_FORGET_HOURS

            if not (rt.faces.enabled or rt.faces.teaching) or float(rt.options.get(CONF_FACE_FORGET_HOURS) or 0) <= 0:
                raise ServiceValidationError("Forgetting unnamed faces is off: turn on faces and set how many hours to keep "
                                         "unnamed faces in Settings first")
            return await rt.faces.async_forget_old()
        if what == "clip_watch":
            # every chosen camera, not only the first
            cams = rt.clipwatch.cameras()
            if not cams:
                return {"error": "no clip camera chosen"}
            results = {}
            for cam in cams:
                try:
                    results[cam] = await rt.clipwatch.async_latest(cam)
                except Exception as err:  # noqa: BLE001 - one camera's failure doesn't stop the others
                    results[cam] = {"error": type(err).__name__}
            return results[cams[0]] if len(cams) == 1 else {"cameras": results}
        if what == "faces":
            cams = rt.faces.teach_cameras()
            return await rt.faces.async_ask(cams[0], force=True) if cams else {"error": "no camera chosen"}
        return await rt.pets.async_cat(force=True)

    async_register_admin_service(
        hass, DOMAIN, "check_now", check_now, supports_response=SupportsResponse.OPTIONAL,
        schema=vol.Schema({vol.Required("what"): vol.In(["self_test", "rain", "air", "hutch", "cat", "bins", "faces", "faces_forget", "clip_watch"])}),
    )

    async def maintenance_done(call: ServiceCall) -> ServiceResponse:
        out = _runtime(hass).maintenance.done(call.data["job"])
        if out is None:
            raise ServiceValidationError(f"No maintenance job called {call.data['job']}")
        return out

    hass.services.async_register(DOMAIN, "maintenance_done", maintenance_done, supports_response=SupportsResponse.OPTIONAL,
                                 schema=vol.Schema({vol.Required("job"): cv.string}))

    async def notice(call: ServiceCall) -> ServiceResponse:
        """Pass something through Sentient's speech rules (and, by default, its decision whether it's worth saying)."""
        return await _runtime(hass).noticer.async_notice(
            call.data["message"], call.data.get("entity_id"), call.data["decide"], call.data["priority"])

    hass.services.async_register(
        DOMAIN, "notice", notice, supports_response=SupportsResponse.OPTIONAL,
        schema=vol.Schema({vol.Required("message"): cv.string, vol.Optional("entity_id"): cv.entity_id,
                           vol.Optional("decide", default=True): cv.boolean,
                           vol.Optional("priority", default="normal"): vol.In(["low", "normal", "urgent"])}),
    )

    async def look_ahead(call: ServiceCall) -> ServiceResponse:
        return await _runtime(hass).foresight.async_look_ahead(speak=call.data.get("speak", False))

    hass.services.async_register(
        DOMAIN, "look_ahead", look_ahead, schema=vol.Schema({vol.Optional("speak", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def drive_check(call: ServiceCall) -> ServiceResponse:
        return await _runtime(hass).drive.async_check(force=True)

    async def wonder(call: ServiceCall) -> ServiceResponse:
        rt = _runtime(hass)
        if call.data.get("dismiss"):
            rt.curiosity.dismiss(call.data["dismiss"])
        if call.data.get("question"):
            rt.curiosity.wonder(call.data["question"], source="service")
        if call.data.get("ask_now"):
            return await rt.curiosity.async_ask(force=True)
        return rt.curiosity.listing()

    async def follow_up(call: ServiceCall) -> ServiceResponse:
        d = call.data
        return _runtime(hass).loops.add(
            d["minutes"], d["about"], d.get("entity"), d.get("state"), d.get("above"), d.get("below"),
            d.get("if_done"), d.get("if_not"), d.get("speaker"),
        )

    async def cancel_follow_up(call: ServiceCall) -> ServiceResponse:
        gone = _runtime(hass).loops.cancel(call.data["about"])
        return {"cancelled": gone}

    hass.services.async_register(
        DOMAIN, "cancel_follow_up", cancel_follow_up, schema=vol.Schema({vol.Required("about"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, "reflect", reflect, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "grade_answers", grade_answers, schema=vol.Schema(
        {vol.Optional("hours", default=24): vol.All(vol.Coerce(float), vol.Range(min=1, max=168))}),
        supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "check_drive", drive_check, supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(
        DOMAIN, "wonder", wonder,
        schema=vol.Schema({vol.Optional("question"): cv.string, vol.Optional("dismiss"): cv.string,
                           vol.Optional("ask_now", default=False): cv.boolean}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, "follow_up", follow_up,
        schema=vol.Schema({
            vol.Required("minutes"): vol.All(vol.Coerce(float), vol.Range(min=1, max=1440)),
            vol.Required("about"): cv.string,
            vol.Optional("entity"): cv.entity_id,
            vol.Optional("state"): cv.string,
            vol.Optional("above"): vol.Coerce(float),
            vol.Optional("below"): vol.Coerce(float),
            vol.Optional("if_done"): cv.string,
            vol.Optional("if_not"): cv.string,
            vol.Optional("speaker"): cv.string,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def run_routine(call: ServiceCall) -> ServiceResponse:
        rt = _runtime(hass)
        result = await rt.shortcuts.async_run(call.data["name"], call.context, call.data.get("details"))
        if result.get("said") and call.data.get("speak", True):
            await rt.speech.async_say(result["said"], "urgent", source="routine")
        if not result.get("error"):
            rt.timeline.add("mode", f"Ran {result['routine']}", result.get("said") or None, decision=result.get("decision"))
        return result

    hass.services.async_register(
        DOMAIN, "run_routine", run_routine,
        schema=vol.Schema({vol.Required("name"): cv.string, vol.Optional("speak", default=True): cv.boolean,
                           vol.Optional("details"): dict}),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def hush_service(call: ServiceCall) -> ServiceResponse:
        from datetime import timedelta

        from homeassistant.util import dt as dt_util

        from .switch import hush

        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("Sentient is not set up")
        minutes = float(call.data["minutes"])
        until = dt_util.utcnow() + timedelta(minutes=minutes) if minutes > 0 else None
        hush(hass, entries[0], until)
        return {"hushed_until": until.isoformat() if until else None}

    hass.services.async_register(
        DOMAIN, "hush", hush_service,
        schema=vol.Schema({vol.Required("minutes"): vol.All(vol.Coerce(float), vol.Range(min=0, max=720))}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async def game_service(call: ServiceCall) -> ServiceResponse:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        games = getattr(entries[0].runtime_data, "games", None) if entries else None
        if games is None or not games.enabled:
            raise ServiceValidationError("Story games are switched off in Sentient's settings")
        if call.data["action"] == "stop":
            stopped = games.stop()
            return {"stopped": stopped["name"] if stopped else None}
        game = games.start(call.data.get("game") or "")
        if game is None:
            raise ServiceValidationError("No game with that name")
        return {"playing": game["name"]}

    hass.services.async_register(
        DOMAIN, "game", game_service,
        schema=vol.Schema({vol.Required("action"): vol.In(["start", "stop"]), vol.Optional("game"): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async def stop_reading(call: ServiceCall) -> ServiceResponse:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries or getattr(entries[0].runtime_data, "books", None) is None:
            raise ServiceValidationError("Sentient is not set up")
        return await entries[0].runtime_data.books.async_silence(call.data.get("speaker"))

    hass.services.async_register(
        DOMAIN, "stop_reading", stop_reading, schema=vol.Schema({vol.Optional("speaker"): cv.entity_id}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async_register_admin_service(
        hass, DOMAIN, SERVICE_FORGET, forget, schema=FORGET_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
