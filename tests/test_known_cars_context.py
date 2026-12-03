"""3 Dec: 'Is Jacob's car in the picture?' got 'I do not know what it looks like', and a partly matched drive didn't say which car was left over."""
from custom_components.sentient.drive import _owners, _unmatched, cars_context

CARS = "Jacob: Black Mercedes estate\nSteve: Silver Mercedes estate\nTara: White small Nissan\nPaul: Red hatchback\nTrailer: Blue Tarpaulin"
KNOWN = [(w.strip(), d.strip()) for w, _, d in (line.partition(":") for line in CARS.splitlines())]


def test_a_question_naming_someone_gets_only_their_car():
    line = cars_context({"known_cars": CARS}, "Is Jacob's car in the picture?")
    assert "Jacob: Black Mercedes estate" in line and "Steve" not in line and "Paul" not in line


def test_a_general_car_question_gets_every_saved_car():
    line = cars_context({"known_cars": CARS}, "Is any car on the drive?")
    assert all(name in line for name in ("Jacob", "Steve", "Tara", "Paul"))


def test_other_questions_and_no_saved_cars_send_nothing():
    assert cars_context({"known_cars": CARS}, "Is the rabbit in the pen?") == ""
    assert cars_context({}, "Is Jacob's car in the picture?") == ""


def test_the_vehicle_that_matched_nobody_is_named():
    seen = "red hatchback, black Mercedes estate, silver saloon"
    assert sorted(_owners(3, seen, KNOWN)) == ["Jacob", "Paul"]
    assert _unmatched(3, seen, KNOWN) == ["silver saloon"]
    assert _unmatched(3, "red hatchback", KNOWN) == []  # counts disagree: nothing to point at


async def test_the_voice_is_given_the_saved_cars_when_asked_about_a_car(hass):
    """3 Dec: 'Is Steve's car on the drive?' got 'can't see a car that matches' — the saved cars never reached the voice.

    The drive line was left out of a plain question's prompt, and when the strict local match found no owner
    (the look said 'silver sedan', the saved car is a 'Silver Mercedes estate') nothing told the AI what Steve drives.
    """
    from homeassistant.helpers import llm

    from custom_components.sentient.const import DOMAIN
    from homeassistant.setup import async_setup_component

    from custom_components.sentient.drive import _source
    from custom_components.sentient.focus import current_request
    from tests.test_phase1 import _setup

    assert await async_setup_component(hass, "homeassistant", {})
    entry = await _setup(hass, known_cars=CARS)
    hass.states.async_set("camera.gate", "idle")
    rt = entry.runtime_data
    rt.spots.set("camera.gate", "drive", [0.1, 0.4, 0.6, 0.9])
    rt.drive.state = {"cars": 3, "description": "red hatchback, black Mercedes estate, silver sedan",
                      "checked": "2026-12-03T10:15:00+00:00", "source": _source(rt.drive.spot())}

    async def prompt(asked: str) -> str:
        token = current_request.set(asked)
        try:
            api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(
                platform="t", context=None, language="en", assistant=None, device_id=None))
            return api.api_prompt
        finally:
            current_request.reset(token)

    named = await prompt("Is Steve's car on the drive?")
    assert "Steve: Silver Mercedes estate" in named and "Jacob: Black" not in named
    assert "silver sedan" in named  # the drive line comes with it, to compare against
    assert "compare them with the drive line" in named

    general = await prompt("Whose car is that on the drive?")
    assert all(name in general for name in ("Jacob", "Steve", "Paul"))

    plain = await prompt("Is the rabbit in the pen?")
    assert "Silver Mercedes estate" not in plain and "silver sedan" not in plain


async def test_diagnostics_count_how_the_saved_cars_matched_without_naming_them(hass):
    from custom_components.sentient.diagnostics import _drive
    from custom_components.sentient.drive import _source
    from tests.test_phase1 import _setup

    entry = await _setup(hass, known_cars=CARS)
    rt = entry.runtime_data
    assert _drive(rt) is None  # no drive spot drawn
    hass.states.async_set("camera.gate", "idle")
    rt.spots.set("camera.gate", "drive", [0.1, 0.4, 0.6, 0.9])
    rt.drive.state = {"cars": 3, "description": "red hatchback, black Mercedes estate, silver sedan",
                      "checked": "2026-12-03T10:15:00+00:00", "source": _source(rt.drive.spot())}
    found = _drive(rt)
    assert found["saved_cars"] == 5 and found["vehicles_seen"] == 3
    assert found["matched_to_a_saved_car"] == 2 and found["not_matched"] == 1
    text = str(found)
    assert "Jacob" not in text and "Mercedes" not in text and "silver" not in text
