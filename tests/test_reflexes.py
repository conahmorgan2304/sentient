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


def totals(summary):
    return {k: summary[k] for k in ("learned", "would_match", "agreed")}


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
        assert shadow.summary()["pending"] == 1
        assert shadow.summary()["eligibility"]["verified"] == 1
        assert LAMP in [v[0] for v in shadow.pending.values()]
        assert all("desk lamp" not in repr(key).lower() for key in shadow.pending)

        clock.now += reflexes.CORRECTION_WINDOW + 1
        assert totals(shadow.summary()) == {"learned": 1, "would_match": 0, "agreed": 0}
        assert shadow.summary()["pending"] == 0
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn("Turn off the Desk Lamp", [power(LAMP, "turn_off")], device=device, satellite=satellite)
        # The provider still ran and there was only its own one service call.
        assert len(calls) == 2 and rounds.await_count == 1
        assert totals(shadow.summary()) == {"learned": 1, "would_match": 1, "agreed": 1}

        clock.now += 1
        device_other, sat_other = _room(hass, "Lounge")
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn("Turn off the Desk Lamp", [power(LAMP, "turn_off")], device=device_other, satellite=sat_other)
        assert len(calls) == 3 and rounds.await_count == 1
        assert totals(shadow.summary()) == {"learned": 1, "would_match": 1, "agreed": 1}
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
    reason = "unsupported" if fault in ("another_service", "second_provider", "wrong_target", "mixed_tools") else "unverified"
    assert shadow.eligibility[reason] == 1
    shadow.finish(obs, verified=False)
    assert shadow.eligibility[reason] == 1  # a duplicate terminal callback never counts twice


def test_correction_invalidates_pending_and_late_receipts():
    shadow = reflexes.Reflexes()
    obs = shadow.start("room", "Turn off the desk lamp", LAMP)
    obs.provider(main=True)
    shadow.finish(obs, verified=True)
    assert len(shadow.pending) == 1
    shadow.pause("room")
    shadow.finish(obs, verified=True)
    assert not shadow.pending and not shadow.learned
    assert totals(shadow.summary()) == {"learned": 0, "would_match": 0, "agreed": 0}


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
    assert totals((await ws.receive_json())["result"]["shadow_reflexes"]) == {"learned": 0, "would_match": 0, "agreed": 0}
    shadow = reflexes.of(rt)
    sample = shadow.start("study", "Switch the desk lamp off", LAMP)
    sample.provider(main=True)
    shadow.finish(sample, verified=True)
    assert shadow.pending
    set_guest_mode(hass, entry, True)
    assert not shadow.pending
    shadow.finish(sample, verified=True)
    assert not shadow.pending  # a receipt started before guest mode cannot reintroduce learning
    assert not any(shadow.eligibility.values())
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
        assert totals(shadow.summary()) == {"learned": 1, "would_match": 0, "agreed": 0}
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn(words, [power(LAMP, "turn_off")], device=device, satellite=satellite)
        assert len(calls) == 2  # still only observed: the AI did it, with its own one service call
        assert totals(shadow.summary()) == {"learned": 1, "would_match": 1, "agreed": 1}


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
        assert totals(shadow.summary()) == {"learned": 0, "would_match": 1, "agreed": 0}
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
        assert totals(again.summary()) == {"learned": 1, "would_match": 1, "agreed": 1}
        assert again.summary()["eligibility"]["verified"] == 2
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
        assert hass_storage["sentient.entry.reflexes"]["data"] == {"learned": [], "would_match": 0, "agreed": 0, "eligibility": dict.fromkeys(reflexes.OUTCOMES, 0), "details": dict.fromkeys(reflexes.DETAILS, 0)}


async def test_real_assist_eligibility_explains_blocked_and_missing_evidence(hass, assist):
    turn, provider, calls, behaviour, _, rt = assist
    device, satellite = _room(hass, "Study")
    shadow = reflexes.of(rt)
    # The diagnostic is about requests reaching the AI path, not every voice
    # interaction. These turns actually use the configured provider.
    await turn("Hello there", "Hello.", device=device, satellite=satellite)
    provider.assert_awaited_once()
    assert shadow.eligibility["not_candidate"] == 1
    assert shadow.details["not_off_request"] == 1
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    await turn("Kill the Desk Lamp", "I'm sorry, I couldn't do that.", device=device, satellite=satellite)
    provider.assert_awaited_once()
    assert shadow.eligibility["no_action"] == 1
    # Deliberately omit a room-bound satellite.
    await turn("Hello there", "Hello.")
    provider.assert_awaited_once()
    assert shadow.eligibility["no_room"] == 1
    await turn("What is on the desk?", "I don't know.", device=device, satellite=satellite)
    provider.assert_awaited_once()
    assert shadow.eligibility["not_candidate"] == 2
    # An already-off named target cannot supply an on-to-off receipt.
    hass.states.async_set(LAMP, "off", {"friendly_name": NAME})
    await turn("Turn off the Desk Lamp", "It is already off.", device=device, satellite=satellite)
    assert shadow.eligibility["preflight"] == 1
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    behaviour["default"] = "no_report"
    await turn("Turn off the Desk Lamp", [power(LAMP, "turn_off")], device=device, satellite=satellite)
    assert shadow.eligibility["unverified"] == 1
    assert not shadow.pending and not shadow.learned
    assert len(calls) == 1
    assert sum(shadow.eligibility.values()) == 6


async def test_private_guest_and_switch_do_not_record_aggregate(hass, assist):
    turn, provider, _, _, _, rt = assist
    device, satellite = _room(hass, "Study")
    shadow = reflexes.of(rt)
    with patch.object(reflexes, "private_history", return_value=True):
        await turn("Hello there", "Hello.", device=device, satellite=satellite)
    assert not any(shadow.eligibility.values())
    rt.speech.guest_mode = True
    await turn("Hello there", "Hello.", device=device, satellite=satellite)
    assert not any(shadow.eligibility.values())
    rt.speech.guest_mode = False
    rt.options["shadow_reflexes"] = False
    await turn("Hello there", "Hello.", device=device, satellite=satellite)
    assert not any(shadow.eligibility.values())


def test_aggregate_counts_saturate():
    shadow = reflexes.Reflexes()
    shadow.eligibility["verified"] = reflexes.COUNT_LIMIT - 1
    shadow.count("verified")
    shadow.count("verified")
    shadow.count("unrecognised raw value")
    assert shadow.eligibility["verified"] == reflexes.COUNT_LIMIT
    assert set(shadow.eligibility) == set(reflexes.OUTCOMES)


async def test_actual_correction_counts_without_teaching(hass, assist):
    turn, provider, calls, _, _, rt = assist
    device, satellite = _room(hass, "Study")
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    await turn("Turn off the Desk Lamp", [power(LAMP, "turn_off")], device=device, satellite=satellite)
    shadow = reflexes.of(rt)
    assert shadow.summary()["pending"] == 1
    await turn("I meant the hall light", "Which light?", device=device, satellite=satellite)
    assert shadow.eligibility["corrected"] == 1
    assert not shadow.pending and not shadow.learned
    assert len(calls) == 1
    assert all(type(value) is int for value in shadow._data()["eligibility"].values())


async def test_privacy_clear_during_preflight_abstains(hass, assist):
    *_, rt = assist
    device, satellite = _room(hass, "Study")
    req = SimpleNamespace(text="Shut off the Desk Lamp", language="en", device_id=device, satellite_id=satellite,
                          context=Context())
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    shadow = reflexes.of(rt)

    async def revoked(*args):
        shadow.clear()
        return False

    with patch.object(reflexes, "allowed_action", revoked):
        assert await reflexes.async_start(hass, rt, req, fresh=True) is None
    assert not any(shadow.eligibility.values())


@pytest.mark.parametrize("state_read", [False, True])
async def test_native_homeassistant_wrapper_observes_real_assist_turn(hass, assist, state_read):
    """HA itself dispatches a generic turn_off and then one exact light service."""
    from homeassistant.components import conversation
    from homeassistant.components.conversation.chat_log import AssistantContent, current_chat_log
    from homeassistant.helpers import entity_registry, intent, llm
    from custom_components.sentient.conversation import BackedUpAgent

    turn, _, calls, _, expose, rt = assist
    rt.options.update(guarded_control=False, quiet_verified_power=False)
    hass.states.async_remove(LAMP)
    item = entity_registry.async_get(hass).async_get_or_create("light", "test", "reflex-lamp",
                                                               suggested_object_id="desk_lamp")
    assert item.entity_id == LAMP
    expose(LAMP, NAME)
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    device, satellite = _room(hass, "Study")

    async def change(call):
        calls.append(call)
        assert call.data["entity_id"] == [LAMP]
        hass.states.async_set(LAMP, "off", {"friendly_name": NAME}, context=call.context)

    hass.services.async_register("light", "turn_off", change)

    async def provider(agent, request):
        log = current_chat_log.get()
        api = await llm.async_get_api(hass, llm.LLM_API_ASSIST,
                                      request.as_llm_context("google_generative_ai_conversation"))
        handler = next(h for h in intent.async_get(hass) if h.intent_type == "HassTurnOff")
        tool = llm.NamespacedTool("intent", llm.IntentTool("HassTurnOff", handler))
        api.tools = [tool]
        log.llm_api = api
        if state_read:
            reader = next(h for h in intent.async_get(hass) if h.intent_type == "HassGetState")
            read = llm.NamespacedTool("intent", llm.IntentTool("HassGetState", reader))
            api.tools.append(read)
            async for _ in log.async_add_assistant_content(AssistantContent(
                    agent_id=agent, tool_calls=[llm.ToolInput(read.name, {"name": NAME, "domain": ["light"]})])):
                pass
        async for _ in log.async_add_assistant_content(AssistantContent(
                agent_id=agent, tool_calls=[llm.ToolInput(tool.name, {"name": NAME, "domain": ["light"]})])):
            pass
        await hass.async_block_till_done()
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech("Done, the desk lamp's off.")
        return conversation.ConversationResult(response=reply, conversation_id=request.conversation_id)

    with patch.object(BackedUpAgent, "_converse", side_effect=provider):
        speech, listen, _ = await turn("Kill the Desk Lamp please.", device=device, satellite=satellite)
    assert "off" in speech and not listen and len(calls) == 1
    assert hass.states.get(LAMP).state == "off"
    shadow = reflexes.of(rt)
    assert shadow.eligibility["verified"] == 1
    assert shadow.eligibility["unsupported"] == 0
    assert shadow.summary()["pending"] == 1


async def test_first_reflex_matures_and_persists_without_another_turn(hass, hass_storage, freezer):
    shadow = reflexes.Reflexes(hass, "entry")
    with patch.object(reflexes, "_now", lambda: freezer.time_to_freeze.timestamp()):
        await shadow.async_load()
        _verified(shadow, "Kill the desk lamp", LAMP)
        await _flush(hass, freezer)
        assert hass_storage["sentient.entry.reflexes"]["data"]["learned"] == []
        freezer.tick(timedelta(seconds=reflexes.CORRECTION_WINDOW + 1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        await _flush(hass, freezer)
        # No turn, summary or manual promotion was required.
        assert len(hass_storage["sentient.entry.reflexes"]["data"]["learned"]) == 1
        again = reflexes.Reflexes(hass, "entry")
        await again.async_load()
        assert again.summary()["learned"] == 1
        shadow.async_stop()
        again.async_stop()


@pytest.mark.parametrize("fault", ["wrapper_only", "different_context", "different_target", "extra_leaf",
                                  "extra_wrapper", "group_wrapper", "timed_wrapper", "switch_wrapper",
                                  "area_wrapper", "turn_on_wrapper", "wrong_order"])
def test_native_wrapper_never_relaxes_single_exact_off_receipt(fault):
    shadow = reflexes.Reflexes()
    obs = shadow.start("room", "Kill my desk lamp", LAMP)
    obs.provider(main=True)
    obs.tool_result("HassTurnOff")
    ctx = Context()
    wrapper = {"domain": "homeassistant", "service": "turn_off", "service_data": {"entity_id": LAMP}}
    leaf = {"domain": "light", "service": "turn_off", "service_data": {"entity_id": [LAMP]}}
    if fault == "group_wrapper":
        wrapper["service_data"]["entity_id"] = [LAMP, "light.other"]
    elif fault == "switch_wrapper":
        wrapper["service_data"]["entity_id"] = "switch.other"
    elif fault == "area_wrapper":
        wrapper["service_data"]["area_id"] = "room"
    elif fault == "timed_wrapper":
        wrapper["service_data"]["transition"] = 30
    elif fault == "turn_on_wrapper":
        wrapper["service"] = "turn_on"
    if fault == "wrong_order":
        obs.dispatched(SimpleNamespace(context=ctx, data=leaf))
    obs.dispatched(SimpleNamespace(context=ctx, data=wrapper))
    if fault == "extra_wrapper":
        obs.dispatched(SimpleNamespace(context=ctx, data=wrapper))
    if fault == "different_target":
        leaf["service_data"]["entity_id"] = ["light.other"]
    if fault != "wrapper_only":
        obs.dispatched(SimpleNamespace(context=Context() if fault == "different_context" else ctx, data=leaf))
    if fault == "extra_leaf":
        obs.dispatched(SimpleNamespace(context=ctx, data=leaf))
    obs.changed(SimpleNamespace(context=ctx, data={"entity_id": LAMP, "old_state": State(LAMP, "on"),
                                                    "new_state": State(LAMP, "off")}))
    assert not obs.verified


@pytest.mark.parametrize("clear", [True, False])
async def test_maturation_timer_is_cancelled_on_correction_or_privacy_clear(hass, hass_storage, freezer, clear):
    shadow = reflexes.Reflexes(hass, "entry")
    with patch.object(reflexes, "_now", lambda: freezer.time_to_freeze.timestamp()):
        _verified(shadow, "Kill the desk lamp", LAMP)
        assert shadow._cancel_maturation is not None
        if clear:
            shadow.clear()
        else:
            shadow.pause("room")
        assert shadow._cancel_maturation is None
        freezer.tick(timedelta(seconds=reflexes.CORRECTION_WINDOW + 1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        await _flush(hass, freezer)
        assert shadow.summary()["learned"] == 0
        assert not hass_storage["sentient.entry.reflexes"]["data"]["learned"]
        shadow.async_stop()


@pytest.mark.parametrize(('words', 'detail'), [
    ('Do not turn the desk lamp off', 'negated_or_combined'),
    ("Don't kill the light", 'negated_or_combined'),
    ('Kill the light and turn on the TV', 'negated_or_combined'),
    ('Kill the light in five minutes', 'question_or_length'),
    ('Hello there', 'not_off_request'),
    ('What time is it?', 'question_or_length'),
    ('Turn it off', 'negated_or_combined'),
    ('Kill the livingroom light please', None),
    ('Lights out in here', None),
])
def test_eligible_off_wording_is_explicitly_bounded(words, detail):
    assert reflexes.candidate_detail(words) == detail


async def test_explicit_kill_livingroom_light_is_bound_to_exact_target_and_matures(hass, assist):
    turn, rounds, calls, _, _, rt = assist
    device, satellite = _room(hass, 'Livingroom')
    words = 'Kill the livingroom light please'
    hass.states.async_set(LAMP, 'on', {'friendly_name': 'Livingroom light'})
    assert reflexes.request_target(hass, words) == LAMP
    clock = SimpleNamespace(now=1_000_000.0)
    with patch.object(reflexes, '_now', lambda: clock.now):
        await turn(words, [power(LAMP, 'turn_off')], 'The livingroom light is off.', device=device, satellite=satellite)
        assert 1 <= rounds.await_count <= 2 and len(calls) == 1
        shadow = reflexes.of(rt)
        assert shadow.summary()['pending'] == 1 and shadow.eligibility['verified'] == 1
        clock.now += reflexes.CORRECTION_WINDOW + 1
        assert shadow.summary()['learned'] == 1
        hass.states.async_set(LAMP, 'on', {'friendly_name': 'Livingroom light'})
        await turn(words, [power(LAMP, 'turn_off')], 'The livingroom light is off.', device=device, satellite=satellite)
        assert 1 <= rounds.await_count <= 2 and len(calls) == 2
        assert shadow.summary()['agreed'] == 1


async def test_local_known_off_is_counted_but_never_taught(hass, assist):
    turn, rounds, calls, _, _, rt = assist
    device, satellite = _room(hass, 'Study')
    rt.options.update(local_commands=True, voice_undo=False)
    hass.states.async_set(LAMP, 'on', {'friendly_name': NAME})
    await turn('Turn off the Desk Lamp', device=device, satellite=satellite)
    rounds.assert_not_awaited()
    assert len(calls) == 1
    shadow = reflexes.of(rt)
    assert shadow.summary()['details']['local_known_off'] == 1
    assert shadow.summary()['learned'] == shadow.summary()['pending'] == shadow.eligibility['verified'] == 0


async def test_private_target_and_group_are_not_learned(hass, assist):
    turn, rounds, calls, _, _, rt = assist
    from homeassistant.helpers import entity_registry

    device, satellite = _room(hass, 'Study')
    private = area_registry.async_get(hass).async_create('Private study')
    hass.states.async_remove(LAMP)
    item = entity_registry.async_get(hass).async_get_or_create('light', 'test', 'privacy-lamp', suggested_object_id='desk_lamp')
    assert item.entity_id == LAMP
    entity_registry.async_get(hass).async_update_entity(LAMP, area_id=private.id)
    rt.profiles.for_area = lambda area: {'private': True} if area == private.id else None
    req = SimpleNamespace(language='en', device_id=device, satellite_id=satellite, context=Context())
    hass.states.async_set(LAMP, 'on', {'friendly_name': NAME})
    assert not await reflexes.allowed_action(hass, rt, req, LAMP)
    rt.profiles.for_area = lambda _: None
    hass.states.async_set(LAMP, 'on', {'friendly_name': NAME, 'entity_id': ['light.other']})
    assert not await reflexes.allowed_action(hass, rt, req, LAMP)


def test_anonymous_detail_counters_report_first_rejection_only():
    shadow = reflexes.Reflexes()
    obs = shadow.start('room', 'Kill the dog lamp')
    obs.provider(main=True)
    obs.tool_result('some_unknown_tool')
    obs.tool_result('sentient_control')
    obs.provider(main=False)
    shadow.finish(obs, verified=False)
    assert shadow.summary()['eligibility']['unsupported'] == 1
    assert shadow.summary()['details']['unsupported_tool'] == 1
    assert sum(shadow.details.values()) == 1
    assert 'some_unknown_tool' not in repr(shadow._data())


async def test_legacy_learning_store_preserves_data_and_adds_only_aggregate_details(hass, hass_storage):
    clock = SimpleNamespace(now=1_000_000.0)
    record = {'room': 'study', 'key': 'existing-hash', 'target': LAMP, 'at': clock.now - 30}
    hass_storage['sentient.entry.reflexes'] = {'version': 1, 'minor_version': 1, 'key': 'sentient.entry.reflexes',
                                             'data': {'learned': [record], 'would_match': 3, 'agreed': 2,
                                                      'eligibility': {'verified': 4, 'unsupported': 2}}}
    with patch.object(reflexes, '_now', lambda: clock.now):
        shadow = reflexes.Reflexes(hass, 'entry')
        await shadow.async_load()
        assert shadow.learned[('study', 'existing-hash')] == reflexes.Receipt(LAMP, clock.now - 30)
        assert shadow.summary()['eligibility']['verified'] == 4
        assert shadow.summary()['eligibility']['unsupported'] == 2
        assert shadow.summary()['details'] == dict.fromkeys(reflexes.DETAILS, 0)
        assert totals(shadow.summary()) == {'learned': 1, 'would_match': 3, 'agreed': 2}


async def test_unbound_slang_with_incidental_device_word_is_not_learned(hass, assist):
    *_, rt = assist
    device, satellite = _room(hass, 'Study')
    req = SimpleNamespace(text='Kill the person by the light', language='en', device_id=device,
                          satellite_id=satellite, context=Context())
    assert await reflexes.async_start(hass, rt, req, fresh=True) is None
    assert reflexes.of(rt).summary()['details']['not_off_request'] == 1
    req.text = 'Kill the light at my desk'
    assert await reflexes.async_start(hass, rt, req, fresh=True) is not None


async def test_late_correction_cannot_erase_new_epoch_reflex_through_assist(hass, assist):
    """An outstanding old turn must not consume a newer correction window."""
    from homeassistant.components import conversation
    from homeassistant.helpers import intent
    from custom_components.sentient.conversation import BackedUpAgent
    from custom_components.sentient.conversation_quality import TURN

    turn, _, calls, _, _, rt = assist
    device, satellite = _room(hass, "Study")
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    shadow = reflexes.of(rt)

    async def after_scope_change(request):
        observation = TURN.get()["reflex"]
        observation.provider(main=True)
        # A privacy/setting clear while the older turn awaited its provider.
        shadow.clear()
        newer = shadow.start(observation.key[0], "Kill my new desk lamp", LAMP)
        newer.provider(main=True)
        shadow.finish(newer, verified=True)
        assert shadow.pending
        TURN.get()["corrected"] = True
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech("The request is no longer current.")
        return conversation.ConversationResult(response=reply, conversation_id=request.conversation_id)

    with patch.object(BackedUpAgent, "_recoverable_turn", side_effect=after_scope_change):
        await turn("Kill the Desk Lamp", device=device, satellite=satellite)

    assert not calls
    assert shadow.summary()["pending"] == 1
    assert shadow.summary()["eligibility"]["verified"] == 1
    assert shadow.summary()["eligibility"]["corrected"] == 0


@pytest.mark.parametrize(("words", "location", "should_learn"), [
    ("Kill the fan at my desk", "Study", False),
    ("Kill the light in the Study", "Lounge", False),
    ("Kill the light in the Study", "Study", True),
    ("Switch the light in the Study off", "Study", True),
])
async def test_unbound_reflex_checks_explicit_device_kind_and_room(hass, assist, words, location, should_learn):
    """A real service receipt proves a change, not that it was the requested one."""
    from homeassistant.helpers import entity_registry

    turn, rounds, calls, _, _, rt = assist
    device, satellite = _room(hass, "Study")
    lounge, _ = _room(hass, "Lounge")
    registry = device_registry.async_get(hass)
    entity_device = device if location == "Study" else lounge
    area_id = registry.async_get(entity_device).area_id
    hass.states.async_remove(LAMP)
    entities = entity_registry.async_get(hass)
    item = entities.async_get_or_create("light", "test", "reflex-scope-lamp", suggested_object_id="desk_lamp")
    assert item.entity_id == LAMP
    entities.async_update_entity(LAMP, area_id=area_id)
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    assert reflexes.request_target(hass, words) is None
    await turn(words, [power(LAMP, "turn_off")], "The desk lamp is off.", device=device, satellite=satellite)
    assert len(calls) == 1 and hass.states.get(LAMP).state == "off"
    shadow = reflexes.of(rt)
    assert shadow.summary()["pending"] == int(should_learn)
    assert shadow.eligibility["verified"] == int(should_learn)
    assert shadow.eligibility["unsupported"] == int(not should_learn)
    assert shadow.details["wrong_target"] == int(not should_learn)


@pytest.mark.parametrize("change", ["unchanged", "pending_replaced", "learned_replaced", "learned_moved"])
async def test_real_reflex_agreement_requires_the_same_registered_device(hass, assist, change):
    """A successful new command is not evidence that a learned physical target stayed the same."""
    from homeassistant.helpers import entity_registry

    turn, _, calls, _, expose, rt = assist
    device, satellite = _room(hass, "Study")
    lounge, _ = _room(hass, "Lounge")
    room_id = device_registry.async_get(hass).async_get(device).area_id
    other_id = device_registry.async_get(hass).async_get(lounge).area_id
    entities = entity_registry.async_get(hass)
    hass.states.async_remove(LAMP)
    original = entities.async_get_or_create("light", "test", "original-lamp", suggested_object_id="desk_lamp")
    assert original.entity_id == LAMP
    entities.async_update_entity(LAMP, area_id=room_id)
    expose(LAMP, NAME)
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
    words = "Kill the Desk Lamp please"
    shadow = reflexes.of(rt)
    clock = SimpleNamespace(now=1_000_000.0)
    with patch.object(reflexes, "_now", lambda: clock.now):
        await turn(words, [power(LAMP, "turn_off")], "The desk lamp is off.", device=device, satellite=satellite)
        assert shadow.summary()["pending"] == 1
        if change != "pending_replaced":
            clock.now += reflexes.CORRECTION_WINDOW + 1
            assert shadow.summary()["learned"] == 1
        if change.endswith("replaced"):
            entities.async_remove(LAMP)
            hass.states.async_remove(LAMP)
            replaced = entities.async_get_or_create("light", "test", "new-lamp", suggested_object_id="desk_lamp")
            if replaced.entity_id != LAMP:
                replaced = entities.async_update_entity(replaced.entity_id, new_entity_id=LAMP)
            assert replaced.entity_id == LAMP and replaced.id != original.id
            entities.async_update_entity(LAMP, area_id=room_id)
            expose(LAMP, NAME)
        elif change == "learned_moved":
            entities.async_update_entity(LAMP, area_id=other_id)
        if change == "pending_replaced":
            clock.now += reflexes.CORRECTION_WINDOW + 1
        hass.states.async_set(LAMP, "on", {"friendly_name": NAME})
        await turn(words, [power(LAMP, "turn_off")], "The desk lamp is off.", device=device, satellite=satellite)
        assert len(calls) == 2 and hass.states.get(LAMP).state == "off"
        if change == "unchanged":
            assert totals(shadow.summary()) == {"learned": 1, "would_match": 1, "agreed": 1}
        else:
            assert totals(shadow.summary()) == {"learned": 0, "would_match": 0, "agreed": 0}
            assert shadow.summary()["pending"] == 1  # new evidence, not inherited permission


async def test_real_reflex_does_not_learn_when_registry_identity_changes_during_dispatch(hass, assist):
    from homeassistant.helpers import entity_registry

    turn, _, calls, _, expose, rt = assist
    device, satellite = _room(hass, "Study")
    entities = entity_registry.async_get(hass)
    hass.states.async_remove(LAMP)
    entry = entities.async_get_or_create("light", "test", "original-lamp", suggested_object_id="desk_lamp")
    assert entry.entity_id == LAMP
    expose(LAMP, NAME)
    hass.states.async_set(LAMP, "on", {"friendly_name": NAME})

    async def change(call):
        calls.append(call)
        hass.states.async_set(LAMP, "off", {"friendly_name": NAME}, context=call.context)
        # Integration rebinds the registry ID while this service is in flight.
        entities.async_update_entity(LAMP, new_unique_id="replacement-lamp")

    hass.services.async_register("light", "turn_off", change)
    await turn("Kill the Desk Lamp please", [power(LAMP, "turn_off")], "The desk lamp is off.",
               device=device, satellite=satellite)
    assert len(calls) == 1 and hass.states.get(LAMP).state == "off"
    shadow = reflexes.of(rt)
    assert shadow.summary()["pending"] == shadow.summary()["learned"] == 0
    assert shadow.eligibility["verified"] == 0 and shadow.details["wrong_target"] == 1


@pytest.mark.parametrize("legacy", [False, True])
async def test_registered_reflex_source_is_durable_and_legacy_evidence_is_not_promoted(hass, hass_storage, freezer, legacy):
    from homeassistant.helpers import entity_registry

    entities = entity_registry.async_get(hass)
    entity = entities.async_get_or_create("light", "test", "private-device-identifier", suggested_object_id="desk_lamp")
    assert entity.entity_id == LAMP
    shadow = reflexes.Reflexes(hass, "entry")
    with patch.object(reflexes, "_now", lambda: freezer.time_to_freeze.timestamp()):
        await shadow.async_load()
        _verified(shadow, "Kill the desk lamp", LAMP)
        freezer.tick(timedelta(seconds=reflexes.CORRECTION_WINDOW + 1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        await _flush(hass, freezer)
        stored = hass_storage["sentient.entry.reflexes"]["data"]
        assert len(stored["learned"][0]["source"]) == 64
        assert "private-device-identifier" not in repr(stored)
        if legacy:
            del stored["learned"][0]["source"]
        again = reflexes.Reflexes(hass, "entry")
        await again.async_load()
        assert again.summary()["learned"] == int(not legacy)
        assert again.summary()["eligibility"]["verified"] == 1  # operational history is retained
        entities.async_update_entity(LAMP, new_unique_id="different-device")
        assert again.summary()["learned"] == 0
        shadow.async_stop()
        again.async_stop()
