"""Sentient's page files: kept by a browser, but always checked for a newer one."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.sentient.const import FRONTEND_URL
from custom_components.sentient.static import FOLDER, FrontendFiles, _find

HOUSE = f"{FRONTEND_URL}/sentient-dashboard-house.js"


async def test_a_screen_always_asks_for_newer_files(hass: HomeAssistant, hass_client_no_auth) -> None:
    assert await async_setup_component(hass, "http", {})
    hass.http.register_view(FrontendFiles(hass))
    client = await hass_client_no_auth()

    first = await client.get(HOUSE)
    assert first.status == 200
    assert first.headers["Cache-Control"] == "no-cache"
    assert "javascript" in first.headers["Content-Type"]  # a browser refuses a module with any other type
    assert await first.read() == (FOLDER / "sentient-dashboard-house.js").read_bytes()

    # nothing changed: the browser is told to use the copy it has
    again = await client.get(HOUSE, headers={"If-None-Match": first.headers["ETag"]})
    assert again.status == 304

    # folders inside, and an address with a version, work the same
    assert (await client.get(f"{FRONTEND_URL}/i18n/house/en.json?v=1")).headers["Cache-Control"] == "no-cache"


async def test_only_files_in_the_folder_are_served(hass: HomeAssistant, hass_client_no_auth) -> None:
    assert await async_setup_component(hass, "http", {})
    hass.http.register_view(FrontendFiles(hass))
    client = await hass_client_no_auth()
    for name in ("nothing.js", "i18n", "%2e%2e/manifest.json", "..%2fmanifest.json", "%2fetc%2fpasswd"):
        assert (await client.get(f"{FRONTEND_URL}/{name}")).status in (400, 403, 404), name
    assert _find("../manifest.json") is None and _find("/etc/passwd") is None and _find("a\0b") is None


async def test_sentient_serves_its_files_this_way(hass: HomeAssistant, hass_client_no_auth) -> None:
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "sentient", {})
    client = await hass_client_no_auth()
    assert (await client.get(HOUSE)).headers["Cache-Control"] == "no-cache"
