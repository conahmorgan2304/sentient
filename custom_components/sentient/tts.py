"""Text-to-speech with a backup at home (see home_speech.py)."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Mapping
from typing import Any

from homeassistant.components.tts import (
    ATTR_VOICE,
    TextToSpeechEntity,
    TTSAudioRequest,
    TTSAudioResponse,
    TtsAudioType,
    Voice,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoredExtraData
from homeassistant.util import dt as dt_util

from . import SentientConfigEntry
from .home_speech import _INSIDE, CONF_TTS, CONF_TTS_BACKUP_VOICE, HomeSpeech, Kept, language_for, patience

STEPPED_IN = "backup_stepped_in"


async def async_setup_entry(
    hass: HomeAssistant, entry: SentientConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if entry.runtime_data.options.get(CONF_TTS):
        async_add_entities([SentientSpeaking(entry)])


class SentientSpeaking(HomeSpeech, TextToSpeechEntity):
    speech_domain = "tts"

    def __init__(self, entry: SentientConfigEntry) -> None:
        self._setup(entry)
        self._stepped_in: str | None = None

    async def async_added_to_hass(self) -> None:
        if (kept := await self.async_get_last_extra_data()) is not None:
            self._stepped_in = kept.as_dict().get("stepped_in")

    @property
    def extra_restore_state_data(self) -> ExtraStoredData:
        return RestoredExtraData({"stepped_in": self._stepped_in})

    # read each time, not cached: the main engine may load after this one
    @property
    def supported_languages(self) -> list[str]:
        return self.described.supported_languages if self.described else []

    @property
    def default_language(self) -> str:
        return self.described.default_language if self.described else self.hass.config.language

    @property
    def supported_options(self) -> list[str] | None:
        return self.described.supported_options if self.described else None

    @property
    def default_options(self) -> Mapping[str, Any] | None:
        # Home Assistant keeps spoken sentences on disk by their words and options. When the backup has stepped in, this
        # changes, so a sentence it said isn't played back in its voice once the main engine works again.
        options = dict(self.described.default_options or {}) if self.described else {}
        return {**options, STEPPED_IN: self._stepped_in} if self._stepped_in else options

    @callback
    def async_get_supported_voices(self, language: str) -> list[Voice] | None:
        return self.described.async_get_supported_voices(language) if self.described else None

    @callback
    def async_supports_streaming_input(self) -> bool:
        return self.described is not None and self.described.async_supports_streaming_input()

    def _backup_voice(self, backup: TextToSpeechEntity, language: str) -> str | None:
        """The voice chosen for the backup, while it has it. A voice it doesn't know could leave it silent."""
        chosen = self._rt.options.get(CONF_TTS_BACKUP_VOICE)
        if not chosen or ATTR_VOICE not in (backup.supported_options or ()):
            return None
        return chosen if chosen in {v.voice_id for v in backup.async_get_supported_voices(language) or ()} else None

    async def async_get_tts_audio(self, message: str, language: str, options: dict[str, Any]) -> TtsAudioType:
        async def whole() -> AsyncGenerator[str]:
            yield message

        said = await self.async_stream_tts_audio(TTSAudioRequest(language, options, whole()))
        return said.extension, b"".join([part async for part in said.data_gen])

    async def async_stream_tts_audio(self, request: TTSAudioRequest) -> TTSAudioResponse:
        request = TTSAudioRequest(request.language, {k: v for k, v in request.options.items() if k != STEPPED_IN}, request.message_gen)
        main, backup = self.main, self.backup
        if main is None and backup is None:
            raise HomeAssistantError(f"Neither {self._main_id} nor a backup can speak at the moment")
        token = self._enter()
        try:
            if backup is None:
                return await main.internal_async_stream_tts_audio(request)
            kept = Kept(request.message_gen)
            try:
                if main is not None and await self._worth_asking():
                    try:
                        async with patience(kept):
                            said = await main.internal_async_stream_tts_audio(
                                TTSAudioRequest(request.language, request.options, kept.replay()))
                            sound = aiter(said.data_gen)
                            first = await anext(sound, None)  # an engine can accept the words and still fail to say them
                        if first:
                            return TTSAudioResponse(said.extension, _from(first, sound, kept))
                        failure: BaseException | str = "it said nothing"
                    except Exception as err:  # noqa: BLE001 - any failure is what the backup is for
                        if kept.failed is not None:
                            raise
                        failure = err
                    self._went_wrong(failure)
                self._stepped_in = dt_util.utcnow().isoformat()
                if (language := language_for(request.language, backup.supported_languages)) is None:
                    raise HomeAssistantError(f"The backup voice doesn't speak {request.language}")
                # the voice and style were chosen for the main engine; Home Assistant converts the sound itself
                known = set(backup.supported_options or ())
                options = {**(backup.default_options or {}),
                           **{k: v for k, v in request.options.items() if k in known and k.startswith("preferred_")}}
                if voice := self._backup_voice(backup, language):
                    options[ATTR_VOICE] = voice
                said = await backup.internal_async_stream_tts_audio(TTSAudioRequest(language, options, kept.replay()))
                return TTSAudioResponse(said.extension, _from(b"", said.data_gen, kept))
            except BaseException:
                await kept.stop()
                raise
        finally:
            _INSIDE.reset(token)


async def _from(first: bytes, rest: AsyncGenerator[bytes], kept: Kept) -> AsyncGenerator[bytes]:
    try:
        if first:
            yield first
        async for part in rest:
            yield part
    finally:
        await kept.stop()
