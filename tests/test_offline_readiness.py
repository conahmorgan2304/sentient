"""Configured-only offline readiness through real Setup Doctor admin websocket."""
from types import SimpleNamespace, MappingProxyType
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import EVENT_CALL_SERVICE
from homeassistant.helpers import area_registry, entity_registry
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import offline_readiness as readiness
from custom_components.sentient.doctor import _offline_rows
from tests.test_reliability import _setup


def register(hass, domain, platform, object_id, *, config=None, subentry=None, state="unknown"):
    reg = entity_registry.async_get(hass)
    args = {"config_entry": config} if config else {}
    if subentry:
        args["config_subentry_id"] = subentry.subentry_id
    entry = reg.async_get_or_create(domain, platform, object_id, suggested_object_id=object_id, **args)
    hass.states.async_set(entry.entity_id, state)
    return entry.entity_id


def config(hass, domain, **kwargs):
    entry = MockConfigEntry(domain=domain, state=ConfigEntryState.LOADED, **kwargs)
    entry.add_to_hass(hass)
    hass.data.setdefault("offline_test_fake_entries", []).append(entry)
    return entry


def pipeline(pid, stt, agent, tts, **kwargs):
    return SimpleNamespace(id=pid, name=pid, stt_engine=stt, conversation_engine=agent, tts_engine=tts, **kwargs)


@pytest.fixture
async def house(hass):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, work_offline=True)
    rt = entry.runtime_data
    registry = entity_registry.async_get(hass)
    sentient = registry.async_get_entity_id("conversation", "sentient", f"{entry.entry_id}_voice")
    google = register(hass, "conversation", "google_generative_ai_conversation", "cloud_brain",
                      config=config(hass, "google_generative_ai_conversation", data={"api_key":"DO_NOT_EXPORT"}))
    ollama = config(hass, "ollama", data={"url":"http://private-user:private-password@192.168.1.234:11434"})
    sub = ConfigSubentry(data=MappingProxyType({"model":"granite4.2:3b"}), subentry_type="conversation",
                         title="Local model", unique_id=None)
    hass.config_entries.async_add_subentry(ollama, sub)
    local = register(hass, "conversation", "ollama", "backup_brain", config=ollama, subentry=sub)
    rt.options.update(voice_agent=google, backup_agent=local)
    svr = config(hass, "sentient_voice_recognition", options={"stt_provider":"stt.cloud", "conversation_agent":sentient,
                                                              "ignored_stt":"stt.unrelated", "engine_token":"DONOTEXPORT"})
    hear = register(hass, "stt", "sentient_voice_recognition", "voice_id", config=svr)
    agent = register(hass, "conversation", "sentient_voice_recognition", "voice_id", config=svr)
    main = pipeline("main", hear, agent, "tts.cloud")
    local_stt = register(hass, "stt", "wyoming", "whisper", config=config(hass, "wyoming", data={"host":"core-whisper"}))
    local_tts = register(hass, "tts", "wyoming", "piper", config=config(hass, "wyoming", data={"host":"192.168.1.234"}))
    alternate = pipeline("local", local_stt, sentient, local_tts)
    speaker = register(hass, "assist_satellite", "test", "lounge", state="idle")
    other = register(hass, "assist_satellite", "test", "kitchen", state="idle")
    rt.options["speakers"] = [speaker, other]
    yield SimpleNamespace(rt=rt, main=main, alternate=alternate, google=google, local=local,
                          svr=svr, hear=hear, agent=agent, sentient=sentient, speaker=speaker, other=other,
                          local_stt=local_stt, local_tts=local_tts, ollama=ollama)
    # These provider entries deliberately simulate a loaded integration without
    # installing its SDK or invoking its setup. Don't let the harness unload
    # an integration which was never started.
    for fake in hass.data.pop("offline_test_fake_entries", []):
        fake.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_doctor_reports_cloud_speech_even_with_local_model_and_other_pipeline(hass, hass_ws_client, hass_read_only_user, house):
    h = house
    old = lambda _hass, speaker, preferred: main if speaker == h.speaker else h.alternate
    main = h.main
    calls = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    with patch("homeassistant.components.assist_pipeline.async_get_pipeline", return_value=main), \
            patch("custom_components.sentient.doctor._satellite_pipeline", side_effect=old), \
            patch("custom_components.sentient.outage._connected", new_callable=AsyncMock) as probe:
        ws = await hass_ws_client(hass)
        await ws.send_json({"id":1,"type":"sentient/doctor"})
        data = await ws.receive_json()
        assert data["success"], data
        rows = [r for r in data["result"]["rows"] if r.get("code") == "offline_readiness"]
        assert len(rows) == 2
        preferred, alternate = rows
        assert preferred["status"] == "info" and not preferred["offline"]["candidate"]
        assert preferred["offline"]["speakers"] == [h.speaker]
        x = preferred["offline"]["stages"]
        assert x["hearing"]["main"] == {"kind":"cloud", "path":[h.hear,"stt.cloud"]}
        assert x["conversation"]["main"] == {"kind":"cloud", "path":[h.agent,h.sentient,h.google]}
        assert x["conversation"]["backup"] == {"kind":"local", "path":[h.agent,h.sentient,h.local]}
        assert x["conversation"]["native_commands"] is True
        assert x["speaking"]["main"]["kind"] == "cloud"
        assert alternate["status"] == "info" and alternate["offline"]["candidate"]
        assert alternate["offline"]["stages"]["hearing"]["main"]["kind"] == "local"
        assert alternate["offline"]["stages"]["speaking"]["main"]["kind"] == "local"
        assert "have not been tested" in preferred["detail"]
        assert "DONOTEXPORT" not in str(rows) and "DO_NOT_EXPORT" not in str(rows)
        assert "private-password" not in str(rows) and "192.168.1.234" not in str(rows)
        probe.assert_not_awaited()
        assert not calls
        h.rt.speech.guest_mode = True
        await ws.send_json({"id":2,"type":"sentient/doctor"})
        assert not [r for r in (await ws.receive_json())["result"]["rows"] if r.get("code")=="offline_readiness"]
        refresh = await hass.auth.async_create_refresh_token(hass_read_only_user, "http://example.com")
        readonly = await hass_ws_client(hass, access_token=hass.auth.async_create_access_token(refresh))
        await readonly.send_json({"id":1,"type":"sentient/doctor"})
        assert not (await readonly.receive_json())["success"]
    unsubscribe()


async def test_offline_inspection_handles_speech_wrapper_backup_cloud_unknown_and_private(hass, house):
    h = house
    rt = h.rt
    # Both wrappers are configured applications of the existing feature, not
    # two new pipelines or tests of audio.
    speech = config(hass, "test")
    stt = register(hass, "stt", "sentient", "wrap_hear", config=speech)
    tts = register(hass, "tts", "sentient", "wrap_speak", config=speech)
    rt.options.update(home_speech=True, speech_hears="stt.cloud", speech_hears_backup=h.local_stt,
                      speech_speaks="tts.cloud", speech_speaks_backup=h.local_tts)
    main = pipeline("main", stt, h.sentient, tts)
    with patch("custom_components.sentient.home_speech.engine", return_value=SimpleNamespace(available=True)):
        report = await readiness.Inspector(hass, rt, lambda _: True).pipeline(main)
        assert report["hearing"]["main"]["kind"] == "cloud"
        assert report["speaking"]["backup"]["kind"] == "local"
        assert readiness.config_candidate(report)
        rt.options["speech_speaks_backup"] = "tts.unknown"
        report = await readiness.Inspector(hass, rt, lambda _: True).pipeline(main)
        assert not readiness.config_candidate(report)
        assert report["speaking"]["backup"]["kind"] == "unknown"
        rt.options["speech_speaks_backup"] = h.local_tts
        report = await readiness.Inspector(hass, rt, lambda eid: eid != h.local_tts).pipeline(main)
        assert h.local_tts not in str(report)
        assert not readiness.config_candidate(report)
    area = area_registry.async_get(hass).async_get_or_create("Private room")
    entity_registry.async_get(hass).async_update_entity(h.other, area_id=area.id)
    rt.profiles.for_area = lambda aid: {"private": True} if aid == area.id else None
    with patch("homeassistant.components.assist_pipeline.async_get_pipeline", return_value=h.main), \
            patch("custom_components.sentient.doctor._satellite_pipeline", return_value=h.alternate):
        rows = await _offline_rows(hass, rt)
        assert h.other not in str(rows)
        assert h.speaker in str(rows)


@pytest.mark.parametrize(("url","as_url","expected"), [
    ("http://192.168.1.3:11434", True, "local"), ("core-whisper", False, "local"),
    ("http://local-ollama:11434", True, "local"), ("http://1.1.1.1:80", True, "remote"),
    ("https://unverified.example/path", True, "unknown"), ("https://[::1]:8080", True, "local"),
])
def test_endpoint_check_never_resolves_addresses(url, as_url, expected):
    assert readiness._endpoint(url, url=as_url) == expected


async def test_unknown_missing_and_unavailable_provider_never_counts_as_local(hass, house):
    h = house
    rt = h.rt
    inspector = readiness.Inspector(hass, rt, lambda _:True)
    unsupported = register(hass,"stt","unverified","unknown")
    result = await inspector.pipeline(pipeline("odd",unsupported,"conversation.home_assistant",None))
    assert result["hearing"]["main"]["kind"] == "unknown"
    assert result["speaking"]["main"]["kind"] == "missing"
    assert not readiness.config_candidate(result)
    hass.states.async_set(h.local_stt,"unavailable")
    assert (await inspector.stage("stt",h.local_stt))["main"]["kind"] == "unavailable"
    hass.config_entries.async_update_entry(h.ollama, data={"url":"https://1.1.1.1:11434"})
    assert (await inspector.stage("conversation",h.local))["main"]["kind"] == "remote"
