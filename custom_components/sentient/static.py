"""Sentient's own page files, served so that an update reaches every screen at once.

Home Assistant's static paths either let a browser keep a file for a month or say nothing about it, and
then the browser decides for itself how long a saved copy will do. A page's first file has its version in
its address, but the files that one loads don't, so a wall tablet could go on running the old ones.
"no-cache" lets a browser keep its copy, as long as it asks whether the file has changed before using it.
"""

from __future__ import annotations

from pathlib import Path

from aiohttp import web
from aiohttp.hdrs import CACHE_CONTROL

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import FRONTEND_URL

FOLDER = Path(__file__).parent / "frontend"


def fingerprint() -> str:
    """Different whenever any page file is, so an open page can tell that it was started with other ones."""
    import hashlib

    digest = hashlib.md5(usedforsecurity=False)
    for path in sorted(p for p in FOLDER.rglob("*") if p.is_file()):
        digest.update(path.relative_to(FOLDER).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def _find(filename: str) -> Path | None:
    """The file asked for, or None if there isn't one inside the folder."""
    try:
        path = (FOLDER / filename).resolve()
        return path if path.is_relative_to(FOLDER.resolve()) and path.is_file() else None
    except (OSError, ValueError):
        return None


class FrontendFiles(HomeAssistantView):
    """The files behind Sentient's pages and cards; like any page's code, they need no sign-in."""

    url = FRONTEND_URL + "/{filename:.+}"
    name = "sentient:frontend"
    requires_auth = False
    cors_allowed = True

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request, filename: str) -> web.StreamResponse:
        path = await self._hass.async_add_executor_job(_find, filename)
        if path is None:
            raise web.HTTPNotFound
        return web.FileResponse(path, headers={CACHE_CONTROL: "no-cache"})
