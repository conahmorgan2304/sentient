"""Energy report from Energy-dashboard devices."""

from datetime import datetime, timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.sentient import energy


async def test_report_flags_unusual(hass: HomeAssistant, freezer) -> None:
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 10, 22, 18, 30, tzinfo=tz))
    midnight = datetime(2026, 10, 22, 0, 0, tzinfo=tz)

    def rows(change_today, change_past):
        out = []
        for d in range(0, 8):
            day = midnight - timedelta(days=d)
            for h in range(0, 24):
                t = day + timedelta(hours=h)
                if t >= datetime(2026, 10, 22, 18, 0, tzinfo=tz):
                    continue
                out.append({"start": dt_util.as_utc(t).timestamp(), "change": change_today if d == 0 else change_past})
        return out

    data = {"sensor.heater": rows(0.3, 0.05), "sensor.fridge": rows(0.04, 0.04)}

    class Inst:
        async def async_add_executor_job(self, fn, *args):
            return data

    with patch.object(energy, "_devices", return_value={"sensor.heater": "Heater", "sensor.fridge": "Fridge"}), \
         patch("homeassistant.components.recorder.get_instance", return_value=Inst()):
        report = await energy.async_report(hass)
    heater = report["devices"][0]
    assert heater["name"] == "Heater" and heater["kwh"] == 5.4 and heater["usual"] == 0.9
    assert [u["name"] for u in report["unusual"]] == ["Heater"]
    assert energy.describe(report) == ["Heater has used 5.4 kWh today, about 6.0× its usual"]


async def test_the_house_total_comes_from_the_grid_meter(hass: HomeAssistant, freezer) -> None:
    """The whole house's electricity, from the Energy dashboard's grid meter."""
    tz = dt_util.get_default_time_zone()
    freezer.move_to(datetime(2026, 10, 22, 18, 30, tzinfo=tz))
    midnight = datetime(2026, 10, 22, 0, 0, tzinfo=tz)

    def rows(change_today, change_past):
        out = []
        for d in range(0, 8):
            day = midnight - timedelta(days=d)
            for h in range(0, 24):
                t = day + timedelta(hours=h)
                if t >= datetime(2026, 10, 22, 18, 0, tzinfo=tz):
                    continue
                out.append({"start": dt_util.as_utc(t).timestamp(), "change": change_today if d == 0 else change_past})
        return out

    data = {"sensor.grid": rows(0.75, 0.25), "sensor.grid2": rows(0.25, 0.25)}

    class Inst:
        async def async_add_executor_job(self, fn, *args):
            return data

    prefs = {"energy_sources": [
        {"type": "grid", "stat_energy_from": "sensor.grid"},
        {"type": "grid", "stat_energy_from": "sensor.grid2"},
        {"type": "grid", "stat_energy_from": "sensor.grid"},
    ]}
    with patch.object(energy, "_prefs", return_value=prefs), \
         patch.object(energy, "_devices", return_value={}), \
         patch("homeassistant.components.recorder.get_instance", return_value=Inst()):
        report = await energy.async_report(hass)
    assert report["house"]["name"] == "Grid import"
    assert report["total_kwh"] == 18.0
    assert report["total_scope"] == "grid_import"
    assert report["device_total_kwh"] == 0.0
    assert report["usual_kwh"] == 9.0
    assert report["house"]["kwh"] == 18.0  # 18 hours at 1 kWh
    assert report["house"]["usual"] == 9.0  # the same 18 hours, 7 days running
    assert report["house"]["unusual"] and report["house"]["times_usual"] == 2.0
    assert energy.describe(report) == ["Grid import recorded 18.0 kWh today, about 2.0× its usual"]


async def test_energy_can_be_turned_off(hass: HomeAssistant) -> None:
    from homeassistant.helpers import llm
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.const import DOMAIN

    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={"persona": "Nova", "speakers": [], "energy_insight": False})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    report = await energy.async_report(hass)
    assert report["enabled"] is False and report["devices"] == []
    api = await llm.async_get_api(hass, "sentient", llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    res = await api.async_call_tool(llm.ToolInput(tool_name="sentient_energy", tool_args={}))
    assert "turned off" in getattr(res, "data", res)["error"]


async def test_currency_follows_the_setting_or_home_assistant(hass: HomeAssistant) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.const import DOMAIN

    hass.config.currency = "EUR"
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert energy.currency(hass) == ("EUR", "€") and energy.money(hass, 1.5) == "€1.50"  # Home Assistant's own
    entry.runtime_data.options = {**entry.runtime_data.options, "energy_currency": "usd"}
    assert energy.currency(hass) == ("USD", "$")
    entry.runtime_data.options = {**entry.runtime_data.options, "energy_currency": "XYZ"}
    assert energy.money(hass, 2) == "XYZ 2.00"  # any code, shown as itself


async def test_rate_in_pence_or_in_pounds_both_work(hass: HomeAssistant) -> None:
    """24.5 means pence or cents; 0.1201 can only be dollars or pounds per kWh (5.51 kWh ≈ $0.66, not $0.01)."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.sentient.const import DOMAIN

    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.options = {**entry.runtime_data.options, "energy_price": 0.1201}
    assert round(5.51 * energy._price(hass) / 100, 2) == 0.66
    entry.runtime_data.options = {**entry.runtime_data.options, "energy_price": 24.5}
    assert energy._price(hass) == 24.5


def test_grid_meters_are_unique_and_aggregate_before_median() -> None:
    prefs = {"energy_sources": [
        {"type": "grid", "stat_energy_from": "sensor.a"},
        {"type": "grid", "stat_energy_from": "sensor.b"},
        {"type": "grid", "stat_energy_from": "sensor.a"},
        {"type": "solar", "stat_energy_from": "sensor.solar"},
    ]}
    meters = energy._grid(prefs)
    assert meters == {"sensor.a", "sensor.b"}
    midnight = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = {
        stat: [{"start": midnight - timedelta(days=d), "change": value}
               for d in range(8)]
        for stat, value in [("sensor.a", 1.0), ("sensor.b", 2.0)]
    }
    assert energy._usage(rows, meters, midnight, 1) == {"kwh": 3.0, "usual": 3.0}


def test_grid_supports_legacy_import_flows_and_unified_sources() -> None:
    prefs = {"energy_sources": [
        {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.legacy"},
                                      {"stat_energy_from": "sensor.shared"}],
         "flow_to": [{"stat_energy_to": "sensor.export"}]},
        {"type": "grid", "stat_energy_from": "sensor.shared"},
        {"type": "grid", "stat_energy_from": None, "stat_energy_to": "sensor.other_export"},
        {"type": "solar", "stat_energy_from": "sensor.solar"},
    ]}
    assert energy._grid(prefs) == {"sensor.legacy", "sensor.shared"}


def test_directional_energy_sources_and_unknown_readings(hass):
    prefs = {"energy_sources":[
        {"type":"grid","stat_energy_from":"sensor.import","stat_energy_to":"sensor.export"},
        {"type":"grid","flow_to":[{"stat_energy_to":"sensor.export"}]},
        {"type":"battery","stat_energy_from":"sensor.out","stat_energy_to":"sensor.in","stat_rate":"sensor.rate"},
        {"type":"battery","stat_energy_from":"sensor.out","stat_energy_to":"sensor.in"},
    ]}
    assert energy._grid_export(prefs) == {"sensor.export"}
    assert len(energy._batteries(prefs,hass)) == 1
    hass.states.async_set("sensor.rate", "-0.45", {"unit_of_measurement":"kW"})
    assert energy._battery_rate(hass,"sensor.rate") == -450
    hass.states.async_set("sensor.rate", "0.45", {"unit_of_measurement":"kWh"})
    assert energy._battery_rate(hass,"sensor.rate") is None
    midnight = dt_util.now().replace(hour=0, minute=0, second=0, microsecond=0)
    assert energy._observed_usage({}, {"sensor.export"}, midnight, 1) is None
    assert energy._observed_usage({"sensor.export":[{"start":midnight,"change":0}]}, {"sensor.export"}, midnight, 1)["kwh"] == 0


async def test_directional_sources_never_create_consumption_or_cost(hass: HomeAssistant, freezer):
    from homeassistant.helpers import llm
    from custom_components.sentient.llm_api import EnergyTool

    tz = dt_util.get_default_time_zone()
    now = datetime(2026, 10, 22, 18, 30, tzinfo=tz)
    freezer.move_to(now)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    row = lambda value: [{"start": midnight, "change": value}]
    prefs = {"energy_sources": [
        {"type": "grid", "stat_energy_to": "sensor.export"},
        {"type": "battery", "stat_energy_to": "sensor.charge", "stat_energy_from": "sensor.discharge", "stat_rate": "sensor.rate"},
        {"type": "battery", "stat_energy_to": "sensor.charge2", "stat_energy_from": "sensor.discharge2"},
    ]}
    hass.states.async_set("sensor.rate", "-1", {"unit_of_measurement": "kW"})

    class Inst:
        async def async_add_executor_job(self, fn, *args):
            return {"sensor.export": row(0), "sensor.charge": row(2), "sensor.discharge2": row(0)}

    with patch.object(energy, "_prefs", return_value=prefs), patch.object(energy, "_price", return_value=24.5), \
         patch("homeassistant.components.recorder.get_instance", return_value=Inst()):
        report = await energy.async_report(hass)
        assert report["total_kwh"] is None and report["cost_today"] is None and report["total_scope"] is None
        assert report["grid_export"] == {"kwh": 0.0}
        assert report["batteries"][0] == {"name": "sensor.charge", "power_w": -1000.0, "charge_kwh": 2.0, "discharge_kwh": None}
        assert report["batteries"][1]["charge_kwh"] is None and report["batteries"][1]["discharge_kwh"] == 0.0
        tool = EnergyTool()
        data = await tool.async_call(hass, llm.ToolInput(tool_name="sentient_energy", tool_args={}), llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
        assert data["total_kwh_today"] is None and data["tracked_device_kwh"] is None
        assert data["grid_export"]["kwh"] == 0.0 and data["batteries"][1]["discharge_kwh"] == 0.0
        restricted = await energy.async_report(hass, lambda entity: entity == "sensor.export")
        assert restricted["grid_export"] == {"kwh": 0.0} and restricted["batteries"] == []


async def test_missing_grid_and_partial_device_data_are_unknown_not_zero(hass: HomeAssistant, freezer):
    now = datetime(2026, 10, 22, 18, 30, tzinfo=dt_util.get_default_time_zone())
    freezer.move_to(now)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    prefs = {"energy_sources": [{"type": "grid", "stat_energy_from": "sensor.grid"}],
             "device_consumption": [{"stat_consumption": "sensor.a"}, {"stat_consumption": "sensor.b"}]}
    class Inst:
        async def async_add_executor_job(self, fn, *args):
            return {"sensor.a": [{"start": midnight, "change": 0}]}
    with patch.object(energy, "_prefs", return_value=prefs), patch.object(energy, "_price", return_value=24.5), \
         patch("homeassistant.components.recorder.get_instance", return_value=Inst()):
        report = await energy.async_report(hass)
    assert report["house"]["kwh"] is None and report["total_kwh"] is None and report["cost_today"] is None
    assert report["devices"][0]["kwh"] == 0.0 and report["devices"][1]["kwh"] is None
    assert not report["device_data_available"] and report["device_total_kwh"] is None


def test_recorder_conversion_requires_known_energy_units(hass):
    metadata = {"sensor.wh": (1, {"unit_of_measurement": "Wh"}),
                "sensor.power": (2, {"unit_of_measurement": "W"}),
                "sensor.unknown": (3, {"unit_of_measurement": None})}
    now = dt_util.utcnow()
    with patch("homeassistant.components.recorder.statistics.get_metadata", return_value=metadata), \
         patch("homeassistant.components.recorder.statistics.statistics_during_period", return_value={"sensor.wh": []}) as rows:
        assert energy._energy_rows(hass, now, now, set(metadata)) == {"sensor.wh": []}
        rows.assert_called_once_with(hass, now, now, {"sensor.wh"}, "hour", {"energy": "kWh"}, {"change"})


async def test_measured_grid_zero_is_valid_but_missing_week_is_not_a_usual_zero(hass, freezer):
    now = datetime(2026, 10, 22, 18, 30, tzinfo=dt_util.get_default_time_zone())
    freezer.move_to(now)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    prefs = {"energy_sources": [{"type": "grid", "stat_energy_from": "sensor.grid"}]}
    class Inst:
        async def async_add_executor_job(self, fn, *args):
            return {"sensor.grid": [{"start": midnight, "change": 0}]}
    with patch.object(energy, "_prefs", return_value=prefs), patch.object(energy, "_price", return_value=24.5), \
         patch("homeassistant.components.recorder.get_instance", return_value=Inst()):
        report = await energy.async_report(hass)
    assert report["total_kwh"] == 0.0 and report["cost_today"] == 0.0
    assert report["usual_kwh"] is None and report["house"]["usual"] is None
    assert not report["house"].get("unusual")
