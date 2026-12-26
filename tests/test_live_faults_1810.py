"""Faults seen in a live house in the week to 21 Dec, fixed in 1.81."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.core import Event, HomeAssistant
from homeassistant.util import dt as dt_util
import pytest

from custom_components.sentient.answers import classify
from custom_components.sentient.health import source_name
from custom_components.sentient.rain import Rain
from custom_components.sentient.reliability import needs_evidence
from custom_components.sentient.timeline import Timeline
from tests.test_heating_ownership import BASE, EID, heating, owned  # noqa: F401 - the heating fixture


# ----- rain: nine times in a day about one back door ----------------------------------------------------------------
def _rain(hass, entry_id="one"):
    say = AsyncMock(return_value=SimpleNamespace(spoken=True))
    obj = Rain(hass, {"rain_warnings": True, "briefing_weather": "weather.home"},
               lambda: SimpleNamespace(speech=SimpleNamespace(async_say=say, subject_said=lambda *a: False,
                                                              note_subjects=lambda *a: None)), entry_id)
    obj.async_rain_due = AsyncMock(return_value=True)
    return obj, say


def _door(hass, name, state="on"):
    hass.states.async_set(f"binary_sensor.{name}", state, {"device_class": "door", "friendly_name": name.capitalize()})


async def test_rain_is_said_once_for_an_open_door_even_over_a_restart(hass: HomeAssistant, hass_storage, freezer):
    _door(hass, "back")
    freezer.tick(timedelta(minutes=11))
    first, say = _rain(hass)
    await first.async_start()
    assert (await first.async_check())["said"] and say.await_count == 1
    freezer.tick(timedelta(seconds=5))
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    first.async_stop()
    freezer.tick(timedelta(hours=4))
    again, say = _rain(hass)
    await again.async_start()
    assert (await again.async_check())["skipped"] == "already said" and not say.await_count
    again.async_stop()


async def test_another_opening_or_the_same_one_opened_again_is_worth_a_word(hass: HomeAssistant, freezer):
    _door(hass, "back")
    freezer.tick(timedelta(minutes=11))
    obj, say = _rain(hass)
    await obj.async_check()
    _door(hass, "front")
    assert (await obj.async_check())["skipped"]  # minutes after: they've just been told it's coming
    freezer.tick(timedelta(hours=2))
    assert (await obj.async_check())["said"] and say.await_count == 2
    # only the new one is named (24 Dec: the same window was named three times in a morning)
    assert say.await_args.args[0] == "Rain's on the way in the next hour, and the front is open."
    freezer.tick(timedelta(hours=2))
    assert (await obj.async_check())["skipped"]
    _door(hass, "back", "off")
    obj.open_now()
    _door(hass, "back")
    freezer.tick(timedelta(minutes=11))
    assert (await obj.async_check())["said"] and say.await_count == 3
    freezer.tick(timedelta(hours=13))
    assert (await obj.async_check())["said"]  # half a day on


# ----- heating: "off" for 3.6 seconds during a battery change -------------------------------------------------------
async def test_a_thermostat_restarting_keeps_its_time_limit(heating, freezer):  # noqa: F811
    boost = await owned(heating)
    hass = heating.hass
    kept = hass.states.get(EID)
    hass.states.async_set(EID, "off", kept.attributes)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=4))
    hass.states.async_set(EID, kept.state, kept.attributes)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=10))
    assert heating._observe(EID, boost, hass.states.get(EID), dt_util.utcnow()) and heating._boosted[EID] is boost


async def test_switched_off_by_hand_still_ends_the_time_limit(heating, freezer):  # noqa: F811
    boost = await owned(heating)
    hass = heating.hass
    hass.states.async_set(EID, "off", hass.states.get(EID).attributes)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=2, seconds=1))
    assert not heating._observe(EID, boost, hass.states.get(EID), dt_util.utcnow()) and EID not in heating._boosted


# ----- a yes with half a conversation in the middle -----------------------------------------------------------------
@pytest.mark.parametrize(("said", "want"), [
    ("Yeah. Yes, please. So it was like, Oh my God, what's up? And then she went and it was like cooker. Yes, please.", "yes"),
    ("Yes please. So it was like oh my god and then turn the kitchen light off as well for me love. Yes please.", None),
    ("Yes please. So it was like oh my god and then it went up to 24 or something like that you see. Yes please.", None),
    ("Yes please. So it was like oh my god and I said I'm not going to do that with her again. Yes please.", None),
])
def test_a_long_noisy_yes(said, want):
    assert classify(said, asked="It's 18 degrees in here. Shall I turn it up to 20?") == want


# ----- the voice check: what counts as a question about the past ----------------------------------------------------
@pytest.mark.parametrize(("asked", "want"), [
    ("What was the rabbits names?", False),
    ("I was morphing, uh, upgrades for you… What?", False),
    ("Did you back that off is completed?", False),
    ("Can you tell me about the weather today?", False),
    ("Have you updated the information about the rabbits?", False),
    ("Has anyone been to the door today?", True),
    ("Did it rain this morning?", True),
    ("The gate opened a minute ago. Who was it?", True),
    ("When did the heating go off?", True),
    ("What was the weather like yesterday?", True),
])
def test_questions_that_need_looking_up(asked, want):
    assert needs_evidence(asked) is want


# ----- one outage, one line -----------------------------------------------------------------------------------------
def test_an_account_email_is_never_an_integrations_name():
    entry = lambda title: SimpleNamespace(title=title, domain="alexa_media")  # noqa: E731
    assert source_name(entry("someone@example.com - amazon.co.uk")) == "Alexa Media"
    assert source_name(entry("")) == "Alexa Media" and source_name(entry("Frigate")) == "Frigate"


async def test_an_outage_is_one_line_each_way(hass: HomeAssistant):
    line = Timeline(hass, "one")
    line._problems = {}

    def health(problems, groups=None):
        with patch.object(line, "_starting", return_value=False):
            line._health(Event("x", {"problems": problems, "groups": groups or {}}))

    names = [f"offline:Echo {i}" for i in range(16)]
    gone = {n: f"{n.split(':')[1]} is offline" for n in names}
    health({**gone, "offline:Lamp": "Lamp is offline"}, dict.fromkeys(names, "Alexa Media"))
    assert sorted(i["text"] for i in line.items) == [
        "16 Alexa Media devices dropped together — probably Alexa Media or the network, not each device", "Lamp is offline"]
    line.items.clear()
    health({"offline:Lamp": "Lamp is offline"})
    assert [i["text"] for i in line.items] == ["16 Alexa Media devices are back to normal"]
    line.items.clear()
    health({})
    assert [i["text"] for i in line.items] == ["Lamp is back to normal"]
