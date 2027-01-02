"""Settings and sidebar registration for the standalone Sentient Dashboard."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_DASHBOARD,
    CONF_DASHBOARD_ALARM,
    CONF_DASHBOARD_ROOM_TEMPERATURES,
    CONF_DASHBOARD_CAMERAS,
    CONF_DASHBOARD_TALK,
    CONF_DASHBOARD_GROUPS,
    CONF_DASHBOARD_HOUSE,
    CONF_DASHBOARD_HOUSE_CAMERAS,
    CONF_DASHBOARD_HOUSE_GROUND,
    CONF_DASHBOARD_HOUSE_POWER,
    CONF_DASHBOARD_HOUSE_REPLAY,
    CONF_DASHBOARD_HOUSE_SUN,
    CONF_DASHBOARD_HOUSE_SOLID,
    HOUSE_PARTS,
    CONF_DASHBOARD_HOUSE_WORKING,
    CONF_DASHBOARD_HOUSE_PLAN,
    CONF_DASHBOARD_TILES,
    CONF_OUTDOOR_AREAS,
    CONF_PAGE_ADMIN_ONLY,
    DEFAULT_DASHBOARD_CAMERAS,
    DOMAIN,
)

URL_PATH = "sentient-dashboard"
PANEL_OWNER = "dashboard_panel_owner"
CHANGE_EVENT = "sentient_dashboard_settings_changed"
GROUP_DOMAINS = {
    "lights": {"light"},
    "devices": {"switch", "fan", "vacuum", "water_heater", "cover"},
}

# The tiles around the orb. The built-in ones can be hidden, renamed, re-ordered and given another icon; the
# Kitchen one can also be pointed at a differently named room. A room tile follows a Home Assistant area; a device
# tile follows a list of chosen entities.
BUILTIN_TILES = ("security", "cameras", "climate", "kitchen", "weather", "devices", "lights", "ai")
TILE_TYPES = ("builtin", "area", "entities")
MAX_TILES = 9  # the hologram has nine rings, one for each tile; a tenth would also overlap its neighbours
MAX_TILE_ENTITIES = 60
TILE_NAME_LENGTH = 24
_TILE_ID = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
_ICON = re.compile(r"^mdi:[a-z0-9]+(?:-[a-z0-9]+)*$")

_ENTITY_SETTINGS = {
    "speakers": {"assist_satellite", "media_player"},
    "default_speaker": {"assist_satellite", "media_player"},
    "media_speakers": {"media_player"},
    "door_camera": {"camera"},
    "drive_camera": {"camera"},
    "clip_cameras": {"camera"},
    "ignore_cameras": {"camera"},
    "camera_security_entries": {"binary_sensor"},
    "perimeter_ignore": {"binary_sensor"},
    "camera_security_sensors": {"binary_sensor"},
    "camera_security_inside": {"binary_sensor"},
    "heating_entities": {"climate"},
    "air_sensors": {"sensor"},
    CONF_DASHBOARD_ROOM_TEMPERATURES: {"sensor"},
    "briefing_weather": {"weather"},
    "appliances": {"switch", "fan", "vacuum", "sensor", "water_heater"},
    CONF_DASHBOARD_ALARM: {"alarm_control_panel"},
    CONF_DASHBOARD_TALK: {"script", "button", "automation", "scene"},
}


def group_revision(groups: list | dict | None) -> str:
    """Distinguish auto-discovery from an intentionally empty set of groups."""
    payload = json.dumps(groups, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def validate_groups(section: str, groups: list[dict[str, Any]]) -> None:
    """Check that each entity belongs in the section and occurs only once."""
    domains = GROUP_DOMAINS[section]
    seen: set[str] = set()
    for group in groups:
        for entity_id in group["entities"]:
            if entity_id.partition(".")[0] not in domains:
                raise ValueError("Choose entities that belong in this section.")
            if entity_id in seen:
                raise ValueError("A device can only appear once in this section.")
            seen.add(entity_id)


def validate_tiles(tiles: list[dict[str, Any]]) -> None:
    """Check a saved tile list: how many, who is who, and that each tile has what its type needs."""
    if not 1 <= len(tiles) <= MAX_TILES:
        raise ValueError(f"Choose between 1 and {MAX_TILES} tiles.")
    seen: set[str] = set()
    for tile in tiles:
        tile_id, kind = tile["id"], tile.get("type", "builtin")
        if tile_id in seen:
            raise ValueError("Each tile needs its own id.")
        seen.add(tile_id)
        if kind == "builtin":
            if tile_id not in BUILTIN_TILES:
                raise ValueError("That is not one of the built-in tiles.")
            if tile.get("area") and tile_id != "kitchen":
                raise ValueError("Only the Kitchen tile can be pointed at another room.")
        else:
            if tile_id in BUILTIN_TILES or not _TILE_ID.match(tile_id):
                raise ValueError("Give each new tile its own id.")
            if not tile.get("title"):
                raise ValueError("Give each tile a name.")
            if kind == "area" and not tile.get("area"):
                raise ValueError("Choose a room for each room tile.")
            if kind == "entities" and not tile.get("entities"):
                raise ValueError("Choose at least one device for each device tile.")
        if kind != "entities" and tile.get("entities"):
            raise ValueError("Only a device tile takes a list of devices.")
        if kind == "entities" and tile.get("area"):
            raise ValueError("A device tile does not take a room.")
        if tile.get("icon") and not _ICON.match(tile["icon"]):
            raise ValueError("That icon name is not valid.")


# ----- the house view's layout ---------------------------------------------------------
ROOM_KINDS = ("kitchen", "dining", "living", "bedroom", "kids", "bath", "study", "none", "well", "plain", "garden")
STEPS = ("curved", "diagonal")  # a flight of garden steps that isn't straight
RAILS = ("left", "right", "both")  # on which side of it, going up, there is a handrail
ITEM_KINDS = ("shed", "round", "pond", "box", "steps", "pool")
FURNITURE = (  # as drawn by sentient-dashboard-house-furniture.js
    "sofa", "corner", "armchair", "low", "tv", "bookcase", "cabinet", "table", "chair", "worktop", "sink", "cooker", "fridge",
    "washer", "bed", "bunk", "bedside", "wardrobe", "drawers", "desk", "bath", "shower", "basin", "toilet", "radiator", "rug", "plant",
    "kettle", "coffee", "microwave", "toaster", "purifier", "diffuser", "fan", "heater", "floorlamp", "tablelamp", "speaker", "vacuum", "tree",
    # the machines and the garden's own, in sentient-dashboard-house-machines.js
    "dishwasher", "oven", "hood", "mixer", "winecooler", "fireplace", "stove", "boiler", "aircon", "dehumidifier", "hoover", "console", "cinema",
    "panel", "rack", "battery", "softener", "smoke", "leak", "gardenlight", "mower", "solar", "car", "motorbike", "bicycle", "pergola", "veg",
    "woodfence", "picket", "gardenbench", "hutch", "footstool", "cot", "stonewall", "flowerplanter", "wheeliebin", "trampoline", "gardenswing", "shoerack", "coatstand", "laundrybasket", "kitchenbin",
    "metalrail", "hedge", "greenhouse", "picnictable", "barbecue", "rotaryline", "sunlounger", "waterbutt", "cattree", "officechair",
    "gardentree", "parasol", "gardenstorage", "compostbin", "wheelbarrow", "trellisarch", "littertray", "dressingtable",
    "birdbath", "birdtable", "hosereel", "gardenslide", "clothesairer", "uprightpiano",
    "sidetable", "aquarium", "standingmirror", "workbench", "toolchest", "raisedplanter", "rabbitrun", "dogkennel", "sandpit", "gardenfountain", "electricmeter", "watermeter", "printer", "router", "walltablet", "wallspeaker", "weatherstation", "mailbox", "shrub")
# Model-only colours of decorative outdoor pieces; not switches or light sources.
_PAINTABLE_OUTDOOR = {
    "woodfence", "picket", "metalrail", "stonewall", "gardenbench", "hutch", "flowerplanter",
    "picnictable", "pergola", "gardenstorage", "trellisarch", "parasol", "sunlounger", "gardenswing",
    "shed", "box", "wheeliebin", "compostbin", "birdtable", "birdbath",
    "raisedplanter", "rabbitrun", "dogkennel", "sandpit",
}
# Indoor colour is only a decorative model-body override; the renderer keeps
# appliance screens, knobs, handles, metal/glass trim and working indicators.
_PAINTABLE_INDOOR = {
    "sofa", "corner", "armchair", "footstool", "officechair", "low", "tv", "bookcase", "cabinet", "table", "chair",
    "worktop", "sink", "cooker", "fridge", "washer", "bed", "bunk", "bedside", "wardrobe", "drawers", "desk", "cot",
    "bath", "shower", "basin", "toilet", "radiator", "rug", "plant", "kettle", "coffee", "microwave", "toaster",
    "purifier", "diffuser", "fan", "heater", "speaker", "vacuum", "kitchenbin", "shoerack", "coatstand", "laundrybasket",
    "cattree", "littertray", "uprightpiano", "dressingtable", "dishwasher", "oven", "hood", "mixer", "winecooler",
    "fireplace", "stove", "boiler", "aircon", "dehumidifier", "hoover", "console", "sidetable", "aquarium",
    "standingmirror", "workbench", "toolchest",
}
_DECORATIVE_FENCE_HEIGHTS = {"woodfence": 1.5, "picket": .84, "metalrail": 1.24, "stonewall": .89, "hedge": 1.16, "gardentree": 1.99, "shrub": .8}
FLOORS = ("boards", "herringbone", "tiles", "checks", "hexagons", "carpet", "stripes", "marble", "granite", "plain", "photo")  # what a room's floor can be
WALLS = ("plain", "stripes", "bricks", "panels", "tiles", "dots", "photo", "twotone", "checkerborder", "woodborder", "metalstripes", "gaming")
_WALL_ACCENTS = {"twotone", "checkerborder", "woodborder", "metalstripes", "gaming"}
GROUND = ("grass", "paving", "blocks", "decking", "gravel", "asphalt", "soil", "photo")  # what a garden's ground can be
ROOFS = ("gable", "flat")  # the shapes one of a layout's own roofs can take
OUTSIDE = ("plain", "bricks", "stone", "boards")  # what the outside walls can be made of
BLINDS = ("roller", "venetian", "vertical", "roman", "curtains", "shutters")  # what can hang at a window or a glass door
DOORS = ("french", "sliding", "garage")  # an outside door that isn't a plain one
_PLAN_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_PLACE = re.compile(r"^(?:light|switch|fan|camera)\.[a-z0-9_]+$")
# what a piece of furniture works with (a television, the washing machine's sensor), what turns it on when it can't do so
# itself, and what can be left out of the house: its lights, devices and cameras, and what it measures power with
_DEVICE = re.compile(r"^(?:media_player|switch|fan|light|climate|humidifier|water_heater|vacuum|sensor|binary_sensor|input_boolean|lawn_mower|valve)\.[a-z0-9_]+$")
_COLOUR = re.compile(r"^#[0-9a-f]{6}$")
_PHOTO = re.compile(r"^[0-9a-f]{32}$")  # a picture kept by Home Assistant's own image store
_START = re.compile(r"^(?:switch|fan|light|input_boolean|script|scene|button|input_button)\.[a-z0-9_]+$")
_HIDE = re.compile(r"^(?:light|switch|fan|cover|lawn_mower|water_heater|camera|sensor|media_player|climate|humidifier|vacuum|input_boolean)\.[a-z0-9_]+$")
_SIGHT = {"aim": (0, 360), "h": (0, 20), "wide": (10, 360), "far": (0.5, 60)}
_SECOND = {"aim2": (0, 360), "wide2": (10, 360), "tilt2": (0, 90)}  # the other lens, of a camera that puts two in one picture
_SENSOR = re.compile(r"^binary_sensor\.[a-z0-9_]+$")
_COVER = re.compile(r"^cover\.[a-z0-9_]+$")
_PLAN_LIMITS = {"floors": 4, "rooms": 60, "openings": 120, "stairs": 8, "items": 400, "roofs": 24}
_PLAN_METRES = 200  # nothing in a home is drawn further out than this
_THINNEST_PIECE = 0.02  # what hangs flat on a wall (a wall tablet is 45 mm deep) is thinner than any room or flight of stairs


MAX_CORNERS = 24


def _valid_outline(points: list[list[float]]) -> bool:
    """Same normalised geometry checks as the editor: a single non-crossing, non-retraced polygon."""
    epsilon = 1e-8
    count = len(points)

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on(a, b, c):
        return abs(cross(a, b, c)) <= epsilon and all(
            min(a[k], b[k]) - epsilon <= c[k] <= max(a[k], b[k]) + epsilon for k in range(2))

    def opposite(u, v):
        return u > epsilon and v < -epsilon or u < -epsilon and v > epsilon

    def meets(a, b, c, d):
        return (opposite(cross(a, b, c), cross(a, b, d)) and opposite(cross(c, d, a), cross(c, d, b))
                or on(a, b, c) or on(a, b, d) or on(c, d, a) or on(c, d, b))

    area = 0.0
    for i, a in enumerate(points):
        b, c = points[(i + 1) % count], points[(i + 2) % count]
        if (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 <= epsilon ** 2:
            return False
        if abs(cross(a, b, c)) <= epsilon and sum((a[k] - b[k]) * (c[k] - b[k]) for k in range(2)) > epsilon:
            return False
        area += a[0] * b[1] - b[0] * a[1]
        for j in range(i + 2, count):
            if i == 0 and j == count - 1:
                continue
            if meets(a, b, points[j], points[(j + 1) % count]):
                return False
    return abs(area) > epsilon


# An angled room is two convex rooms filling their original rectangle, with one
# straight wall between them from any point on its outline to any other. As in
# sentient-dashboard-house-polygons.js.
_SQUARE = ((0, 0), (1, 0), (1, 1), (0, 1))
_ON = 1e-7


def _sides_of(point) -> set[int]:
    x, y = point
    if not (-_ON <= x <= 1 + _ON and -_ON <= y <= 1 + _ON):
        return set()
    return {side for side, gap in enumerate((y, x - 1, y - 1, x)) if abs(gap) <= _ON}


def _round_to(point) -> float:
    x, y = point
    return x if abs(y) <= _ON else 1 + y if abs(x - 1) <= _ON else 3 - x if abs(y - 1) <= _ON else 4 - y


def _same_point(a, b) -> bool:
    return abs(a[0] - b[0]) <= _ON and abs(a[1] - b[1]) <= _ON


def _split_shapes(start, end):
    """The two shapes either side of a wall, or None where it would leave one of them empty."""
    first, second = _sides_of(start), _sides_of(end)
    if not first or not second or first & second:
        return None

    def between(p, q):
        begin = _round_to(p)
        span = (_round_to(q) - begin) % 4
        corners = sorted(((i - begin) % 4, list(corner)) for i, corner in enumerate(_SQUARE))
        return [corner for far, corner in corners if _ON < far < span - _ON]

    return [start, *between(start, end), end], [end, *between(end, start), start]


def _angled_pair(first, second) -> bool:
    shared = [any(_same_point(p, q) for q in second) for p in first]
    count = len(first)
    at = next((i for i in range(count) if shared[i] and shared[(i + 1) % count]), None)
    if sum(shared) != 2 or at is None:
        return False
    halves = _split_shapes(first[(at + 1) % count], first[at])
    return halves is not None and all(
        len(shape) == len(half) and any(
            all(_same_point(p, half[(i + k) % len(half)]) for i, p in enumerate(shape))
            for k in range(len(half)))
        for shape, half in zip((first, second), halves))


_ANGLE_FURNITURE = {"sofa", "corner", "armchair", "footstool", "officechair", "low", "bookcase", "cabinet", "table", "chair", "bed", "bunk", "bedside", "wardrobe", "drawers", "desk", "cot", "plant", "shoerack", "coatstand", "laundrybasket", "cattree", "littertray", "dressingtable", "sidetable", "standingmirror", "uprightpiano", "workbench", "toolchest"}
_ANGLE_KINDS = {"none", "plain", "living", "dining", "bedroom", "kids", "study", "bath", "kitchen"}


def _angled_furniture_points(item):
    a,b,c,d = item["r"]
    x,z = (a+c)/2,(b+d)/2
    pts = [(a,b),(c,b),(c,d),(a,d)]
    if item.get("turn",0) % 2:
        pts = [(x+(p-x-q+z)/2**.5,z+(p-x+q-z)/2**.5) for p,q in pts]
    return pts


def _angled_furniture_fits(room, item, points):
    if (item["kind"] not in _ANGLE_FURNITURE or any(item.get(k) for k in ("device","start","power_sensor"))
            or item["kind"] in {"bed","desk"} and not item.get("undevice")):
        return False
    a,b,c,d=room["r"]
    shape=[(a+(c-a)*x,b+(d-b)*z) for x,z in room["shape"]]
    # Both halves of a pair have positive winding.
    for i,(x,z) in enumerate(shape):
        u,v=shape[(i+1)%len(shape)]
        dx,dz=u-x,v-z
        if any(dx*(q-z)-dz*(p-x)<.05*(dx*dx+dz*dz)**.5-1e-7 for p,q in points):
            return False
    return True


def _valid_angled_layout(rooms, openings, stairs, items, places):
    shaped = [room for room in rooms if room.get("angle_pair")]
    if not shaped:
        return True
    ids = {room["id"] for room in shaped}
    floors = {room["f"] for room in shaped}
    if any(room["kind"] not in _ANGLE_KINDS or not room.get("own") or room.get("out") or room.get("of")
           or room.get("area") or room.get("hub") or room.get("turn") for room in shaped):
        return False
    if any(stair["f"] in floors or stair["f"]+1 in floors for stair in stairs) or any(
            room["f"] in floors and room["kind"] == "well" for room in rooms):
        return False
    if any(opening["room"] in ids for opening in openings):
        return False
    if any(place["room"] in ids or any(spot["room"] in ids for spot in place.get("also", []))
           for place in places.values()):
        return False

    def overlap(a, b):
        return all(min(a[i + 2], b[i + 2]) - max(a[i], b[i]) > 1e-7 for i in (0, 1))

    for group in {room["angle_pair"] for room in shaped}:
        pair = [room for room in shaped if room["angle_pair"] == group]
        if len(pair) != 2 or not any(r["id"] == group for r in pair) or pair[0]["r"] != pair[1]["r"] or pair[0]["f"] != pair[1]["f"]:
            return False
        if not _angled_pair(pair[0]["shape"], pair[1]["shape"]):
            return False
        rectangle, floor = pair[0]["r"], pair[0]["f"]
        for item in items:
            if item["f"] != floor:
                continue
            points = _angled_furniture_points(item)
            bounds = [min(p[0] for p in points), min(p[1] for p in points),
                      max(p[0] for p in points), max(p[1] for p in points)]
            if overlap(rectangle, bounds) and not any(_angled_furniture_fits(r,item,points) for r in pair):
                return False

    # Other existing rectangular rooms on the affected floor must not overlap
    # a diagonal pair or each other. A pair counts as a single envelope.
    for floor in floors:
        envelope = [r for r in rooms if r["f"] == floor and not r.get("out")]
        distinct = []
        for room in envelope:
            if room.get("angle_pair") and any(r.get("angle_pair") == room["angle_pair"] for r in distinct):
                continue
            distinct.append(room)
        if any(overlap(a["r"], b["r"]) for i, a in enumerate(distinct) for b in distinct[i+1:]):
            return False
        # Preserve actual cardinal opening offsets. On an affected floor an
        # opening may not span a junction between two canonical wall runs.
        edges = []
        for room in envelope:
            a,b,c,d = room["r"]
            points = [[a+(c-a)*x,b+(d-b)*z] for x,z in room.get("shape", [[0,0],[1,0],[1,1],[0,1]])]
            for i,p in enumerate(points):
                q=points[(i+1)%len(points)]
                if abs(p[0]-q[0])<1e-7:
                    edges.append((1,p[0],min(p[1],q[1]),max(p[1],q[1]),room))
                elif abs(p[1]-q[1])<1e-7:
                    edges.append((0,p[1],min(p[0],q[0]),max(p[0],q[0]),room))
        by_id={r["id"]:r for r in envelope}
        holes=[]
        for opening in openings:
            host=by_id.get(opening["room"])
            if host is None:
                continue
            side=opening["side"]
            axis=0 if side in ("N","S") else 1
            r=host["r"]
            at=r[axis]+(r[axis+2]-r[axis])*opening["at"]
            k=r[{"N":1,"E":2,"S":3,"W":0}[side]]
            cuts=sorted({v for ax,off,a,b,_ in edges if ax==axis and abs(off-k)<1e-7 for v in (a,b)})
            lo,hi=at-opening["w"]/2,at+opening["w"]/2
            runs=[]
            for a,b in zip(cuts,cuts[1:]):
                if a+.05>lo+1e-7 or hi>b-.05+1e-7:
                    continue
                owners=[r0 for ax,off,start,end,r0 in edges if ax==axis and abs(off-k)<1e-7 and start<=a+1e-7 and end>=b-1e-7]
                if host not in owners or len(owners)>2:
                    continue
                if len(owners)==2 and (owners[0].get("of") or owners[0]["id"])==(owners[1].get("of") or owners[1]["id"]):
                    continue  # a joined room boundary is not a physical wall
                runs.append((a,b))
            if not runs or any(ax==axis and abs(off-k)<1e-7 and min(hi,b)-max(lo,a)>1e-7 for ax,off,a,b in holes):
                return False
            holes.append((axis,k,lo,hi))
    return True


def clean_plan(plan: dict[str, Any], *, validate_outline: bool = True) -> dict[str, Any]:
    """A layout as it is kept: only its own fields, each checked, so a bad one can't stop the view from drawing."""
    wrong = ValueError("That isn’t a house layout.")

    def rows(key: str) -> list[dict[str, Any]]:
        value = plan.get(key, [])
        if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
            raise wrong
        if len(value) > _PLAN_LIMITS[key]:
            raise ValueError("That isn’t a house layout.")
        ids = [row.get("id") for row in value]
        if not all(isinstance(i, str) and _PLAN_ID.match(i) for i in ids) or len(set(ids)) != len(ids):
            raise wrong
        return value

    def number(value: Any, low: float, high: float) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:  # NaN fails too
            raise wrong
        return round(float(value), 4)

    def box(value: Any, thinnest: float = 0.05) -> list[float]:
        if not isinstance(value, list) or len(value) != 4:
            raise wrong
        x0, z0, x1, z1 = (number(v, -_PLAN_METRES, _PLAN_METRES) for v in value)
        if x1 - x0 < thinnest or z1 - z0 < thinnest:
            raise wrong
        return [x0, z0, x1, z1]

    def text(value: Any, longest: int = 60) -> str:
        if not isinstance(value, str) or not value.strip():
            raise wrong
        return value.strip()[:longest]

    def one_of(value: Any, choices: tuple[str, ...]) -> str:
        if value not in choices:
            raise wrong
        return value

    floors = [{"id": row["id"], "name": text(row.get("name"))} for row in rows("floors")]
    if not floors:
        raise wrong

    def floor(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < len(floors):
            raise wrong
        return value

    rooms = []
    for row in rows("rooms"):
        room = {"id": row["id"], "name": text(row.get("name")), "f": floor(row.get("f")), "r": box(row.get("r")),
                "kind": one_of(row.get("kind", "plain"), ROOM_KINDS)}
        if row.get("area"):
            room["area"] = text(row["area"], 255)
        if row.get("turn"):
            room["turn"] = int(number(row["turn"], 0, 3))
        for flag in ("hub", "out", "own"):  # own: its furniture was arranged by hand, and is among the items
            if row.get(flag):
                room[flag] = 1
        if parent := row.get("of"):
            if not isinstance(parent, str):
                raise wrong
            room["of"] = parent
        if row.get("angle_pair") is not None:
            pair = row["angle_pair"]
            shape = row.get("shape")
            if room.get("out") or not isinstance(pair, str) or not _PLAN_ID.fullmatch(pair) or not isinstance(shape, list):
                raise wrong
            if not 3 <= len(shape) <= 5 or not all(isinstance(p, list) and len(p) == 2 for p in shape):
                raise wrong
            room["angle_pair"] = pair
            room["shape"] = [[number(v, 0, 1) for v in p] for p in shape]
        if room.get("out"):  # a garden's own shape, its corners as fractions of its box, and how high its ground is
            if row.get("shape"):
                shape = row["shape"]
                if not isinstance(shape, list) or not 3 <= len(shape) <= MAX_CORNERS or not all(isinstance(p, list) and len(p) == 2 for p in shape):
                    raise wrong
                room["shape"] = [[number(v, 0, 1) for v in p] for p in shape]
                if validate_outline and not _valid_outline(room["shape"]):
                    raise wrong
            if row.get("up") is not None:
                room["up"] = number(row["up"], -3, 3)
            if "slope" in row:
                slope = row["slope"]
                if not isinstance(slope, dict) or set(slope) != {"axis", "end"} or "up" not in room:
                    raise wrong
                room["slope"] = {"axis": one_of(slope["axis"], ("x", "z")), "end": number(slope["end"], -3, 3)}
        elif "slope" in row:
            raise wrong
        if room.get("out") and "ground_colour" in row:
            colour = row["ground_colour"]
            if not isinstance(colour, str) or not _COLOUR.fullmatch(colour):
                raise wrong
            room["ground_colour"] = colour
        if room.get("out") and not room.get("of") and row.get("unfenced"):  # no automatic fence round this garden
            room["unfenced"] = 1
        if not room.get("out") and "exterior" in row:
            exterior = row["exterior"]
            if (not isinstance(exterior, dict) or any(side not in ("N", "S", "E", "W")
                    or not isinstance(colour, str) or not _COLOUR.fullmatch(colour)
                    for side, colour in exterior.items())):
                raise wrong
            if exterior:
                room["exterior"] = dict(exterior)
        if not room.get("out") and "wall_sides" in row:
            sides = row["wall_sides"]
            if not isinstance(sides, dict):
                raise wrong
            kept_sides = {}
            for side, look in sides.items():
                if side not in ("N", "E", "S", "W") or not isinstance(look, dict):
                    raise wrong
                finish = {"is": one_of(look.get("is"), tuple(k for k in WALLS if k != "photo"))}
                for key in ("colour", "accent"):
                    if key not in look:
                        continue
                    if key == "accent" and finish["is"] not in _WALL_ACCENTS:
                        raise wrong
                    if not isinstance(look[key], str) or not _COLOUR.fullmatch(look[key]):
                        raise wrong
                    finish[key] = look[key]
                kept_sides[side] = finish
            if kept_sides:
                room["wall_sides"] = kept_sides
        for part, kinds in (("floor", GROUND if room.get("out") else FLOORS), ("walls", WALLS)):  # what it is covered with: a pattern, a colour, or a photo
            look = row.get(part)
            if not look:
                continue
            if not isinstance(look, dict):
                raise wrong
            kept_look = {"is": one_of(look.get("is"), kinds)}
            for key, allowed in (("colour", _COLOUR), ("photo", _PHOTO)):
                if look.get(key):
                    if not isinstance(look[key], str) or not allowed.match(look[key]):
                        raise wrong
                    kept_look[key] = look[key]
            if part == "walls" and kept_look["is"] in _WALL_ACCENTS:
                for key in ("colour", "accent"):
                    if key in look:
                        if not isinstance(look[key], str) or not _COLOUR.fullmatch(look[key]):
                            raise wrong
                        kept_look[key] = look[key]
            if look.get("size") is not None:  # how many metres one photo covers before it repeats
                kept_look["size"] = number(look["size"], 0.2, 20)
            room[part] = kept_look
        rooms.append(room)
    by_id = {room["id"]: room for room in rooms}
    for index in range(len(floors)):
        if not any(room["f"] == index and not room.get("out") for room in rooms):
            raise ValueError("Each floor needs at least one room.")
    for room in rooms:  # a part belongs to a whole room, never to another part or to itself
        if "of" in room and (room["of"] not in by_id or "of" in by_id[room["of"]]):
            raise wrong

    sheds = {row["id"] for row in rows("items") if row.get("kind") == "shed"}  # a door can be in one of these too
    openings = []
    for row in rows("openings"):
        if row.get("room") not in by_id and row.get("room") not in sheds:
            raise wrong
        opening = {"id": row["id"], "name": text(row.get("name")), "room": row["room"],
                   "side": one_of(row.get("side"), ("N", "E", "S", "W")), "at": number(row.get("at"), 0, 1),
                   "w": number(row.get("w"), 0.2, 12)}
        for flag in ("door", "inner"):
            if row.get(flag):
                opening[flag] = 1
        if opening.get("door") and row.get("gate") is not None:  # said to be a gate, or said not to be one in a fence
            opening["gate"] = 1 if row["gate"] else 0
        if row.get("unwired") and not row.get("sensor"):  # told to have no sensor, so the room's own isn't looked for
            opening["unwired"] = 1
        if row.get("sensor"):
            if not isinstance(row["sensor"], str) or not _SENSOR.match(row["sensor"]):
                raise wrong
            opening["sensor"] = row["sensor"]
        if opening.get("door") and row.get("style"):
            opening["style"] = one_of(row["style"], DOORS)
        garage = opening.get("style") == "garage"
        if row.get("blind") and not garage:
            opening["blind"] = one_of(row["blind"], BLINDS)
            if row.get("shade"):  # its colour
                if not isinstance(row["shade"], str) or not _COLOUR.match(row["shade"]):
                    raise wrong
                opening["shade"] = row["shade"]
        if garage or "blind" in opening:  # what moves it, or that nothing does
            if row.get("cover"):
                if not isinstance(row["cover"], str) or not _COVER.match(row["cover"]):
                    raise wrong
                opening["cover"] = row["cover"]
            elif row.get("uncover"):
                opening["uncover"] = 1
        openings.append(opening)
    stairs = []
    for row in rows("stairs"):
        stair = {"id": row["id"], "f": floor(row.get("f")), "r": box(row.get("r")),
                 "up": one_of(row.get("up"), ("N", "E", "S", "W")),
                 # of two flights with a half landing between them: which one this is
                 **({"leg": one_of(row["leg"], (1, 2))} if row.get("leg") else {})}
        if "finish" in row:
            finish = row["finish"]
            if not isinstance(finish, dict):
                raise wrong
            material = one_of(finish.get("is"), ("carpet", "wood"))
            kept_finish = {"is": material}
            if "colour" in finish:
                colour = finish["colour"]
                if not isinstance(colour, str) or not _COLOUR.fullmatch(colour):
                    raise wrong
                kept_finish["colour"] = colour
            stair["finish"] = kept_finish
        stairs.append(stair)
    items = []
    for row in rows("items"):
        item = {"id": row["id"], "kind": one_of(row.get("kind"), ITEM_KINDS + FURNITURE), "f": floor(row.get("f")), "r": box(row.get("r"), _THINNEST_PIECE)}
        if item["kind"] in ITEM_KINDS:
            item["name"] = text(row.get("name"))
            if item["kind"] == "steps":
                if row.get("bend"):
                    item["bend"] = one_of(row["bend"], STEPS)
                    if row.get("turned"):  # up the other way than the one it takes by itself
                        item["turned"] = 1
                if row.get("rail"):
                    item["rail"] = one_of(row["rail"], RAILS)
        elif row.get("turn"):
            item["turn"] = int(number(row["turn"], 0, 7))
        # An optional visual height belongs only to the four decorative fence
        # types. Original saved plans keep the same model and omit this field.
        if item["kind"] in _DECORATIVE_FENCE_HEIGHTS and "height" in row:
            height = number(row["height"], .2, 8 if item["kind"] == "gardentree" else 3)
            if height != _DECORATIVE_FENCE_HEIGHTS[item["kind"]]:
                item["height"] = height
        if item["kind"] == "solar" and "tilt" in row:
            item["tilt"] = number(row["tilt"], 0, 60)
        if item["kind"] in (_PAINTABLE_OUTDOOR | _PAINTABLE_INDOOR) and "colour" in row:
            if not isinstance(row["colour"], str) or not _COLOUR.fullmatch(row["colour"]):
                raise wrong
            item["colour"] = row["colour"]
        if item["kind"] == "pool":
            item["pool_shape"] = one_of(row.get("pool_shape", "rectangle"), ("rectangle", "oval"))
            item["pool_style"] = one_of(row.get("pool_style", "in_ground"), ("in_ground", "above_ground"))
            # Pure scenery: not a device or an automation.
            items.append(item)
            continue
        if row.get("undevice") and not row.get("device"):  # told to work with nothing, so nothing is looked for
            item["undevice"] = 1
        for key, allowed in (("device", _DEVICE), ("start", _START)):
            if row.get(key):
                if not isinstance(row[key], str) or not allowed.match(row[key]):
                    raise wrong
                item[key] = row[key]
        if row.get("power_sensor"):
            if not isinstance(row["power_sensor"], str) or not re.fullmatch(r"sensor\.[a-z0-9_]+", row["power_sensor"]):
                raise wrong
            item["power_sensor"] = row["power_sensor"]
            item["active_watts"] = number(row.get("active_watts", 5), 0, 1000000)
        items.append(item)

    places: dict[str, Any] = {}
    raw = plan.get("places") or {}
    if not isinstance(raw, dict) or len(raw) > 400:
        raise wrong
    for entity_id, place in raw.items():
        if not isinstance(entity_id, str) or not _PLACE.match(entity_id) or not isinstance(place, dict):
            raise wrong
        # where it stands, then the other rooms a light also lights. One whose room has been taken away since is left out.
        also = place.get("also") or []
        if not isinstance(also, list) or len(also) > 60 or not all(isinstance(spot, dict) for spot in also):
            raise wrong
        spots: list[dict[str, Any]] = []
        lit: set[str] = set()
        for spot in [place, *also]:
            room, point = by_id.get(spot.get("room")), spot.get("p")
            if room is None or (whole := room.get("of") or room["id"]) in lit:
                continue
            if not isinstance(point, list) or len(point) != 2:
                raise wrong
            lit.add(whole)
            spots.append({"room": room["id"], "p": [number(v, 0, 1) for v in point]})
        if not spots:
            continue  # it goes back to where its area puts it
        places[entity_id] = spots[0]
        if len(spots) > 1 and not entity_id.startswith("camera."):
            places[entity_id]["also"] = spots[1:]
        if place.get("area"):  # the area it had when it was put there
            places[entity_id]["area"] = text(place["area"], 255)
        if entity_id.startswith("camera."):  # what it sees: which way, how high it is fixed, how wide and how far
            for key, (low, high) in _SIGHT.items():
                places[entity_id][key] = number(place.get(key), low, high)
            if place.get("tilt") is not None:  # how far down it looks; without it, the view works it out from the height
                places[entity_id]["tilt"] = number(place["tilt"], 0, 90)
            if place.get("lenses"):  # two lenses in one picture, and which way the second looks: the lower one, or the one on the right
                places[entity_id]["lenses"] = one_of(place["lenses"], ("above", "beside"))
                for key, (low, high) in _SECOND.items():
                    places[entity_id][key] = number(place.get(key), low, high)
    if not _valid_angled_layout(rooms, openings, stairs, items, places):
        raise wrong
    kept = {"floors": floors, "rooms": rooms, "openings": openings, "stairs": stairs, "items": items, "places": places}
    hidden = plan.get("hidden") or []  # lights, devices and cameras left out of the house
    if not isinstance(hidden, list) or len(hidden) > 400 or not all(isinstance(i, str) and _HIDE.match(i) for i in hidden):
        raise wrong
    if hidden:
        kept["hidden"] = list(dict.fromkeys(hidden))
    for key in ("steady", "guests"):  # what may stay on when everybody leaves, and what a guest may use
        chosen = plan.get(key)
        if chosen is None:
            continue
        if not isinstance(chosen, list) or len(chosen) > 400 or not all(isinstance(i, str) and _HIDE.match(i) for i in chosen):
            raise wrong
        kept[key] = list(dict.fromkeys(chosen))
    excluded = plan.get("room_status_excluded")
    if excluded is not None:
        if not isinstance(excluded, list) or len(excluded) > 400 or not all(
            isinstance(i, str) and re.fullmatch(r"light\.[a-z0-9_]+", i) for i in excluded
        ):
            raise wrong
        if excluded:
            kept["room_status_excluded"] = list(dict.fromkeys(excluded))
    if outside := plan.get("outside"):  # what the outside of the house is painted with
        if not isinstance(outside, dict):
            raise wrong
        painted: dict[str, dict[str, str]] = {}
        for part in ("walls", "roof", "doors"):
            look = outside.get(part)
            if not look:
                continue
            if not isinstance(look, dict) or not isinstance(look.get("colour"), str) or not _COLOUR.match(look["colour"]):
                raise wrong
            painted[part] = {"colour": look["colour"], **({"is": one_of(look.get("is", "plain"), OUTSIDE)} if part == "walls" else {})}
        if "roof_sides" in outside:
            sides = outside["roof_sides"]
            if (not isinstance(sides, dict) or any(side not in ("N", "S")
                    or not isinstance(colour, str) or not _COLOUR.fullmatch(colour)
                    for side, colour in sides.items())):
                raise wrong
            if sides:
                painted["roof_sides"] = dict(sides)
        if solar := outside.get("solar"):  # which side of the roof has solar panels on it
            if not isinstance(solar, dict):
                raise wrong
            painted["solar"] = {"side": one_of(solar.get("side"), ("front", "back", "both"))}
            if "tilt" in solar:
                painted["solar"]["tilt"] = number(solar["tilt"], 0, 30)
        if painted:
            kept["outside"] = painted
    if plan.get("north") is not None:  # which way the front of the house looks, in degrees clockwise from north
        kept["north"] = number(plan["north"], 0, 360) % 360
    # the layout's own roofs, drawn in place of the one pitched roof over the top floor: each a rectangle on one floor
    roofs = []
    for row in rows("roofs"):
        kind = one_of(row.get("kind"), ROOFS)
        roof = {"id": row["id"], "kind": kind, "f": floor(row.get("f")), "r": box(row.get("r"), 0.3)}
        if row.get("eave") is not None:  # how high its eaves (or a flat roof's top) are above its floor
            roof["eave"] = number(row["eave"], -1, 12)
        if kind == "gable":
            if row.get("rise") is not None:  # how far its ridge stands above its eaves
                roof["rise"] = number(row["rise"], 0.1, 12)
            if row.get("ridge") is not None:  # which way its ridge runs on the plan
                roof["ridge"] = one_of(row["ridge"], ("x", "z"))
        roofs.append(roof)
    if roofs:
        kept["roofs"] = roofs
    return kept


def _shown_plan(plan: Any, can_read: Callable[[str], bool]) -> dict[str, Any] | None:
    """The saved layout as this person may see it: no mention of an entity they may not read."""
    if not isinstance(plan, dict):
        return None
    try:
        # An older saved outline may be invalid; keep it visible/editable for its owner rather than
        # losing their whole layout on read. New saves and evidence consumers use strict validation.
        plan = clean_plan(plan, validate_outline=False)
    except ValueError:
        return None  # an old or damaged one: the view draws the layout it makes from the rooms
    for opening in plan["openings"]:
        if "sensor" in opening and not can_read(opening["sensor"]):
            del opening["sensor"]
        if "cover" in opening and not can_read(opening["cover"]):
            del opening["cover"]
            opening["uncover"] = 1
    for item in plan["items"]:
        for key in ("device", "start", "power_sensor"):
            if key in item and not can_read(item[key]):
                del item[key]
                if key == "device":
                    item["undevice"] = 1
    plan["places"] = {entity: place for entity, place in plan["places"].items() if can_read(entity)}
    for key in ("hidden", "steady", "guests", "room_status_excluded"):
        if key in plan:
            plan[key] = [entity for entity in plan[key] if can_read(entity)]
    return plan


def _shown_tile(tile: Any, can_read: Callable[[str], bool]) -> dict[str, Any] | None:
    """One saved tile as the card may see it: only its own fields, and only the entities this person may read."""
    if not isinstance(tile, dict) or not isinstance(tile.get("id"), str):
        return None
    shown: dict[str, Any] = {"id": tile["id"], "type": tile.get("type") if tile.get("type") in TILE_TYPES else "builtin"}
    for key in ("title", "icon", "area"):
        if isinstance(tile.get(key), str) and tile[key]:
            shown[key] = tile[key]
    if isinstance(tile.get("entities"), list):
        shown["entities"] = [e for e in tile["entities"] if isinstance(e, str) and "." in e and can_read(e)]
    return shown


def dashboard_settings(
    options: dict[str, Any], can_read: Callable[[str], bool], *, can_edit: bool = False
) -> dict[str, Any]:
    """Send the display name and permitted entity selections, without other options."""
    if not options.get(CONF_DASHBOARD):
        return {"enabled": False}

    settings = {}
    if isinstance(name := options.get("persona"), str):
        settings["persona"] = name
    # How many live pictures the dashboard shows at once; the camera list itself stays complete.
    cameras = options.get(CONF_DASHBOARD_CAMERAS)
    if isinstance(cameras, int) and cameras > 0:
        settings[CONF_DASHBOARD_CAMERAS] = min(cameras, 20)
    else:
        settings[CONF_DASHBOARD_CAMERAS] = DEFAULT_DASHBOARD_CAMERAS
    for key, domains in _ENTITY_SETTINGS.items():
        raw = options.get(key)
        values = [raw] if isinstance(raw, str) else raw if isinstance(raw, (list, tuple)) else []
        settings[key] = list(dict.fromkeys(
            entity for entity in values
            if isinstance(entity, str)
            and entity.partition(".")[0] in domains
            and "." in entity
            and can_read(entity)
        ))
    if options.get("air_coach"):
        # The Thermal page's room tiles show carbon dioxide (or fine dust) only while the air coach is on.
        from .air import AirCoach

        limits = AirCoach.limits(options)
        settings["air"] = {"co2": limits["co2"], "pm25": limits["pm25"]}
    else:
        settings.pop("air_sensors", None)
    saved = options.get(CONF_DASHBOARD_GROUPS) or {}
    result: dict[str, Any] = {"enabled": True, "settings": settings}
    filtered: dict[str, list] = {}
    for section in GROUP_DOMAINS:
        groups = saved.get(section)
        if groups is None:
            continue
        filtered[section] = []
        for group in groups:
            visible = [entity for entity in group["entities"] if can_read(entity)]
            if visible or can_edit:
                filtered[section].append({"title": group["title"], "entities": visible})
    if filtered:
        settings["dashboard_groups"] = filtered
    tiles = options.get(CONF_DASHBOARD_TILES)
    if isinstance(tiles, list):
        shown = [t for t in (_shown_tile(tile, can_read) for tile in tiles) if t]
        if shown:
            settings["dashboard_tiles"] = shown[:MAX_TILES]
    if options.get(CONF_DASHBOARD_HOUSE):
        outdoor = options.get(CONF_OUTDOOR_AREAS)
        settings["house"] = {
            "plan": _shown_plan(options.get(CONF_DASHBOARD_HOUSE_PLAN), can_read),
            # areas that stand outside the model, whatever floor Home Assistant has them on
            "cameras": options.get(CONF_DASHBOARD_HOUSE_CAMERAS, True) is not False,
            "working": options.get(CONF_DASHBOARD_HOUSE_WORKING, True) is not False,
            "replay": options.get(CONF_DASHBOARD_HOUSE_REPLAY, True) is not False,
            "ground": options.get(CONF_DASHBOARD_HOUSE_GROUND, True) is not False,
            "power": options.get(CONF_DASHBOARD_HOUSE_POWER, True) is not False,
            "sun": options.get(CONF_DASHBOARD_HOUSE_SUN, True) is not False,
            "solid": options.get(CONF_DASHBOARD_HOUSE_SOLID) is True,
            **{part: options.get(key, True) is not False for part, key in HOUSE_PARTS.items()},
            "outdoor": [a for a in outdoor if isinstance(a, str)] if isinstance(outdoor, (list, tuple)) else [],
        }
        if can_edit:
            result["house_revision"] = group_revision(options.get(CONF_DASHBOARD_HOUSE_PLAN))
    if can_edit:
        result["group_revisions"] = {
            section: group_revision(saved.get(section)) for section in GROUP_DOMAINS
        }
        result["tiles_revision"] = group_revision(tiles if isinstance(tiles, list) else None)
    return result


@callback
def unregister_dashboard(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove only the panel this entry registered."""
    domain_data = hass.data[DOMAIN]
    registration = domain_data.get(PANEL_OWNER)
    if registration is None or registration[0] != entry.entry_id:
        return

    from homeassistant.components import frontend

    panels = hass.data.get(frontend.DATA_PANELS, {})
    if panels.get(URL_PATH) is registration[1]:
        frontend.async_remove_panel(hass, URL_PATH)
    domain_data.pop(PANEL_OWNER)


async def async_register_dashboard(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Expose the optional tablet panel, leaving any existing dashboard at its URL alone."""
    if "frontend" not in hass.config.components:
        return
    from homeassistant.components import frontend, panel_custom

    from .static import page_address

    unregister_dashboard(hass, entry)
    options = {**entry.data, **entry.options}
    if not options.get(CONF_DASHBOARD):
        return
    if URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=URL_PATH,
        webcomponent_name="sentient-dashboard-card",
        module_url=page_address(hass, "sentient-dashboard-card"),
        sidebar_title="Sentient Dashboard",
        sidebar_icon="mdi:hexagon-multiple-outline",
        require_admin=bool(options.get(CONF_PAGE_ADMIN_ONLY)),
        config={},
    )
    panels = hass.data.get(frontend.DATA_PANELS, {})
    if URL_PATH in panels:
        hass.data[DOMAIN][PANEL_OWNER] = (entry.entry_id, panels[URL_PATH])
