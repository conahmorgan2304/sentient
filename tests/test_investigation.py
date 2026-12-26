"""Opt-in investigations through the actual Assist entry point."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.core import Context, EVENT_CALL_SERVICE
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.sentient import investigation
from tests.test_door_history import METER, contact
from tests.test_guarded_command_reply import assist  # noqa: F401
from tests.test_room_heating_history import (
    LIVING, QUESTION, TEMP, configure, morning, register, temperature, thermostat,
)


async def test_count_through_assist_drops_reconnects_and_is_optional(recorder_mock, hass, assist, hass_admin_user, freezer):
    turn, provider, _, _, _, rt = assist
    rt.options.update(unified_evidence=True)
    context = Context(user_id=hass_admin_user.id)
    question = "How many times did the back door open and close today?"
    await turn(question, "I need more information.", context=context)
    provider.assert_awaited_once()
    rt.options.update(evidence_investigation=True)
    start = dt_util.utcnow()
    for i, state in enumerate(("off", "on", "off", "unavailable", "on", "off", "on"), 1):
        freezer.move_to(start + timedelta(seconds=i))
        contact(hass, state)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(seconds=10))
    calls = []
    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    answer, listen, _ = await turn(question, context=context)
    unsubscribe()
    assert not listen
    assert not calls
    provider.assert_not_awaited()
    assert "2 openings and 2 closings" in answer
    assert "partial" in answer and "unverified" in answer


async def test_cold_room_compares_thermostat_and_contact_without_cause(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    living, _ = configure(hass, rt)
    rt.options.update(unified_evidence=True, evidence_investigation=True, room_heating_history=False)
    window = "binary_sensor.living_window"
    register(hass, living, window, "binary_sensor")
    start = morning(freezer)
    thermostat(hass, LIVING, 16, 20, "heating")
    temperature(hass, TEMP, 16)
    hass.states.async_set(window, "on", {"device_class": "window"})
    freezer.move_to(start + timedelta(minutes=5))
    thermostat(hass, LIVING, 15, 20, "idle")
    temperature(hass, TEMP, 15)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=10))
    answer, _, _ = await turn(QUESTION, context=Context(user_id=hass_admin_user.id))
    provider.assert_not_awaited()
    assert "reported heating action" in answer and "reported open" in answer
    assert "possible explanations" in answer and "can't establish the cause" in answer


async def test_energy_only_fetches_device_meters_when_grid_data_supports_follow_up(hass, assist, hass_admin_user, freezer):
    turn, provider, _, _, _, rt = assist
    rt.options.update(unified_evidence=True, evidence_investigation=True)
    freezer.move_to(dt_util.now().replace(hour=2, minute=30, second=0, microsecond=0))
    windows, _ = investigation._energy_windows(dt_util.utcnow())
    grid, appliance = "sensor.grid", "sensor.appliance"
    prefs = {"energy_sources": [{"type": "grid", "stat_energy_from": grid}],
             "device_consumption": [{"stat_consumption": appliance, "name": "Appliance"}]}

    def rows(_hass, meters, _start, _end):
        return {meter: [{"start": at.timestamp(), "change": (9 if meter == grid else 4) if not i else 0.5}
                        for i, window in enumerate(windows) for at in window] for meter in meters}

    question = "Why is electricity use unusually high today?"
    with (patch.object(investigation, "_meters_allowed", side_effect=lambda hass, meters, readable: set(meters)),
          patch.object(investigation.energy, "_prefs", AsyncMock(return_value=prefs)),
          patch.object(investigation, "_energy_rows", AsyncMock(side_effect=rows)) as read):
        answer, _, _ = await turn(question, context=Context(user_id=hass_admin_user.id))
        assert [call.args[1] for call in read.await_args_list] == [{grid}, {appliance}]
        assert "18.00 kWh" in answer and "Appliance recorded 7.00 kWh above its median" in answer
        assert "cannot distinguish higher demand" in answer
        read.reset_mock()
        read.side_effect = None
        read.return_value = {}
        answer, _, _ = await turn(question, context=Context(user_id=hass_admin_user.id))
        read.assert_awaited_once()
        assert "couldn't verify" in answer
    provider.assert_not_awaited()


async def test_private_or_signed_out_investigation_does_not_fetch(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    rt.options.update(unified_evidence=True, evidence_investigation=True)
    with patch.object(investigation.energy, "_prefs", AsyncMock()) as prefs:
        answer, _, _ = await turn("Why is electricity use so high today?", context=Context())
        assert "sign in" in answer
        rt.speech.guest_mode = True
        answer, _, _ = await turn("Why is electricity use so high today?", context=Context(user_id=hass_admin_user.id))
        assert "private" in answer
        prefs.assert_not_awaited()
    provider.assert_not_awaited()


async def test_device_diagnostic_checks_retained_reports_without_probing(
    recorder_mock, hass, assist, hass_admin_user, freezer,
):
    turn, provider, _, _, _, rt = assist
    living, _ = configure(hass, rt)
    rt.options.update(unified_evidence=True, evidence_investigation=True)
    meter = "sensor.test_meter"
    register(hass, living, meter, "sensor")
    hass.states.async_set(meter, "12", {"friendly_name": "Test meter"})
    start = dt_util.utcnow()
    freezer.move_to(start + timedelta(minutes=3))
    hass.states.async_set(meter, "unavailable", {"friendly_name": "Test meter"})
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(minutes=5))
    answer, _, _ = await turn("Why is the test meter unavailable?", context=Context(user_id=hass_admin_user.id))
    assert "latest unavailable report" in answer
    assert "currently reports the device as unavailable" in answer
    assert "cannot distinguish" in answer
    provider.assert_not_awaited()


async def test_missing_recorder_reports_an_unknown_count_through_assist(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    rt.options.update(unified_evidence=True, evidence_investigation=True)
    contact(hass, "on")
    answer, _, _ = await turn("How many times did the back door open today?",
                              context=Context(user_id=hass_admin_user.id))
    assert "couldn't verify a count" in answer and "unavailable" in answer
    provider.assert_not_awaited()


async def test_private_contact_is_rejected_before_any_history_read(hass, assist, hass_admin_user):
    turn, provider, _, _, _, rt = assist
    _, bedroom = configure(hass, rt)
    rt.options.update(unified_evidence=True, evidence_investigation=True, household_facts=False)
    register(hass, bedroom, METER, "binary_sensor")
    rt.lists["rooms"].upsert({"name": "Private room", "areas": [bedroom.id], "private": True})
    contact(hass, "on")
    with patch.object(investigation.scoped_history, "collect", AsyncMock()) as history:
        answer, _, _ = await turn("How many times did the back door open today?",
                                  context=Context(user_id=hass_admin_user.id))
        assert "permission to read" in answer
        history.assert_not_awaited()
    provider.assert_not_awaited()
