"""Reading the room (manner.py): shorter when something's on or they're in a hurry, softer at night."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient import manner
from custom_components.sentient.manner import SoftReplies

SPEAKER, PLAYER = "assist_satellite.kitchen", "media_player.kitchen"


def _talk(ago, *turns, room="Kitchen", ident="old"):
    at = (dt_util.utcnow() - timedelta(minutes=ago)).isoformat()
    return {"id": ident, "room": room, "start": at, "turns": [{"who": who, "text": text, "at": at} for who, text in turns]}


def _lines(hass, episodes=(), *, playing=(), asleep=False, begun=False, asked="What's the weather?", **options):
    rt = SimpleNamespace(sleep=SimpleNamespace(asleep=asleep), conversations=SimpleNamespace(
        recent=Mock(return_value=list(episodes)), answered_already=Mock(return_value=begun)))
    with patch("custom_components.sentient.voice_volume.speaker_of", return_value=SPEAKER), \
            patch("custom_components.sentient.delivery.playing_nearby", return_value=list(playing)):
        return manner.lines(hass, rt, options, "Kitchen", "device", "new", asked)


async def test_short_when_something_is_playing(hass) -> None:
    line, = _lines(hass, playing=[PLAYER])
    assert "one short sentence" in line
    assert _lines(hass, playing=[PLAYER], read_the_room=False) == [] == _lines(hass)


async def test_keeps_up_with_someone_in_a_hurry(hass) -> None:
    busy = [_talk(1, ("them", "Lights on"), ("me", "Done."), ("them", "Blind up"), ("me", "Done."), ("them", "Fan off"))]
    assert "several things quickly" in _lines(hass, busy)[0]
    assert _lines(hass, [_talk(4, *[("them", "Lights on")] * 3)]) == []


async def test_picks_up_a_question_nobody_answered(hass) -> None:
    line, = _lines(hass, [_talk(40, ("them", "I've got an interview"), ("me", "Good luck. What time is it?"))])
    assert "What time is it?" in line and "Silence wasn't a yes" in line


@pytest.mark.parametrize("why_not", [
    {"talk": (40, ("them", "I'm cold"), ("me", "Shall I turn the heating on?"))},  # an offer is never carried on
    {"talk": (2, ("them", "Hi"), ("me", "How are you?"))},  # still the same moment
    {"talk": (200, ("them", "Hi"), ("me", "How are you?"))},
    {"talk": (40, ("them", "Hi"), ("me", "How are you?"), ("them", "Fine"), ("me", "Good."))},
    {"talk": (40, ("them", "Hi"), ("me", "How are you?")), "room": "Office"},
    {"talk": (40, ("them", "Hi"), ("me", "How are you?")), "asleep": True},
    {"talk": (40, ("them", "Hi"), ("me", "How are you?")), "begun": True},
])
async def test_when_an_old_question_is_left_alone(hass, why_not) -> None:
    # the times are set here, not when the tests are collected: a slow run is minutes further on by now
    ago, *turns = why_not["talk"]
    episode = _talk(ago, *turns, room=why_not.get("room", "Kitchen"))
    assert _lines(hass, [episode], asleep=why_not.get("asleep", False), begun=why_not.get("begun", False)) == []


async def _soft(hass: HomeAssistant, *, night=True, level=0.8, **options):
    hass.states.async_set(PLAYER, "idle", {"volume_level": level})
    hass.states.async_set(SPEAKER, "idle")
    calls = async_mock_service(hass, "media_player", "volume_set")
    rt = SimpleNamespace(options={"night_volume": 20, **options}, profiles=None, sleep=SimpleNamespace(asleep=False),
                         speech=SimpleNamespace(quiet_hours_now=lambda: night))
    soft = SoftReplies(hass, "entry", rt)
    await soft.async_start()
    return soft, calls


async def _say(hass, state):
    hass.states.async_set(SPEAKER, state)
    await hass.async_block_till_done()


@pytest.fixture(autouse=True)
def control():
    with patch("custom_components.sentient.delivery.volume_control", return_value=("media_player", PLAYER)):
        yield


async def test_softer_for_the_answer_then_put_back(hass, hass_storage) -> None:
    soft, calls = await _soft(hass)
    await _say(hass, "processing")
    assert [c.data["volume_level"] for c in calls] == [0.2]
    assert hass_storage["sentient.entry.soft_replies"]["data"][SPEAKER]["before"] == 0.8
    hass.states.async_set(PLAYER, "idle", {"volume_level": 0.2})
    await _say(hass, "responding")
    await _say(hass, "idle")
    assert [c.data["volume_level"] for c in calls] == [0.2, 0.8]
    assert hass_storage["sentient.entry.soft_replies"]["data"] == {}
    soft.async_stop()


async def test_a_volume_someone_chose_meanwhile_stays(hass) -> None:
    soft, calls = await _soft(hass)
    await _say(hass, "processing")
    hass.states.async_set(PLAYER, "idle", {"volume_level": 0.5})
    await _say(hass, "idle")
    assert len(calls) == 1
    await _say(hass, "processing")
    soft.chosen(SPEAKER)  # "volume 2": the same level as the night one, but asked for
    hass.states.async_set(PLAYER, "idle", {"volume_level": 0.2})
    await _say(hass, "idle")
    assert len(calls) == 2
    soft.async_stop()


async def test_a_restart_in_the_middle_still_puts_it_back(hass, hass_storage) -> None:
    hass_storage["sentient.entry.soft_replies"] = {"version": 1, "minor_version": 1, "key": "sentient.entry.soft_replies", "data": {
        SPEAKER: {"control": ["media_player", PLAYER], "before": 0.7, "set": 0.2}}}
    soft, calls = await _soft(hass, level=0.2)
    assert [c.data["volume_level"] for c in calls] == [0.7]
    soft.async_stop()


@pytest.mark.parametrize("case", [{"night": False}, {"soft_night_replies": False}, {"night_volume": None}, {"level": 0.15}])
async def test_when_the_volume_is_left_alone(hass, case) -> None:
    soft, calls = await _soft(hass, **case)
    await _say(hass, "processing")
    assert not calls
    soft.async_stop()


async def test_music_on_the_same_speaker_isnt_turned_down(hass) -> None:
    soft, calls = await _soft(hass)
    with patch("custom_components.sentient.delivery.playing_nearby", return_value=[PLAYER]):
        await _say(hass, "processing")
    assert not calls
    soft.async_stop()
