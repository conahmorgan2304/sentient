"""Where somebody outside is right now, for the 3D house pages that are open.

Frigate already says, in the events Sentient listens to, where in the picture each person it follows is standing. That
spot is passed on as it arrives, and the page works out from the layout which bit of ground it is. No AI and no new
work for Frigate or the cameras.

Only the latest spot of each person is held, in memory, until Frigate stops following them. Nothing is written down, no
name is passed on, and nothing is worked out about where somebody might go next.
"""
from __future__ import annotations

from collections.abc import Callable
import time
from typing import Any

from homeassistant.core import callback

from .const import CONF_DASHBOARD, CONF_DASHBOARD_HOUSE, CONF_DASHBOARD_HOUSE_CAMERAS
from .house_extras import wanted
from .numeric import finite_float

MOST = 24  # people followed at once
LOST = 600  # seconds without a word about somebody: the end of that event never reached us


def switched_on(options: dict[str, Any]) -> bool:
    return bool(options.get(CONF_DASHBOARD) and options.get(CONF_DASHBOARD_HOUSE)
                and options.get(CONF_DASHBOARD_HOUSE_CAMERAS, True) is not False and wanted(options, "people"))


def foot(data: dict[str, Any], size: tuple[int, int] | None) -> tuple[list[float], float | None] | None:
    """Where the middle of somebody's feet is in the picture, from 0 to 1 across and down, and when that was."""
    box = data.get("box")
    if size and isinstance(box, (list, tuple)) and len(box) == 4:
        numbers = [finite_float(v) for v in box]
        if None not in numbers and numbers[2] > numbers[0] and numbers[3] > numbers[1]:
            at = [(numbers[0] + numbers[2]) / 2 / size[0], numbers[3] / size[1]]
            return [round(min(1.0, max(0.0, v)), 4) for v in at], finite_float(data.get("frame_time"))
    path = data.get("path_data")  # Frigate's own points, already from 0 to 1: a little older than the box
    if isinstance(path, list) and path and isinstance(path[-1], (list, tuple)) and len(path[-1]) == 2:
        point, when = path[-1]
        if isinstance(point, (list, tuple)) and len(point) == 2:
            at = [finite_float(v) for v in point]
            if None not in at and all(0 <= v <= 1 for v in at):
                return [round(v, 4) for v in at], finite_float(when)
    return None


class LivePeople:
    """The latest spot of everybody Frigate is following, and the open pages it goes to."""

    def __init__(self, options: dict[str, Any], guests: Callable[[], bool]) -> None:
        self.options, self._guests = options, guests
        self.sizes: dict[str, tuple[int, int]] = {}  # how big the picture is that Frigate looks for people in
        self._people: dict[str, dict[str, Any]] = {}
        self._pages: dict[object, tuple[Callable[[dict[str, Any]], None], Callable[[str], bool]]] = {}

    @property
    def on(self) -> bool:
        return switched_on(self.options) and not self._guests()

    def configure(self, options: dict[str, Any]) -> None:
        self.options = options
        if not self.on:
            self.clear()

    def know(self, cameras: dict[str, Any]) -> None:
        """Take the size of each camera's picture from Frigate's configuration."""
        for name, camera in cameras.items():
            detect = camera.get("detect") if isinstance(camera, dict) else None
            size = [finite_float(detect.get(key)) for key in ("width", "height")] if isinstance(detect, dict) else []
            if len(size) == 2 and all(v is not None and v > 0 for v in size):
                self.sizes[name] = (int(size[0]), int(size[1]))

    @callback
    def take(self, data: Any, camera: str, *, shown: bool, over: bool) -> None:
        """One message about somebody. *shown*: they are where the household wants to hear about people."""
        if not self.on:
            return self.clear()
        if not isinstance(data, dict) or data.get("label") != "person" or not isinstance(data.get("id"), str):
            return None
        who, was = data["id"], self._people.get(data["id"])
        if was is not None and was["camera"] != f"camera.{camera}":
            return None  # the same ID must not retire a track on another camera
        if over or not shown or data.get("false_positive") is True:
            if was is not None:
                del self._people[who]
                self._tell({**was, "over": True, **({} if shown and data.get("false_positive") is not True else {"hidden": True})})
            return None
        size = self.sizes.get(str(data.get("camera")))
        if (found := foot(data, size)) is None:
            return None
        at, when = found
        now = time.time()
        if when is None or not now - LOST < when <= now + 30:
            return None  # a stale or undated frame cannot show where somebody is now
        when = min(now, when)
        if was is not None and when < was["when"]:
            return None  # a late message doesn't walk anybody backwards
        for other in [k for k, row in self._people.items() if now - row["when"] >= LOST]:
            del self._people[other]
        if was is None and len(self._people) >= MOST:
            return None
        row = {"id": who, "camera": f"camera.{camera}", "at": at, "when": when, "heard": now}
        if size:
            row["ratio"] = round(size[1] / size[0], 4)
        self._people[who] = row
        self._tell(row)
        return None

    @staticmethod
    def _said(row: dict[str, Any]) -> dict[str, Any]:
        """As the page gets it: how long ago in place of the time, since a tablet's own clock can be wrong."""
        return {**{k: v for k, v in row.items() if k not in ("when", "heard")}, "ago": round(max(0.0, time.time() - row["when"]), 2)}

    def _tell(self, row: dict[str, Any]) -> None:
        for send, can_read in list(self._pages.values()):
            if can_read(row["camera"]):
                send({"people": [self._said(row)]})

    def clear(self) -> None:
        """Nobody is shown: it was switched off, or guests are here."""
        if self._people:
            self._people.clear()
            for send, _can_read in list(self._pages.values()):
                send({"clear": True})

    def subscribe(self, send: Callable[[dict[str, Any]], None], can_read: Callable[[str], bool]) -> Callable[[], None]:
        """Tell a page who is there now, then every change until it leaves."""
        page = object()
        self._pages[page] = (send, can_read)
        now = time.time()
        send({"people": [self._said(row) for row in self._people.values() if now - row["when"] < LOST and can_read(row["camera"])]})
        return lambda: self._pages.pop(page, None) and None

    def stop(self) -> None:
        """Sentient is being unloaded: the pages ask again once it is back."""
        self._people.clear()
        pages, self._pages = list(self._pages.values()), {}
        for send, _can_read in pages:
            send({"stopped": True})
