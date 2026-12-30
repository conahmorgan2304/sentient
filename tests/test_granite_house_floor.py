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


def test_floor_label_does_not_translate_the_granite_model_name():
    """The literal model name must remain untouched in translated sentences."""
    import json
    from custom_components.sentient.phrases import DIR, compile_dictionary, _one

    for path in DIR.glob("*.json"):
        if path.stem == "en":
            continue
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert "Granite" not in raw, path.name
        assert raw.get("Granite floor"), path.name
        dictionary = compile_dictionary(raw)
        assert _one("Granite", dictionary) is None, path.name
        assert _one("Granite floor", dictionary) == raw["Granite floor"], path.name
