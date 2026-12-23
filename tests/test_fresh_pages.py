"""An open page asks which page files Sentient serves, so it can load itself again after an update."""

from pathlib import Path
import re

from homeassistant.components import frontend
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import static
from custom_components.sentient.const import DOMAIN, FRONTEND_URL

OPTIONS = {"persona": "Nova", "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


def test_the_fingerprint_follows_the_page_files_and_nothing_else(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(static, "FOLDER", tmp_path)
    (tmp_path / "i18n").mkdir()
    (tmp_path / "page.js").write_text("one")
    (tmp_path / "i18n" / "de.json").write_text("{}")
    first = static.fingerprint()
    assert static.fingerprint() == first
    (tmp_path / "i18n" / "de.json").write_text('{"a": "b"}')
    changed = static.fingerprint()
    assert changed != first
    (tmp_path / "new.js").write_text("")
    assert static.fingerprint() not in (first, changed)


async def test_an_open_page_is_told_which_files_are_served(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    client = await hass_ws_client(hass, hass_read_only_access_token)  # a wall tablet's own user is rarely an admin

    async def ask() -> dict:
        await client.send_json_auto_id({"type": "sentient/pages"})
        return (await client.receive_json())["result"]

    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    hass.config.components.add("frontend")
    modules = hass.data[frontend.DATA_EXTRA_MODULE_URL] = frontend.UrlManager(lambda *_: None, [])
    hass.data.setdefault(frontend.DATA_PANELS, {})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    pages = static.fingerprint()
    assert f"{FRONTEND_URL}/sentient-fresh.js?v={pages}" in modules.urls  # with every page, not only Sentient's
    assert await ask() == {"on": True, "pages": pages}
    hass.config_entries.async_update_entry(entry, options={**OPTIONS, "fresh_pages": False})
    await hass.async_block_till_done()
    assert await ask() == {"on": False, "pages": pages}
    hass.set_state(CoreState.starting)
    assert await ask() == {"wait": True}
    hass.set_state(CoreState.running)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await ask() == {"wait": True}


async def test_a_page_and_all_its_parts_come_from_the_same_update(hass: HomeAssistant, hass_client_no_auth) -> None:
    """A phone ran the new Mind page with a month-old copy of the part that draws its map (23 Dec): blank."""
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={**OPTIONS, "sentient_dashboard": True})
    entry.add_to_hass(hass)
    hass.config.components.add("frontend")
    hass.data[frontend.DATA_EXTRA_MODULE_URL] = frontend.UrlManager(lambda *_: None, [])
    panels = hass.data.setdefault(frontend.DATA_PANELS, {})
    assert await async_setup_component(hass, "http", {})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_client_no_auth()  # last: a test client can lock the addresses that are served
    folder = f"{FRONTEND_URL}/v-{static.fingerprint()}/"
    opened = {p.config["_panel_custom"]["name"]: p.config["_panel_custom"]["module_url"] for p in panels.values()
              if (p.config or {}).get("_panel_custom", {}).get("name", "").startswith("sentient-")}
    assert opened == {name: f"{folder}{name}.js" for name in ("sentient-panel", "sentient-dashboard-card")}
    for name in ("sentient-panel-visuals.js", "vendor/three-r170.js", "i18n/de.json"):
        response = await client.get(folder + name)
        assert response.status == 200
        assert await response.read() == (static.FOLDER / name).read_bytes()
    assert (await client.get(f"{FRONTEND_URL}/sentient-panel-visuals.js")).status == 200  # a page still open from before
    assert static._find("v-0a1b2c/../../manifest.json") is None
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_page_files_name_each_other_relative_to_where_they_are() -> None:
    """A fixed address is the same after an update, so a browser may answer it with an old copy."""
    for path in Path(static.FOLDER).glob("*.js"):
        assert not re.search(r"""["'`]/sentient_frontend/[^"'`]*\.js""", path.read_text(encoding="utf-8")), path.name
