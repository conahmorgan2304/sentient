"""Read-only inspection of configured voice routes, never a proof of failover.

The live outage rules remain in outage.py. No DNS, model, speech or device
call is made here; only the selected pipeline and integration metadata are
read. A LAN endpoint is a candidate, not evidence of a successful outage.
"""
from __future__ import annotations

from ipaddress import ip_address, ip_network
import re
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry

from .const import CONF_BACKUP_AGENT, DEFAULT_BACKUP_AGENT, DOMAIN
from .evidence import sensitive_reading
from .presence import area_of
from .room_heating_history import _private_area
from .speaker_identity import VOICE_RECOGNITION_DOMAIN

MAX_DEPTH = 6
MAX_SPEAKERS = 32
_NATIVE = {"homeassistant", "conversation.home_assistant"}
_CLOUD = {"cloud", "stt.cloud", "tts.cloud"}
_PRIVATE_NETS = tuple(ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
                                                "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10"))
_ADDON = re.compile(r"(?:core|local|[a-f0-9]{8})-[a-z0-9-]+\Z")
_CLOUD_MODEL = re.compile(r"(?:[-:]cloud)(?:$|[-:])", re.I)


def _endpoint(value, *, url=False):
    """Recognise explicitly configured LAN addresses; don't resolve hostnames."""
    if not isinstance(value, str) or not value:
        return "unknown"
    try:
        host = urlsplit(value).hostname if url else value.strip("[]")
    except ValueError:
        return "unknown"
    host = (host or "").casefold().rstrip(".").split("%", 1)[0]
    if host == "localhost" or host.endswith(".local") or _ADDON.fullmatch(host):
        return "local"
    try:
        addr = ip_address(host)
    except ValueError:
        return "unknown"
    return "local" if any(addr in net for net in _PRIVATE_NETS) else "remote" if addr.is_global else "unknown"


def allowed(hass, rt, entity, readable):
    if not isinstance(entity, str):
        return False
    try:
        if not readable(entity) or _private_area(rt, area_of(hass, entity)):
            return False
    except Exception:  # noqa: BLE001 - unknown permission must not reveal metadata
        return False
    entry = entity_registry.async_get(hass).async_get(entity)
    state = hass.states.get(entity)
    labels = (entity, getattr(entry, "name", None), getattr(entry, "original_name", None), getattr(state, "name", None))
    return not ((entry and entry.hidden_by) or any(sensitive_reading(x.replace("_", " ")) for x in labels if isinstance(x, str)))


def _route(kind, path=()):
    return {"kind": kind, "path": list(path)}


def _stage(main, backup=None, native_commands=False):
    return {"main": main, "backup": backup, "native_commands": native_commands}


class Inspector:
    def __init__(self, hass, rt, readable):
        self.hass = hass
        self.rt = rt
        self.readable = readable
        self.registry = entity_registry.async_get(hass)
        self.classes = {}

    async def _iot(self, platform):
        if platform not in self.classes:
            try:
                from homeassistant.loader import async_get_integration

                integration = await async_get_integration(self.hass, platform)
                self.classes[platform] = str(integration.iot_class or "")
            except Exception:  # noqa: BLE001 - no metadata is not a local provider
                self.classes[platform] = ""
        return self.classes[platform]

    def _entry(self, entity):
        return self.registry.async_get(entity) if isinstance(entity, str) else None

    def _config(self, entry):
        return self.hass.config_entries.async_get_entry(entry.config_entry_id) if entry and entry.config_entry_id else None

    async def stage(self, domain, entity, seen=()):
        if not entity:
            return _stage(_route("missing"))
        if not isinstance(entity, str) or len(seen) >= MAX_DEPTH or entity in seen or not allowed(
            self.hass, self.rt, entity, self.readable
        ):
            return _stage(_route("unknown"))
        path = (*seen, entity)
        if domain == "conversation" and entity in _NATIVE:
            return _stage(_route("native", path), native_commands=True)
        if domain in ("stt", "tts") and entity in _CLOUD:
            cloud_state = self.hass.states.get(entity)
            return _stage(_route("unavailable" if cloud_state is not None and cloud_state.state == "unavailable" else "cloud", path))
        if not entity.startswith(domain + "."):
            return _stage(_route("unknown", path))
        entry = self._entry(entity)
        cfg = self._config(entry)
        state = self.hass.states.get(entity)
        if entry is None:
            return _stage(_route("unknown", path))
        if (entry.disabled_by or state is None or state.state == "unavailable" or state.attributes.get("restored")
                or (cfg and cfg.state != ConfigEntryState.LOADED)):
            return _stage(_route("unavailable", path))
        if entry.platform == VOICE_RECOGNITION_DOMAIN:
            # Exact option keys used by the Voice Recognition STT and agent
            # adapters. Do not scan unrelated settings for arbitrary IDs.
            key = {"stt": "stt_provider", "conversation": "conversation_agent"}.get(domain)
            delegate = cfg.options.get(key) if cfg and key else None
            if not delegate:
                return _stage(_route("unknown", path))
            return await self.stage(domain, delegate, path)
        if entry.platform == DOMAIN and domain in ("stt", "tts"):
            from .home_speech import CONF_HOME_SPEECH, ENGINES, engine

            primary, fallback = (self.rt.options.get(key) for key in ENGINES[domain])
            main = (await self.stage(domain, primary, path))["main"]
            # Match the actual wrapper: no disabled/duplicate/own-engine
            # fallback. Inspect the registered entity, never invoke it.
            backup = None
            if self.rt.options.get(CONF_HOME_SPEECH) and fallback and fallback != primary:
                if not allowed(self.hass, self.rt, fallback, self.readable):
                    backup = _route("unknown")
                elif engine(self.hass, domain, fallback) is None:
                    backup = _route("unavailable", (*path, fallback))
                else:
                    backup = (await self.stage(domain, fallback, path))["main"]
            return _stage(main, backup)
        if entry.platform == DOMAIN and domain == "conversation":
            from .conversation import find_ai_agent

            primary = find_ai_agent(self.hass, self.rt.options, entity)
            backup = self.rt.options.get(CONF_BACKUP_AGENT) or DEFAULT_BACKUP_AGENT
            other = self._entry(backup)
            if backup in (entity, primary) or (other and other.platform == VOICE_RECOGNITION_DOMAIN):
                backup = DEFAULT_BACKUP_AGENT
            main = (await self.stage(domain, primary, path))["main"]
            fallback = (await self.stage(domain, backup, path))["main"]
            return _stage(main, fallback, native_commands=True)
        if entry.platform == "ollama" and cfg:
            sub = cfg.subentries.get(entry.config_subentry_id) if entry.config_subentry_id else None
            model = (sub.data if sub else cfg.options).get("model")
            if isinstance(model, str) and _CLOUD_MODEL.search(model):
                return _stage(_route("cloud", path))
            # A local server can still proxy an online model. Without a known
            # model and a local configured endpoint, don't promise offline AI.
            kind = _endpoint(cfg.data.get("url"), url=True)
            return _stage(_route(kind if isinstance(model, str) and model else "unknown", path))
        if entry.platform == "wyoming" and cfg:
            return _stage(_route(_endpoint(cfg.data.get("host")), path))
        iot = await self._iot(entry.platform)
        # A manifest marked local may be a proxy. Only known endpoint-backed
        # cases above are local candidates; all other providers stay unknown.
        return _stage(_route("cloud" if iot.startswith("cloud") else "unknown", path))

    async def pipeline(self, pipeline):
        if pipeline is None:
            return None
        report = {name: await self.stage(domain, getattr(pipeline, attr, None))
                  for name, domain, attr in (("hearing", "stt", "stt_engine"),
                                             ("conversation", "conversation", "conversation_engine"),
                                             ("speaking", "tts", "tts_engine"))}
        if getattr(pipeline, "prefer_local_intents", False):
            report["conversation"]["native_commands"] = True
        return report


def config_candidate(report):
    """All three stages have a configured local candidate, not a verified outage."""
    if report is None:
        return False
    for name, stage in report.items():
        candidates = {"local", "native"}
        if stage["main"]["kind"] in candidates or (stage["backup"] or {}).get("kind") in candidates:
            continue
        if name == "conversation" and stage["native_commands"]:
            continue  # simple commands only, stated separately
        return False
    return True
