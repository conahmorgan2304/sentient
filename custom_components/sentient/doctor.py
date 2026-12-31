"""Setup doctor: one page that checks Sentient's setup and says what to fix.

Read-only checks, no AI calls: the AI agents, the voice pipeline, every speaker, text-to-speech and the
reading voice, the cameras Sentient uses, the Alexa skill, and the folders for books, recipes and manuals.
Each result is ok / warn / bad with one plain line on what to do. Speaking a test line on each speaker is a
separate button, since that makes a noise.
"""

from __future__ import annotations

import os
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_AI_TASK_ENTITY,
    CONF_ALEXA_SKILL,
    CONF_BOOKS,
    CONF_CLIP_CAMERAS,
    CONF_CLIP_WATCH,
    CONF_DEFAULT_SPEAKER,
    CONF_DOOR_CAMERA,
    CONF_DRIVE_CAMERA,
    CONF_FACE_TEACH_CAMERAS,
    CONF_READING_TTS,
    CONF_RECIPES,
    CONF_SPEAKERS,
    CONF_TTS_ENTITY,
    CONF_VOICE_ID,
    DOMAIN,
)
from .speaker_identity import VOICE_RECOGNITION_DOMAIN

DOWN = ("unavailable", "unknown")


def whole_camera_sensors(hass: HomeAssistant, sensors: list[str]) -> list[tuple[str, list[str]]]:
    """Frigate occupancy sensors chosen for camera security that cover a whole camera, when that camera has
    zones with the same kind of sensor: live 13 Nov, binary_sensor.gate_person_occupancy (the gate camera,
    street included) phoned four times before dawn about people walking past, while the gate zone's own
    sensor stayed off. [(sensor, [its zone sensors])]"""
    from homeassistant.helpers import entity_registry as er

    reg = er.async_get(hass)
    out = []
    for sensor in sensors:
        entry = reg.async_get(sensor)
        if entry is None or entry.platform != "frigate" or not entry.device_id or ":occupancy_sensor:" not in str(entry.unique_id):
            continue
        name = str(entry.unique_id).rsplit(":occupancy_sensor:", 1)[1]
        base, _, label = name.rpartition("_")
        siblings = [e for e in er.async_entries_for_device(reg, entry.device_id)
                    if e.platform == "frigate" and ":camera:" in str(e.unique_id)]
        cameras = {str(e.unique_id).rsplit(":camera:", 1)[1] for e in siblings}
        if base not in cameras:
            continue  # already a zone's sensor
        # the camera's zones, from Frigate's own config where the integration keeps it; otherwise zones that
        # Home Assistant put on the camera's device
        config = ((hass.data.get("frigate") or {}).get(entry.config_entry_id) or {}).get("config") or {}
        zone_names = set(((config.get("cameras") or {}).get(base) or {}).get("zones") or {})
        zones = []
        for e in reg.entities.get_entries_for_config_entry_id(entry.config_entry_id):
            uid = str(e.unique_id)
            if e.domain != "binary_sensor" or ":occupancy_sensor:" not in uid or e.entity_id == sensor or e.disabled_by:
                continue
            zone, _, kind = uid.rsplit(":occupancy_sensor:", 1)[1].rpartition("_")
            if kind == label and zone not in cameras and (zone in zone_names or e.device_id == entry.device_id):
                zones.append(e.entity_id)
        if zones:
            out.append((sensor, sorted(zones)))
    return out


def street_facing_whole_camera(hass: HomeAssistant, opts: dict[str, Any]) -> list[tuple[str, list[str]]]:
    """whole_camera_sensors for the camera security sensors, leaving out those marked inside the boundary: a
    camera behind the fence (the garden, the shed) only sees the property, so its whole-camera sensor is right."""
    inside = set(opts.get("camera_security_inside") or [])
    return whole_camera_sensors(hass, [s for s in opts.get("camera_security_sensors") or [] if s not in inside])


def _row(area: str, name: str, status: str, detail: str, fix: str = "") -> dict[str, str]:
    return {"area": area, "name": name, "status": status, "detail": detail, "fix": fix}


def _name(hass: HomeAssistant, entity_id: str) -> str:
    st = hass.states.get(entity_id)
    return st.name if st else entity_id


def _llm_apis(hass: HomeAssistant, agent: str) -> list[str] | None:
    """The 'Control Home Assistant' choices of a conversation agent, when they can be read."""
    entry = er.async_get(hass).async_get(agent)
    if entry is None or not entry.config_entry_id:
        return None
    cfg = hass.config_entries.async_get_entry(entry.config_entry_id)
    if cfg is None:
        return None
    sub = cfg.subentries.get(entry.config_subentry_id) if getattr(entry, "config_subentry_id", None) else None
    apis = (sub.data if sub else cfg.options).get("llm_hass_api")
    if apis is None:
        return None
    return [apis] if isinstance(apis, str) else list(apis)


def folders(rt: Any) -> dict[str, str | None]:
    opts = rt.options
    return {
        "Books folder": rt.books.folder() if opts.get(CONF_BOOKS) and getattr(rt, "books", None) else None,
        "Recipes folder": rt.recipes._folder()[0] if opts.get(CONF_RECIPES) and getattr(rt, "recipes", None) else None,
    }


def _pipeline_row(hass: HomeAssistant, pipeline: Any, agent: str | None, name: str,
                  require_voice_id: bool) -> dict[str, str]:
    reg = er.async_get(hass)
    engine = pipeline.conversation_engine
    wrapper = reg.async_get(engine) if engine else None
    uses_voice_id = bool(wrapper and wrapper.platform == VOICE_RECOGNITION_DOMAIN)
    cfg = hass.config_entries.async_get_entry(wrapper.config_entry_id) if uses_voice_id and wrapper.config_entry_id else None
    passes_to = cfg.options.get("conversation_agent") if cfg else None
    downstream = passes_to if uses_voice_id else engine
    answers = reg.async_get(downstream) if downstream else None
    used = _name(hass, engine) if engine else "no conversation agent"
    if passes_to:
        used += f", which passes requests to {_name(hass, passes_to)}"

    problem = fix = ""
    if uses_voice_id and (cfg is None or cfg.state is not ConfigEntryState.LOADED):
        problem = "Voice Recognition is unavailable."
        fix = "Settings → Devices & services → Sentient Voice Recognition."
    elif uses_voice_id or require_voice_id:
        stt_id = getattr(pipeline, "stt_engine", None)
        stt = reg.async_get(stt_id) if stt_id else None
        if not uses_voice_id or not stt or stt.platform != VOICE_RECOGNITION_DOMAIN or stt.config_entry_id != cfg.entry_id:
            problem = "Voice Recognition needs both its speech-to-text and conversation adapters on this pipeline."
            fix = "Settings → Voice assistants → set Speech-to-text and Conversation agent to Sentient Voice Recognition."
        elif not cfg.options.get("local_speaker"):
            problem = "Voice Recognition's local speaker handoff is off."
            fix = "Settings → Devices & services → Sentient Voice Recognition → Let Sentient identify speakers locally."
    if not problem and not (downstream and ((answers and answers.platform == DOMAIN) or downstream == agent)):
        problem = "The pipeline does not route to a Sentient agent."
        fix = ("Settings → Devices & services → Sentient Voice Recognition → Conversation agent: '… with backup'."
               if uses_voice_id else "Settings → Voice assistants → Conversation agent: '… with backup'.")
    if not problem and uses_voice_id and getattr(pipeline, "prefer_local_intents", False):
        problem = "Local commands can skip the Voice Recognition conversation adapter."
        fix = "Settings → Voice assistants → turn off Prefer handling commands locally to check every voice request."
    return _row("Voice", name, "warn" if problem else "ok", f"Uses {used}. {problem}".rstrip(), fix)


def _satellite_pipeline(hass: HomeAssistant, speaker: str, preferred: Any) -> Any | None:
    """Resolve the satellite's configured selector the same way Assist does."""
    from homeassistant.components.assist_pipeline import async_get_pipelines
    from homeassistant.components.assist_pipeline.const import OPTION_PREFERRED
    from homeassistant.components.assist_satellite import DATA_COMPONENT

    component = hass.data.get(DATA_COMPONENT)
    satellite = component.get_entity(speaker) if component is not None else None
    if satellite is None:
        return None
    if not (select := satellite.pipeline_entity_id):
        return preferred
    state = hass.states.get(select)
    if state is None or state.state in DOWN:
        return None
    if state.state == OPTION_PREFERRED:
        return preferred
    matches = [p for p in async_get_pipelines(hass) if p.name == state.state]
    return matches[0] if len(matches) == 1 else None


def _ai_task_row(hass: HomeAssistant, task: str | None, readable) -> dict[str, str]:
    """Check the route Generate Data actually uses, not just any ai_task state.

    A successful state check is configuration evidence only; the Doctor never
    sends a generation request to test connectivity.
    """
    fix = "Settings → Brain → choose a working AI task entity."
    default = not task
    unverified = ("Home Assistant's default AI task could not be verified." if default
                  else "The selected AI task could not be verified.")
    preferences = None
    try:
        from homeassistant.components.ai_task.const import AITaskEntityFeature, DATA_COMPONENT, DATA_PREFERENCES
    except ImportError:  # older or incomplete Home Assistant, no verified route
        if not default or hass.states.async_entity_ids("ai_task"):
            return _row("AI", "AI task entity", "warn", unverified, fix)
    else:
        preferences = hass.data.get(DATA_PREFERENCES)
    if default:
        if preferences is None or not hasattr(preferences, "gen_data_entity_id"):
            if not hass.states.async_entity_ids("ai_task"):
                return _row("AI", "AI task entity", "warn", "No AI task entity — cameras, briefings and summaries can't use the AI.",
                            "Add one with your AI integration (Google, OpenAI…), then pick it in Settings → Brain.")
            return _row("AI", "AI task entity", "warn", unverified, fix)
        task = preferences.gen_data_entity_id
        if not task:
            if not hass.states.async_entity_ids("ai_task"):
                return _row("AI", "AI task entity", "warn", "No AI task entity — cameras, briefings and summaries can't use the AI.",
                            "Add one with your AI integration (Google, OpenAI…), then pick it in Settings → Brain.")
            return _row("AI", "AI task entity", "warn", "No default data-generating AI task is selected.", fix)
    if not isinstance(task, str) or not task.startswith("ai_task.") or not readable(task):
        return _row("AI", "AI task entity", "warn", unverified, fix)
    # HA Generate Data resolves the exact explicit OR preferred entity from the
    # loaded component. An image-only task can have a recent activity date,
    # and an orphaned state can remain after its entity is no longer loaded.
    component = hass.data.get(DATA_COMPONENT)
    getter = getattr(component, "get_entity", None)
    if not callable(getter):
        return _row("AI", "AI task entity", "warn", unverified, fix)
    entity = getter(task)
    if entity is None:
        return _row("AI", "AI task entity", "bad", f"{task} isn't available — camera looks, briefings and summaries need it.", fix)
    if not ((getattr(entity, "supported_features", 0) or 0) & AITaskEntityFeature.GENERATE_DATA):
        return _row("AI", "AI task entity", "bad", f"{_name(hass, task)} cannot generate data.", fix)
    state = hass.states.get(task)
    if state is None or state.state == "unavailable":
        return _row("AI", "AI task entity", "bad", f"{task} isn't available — camera looks, briefings and summaries need it.", fix)
    if state.state == "unknown":
        # AI Task state is its last activity, not its connectivity. A newly
        # added provider has no timestamp until Generate Data is attempted.
        return _row("AI", "AI task entity", "warn", task,
                    "An AI task showing Unknown may not have run yet. Test it directly in Home Assistant.")
    return _row("AI", "AI task entity", "ok", f"Home Assistant's default: {_name(hass, task)}" if default else _name(hass, task))


def check(hass: HomeAssistant, rt: Any, found: dict[str, bool] | None = None, *, readable=lambda _entity: True) -> list[dict[str, str]]:
    from .conversation import find_ai_agent

    opts = rt.options
    out: list[dict[str, str]] = []

    # --- the AI ------------------------------------------------------------------------------
    agent = find_ai_agent(hass, opts, None)
    if agent is None:
        out.append(_row("AI", "Voice AI agent", "bad", "No AI conversation agent found for Sentient to use.",
                        "Settings → Voice & sound → choose your AI agent (or Settings → This page → Ask box agent)."))
    elif (st := hass.states.get(agent)) is None or st.state in DOWN:
        out.append(_row("AI", "Voice AI agent", "bad", f"{_name(hass, agent)} isn't available.", "Check that integration in Settings → Devices & services."))
    else:
        apis = _llm_apis(hass, agent)
        if apis is not None and "sentient" not in apis and "sentient_guarded" not in apis:
            out.append(_row("AI", "Voice AI agent", "warn", f"{_name(hass, agent)} doesn't have Sentient ticked, so it can't use the house's memory or tools.",
                            "Settings → Voice assistants → that agent → Control Home Assistant → tick Sentient."))
        else:
            out.append(_row("AI", "Voice AI agent", "ok", f"{_name(hass, agent)}" + (" with Sentient ticked." if apis else ".")))
    from .repair_advice import inspect as inspect_repairs

    for advice in inspect_repairs(hass, rt):
        row = _row("Repair suggestions", advice.name, "warn", advice.detail, advice.next_check)
        row["code"] = advice.code
        out.append(row)
    out.append(_ai_task_row(hass, opts.get(CONF_AI_TASK_ENTITY), readable))

    # --- the voice pipeline ------------------------------------------------------------------
    try:
        from homeassistant.components.assist_pipeline import async_get_pipeline

        preferred = async_get_pipeline(hass)
    except Exception:  # noqa: BLE001 - Assist may not be configured
        preferred = None
    require_voice_id = bool(opts.get(CONF_VOICE_ID))
    if preferred is not None:
        out.append(_pipeline_row(hass, preferred, agent, "Voice pipeline", require_voice_id))
    for speaker in opts.get(CONF_SPEAKERS) or []:
        if not speaker.startswith("assist_satellite."):
            continue
        name = f"{_name(hass, speaker)} voice pipeline"
        try:
            pipeline = _satellite_pipeline(hass, speaker, preferred)
        except (ImportError, KeyError, RuntimeError):
            pipeline = None
        if pipeline is None:
            out.append(_row("Voice", name, "warn", "The speaker's assigned pipeline could not be verified.",
                            "Check the speaker's Assist pipeline in Settings → Devices & services."))
        else:
            out.append(_pipeline_row(hass, pipeline, agent, name, require_voice_id))

    # --- speakers ------------------------------------------------------------------------------
    speakers = list(opts.get(CONF_SPEAKERS) or [])
    if not speakers:
        out.append(_row("Speakers", "Speakers", "bad", "No speakers chosen, so Sentient can't say anything.", "Settings → Voice & sound → Speakers."))
    for sp in speakers:
        st = hass.states.get(sp)
        if st is None:
            out.append(_row("Speakers", sp, "bad", "This speaker doesn't exist any more.", "Remove it in Settings → Voice & sound → Speakers."))
        elif st.state in DOWN:
            out.append(_row("Speakers", st.name, "bad", "Offline.", "Check it's powered and connected."))
        elif sp.startswith("media_player.") and (er.async_get(hass).async_get(sp) or None) and \
                er.async_get(hass).async_get(sp).platform != "alexa_media" and not opts.get(CONF_TTS_ENTITY):
            out.append(_row("Speakers", st.name, "bad", "A media player needs a text-to-speech service to talk.",
                            "Settings → Voice & sound → Speakers & volume → Voice for other speakers."))
        else:
            out.append(_row("Speakers", st.name, "ok", "Ready."))
    default = opts.get(CONF_DEFAULT_SPEAKER)
    if speakers and not default:
        out.append(_row("Speakers", "Default speaker", "warn", "No default speaker: when nobody's been seen, nothing is said.",
                        "Settings → Voice & sound → Default speaker."))
    if (tts := opts.get(CONF_TTS_ENTITY)) and hass.states.get(tts) is None:
        out.append(_row("Speakers", "Text-to-speech", "bad", f"{tts} doesn't exist.", "Choose another in Settings → Voice & sound."))
    if opts.get(CONF_BOOKS) and (voice := opts.get(CONF_READING_TTS)):
        recent = len(getattr(rt.speech, "reading_fallbacks", []) or [])
        if hass.states.get(voice) is None:
            out.append(_row("Speakers", "Reading voice", "bad", f"{voice} doesn't exist.", "Settings → Books & recipes → Reading voice."))
        elif recent:
            out.append(_row("Speakers", "Reading voice", "warn", f"It has failed {recent} time{'s' if recent > 1 else ''} recently and the usual voice read instead.",
                            "Try another voice with TRY THE VOICE; free voices can be slow."))
        else:
            out.append(_row("Speakers", "Reading voice", "ok", _name(hass, voice)))

    # --- cameras ---------------------------------------------------------------------------------
    cams = {opts.get(CONF_DOOR_CAMERA), opts.get(CONF_DRIVE_CAMERA), *(opts.get(CONF_FACE_TEACH_CAMERAS) or [])}
    if opts.get(CONF_CLIP_WATCH):
        cams |= set(opts.get(CONF_CLIP_CAMERAS) or [])
    for cam in sorted(c for c in cams if c):
        st = hass.states.get(cam)
        if st is None:
            out.append(_row("Cameras", cam, "bad", "This camera doesn't exist any more.", "Choose another in the camera settings."))
        elif st.state in DOWN:
            out.append(_row("Cameras", st.name, "warn", "Unavailable right now — asleep or offline.",
                            "If it's a battery camera, add a wake action under Sleepy cameras."))
        else:
            out.append(_row("Cameras", st.name, "ok", "Live."))

    if opts.get("camera_security"):
        for sensor, zones in street_facing_whole_camera(hass, opts):
            out.append(_row("Cameras", _name(hass, sensor), "warn",
                            "This sensor counts anyone the whole camera sees, so people passing in the street set off "
                            "camera security too.",
                            f"Settings → Cameras → Camera security: choose its zone sensor instead ({', '.join(zones[:2])})."))

    # --- Alexa -----------------------------------------------------------------------------------
    if opts.get(CONF_ALEXA_SKILL):
        out.append(_row("Alexa", "Alexa skill", "ok" if agent else "bad",
                        "Questions through Alexa go to " + (_name(hass, agent) if agent else "no AI agent") + ".",
                        "" if agent else "Choose your AI agent in Settings, as above."))

    # --- folders (whether they exist was looked up off the event loop) ---------------------------
    for label, path in folders(rt).items():
        if path is None:
            continue
        here = (found or {}).get(label, False)
        out.append(_row("Folders", label, "ok" if here else "warn", "Found." if here else "Not there yet.",
                        "" if here else f"Create '{os.path.basename(path)}' in Home Assistant's media folder."))
    return out


async def _offline_rows(hass: HomeAssistant, rt: Any, readable=lambda _entity: True) -> list[dict[str, Any]]:
    """Inspect the actual selected pipeline(s) on demand, without exercising them."""
    from .offline_readiness import MAX_SPEAKERS, Inspector, allowed, config_candidate
    from .request_evidence import privacy_stamp

    options, stamp = rt.options, privacy_stamp(rt)

    def current():
        return (rt.options is options and privacy_stamp(rt) == stamp
                and not getattr(getattr(rt, "speech", None), "guest_mode", False))

    if not current():
        return []
    try:
        from homeassistant.components.assist_pipeline import async_get_pipeline

        preferred = async_get_pipeline(hass)
    except Exception:  # noqa: BLE001 - Assist may not be configured
        preferred = None
    inspector = Inspector(hass, rt, readable)
    groups = [("Without the internet", preferred, [])]
    speakers = list(dict.fromkeys(s for s in options.get(CONF_SPEAKERS, []) or []
                                 if isinstance(s, str) and s.startswith("assist_satellite.")))
    for speaker in speakers[:MAX_SPEAKERS]:
        if not allowed(hass, rt, speaker, readable):
            continue
        try:
            pipeline = _satellite_pipeline(hass, speaker, preferred)
        except (ImportError, KeyError, RuntimeError):
            pipeline = None
        same = next((group for group in groups if pipeline is not None and
                     (group[1] is pipeline or (getattr(pipeline, "id", None) and
                      getattr(group[1], "id", None) == pipeline.id))), None)
        if same:
            same[2].append(speaker)
        else:
            groups.append((f"Without the internet · {speaker}", pipeline, [speaker]))
    rows = []
    for index, (title, pipeline, assigned) in enumerate(groups):
        report = await inspector.pipeline(pipeline)
        if not current():
            return []
        candidate = config_candidate(report)
        row = _row("Voice", title, "info",
                   "Configuration only. A real internet outage and audible playback have not been tested.",
                   "" if candidate else "Settings → Voice backup → Backup hearing and speaking.")
        row["code"] = "offline_readiness"
        row["offline"] = {"stages": report, "speakers": assigned, "preferred": index == 0, "candidate": candidate,
                          "limited": len(speakers) > MAX_SPEAKERS}
        rows.append(row)
    for row in rows:
        info = row["offline"]
        entities = list(info["speakers"])
        for stage in (info["stages"] or {}).values():
            for route in (stage["main"], stage["backup"]):
                if route:
                    entities.extend(route["path"])
        if any(not allowed(hass, rt, entity, readable) for entity in entities):
            return []  # permission or privacy changed during inspection
    return rows if current() else []

async def async_check(hass: HomeAssistant, rt: Any, readable=lambda _entity: True) -> dict[str, Any]:
    paths = folders(rt)
    found = await hass.async_add_executor_job(lambda: {k: bool(p and os.path.isdir(p)) for k, p in paths.items()})
    rows = check(hass, rt, found, readable=readable)
    from . import outage, voice_id

    if voice_id.enabled(hass, rt.options):  # nothing about voice recognition appears unless it is installed and switched on
        rows += [_row("Voice", t, st, msg, fix) if fix else _row("Voice", t, st, msg)
                 for t, st, msg, fix in voice_id.health_rows(await voice_id.details(hass))]
    brain = getattr(rt, "brain", None)
    if brain is not None and brain.started:
        size = await hass.async_add_executor_job(brain.db.size_mb)
        if brain.db.recovered:
            rows.append(_row("Memory", "Memory database", "warn", "It was damaged and a fresh one was started.",
                             f"The old one is kept at {brain.db.recovered}; delete it once you don't need it."))
        else:
            rows.append(_row("Memory", "Memory database", "ok",
                             f"{size} MB · search: {'full-text' if brain.db.fts else 'word matching'}"
                             + (" · ledger on" if brain.ledger is not None and brain.ledger.enabled else " · ledger off")))
    from . import manuals, pages

    if brain is not None and brain.started and manuals._index(rt) is not None and rt.options.get("manuals"):
        try:
            synced = await manuals.async_sync(hass, rt) or {}
            seen = await hass.async_add_executor_job(pages.status, brain.db)
        except Exception:  # noqa: BLE001
            synced, seen = {}, None
        if synced.get("error"):
            rows.append(_row("Manuals", "Manuals page by page", "warn", "The PDF reader (pypdf) isn't installed, so "
                             "manuals are read whole by the AI every time.", "Restart Home Assistant so it installs "
                             "Sentient's requirements; check the log for an install error."))
        if seen is not None and seen["documents"]:
            whole = seen["whole_only"]
            rows.append(_row("Manuals", "Manuals page by page", "warn" if whole else "ok",
                             f"{seen['documents']} documents · {seen['pages']} pages searchable"
                             + (f" · {', '.join(whole[:3])}{'…' if len(whole) > 3 else ''}: no text in it, so the AI "
                                "reads the whole document each time" if whole else ""),
                             "A scanned PDF has pictures of pages, not text: a PDF with text in it (most makers' "
                             "downloads) can be read page by page." if whole else ""))
    if rt.options.get(outage.CONF_WORK_OFFLINE, outage.DEFAULT):
        rows += await _offline_rows(hass, rt, readable)
    worst = "bad" if any(r["status"] == "bad" for r in rows) else "warn" if any(r["status"] == "warn" for r in rows) else "ok"
    return {"status": worst, "rows": rows}
