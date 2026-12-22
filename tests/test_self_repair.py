"""Self-repair: a stopped integration restarted and checked, an automation pointed at a renamed device."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.sentient.self_repair import swap
from tests.test_brain import _setup
from tests.test_thinker import PORCH, _automations


async def _broken(hass, rt, domain="plugs", entity_domain="switch"):
    entry = MockConfigEntry(domain=domain, title="Plugs", state=ConfigEntryState.SETUP_ERROR)
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(entity_domain, domain, "1", config_entry=entry)
    rt.self_repair._started = dt_util.utcnow() - timedelta(hours=1)
    return entry


def _look(rt, freezer, minutes=40):
    rt.self_repair.look_at_integrations()
    freezer.tick(timedelta(minutes=minutes))
    rt.self_repair.look_at_integrations()


async def _reload(hass, freezer, entry, works):
    async def reload(_entry_id):
        entry.mock_state(hass, ConfigEntryState.LOADED if works else ConfigEntryState.SETUP_ERROR)
        return works

    return patch.object(hass.config_entries, "async_reload", AsyncMock(side_effect=reload))


async def _settle(hass, freezer):
    freezer.tick(timedelta(seconds=200))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_stopped_integration_is_suggested_restarted_and_checked(hass: HomeAssistant, freezer):
    rt = (await _setup(hass)).runtime_data
    entry = await _broken(hass, rt)
    rt.self_repair.look_at_integrations()
    assert rt.ideas.listing() == []  # it may still come right by itself
    _look(rt, freezer)
    [idea] = rt.ideas.listing()
    assert idea["change"] == "Restart the Plugs integration"
    with await _reload(hass, freezer, entry, True) as reload:
        assert (await rt.ideas.async_answer(idea["id"], True))["changed"]
        assert "error" in await rt.ideas.async_answer(idea["id"], True)
        reload.assert_awaited_once_with(entry.entry_id)
        assert rt.ideas.done[-1]["outcome"] is None  # not claimed until it's looked
        await _settle(hass, freezer)
    assert rt.ideas.done[-1]["outcome"] == "helped" and rt.self_repair.record[entry.entry_id]["worked"] == 1


async def test_it_gives_up_when_restarting_doesnt_help(hass: HomeAssistant, freezer):
    rt = (await _setup(hass)).runtime_data
    entry = await _broken(hass, rt)
    for _ in range(2):
        freezer.tick(timedelta(hours=2))
        _look(rt, freezer)
        with await _reload(hass, freezer, entry, False):
            await rt.ideas.async_answer(rt.ideas.open[0]["id"], True)
            await _settle(hass, freezer)
        assert rt.ideas.done[-1]["outcome"] == "did not help"
    freezer.tick(timedelta(hours=2))
    _look(rt, freezer)
    assert rt.ideas.listing() == [] and "still isn't right after 2 restarts" in rt.self_repair.issues()[0]["text"]
    assert any("still isn't right" in line for line in (rt.health.async_check(), rt.health.describe())[1])


@pytest.mark.parametrize("mode,worked,acts", [("auto", 2, True), ("auto", 1, False), ("ask", 5, False), ("off", 5, False)])
async def test_by_itself_only_when_chosen_and_proven(hass: HomeAssistant, freezer, mode, worked, acts):
    rt = (await _setup(hass, self_repair=mode)).runtime_data
    entry = await _broken(hass, rt)
    rt.self_repair.record[entry.entry_id] = {"worked": worked, "failed": 0, "failed_running": 0, "tries": []}
    with await _reload(hass, freezer, entry, True) as reload:
        _look(rt, freezer)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert reload.await_count == acts
    assert len(rt.ideas.open) == (0 if acts or mode == "off" else 1)
    if acts:
        assert "by itself" in str(rt.timeline.items)
        await _settle(hass, freezer)


@pytest.mark.parametrize("domain", ["lock", "alarm_control_panel", "siren"])
async def test_locks_and_alarms_are_only_reported(hass: HomeAssistant, freezer, domain):
    rt = (await _setup(hass, self_repair="auto")).runtime_data
    entry = await _broken(hass, rt, entity_domain=domain)
    rt.self_repair.record[entry.entry_id] = {"worked": 9, "tries": []}
    with await _reload(hass, freezer, entry, True) as reload:
        _look(rt, freezer)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert (await rt.self_repair._do_reload({"entry_id": entry.entry_id, "title": "x", "devices": []}))["error"]
        reload.assert_not_awaited()
    assert rt.ideas.open == [] and "won't restart it myself" in rt.self_repair.issues()[0]["text"]


async def test_come_right_by_itself_or_switched_off_clears_it(hass: HomeAssistant, freezer):
    sentient = await _setup(hass)
    rt = sentient.runtime_data
    entry = await _broken(hass, rt)
    _look(rt, freezer)
    assert rt.ideas.open
    entry.mock_state(hass, ConfigEntryState.LOADED)
    rt.self_repair.look_at_integrations()
    assert rt.ideas.open == []
    entry.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    _look(rt, freezer)
    assert rt.ideas.open
    hass.config_entries.async_update_entry(sentient, options={**sentient.options, "self_repair": "off"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert rt.ideas.open == [] and rt.self_repair.issues() == []


# ----- automations ---------------------------------------------------------------------------
def test_only_the_whole_name_is_swapped():
    old = {"entity_id": ["light.porch", "light.porch_2"], "value_template": "{{ is_state('light.porch','on') and states.light.porch.state }}"}
    new = swap(old, "light.porch", "light.front")
    assert new["entity_id"] == ["light.front", "light.porch_2"] and "is_state('light.front'" in new["value_template"]


async def test_a_renamed_device_is_followed_into_its_automation(hass: HomeAssistant, tmp_path):
    hass.config.config_dir = str(tmp_path)
    path, patcher = await _automations(hass, [PORCH])
    try:
        ents = er.async_get(hass)
        ents.async_get_or_create("light", "demo", "p", suggested_object_id="lantern")
        rt = (await _setup(hass)).runtime_data
        rt.self_repair._started = dt_util.utcnow() - timedelta(hours=1)
        hass.states.async_remove("light.porch")
        ents.async_update_entity("light.lantern", new_entity_id="light.porch")
        await hass.async_block_till_done()
        assert await rt.self_repair.async_look() == {"checked": 1, "broken": 0}
        ents.async_update_entity("light.porch", new_entity_id="light.front_door")
        await hass.async_block_till_done()
        await rt.self_repair.async_look()
        [idea] = rt.ideas.listing()
        assert "at light.front_door instead of light.porch" in idea["change"] and "was renamed" in idea["because"]
        assert (await rt.ideas.async_answer(idea["id"], True)).get("changed"), rt.timeline.items[-1]
        assert (await hass.async_add_executor_job(load_yaml, path))[0]["actions"][0]["target"]["entity_id"] == "light.front_door"
        assert (await rt.self_repair.async_look())["broken"] == 0
        assert (await rt.ideas.async_undo())["changed"]
        assert (await hass.async_add_executor_job(load_yaml, path))[0] == PORCH
    finally:
        patcher.stop()


async def test_a_missing_device_waits_a_day_and_a_poor_match_is_only_said(hass: HomeAssistant, freezer, tmp_path):
    hass.config.config_dir = str(tmp_path)
    _path, patcher = await _automations(hass, [PORCH])
    try:
        rt = (await _setup(hass)).runtime_data
        rt.self_repair._started = dt_util.utcnow() - timedelta(hours=1)
        hass.states.async_remove("light.porch")
        await rt.self_repair.async_look()
        assert rt.self_repair.issues() == []
        freezer.tick(timedelta(hours=25))
        await rt.self_repair.async_look()
        assert rt.ideas.open == [] and "uses light.porch, which no longer exists" in rt.self_repair.issues()[0]["text"]
        hass.states.async_set("light.porch_1", "off")
        await rt.self_repair.async_look()
        assert "closest match" in rt.ideas.listing()[0]["because"]
    finally:
        patcher.stop()


async def test_an_edit_that_doesnt_load_is_put_back(hass: HomeAssistant, tmp_path):
    from custom_components.sentient.self_repair import async_change_automation

    hass.config.config_dir = str(tmp_path)
    path, patcher = await _automations(hass, [PORCH])
    try:
        bad = await async_change_automation(hass, "porch", PORCH, {"triggers": [{"trigger": "nonsense"}]})
        assert "nothing was saved" in bad["error"] and await hass.async_add_executor_job(load_yaml, path) == [PORCH]
        with patch("custom_components.sentient.skills.async_activate", AsyncMock(side_effect=[{"loaded": False}, {"loaded": True}])):
            out = await async_change_automation(hass, "porch", PORCH, {"mode": "restart"})
        assert "put it back" in out["error"] and await hass.async_add_executor_job(load_yaml, path) == [PORCH]
    finally:
        patcher.stop()
