"""Sentient's own page files, served so that an update reaches every screen at once.

Home Assistant's static paths either let a browser keep a file for a month or say nothing about it, and
then the browser decides for itself how long a saved copy will do, so a page could go on running old parts.
"no-cache" lets a browser keep its copy, as long as it asks whether the file has changed before using it.
A copy saved before that was said is never asked about, though: a phone ran a new page with a month-old part of
it. So a page is opened from a folder named after the files it goes with (/sentient_frontend/v-1a2b3c/), and
because the files name each other relative to where they are, all of its parts come from the same update.
"""

from __future__ import annotations

from pathlib import Path
import re

from aiohttp import web
from aiohttp.hdrs import CACHE_CONTROL

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN, FRONTEND_URL

FOLDER = Path(__file__).parent / "frontend"
_UPDATE = re.compile(r"v-[0-9a-f]+/")  # the folder an update's files are asked for in: it only exists in the address


def fingerprint() -> str:
    """Different whenever any page file is, so an open page can tell that it was started with other ones."""
    import hashlib

    digest = hashlib.md5(usedforsecurity=False)
    for path in sorted(p for p in FOLDER.rglob("*") if p.is_file()):
        digest.update(path.relative_to(FOLDER).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def page_address(hass: HomeAssistant, name: str) -> str:
    """Where a page's first file is opened from: a new address for it, and for every file it loads, with each update."""
    pages = hass.data.get(DOMAIN, {}).get("pages")
    return f"{FRONTEND_URL}/v-{pages}/{name}.js" if pages else f"{FRONTEND_URL}/{name}.js"


def _find(filename: str) -> Path | None:
    """The file asked for, or None if there isn't one inside the folder."""
    try:
        path = (FOLDER / _UPDATE.sub("", filename, count=1) if _UPDATE.match(filename) else FOLDER / filename).resolve()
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
