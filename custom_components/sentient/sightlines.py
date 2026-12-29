"""What each camera covers, worked out from the 3D house layout: which yard, which doors and gates, which shed.

Somebody seen at the end of the garden didn't get there through the front door, unless there is a way round. The layout
drawn in Settings knows: it says where each camera stands and looks, and where the fences, gates and doors are. Camera
security uses it to leave out a door that can't explain a sighting, and to follow somebody from camera to camera only
where they could have walked. The AI that looks at a picture is told what is in it. No AI here, and no guessing: a camera
that isn't placed, or a yard whose way out isn't known, changes nothing.

The view is the one the 3D house draws (sightOf in sentient-dashboard-house-plan.js), so the two always agree.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
import math
from typing import Any

from .const import CONF_DASHBOARD_HOUSE, CONF_DASHBOARD_HOUSE_PLAN, HOUSE_PARTS

WALL = 2.4  # a storey, in metres: a camera above it looks over the walls
TOUCH = 0.3  # yards closer than this are one open space, if they share at least this much of an edge
BEYOND = 0.35  # this much of a view on no known ground: the camera also watches the street or a neighbour's
RUN = 7.0  # metres a second: nobody is quicker than this from one camera's view to the next
SLACK = 3.0  # seconds a detection can be late
OUTSIDE = "*"  # everywhere that isn't on the plan
_SIDES = {"N": (0, -1), "S": (0, 1), "W": (-1, 0), "E": (1, 0)}


@dataclass(slots=True)
class View:
    """One camera: where it is, what it sees and which spaces that is."""

    x: float
    z: float
    edge: list[tuple[float, float]]
    spaces: set[str] = field(default_factory=set)
    yards: list[str] = field(default_factory=list)
    ways: list[str] = field(default_factory=list)  # names of the doors and gates in view
    sensors: list[str] = field(default_factory=list)  # their contacts
    things: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Way:
    """A door or gate that leads outside: the spaces on its two sides."""

    name: str
    sensor: str | None
    x: float
    z: float
    joins: tuple[str, str]
    gate: bool


def _inside(x: float, z: float, box: list[float], by: float = 0.0) -> bool:
    return box[0] - by <= x <= box[2] + by and box[1] - by <= z <= box[3] + by


def _corners(room: dict[str, Any]) -> list[tuple[float, float]]:
    """A garden's own shape in metres, when it was given one that isn't a rectangle."""
    x0, z0, x1, z1 = room["r"]
    return [(x0 + (x1 - x0) * u, z0 + (z1 - z0) * v) for u, v in room.get("shape") or ()]


def _holds(x: float, z: float, room: dict[str, Any], by: float = 0.0) -> bool:
    if not _inside(x, z, room["r"], by):
        return False
    shape = _corners(room)
    return not shape or any(_in_shape((x + dx * by, z + dz * by), shape) for dx, dz in ((0, 0), *_SIDES.values()))


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def _touch(a: list[float], b: list[float]) -> bool:
    across, along = _overlap(a[0], a[2], b[0], b[2]), _overlap(a[1], a[3], b[1], b[3])
    return min(across, along) > -TOUCH and max(across, along) >= TOUCH


class Sightlines:
    """The outdoor half of one saved layout."""

    def __init__(self, plan: dict[str, Any]) -> None:
        self._rooms = {room["id"]: room for room in plan["rooms"]}
        outdoors = [room for room in plan["rooms"] if room.get("out") and room["f"] == 0]
        self._space: dict[str, str] = {}
        for room in outdoors:  # yards that touch with no gate between them are one open space
            joined = {self._space[other["id"]] for other in outdoors
                      if other["id"] in self._space and _touch(room["r"], other["r"]) and not self._fenced(plan, room, other)}
            self._space[room["id"]] = room["id"]
            for key, space in self._space.items():
                if space in joined:
                    self._space[key] = room["id"]
        self._yards = outdoors
        self._sheds = {item["id"]: item for item in plan["items"] if item["kind"] == "shed" and item["f"] == 0}
        self._items = [item for item in plan["items"] if item.get("name") and item["kind"] != "steps" and item["f"] == 0 and self._yard_at(*self._middle(item["r"]))]
        self.ways = [way for opening in plan["openings"] if (way := self._way(opening))]
        self._walls = self._indoor_walls(plan)
        self.views = {entity: view for entity, place in plan["places"].items()
                      if entity.startswith("camera.") and (view := self._view(place))}

    # --- the ground -------------------------------------------------------------------------------------------------
    @staticmethod
    def _middle(box: list[float]) -> tuple[float, float]:
        return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2

    def _yard_at(self, x: float, z: float, by: float = 0.02) -> dict[str, Any] | None:
        return next((yard for yard in self._yards if _holds(x, z, yard, by)), None)

    @staticmethod
    def _point(room: dict[str, Any], opening: dict[str, Any]) -> tuple[float, float]:
        x0, z0, x1, z1 = room["r"]
        flat, far = opening["side"] in "NS", opening["side"] in "SE"
        m = x0 + (x1 - x0) * opening["at"] if flat else z0 + (z1 - z0) * opening["at"]
        edge = {"N": z0, "S": z1, "W": x0, "E": x1}[opening["side"]]
        shape, met = _corners(room), []
        for p, q in zip(shape, [*shape[1:], *shape[:1]], strict=True):  # in a garden of another shape: its furthest edge that way
            (u, v), (w, y) = (p, q) if flat else (p[::-1], q[::-1])
            if min(u, w) <= m <= max(u, w):
                met += [v, y] if abs(w - u) < 0.001 else [v + (y - v) * (m - u) / (w - u)]
        if met:
            edge = max(met) if far else min(met)
        return (m, edge) if flat else (edge, m)

    def _fenced(self, plan: dict[str, Any], a: dict[str, Any], b: dict[str, Any]) -> bool:
        """A gate drawn between two yards: somebody has to go through it."""
        for opening in plan["openings"]:
            if opening.get("door") and opening["room"] in (a["id"], b["id"]):
                here, there = (a, b) if opening["room"] == a["id"] else (b, a)
                x, z = self._point(here, opening)
                dx, dz = _SIDES[opening["side"]]
                if _holds(x + dx * TOUCH, z + dz * TOUCH, there, 0.02):
                    return True
        return False

    def _way(self, opening: dict[str, Any]) -> Way | None:
        host = self._rooms.get(opening["room"])
        if not opening.get("door") or host is None or host["f"] != 0:
            return None  # a window, a shed's own door, or one upstairs
        x, z = self._point(host, opening)
        dx, dz = _SIDES[opening["side"]]
        out = [x + dx * TOUCH, z + dz * TOUCH]
        if any(not room.get("out") and room["f"] == 0 and room is not host and _inside(*out, room["r"], -0.02) for room in self._rooms.values()):
            if not host.get("out"):
                return None  # from one room to the next
            return Way(opening["name"], opening.get("sensor"), x, z, (self._space[host["id"]], "indoors"), True)
        beyond = self._yard_at(*out)
        far = self._space[beyond["id"]] if beyond else OUTSIDE
        near = self._space[host["id"]] if host.get("out") else "indoors"
        return Way(opening["name"], opening.get("sensor"), x, z, (near, far), bool(host.get("out")))

    # --- the cameras -------------------------------------------------------------------------------------------------
    @staticmethod
    def _indoor_walls(plan: dict[str, Any]) -> list[tuple[bool, float, float, float]]:
        """(runs along x, where, from, to), without the lines between two parts of one open room."""
        rooms = [room for room in plan["rooms"] if not room.get("out") and room["f"] == 0]
        whole = {room["id"]: room.get("of") or room["id"] for room in rooms}
        walls = []
        for room in rooms:
            x0, z0, x1, z1 = room["r"]
            for flat, at, start, end in ((True, z0, x0, x1), (True, z1, x0, x1), (False, x0, z0, z1), (False, x1, z0, z1)):
                pieces = [(start, end)]
                for other in rooms:
                    if other is room or whole[other["id"]] != whole[room["id"]]:
                        continue
                    a0, b0, a1, b1 = other["r"] if flat else (other["r"][1], other["r"][0], other["r"][3], other["r"][2])
                    if min(abs(b0 - at), abs(b1 - at)) < 0.03:
                        pieces = [(s, e) for lo, hi in pieces for s, e in ((lo, min(hi, a0)), (max(lo, a1), hi)) if e - s > 0.04]
                walls += [(flat, at, s, e) for s, e in pieces]
        return walls

    def _reach(self, place: dict[str, Any], x: float, z: float, turn: float) -> tuple[float, float, float]:
        dx, dz, far = math.sin(turn), -math.cos(turn), place["far"]
        if place["h"] <= WALL:
            for flat, at, start, end in self._walls:
                step = dz if flat else dx
                if not step:
                    continue
                t = (at - (z if flat else x)) / step
                m = x + dx * t if flat else z + dz * t
                if 0.12 < t < far and start < m < end:
                    far = t
        return dx, dz, far

    def _view(self, place: dict[str, Any]) -> View | None:
        room = self._rooms.get(place["room"])
        if room is None or room["f"] != 0:
            return None
        x0, z0, x1, z1 = room["r"]
        x, z = x0 + (x1 - x0) * place["p"][0], z0 + (z1 - z0) * place["p"][1]
        turns = _turns(place)
        view = View(x, z, [])
        ground = {}
        total = beyond = 0.0
        for turn in turns:
            if turn is None:  # between what one lens sees and what the other does
                view.edge.append((x, z))
                continue
            dx, dz, far = self._reach(place, x, z, math.radians(turn))
            view.edge.append((x + dx * far, z + dz * far))
            for k in range(1, 11):  # further out a ray stands for more ground
                t = far * (k - 0.5) / 10
                yard = self._yard_at(x + dx * t, z + dz * t)
                total += t
                if yard is not None:
                    ground[yard["id"]] = ground.get(yard["id"], 0) + t
                elif not any(not r.get("out") and r["f"] == 0 and _inside(x + dx * t, z + dz * t, r["r"]) for r in self._rooms.values()):
                    beyond += t
        if not total or not (ground or beyond):
            return None  # it looks at a room
        for yard in self._yards:
            if ground.get(yard["id"], 0) > total * 0.05:
                view.spaces.add(self._space[yard["id"]])
                view.yards.append(yard["name"])
        if beyond > total * BEYOND or not view.spaces:
            view.spaces.add(OUTSIDE)
        for way in self.ways:
            if self._sees(place, x, z, way.x, way.z):
                view.ways.append(way.name)
                if way.sensor:
                    view.sensors.append(way.sensor)
        for item in self._items:
            if self._sees(place, x, z, *self._middle(item["r"])):
                view.things.append(item["name"])
        return view

    def _sees(self, place: dict[str, Any], x: float, z: float, to_x: float, to_z: float) -> bool:
        away = math.hypot(to_x - x, to_z - z)
        if away < 0.3:
            return True  # fixed right beside it
        turn = math.atan2(to_x - x, -(to_z - z))
        return any(abs(_off(math.degrees(turn), aim)) <= wide / 2 + 3 for aim, wide in _lenses(place)) and away <= self._reach(place, x, z, turn)[2] + 0.4

    # --- walking -----------------------------------------------------------------------------------------------------
    def _links(self, opened: Iterable[str]) -> dict[str, set[str]]:
        """Which spaces run into each other without a closed door: a yard with no gate drawn, or one whose gate has no sensor,
        is taken to be open to the street."""
        opened = set(opened)
        links: dict[str, set[str]] = {OUTSIDE: set()}
        gates: dict[str, list[Way]] = {}
        for way in self.ways:
            if way.gate:
                for space in way.joins:
                    gates.setdefault(space, []).append(way)
                if way.sensor is None or way.sensor in opened:
                    links.setdefault(way.joins[0], set()).add(way.joins[1])
                    links.setdefault(way.joins[1], set()).add(way.joins[0])
        for space in set(self._space.values()):
            if not gates.get(space):
                links.setdefault(space, set()).add(OUTSIDE)
                links[OUTSIDE].add(space)
        links.pop("indoors", None)
        return links

    def _within(self, start: set[str], opened: Iterable[str]) -> set[str]:
        links, found, queue = self._links(opened), set(start) - {"indoors"}, list(set(start) - {"indoors"})
        while queue:
            for space in links.get(queue.pop(), ()):
                if space != "indoors" and space not in found:
                    found.add(space)
                    queue.append(space)
        return found

    def explains(self, sensor: str, camera: str, opened: Iterable[str] = ()) -> bool:
        """Could somebody who came through this door or gate be where this camera looks? True when it isn't known.
        *opened*: the other ways that opened about then, so were not shut."""
        view = self.views.get(camera)
        ways = [way for way in self.ways if way.sensor == sensor]
        if view is None or not ways:
            return True
        return any(view.spaces & self._within(set(way.joins), opened) for way in ways)

    def could_walk(self, first: str, then: str, seconds: float, opened: Iterable[str] = ()) -> bool:
        """Could one person have been seen by both? True when it isn't known."""
        a, b = self.views.get(first), self.views.get(then)
        if a is None or b is None or first == then:
            return True
        if not b.spaces & self._within(a.spaces, opened):
            return False
        return self.apart(a, b) <= RUN * (max(0.0, seconds) + SLACK)

    def doorway(self, sensor: str, camera: str) -> str | None:
        """What this contact is to somebody this camera sees: a "door" into the house or a "gate", when it opens straight onto the
        ground in view. None when it doesn't, or when it isn't known."""
        view = self.views.get(camera)
        way = next((way for way in self.ways if way.sensor == sensor and view is not None  # the street is all round the house: it joins nothing
                    and (sensor in view.sensors or view.spaces & set(way.joins) - {OUTSIDE})), None)
        return None if way is None else "door" if "indoors" in way.joins else "gate"

    def nearest(self, sensor: str, cameras: Iterable[str]) -> str | None:
        """Of these cameras, the one whose view comes closest to this door."""
        way = next((way for way in self.ways if way.sensor == sensor), None)
        if way is None:
            return None

        def away(name: str) -> float:
            view = self.views[name]
            shape = [(view.x, view.z), *view.edge]
            return 0.0 if _in_shape((way.x, way.z), shape) else min(_to_line((way.x, way.z), p, q) for p, q in zip(shape, [*shape[1:], shape[0]], strict=True))

        return min((name for name in dict.fromkeys(cameras) if name in self.views), key=away, default=None)

    @staticmethod
    def apart(a: View, b: View) -> float:
        """Metres between the nearest parts of two views, at least."""
        corners = [[(v.x, v.z), *v.edge] for v in (a, b)]
        if any(_in_shape(p, shape) for points, shape in ((corners[0], corners[1]), (corners[1], corners[0])) for p in points):
            return 0.0
        return min(math.dist(p, q) for p in corners[0] for q in corners[1])

    def covers(self, camera: str) -> str:
        """What is in view, in words, for the AI that looks at its picture: "the garden, the back gate and the shed"."""
        view = self.views.get(camera)
        if view is None:
            return ""
        names = list(dict.fromkeys(name.strip() for name in [*view.yards, *view.ways, *view.things] if name.strip()))[:8]
        return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]])) if names else ""


def _off(turn: float, aim: float) -> float:
    return (turn - aim + 180) % 360 - 180


def _lenses(place: dict[str, Any]) -> list[tuple[float, float]]:
    """Which way each lens looks and how wide it sees: one, or two for a camera that puts both in one picture."""
    return [(place["aim"], place["wide"]), *([(place["aim2"], place["wide2"])] if place.get("lenses") else [])]


def _turns(place: dict[str, Any]) -> list[float | None]:
    """The directions a camera sees in, from one side to the other. None: a gap between its two lenses."""
    lenses = _lenses(place)
    if len(lenses) == 1:
        aim, wide = lenses[0]
        rays = max(8, math.ceil(wide / 4))
        return [aim + wide * (i / rays - 0.5) for i in range(rays + 1)]
    seen = [turn for turn in range(0, 360, 4) if any(abs(_off(turn, aim)) <= wide / 2 for aim, wide in lenses)]
    start = next((i for i, turn in enumerate(seen) if (turn - 4) % 360 not in seen), 0)
    turns: list[float | None] = []
    for turn in seen[start:] + seen[:start]:
        if turns and (turn - 4) % 360 != turns[-1]:
            turns.append(None)
        turns.append(turn)
    return turns


def _to_line(point: tuple[float, float], p: tuple[float, float], q: tuple[float, float]) -> float:
    """Metres from a point to the nearest part of the line from p to q."""
    dx, dz = q[0] - p[0], q[1] - p[1]
    long = dx * dx + dz * dz
    along = max(0.0, min(1.0, ((point[0] - p[0]) * dx + (point[1] - p[1]) * dz) / long)) if long else 0.0
    return math.dist(point, (p[0] + dx * along, p[1] + dz * along))


def _in_shape(point: tuple[float, float], shape: list[tuple[float, float]]) -> bool:
    x, z = point
    inside = False
    for (x0, z0), (x1, z1) in zip(shape, [*shape[1:], shape[0]], strict=True):
        if (z0 > z) != (z1 > z) and x < (x1 - x0) * (z - z0) / (z1 - z0) + x0:
            inside = not inside
    return inside


_KEPT: tuple[Any, Sightlines | None] = (None, None)  # worked out once for each layout


def sightlines(options: dict[str, Any]) -> Sightlines | None:
    """The layout's cameras, or None: the 3D house or this part of it is off, or no camera has been placed."""
    global _KEPT
    plan = options.get(CONF_DASHBOARD_HOUSE_PLAN)
    if not plan or not options.get(CONF_DASHBOARD_HOUSE) or options.get(HOUSE_PARTS["paths"], True) is False:
        return None
    if _KEPT[0] is not plan:
        from .dashboard import clean_plan

        try:
            made = Sightlines(clean_plan(plan))
        except (ValueError, TypeError, KeyError, ZeroDivisionError):
            made = None
        _KEPT = (plan, made if made is not None and made.views else None)
    return _KEPT[1]
