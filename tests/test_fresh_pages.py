"""An open page asks which page files Sentient serves, so it can load itself again after an update."""

from homeassistant.components import frontend
from homeassistant.core import CoreState, HomeAssistant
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
