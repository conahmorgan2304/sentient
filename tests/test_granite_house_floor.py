"""The new interior stone finish is saved without changing existing layouts."""
from copy import deepcopy

import pytest

from custom_components.sentient.dashboard import clean_plan


def test_granite_is_an_indoor_floor_finish_and_retains_its_colour():
    original = {"floors": [{"id": "f", "name": "Ground"}],
                "rooms": [{"id": "room", "name": "Kitchen", "f": 0, "r": [0, 0, 4, 3], "kind": "kitchen"}],
                "openings": [], "stairs": [], "items": [], "places": {}}
    expected = clean_plan(original)
    candidate = deepcopy(expected)
    candidate["rooms"][0]["floor"] = {"is": "granite", "colour": "#303234"}
    assert clean_plan(candidate) == candidate
    assert clean_plan(original) == expected
    candidate["rooms"][0]["floor"]["colour"] = "invalid"
    with pytest.raises(ValueError):
        clean_plan(candidate)
