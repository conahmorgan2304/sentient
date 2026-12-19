"""Reflexes observe a real Assist route without changing how HA carries it out."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import Context, State
from homeassistant.helpers import area_registry, device_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import reflexes
from custom_components.sentient.switch import set_guest_mode
from tests.test_guarded_command_reply import LAMP, NAME, assist, power
from tests.test_heating_programmes import _setup


def _room(hass, name):
    entry = MockConfigEntry(domain="esphome")
    entry.add_to_hass(hass)
    area = area_registry.async_get(hass).async_create(name)
    registry = device_registry.async_get(hass)
    device = registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("esphome", name)})
    registry.async_update_device(device.id, area_id=area.id)
    satellite = f"assist_satellite.{name.lower()}"
    hass.states.async_set(satellite, "idle")
    return device.id, satellite


async def test_shadow_observes_confirmed_voice_turn_but_never_serves_it(hass, assist):
    turn, rounds, calls, _, _, rt = assist
    device, satellite = _room(hass, "Study")
    clock = SimpleNamespace(now=100.0)
    with patch.object(reflexes, "time", SimpleNamespace(monotonic=lambda: clock.now)):
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        speech, listen, _ = await turn("Turn off the Desk Lamp", [power(LAMP, "turn_off")],
                                       device=device, satellite=satellite)
        assert "Desk Lamp is off" in speech and not listen
        assert len(calls) == 1 and rounds.await_count == 1
        shadow = reflexes.of(rt)
        assert not shadow.learned and len(shadow.pending) == 1
        assert LAMP in [v[0] for v in shadow.pending.values()]
        assert all("desk lamp" not in repr(key).lower() for key in shadow.pending)

        clock.now += reflexes.CORRECTION_WINDOW + 1
        assert shadow.summary() == {"learned": 1, "would_match": 0, "agreed": 0}
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn("Turn off the Desk Lamp", [power(LAMP, "turn_off")], device=device, satellite=satellite)
        # The provider still ran and there was only its own one service call.
        assert len(calls) == 2 and rounds.await_count == 1
        assert shadow.summary() == {"learned": 1, "would_match": 1, "agreed": 1}

        clock.now += 1
        device_other, sat_other = _room(hass, "Lounge")
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn("Turn off the Desk Lamp", [power(LAMP, "turn_off")], device=device_other, satellite=sat_other)
        assert len(calls) == 3 and rounds.await_count == 1
        assert shadow.summary() == {"learned": 1, "would_match": 1, "agreed": 1}
        assert len(shadow.pending) == 1


@pytest.mark.parametrize("fault", ["wrong_context", "no_report", "another_service", "second_provider", "wrong_target", "mixed_tools"])
def test_weak_evidence_does_not_train_reflex(fault):
    shadow = reflexes.Reflexes()
    obs = shadow.start("room", "Turn off the desk lamp", LAMP)
    obs.provider(main=True)
    context = Context()
    dispatch = {"domain": "light", "service": "turn_off", "service_data": {"entity_id": LAMP}}
    obs.dispatched(SimpleNamespace(context=context, data=dispatch))
    if fault == "another_service":
        obs.dispatched(SimpleNamespace(context=context, data={**dispatch, "service": "turn_on"}))
    if fault == "second_provider":
        obs.provider(main=False)
    if fault == "mixed_tools":
        obs.tool_result("sentient_control")
        obs.tool_result("sentient_watch")
    if fault != "no_report":
        eid = "light.other" if fault == "wrong_target" else LAMP
        obs.changed(SimpleNamespace(context=Context() if fault == "wrong_context" else context,
                                    data={"entity_id": eid, "old_state": State(eid, "on"), "new_state": State(eid, "off")}))
    assert not obs.verified
    shadow.finish(obs, verified=obs.verified)
    assert not shadow.pending and not shadow.learned


def test_correction_invalidates_pending_and_late_receipts():
    shadow = reflexes.Reflexes()
    obs = shadow.start("room", "Turn off the desk lamp", LAMP)
    obs.provider(main=True)
    shadow.finish(obs, verified=True)
    assert len(shadow.pending) == 1
    shadow.pause("room")
    shadow.finish(obs, verified=True)
    assert not shadow.pending and not shadow.learned
    assert shadow.summary() == {"learned": 0, "would_match": 0, "agreed": 0}


@pytest.mark.parametrize("text", [
    "Turn on the desk lamp", "Turn off the desk lamp tomorrow", "Turn off the desk lamp in five minutes",
    "Turn off the desk lamp and the other lamp", "Unlock the gate", "Turn off the alarm", "Turn off the gate relay",
])
async def test_unsafe_or_ambiguous_requests_are_not_candidates(hass, text):
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    hass.states.async_set("light.other", "on", {"friendly_name": "Other Lamp"})
    hass.states.async_set("lock.gate", "locked", {"friendly_name": "Gate"})
    hass.states.async_set("switch.gate_relay", "on", {"friendly_name": "Gate Relay"})
    hass.states.async_set("alarm_control_panel.alarm", "armed_away", {"friendly_name": "Alarm"})
    assert reflexes.request_target(hass, text) is None


async def test_enabled_setting_visible_to_admin_and_off_hides_the_summary(hass, hass_ws_client):
    ws = await hass_ws_client(hass)
    entry = await _setup(hass)
    rt = entry.runtime_data
    assert reflexes.allowed_turn(rt, SimpleNamespace(language="en", device_id=None, satellite_id=None))
    await ws.send_json({"id": 1, "type": "sentient/mind/details"})
    assert (await ws.receive_json())["result"]["shadow_reflexes"] == {"learned": 0, "would_match": 0, "agreed": 0}
    shadow = reflexes.of(rt)
    sample = shadow.start("study", "Switch the desk lamp off", LAMP)
    sample.provider(main=True)
    shadow.finish(sample, verified=True)
    assert shadow.pending
    set_guest_mode(hass, entry, True)
    assert not shadow.pending
    shadow.finish(sample, verified=True)
    assert not shadow.pending  # a receipt started before guest mode cannot reintroduce learning
    set_guest_mode(hass, entry, False)
    sample = shadow.start("study", "Switch the desk lamp off", LAMP)
    sample.provider(main=True)
    shadow.finish(sample, verified=True)
    assert shadow.pending
    await ws.send_json({"id": 2, "type": "sentient/settings/save", "group": "voice",
                        "data": {"shadow_reflexes": False}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert not shadow.pending
    await ws.send_json({"id": 3, "type": "sentient/mind/details"})
    assert (await ws.receive_json())["result"]["shadow_reflexes"] is None


async def test_guest_and_ask_first_never_arm_a_reflex(hass, assist):
    *_, rt = assist
    device, satellite = _room(hass, "Study")
    req = SimpleNamespace(text="Shut off the Desk Lamp", language="en", device_id=device, satellite_id=satellite,
                          context=Context())
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    with patch.object(rt.control, "needs_confirmation", Mock(return_value=True)):
        assert await reflexes.async_start(hass, rt, req, fresh=True) is None
    rt.speech.guest_mode = True
    assert await reflexes.async_start(hass, rt, req, fresh=True) is None
    rt.speech.guest_mode = False
    assert (await reflexes.async_start(hass, rt, req, fresh=True)).target == LAMP
