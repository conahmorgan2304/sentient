"""Working without the internet: notice that it's down, stop waiting for it, and do what can be done at home.

An AI service that can't be reached looked like any other failure. A command then ended in "I couldn't confirm the
whole request" (the AI might have acted before it failed), after up to 45 seconds, although nothing had been sent
anywhere and Home Assistant's own agent could have done it at once.

Two separate facts are kept apart here:

* **unreachable** — this request never got to the AI: a connection error says so by itself. Nothing can have been done,
  so the request is safe to do at home. That's true of a local model whose server is off as well.
* **down** — the internet itself is out. Only checked after a voice agent that needs the internet has failed, or has
  said nothing for a few seconds: one short connection to two public DNS servers (Cloudflare and Google), with nothing
  about the house in it. While it's down, voice requests skip the internet agents and go straight to what works at
  home. The check is made again at the next voice request, never on a timer.

Kept in memory only. Settings → Voice backup: "Keep working without the internet" (on by default). Off: no connection
check, and a failed AI is handled as before.
"""

from __future__ import annotations

import asyncio
import errno
import re
import socket
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

CONF_WORK_OFFLINE = "work_offline"  # also the Settings key (config_flow, websocket GROUPS)
DEFAULT = True

PATIENCE = 6.0  # seconds an internet agent may be silent before the internet itself is checked
PROBE_TIMEOUT = 1.5
FRESH = 15.0  # seconds a "down" stands before the next voice request checks again
PROBE_HOSTS = (("1.1.1.1", 443), ("8.8.8.8", 443))
NO_INTERNET = "The internet is down, so I can only do things at home, like lights, heating and timers."
WENT = "The internet is down: voice is working from home only"
BACK = "The internet is back: voice is using the AI again"
TEMPLATES = (NO_INTERNET,)

_DATA = "sentient_outage"
_ERRNOS = {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, errno.ECONNREFUSED}
_TYPES = {"ClientConnectorError", "ClientConnectorDNSError", "ConnectError"}  # aiohttp and httpx, by name: neither is ours
_TEXT = re.compile(
    r"\b(?:no internet|network is unreachable|no route to host|connection refused|cannot connect to host|"
    r"temporary failure in name resolution|name or service not known|nodename nor servname|getaddrinfo failed|"
    r"could not contact dns servers|all connection attempts failed)\b", re.I)


def unreachable(failure: BaseException | str | None) -> bool:
    """The request never reached the service, so it can't have done anything. A timeout doesn't say that."""
    if isinstance(failure, str):
        return bool(_TEXT.search(failure))
    seen: set[int] = set()
    while failure is not None and id(failure) not in seen:
        seen.add(id(failure))
        if (isinstance(failure, (socket.gaierror, ConnectionRefusedError)) or type(failure).__name__ in _TYPES
                or (isinstance(failure, OSError) and failure.errno in _ERRNOS) or _TEXT.search(str(failure))):
            return True
        failure = failure.__cause__ or failure.__context__
    return False


async def needs_internet(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Whether the integration behind this agent, speech-to-text or voice says it works through the cloud."""
    from homeassistant.loader import async_get_integration

    entry = er.async_get(hass).async_get(entity_id) if entity_id else None
    if entry is None:
        return False
    try:
        integration = await async_get_integration(hass, entry.platform)
    except Exception:  # noqa: BLE001 - an integration that can't be read is simply not known to need it
        return False
    return str(integration.iot_class or "").startswith("cloud")


async def _reach(host: str, port: int) -> bool:
    async with asyncio.timeout(PROBE_TIMEOUT):
        _reader, writer = await asyncio.open_connection(host, port)
    writer.close()
    return True


async def _connected() -> bool:
    """One short connection to either public DNS server; nothing is sent."""
    tries = [asyncio.ensure_future(_reach(*host)) for host in PROBE_HOSTS]
    try:
        for done in asyncio.as_completed(tries):
            try:
                return await done
            except (OSError, TimeoutError):
                continue
        return False
    finally:
        for task in tries:
            task.cancel()
        await asyncio.gather(*tries, return_exceptions=True)


class Outage:
    """Whether the internet is down, as far as the voice has noticed."""

    def __init__(self) -> None:
        self.since: float | None = None
        self._checked = 0.0

    @property
    def on(self) -> bool:
        return self.since is not None

    async def check(self, rt: Any = None) -> bool:
        """True when the internet is down, checked now."""
        connected = await _connected()
        self._checked = time.monotonic()
        if connected:
            self.over(rt)
        elif not self.on:
            self.since = self._checked
            _note(rt, WENT, "the AI couldn't be reached and neither could the internet")
        return self.on

    async def still(self, rt: Any = None) -> bool:
        """For a new request: whether a known outage goes on. Costs nothing when there isn't one."""
        if not self.on or time.monotonic() - self._checked < FRESH:
            return self.on
        return await self.check(rt)

    def over(self, rt: Any = None) -> None:
        if self.on:
            self.since = None
            _note(rt, BACK, "a connection worked again")


def _note(rt: Any, text: str, detail: str) -> None:
    if (timeline := getattr(rt, "timeline", None)) is not None:
        timeline.add("health", text, detail)


def of(hass: HomeAssistant) -> Outage:
    return hass.data.setdefault(_DATA, Outage())


async def _stops_offline(hass: HomeAssistant, rt: Any, domain: str, entity_id: str | None) -> bool:
    """Whether hearing or speaking through this engine needs the internet, followed through engines that wrap another."""
    from .const import DOMAIN
    from .home_speech import ENGINES, ready

    seen: set[str] = set()
    while entity_id and entity_id not in seen:
        seen.add(entity_id)
        entry = er.async_get(hass).async_get(entity_id)
        if entry is not None and entry.platform == DOMAIN:
            if ready(hass, rt, domain):
                return False
            entity_id = rt.options.get(ENGINES[domain][0])
            continue
        if await needs_internet(hass, entity_id):
            return True
        config = hass.config_entries.async_get_entry(entry.config_entry_id) if entry and entry.config_entry_id else None
        settings = {**config.data, **config.options} if config else {}
        entity_id = next((v for v in settings.values() if isinstance(v, str) and v.startswith(f"{domain}.")), None)
    return False


async def cloud_parts(hass: HomeAssistant, rt: Any, pipeline: Any) -> list[str]:
    """Which parts of an Assist pipeline stop without the internet: "hearing", "speaking"."""
    return [part for part, domain in (("hearing", "stt"), ("speaking", "tts"))
            if await _stops_offline(hass, rt, domain, getattr(pipeline, f"{domain}_engine", None))]
