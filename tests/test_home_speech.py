"""A backup for hearing and speaking (home_speech.py, stt.py, tts.py), through Home Assistant's own speech components."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import stt, tts
from homeassistant.config_entries import ConfigFlow
from homeassistant.const import Platform
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    MockPlatform,
    mock_config_flow,
    mock_integration,
    mock_platform,
)

from custom_components.sentient import home_speech, outage
from tests.test_phase3 import _setup

ONLINE = "custom_components.sentient.outage._connected"
SPEECH = {"home_speech": True, "speech_hears": "stt.cloud", "speech_hears_backup": "stt.local",
          "speech_speaks": "tts.cloud", "speech_speaks_backup": "tts.local"}


class Hears(stt.SpeechToTextEntity):
    supported_formats = [stt.AudioFormats.WAV]
    supported_codecs = [stt.AudioCodecs.PCM]
    supported_bit_rates = [stt.AudioBitRates.BITRATE_16]
    supported_sample_rates = [stt.AudioSampleRates.SAMPLERATE_16000]
    supported_channels = [stt.AudioChannels.CHANNEL_MONO]

    def __init__(self, name, languages) -> None:
        self._attr_name = self._attr_unique_id = name
        self._languages, self.answer, self.got, self.calls = languages, name, b"", 0

    @property
    def supported_languages(self):
        return self._languages

    async def async_process_audio_stream(self, metadata, stream):
        self.calls += 1
        self.language, self.got = metadata.language, b""
        async for part in stream:
            self.got += part
            if self.answer == "breaks midway":
                raise ConnectionResetError
        if self.answer == "hangs":
            await asyncio.sleep(60)
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is None:
            return stt.SpeechResult(None, stt.SpeechResultState.ERROR)
        return stt.SpeechResult(self.answer, stt.SpeechResultState.SUCCESS)


class Speaks(tts.TextToSpeechEntity):
    def __init__(self, name, languages, options=()) -> None:
        self._attr_name = self._attr_unique_id = name
        self._attr_supported_languages, self._attr_default_language = languages, languages[0]
        self._attr_supported_options = list(options)
        self.fails, self.calls = None, []

    async def async_get_tts_audio(self, message, language, options):
        self.calls.append((message, language, options))
        if self.fails == "nothing":
            return "mp3", b""
        if self.fails:
            raise self.fails
        return "mp3", f"{self.name}: {message}".encode()


class Streams(Speaks):
    async def async_stream_tts_audio(self, request):
        self.calls.append(("stream", request.language, request.options))

        async def sound():
            if self.fails:
                raise self.fails  # accepted, then not said
            async for part in request.message_gen:
                yield part.encode()
        return tts.TTSAudioResponse("mp3", sound())


@pytest.fixture
async def house(hass, tmp_path):
    """Sentient with a cloud engine and a local one for each, as Home Assistant loads them."""
    made = SimpleNamespace(
        hear=Hears("cloud", ["en-GB"]), hear_local=Hears("local", ["en"]),
        speak=Streams("cloud", ["en-GB"], ["voice", "preferred_format"]), speak_local=Speaks("local", ["en_GB"]))

    async def setup(hass, entry):
        await hass.config_entries.async_forward_entry_setups(entry, [Platform.STT, Platform.TTS])
        return True

    class Flow(ConfigFlow):
        pass

    mock_integration(hass, MockModule("speechtest", async_setup_entry=setup))
    mock_platform(hass, "speechtest.config_flow", None)

    def platform(*entities):
        async def add(hass, entry, async_add_entities):
            async_add_entities(entities)
        return MockPlatform(async_setup_entry=add)

    mock_platform(hass, "speechtest.stt", platform(made.hear, made.hear_local))
    mock_platform(hass, "speechtest.tts", platform(made.speak, made.speak_local))
    with mock_config_flow("speechtest", Flow), patch("homeassistant.components.tts._init_tts_cache_dir", return_value=str(tmp_path)):
        entry = MockConfigEntry(domain="speechtest")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)

        async def sentient(**options):
            made.entry = await _setup(hass, **{**SPEECH, **options})
            made.rt = made.entry.runtime_data
            ids = er.async_get(hass).async_get_entity_id
            made.stt = stt.async_get_speech_to_text_entity(hass, ids("stt", "sentient", f"{made.entry.entry_id}_stt"))
            made.tts = ids("tts", "sentient", f"{made.entry.entry_id}_tts")
            return made

        made.setup = sentient
        with patch.object(outage, "needs_internet", AsyncMock(side_effect=lambda _h, e: str(e).endswith(".cloud"))):
            yield made


METADATA = stt.SpeechMetadata("en-GB", stt.AudioFormats.WAV, stt.AudioCodecs.PCM, 16, 16000, 1)


async def _audio(*parts):
    for part in parts:
        await asyncio.sleep(0)
        yield part


async def _hear(made):
    assert made.stt.check_metadata(METADATA)
    return await made.stt.async_process_audio_stream(METADATA, _audio(b"one", b"two", b"three"))


async def _say(hass, made, text="Hello there", options=None):
    stream = tts.async_create_stream(hass, made.tts, "en-GB", options=options or {"voice": "ryan"})
    if isinstance(text, str):
        stream.async_set_message(text)
    else:
        stream.async_set_message_stream(text)
    return b"".join([part async for part in stream.async_stream_result()])


async def test_the_main_engines_do_it_while_they_work(hass, house) -> None:
    made = await house.setup()
    assert (await _hear(made)).text == "cloud" and made.hear.got == b"onetwothree"
    assert await _say(hass, made, _audio("Hel", "lo")) == b"Hello"
    assert made.speak.calls[0][2]["voice"] == "ryan"
    assert made.hear_local.calls == 0 and not made.speak_local.calls


@pytest.mark.parametrize("answer", [None, ConnectionError("no route"), "breaks midway", "hangs"])
async def test_the_backup_hears_the_same_words(hass, house, answer) -> None:
    made = await house.setup()
    made.hear.answer = answer
    with patch.object(home_speech, "PATIENCE", 0.05), patch(ONLINE, AsyncMock(return_value=True)):
        assert (await _hear(made)).text == "local"
        await hass.async_block_till_done()
    assert made.hear_local.got == b"onetwothree" and made.hear_local.language == "en"
    assert not outage.of(hass).on  # the engine failed, not the internet


async def test_silence_is_an_answer(hass, house) -> None:
    made = await house.setup()
    made.hear.answer = ""
    assert (await _hear(made)).text == "" and made.hear_local.calls == 0


async def test_a_broken_microphone_is_not_blamed_on_the_engine(hass, house) -> None:
    made = await house.setup()

    async def broken():
        yield b"one"
        raise RuntimeError("the microphone went away")

    with pytest.raises(RuntimeError, match="microphone"):
        await made.stt.async_process_audio_stream(METADATA, broken())
    assert made.hear_local.calls == 0


@pytest.mark.parametrize("fails", [ConnectionError("no route"), HomeAssistantError("quota")])
async def test_the_backup_says_the_same_words(hass, house, fails) -> None:
    made = await house.setup()
    made.speak.fails = fails
    with patch(ONLINE, AsyncMock(return_value=True)):
        assert await _say(hass, made, _audio("Hel", "lo")) == b"local: Hello"
        await hass.async_block_till_done()
    message, language, options = made.speak_local.calls[0]
    assert language == "en_GB" and "voice" not in options  # the voice was the main engine's


@pytest.mark.parametrize(("chosen", "used"), [("butler", "butler"), ("gone", None), (None, None)])
async def test_the_backup_speaks_in_the_voice_chosen_for_it(hass, house, chosen, used) -> None:
    """A voice it no longer has, or one of another engine's, is left out: saying it in the usual voice beats silence."""
    made = await house.setup(speech_speaks_backup_voice=chosen)
    made.speak_local._attr_supported_options = ["voice"]
    made.speak_local.async_get_supported_voices = lambda language: [tts.Voice("butler", "Butler")] if language == "en_GB" else None
    made.speak.fails = ConnectionError("no route")
    with patch(ONLINE, AsyncMock(return_value=True)):
        assert await _say(hass, made) == b"local: Hello there"
        await hass.async_block_till_done()
    assert made.speak_local.calls[0][2].get("voice") == used


async def test_settings_offer_the_backups_own_voices(hass, house, hass_ws_client) -> None:
    await house.setup()
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "sentient/settings"})
    group = next(g for g in (await client.receive_json())["result"]["groups"] if g["id"] == "voicebackup")
    field = next(f for f in group["schema"] if f["name"] == "speech_speaks_backup_voice")
    assert field["selector"] == {"tts_voice": {"language": "en_GB"}}
    assert field["context"] == {"engineId": "speech_speaks_backup"}


async def test_the_backups_voice_isnt_kept_for_later(hass, house) -> None:
    made = await house.setup()
    assert await _say(hass, made, "Tea's ready") == b"Tea's ready"
    made.speak.fails = ConnectionError("no route")
    with patch(ONLINE, AsyncMock(return_value=True)):
        assert await _say(hass, made, "Bins tonight") == b"local: Bins tonight"
        await hass.async_block_till_done(wait_background_tasks=True)
    made.speak.fails = None
    assert await _say(hass, made, "Bins tonight") == b"Bins tonight"  # Home Assistant had saved the other one
    assert not [k for call in made.speak.calls for k in call[2] if k.startswith("backup")]
    ours = hass.data[tts.DATA_COMPONENT].get_entity(made.tts)
    assert ours.extra_restore_state_data.as_dict()["stepped_in"]  # also after a restart


async def test_an_outage_is_noticed_and_the_cloud_left_alone_until_its_over(hass, house) -> None:
    made = await house.setup()
    made.hear.answer = ConnectionError("no route")
    with patch(ONLINE, AsyncMock(return_value=False)):
        assert (await _hear(made)).text == "local"
        await hass.async_block_till_done()
        assert outage.of(hass).on
        assert await _say(hass, made) == b"local: Hello there"
        assert (await _hear(made)).text == "local"
    assert made.hear.calls == 1 and not made.speak.calls  # not tried again while it's out
    made.hear.answer = "cloud"
    with patch(ONLINE, AsyncMock(return_value=True)), patch.object(outage, "FRESH", 0):
        assert (await _hear(made)).text == "cloud"
    assert not outage.of(hass).on


async def test_switched_off_it_only_passes_things_on(hass, house) -> None:
    made = await house.setup(home_speech=False)
    assert (await _hear(made)).text == "cloud"
    made.hear.answer = None
    assert (await _hear(made)).result == stt.SpeechResultState.ERROR and made.hear_local.calls == 0
    made.speak.fails = ConnectionError("no route")
    with pytest.raises((HomeAssistantError, ConnectionError)):
        await _say(hass, made)
    assert made.speak.calls and not made.speak_local.calls


async def test_no_engine_chosen_adds_nothing(hass) -> None:
    entry = await _setup(hass)
    assert not [e for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id) if e.domain in ("stt", "tts")]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_an_engine_that_passes_back_does_not_go_round_for_ever(hass, house) -> None:
    made = await house.setup()
    ours = made.stt

    async def back(metadata, stream):
        return await ours.async_process_audio_stream(metadata, stream)

    with patch.object(made.hear, "async_process_audio_stream", back), patch(ONLINE, AsyncMock(return_value=True)):
        assert (await _hear(made)).text == "local"
        await hass.async_block_till_done()


async def test_it_unloads_and_the_check_page_knows(hass, house) -> None:
    made = await house.setup()
    pipeline = SimpleNamespace(stt_engine=made.stt.entity_id, tts_engine=made.tts)
    assert await outage.cloud_parts(hass, made.rt, pipeline) == []
    made.rt.options["home_speech"] = False
    assert await outage.cloud_parts(hass, made.rt, pipeline) == ["hearing", "speaking"]
    assert await outage.cloud_parts(hass, made.rt, SimpleNamespace(stt_engine="stt.local", tts_engine="tts.cloud")) == ["speaking"]
    assert await hass.config_entries.async_unload(made.entry.entry_id)


async def test_choosing_the_engines_in_settings_needs_no_restart(hass, house) -> None:
    """The two entities appear, and go, as soon as Settings are saved (23 Dec: they only came with the next restart)."""
    made = await house.setup(speech_hears=None, speech_speaks=None)
    entry, state = made.entry, hass.states.async_entity_ids
    ours = {e: er.async_get(hass).async_get_entity_id(e, "sentient", f"{entry.entry_id}_{e}") for e in ("stt", "tts")}
    assert ours == {"stt": None, "tts": None}

    hass.config_entries.async_update_entry(entry, options={**entry.options, **SPEECH})
    await hass.async_block_till_done()
    made.stt = stt.async_get_speech_to_text_entity(
        hass, er.async_get(hass).async_get_entity_id("stt", "sentient", f"{entry.entry_id}_stt"))
    made.tts = er.async_get(hass).async_get_entity_id("tts", "sentient", f"{entry.entry_id}_tts")
    assert (await _hear(made)).text == "cloud"
    assert await _say(hass, made, _audio("Hel", "lo")) == b"Hello"

    hass.config_entries.async_update_entry(entry, options={**entry.options, "speech_hears": None})
    await hass.async_block_till_done()
    assert stt.async_get_speech_to_text_entity(hass, made.stt.entity_id) is None
    assert made.tts in state("tts") and hass.states.get(made.tts).state != "unavailable"
    assert await hass.config_entries.async_unload(entry.entry_id)
