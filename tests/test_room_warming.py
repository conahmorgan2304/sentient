"""Is the room warming? A read-only check from the thermostat's own last hour (Marketplace plan item 8)."""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.heating import warming_from

NOW = dt_util.parse_datetime("2026-12-07T08:00:00+00:00")
MEASURED = {"rate": 1.2, "episodes": 4, "validation": {"status": "measured"}}


def _st(minutes_ago: float, cur, state="heat", target=21.0, action="heating"):
    when = NOW - timedelta(minutes=minutes_ago)
    attrs = {"current_temperature": cur, "temperature": target, "hvac_action": action}
    return State("climate.lounge", state, attrs, last_changed=when, last_updated=when, last_reported=when)


def test_measured_rise_with_period_and_report_age() -> None:
    out = warming_from([_st(30, 19.1), _st(15, 19.4), _st(2, 19.7)], NOW)
    assert (out["status"], out["from"], out["to"], out["rise"], out["over_minutes"]) == ("measured", 19.1, 19.7, 0.6, 30)
    assert out["report_age_minutes"] == 2 and out["thermostat_reports"] == "heating"
    assert out["label"] is None and out["note"] == "not enough comparable history to say whether that's slow"
    assert "window" not in str(out) and "because" not in str(out)  # never a cause


def test_slow_or_normal_only_with_comparable_history() -> None:
    normal = warming_from([_st(30, 19.1), _st(2, 19.7)], NOW, MEASURED)  # 1.2°/h against a usual 1.2
    slow = warming_from([_st(30, 19.1), _st(2, 19.2)], NOW, MEASURED)
    assert (normal["label"], slow["label"]) == ("normal", "slow")
    unmeasured = warming_from([_st(30, 19.1), _st(2, 19.2)], NOW, {**MEASURED, "validation": {"status": "insufficient_data"}})
    small_gap = warming_from([_st(30, 20.6), _st(2, 20.7)], NOW, MEASURED)  # target only 0.4 above: not how it learned
    assert unmeasured["label"] is None and small_gap["label"] is None


def test_cant_tell_cases() -> None:
    assert warming_from([], NOW)["status"] == "can't tell"
    assert warming_from([_st(30, 19.1), _st(2, None, state="unavailable")], NOW)["status"] == "can't tell"
    old = warming_from([_st(50, 19.1), _st(45, 19.3)], NOW)
    assert old["status"] == "can't tell" and "minutes old" in old["why"]
    assert warming_from([_st(3, 19.1)], NOW)["status"] == "can't tell"  # one reading
    coarse = warming_from([_st(40, 19.0), _st(20, 19.0), _st(1, 19.0)], NOW, MEASURED)
    assert coarse["status"] == "can't tell" and "resolution" in coarse["why"] and "label" not in coarse
    assert warming_from([_st(30, 19.1), _st(2, 19.1, state="off")], NOW)["status"] == "off"


OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00", "heating_entities": ["climate.lounge"]}


async def _api(hass: HomeAssistant, on: bool = True):
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, "warming_check": on})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("climate.lounge", "heat", {"friendly_name": "Lounge", "current_temperature": 19.5,
                                                     "temperature": 21})
    async_expose_entity(hass, "conversation", "climate.lounge", True)
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    return entry, await llm.async_get_api(hass, DOMAIN, ctx)


async def test_tool_is_off_by_default_and_hidden(hass: HomeAssistant) -> None:
    _, api = await _api(hass, on=False)
    assert "sentient_room_warming" not in [t.name for t in api.tools]


async def test_tool_reads_only_and_makes_no_model_calls(hass: HomeAssistant) -> None:
    entry, api = await _api(hass)
    assert "sentient_room_warming" in [t.name for t in api.tools]
    fake = {"zone": "Lounge", "status": "measured", "rise": 0.4}
    with patch.object(entry.runtime_data.heating, "async_warming", AsyncMock(return_value=fake)) as warming, \
            patch("custom_components.sentient.ai.async_generate", AsyncMock()) as model:
        out = await api.async_call_tool(llm.ToolInput("sentient_room_warming", {"zone": "lounge"}))
    assert out == {"zones": [fake]} and warming.await_args.args == ("climate.lounge",) and not model.called


async def test_tool_respects_exposure_and_guests(hass: HomeAssistant) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    entry, api = await _api(hass)
    async_expose_entity(hass, "conversation", "climate.lounge", False)
    out = await api.async_call_tool(llm.ToolInput("sentient_room_warming", {}))
    assert "exposed" in out["error"]
    async_expose_entity(hass, "conversation", "climate.lounge", True)
    entry.runtime_data.speech.guest_mode = True
    out = await api.async_call_tool(llm.ToolInput("sentient_room_warming", {}))
    assert "guests" in out["error"]


async def test_without_the_recorder_it_says_cant_tell(hass: HomeAssistant) -> None:
    entry, _ = await _api(hass)
    out = await entry.runtime_data.heating.async_warming("climate.lounge")
    assert out == {"zone": "Lounge", "status": "can't tell", "why": "Home Assistant's history isn't available"}


async def test_reads_the_real_recorder(recorder_mock, hass: HomeAssistant, freezer) -> None:
    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    from custom_components.sentient.heating import Heating

    attrs = {"friendly_name": "Lounge", "temperature": 21, "hvac_action": "heating"}
    start = dt_util.utcnow()
    for minutes, cur in ((0, 19.1), (15, 19.4), (30, 19.7)):
        freezer.move_to(start + timedelta(minutes=minutes))
        hass.states.async_set("climate.lounge", "heat", {**attrs, "current_temperature": cur})
        await async_wait_recording_done(hass)
    heating = Heating(hass, "test", {"heating_entities": ["climate.lounge"]}, None)
    out = await heating.async_warming("climate.lounge")
    assert (out["status"], out["from"], out["to"], out["rise"]) == ("measured", 19.1, 19.7, 0.6), out
