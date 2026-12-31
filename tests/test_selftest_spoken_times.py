"""Times said on the 24-hour clock are graded like any other (31 Dec, live)."""
import pytest

from custom_components.sentient.selftest import spoken_times


@pytest.mark.parametrize(("said", "hour", "minute"), [
    ("The back door was last closed at nineteen ten this evening.", 19, 10),
    ("It closed at twenty one fifteen.", 21, 15),
    ("It closed at nineteen oh five.", 19, 5),
    ("It closed at twenty three o'clock.", 23, 0),
    ("It closed at thirteen forty-five.", 13, 45),
    ("It closed at seven ten this evening.", 19, 10),
    ("It's eight thirteen.", 20, 13),
    ("It's nine twenty-seven.", 21, 27),
    ("It's eight twenty three.", 20, 23),
    ("It's twelve twenty.", 0, 20),
])
def test_spoken_times_after_noon(said, hour, minute):
    assert spoken_times(said) == [hour % 12 * 60 + minute]


@pytest.mark.parametrize("said", ["It's twenty degrees in there.", "It's eighteen point four degrees.",
                                  "There are fifteen lights on."])
def test_ordinary_numbers_are_not_times(said):
    assert spoken_times(said) == []
