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

    wrong = True
    before = len(calls)
    assert await run() is None
    assert len(calls) == before + 1 and calls[-1]["entity_id"] == LOCAL
    assert rt.ai.hybrid.latest["verified"] is False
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
