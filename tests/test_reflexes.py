"""Reflexes observe a real Assist route without changing how HA carries it out."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import Context, State
from homeassistant.helpers import area_registry, device_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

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
    with patch.object(reflexes, "_now", lambda: clock.now):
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


# 21 Dec (1.80.6): live, nothing was ever learned. A turn was watched only when Sentient's own parser could name the
# device, and those requests are done without the AI when "Simple commands without the AI" is on (the default).

async def test_wording_the_parser_cannot_read_is_learned_from_what_the_ai_did(hass, assist):
    turn, rounds, calls, _, _, rt = assist
    device, satellite = _room(hass, "Study")
    clock = SimpleNamespace(now=1_000_000.0)
    words = "Kill the light at my desk"
    assert reflexes.request_target(hass, words) is None and reflexes.candidate(words)
    with patch.object(reflexes, "_now", lambda: clock.now):
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn(words, [power(LAMP, "turn_off")], device=device, satellite=satellite)
        assert len(calls) == 1
        shadow = reflexes.of(rt)
        assert [v[0] for v in shadow.pending.values()] == [LAMP]
        clock.now += reflexes.CORRECTION_WINDOW + 1
        assert shadow.summary() == {"learned": 1, "would_match": 0, "agreed": 0}
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn(words, [power(LAMP, "turn_off")], device=device, satellite=satellite)
        assert len(calls) == 2  # still only observed: the AI did it, with its own one service call
        assert shadow.summary() == {"learned": 1, "would_match": 1, "agreed": 1}


@pytest.mark.parametrize(("text", "watched"), [
    ("Kill the light at my desk", True),
    ("Lights out in here", True),
    ("Is the desk lamp on?", False),
    ("Could you switch the lamp off?", True),
    ("Can you tell me if the lamp is on?", False),
    ("What time is it", False),
    ("Turn off the desk lamp at 9pm", False),
    ("Please could you be a love and turn off every single light that is on downstairs right now", False),
    ("", False),
])
def test_which_requests_are_watched(text, watched):
    assert reflexes.candidate(text) is watched


def test_read_only_lookups_before_the_switch_still_count():
    shadow = reflexes.Reflexes()
    obs = shadow.start("room", "Kill the light at my desk")
    obs.provider(main=True)
    obs.tool_result("GetLiveContext")
    obs.tool_result("sentient_devices")
    obs.tool_result("sentient_control")
    context = Context()
    obs.dispatched(SimpleNamespace(context=context, data={"domain": "light", "service": "turn_off",
                                                           "service_data": {"entity_id": [LAMP]}}))
    obs.changed(SimpleNamespace(context=context, data={"entity_id": LAMP, "old_state": State(LAMP, "on"),
                                                       "new_state": State(LAMP, "off")}))
    assert obs.verified and obs.target == LAMP


@pytest.mark.parametrize(("domain", "service"), [("lock", "unlock"), ("switch", "turn_off"), ("light", "turn_on"),
                                                 ("cover", "open_cover"), ("climate", "turn_off")])
def test_only_switching_off_a_light_or_fan_can_be_learned(domain, service):
    obs = reflexes.Reflexes().start("room", "Do the thing")
    obs.provider(main=True)
    eid = f"{domain}.thing"
    context = Context()
    obs.dispatched(SimpleNamespace(context=context, data={"domain": domain, "service": service,
                                                           "service_data": {"entity_id": eid}}))
    obs.changed(SimpleNamespace(context=context, data={"entity_id": eid, "old_state": State(eid, "on"),
                                                       "new_state": State(eid, "off")}))
    assert not obs.verified


async def _flush(hass, freezer):
    freezer.tick(timedelta(seconds=reflexes.SAVE_DELAY + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _verified(shadow, text, target):
    obs = shadow.start("room", text)
    obs.provider(main=True)
    context = Context()
    obs.dispatched(SimpleNamespace(context=context, data={"domain": "light", "service": "turn_off",
                                                           "service_data": {"entity_id": target}}))
    obs.changed(SimpleNamespace(context=context, data={"entity_id": target, "old_state": State(target, "on"),
                                                       "new_state": State(target, "off")}))
    shadow.finish(obs, verified=obs.verified)
    return obs


def test_a_reflex_that_would_have_picked_the_wrong_light_is_dropped():
    clock = SimpleNamespace(now=1_000_000.0)
    with patch.object(reflexes, "_now", lambda: clock.now):
        shadow = reflexes.Reflexes()
        _verified(shadow, "Lights out", LAMP)
        clock.now += reflexes.CORRECTION_WINDOW + 1
        assert shadow.summary()["learned"] == 1
        _verified(shadow, "Lights out", "light.other")
        assert shadow.summary() == {"learned": 0, "would_match": 1, "agreed": 0}
        assert [v[0] for v in shadow.pending.values()] == ["light.other"]


async def test_learned_reflexes_survive_a_restart_and_clearing_forgets_them(hass, hass_storage, freezer):
    clock = SimpleNamespace(now=1_000_000.0)
    with patch.object(reflexes, "_now", lambda: clock.now):
        shadow = reflexes.Reflexes(hass, "entry")
        await shadow.async_load()
        _verified(shadow, "Lights out", LAMP)
        clock.now += reflexes.CORRECTION_WINDOW + 1
        _verified(shadow, "Lights out", LAMP)  # moves it on, and agrees
        shadow.async_stop()
        await _flush(hass, freezer)
        stored = hass_storage["sentient.entry.reflexes"]["data"]
        assert stored["learned"][0]["target"] == LAMP and "lights" not in repr(stored).lower()

        again = reflexes.Reflexes(hass, "entry")
        await again.async_load()
        assert again.summary() == {"learned": 1, "would_match": 1, "agreed": 1}
        clock.now += reflexes.EXPIRY
        later = reflexes.Reflexes(hass, "entry")
        await later.async_load()
        assert later.summary()["learned"] == 0  # a week without being used again: forgotten

        _verified(again, "Lights out", LAMP)
        again.clear()  # as "Forget the last 48 hours" does: the scrub is written before it reports done
        from custom_components.sentient import privacy

        rt = SimpleNamespace(timeline=None, conversations=None, visitors=None, watches=None, memory=None, ai=None,
                             reflexes=again, speech=SimpleNamespace(_remark_store=None, _delivery_store=None),
                             sessions=SimpleNamespace(memory=SimpleNamespace(store=None)))
        await privacy.async_flush_forgotten(rt)
        assert hass_storage["sentient.entry.reflexes"]["data"] == {"learned": [], "would_match": 0, "agreed": 0}
