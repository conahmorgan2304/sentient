"""Faults from the 26 December check of a live house: old news, players that are only off, a short timeline, and marks."""
from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.reflection import REQUESTED
from custom_components.sentient.reliability import needs_evidence
from custom_components.sentient.timeline import KEEP_LIGHTS, Timeline
from tests.test_selfcheck import _setup
from tests.test_zone_visits import ZONE, _ai, _flip, _house


@pytest.mark.parametrize("minutes,kept", [(4, 15), (90, 120)])
async def test_an_unheard_finish_is_kept_only_while_it_is_news(hass: HomeAssistant, freezer, minutes, kept) -> None:
    """A boiled kettle was announced most of an hour late."""
    entry = await _setup(hass)
    rt = entry.runtime_data
    rt.speech.guest_mode = False
    now = dt_util.utcnow()
    hass.states.async_set("sensor.kettle", "idle", {"friendly_name": "Kettle"})
    rt.appliances.running["sensor.kettle"] = (now - timedelta(minutes=minutes)).isoformat()
    rt.appliances._finish("sensor.kettle", now)
    rt.followyou.unheard("Kettle's finished.", "normal", "appliance:finished", None)
    item = next(q for q in rt.followyou.queue if q["text"] == "Kettle's finished.")
    assert dt_util.parse_datetime(item["expires"]) - now == timedelta(minutes=kept)


@pytest.mark.parametrize("platform,domain,used,fault", [
    ("music_assistant", "media_player", False, False),
    ("music_assistant", "media_player", True, True),  # Sentient speaks through it: it matters
    ("alexa_media", "media_player", False, True),
    ("music_assistant", "switch", False, True),
])
async def test_a_player_that_is_only_switched_off_is_not_a_fault(hass: HomeAssistant, freezer, platform, domain, used, fault) -> None:
    other = MockConfigEntry(domain="test")
    other.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=other.entry_id, identifiers={("test", "x")}, name="Old speaker")
    entity = er.async_get(hass).async_get_or_create(domain, platform, "x", config_entry=other, device_id=device.id).entity_id
    entry = await _setup(hass)
    rt = entry.runtime_data
    hass.states.async_set(entity, "off")
    if used:
        rt.speech.options["speakers"] = [entity]
    hass.states.async_set(entity, "unavailable")
    freezer.tick(timedelta(hours=3))
    rt.health.async_check()
    await hass.async_block_till_done()
    rt.health.async_check()
    assert any(i["kind"] == "offline" and i["name"] == "Old speaker" for i in rt.health.issues) is fault


async def test_motion_lights_do_not_push_everything_else_out(hass: HomeAssistant, freezer) -> None:
    timeline = Timeline(hass, "x")
    timeline.add("said", "The first thing", deliveries=[{"status": "spoken"}], why="asked", evidence_detail="long")
    for n in range(KEEP_LIGHTS + 300):
        timeline.add("light", f"Hall: on {n}")
    assert timeline.items[-1]["text"] == "The first thing" and len(timeline.items) == KEEP_LIGHTS + 1
    assert timeline.items[0]["text"] == f"Hall: on {KEEP_LIGHTS + 299}"
    for n in range(1000):
        timeline.add("noticed", f"Thing {n}")
    assert timeline.items[-1]["text"] == "The first thing"  # a week or so, not a day and a half
    timeline._prune_announcement_routes()
    assert "deliveries" in timeline.items[-1]
    freezer.tick(timedelta(days=4))
    timeline._prune_announcement_routes()
    assert timeline.items[-1]["why"] == "asked" and not {"deliveries", "evidence_detail"} & timeline.items[-1].keys()


async def test_a_blinking_person_sensor_is_one_visit(hass: HomeAssistant, freezer) -> None:
    """One caller was logged three times in two seconds."""
    entry = await _house(hass)
    calls = _ai(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    for state in ("on", "off", "on", "off", "on"):
        await _flip(hass, ZONE, state)
        freezer.tick(0.5)
    assert len(entry.runtime_data.visitors.log) == 1 and len(calls) == 1 and len(said) == 1
    await _flip(hass, ZONE, "off")
    freezer.tick(60)
    await _flip(hass, ZONE, "on")  # someone else, a minute later
    assert len(entry.runtime_data.visitors.log) == 2


async def test_a_briefing_that_named_the_window_counts_as_the_rain_warning(hass: HomeAssistant) -> None:
    """The same window in the rain, named in the briefing and then twice more that morning."""
    entry = await _setup(hass, rain_warnings=True)
    rt = entry.runtime_data
    for name in ("Bedroom window", "Kitchen window"):
        hass.states.async_set(f"binary_sensor.{name.split()[0].lower()}", "on", {"friendly_name": name, "device_class": "window"})
    hass.bus.async_fire("sentient_spoke", {"message": "Morning. Rain's due by nine, and the bedroom window is open.", "source": "briefing"})
    await hass.async_block_till_done()
    assert set(rt.rain.said) == {"binary_sensor.bedroom"} and rt.speech.subject_said("rain", timedelta(hours=1))
    hass.bus.async_fire("sentient_spoke", {"message": "The kitchen window is open.", "source": "notice"})
    await hass.async_block_till_done()
    assert "binary_sensor.kitchen" not in rt.rain.said  # nothing about rain in that


@pytest.mark.parametrize("asked,house", [
    ("What happened at the end of the first superhero film?", False),
    ("Who directed that movie with the talking bear?", False),
    ("When was the prime minister born?", False),
    ("Can you guess who was speaking?", False),
    ("What film did we watch last night?", True),
    ("Was the TV series recording on in the living room?", True),
    ("Who was at the door this morning?", True),
    ("Did the washing machine finish earlier?", True),
])
def test_only_questions_about_the_house_need_its_records(asked, house) -> None:
    assert needs_evidence(asked) is house


@pytest.mark.parametrize("text,dull", [
    ("'Turn everything off' was requested last night.", True),
    ("You asked for the lights to go off at ten yesterday.", True),
    ("The washing machine finished late last night and still needs emptying.", False),
    ("The landing has been two degrees colder than usual since yesterday.", False),
])
def test_repeating_a_request_is_not_a_thought(text, dull) -> None:
    assert bool(REQUESTED.search(text)) is dull
