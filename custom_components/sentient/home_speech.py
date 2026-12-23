"""Hearing and speaking without the internet: one speech engine in front of two.

Assist has a backup for the AI but none for its ears or its voice: when cloud speech can't be reached, a speaker neither
hears a request nor says an answer, whatever the house could still have done. The two entities built on this (stt.py and
tts.py) are chosen in an Assist pipeline in place of the engines themselves. Each passes everything to the main engine
as it arrives, so nothing is slower, and keeps what went through until the main one has answered. If it fails, or says
nothing for a few seconds after the last of it, the same audio or text goes to the backup.

While the internet is known to be down (outage.py) an engine that needs it is skipped. Audio is held in memory for the
one request only.

Settings → Voice backup. "Backup hearing and speaking" (off by default) with the four engines. The entities exist once a
main engine is chosen, also with the switch off: they then only pass things on, so a pipeline using them keeps working.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterable
from contextvars import ContextVar
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import language as language_util

from . import outage
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

CONF_HOME_SPEECH = "home_speech"  # also Settings keys (config_flow, websocket GROUPS)
CONF_STT, CONF_STT_BACKUP = "speech_hears", "speech_hears_backup"
CONF_TTS, CONF_TTS_BACKUP = "speech_speaks", "speech_speaks_backup"
CONF_TTS_BACKUP_VOICE = "speech_speaks_backup_voice"
ENGINES = {"stt": (CONF_STT, CONF_STT_BACKUP), "tts": (CONF_TTS, CONF_TTS_BACKUP)}

PATIENCE = 6.0  # seconds the main engine has to answer once it has been given everything
_INSIDE: ContextVar[frozenset[str]] = ContextVar("sentient_home_speech", default=frozenset())


class Kept:
    """A stream read once and replayed from the start for each engine that needs it.

    It is read in a task of its own, so stopping an engine that is halfway through never loses what comes next.
    """

    def __init__(self, source: AsyncIterable[Any]) -> None:
        self._parts: list[Any] = []
        self._news = asyncio.Condition()
        self._failed: BaseException | None = None
        self.ended = asyncio.Event()
        self._task = asyncio.ensure_future(self._read(source))

    async def _read(self, source: AsyncIterable[Any]) -> None:
        try:
            async for part in source:
                async with self._news:
                    self._parts.append(part)
                    self._news.notify_all()
        except Exception as err:  # noqa: BLE001 - handed to whoever is listening, as if they had read it themselves
            self._failed = err
        finally:
            self.ended.set()
        async with self._news:
            self._news.notify_all()

    @property
    def failed(self) -> BaseException | None:
        """What went wrong with the source itself; another engine wouldn't help."""
        return self._failed

    async def replay(self) -> AsyncGenerator[Any]:
        at = 0
        while True:
            async with self._news:
                await self._news.wait_for(lambda at=at: at < len(self._parts) or self.ended.is_set())
            if at < len(self._parts):
                yield self._parts[at]
                at += 1
            elif self._failed is not None:
                raise self._failed
            else:
                return

    async def stop(self) -> None:
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)


class patience:  # noqa: N801 - used like asyncio.timeout
    """A time limit that only starts once the engine has been given everything there is to give."""

    def __init__(self, kept: Kept) -> None:
        self._kept, self._limit = kept, asyncio.timeout(None)

    async def __aenter__(self) -> None:
        await self._limit.__aenter__()
        self._starts = asyncio.ensure_future(self._start())

    async def _start(self) -> None:
        await self._kept.ended.wait()
        self._limit.reschedule(asyncio.get_running_loop().time() + PATIENCE)

    async def __aexit__(self, *exc: Any) -> bool | None:
        self._starts.cancel()
        return await self._limit.__aexit__(*exc)


def engine(hass: HomeAssistant, domain: str, entity_id: str | None) -> Any | None:
    """The speech entity itself, unless it's one of these two or isn't there now."""
    if not entity_id:
        return None
    known = er.async_get(hass).async_get(entity_id)
    if known is not None and known.platform == DOMAIN:
        return None  # these pass things on; they can't be what they pass them to
    from homeassistant.components.stt.const import DATA_COMPONENT as HEARING
    from homeassistant.components.tts.const import DATA_COMPONENT as SPEAKING

    component = hass.data.get(HEARING if domain == "stt" else SPEAKING)
    found = component.get_entity(entity_id) if component is not None else None
    return found if found is not None and found.available else None


def language_for(wanted: str, supported: list[str] | None) -> str | None:
    """The backup's own name for a language: "en-GB" is "en_GB" to one engine and "en" to another."""
    if not supported or wanted in supported:
        return wanted if supported else None
    return next(iter(language_util.matches(wanted, supported)), None)


class HomeSpeech:
    """What both entities share: which engines, and whether the main one is worth asking."""

    speech_domain: str
    hass: HomeAssistant

    def _setup(self, entry: Any) -> None:
        from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

        self._entry = entry
        self._attr_has_entity_name = True
        self._attr_translation_key = "home_speech"
        self._attr_unique_id = f"{entry.entry_id}_{self.speech_domain}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title, manufacturer="Sentient",
            model="Home brain", entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _rt(self) -> Any:
        return self._entry.runtime_data

    @property
    def _main_id(self) -> str | None:
        return self._rt.options.get(ENGINES[self.speech_domain][0])

    @property
    def main(self) -> Any | None:
        return engine(self.hass, self.speech_domain, self._main_id)

    @property
    def backup(self) -> Any | None:
        options = self._rt.options
        backup = options.get(ENGINES[self.speech_domain][1])
        if not options.get(CONF_HOME_SPEECH) or backup == self._main_id:
            return None
        return engine(self.hass, self.speech_domain, backup)

    @property
    def described(self) -> Any | None:
        """The engine whose languages, voices and formats this one offers."""
        return self.main or engine(self.hass, self.speech_domain, self._rt.options.get(ENGINES[self.speech_domain][1]))

    async def _worth_asking(self) -> bool:
        """False while the internet is known to be down and the main engine needs it."""
        now = outage.of(self.hass)
        if not now.on or not self._watching or not await outage.needs_internet(self.hass, self._main_id):
            return True
        return not await now.still(self._rt)

    @property
    def _watching(self) -> bool:
        return bool(self._rt.options.get(outage.CONF_WORK_OFFLINE, outage.DEFAULT))

    @callback
    def _went_wrong(self, failure: BaseException | str) -> None:
        """The backup is taking over. Whether it's the internet is found out alongside, so the answer isn't held up."""
        _LOGGER.info("%s couldn't be used (%s); using the backup", self._main_id, failure or type(failure).__name__)
        if self._watching:
            self.hass.async_create_task(self._look(), "sentient internet check", eager_start=True)

    async def _look(self) -> None:
        if await outage.needs_internet(self.hass, self._main_id):
            await outage.of(self.hass).check(self._rt)

    @callback
    def _enter(self) -> Any:
        """Stops a loop: a main engine that itself passes speech back to this one."""
        inside = _INSIDE.get()
        if self.speech_domain in inside:
            raise HomeAssistantError(f"{self._main_id} passes speech back to Sentient; choose the engine it uses instead")
        return _INSIDE.set(inside | {self.speech_domain})


def ready(hass: HomeAssistant, rt: Any, domain: str) -> bool:
    """Whether the backup for hearing ("stt") or speaking ("tts") would work without the internet's engine."""
    options = rt.options
    return bool(options.get(CONF_HOME_SPEECH) and engine(hass, domain, options.get(ENGINES[domain][1])))
