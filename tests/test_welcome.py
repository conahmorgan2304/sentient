"""Welcome home."""

from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient.const import DOMAIN, EVENT_WATCH_FIRED

OPTIONS = {"persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
           "quiet_start": "00:00:00", "quiet_end": "00:00:00", "welcome_home": True}


async def test_welcome_back_with_news(hass: HomeAssistant, freezer) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call: ServiceCall):
        assert "The washer has finished." in call.data["instructions"]
        return {"conversation_id": "x", "data": "Welcome back. The washing's done."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("person.sam", "not_home")
    freezer.tick(timedelta(minutes=30))
    hass.bus.async_fire(EVENT_WATCH_FIRED, {"what": "washer", "message": "The washer has finished."})
    await hass.async_block_till_done()
    hass.states.async_set("person.sam", "home")
    hass.states.async_set("person.alex", "not_home")  # (separate, ignored)
    await hass.async_block_till_done()
    assert not said
    freezer.tick(timedelta(seconds=80))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert said[-1].data["message"] == "Welcome back. The washing's done."


async def test_short_trip_no_welcome(hass: HomeAssistant, freezer) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("person.sam", "not_home")
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("person.sam", "home")
    freezer.tick(timedelta(seconds=80))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not said


async def test_welcome_from_a_phone_when_the_person_is_always_home(hass: HomeAssistant, freezer) -> None:
    """A house whose person entity never leaves can pick a phone's tracker instead."""
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            data={**OPTIONS, "welcome_people": ["device_tracker.phone"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("person.sam", "home")
    hass.states.async_set("device_tracker.phone", "not_home")
    freezer.tick(timedelta(minutes=45))
    hass.states.async_set("device_tracker.phone", "home")
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=80))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert said and said[-1].data["message"].startswith("Welcome back")


async def test_minimum_time_away_is_a_setting(hass: HomeAssistant) -> None:
    from custom_components.sentient.welcome import Welcome

    assert Welcome(hass, {}, lambda: None).min_away == timedelta(minutes=20)
    assert Welcome(hass, {"welcome_min_away": 60}, lambda: None).min_away == timedelta(minutes=60)
    assert Welcome(hass, {"welcome_min_away": "junk"}, lambda: None).min_away == timedelta(minutes=20)
    assert Welcome(hass, {"welcome_min_away": 1}, lambda: None).min_away == timedelta(minutes=5)


async def test_evening_allowance_and_held_back_note(hass: HomeAssistant, freezer) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from custom_components.sentient.welcome import Welcome

    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-11-09 21:30:00+00:00")
    speech = SimpleNamespace(guest_mode=False, quiet_now=lambda: True, async_say=AsyncMock())
    rt = SimpleNamespace(speech=speech, timeline=MagicMock())
    held = Welcome(hass, {}, lambda: rt)
    assert await held.async_welcome(dt_util.utcnow() - timedelta(hours=2)) == {"spoken": False, "reason": "quiet"}
    assert "quiet hours" in rt.timeline.add.call_args.args[1]
    assert not Welcome(hass, {"welcome_until": "21:00:00"}, lambda: rt)._evening_allowed()  # too late
    assert Welcome(hass, {"welcome_until": "23:00:00"}, lambda: rt)._evening_allowed()
    freezer.move_to("2026-11-09 02:00:00+00:00")
    assert not Welcome(hass, {"welcome_until": "23:00:00"}, lambda: rt)._evening_allowed()  # small hours stay quiet


async def test_a_restart_while_out_does_not_cancel_the_welcome(hass: HomeAssistant, freezer) -> None:
    """Out all evening, Home Assistant updated meanwhile: the tracker's state looks only minutes old, but the
    welcome still knows when they really left."""
    from types import SimpleNamespace

    from custom_components.sentient.welcome import Welcome

    welcome = Welcome(hass, {"welcome_home": True, "welcome_people": ["device_tracker.phone"]}, lambda: SimpleNamespace(), "e1")
    await welcome.async_load()
    welcome.async_start()
    hass.states.async_set("device_tracker.phone", "home")
    hass.states.async_set("device_tracker.phone", "not_home")  # leaves
    await hass.async_block_till_done()
    assert "device_tracker.phone" in welcome.left
    freezer.tick(timedelta(hours=4))
    # a restart: the state comes back with a fresh last_changed (simulated by removing and setting it again)
    hass.states.async_remove("device_tracker.phone")
    hass.states.async_set("device_tracker.phone", "not_home")
    freezer.tick(timedelta(minutes=10))
    hass.states.async_set("device_tracker.phone", "home")
    await hass.async_block_till_done()
    assert welcome._last is not None  # a welcome is on its way (it would have been skipped as "10 minutes away")
    assert "device_tracker.phone" not in welcome.left
    welcome.async_stop()


async def test_a_short_trip_is_still_not_a_welcome(hass: HomeAssistant, freezer) -> None:
    from types import SimpleNamespace

    from custom_components.sentient.welcome import Welcome

    welcome = Welcome(hass, {"welcome_home": True, "welcome_people": ["device_tracker.phone"]}, lambda: SimpleNamespace())
    welcome.async_start()
    hass.states.async_set("device_tracker.phone", "home")
    hass.states.async_set("device_tracker.phone", "not_home")
    freezer.tick(timedelta(minutes=3))  # GPS wobble at the edge of the home zone
    hass.states.async_set("device_tracker.phone", "home")
    await hass.async_block_till_done()
    assert welcome._last is None
    welcome.async_stop()


async def _welcome_house(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle")
    return entry.runtime_data


async def _advance_welcome(hass, freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


@pytest.mark.parametrize("loss", ["not_home", "unknown", "unavailable", "restored", "assumed_state", "disabled", "guest_cycle"])
async def test_unverified_arrival_is_not_a_paid_welcome_after_settle(hass, freezer, loss):
    rt = await _welcome_house(hass)
    calls = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        calls.append(call)
        return {"data": "Welcome back. The washer finished."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("person.sam", "not_home")
    freezer.tick(timedelta(minutes=30))
    rt.timeline.add("watch", "The washer finished.")
    hass.states.async_set("person.sam", "home")
    await hass.async_block_till_done()
    await _advance_welcome(hass, freezer, 30)
    if loss == "disabled":
        rt.welcome.async_stop()
    elif loss == "guest_cycle":
        from custom_components.sentient.switch import set_guest_mode

        entry = hass.config_entries.async_entries(DOMAIN)[0]
        set_guest_mode(hass, entry, True)
        set_guest_mode(hass, entry, False)
    elif loss in {"restored", "assumed_state"}:
        hass.states.async_set("person.sam", "home", {loss: True})
        await hass.async_block_till_done()
        hass.states.async_set("person.sam", "home")  # re-reported home is not a fresh arrival
    else:
        hass.states.async_set("person.sam", loss)
    await hass.async_block_till_done()
    await _advance_welcome(hass, freezer, 50)
    assert not calls and not said and rt.ai.counts.get("welcome", 0) == 0


async def test_later_genuine_arrival_still_gets_own_full_settle_when_first_leaves(hass, freezer):
    rt = await _welcome_house(hass)
    calls = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        calls.append(call)
        return {"data": "Welcome back. The washer finished."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    for person in ("person.sam", "person.alex"):
        hass.states.async_set(person, "not_home")
    freezer.tick(timedelta(minutes=30))
    rt.timeline.add("watch", "The washer finished.")
    hass.states.async_set("person.sam", "home")
    await hass.async_block_till_done()
    await _advance_welcome(hass, freezer, 30)
    hass.states.async_set("person.alex", "home")
    await hass.async_block_till_done()
    hass.states.async_set("person.sam", "not_home")
    await hass.async_block_till_done()
    await _advance_welcome(hass, freezer, 50)  # first arrival's timer would now fire
    assert not calls and not said
    await _advance_welcome(hass, freezer, 30)  # second's own 75 second settle
    assert len(calls) == len(said) == 1 and rt.ai.counts["welcome"] == 1


async def test_arrivals_together_still_generate_one_welcome(hass, freezer):
    rt = await _welcome_house(hass)
    calls = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        calls.append(call)
        return {"data": "Welcome back. The washer finished."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    for person in ("person.sam", "person.alex"):
        hass.states.async_set(person, "not_home")
    freezer.tick(timedelta(minutes=30))
    rt.timeline.add("watch", "The washer finished.")
    hass.states.async_set("person.sam", "home")
    hass.states.async_set("person.alex", "home")
    await hass.async_block_till_done()
    await _advance_welcome(hass, freezer, 80)
    await _advance_welcome(hass, freezer, 80)
    assert len(calls) == len(said) == 1


async def test_departure_during_welcome_ai_reply_discards_obsolete_announcement(hass, freezer):
    import asyncio

    rt = await _welcome_house(hass)
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        calls.append(call)
        entered.set()
        await release.wait()
        return {"data": "Welcome back. The washer finished."}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("person.sam", "not_home")
    freezer.tick(timedelta(minutes=30))
    rt.timeline.add("watch", "The washer finished.")
    hass.states.async_set("person.sam", "home")
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=80))
    async_fire_time_changed(hass)
    try:
        await asyncio.wait_for(entered.wait(), 2)
        hass.states.async_set("person.sam", "not_home")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    finally:
        release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 1 and not said
