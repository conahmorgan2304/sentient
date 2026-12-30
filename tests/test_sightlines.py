"""What each camera covers, from the layout: the ways into its view, and who could have walked from one to the next."""

import pytest

from custom_components.sentient.const import CONF_DASHBOARD_HOUSE, CONF_DASHBOARD_HOUSE_PLAN, HOUSE_PARTS
from custom_components.sentient.dashboard import clean_plan
from custom_components.sentient.sightlines import Sightlines, sightlines


def layout(**more):
    """A house 6 m deep: a front yard open to the street, a long back garden with a gate at its far end and a shed."""
    plan = {
        "floors": [{"id": "g", "name": "Ground"}],
        "rooms": [
            {"id": "hall", "name": "Hall", "f": 0, "r": [0, 0, 6, 3], "kind": "plain"},
            {"id": "cook", "name": "Kitchen", "f": 0, "r": [0, 3, 6, 6], "kind": "kitchen"},
            {"id": "front", "name": "Front yard", "f": 0, "r": [0, -4, 6, 0], "kind": "garden", "out": 1},
            {"id": "back", "name": "Garden", "f": 0, "r": [0, 6, 6, 26], "kind": "garden", "out": 1},
        ],
        "openings": [
            {"id": "o1", "name": "Front door", "room": "hall", "side": "N", "at": .5, "w": 1, "door": 1, "sensor": "binary_sensor.front"},
            {"id": "o2", "name": "Back door", "room": "cook", "side": "S", "at": .5, "w": 1, "door": 1, "sensor": "binary_sensor.back"},
            {"id": "o3", "name": "Gate", "room": "back", "side": "S", "at": .5, "w": 1, "door": 1, "sensor": "binary_sensor.gate"},
            {"id": "o4", "name": "Kitchen door", "room": "cook", "side": "N", "at": .5, "w": 1, "door": 1, "inner": 1, "sensor": "binary_sensor.inner"},
        ],
        "stairs": [], "items": [{"id": "s", "name": "Shed", "kind": "shed", "f": 0, "r": [0, 20, 2, 22]}],
        "places": {
            "camera.front": {"room": "front", "p": [.5, .98], "aim": 0, "h": 2, "wide": 100, "far": 3.5},
            "camera.patio": {"room": "back", "p": [.5, .01], "aim": 180, "h": 2, "wide": 80, "far": 6},
            "camera.gate": {"room": "back", "p": [.5, .5], "aim": 180, "h": 2, "wide": 60, "far": 11},
        },
    }
    plan.update(more)
    return clean_plan(plan)


def test_each_camera_knows_its_yard_doors_and_things() -> None:
    lines = Sightlines(layout())
    front, patio, gate = (lines.views[f"camera.{name}"] for name in ("front", "patio", "gate"))
    assert (front.yards, front.ways) == (["Front yard"], ["Front door"]), "a doorbell beside its door"
    assert (patio.yards, patio.ways, patio.things) == (["Garden"], ["Back door"], [])
    assert (gate.ways, gate.sensors, gate.things) == (["Gate"], ["binary_sensor.gate"], ["Shed"])
    assert lines.covers("camera.gate") == "Garden, Gate and Shed"
    assert lines.covers("camera.unplaced") == ""
    assert [way.name for way in lines.ways] == ["Front door", "Back door", "Gate"], "a door between two rooms leads nowhere outside"


def test_a_garden_is_covered_as_it_is_really_shaped() -> None:
    plan = layout()
    # the garden narrows to the west, so the corner in the east at its far end is the neighbour's, and its gate stands in the slanting fence
    plan["rooms"][3]["shape"] = [[0, 0], [1, 0], [.5, 1], [0, 1]]
    plan["openings"][2].update(side="E", at=.8)
    lines = Sightlines(clean_plan(plan))
    gate = lines.views["camera.gate"]
    assert (gate.yards, gate.ways) == (["Garden"], ["Gate"])
    far_east = {"room": "back", "p": [.98, .9], "aim": 180, "h": 2, "wide": 40, "far": 1.5}
    assert Sightlines(clean_plan({**plan, "places": {"camera.over": far_east}})).views["camera.over"].yards == []


def test_a_lower_part_of_a_garden_is_still_that_garden() -> None:
    plan = layout()
    plan["rooms"].append({"id": "low", "name": "Garden", "f": 0, "r": [0, 14, 6, 26], "kind": "garden", "out": 1, "of": "back", "up": -.5})
    plan["items"].append({"id": "st", "name": "Steps", "kind": "steps", "f": 0, "r": [3, 14, 4, 14.8]})
    lines = Sightlines(clean_plan(plan))
    assert lines.covers("camera.gate") == "Garden, Gate and Shed", "named once, and steps are not something to look out for"
    assert lines.explains("binary_sensor.gate", "camera.patio"), "down the steps is not another garden"
    plan["openings"][2]["room"] = "low"  # a gate put in the fence of the lower part
    lines = Sightlines(clean_plan(plan))
    assert lines.covers("camera.gate") == "Garden, Gate and Shed"
    assert lines.explains("binary_sensor.gate", "camera.patio")
    assert not lines.explains("binary_sensor.front", "camera.patio")


def test_a_door_explains_only_somebody_it_could_have_let_in() -> None:
    lines = Sightlines(layout())
    assert lines.explains("binary_sensor.back", "camera.patio")
    assert lines.explains("binary_sensor.gate", "camera.patio")
    assert not lines.explains("binary_sensor.front", "camera.patio"), "the gate was shut, so nobody went round"
    assert lines.explains("binary_sensor.front", "camera.patio", {"binary_sensor.gate"}), "out at the front and round by the gate"
    assert lines.explains("binary_sensor.front", "camera.front")
    assert lines.explains("binary_sensor.front", "camera.unplaced") and lines.explains("binary_sensor.unknown", "camera.patio")


def test_a_gate_without_a_sensor_or_a_yard_without_a_gate_may_be_open() -> None:
    openings = layout()["openings"]
    bare = [{key: value for key, value in row.items() if key != "sensor"} if row["name"] == "Gate" else row for row in openings]
    assert Sightlines(layout(openings=bare)).explains("binary_sensor.front", "camera.patio")
    assert Sightlines(layout(openings=[row for row in openings if row["name"] != "Gate"])).explains("binary_sensor.front", "camera.patio")


def test_nobody_is_followed_through_a_house_or_faster_than_they_can_run() -> None:
    lines = Sightlines(layout())
    assert lines.could_walk("camera.patio", "camera.gate", 5)
    assert not lines.could_walk("camera.front", "camera.patio", 60), "the house and a shut gate are in between"
    assert lines.could_walk("camera.front", "camera.patio", 60, {"binary_sensor.gate"})
    assert lines.could_walk("camera.front", "camera.unplaced", 0)
    longer = layout()
    longer["rooms"][3]["r"] = [0, 6, 6, 90]
    longer["places"]["camera.gate"]["p"] = [.5, .95]
    assert not Sightlines(longer).could_walk("camera.patio", "camera.gate", 4)
    assert Sightlines(longer).could_walk("camera.patio", "camera.gate", 60)


@pytest.mark.parametrize("change", [
    {CONF_DASHBOARD_HOUSE: False}, {HOUSE_PARTS["paths"]: False}, {CONF_DASHBOARD_HOUSE_PLAN: None},
    {CONF_DASHBOARD_HOUSE_PLAN: layout(places={})}, {CONF_DASHBOARD_HOUSE_PLAN: {"rooms": "broken"}},
])
def test_it_is_used_only_when_switched_on_with_a_camera_placed(change) -> None:
    options = {CONF_DASHBOARD_HOUSE: True, CONF_DASHBOARD_HOUSE_PLAN: layout()}
    assert sightlines(options) is not None
    assert sightlines(options) is sightlines(dict(options)), "worked out once"
    assert sightlines({**options, **change}) is None


def test_what_a_door_is_to_somebody_a_camera_sees() -> None:
    lines = Sightlines(layout())
    assert [lines.doorway(f"binary_sensor.{name}", "camera.patio") for name in ("back", "gate", "front", "inner", "unknown")] == ["door", "gate", None, None, None]
    assert lines.doorway("binary_sensor.front", "camera.front") == "door" and lines.doorway("binary_sensor.back", "camera.nowhere") is None
    assert lines.nearest("binary_sensor.back", ["camera.gate", "camera.patio"]) == "camera.patio"
    assert lines.nearest("binary_sensor.gate", ["camera.patio", "camera.gate"]) == "camera.gate"
    assert lines.nearest("binary_sensor.unknown", ["camera.gate"]) is None


def test_a_camera_with_two_lenses_covers_what_either_sees() -> None:
    both = {"room": "back", "p": [.5, .5], "aim": 180, "h": 2, "wide": 60, "far": 11, "lenses": "above", "aim2": 0, "wide2": 60, "tilt2": 40}
    one = Sightlines(layout()).views["camera.gate"]
    two = Sightlines(layout(places={"camera.gate": both})).views["camera.gate"]
    assert (one.ways, two.ways) == (["Gate"], ["Back door", "Gate"])
    assert two.edge.count((two.x, two.z)) == 1, "nothing between the two is seen"
    # two that look the same way, or all round, are one stretch without a gap
    joined = Sightlines(layout(places={"camera.gate": {**both, "aim2": 230}})).views["camera.gate"]
    assert (joined.x, joined.z) not in joined.edge
    assert Sightlines(layout(places={"camera.gate": {**both, "wide": 180, "wide2": 180}})).views["camera.gate"].ways == ["Back door", "Gate"]


def test_joined_indoor_sections_keep_outer_door_and_camera_geometry() -> None:
    original = layout()
    room = original["rooms"][0]
    original["places"]["camera.room"] = {"room": "hall", "p": [.75, .5], "aim": 270, "h": 2, "wide": 40, "far": 6}
    before = Sightlines(clean_plan(original))
    # As the editor would split around the centred front door: keep the door on
    # the first part and move the camera to the second part at its original point.
    room["r"] = [0, 0, 4, 3]
    original["rooms"].append({"id": "hallpart", "name": "Hall", "f": 0, "r": [4, 0, 6, 3], "kind": "none", "of": "hall"})
    original["openings"][0]["at"] = .75
    original["places"]["camera.room"].update(room="hallpart", p=[.25, .5])
    after = Sightlines(clean_plan(original))
    assert after.ways == before.ways
    assert not any(not flat and pos == 4 for flat, pos, _, _ in after._walls)
    place = original["places"]["camera.room"]
    from math import radians
    assert after._reach(place, 4.5, 1.5, radians(270)) == before._reach(place, 4.5, 1.5, radians(270))


def test_precisely_positioned_door_keeps_contact_and_correct_world_point() -> None:
    plan = layout()
    plan["rooms"][0]["r"] = [0, 0, 4, 3]
    plan["rooms"].append({"id": "hallpart", "name": "Hall", "f": 0, "r": [4, 0, 6, 3], "kind": "none", "of": "hall"})
    # From the room wall's left-hand end the opening's centre is now 2.4 m.
    plan["openings"][0]["at"] = .6
    lines = Sightlines(clean_plan(plan))
    door = next(way for way in lines.ways if way.sensor == "binary_sensor.front")
    assert (door.x, door.z) == (2.4, 0)
    assert sum(way.sensor == "binary_sensor.front" for way in lines.ways) == 1
    assert not any(not flat and at == 4 and start < 3 and end > 0 for flat, at, start, end in lines._walls)
