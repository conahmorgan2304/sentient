"""Outages and recoveries feed recurrence learning through real House Health checks."""
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.dropout_forecasts import DropoutForecasts, Observation


@pytest.mark.parametrize("restored", [False, True])
async def test_health_check_learns_only_confirmed_recovery_intervals(
        hass: HomeAssistant, freezer, hass_ws_client, hass_read_only_access_token, restored):
    cfg = MockConfigEntry(domain="test_hub")
    cfg.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=cfg.entry_id,
                                                    identifiers={("test_hub", "plug")}, name="Hall plug")
    registry = er.async_get(hass)
    switch = registry.async_get_or_create("switch", "test_hub", "plug", device_id=device.id).entity_id
    link = registry.async_get_or_create("binary_sensor", "test_hub", "link", device_id=device.id).entity_id
    hass.states.async_set(switch, "on")
    hass.states.async_set(link, "on", {"device_class": "connectivity"})
    entry = MockConfigEntry(domain="sentient", title="Nova", unique_id="sentient", data={"persona": "Nova"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    dog = rt.watchdog
    admin = await hass_ws_client(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)

    def check(state, restored=False):
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(switch, "on")
        hass.states.async_set(link, state, {"device_class": "connectivity", "restored": restored})
        return rt.health.async_check()

    for _ in range(3):
        # Health does not confirm a new disconnection until its existing ten-minute delay.
        assert not any(i.get("device_id") == device.id and i["kind"] == "offline" for i in check("off"))
        check("off")
        assert any(i.get("device_id") == device.id and i["kind"] == "offline" for i in check("off"))
        check("on")
        check("on")

    plan = dog.dropout_planning()
    assert len(plan["upcoming"]) == 1 and plan["upcoming"][0]["samples"] == 2
    assert plan["upcoming"][0]["name"] == "Hall plug"
    assert not any(i["kind"] == "offline" for i in rt.health.issues)
    assert not any("recurrence" in i.get("text", "") for i in rt.health.issues)
    for idx, client in enumerate((admin, reader), 1):
        await client.send_json({"id": idx, "type": "sentient/mind/details"})
        result = (await client.receive_json())["result"]
        if idx == 1:
            assert result["dropout_planning"] == plan
        else:
            assert "dropout_planning" not in result
    check("off", restored)
    check("off", restored)
    check("off", restored)
    assert dog.dropout_planning()["outcomes"]["unverified" if restored else "hit"] == 1
    assert not dog.dropout_planning()["upcoming"]
    assert any(i.get("device_id") == device.id and i["kind"] == "offline" for i in rt.health.issues)
    # Guest mode intentionally cancels an in-flight forecast as unverified.
    # Test guest visibility after scoring the recurrence so a scheduled health
    # callback during the awaited websocket round trip cannot invalidate it.
    rt.speech.guest_mode = True
    await admin.send_json({"id": 3, "type": "sentient/mind/details"})
    assert "dropout_planning" not in (await admin.receive_json())["result"]
    rt.speech.guest_mode = False
    assert dog.dropout_planning()["outcomes"]["unverified" if restored else "hit"] == 1
    rt.options["offline_cases"] = False
    check("on")
    assert not dog.dropout_forecasts.rows
    assert not dog.dropout_planning()


def _trial(now, intervals, status="online"):
    dog = DropoutForecasts({"device": {"source": "old", "activity": now.timestamp(),
                                        "intervals": intervals, "outcomes": []}})
    dog.observe(now, {"device": Observation("old", "offline", "Plug")}, set())
    now += timedelta(minutes=5)
    dog.observe(now, {"device": Observation("old", status, "Plug")}, set())
    return dog, now


@pytest.mark.parametrize(("intervals", "repeat", "expected"), [
    ([600, 1200], True, "hit"),
    ([600, 1200], False, "false_alarm"),
    ([100000, 110000], True, "miss"),
    ([100000, 110000], False, "clear"),
])
def test_actual_repeat_or_verified_end_scores_original_forecast(intervals, repeat, expected):
    dog, now = _trial(dt_util.utcnow(), intervals)
    assert dog.rows["device"]["pending"]["predicted"] == (intervals[0] < 86400)
    for i in range(1, 289):
        at = now + timedelta(minutes=5 * i)
        dog.observe(at, {"device": Observation("old", "offline" if repeat and i == 10 else "online", "Plug")}, set())
        if repeat and i == 10:
            break
    assert dog.report(at, set())["outcomes"][expected] == 1


def test_missing_observation_restart_and_source_change_are_not_clearance():
    dog, now = _trial(dt_util.utcnow(), [600, 1200])
    assert dog.report(now, set())["upcoming"]
    dog.observe(now + timedelta(minutes=13), {"device": Observation("old", "online", "Plug")}, set())
    assert dog.report(now + timedelta(minutes=13), set())["outcomes"]["unverified"] == 1
    dog, now = _trial(dt_util.utcnow(), [600, 1200])
    reloaded = DropoutForecasts(dog.rows)
    assert reloaded.report(now, set())["outcomes"]["unverified"] == 1
    assert not reloaded.report(now, set())["upcoming"]
    dog.observe(now + timedelta(minutes=5), {"device": Observation("new", "online", "Plug")}, set())
    assert not dog.report(now, set())


def test_guest_pause_and_ignore_remove_predictive_evidence():
    dog, now = _trial(dt_util.utcnow(), [600, 1200])
    dog.observe(now + timedelta(minutes=5), {}, set(), paused=True)
    assert dog.report(now + timedelta(minutes=5), set())["outcomes"]["unverified"] == 1
    dog.observe(now + timedelta(minutes=10), {}, {"device"})
    assert not dog.rows
