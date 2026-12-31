"""A completely checked empty schedule needs no AI to speak the exact fact."""
from datetime import timedelta

from homeassistant.core import SupportsResponse
from pytest_homeassistant_custom_component.common import async_mock_service
import pytest

from custom_components.sentient.const import DOMAIN
from tests.test_brain import _setup
from tests.test_background_trial import finish


EMPTY = "No events were found in the checked calendars for the next 24 hours."
MODEL = "Here is your briefing."


@pytest.mark.parametrize("case", ["complete", "outside_window", "extra_calendar", "partial", "malformed", "unavailable", "no_calendar", "custom", "mixed", "event"])
async def test_real_calendar_briefing_exact_empty(hass, freezer, case):
    freezer.move_to("2026-11-26T08:00:00+00:00")
    hass.config.language = "en"
    from homeassistant.setup import async_setup_component
    assert await async_setup_component(hass, "homeassistant", {})
    options = {"briefing_sections": ["calendar"], "briefing_calendars": ["calendar.family", "calendar.second"],
               "speak_house_language": True, "speakers": ["assist_satellite.kitchen"],
               "default_speaker": "assist_satellite.kitchen", "quiet_start": "00:00:00", "quiet_end": "00:00:00",
               "ai_task_entity": "ai_task.cloud", "ai_routing_enabled": True, "ai_routing_background_trial": True,
               "ai_routing_alternative": "ai_task.local", "ai_routing_alternative_cost": 0}
    if case == "no_calendar":
        options["briefing_calendars"] = []
    if case == "custom":
        options["house_rules"] = "Word a calendar briefing in a formal style."
    if case == "mixed":
        options["briefing_sections"].append("weather")
    entry = await _setup(hass, **options)
    rt = entry.runtime_data
    hass.states.async_set("assist_satellite.kitchen", "idle")
    hass.states.async_set("ai_task.cloud", "idle")
    hass.states.async_set("ai_task.local", "idle")
    hass.states.async_set("weather.home", "rainy", {"temperature": 9, "temperature_unit": "°C"})
    calls = []
    calendar_calls = []
    async def generate(call):
        calls.append(call)
        return {"data": MODEL}
    async def get_events(call):
        calendar_calls.append(call)
        if case == "unavailable":
            return {}
        result = {"calendar.family": {"events": []}, "calendar.second": {"events": []}}
        if case == "partial":
            result.pop("calendar.second")
        if case == "malformed":
            result["calendar.family"]["events"] = [{"summary": "Bad event", "start": "nonsense"}]
        if case == "extra_calendar":
            result["calendar.unrequested"] = {"events": [{"summary": "Private event", "start": "2026-11-26", "end": "2026-11-27"}]}
        if case == "outside_window":
            result["calendar.family"]["events"] = [{"summary": "Next week", "start": "2026-12-03", "end": "2026-12-04"}]
        if case == "event":
            result["calendar.family"]["events"] = [{"summary": "Library return", "start": "2026-11-26T12:00:00+00:00", "end": "2026-11-26T13:00:00+00:00"}]
        return result
    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    spoken = async_mock_service(hass, "assist_satellite", "announce")
    result = await hass.services.async_call(DOMAIN, "briefing", {}, blocking=True, return_response=True)
    if rt.ai.background_trial.task is not None:
        await finish(rt.ai)
    assert result["spoken"] and spoken[-1].data["message"] == result["message"]
    if case != "no_calendar":
        assert len(calendar_calls) == 1
        request = calendar_calls[0].data
        assert set(request["entity_id"]) == {"calendar.family", "calendar.second"}
        from homeassistant.util import dt as dt_util
        assert dt_util.parse_datetime(request["end_date_time"]) - dt_util.parse_datetime(request["start_date_time"]) == timedelta(hours=24)
    else:
        assert not calendar_calls
    if case in ("complete", "outside_window", "extra_calendar"):
        assert result["facts"] == {"calendar_coverage": "complete"}
        assert not calls
        assert result["message"] == EMPTY
        assert not any(row["samples"] for row in rt.ai.background_trial.report()["readiness"])
    elif case in ("partial", "malformed"):
        assert result["facts"]["calendar_coverage"] == "partial"
        assert "incomplete" in result["message"] and not calls
    elif case == "mixed":
        assert result["facts"] == {"weather": "rainy, 9°C", "calendar_coverage": "complete"}
        assert not calls and result["message"] == "It's rainy, 9°C out. " + EMPTY
        assert not any(row["samples"] for row in rt.ai.background_trial.report()["readiness"])
    elif case == "event":
        assert "Library return" in result["message"] and not calls
    else:
        assert calls and result["message"] == MODEL
