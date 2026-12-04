"""Cross-source announcements share the same punctuation-neutral identity."""
import asyncio

import pytest
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.sentient.const import EVENT_HELD, EVENT_SPOKE
from custom_components.sentient.speech import SpeechRouter, _remark_key


def test_remark_identity_does_not_depend_on_source_or_punctuation():
    assert _remark_key("Someone opened the gate!") == _remark_key("Someone opened the gate.")
    assert _remark_key("The door opened") != _remark_key("The door closed")


def test_duplicate_gate_uses_shared_identity_even_for_other_sources(hass, freezer):
    freezer.move_to("2026-06-15 20:00:00+00:00")  # midday in the test time zone, outside quiet hours
    router = SpeechRouter(hass, {})
    router._remember_said("Someone opened the gate!")
    held = router._gate("Someone opened the gate.", "normal", "briefing")
    assert held is not None
    assert held.reason == "duplicate"


@pytest.mark.parametrize("other_written", [None, "Un altro messaggio."])
async def test_overlapping_announcements_keep_their_own_written_text(hass, freezer, other_written):
    freezer.move_to("2026-06-15 20:00:00+00:00")
    router = SpeechRouter(hass, {})
    talking = asyncio.Event()
    finish = asyncio.Event()
    spoken_events = async_capture_events(hass, EVENT_SPOKE)
    held_events = async_capture_events(hass, EVENT_HELD)
    speaker = "media_player.kitchen"
    router.pick_speaker = lambda vital: [speaker]
    message = "Good morning."
    written = "Buongiorno."

    async def speak(spoken, speakers, **kwargs):
        assert spoken == message
        talking.set()
        await finish.wait()
        return [{"entity_id": speaker, "status": "accepted"}]

    router._speak = speak
    first = asyncio.create_task(router.async_say(message, source="briefing", _spoken=message, written=written))
    try:
        await asyncio.wait_for(talking.wait(), timeout=2)
        router.pick_speaker = lambda vital: []
        held = await router.async_say(message, source="other", _spoken=message, written=other_written)
        assert held.reason == "no_speaker"
    finally:
        finish.set()
        await first
    await hass.async_block_till_done()
    assert [event.data["message"] for event in held_events] == [other_written or message]
    assert [(event.data["message"], event.data.get("written")) for event in spoken_events] == [(message, written)]
