"""Use Home Assistant's AI Task call boundary with synthetic providers."""
import pytest
from homeassistant.core import SupportsResponse

from custom_components.sentient import hybrid_model, language, phrases, voice_locale
from custom_components.sentient.const import DOMAIN
from tests.test_language import _setup

PRIMARY = "ai_task.synthetic_cloud"
LOCAL = "ai_task.synthetic_local"
BACKUP = "ai_task.synthetic_backup"

@pytest.mark.parametrize("code, okay, no, end", [
    ("fi", "Selvä.", "ei", "siinä kaikki"),
    ("fr", "D'accord.", "non", "c'est tout"),
    ("de", "In Ordnung.", "nein", "das ist alles"),
    ("es", "De acuerdo.", "no", "eso es todo"),
])
async def test_prepared_speech_observes_then_routes_once_and_rejects_wrong_candidate(
    hass, hass_ws_client, code, okay, no, end,
):
    await phrases.async_load(hass, code)
    pack = {
        "followup": voice_locale.FOLLOWUPS.get(code) or hybrid_model.ADDITIONAL_FOLLOWUPS[code],
        "okay": okay, "no": [no], "end": [end],
        "alerts": {label: voice_locale._alert_words(code)[label] for label in voice_locale.LABELS},
    }
    await _setup(hass, automatic_language=True, voice_language=code, ai_task_entity=PRIMARY, backup_ai_task=BACKUP,
                 ai_routing_alternative=LOCAL, ai_routing_primary_cost=1, ai_routing_alternative_cost=0)
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    calls = []
    wrong = False

    async def provider(call):
        calls.append(call.data)
        return {"data": {**pack, "okay": "Start heating."} if wrong else pack}

    hass.services.async_register("ai_task", "generate_data", provider, supports_response=SupportsResponse.ONLY)
    for entity in (PRIMARY, LOCAL, BACKUP):
        hass.states.async_set(entity, "unknown")

    async def run():
        language.clear_translations(rt.ai)
        return await language.async_prepare_language(hass, rt.options)

    assert await run() == pack
    assert rt.ai.hybrid.report()["latest"] is None
    # Observe each provider on the existing production call path, with no
    # shadow calls or calibration charges. The synthetic fixture controls timing.
    rt.options["hybrid_ai_routing"] = True
    for target in (PRIMARY, LOCAL):
        rt.options["ai_task_entity"] = target
        for _ in range(3):
            assert await run() == pack
    rt.options["ai_task_entity"] = PRIMARY
    assert await run() == pack
    assert calls[-1]["entity_id"] == PRIMARY
    assert rt.ai.hybrid.latest["candidate_used"] is False
    rt.options["hybrid_ai_use_candidate"] = True
    # The route has equal, measured synthetic transport latency.
    for rows in rt.ai.hybrid.samples.values():
        for i, (ok, _) in enumerate(rows):
            rows[i] = (ok, 10)
    assert await run() == pack
    assert calls[-1]["entity_id"] == LOCAL
    assert rt.ai.hybrid.latest["candidate_used"] is True
    assert rt.ai.hybrid.latest["verified"] is True
    usage = rt.ai.describe()["routing_usage"]["today"]
    assert usage["verified_speech_pack"] == usage["replaced"] == 1
    assert usage["zero_estimate_replacements"] == 1

    # Keep the fixture's comparison timings deterministic; this next check
    # exercises semantic rejection, not scheduler latency.
    for rows in rt.ai.hybrid.samples.values():
        for i, (ok, _) in enumerate(rows):
            rows[i] = (ok, 10)
    wrong = True
    before = len(calls)
    assert await run() is None
    assert len(calls) == before + 1 and calls[-1]["entity_id"] == LOCAL
    assert rt.ai.hybrid.latest["verified"] is False
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 1
    assert rt.ai.hybrid.latest["billed_cost"] is None
    assert rt.ai.hybrid.latest["tools"] == 0
    assert "Start heating" not in repr(rt.ai.hybrid.saved())
    assert all("attachments" not in call and "entity_id" in call for call in calls)

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/mind/details"})
    result = await ws.receive_json()
    assert result["success"] and result["result"]["hybrid_ai"]["latest"]["calls"] == 1

    wrong = False
    hass.states.async_set(LOCAL, "unavailable")
    assert await run() == pack
    assert calls[-1]["entity_id"] == PRIMARY

    # Restore a qualified alternative to isolate the passive camera guard.
    from collections import deque
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    hass.states.async_set(LOCAL, "unknown")
    for provider in (PRIMARY, LOCAL):
        rt.ai.hybrid.samples[provider, code] = deque([(True, 10)] * 3, maxlen=hybrid_model.KEEP)
    MockConfigEntry(domain="frigate", title="Frigate").add_to_hass(hass)
    assert await run() == pack
    assert calls[-1]["entity_id"] == PRIMARY
    assert rt.ai.describe()["routing_usage"]["today"]["camera_headroom_deferrals"] == 1
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 1


@pytest.mark.parametrize("primary_down", [False, True])
@pytest.mark.parametrize("candidate_fails", [False, True])
async def test_candidate_health_is_isolated_and_fallback_is_plain(hass, primary_down, candidate_fails):
    from collections import deque

    from homeassistant.exceptions import HomeAssistantError

    await _setup(
        hass, automatic_language=True, ai_task_entity=PRIMARY, backup_ai_task=BACKUP,
        ai_routing_alternative=LOCAL, ai_routing_primary_cost=1, ai_routing_alternative_cost=0,
        hybrid_ai_routing=True, hybrid_ai_use_candidate=True,
    )
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    gate = rt.ai
    for entity in (PRIMARY, LOCAL, BACKUP):
        hass.states.async_set(entity, "unknown")
    for entity in (PRIMARY, LOCAL):
        gate.hybrid.samples[entity, "fi"] = deque([(True, 10)] * 3, maxlen=hybrid_model.KEEP)
    if primary_down:
        for _ in range(3):
            gate.failed(HomeAssistantError("usual provider is down"))
    gate._usual_tried = 1.0
    recovered = []
    gate.recovery_listeners.append(recovered.append)

    def health():
        return (gate.fails_in_row, gate.outage_started, gate.last_error, gate.last_error_at,
                gate.last_ok_at, gate._usual_tried, gate.failed_today)

    calls = []
    alerts = voice_locale._alert_words("fi")
    pack = {"followup": voice_locale.FOLLOWUPS["fi"], "okay": "Selvä.", "no": ["ei"],
            "end": ["siinä kaikki"], "alerts": {name: alerts[name] for name in voice_locale.LABELS}}

    async def provider(call):
        calls.append(call.data["entity_id"])
        if candidate_fails:
            raise HomeAssistantError("temporarily unavailable")
        return {"data": pack}

    hass.services.async_register("ai_task", "generate_data", provider, supports_response=SupportsResponse.ONLY)
    before, attempts = health(), gate.service_attempts
    response = await language.async_prepare_language(hass, rt.options)
    assert response == (None if candidate_fails else pack)
    assert calls == [LOCAL] and gate.service_attempts == attempts + 1
    assert health() == before and recovered == []
    latest = gate.hybrid.report()["latest"]
    assert latest["provider"] == LOCAL and latest["calls"] == 1 and latest["billed_cost"] is None
    assert latest["verified"] is not candidate_fails
    if candidate_fails:
        assert gate.speech_language_cache.pack is None
