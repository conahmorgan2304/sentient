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
