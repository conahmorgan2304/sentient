"""A speaker that never answers: the failure is on the timeline and nothing waits on it for ever (30 Nov)."""

import asyncio
from unittest.mock import patch

from homeassistant.core import HomeAssistant

from tests.test_followthrough import _setup


async def _never(_call) -> None:
    await asyncio.Event().wait()


async def test_announcement_nobody_heard_is_on_the_timeline(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    hass.services.async_register("assist_satellite", "announce", _never)
    with patch("custom_components.sentient.speech.DELIVERY_TIMEOUT", 0.05):
        result = await entry.runtime_data.speech.async_say("Upstairs tablet check.", targets=["assist_satellite.kitchen"])
    await hass.async_block_till_done()
    assert result.reason == "delivery_timeout" and not result.spoken
    held = [i for i in entry.runtime_data.timeline.items if i["kind"] == "held"]
    assert held and held[0]["text"] == "Upstairs tablet check."
    assert held[0]["detail"] == "held back: the speaker didn't answer in time"


async def test_question_to_a_silent_satellite_lets_go(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    speech = entry.runtime_data.speech
    hass.services.async_register("assist_satellite", "start_conversation", _never)
    said = []

    async def announce(call) -> None:
        said.append(call.data)

    hass.services.async_register("assist_satellite", "announce", announce)

    async def answer(_kind):
        return "ok"

    with patch("custom_components.sentient.speech.DELIVERY_TIMEOUT", 0.05):
        asked = await asyncio.wait_for(
            speech.async_ask("Shall I put the kettle on?", targets=["assist_satellite.kitchen"], on_answer=answer),
            timeout=2)
        assert asked.reason == "delivery_timeout" and not asked.spoken
        assert await speech.async_take_answer("assist_satellite.kitchen", "yes") is None  # no question left open
        # the speaker and the question lock were let go: the next message gets through
        after = await asyncio.wait_for(speech.async_say("The kettle has boiled.", targets=["assist_satellite.kitchen"]),
                                       timeout=2)
    assert after.spoken and said


async def test_urgent_announcement_that_never_played_still_goes_to_phones(hass: HomeAssistant) -> None:
    """Live 30 Nov: an urgent test alert failed on the kitchen speaker and never reached the phones or Telegram."""
    from custom_components.sentient.notifier import wanted

    entry = await _setup(hass)
    hass.services.async_register("assist_satellite", "announce", _never)
    with patch("custom_components.sentient.speech.DELIVERY_TIMEOUT", 0.05):
        await entry.runtime_data.speech.async_say("Someone has opened the gate.", priority="urgent",
                                                  targets=["assist_satellite.kitchen"])
    await hass.async_block_till_done()
    held = next(i for i in entry.runtime_data.timeline.items if i["kind"] == "held")
    assert held["priority"] == "urgent"
    assert wanted(held, {"urgent"}) == "Announcement"
    assert wanted({**held, "priority": "normal"}, {"urgent"}) is None
    assert wanted({**held, "priority": "normal"}, {"unheard"}) == "Nobody heard this"


def test_a_short_line_gives_up_on_a_silent_speaker_sooner() -> None:
    """A tablet asleep overnight held every announcement for a full minute; a short line now waits about fifteen seconds."""
    from custom_components.sentient.speech import DELIVERY_TIMEOUT, delivery_timeout

    short = delivery_timeout("Someone has opened the gate.")
    assert 12 < short < 20
    assert delivery_timeout("word " * 400) == DELIVERY_TIMEOUT  # a long reading still gets the full minute, never more
    with patch("custom_components.sentient.speech.DELIVERY_TIMEOUT", 0.05):
        assert delivery_timeout("Someone has opened the gate.") == 0.05
