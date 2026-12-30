"""Follow-through needs the real request, not the last listening speaker."""
from datetime import timedelta

import pytest
from homeassistant.core import Context
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.sentient import verify
from tests.test_followthrough import _setup, _voice_context
from tests.test_guarded_command_reply import SWITCH, SWITCH_NAME, assist, power  # noqa: F401


@pytest.mark.parametrize("person", [None, "separate-user"])
async def test_unrelated_service_is_not_voice_or_retried(hass, freezer, person):
    entry = await _setup(hass)
    spoken = async_mock_service(hass, "assist_satellite", "announce")
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18, "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.kitchen", "listening", context=Context())
    await hass.async_block_till_done()
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=Context(user_id=person))
    for seconds in (21, 91):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert len(temps) == 1 and not spoken
    assert not entry.runtime_data.followthrough.watching("climate.heating")
    assert not entry.runtime_data.followthrough.evidence_for("climate.heating")


@pytest.mark.parametrize("native", [True, False])
async def test_actual_assist_action_matches_its_context_not_most_recent_satellite(hass, assist, native):
    turn, rounds, calls, behaviour, _, rt = assist
    rt.options["local_commands"] = native
    hass.states.async_set(SWITCH, "on", {"friendly_name": SWITCH_NAME})
    voice = _voice_context(hass, "assist_satellite.kitchen")
    _voice_context(hass, "assist_satellite.hallway")  # unrelated more recent speaker
    behaviour["default"] = "silent"
    replies = [] if native else [[power(SWITCH, "turn_off")], "Sent the request."]
    await turn("Turn off the Test Switch", *replies, context=voice, satellite="assist_satellite.kitchen")
    assert len(calls) == 1 and calls[0].context.id == voice.id
    pending = rt.followthrough._pending[SWITCH]
    assert pending["satellite"] == "assist_satellite.kitchen"
    assert pending["record"]["job"] == voice.id
    if native:
        rounds.assert_not_awaited()


async def test_shared_context_between_speakers_is_ambiguous(hass, freezer):
    entry = await _setup(hass)
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18})
    voice = Context()
    for satellite in ("assist_satellite.kitchen", "assist_satellite.hallway"):
        hass.states.async_set(satellite, "listening", context=voice)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=voice)
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(temps) == 1 and not entry.runtime_data.followthrough._pending


async def test_handover_cannot_silence_another_requests_warning(hass):
    entry = await _setup(hass)
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18})
    voice = _voice_context(hass)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=voice)
    follow = entry.runtime_data.followthrough
    for unrelated in (None, Context().id):
        outcome = {"entity_id": "climate.heating", "want": ("temperature", 21), "status": False,
                   "offline": False, "context_id": unrelated}
        verify.hand_over(follow, [outcome])
        assert not outcome.get("watched")
        assert not follow._pending["climate.heating"].get("told")
    outcome["context_id"] = voice.id
    outcome["want"] = ("temperature", 19)  # a stale earlier step in the same request
    verify.hand_over(follow, [outcome])
    assert not outcome.get("watched") and not follow._pending["climate.heating"].get("told")
    outcome["want"] = ("temperature", 21)
    verify.hand_over(follow, [outcome])
    assert outcome["watched"]


async def test_queued_retry_is_cancelled_if_a_new_command_arrives(hass):
    from homeassistant.const import EVENT_CALL_SERVICE
    from homeassistant.core import Event

    entry = await _setup(hass)
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18})
    voice = _voice_context(hass)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=voice)
    follow = entry.runtime_data.followthrough
    pending = follow._pending["climate.heating"]
    pending["cancel"]()
    # HA's task helper can start a coroutine eagerly. Simulate a queued (not
    # yet started) dispatch to exercise the boundary, rather than claiming
    # to cancel a service that has already been invoked.
    from unittest.mock import patch

    with patch.object(type(hass), "async_create_task", autospec=True,
                      side_effect=lambda self, coro, *args, **kw: hass.loop.create_task(coro)):
        follow._check("climate.heating", pending, False)
    # A new device command was emitted before the queued retry starts running.
    follow._touched(Event(EVENT_CALL_SERVICE, {"domain": "climate", "service": "set_temperature",
                                              "service_data": {"entity_id": "climate.heating", "temperature": 19}},
                          context=Context()))
    await pending["task"]
    await hass.async_block_till_done()
    assert len(temps) == 1 and not pending.get("sent_again")


async def test_unlinked_temperature_from_active_assist_provider_is_still_followed(hass, assist):
    """The pinned HA lacks the newer native thermostat intent; exercise its actual
    observed service shape from a synthetic provider on the registered Assist route.
    """
    from unittest.mock import patch
    from homeassistant.components import conversation
    from homeassistant.helpers import intent
    from custom_components.sentient.conversation import BackedUpAgent

    turn, _, _, _, _, rt = assist
    rt.options.update(guarded_control=False, local_commands=False)
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18, "friendly_name": "Heating"})
    voice = _voice_context(hass)

    async def provider(self, agent, request):
        # Unlike linked native commands, this intent omits the request context.
        await hass.services.async_call("climate", "set_temperature",
                                       {"entity_id": "climate.heating", "temperature": 21}, blocking=True)
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech("Done, I've set the heating to 21 degrees.")
        return conversation.ConversationResult(response=reply)

    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=provider), \
            patch("custom_components.sentient.verify.WINDOW", 0.01):
        spoken, _, _ = await turn("Set the heating to 21 degrees", context=voice,
                                  satellite="assist_satellite.kitchen")
    assert len(temps) == 1 and temps[0].context.id != voice.id
    pending = rt.followthrough._pending["climate.heating"]
    assert pending["record"]["job"] == temps[0].context.id
    assert pending["satellite"] == "assist_satellite.kitchen"
    assert "I'll tell you if it doesn't change" in spoken


async def test_a_new_dashboard_command_supersedes_voice_without_a_new_voice_record(hass, freezer):
    entry = await _setup(hass)
    temps = async_mock_service(hass, "climate", "set_temperature")
    spoken = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18})
    voice = _voice_context(hass)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=voice)
    ui = Context(user_id="dashboard-user")
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 19},
                                   blocking=True, context=ui)
    for seconds in (21, 91):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert len(temps) == 2 and not spoken
    follow = entry.runtime_data.followthrough
    [record] = follow.evidence_for("climate.heating")
    assert record["job"] == voice.id and record["status"] == "superseded"
    assert "dashboard-user" not in str(record)


async def test_satellite_metadata_update_does_not_claim_a_dashboard_context(hass, freezer):
    entry = await _setup(hass)
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18})
    voice, ui = Context(), Context(user_id="dashboard-user")
    hass.states.async_set("assist_satellite.kitchen", "listening", context=voice)
    hass.states.async_set("assist_satellite.kitchen", "listening", {"volume_level": 0.5}, context=ui)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=ui)
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(temps) == 1 and not entry.runtime_data.followthrough._pending


async def test_actual_tts_assist_turn_supplies_context_even_if_state_event_lags(hass, assist):
    from unittest.mock import Mock

    turn, _, calls, behaviour, _, rt = assist
    rt.options["local_commands"] = True
    hass.states.async_set(SWITCH, "on", {"friendly_name": SWITCH_NAME})
    hass.states.async_set("assist_satellite.kitchen", "idle")
    voice = Context()
    behaviour["default"] = "silent"
    await turn("Turn off the Test Switch", context=voice, satellite="assist_satellite.kitchen",
               tts=Mock(supports_streaming_input=True))
    assert len(calls) == 1 and calls[0].context.id == voice.id
    assert rt.followthrough._pending[SWITCH]["satellite"] == "assist_satellite.kitchen"
