"""Exercise the local action and sensor reading through the real Assist intent stage."""
import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS, ToolResultContent
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry, device_registry, entity_registry, label_registry, llm
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import CONF_LOCAL_COMPOSITION
from tests.test_guarded_command_reply import assist, power

LIGHT = "light.reading_lamp"
DOOR = "binary_sensor.back_door"
SATELLITE = "assist_satellite.kitchen"
REQUEST = "Turn off the Reading Lamp and tell me if the Back Door is open"
LIGHT_ATTRS = {"friendly_name": "Reading Lamp"}
DOOR_ATTRS = {"friendly_name": "Back Door", "device_class": "door"}


@pytest.fixture
def home(hass, assist):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options[CONF_LOCAL_COMPOSITION] = True
    registry = entity_registry.async_get(hass)
    devices = device_registry.async_get(hass)
    for entity_id, name, state, attributes, platform, mac in (
        (LIGHT, "reading_lamp", "on", LIGHT_ATTRS, "hue", "00:00:00:00:01:01"),
        (DOOR, "back_door", "on", DOOR_ATTRS, "esphome", "00:00:00:00:01:02"),
    ):
        entry = MockConfigEntry(domain=platform)
        entry.add_to_hass(hass)
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id, connections={(device_registry.CONNECTION_NETWORK_MAC, mac)}
        )
        assert registry.async_get_or_create(
            entity_id.split(".")[0], platform, name, config_entry=entry, device_id=device.id,
            suggested_object_id=name
        ).entity_id == entity_id
        hass.states.async_set(entity_id, state, attributes)
        async_expose_entity(hass, "conversation", entity_id, True)
    hass.states.async_set(SATELLITE, "idle")

    async def ask(text=REQUEST, *replies, **kwargs):
        kwargs.setdefault("satellite", SATELLITE)
        return await turn(text, *replies, **kwargs)

    return ask, rounds, calls, behaviour, rt


def _ask_first(hass, rt):
    rt.options["ask_first_by_label"] = True
    label = label_registry.async_get(hass).async_create("Sentient: ask first")
    entity_registry.async_get(hass).async_update_entity(LIGHT, labels={label.label_id})


async def test_composition_compares_same_assist_request_with_option_off(hass, home):
    ask, rounds, calls, _, rt = home
    rt.options[CONF_LOCAL_COMPOSITION] = False
    read_door = llm.ToolInput("sentient_devices", {"query": DOOR, "mode": "status"})
    speech, listen, cid = await ask(
        REQUEST, [power(LIGHT, "turn_off"), read_door], "The Reading Lamp is off. The Back Door is open."
    )
    assert speech == "Reading Lamp: reported the requested state." and not listen
    read, = (item for item in hass.data[DATA_CHAT_LOGS][cid].content
             if isinstance(item, ToolResultContent) and item.tool_name == "sentient_devices")
    assert [(row["entity_id"], row["state"]) for row in read.tool_result["devices"]] == [(DOOR, "on")]
    assert rounds.await_count == 2
    assert len(calls) == 1 and calls[0].data["entity_id"] == LIGHT

    hass.states.async_set(LIGHT, "on", LIGHT_ATTRS)
    rt.options[CONF_LOCAL_COMPOSITION] = True
    speech, listen, cid = await ask()
    rounds.assert_not_awaited()
    assert not listen
    assert speech.startswith("Home Assistant reported Reading Lamp off. Home Assistant reported Back Door open ")
    assert len(calls) == 2 and calls[1].data["entity_id"] == LIGHT and calls[1].service == "turn_off"
    session, = [session for key, session in rt.sessions.items.items() if key[0] == cid]
    assert session.last_action["actions"] == [{"entity_id": LIGHT, "status": "verified"}]
    assert len(session.undo) == 1


async def test_receipt_precedes_fresh_local_read_and_proof(hass, home):
    ask, rounds, calls, _, _ = home

    async def off(call):
        calls.append(call)
        hass.states.async_set(DOOR, "off", DOOR_ATTRS)
        hass.states.async_set(LIGHT, "off", LIGHT_ATTRS, context=call.context)

    hass.services.async_register("light", "turn_off", off)
    speech, _, cid = await ask()
    assert "Back Door closed just now" in speech
    rounds.assert_not_awaited()
    hass.states.async_set(DOOR, "on", DOOR_ATTRS)
    speech, _, _ = await ask("How do you know?", cid=cid)
    assert "read the contact sensor in Home Assistant during that request" in speech
    assert "open" not in speech and "closed" not in speech
    rounds.assert_not_awaited()
    assert len(calls) == 1


@pytest.mark.parametrize(("sense", "expected"), [
    ("unavailable", "Back Door is unavailable in Home Assistant."),
    ("unknown", "Home Assistant reported an unknown state for Back Door."),
    ("stale", "I don't have a recent report for Back Door, so I can't tell whether it's open now."),
    ("restored", "I don't have a recent report for Back Door, so I can't tell whether it's open now."),
    ("assumed_state", "I don't have a recent report for Back Door, so I can't tell whether it's open now."),
])
async def test_contact_without_fresh_evidence(hass, home, freezer, sense, expected):
    ask, rounds, calls, _, _ = home
    if sense == "stale":
        hass.states.async_set(DOOR, "off", DOOR_ATTRS)
        freezer.tick(timedelta(minutes=6))
    elif sense in {"assumed_state", "restored"}:
        hass.states.async_set(DOOR, "off", {**DOOR_ATTRS, sense: True})
    else:
        hass.states.async_set(DOOR, sense, DOOR_ATTRS)
    speech, _, _ = await ask()
    assert speech == "Home Assistant reported Reading Lamp off. " + expected
    rounds.assert_not_awaited()
    assert len(calls) == 1


async def test_identical_fresh_report_can_be_newer_than_state_change(hass, home, freezer):
    ask, rounds, _, _, _ = home
    hass.states.async_set(DOOR, "off", DOOR_ATTRS)
    freezer.tick(timedelta(minutes=6))
    hass.states.async_set(DOOR, "off", DOOR_ATTRS)
    assert hass.states.get(DOOR).last_reported > hass.states.get(DOOR).last_changed
    speech, _, _ = await ask()
    assert "Back Door closed just now." in speech
    rounds.assert_not_awaited()


@pytest.mark.parametrize("light_result", ["failed", "unavailable", "stall"])
async def test_partial_results_are_spoken_locally_without_retry(hass, home, light_result):
    ask, rounds, calls, behaviour, _ = home
    if light_result == "unavailable":
        hass.states.async_set(LIGHT, "unavailable", LIGHT_ATTRS)
    else:
        behaviour[LIGHT] = light_result
    speech, listen, _ = await ask()
    expected = {
        "failed": "I tried to turn Reading Lamp off, but couldn't verify the result.",
        "unavailable": "I couldn't send the request to turn Reading Lamp off.",
        "stall": "I sent the request to turn Reading Lamp off, but couldn't verify the result.",
    }[light_result]
    assert speech.startswith(expected)
    assert "Home Assistant reported Back Door open " in speech
    assert "Home Assistant reported Reading Lamp off" not in speech and not listen
    rounds.assert_not_awaited()
    assert len(calls) == (0 if light_result == "unavailable" else 1)


@pytest.mark.parametrize("case", [
    "two_lights", "ambiguous_light", "ambiguous_contact", "area", "group", "bridge_group", "zigbee_group",
    "lock", "switch", "camera", "scene", "climate", "alarm_control_panel", "toggle", "unknown_target",
    "unmapped_platform", "language",
])
async def test_unmatched_or_ambiguous_routes_normally_without_local_dispatch(hass, home, case):
    ask, rounds, calls, _, _ = home
    request = REQUEST
    if case == "ambiguous_light":
        # Hidden duplicates are still ambiguous.
        hass.states.async_set("light.other", "on", LIGHT_ATTRS)
    elif case == "ambiguous_contact":
        hass.states.async_set("binary_sensor.other", "off", DOOR_ATTRS)
    elif case == "area":
        area_registry.async_get(hass).async_create("Reading Lamp")
    elif case == "group":
        hass.states.async_set(LIGHT, "on", {**LIGHT_ATTRS, "entity_id": ["light.one", "light.two"]})
    elif case in {"bridge_group", "zigbee_group", "unmapped_platform"}:
        platform = {"bridge_group": "hue", "zigbee_group": "zha", "unmapped_platform": "esphome"}[case]
        entry = MockConfigEntry(domain=platform)
        entry.add_to_hass(hass)
        devices = device_registry.async_get(hass)
        connection = (device_registry.CONNECTION_ZIGBEE, "00:00:00:00:00:00:00:01") if platform == "zha" else (
            device_registry.CONNECTION_NETWORK_MAC, "00:00:00:00:01:03"
        )
        device = devices.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(platform, "light-or-group")},
            connections={connection},
            entry_type=device_registry.DeviceEntryType.SERVICE if case == "bridge_group" else None,
        )
        entity = entity_registry.async_get(hass).async_get_or_create(
            "light", platform, "light-or-group", config_entry=entry, device_id=device.id
        )
        hass.states.async_set(entity.entity_id, "on", {"friendly_name": "Porch Lights"})
        async_expose_entity(hass, "conversation", entity.entity_id, True)
        request = REQUEST.replace("Reading Lamp", "Porch Lights")
    elif case == "two_lights":
        request = REQUEST.replace("Lamp and", "Lamp and the Other Lamp and")
    elif case == "toggle":
        request = REQUEST.replace("Turn off", "Toggle")
    elif case == "unknown_target":
        request = REQUEST.replace("Back Door", "Side Door")
    elif case != "language":
        hass.states.async_set(f"{case}.other", "on", {"friendly_name": "Other Device"})
        request = REQUEST.replace("Reading Lamp", "Other Device")
    normal_reply = "Please be more specific."
    speech, _, _ = await ask(request, normal_reply, language="en-GB" if case != "language" else "de")
    rounds.assert_awaited_once()
    assert speech == normal_reply and not calls and hass.states.get(LIGHT).state == "on"


@pytest.mark.parametrize("restricted", ["light", "contact", "control", "read"])
async def test_light_and_contact_access_before_dispatch(hass, hass_read_only_user, home, restricted):
    ask, rounds, calls, _, _ = home
    requester = Context(user_id=hass_read_only_user.id) if restricted in {"control", "read"} else None
    if restricted in {"light", "contact"}:
        async_expose_entity(hass, "conversation", LIGHT if restricted == "light" else DOOR, False)
    if restricted == "read":
        with patch.object(type(hass_read_only_user.permissions), "check_entity",
                          side_effect=lambda entity_id, policy: entity_id != DOOR):
            speech, _, _ = await ask(context=requester)
    else:
        speech, _, _ = await ask(context=requester)
    if restricted == "control":
        assert speech.startswith("I couldn't send the request to turn Reading Lamp off.")
        assert "Back Door open" in speech  # a read-only user may still receive the permitted half
    else:
        assert "couldn't verify both devices and permissions" in speech and "Back Door open" not in speech
    assert not calls and hass.states.get(LIGHT).state == "on"
    rounds.assert_not_awaited()


async def test_confirm_once_reads_door_at_confirmation_time(hass, home):
    ask, rounds, calls, _, rt = home
    _ask_first(hass, rt)
    speech, listen, cid = await ask()
    assert speech == "Shall I turn off Reading Lamp and check Back Door?"
    assert listen and not calls
    rounds.assert_not_awaited()

    hass.states.async_set(DOOR, "off", DOOR_ATTRS)
    speech, listen, _ = await ask("Yes", cid=cid)
    assert speech.startswith("Home Assistant reported Reading Lamp off. Home Assistant reported Back Door closed ")
    assert not listen and len(calls) == 1
    rounds.assert_not_awaited()

    speech, _, _ = await ask("Yes", cid=cid)
    assert "no prepared action" in speech.lower() and len(calls) == 1
    rounds.assert_not_awaited()


@pytest.mark.parametrize("changed", ["expiry", "light", "permission", "setting", "duplicate", "rejected"])
async def test_confirmation_rechecks_scope_and_never_repeats(hass, home, freezer, changed):
    ask, rounds, calls, _, rt = home
    _ask_first(hass, rt)
    _, listen, cid = await ask()
    assert listen
    if changed == "expiry":
        freezer.tick(timedelta(seconds=70))
    elif changed == "light":
        hass.states.async_set(LIGHT, "off", LIGHT_ATTRS)
    elif changed == "permission":
        async_expose_entity(hass, "conversation", DOOR, False)
    elif changed == "setting":
        rt.options[CONF_LOCAL_COMPOSITION] = False
    elif changed == "duplicate":
        hass.states.async_set("binary_sensor.another", "off", DOOR_ATTRS)
    speech, listen, _ = await ask("No" if changed == "rejected" else "Yes", cid=cid)
    assert speech and not listen and not calls
    assert "reported Reading Lamp off" not in speech and "Back Door open" not in speech
    rounds.assert_not_awaited()


async def test_access_revoked_after_dispatch_does_not_disclose_or_call_provider(hass, home):
    ask, rounds, calls, _, _ = home

    async def off(call):
        calls.append(call)
        async_expose_entity(hass, "conversation", DOOR, False)
        hass.states.async_set(LIGHT, "off", LIGHT_ATTRS, context=call.context)

    hass.services.async_register("light", "turn_off", off)
    speech, _, _ = await ask()
    assert speech == "Home Assistant reported Reading Lamp off. I couldn't recheck the door state."
    rounds.assert_not_awaited()
    assert len(calls) == 1


async def test_alternate_wording_in_signed_in_assist(hass_admin_user, home):
    ask, rounds, calls, _, _ = home
    speech, listen, _ = await ask("Switch the Reading Lamp off, and then is the Back Door open?",
                                  context=Context(user_id=hass_admin_user.id), satellite=None)
    assert speech.startswith("Home Assistant reported Reading Lamp off. Home Assistant reported Back Door open ")
    assert not listen and len(calls) == 1
    rounds.assert_not_awaited()


async def test_second_user_cannot_confirm_another_users_composition(hass, hass_admin_user, hass_read_only_user, home):
    ask, rounds, calls, _, rt = home
    _ask_first(hass, rt)
    owner = Context(user_id=hass_admin_user.id)
    _, listen, cid = await ask(context=owner)
    assert listen and not calls
    speech, listen, _ = await ask("Yes", cid=cid, context=Context(user_id=hass_read_only_user.id))
    assert "no prepared action" in speech.lower() and not listen and not calls
    rounds.assert_not_awaited()
    await ask("Yes", cid=cid, context=owner)
    assert len(calls) == 1
    rounds.assert_not_awaited()


async def test_other_dialogue_cannot_repeat_a_now_hidden_sensor(hass, home):
    ask, rounds, calls, _, rt = home
    _ask_first(hass, rt)
    rt.options["behaviour_explanations"] = True
    _, listen, cid = await ask()
    assert listen
    async_expose_entity(hass, "conversation", DOOR, False)
    speech, listen, _ = await ask("Why are you still listening?", cid=cid)
    assert "Back Door" not in speech and not listen and not calls
    rounds.assert_not_awaited()


async def test_guarded_dispatch_rechecks_sensor_after_waiting_for_control_lock(hass, home):
    ask, rounds, calls, _, rt = home
    proposed = asyncio.Event()
    control_type = type(rt.control)
    original_execute = control_type.execute

    async def wait_while_queued(control, *args, **kwargs):
        proposed.set()
        return await original_execute(control, *args, **kwargs)

    with patch.object(control_type, "execute", wait_while_queued):
        async with rt.control._lock:
            task = hass.async_create_task(ask())
            await asyncio.wait_for(proposed.wait(), 1)
            async_expose_entity(hass, "conversation", DOOR, False)
        speech, listen, _ = await task
    assert speech == "I couldn't send the request to turn Reading Lamp off. I couldn't recheck the door state."
    assert not listen and not calls and hass.states.get(LIGHT).state == "on"
    rounds.assert_not_awaited()


async def test_zha_uses_one_individual_light_and_not_the_coordinator(hass, home):
    ask, rounds, calls, _, _ = home
    entry = MockConfigEntry(domain="zha")
    entry.add_to_hass(hass)
    devices = device_registry.async_get(hass)
    coordinator = ("zha", "00:00:00:00:00:01:01:00")
    devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={coordinator})
    light = devices.async_get_or_create(
        config_entry_id=entry.entry_id, via_device=coordinator,
        connections={(device_registry.CONNECTION_ZIGBEE, "00:00:00:00:00:01:01:01")},
    )
    entity = entity_registry.async_get(hass).async_get_or_create(
        "light", "zha", "landing", config_entry=entry, device_id=light.id
    )
    hass.states.async_set(entity.entity_id, "on", {"friendly_name": "Landing Lamp"})
    async_expose_entity(hass, "conversation", entity.entity_id, True)
    speech, _, _ = await ask(REQUEST.replace("Reading Lamp", "Landing Lamp"))
    assert speech.startswith("Home Assistant reported Landing Lamp off.")
    assert [call.data["entity_id"] for call in calls] == [entity.entity_id]
    rounds.assert_not_awaited()
