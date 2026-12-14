"""Exercise room rules through the guarded Assist agent and real announcement dispatch."""
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient import announcement_routing as routing
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.sessions import GUARDED_API
from tests.test_safety_and_delivery import _setup
from tests.test_voice_sessions_control import request

KITCHEN = "assist_satellite.kitchen"
HALL = "assist_satellite.landing"
GATE = "binary_sensor.gate"
EXCLUDE = "Don't announce the gate in the hallway"
PREVIEW = "Preview the gate without the hallway"


@pytest.fixture
async def house(hass):
    assert await async_setup_component(hass, "homeassistant", {})
    provider = MockConfigEntry(domain="openai_conversation", options={"llm_hass_api": [GUARDED_API]})
    provider.add_to_hass(hass)
    entities = er.async_get(hass)
    main = entities.async_get_or_create("conversation", provider.domain, "model", config_entry=provider)
    areas = ar.async_get(hass)
    hall = areas.async_create("Landing", aliases={"Hallway"})
    kitchen = areas.async_create("Kitchen")
    device_source = MockConfigEntry(domain="esphome")
    device_source.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=device_source.entry_id, identifiers={("esphome", "landing")})
    devices.async_update_device(device.id, area_id=hall.id)
    entities.async_get_or_create("assist_satellite", "esphome", "landing",
                                 suggested_object_id="landing", device_id=device.id)
    target = entities.async_get_or_create("assist_satellite", "esphome", "kitchen", suggested_object_id="kitchen")
    entities.async_update_entity(target.entity_id, area_id=kitchen.id)
    entry = await _setup(hass, {"guarded_control": True, "voice_agent": main.entity_id,
                               "default_speaker": HALL, "critical_extra": ["binary_sensor.panic"]})
    runtime = entry.runtime_data
    assert routing.speaker_area(hass, HALL) == hall.id
    assert routing.speaker_area(hass, KITCHEN) == kitchen.id
    hass.states.async_set(GATE, "off", {"device_class": "opening"})
    item = runtime.announcements.items.upsert(
        {"name": "Gate", "entity": GATE, "messages": "The gate opened.",
         "through_quiet": False, "room_exclusions_enabled": True})
    voice = BackedUpAgent(entry)
    voice.hass, voice.entity_id = hass, "conversation.sentient"
    assert voice._guarded_configuration()
    return entry, voice, item, hall


def assist(text, *, satellite=KITCHEN, **kwargs):
    return replace(request(text, **kwargs), satellite_id=satellite)


def speech(result):
    return result.response.speech["plain"]["speech"]


async def fire_gate(hass):
    hass.states.async_set(GATE, "off", {"device_class": "opening"})
    hass.states.async_set(GATE, "on", {"device_class": "opening"})
    await hass.async_block_till_done()


@pytest.mark.parametrize("explicit", [True, False])
async def test_rule_confirm_dispatch_repeat_restart_and_undo(hass, house, freezer, explicit):
    entry, voice, item, hall = house
    rt = entry.runtime_data
    items = rt.announcements.items
    say = async_mock_service(hass, "assist_satellite", "announce")
    if explicit:
        items.update(item["id"], speakers=[HALL, KITCHEN])
    with patch.object(voice, "_converse", AsyncMock(side_effect=AssertionError("provider was called"))):
        no_history = await voice.async_process(assist(PREVIEW))
        assert "no retained speaker selections" in speech(no_history) and not say
        await fire_gate(hass)
        assert HALL in {eid for call in say for eid in call.data["entity_id"]}
        assert "1 of 1" in speech(await voice.async_process(assist(PREVIEW)))
        previous_count = len(say)
        proposal = await voice.async_process(assist(EXCLUDE))
        assert proposal.continue_conversation and "Landing" in speech(proposal)
        assert "1 of 1 recorded speaker selections" in speech(proposal)
        assert items.items[item["id"]]["room_exclusions"] == [] and len(say) == previous_count
        assert "leave Landing out" in speech(await voice.async_process(assist("Yes")))
        assert items.items[item["id"]]["room_exclusions"] == [hall.id]
        assert "no prepared action" in speech(await voice.async_process(assist("Yes"))).lower()
        assert "confirmed room rule" in speech(await voice.async_process(assist("Why wasn't the gate announced in the hallway?")))
        assert "already" in speech(await voice.async_process(assist(EXCLUDE)))

        # Reload persisted items to exercise the same startup path as a restart.
        await items.async_load()
        assert items.items[item["id"]]["room_exclusions"] == [hall.id]
        say.clear()
        freezer.tick(timedelta(minutes=5))
        await fire_gate(hass)
        assert [call.data["entity_id"] for call in say] == [[KITCHEN]]
        assert rt.timeline.items[0]["detail"] == "Room exclusion applied"
        assert (await voice.async_process(assist("Restore the gate announcement in the hallway"))).continue_conversation
        assert "can use Landing again" in speech(await voice.async_process(assist("Yes")))
        assert items.items[item["id"]]["room_exclusions"] == []
        say.clear()
        freezer.tick(timedelta(minutes=5))
        await fire_gate(hass)
        assert HALL in {eid for call in say for eid in call.data["entity_id"]}


@pytest.mark.parametrize("mode", ["explicit", "fallback", "unknown", "group"])
async def test_never_readds_a_room_for_held_or_uncertain_targets(hass, house, mode):
    entry, _, item, hall = house
    rt = entry.runtime_data
    say = async_mock_service(hass, "assist_satellite", "announce")
    alternate = "assist_satellite.other"
    hass.states.async_set(alternate, "idle")
    group = "media_player.all"
    hass.states.async_set(group, "idle", {"group_members": [HALL, KITCHEN]})
    targets = {"explicit": [HALL], "fallback": [], "unknown": [alternate], "group": [group]}[mode]
    if mode == "fallback":
        rt.speech.options = {**rt.speech.options, "speakers": [HALL], "fallback_speakers": [HALL]}
    rt.announcements.items.update(item["id"], room_exclusions=[hall.id], speakers=targets)
    result = await rt.announcements.async_announce(item)
    assert result["reason"] == "room_excluded" and not say
    assert not result["speakers"]
    route = next(row["announcement_route"] for row in rt.timeline.items if "announcement_route" in row)
    assert route["areas"] == ([None] if mode in ("unknown", "group") else [hall.id])


@pytest.mark.parametrize("reason", ["expired", "item changed", "wrong satellite", "wrong user", "ambiguous name",
                                     "ambiguous area", "private", "guest", "no identity", "replaced", "negated"])
async def test_rules_reject_ambiguous_stale_or_untrusted_confirmations(hass, house, freezer, hass_read_only_user, reason):
    entry, voice, item, hall = house
    rt = entry.runtime_data
    items = rt.announcements.items
    if reason == "ambiguous name":
        items.upsert({**item, "id": "", "name": "Gate"})
    if reason == "ambiguous area":
        ar.async_get(hass).async_update(hall.id, aliases={"Kitchen"})
    if reason == "private":
        device = er.async_get(hass).async_get(HALL).device_id
        rt.lists["rooms"].upsert({"name": "Hall", "areas": [hall.id], "private": True})
        prompt = await voice.async_process(assist(EXCLUDE, satellite=HALL, device=device))
    else:
        if reason == "guest":
            rt.speech.guest_mode = True
        text = EXCLUDE if reason != "ambiguous area" else "Don't announce the gate in the kitchen"
        prompt = await voice.async_process(assist(text, satellite=None if reason == "no identity" else KITCHEN))
    blocked_at_proposal = reason in {"ambiguous name", "ambiguous area", "guest", "private", "no identity"}
    assert prompt.continue_conversation != blocked_at_proposal
    if reason == "expired":
        freezer.tick(timedelta(seconds=61))
    if reason == "item changed":
        items.update(item["id"], messages="Different announcement.")
    if reason == "replaced":
        assert (await voice.async_process(assist("Don't announce the gate in the kitchen"))).continue_conversation
    confirmation = "No" if reason == "negated" else "Yes"
    await voice.async_process(assist(confirmation, satellite=HALL if reason == "wrong satellite" else KITCHEN,
                                     user=hass_read_only_user.id if reason == "wrong user" else None))
    expected = [ar.async_get(hass).async_get_area_by_name("Kitchen").id] if reason == "replaced" else []
    assert items.items[item["id"]]["room_exclusions"] == expected


async def test_safety_routes_bypass_rules_and_unknown_events_are_ineligible(hass, house):
    entry, voice, item, hall = house
    rt = entry.runtime_data
    items = rt.announcements.items
    said = async_mock_service(hass, "assist_satellite", "announce")
    sent = async_mock_service(hass, "notify", "send_message")
    items.update(item["id"], room_exclusions=[hall.id])
    for config in ({"through_quiet": True}, {"event_type": "custom_alert"}, {"entity": "binary_sensor.panic"}):
        protected = {**item, **config}
        assert not routing.eligible(hass, protected, rt.options)
    hass.states.async_set("binary_sensor.panic", "off", {"device_class": "opening"})
    hass.states.async_set("binary_sensor.smoke", "off", {"device_class": "smoke"})
    hass.states.async_set("alarm_control_panel.home", "armed_away", {"friendly_name": "House alarm"})
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.smoke", "on", {"device_class": "smoke"})
    hass.states.async_set("alarm_control_panel.home", "triggered", {"friendly_name": "House alarm"})
    await hass.async_block_till_done()
    assert {eid for call in said for eid in call.data["entity_id"]} == {KITCHEN, HALL}
    assert any("Smoke detected" in call.data["message"] for call in said)
    assert any("alarm has gone off" in call.data["message"] for call in said)
    assert len(sent) == 2
    items.update(item["id"], through_quiet=True)
    result = await voice.async_process(assist(EXCLUDE))
    assert not result.continue_conversation and "non-urgent" in speech(result)


async def test_admin_replay_is_read_only_bounded_and_shows_uncertainty(hass, house, hass_ws_client,
                                                                 hass_read_only_access_token):
    entry, _, item, hall = house
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    await fire_gate(hass)
    rt.timeline.add("noticed", "Gate", announcement_route={"id": item["id"], "areas": [None]})
    rt.timeline.items.append({"time": (dt_util.utcnow() - timedelta(days=15)).isoformat(),
                              "kind": "noticed", "text": "Expired",
                              "announcement_route": {"id": item["id"], "areas": [hall.id]}})
    snapshot = list(rt.timeline.items)
    call_count = len(said)
    ws = await hass_ws_client(hass)
    cmd = {"id": 1, "type": "sentient/announcement_room_preview", "announcement": "Gate", "area": "Hallway"}
    await ws.send_json(cmd)
    output = await ws.receive_json()
    assert output["result"] == {"days": 14, "recorded": 2, "affected": 1, "uncertain": 1, "playback_verified": False}
    denied = await hass_ws_client(hass, hass_read_only_access_token)
    await denied.send_json(cmd)
    assert (await denied.receive_json())["error"]["code"] == "unauthorized"
    assert len(said) == call_count and list(rt.timeline.items) == snapshot


async def test_room_move_after_selection_is_checked_before_service(hass, house):
    entry, _, item, hall = house
    speech_router = entry.runtime_data.speech
    say = async_mock_service(hass, "assist_satellite", "announce")
    entry.runtime_data.announcements.items.update(item["id"], speakers=[KITCHEN], room_exclusions=[hall.id])

    async def moved(_speaker):
        er.async_get(hass).async_update_entity(KITCHEN, area_id=hall.id)

    with patch.object(speech_router, "_wait_idle", side_effect=moved):
        result = await entry.runtime_data.announcements.async_announce(item)
    assert result["reason"] == "room_excluded" and not say


async def test_registered_assist_agent_dispatches_same_confirmed_rule(hass, house):
    from homeassistant.components.conversation import async_converse
    from homeassistant.core import Context

    entry, _, item, hall = house
    voice_id = er.async_get(hass).async_get_entity_id("conversation", "sentient", f"{entry.entry_id}_voice")
    assert voice_id
    first = await async_converse(hass, EXCLUDE, None, Context(), agent_id=voice_id, satellite_id=KITCHEN)
    assert first.continue_conversation
    confirmed = await async_converse(hass, "Yes", first.conversation_id, Context(),
                                     agent_id=voice_id, satellite_id=KITCHEN)
    assert "leave Landing out" in speech(confirmed)
    assert entry.runtime_data.announcements.items.items[item["id"]]["room_exclusions"] == [hall.id]


async def test_follow_you_cannot_reintroduce_an_excluded_room(hass, house):
    entry, _, item, hall = house
    rt = entry.runtime_data
    say = async_mock_service(hass, "assist_satellite", "announce")
    rt.followyou.keep("The gate opened.", source="announce:Gate", announcement_id=item["id"])
    rt.announcements.items.update(item["id"], room_exclusions=[hall.id])
    assert not await rt.followyou.async_pass_on(HALL)
    assert not say and rt.followyou.listing()
    rt.announcements.items.update(item["id"], name="Garden gate")
    assert not await rt.followyou.async_pass_on(HALL)  # identity survives a rename
    assert await rt.followyou.async_pass_on(KITCHEN)
    assert [call.data["entity_id"] for call in say] == [[KITCHEN]]
    assert not rt.followyou.listing()


async def test_deferred_urgent_announcement_keeps_its_original_classification(hass, house):
    entry, _, item, hall = house
    rt = entry.runtime_data
    say = async_mock_service(hass, "assist_satellite", "announce")
    rt.followyou.unheard("Urgent gate announcement.", "urgent", "announce:Gate", None, announcement_id=item["id"])
    rt.announcements.items.update(item["id"], room_exclusions=[hall.id])
    assert await rt.followyou.async_pass_on(HALL)
    assert [call.data["entity_id"] for call in say] == [[HALL]]


async def test_timed_preview_uses_retained_routes_and_never_arms_confirmation(
    hass, house, freezer, hass_ws_client,
):
    from datetime import datetime

    entry, voice, item, hall = house
    rt = entry.runtime_data
    ws = await hass_ws_client(hass)
    absolute = dt_util.as_utc(datetime(2026, 12, 14, 12, tzinfo=dt_util.DEFAULT_TIME_ZONE))
    freezer.move_to(absolute)
    said = async_mock_service(hass, "assist_satellite", "announce")
    for age, identifier, areas in (
        (timedelta(days=8), item["id"], [hall.id]),
        (timedelta(hours=16), item["id"], [hall.id]),  # 20:00 excluded
        (timedelta(hours=15), item["id"], [hall.id]),  # 21:00 included
        (timedelta(hours=6), item["id"], [None]),
        (timedelta(hours=6), "different", [hall.id]),
        (timedelta(hours=5), item["id"], [hall.id]),  # 07:00 excluded
    ):
        rt.timeline.items.appendleft({"time": (absolute - age).isoformat(),
                                     "kind": "noticed", "text": "Gate",
                                     "announcement_route": {"id": identifier, "areas": areas}})
    snapshot = list(rt.timeline.items)
    result = await voice.async_process(assist("Preview the gate without the hallway from 21:00 to 07:00"))
    assert not result.continue_conversation
    assert "1 of 2" in speech(result)
    assert "Nothing was changed." in speech(result)
    cmd = {"id": 1, "type": "sentient/announcement_room_preview", "announcement": "Gate",
           "area": "Hallway", "start": "21:00", "end": "07:00"}
    await ws.send_json(cmd)
    preview = (await ws.receive_json())["result"]
    assert preview["occurrences"] == [dt_util.as_local(absolute - timedelta(hours=15)).isoformat()]
    assert (preview["recorded"], preview["uncertain"], preview["covers_window_start"]) == (2, 1, True)
    assert not preview["playback_verified"] and not said and list(rt.timeline.items) == snapshot
    assert not rt.announcements.items.items[item["id"]].get("room_exclusions")
    await ws.send_json({**cmd, "id": 2, "start": "25:00"})
    assert (await ws.receive_json())["error"]["code"] == "invalid"
    rt.announcements.items.update(item["id"], through_quiet=True)
    await ws.send_json({**cmd, "id": 3})
    assert (await ws.receive_json())["error"]["code"] == "invalid"
