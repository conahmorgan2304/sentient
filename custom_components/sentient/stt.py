"""Speech-to-text with a backup at home (see home_speech.py)."""

from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import replace

from homeassistant.components.stt import (
    AudioBitRates,
    AudioChannels,
    AudioCodecs,
    AudioFormats,
    AudioSampleRates,
    SpeechMetadata,
    SpeechResult,
    SpeechResultState,
    SpeechToTextEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SentientConfigEntry
from .home_speech import _INSIDE, CONF_STT, HomeSpeech, Kept, language_for, patience


async def async_setup_entry(
    hass: HomeAssistant, entry: SentientConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if entry.runtime_data.options.get(CONF_STT):
        async_add_entities([SentientHearing(entry)])


class SentientHearing(HomeSpeech, SpeechToTextEntity):
    speech_domain = "stt"

    def __init__(self, entry: SentientConfigEntry) -> None:
        self._setup(entry)

    @property
    def supported_languages(self) -> list[str]:
        return self.described.supported_languages if self.described else []

    @property
    def supported_formats(self) -> list[AudioFormats]:
        return self.described.supported_formats if self.described else [AudioFormats.WAV]

    @property
    def supported_codecs(self) -> list[AudioCodecs]:
        return self.described.supported_codecs if self.described else [AudioCodecs.PCM]

    @property
    def supported_bit_rates(self) -> list[AudioBitRates]:
        return self.described.supported_bit_rates if self.described else [AudioBitRates.BITRATE_16]

    @property
    def supported_sample_rates(self) -> list[AudioSampleRates]:
        return self.described.supported_sample_rates if self.described else [AudioSampleRates.SAMPLERATE_16000]

    @property
    def supported_channels(self) -> list[AudioChannels]:
        return self.described.supported_channels if self.described else [AudioChannels.CHANNEL_MONO]

    async def async_process_audio_stream(self, metadata: SpeechMetadata, stream: AsyncIterable[bytes]) -> SpeechResult:
        main, backup = self.main, self.backup
        if backup is None:
            if main is None:
                return SpeechResult(None, SpeechResultState.ERROR)
            token = self._enter()
            try:
                return await main.internal_async_process_audio_stream(metadata, stream)
            finally:
                _INSIDE.reset(token)
        kept = Kept(stream)
        token = self._enter()
        try:
            if main is not None and await self._worth_asking():
                failure: BaseException | str = "it reported an error"
                try:
                    async with patience(kept):
                        result = await main.internal_async_process_audio_stream(metadata, kept.replay())
                    if result.result == SpeechResultState.SUCCESS:
                        return result  # also when it heard no words: that's an answer
                except Exception as err:  # noqa: BLE001 - any failure is what the backup is for
                    if kept.failed is not None:
                        raise
                    failure = err
                self._went_wrong(failure)
            if (language := language_for(metadata.language, backup.supported_languages)) is None:
                return SpeechResult(None, SpeechResultState.ERROR)
            wanted = replace(metadata, language=language)
            if not backup.check_metadata(wanted):
                return SpeechResult(None, SpeechResultState.ERROR)
            return await backup.internal_async_process_audio_stream(wanted, kept.replay())
        finally:
            _INSIDE.reset(token)
            await kept.stop()
