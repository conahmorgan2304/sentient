"""Startup speech check (Friday plan step 5): urgent speech that arrives while Sentient starts, reloads or saves
its settings. Before 1.37.1 the first case was dropped as "cancelled" and the second raised "not set up"."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient import speech as speech_mod
from custom_components.sentient.const import DOMAIN

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    hass.states.async_set("assist_satellite.kitchen", "idle", {"friendly_name": "Kitchen", "supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _cut_off(hass: HomeAssistant, priority: str, interrupt) -> tuple[dict, list]:
    """Start saying something, then *interrupt* while it is still working out the language."""
    said = async_mock_service(hass, "assist_satellite", "announce")
    gate, real, first = asyncio.Event(), speech_mod.async_announcement_language, []

    async def slow(*args, **kwargs):
        if not first:
            first.append(1)
            await gate.wait()
        return await real(*args, **kwargs)

    with patch.object(speech_mod, "async_announcement_language", slow):
        task = hass.async_create_task(hass.services.async_call(
            DOMAIN, "say", {"message": "Someone's at the front door.", "priority": priority},
            blocking=True, return_response=True))
        for _ in range(5):
            await asyncio.sleep(0)
        assert first  # it is part way through
        await interrupt()
        gate.set()
        result = await task
    await hass.async_block_till_done()
    return result, said


async def test_urgent_message_survives_settings_being_saved(hass: HomeAssistant) -> None:
    entry = await _setup(hass)

    async def save():
        hass.config_entries.async_update_entry(entry, options={**OPTIONS, "chattiness": "quiet"})

    result, said = await _cut_off(hass, "urgent", save)
    assert result["spoken"] is True and [c.data["message"] for c in said] == ["Someone's at the front door."]


async def test_normal_speech_cut_off_by_settings_is_unchanged(hass: HomeAssistant) -> None:
    entry = await _setup(hass)

    async def save():
        hass.config_entries.async_update_entry(entry, options={**OPTIONS, "chattiness": "quiet"})

    result, said = await _cut_off(hass, "normal", save)
    assert result["reason"] == "cancelled" and said == []


async def test_forget_recent_still_cancels_urgent_speech(hass: HomeAssistant) -> None:
    entry = await _setup(hass)

    async def forget():
        entry.runtime_data.speech._privacy_generation += 1  # what "forget recent" does

    result, said = await _cut_off(hass, "urgent", forget)
    assert result["reason"] == "cancelled" and said == []


async def test_urgent_message_while_reloading_is_said_once_ready(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    await hass.config_entries.async_unload(entry.entry_id)
    for n in range(7):  # only the newest five are kept
        r = await hass.services.async_call(DOMAIN, "say", {"message": f"Gate {n}.", "priority": "urgent"},
                                           blocking=True, return_response=True)
        assert r["reason"] == "held_until_ready"
    with pytest.raises(ServiceValidationError):  # ordinary speech: as before
        await hass.services.async_call(DOMAIN, "say", {"message": "Hello.", "priority": "normal"}, blocking=True,
                                       return_response=True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [c.data["message"] for c in said] == [f"Gate {n}." for n in range(2, 7)]  # in order


async def test_held_messages_older_than_five_minutes_are_dropped(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.services.async_call(DOMAIN, "say", {"message": "Old doorbell.", "priority": "urgent"}, blocking=True,
                                   return_response=True)
    freezer.tick(timedelta(minutes=6))
    await hass.services.async_call(DOMAIN, "say", {"message": "New doorbell.", "priority": "urgent"}, blocking=True,
                                   return_response=True)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [c.data["message"] for c in said] == ["New doorbell."]


async def test_active_safety_alarm_is_said_again_after_a_reload(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    hass.states.async_set("binary_sensor.kitchen_smoke", "on", {"device_class": "smoke", "friendly_name": "Kitchen smoke"})
    await hass.async_block_till_done()
    said = async_mock_service(hass, "assist_satellite", "announce")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["Smoke detected: Kitchen smoke!"]
