"""Spots: named areas inside a camera picture ("the rabbit pen").

A spot is found once by the AI task ("where is the rabbit pen in this
picture?") and remembered as a box. Camera watches and looks that mention a
spot then send the AI only that part of the picture — sharper answers for
less. The cropped picture is written to Home Assistant's local media folder
so the AI task can read it like any other media.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path
import re
import time
from typing import Any
import unicodedata
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .ai import async_generate
from .const import CONF_AI_TASK_ENTITY, DOMAIN

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
MARGIN = 0.12  # extra context around a spot, as a share of its size
MIN_SIZE = 0.08  # never crop smaller than this share of the frame
FINGERPRINT_SIZE = (32, 24)
CROP_KEEP_SECONDS = 600  # a cropped picture is kept this long for the AI task to read, then tidied away


class SpotUnavailable(HomeAssistantError):
    """No picture limited to the drawn spot could be made, so nothing was sent to the AI."""


def outline_of(spot: dict[str, Any] | None) -> tuple:
    """What was drawn: a change to the box or the shape makes earlier answers about the spot stale."""
    if not spot:
        return ()
    return (tuple(round(float(v), 4) for v in spot.get("box") or ()),
            tuple((round(float(x), 4), round(float(y), 4)) for x, y in spot.get("points") or ()))


def _key(name: str) -> str:
    # Preserve non-Latin letters and their combining marks. A lost key must
    # never turn an explicitly requested crop into a whole-camera attachment.
    text = unicodedata.normalize("NFC", name).lower().removeprefix("the ")
    return " ".join("".join(c if unicodedata.category(c)[0] in "LNM" else " " for c in text).split())


class Spots:
    """Named boxes per camera, and cropped pictures of them."""

    def __init__(self, hass: HomeAssistant, entry_id: str, options: dict[str, Any]) -> None:
        self.hass = hass
        self.options = options
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.spots")
        self.spots: dict[str, dict[str, Any]] = {}
        self.renamed: dict[str, str] = {}

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        # Older versions built ASCII-only keys. The original label and outline
        # are still in the value, even for a record stored under the empty key.
        self.spots = {}
        self.renamed.clear()
        for old, spot in data.get("spots", {}).items():
            if not isinstance(spot, dict) or not isinstance(spot.get("name"), str):
                continue
            key = _key(spot["name"]) or old
            if old and old != key:
                self.renamed[old] = key
            self.spots[key] = spot

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"spots": self.spots}, 2)

    async def async_flush(self) -> None:
        """Make drawn and deleted outlines visible to the next instance on reload."""
        from .storage import async_flush_pending

        await async_flush_pending([self._store])

    def set(
        self, camera: str, name: str, box: list[float], points: list[list[float]] | None = None,
        aliases: str | None = None,
    ) -> dict[str, Any]:
        """Remember a spot drawn by hand: a box (fractions: left, top, right, bottom), or a shape (points)."""
        if points and len(points) >= 3:
            pts = [[min(1.0, max(0.0, float(x))), min(1.0, max(0.0, float(y)))] for x, y in points]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            box = [min(xs), min(ys), max(xs), max(ys)]
        else:
            pts = None
        left, top, right, bottom = (min(1.0, max(0.0, float(v))) for v in box)
        left, right = sorted((left, right))
        top, bottom = sorted((top, bottom))
        if not _key(name) or right - left < 0.02 or bottom - top < 0.02:
            raise HomeAssistantError("That spot is too small")
        old = self.spots.get(_key(name)) or {}
        spot = {"name": name.strip(), "camera": camera, "box": [left, top, right, bottom]}
        if pts:
            spot["points"] = pts
        spot["aliases"] = (aliases if aliases is not None else old.get("aliases", "")).strip()
        self.spots[_key(name)] = spot
        self._save()
        return spot

    def set_aliases(self, name: str, aliases: str) -> dict[str, Any]:
        spot = self.spots.get(_key(name))
        if spot is None:
            raise HomeAssistantError(f"There's no spot called {name}")
        spot["aliases"] = aliases.strip()
        self._save()
        return spot

    def listing(self) -> list[dict[str, Any]]:
        return [{"name": s["name"], "camera": s["camera"], "also_called": s.get("aliases", "")} for s in self.spots.values()]

    @staticmethod
    def _names(key: str, spot: dict[str, Any]) -> list[str]:
        return [key] + [_key(a) for a in (spot.get("aliases") or "").split(",") if a.strip()]

    def find_exact(self, name: str) -> str | None:
        """Match a complete saved name or a unique alias."""
        target = _key(name)
        if target and target in self.spots:
            return target
        matches = [key for key, spot in self.spots.items() if target and target in self._names(key, spot)]
        return matches[0] if len(matches) == 1 else None

    def find_any(self, text: str | None, camera: str | None = None) -> str | None:
        """A spot (on any camera, or just this one) whose name or another name for it appears in the text."""
        if not text:
            return None
        hay = f" {_key(text)} "
        best, length = None, 0
        for key, spot in self.spots.items():
            if camera and spot["camera"] != camera:
                continue
            for name in self._names(key, spot):
                if name and f" {name} " in hay and len(name) > length:
                    best, length = key, len(name)
        return best

    def find_in(self, camera: str, text: str | None) -> str | None:
        """A spot on this camera whose name (or another name for it) appears in the text, if any."""
        return self.find_any(text, camera)

    def describe(self) -> list[str]:
        out = []
        for spot in self.spots.values():
            st = self.hass.states.get(spot["camera"])
            cam = st.name if st else spot["camera"]
            also = f"; also called {spot['aliases']}" if spot.get("aliases") else ""
            out.append(f"{spot['name']} (on the {cam} camera{also})")
        return out

    def get(self, camera: str, name: str | None) -> dict[str, Any] | None:
        if not name:
            return None
        spot = self.spots.get(_key(name)) or self.spots.get(self.find_any(name) or "")
        return spot if spot and spot["camera"] == camera else None

    def forget(self, name: str) -> bool:
        if self.spots.pop(_key(name), None) is None:
            return False
        self._save()
        return True

    async def async_learn(self, camera: str, name: str) -> dict[str, Any]:
        """Ask the AI where the spot is in the current picture, and remember it."""
        if not _key(name):
            raise HomeAssistantError("Choose a name for that spot")
        data: dict[str, Any] = {
            "task_name": f"Sentient: find {name}"[:100],
            "instructions": (
                f"Find '{name}' in this camera picture. Give its bounding box as percentages of the "
                "image width and height, measured from the top-left corner (0 to 100). If it isn't "
                "clearly visible, set found to false."
            ),
            "structure": {
                "found": {"required": True, "selector": {"boolean": {}}},
                "left": {"required": False, "selector": {"number": {"min": 0, "max": 100}}},
                "top": {"required": False, "selector": {"number": {"min": 0, "max": 100}}},
                "right": {"required": False, "selector": {"number": {"min": 0, "max": 100}}},
                "bottom": {"required": False, "selector": {"number": {"min": 0, "max": 100}}},
            },
            "attachments": [{"media_content_id": f"media-source://camera/{camera}", "media_content_type": "image/jpeg"}],
        }
        if ai_entity := self.options.get(CONF_AI_TASK_ENTITY):
            data["entity_id"] = ai_entity
        response = await async_generate(self.hass, data)
        result = (response or {}).get("data") or {}
        if not isinstance(result, dict) or not result.get("found"):
            raise HomeAssistantError(f"I couldn't see {name} on that camera")
        try:
            box = [float(result[k]) / 100 for k in ("left", "top", "right", "bottom")]
        except (KeyError, TypeError, ValueError) as err:
            raise HomeAssistantError(f"I couldn't work out where {name} is") from err
        left, top, right, bottom = (min(1.0, max(0.0, v)) for v in box)
        if right - left < 0.02 or bottom - top < 0.02:
            raise HomeAssistantError(f"I couldn't work out where {name} is")
        spot = {"name": name.strip(), "camera": camera, "box": [left, top, right, bottom]}
        self.spots[_key(name)] = spot
        self._save()
        return spot

    # ----- cropping ------------------------------------------------------------
    def _media_dir(self) -> Path | None:
        local = (self.hass.config.media_dirs or {}).get("local")
        return Path(local) if local else None

    async def async_attachment(self, camera: str, spot_key: str | None) -> dict[str, str]:
        """An AI-task attachment: the whole camera picture, or just the spot (a sleepy camera is woken first).

        The whole picture only when no spot was asked for. With a spot, only pixels inside its drawn outline ever
        reach the AI; a spot that no longer exists on this camera raises SpotUnavailable. A failed snapshot is tried once
        more with the same outline; if no masked picture can be made, SpotUnavailable is raised and the caller
        says it couldn't check, never sending the whole frame instead.
        """
        from .camwake import async_wake
        from .stills import async_attachment

        if spot_key is None:  # no outline asked for: the whole picture is what was wanted
            await async_wake(self.hass, self.options, camera)
            return await async_attachment(self.hass, camera)
        attachment, _ = await self.async_cropped_observation(camera, spot_key)
        assert attachment is not None  # without a previous fingerprint, always prepare the image
        return attachment

    async def async_cropped_observation(self, camera: str, spot_key: str, *,
                                        previous: list[int] | None = None, threshold: float = 0
                                        ) -> tuple[dict[str, str] | None, list[int]]:
        """Compare and prepare one exact masked frame. An unchanged frame needs no saved image."""
        from .camwake import async_wake
        from .stills import NoStillPicture, async_real_picture

        # an outline was asked for: take it as it is now, before the camera wakes. If it has gone, or is on another
        # camera, nothing is sent at all (never the whole frame instead).
        spot = self.spots.get(spot_key) if spot_key else None
        if spot is None or spot.get("camera") != camera or not spot.get("box"):
            raise SpotUnavailable("That spot isn't drawn on this camera any more, so I couldn't check it.")
        spot = {**spot, "box": list(spot["box"]), "points": [list(p) for p in spot.get("points") or []]}
        name = spot.get("name") or spot_key
        couldnt = f"I couldn't get a picture of just {name} from the camera, so I couldn't check it."
        await async_wake(self.hass, self.options, camera)
        media = self._media_dir()
        if media is None:
            _LOGGER.warning("Can't check %s: Home Assistant has no local media folder for the cropped picture", name)
            raise SpotUnavailable(couldnt)
        # the outline as it was asked for: it is used even if it is redrawn, moved or deleted while the camera wakes
        box, points = spot["box"], spot["points"] or None
        stem = f"{re.sub(r'[^a-z0-9]+', '_', spot_key)}_{camera.split('.', 1)[1]}"
        last: Exception | None = None
        for _attempt in range(2):
            filename = f"{stem}_{uuid4().hex[:12]}.jpg"  # one file per check: overlapping checks never share
            try:
                from homeassistant.components.camera import async_get_image

                image = await async_get_image(self.hass, camera)
                content = await async_real_picture(self.hass, camera, image.content)
                fingerprint, changed = await self.hass.async_add_executor_job(
                    self._crop_observation, content, box, media / "sentient" / filename, points, previous, threshold
                )
                if not changed:
                    return None, fingerprint
            except NoStillPicture:
                raise  # the live video was already tried
            except Exception as err:  # noqa: BLE001 - tried twice, then reported as couldn't check
                last = err
                _LOGGER.debug("Could not crop %s to %s: %s", camera, spot_key, err)
                continue
            return {
                "media_content_id": f"media-source://media_source/local/sentient/{filename}",
                "media_content_type": "image/jpeg",
            }, fingerprint
        _LOGGER.warning("Couldn't check %s on %s: no picture limited to the spot could be made (%s)", name, camera, last)
        raise SpotUnavailable(couldnt) from last

    @staticmethod
    def _crop(content: bytes, box: list[float], points: list[list[float]] | None = None):
        from PIL import Image, ImageDraw

        img = Image.open(io.BytesIO(content)).convert("RGB")
        w, h = img.size
        if not (points and len(points) >= 3):
            # a drawn rectangle is a shape too: the context margin below is black, never real pixels
            left, top, right, bottom = box
            points = [[left, top], [right, top], [right, bottom], [left, bottom]]
        # black out everything outside the shape, so cars next door don't count
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon([(x * w, y * h) for x, y in points], fill=255)
        img = Image.composite(img, Image.new("RGB", (w, h), (0, 0, 0)), mask)
        left, top, right, bottom = box
        mw, mh = (right - left) * MARGIN, (bottom - top) * MARGIN
        left, top = max(0.0, left - mw), max(0.0, top - mh)
        right, bottom = min(1.0, right + mw), min(1.0, bottom + mh)
        if right - left < MIN_SIZE:
            centre = (left + right) / 2
            left, right = max(0.0, centre - MIN_SIZE / 2), min(1.0, centre + MIN_SIZE / 2)
        if bottom - top < MIN_SIZE:
            centre = (top + bottom) / 2
            top, bottom = max(0.0, centre - MIN_SIZE / 2), min(1.0, centre + MIN_SIZE / 2)
        return img.crop((int(left * w), int(top * h), int(right * w), int(bottom * h)))

    @classmethod
    def _crop_observation(cls, content: bytes, box: list[float], path: Path,
                          points: list[list[float]] | None, previous: list[int] | None,
                          threshold: float) -> tuple[list[int], bool]:
        crop = cls._crop(content, box, points)
        fingerprint = list(crop.convert("L").resize(FINGERPRINT_SIZE).getdata())
        if previous and changed_share(fingerprint, previous) < threshold:
            return fingerprint, False
        path.parent.mkdir(parents=True, exist_ok=True)
        crop.save(path, "JPEG", quality=90)
        cls._tidy(path)
        return fingerprint, True

    @classmethod
    def _crop_to(cls, content: bytes, box: list[float], path: Path, points: list[list[float]] | None = None) -> None:
        cls._crop_observation(content, box, path, points, None, 0)

    @staticmethod
    def _tidy(path: Path) -> None:
        """Remove this spot's older cropped pictures, which the AI has long since read."""
        stem = path.stem.rsplit("_", 1)[0]
        cutoff = time.time() - CROP_KEEP_SECONDS
        for old in path.parent.glob(f"{stem}*.jpg"):
            if old == path or not (old.stem == stem or old.stem.rsplit("_", 1)[0] == stem):
                continue
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass

    @classmethod
    def fingerprint_of(cls, content: bytes, box: list[float], points: list[list[float]] | None = None) -> list[int]:
        """A tiny grey thumbnail of the spot, for spotting change without the AI."""
        small = cls._crop(content, box, points).convert("L").resize(FINGERPRINT_SIZE)
        return list(small.getdata())

    async def async_fingerprint(self, camera: str, spot_key: str | None, whole: bool = False) -> list[int] | None:
        """A tiny grey thumbnail of the spot — or, with *whole*, of the whole picture when there's no spot."""
        spot = self.spots.get(spot_key) if spot_key else None
        if spot is None or spot["camera"] != camera:
            if spot_key is not None or not whole:
                return None
            spot = {"camera": camera, "box": [0.0, 0.0, 1.0, 1.0]}
        from .camwake import async_wake

        await async_wake(self.hass, self.options, camera)  # a standby picture would look "unchanged"
        try:
            from homeassistant.components.camera import async_get_image

            image = await async_get_image(self.hass, camera)
            from .stills import async_real_picture

            content = await async_real_picture(self.hass, camera, image.content)  # a stand-in never changes
            return await self.hass.async_add_executor_job(
                self.fingerprint_of, content, spot["box"], spot.get("points")
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("No fingerprint for %s: %s", camera, err)
            return None


def changed_share(a: list[int] | None, b: list[int] | None) -> float:
    """How much of the picture is different, ignoring overall brightness: 0 (same) to 1."""
    if not a or not b or len(a) != len(b):
        return 1.0

    def norm(v: list[int]) -> list[float]:
        mean = sum(v) / len(v)
        spread = (sum((x - mean) ** 2 for x in v) / len(v)) ** 0.5 or 1.0
        return [(x - mean) / spread for x in v]

    na, nb = norm(a), norm(b)
    return sum(1 for x, y in zip(na, nb) if abs(x - y) > 0.8) / len(na)
