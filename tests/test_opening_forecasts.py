"""Real HA contact changes score a prior, separate forecast without making claims or taking action."""
from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.expectations import Expectations
from custom_components.sentient.opening_forecasts import HORIZON, MAX_RECEIPTS, OpeningForecasts
from tests.test_brain import _setup


async def _contact(hass, brain, freezer, expected):
    config = MockConfigEntry(domain="contact_demo", state=ConfigEntryState.LOADED)
    config.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=config.entry_id,
                                                 identifiers={("contact_demo", "contact")})
    entity = er.async_get(hass).async_get_or_create("binary_sensor", "contact_demo", "door", device_id=dev.id,
                                                   config_entry=config).entity_id
    hass.states.async_set(entity, "off", {"device_class": "door"})
    await hass.async_block_till_done(wait_background_tasks=True)
    brain.expect.days = [10, 10]
    at = dt_util.utcnow().timestamp() + 1800
    for _ in range(20):
        brain.expect.learn(entity, "on", at if expected else at - 6 * 3600)
    return entity, config


async def _tick(hass, brain):
    brain._every_ten(dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(("expected", "happened", "result"), [
    (True, True, "hit"), (True, False, "false_alarm"),
    (False, True, "miss"), (False, False, "clear"),
])
async def test_forward_openings_scores_live_contact_against_frozen_prior_decision(hass: HomeAssistant, freezer,
                                                                         expected, happened, result):
    rt = (await _setup(hass)).runtime_data
    brain = rt.brain
    entity, _ = await _contact(hass, brain, freezer, expected)
    await _tick(hass, brain)
    forecast = brain.expect.forward_openings
    assert forecast.pending[entity].expected is expected
    assert not any(forecast.report(dt_util.utcnow().timestamp())["outcomes"].values())
    start = forecast.pending[entity].start
    if happened:
        freezer.tick(timedelta(minutes=2))
        hass.states.async_set(entity, "on", {"device_class": "door"})
        await hass.async_block_till_done(wait_background_tasks=True)
    else:
        # Readable same-source state and no observation gaps. Only fresh
        # confirmation at the end of the hour can prove a quiet window.
        for _ in range(6):
            freezer.tick(timedelta(minutes=10))
            hass.states.async_set(entity, "off", {"device_class": "door"})
            await _tick(hass, brain)
    report = (await brain.async_status())["forward_openings"]
    assert report["outcomes"][result] == 1
    assert forecast.receipts[0] == {"start": start, "result": result}
    assert sum(report["outcomes"].values()) == 1
    # Outcome is about reported openings, not the retrospective familiarity number.
    assert report["kind"] == "reported_contact_openings"


@pytest.mark.parametrize("change", ["gap", "unknown", "restored", "removed", "config", "guest", "stale_end"])
async def test_ambiguous_observations_are_unverified(hass, freezer, change):
    rt = (await _setup(hass)).runtime_data
    brain = rt.brain
    entity, config = await _contact(hass, brain, freezer, True)
    await _tick(hass, brain)
    forecast = brain.expect.forward_openings
    assert entity in forecast.pending
    freezer.tick(timedelta(minutes=2))
    if change == "unknown":
        hass.states.async_set(entity, "unavailable", {"device_class": "door"})
    elif change == "restored":
        hass.states.async_set(entity, "on", {"device_class": "door", "restored": True})
    elif change == "removed":
        hass.states.async_remove(entity)
    elif change == "config":
        hass.config_entries.async_update_entry(config, options={"different": True})
    elif change == "guest":
        from custom_components.sentient.const import EVENT_MODE_CHANGED
        hass.bus.async_fire(EVENT_MODE_CHANGED, {"guest_mode": True})
    elif change == "gap":
        freezer.tick(timedelta(minutes=11))
    elif change == "stale_end":
        freezer.tick(timedelta(minutes=8))
        for _ in range(6):
            await _tick(hass, brain)
            freezer.tick(timedelta(minutes=10))
    await hass.async_block_till_done(wait_background_tasks=True)
    if change in ("gap", "config"):
        await _tick(hass, brain)
    report = forecast.report(dt_util.utcnow().timestamp())
    assert report["outcomes"]["unverified"] == 1
    assert sum(report["outcomes"].values()) == 1


async def test_restart_and_forget_do_not_promote_or_restore_pending_evidence(hass, freezer):
    rt = (await _setup(hass)).runtime_data
    brain = rt.brain
    entity, _ = await _contact(hass, brain, freezer, True)
    await _tick(hass, brain)
    saved = brain.expect.dump()
    assert entity not in repr(saved["forward_openings"])
    again = Expectations()
    again.load(saved)
    assert again.forward_openings.report(dt_util.utcnow().timestamp())["outcomes"]["unverified"] == 1
    assert not again.forward_openings.pending
    start = dt_util.utcnow().timestamp()
    await brain.async_save()
    # A queued old model must not restore deleted windows.
    await brain.db.call(lambda c: brain.db.forget_since(c, start, start + 2))
    brain.db.forget_window(start, start + 2)
    import json
    await brain.db.call(lambda c: brain.db.set_kv_text(c, "expectations", json.dumps(saved)))
    persisted = await brain.db.call(lambda c: brain.db.get_kv(c, "expectations"))
    assert persisted["forward_openings"] == {"receipts": [], "pending": []}
    brain.forget_since(dt_util.utc_from_timestamp(start), until=start + 2)
    assert not brain.expect.forward_openings.pending


def test_receipt_count_is_bounded_and_old_results_are_excluded():
    model = OpeningForecasts()
    now = dt_util.utcnow().timestamp()
    for i in range(MAX_RECEIPTS + 10):
        model._receipt(now - 31 * 86400 + i, "hit")
    assert len(model.receipts) == MAX_RECEIPTS
    assert model.report(now)["outcomes"]["hit"] == 0


async def test_forward_receipts_available_only_to_admin_out_of_guest_mode(hass, freezer, hass_ws_client,
                                                                           hass_read_only_access_token):
    rt = (await _setup(hass)).runtime_data
    brain = rt.brain
    entity, _ = await _contact(hass, brain, freezer, True)
    await _tick(hass, brain)
    freezer.tick(timedelta(minutes=2))
    hass.states.async_set(entity, "on", {"device_class": "door"})
    await hass.async_block_till_done(wait_background_tasks=True)
    admin = await hass_ws_client(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    for idx, client in enumerate((admin, reader), 1):
        await client.send_json({"id": idx, "type": "sentient/brain"})
        result = (await client.receive_json())["result"]
        assert result["prediction"]["kind"] == "retrospective_familiarity"
        if client is admin:
            assert result["forward_openings"]["outcomes"]["hit"] == 1
        else:
            assert "forward_openings" not in result
    rt.speech.guest_mode = True
    await admin.send_json({"id": 3, "type": "sentient/brain"})
    assert "forward_openings" not in (await admin.receive_json())["result"]
