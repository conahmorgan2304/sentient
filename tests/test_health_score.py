"""House health score: every point taken off is explained, load is kept apart from neglect, exceptions cost nothing."""

from datetime import timedelta
from types import SimpleNamespace

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.health_score import house_score


def _host(hass: HomeAssistant, key: str, value: str, obj: str) -> None:
    reg = er.async_get(hass)
    entry = reg.async_get_or_create("sensor", "systemmonitor", obj, suggested_object_id=obj, translation_key=key)
    hass.states.async_set(entry.entity_id, value, {"friendly_name": obj.replace("_", " ")})


def _backup(hass: HomeAssistant, when) -> None:
    reg = er.async_get(hass)
    entry = reg.async_get_or_create("sensor", "backup", "last_ok", suggested_object_id="backup_last_ok",
                                    translation_key="last_successful_automatic_backup")
    hass.states.async_set(entry.entity_id, when.isoformat() if when else "unknown")


def _health(*issues):
    return SimpleNamespace(issues=list(issues))


async def test_a_healthy_house_scores_100_and_lists_what_it_cant_measure(hass: HomeAssistant) -> None:
    now = dt_util.utcnow()
    _host(hass, "disk_use_percent", "40", "disk_use")
    _host(hass, "processor_use", "12", "processor_use")
    _host(hass, "memory_use_percent", "50", "memory_use")
    _backup(hass, now - timedelta(hours=20))
    result = house_score(hass, _health(), {}, now)
    assert result["score"] == 100 and result["neglect"] == [] and result["load"] == []
    assert result["not_measured"] == ["database size (no sensor in Home Assistant)"]


async def test_a_known_bad_house_loses_the_documented_points(hass: HomeAssistant) -> None:
    now = dt_util.utcnow()
    _host(hass, "disk_use_percent", "90", "disk_use")  # 8
    _host(hass, "processor_use", "100", "processor_use")  # load 5
    _host(hass, "memory_use_percent", "50", "memory_use")
    _backup(hass, now - timedelta(days=5))  # 8
    old = now - timedelta(hours=3)
    issues = [{"kind": "offline", "name": f"Plug {n}", "since": old.isoformat(), "device_id": None} for n in range(7)]
    issues += [{"kind": "battery", "name": "Back door", "level": 9}]
    hass.states.async_set("update.frigate", "on", {"friendly_name": "Frigate"})
    hass.states.async_set("update.frigate", "on", {"friendly_name": "Frigate"})
    ir.async_create_issue(hass, "zha", "radio", is_fixable=False, severity=ir.IssueSeverity.ERROR, translation_key="radio")
    later = now + timedelta(days=8)  # the update has waited past its week; the devices are still offline
    _backup(hass, later - timedelta(days=5))
    result = house_score(hass, _health(*issues), {}, later)
    kinds = {d["kind"]: d["points"] for d in result["neglect"] + result["load"]}
    # offline capped at 15 (7 x 3), battery 1, update 1, error repair 4, backup 8, disk 8 = 37 neglect; processor 5 load
    assert result["neglect_points"] == 37 and result["load_points"] == 5 and result["score"] == 58
    assert kinds["processor"] == 5 and kinds["disk"] == 8 and kinds["backup"] == 8 and kinds["repair"] == 4
    assert all(d["cause"] and d["fix"] for d in result["neglect"] + result["load"])
    assert {d["kind"] for d in result["load"]} == {"processor"}  # load kept apart from neglect


async def test_grace_periods_and_exceptions_cost_nothing(hass: HomeAssistant, freezer) -> None:
    hass.states.async_set("update.ignored", "on", {"friendly_name": "Ignored"})
    ir.async_create_issue(hass, "zha", "noisy", is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key="noisy")
    ir.async_ignore_issue(hass, "zha", "noisy", True)
    freezer.tick(timedelta(days=8))
    hass.states.async_set("update.fresh", "on", {"friendly_name": "Fresh update"})  # waited less than a week
    now = dt_util.utcnow()
    recent = {"kind": "offline", "name": "Kettle", "since": (now - timedelta(minutes=30)).isoformat(), "device_id": None}
    result = house_score(hass, _health(recent), {"health_ignore": ["update.ignored"]}, now)
    assert result["neglect"] == [] and result["score"] == 100


async def test_a_battery_device_gets_a_day_before_it_counts(hass: HomeAssistant) -> None:
    from homeassistant.helpers import device_registry as dr

    other = MockConfigEntry(domain="zha")
    other.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("zha", "x")}, name="Door")
    ent = er.async_get(hass).async_get_or_create("sensor", "zha", "door_batt", suggested_object_id="door_batt",
                                                 device_id=dev.id)
    hass.states.async_set(ent.entity_id, "80", {"device_class": "battery"})
    now = dt_util.utcnow()
    item = {"kind": "offline", "name": "Door", "since": (now - timedelta(hours=5)).isoformat(), "device_id": dev.id}
    assert house_score(hass, _health(item), {}, now)["neglect"] == []
    item["since"] = (now - timedelta(hours=25)).isoformat()
    assert house_score(hass, _health(item), {}, now)["neglect"][0]["points"] == 3


async def test_it_rounds_down_so_100_means_nothing(hass: HomeAssistant) -> None:
    _host(hass, "processor_use", "81", "processor_use")  # 0.25 points
    assert house_score(hass, _health(), {})["score"] == 99


async def test_the_sensor_always_carries_the_score(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []},
                            options={"health_score": False})  # an old switch-off is put back
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    health_entity = next(s.entity_id for s in hass.states.async_all("sensor") if "issues" in s.attributes)
    hass.config_entries.async_entries(DOMAIN)[0].runtime_data.health.async_check()
    await hass.async_block_till_done()
    assert hass.states.get(health_entity).attributes["score"]["score"] == 100


async def test_a_repair_is_named_as_a_person_would_read_it(hass: HomeAssistant) -> None:
    """Live 7 Dec: the score said "Repair from homeassistant: config_entry_reauth"."""
    now = dt_util.utcnow()
    _backup(hass, now - timedelta(hours=20))
    ir.async_create_issue(hass, "homeassistant", "config_entry_reauth_vac", is_fixable=False,
                          issue_domain="xiaomi_cloud_map_extractor", severity=ir.IssueSeverity.ERROR,
                          translation_key="config_entry_reauth", translation_placeholders={"name": "vacuum"})
    ir.async_create_issue(hass, "zha", "radio", is_fixable=False, severity=ir.IssueSeverity.WARNING,
                          translation_key="radio_slow")
    causes = sorted(d["cause"] for d in house_score(hass, _health(), {}, now)["neglect"] if d["kind"] == "repair")
    assert causes == ["A repair for zha: radio slow", "vacuum needs you to sign in again"]


async def test_load_score_follows_real_monitor_samples_without_full_health_checks(hass, freezer):
    from unittest.mock import patch

    from custom_components.sentient.const import EVENT_HEALTH_CHANGED, EVENT_HEALTH_SCORE_CHANGED
    from custom_components.sentient.health import LOAD_REFRESH_DELAY
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    _host(hass, "processor_use", "100", "processor_use")
    _host(hass, "memory_use_percent", "50", "memory_use")
    _host(hass, "disk_use_percent", "90", "disk_use")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []},
                            options={"health_score": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    health = entry.runtime_data.health
    entity = next(s.entity_id for s in hass.states.async_all("sensor") if "issues" in s.attributes)
    def shown():
        return hass.states.get(entity).attributes["score"]
    assert shown()["score"] == 87
    assert health._load_report_unsub is None
    assert shown()["load_points"] == 5 and shown()["neglect_points"] == 8
    full_events, score_events = [], []
    unsubscribe = hass.bus.async_listen(EVENT_HEALTH_CHANGED, full_events.append)
    score_unsubscribe = hass.bus.async_listen(EVENT_HEALTH_SCORE_CHANGED, score_events.append)

    async def settle():
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=LOAD_REFRESH_DELAY + 1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    with patch.object(health, "async_check", wraps=health.async_check) as full_check:
        # A genuine initial high reading counts immediately and is not suppressed.
        hass.states.async_set("sensor.processor_use", "100")
        await settle()
        assert shown()["score"] == 87 and not score_events
        hass.states.async_set("sensor.unrelated", "14")
        await settle()
        assert not score_events
        # Both relevant sensors change in the same reporting burst: one score update.
        hass.states.async_set("sensor.processor_use", "14")
        hass.states.async_set("sensor.memory_use", "92")
        await settle()
        assert shown()["score"] == 91 and shown()["load_points"] == 1
        assert shown()["neglect_points"] == 8
        assert len(score_events) == 1
        hass.states.async_set("sensor.memory_use", "50")
        await settle()
        assert shown()["score"] == 92 and len(score_events) == 2
        hass.states.async_set("sensor.processor_use", "100")
        await settle()
        assert shown()["score"] == 87 and len(score_events) == 3
        hass.states.async_set("sensor.processor_use", "unavailable")
        await settle()
        assert shown()["score"] == 92 and "processor (no usable System Monitor reading)" in shown()["not_measured"]
        assert len(score_events) == 4
        assert not full_events and not full_check.called
        # An in-flight refresh cannot publish after the feature is disabled.
        hass.states.async_set("sensor.processor_use", "100")
        await hass.async_block_till_done()
        health.options["health_score"] = False
        await settle()
        assert len(score_events) == 4
    unsubscribe()
    score_unsubscribe()


async def test_stale_high_measurement_remains_deducted_and_fresh_same_value_recovers_label(hass, freezer):
    from custom_components.sentient.health import LOAD_REFRESH_DELAY
    from custom_components.sentient.health_score import LOAD_STALE
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    _host(hass, "processor_use", "100", "processor_use")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []},
                            options={"health_score": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    health = entry.runtime_data.health
    freezer.tick(LOAD_STALE + timedelta(seconds=1))
    health.async_check()
    assert health.score["score"] == 95
    assert "reading is stale" in health.score["load"][0]["cause"]
    assert "processor (last reported reading is stale)" in health.score["not_measured"]
    assert health._load_reports == ("sensor.processor_use",)
    assert health._load_report_unsub is not None
    # Same-value System Monitor report is a genuine fresh observation.
    hass.states.async_set("sensor.processor_use", "100", {"friendly_name": "processor use"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=LOAD_REFRESH_DELAY + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert health.score["score"] == 95
    assert "right now" in health.score["load"][0]["cause"]
    assert "processor (last reported reading is stale)" not in health.score["not_measured"]
    assert health._load_report_unsub is None
    # Cancel both subscriptions and an already queued callback on stop.
    hass.states.async_set("sensor.processor_use", "14")
    await hass.async_block_till_done()
    health.async_stop()
    freezer.tick(timedelta(seconds=LOAD_REFRESH_DELAY + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert health.score["score"] == 95
    assert health._load_pending is None and health._load_unsub is None and health._load_report_unsub is None


async def test_stale_low_load_is_not_measured_not_verified(hass, freezer):
    from custom_components.sentient.health_score import LOAD_STALE

    _host(hass, "processor_use", "14", "processor_use")
    _host(hass, "memory_use_percent", "50", "memory_use")
    freezer.tick(LOAD_STALE + timedelta(seconds=1))
    result = house_score(hass, _health(), {})
    assert result["score"] == 100 and not result["load"]
    assert "processor (last reported reading is stale)" in result["not_measured"]
    assert "memory (last reported reading is stale)" in result["not_measured"]


async def test_only_selected_stale_sensor_gets_same_value_subscription(hass, freezer):
    from custom_components.sentient.health_score import LOAD_STALE, host_load_sources, stale_load_sources
    _host(hass, "processor_use", "100", "processor_high")
    freezer.tick(LOAD_STALE + timedelta(seconds=1))
    _host(hass, "processor_use", "14", "processor_low")
    sources = host_load_sources(hass)
    score = house_score(hass, _health(), {})
    assert score["score"] == 95
    assert stale_load_sources(hass, score, sources) == ("sensor.processor_high",)
