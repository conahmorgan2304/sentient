"""Every Settings change is kept with its values before and after, and can be undone (1.77)."""

from homeassistant.core import HomeAssistant

from custom_components.sentient.settings_history import SettingsHistory, changed_by, undo_options
from tests.test_phase3 import _setup


async def _save(hass, ws, group, data, n):
    await ws.send_json({"id": n, "type": "sentient/settings/save", "group": group, "data": data})
    res = await ws.receive_json()
    assert res["success"], res
    await hass.async_block_till_done()


async def test_a_settings_page_change_is_kept_and_undone(hass: HomeAssistant, hass_ws_client, hass_admin_user):
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await _save(hass, ws, "voice", {"mishear_guard": False, "voice_slow_seconds": 6}, 1)
    await ws.send_json({"id": 2, "type": "sentient/settings/history"})
    items = (await ws.receive_json())["result"]["items"]
    assert len(items) == 1
    item = items[0]
    assert item["source"] == "settings" and item["group"] == "voice" and item["undoable"] is True
    assert {c["key"]: (c["before"], c["after"]) for c in item["changes"]} == {
        "mishear_guard": (None, False), "voice_slow_seconds": (None, 6)}
    await ws.send_json({"id": 3, "type": "sentient/settings/undo", "change": item["id"]})
    res = await ws.receive_json()
    assert res["success"] and sorted(res["result"]["restored"]) == ["mishear_guard", "voice_slow_seconds"]
    await hass.async_block_till_done()
    opts = {**entry.data, **entry.options}
    assert opts.get("mishear_guard", True) is True and "voice_slow_seconds" not in entry.options
    await ws.send_json({"id": 4, "type": "sentient/settings/history"})
    items = (await ws.receive_json())["result"]["items"]
    assert [i["source"] for i in items] == ["undo", "settings"]
    assert items[1]["undoable"] is False  # already put back
    assert items[0]["undoable"] is True  # and the undo can be undone


async def test_a_field_changed_again_since_is_left(hass: HomeAssistant, hass_ws_client):
    await _setup(hass)
    ws = await hass_ws_client(hass)
    await _save(hass, ws, "voice", {"mishear_guard": False, "voice_slow_seconds": 6}, 1)
    await _save(hass, ws, "voice", {"voice_slow_seconds": 8}, 2)
    await ws.send_json({"id": 3, "type": "sentient/settings/history"})
    first = (await ws.receive_json())["result"]["items"][-1]
    await ws.send_json({"id": 4, "type": "sentient/settings/undo", "change": first["id"]})
    res = (await ws.receive_json())["result"]
    assert res == {"restored": ["mishear_guard"], "skipped": ["voice_slow_seconds"]}


async def test_voice_changes_are_marked_and_history_survives_a_reload(hass: HomeAssistant, hass_storage):
    entry = await _setup(hass)
    with changed_by("voice"):
        hass.config_entries.async_update_entry(entry, options={**entry.options, "tablet_popups": True})
    await hass.async_block_till_done()
    history = entry.runtime_data.settings_history
    assert history.listing()[0]["source"] == "voice"
    again = SettingsHistory(hass, entry.entry_id)
    await again.async_load()
    assert again.listing()[0]["changes"] == [{"key": "tablet_popups", "before": None, "after": True}]


async def test_only_settings_fields_are_kept(hass: HomeAssistant):
    entry = await _setup(hass)
    hass.config_entries.async_update_entry(entry, options={**entry.options, "hidden_zones": ["a"]})
    await hass.async_block_till_done()
    assert all(c["key"] != "hidden_zones" for i in entry.runtime_data.settings_history.items
               for c in i["changes"])


def test_undo_rules():
    item = {"changes": [{"key": "a", "before": True, "after": False}, {"key": "b", "before": None, "after": 3},
                        {"key": "c", "too_big": True}, {"key": "d", "before": None, "after": "x"}]}
    options, restored, skipped = undo_options(item, {"a": False, "b": 3, "c": "y", "d": "x"}, {"d"})
    assert options == {"a": True, "c": "y", "d": None}
    assert restored == ["a", "b", "d"] and skipped == ["c"]


async def test_undo_does_not_overwrite_a_value_chosen_again_later(hass: HomeAssistant, hass_ws_client):
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await _save(hass, ws, "voice", {"voice_slow_seconds": 6}, 1)
    await _save(hass, ws, "voice", {"voice_slow_seconds": 8}, 2)
    await _save(hass, ws, "voice", {"voice_slow_seconds": 6}, 3)
    await ws.send_json({"id": 4, "type": "sentient/settings/history"})
    newest, _, oldest = (await ws.receive_json())["result"]["items"]
    assert newest["undoable"] is True and oldest["undoable"] is False
    await ws.send_json({"id": 5, "type": "sentient/settings/undo", "change": oldest["id"]})
    assert (await ws.receive_json())["result"] == {"restored": [], "skipped": ["voice_slow_seconds"]}
    assert entry.options["voice_slow_seconds"] == 6


async def test_password_changes_are_never_stored_returned_or_undone(hass: HomeAssistant, hass_storage, hass_ws_client):
    entry = await _setup(hass)
    history = entry.runtime_data.settings_history
    key = "tandoor_token"
    old, new = {key: "synthetic-before"}, {key: "synthetic-after"}
    item = history.record(old, new, {key})
    assert item["changes"] == [{"key": key, "redacted": True}]
    await history.async_save()
    assert "synthetic-" not in str(hass_storage[history._store.key])

    legacy = {**item, "changes": [{"key": key, "before": old[key], "after": new[key]},
                                 {"key": "tablet_popups", "before": True, "after": False}]}
    assert undo_options(legacy, new) == (new, [], [key, "tablet_popups"])
    await history._store.async_save({"items": [legacy]})
    clean = SettingsHistory(hass, entry.entry_id)
    await clean.async_load()
    entry.runtime_data.settings_history = clean
    assert "synthetic-" not in str(hass_storage[clean._store.key])
    assert undo_options(clean.find(item["id"]), {**new, "tablet_popups": False}) == (
        {**new, "tablet_popups": True}, ["tablet_popups"], [key])
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings/history"})
    result = (await ws.receive_json())["result"]
    assert result["items"][0]["changes"][0] == {"key": key, "redacted": True}
    assert "synthetic-" not in str(result)


async def test_settings_page_password_edit_keeps_only_the_fact_it_changed(hass, hass_storage, hass_ws_client):
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await _save(hass, ws, "reading", {"tandoor_token": "synthetic-input"}, 1)
    assert entry.options["tandoor_token"] == "synthetic-input"
    await ws.send_json({"id": 2, "type": "sentient/settings/history"})
    item = (await ws.receive_json())["result"]["items"][0]
    assert item["changes"] == [{"key": "tandoor_token", "redacted": True}]
    assert not item["undoable"]
    assert "synthetic-input" not in str(hass_storage[entry.runtime_data.settings_history._store.key])
    await ws.send_json({"id": 3, "type": "sentient/settings/undo", "change": item["id"]})
    assert (await ws.receive_json())["result"] == {"skipped": ["tandoor_token"], "restored": []}
    assert entry.options["tandoor_token"] == "synthetic-input"
