"""Self-repair: a stopped integration restarted and checked, an automation pointed at a renamed device."""
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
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


@pytest.mark.parametrize("mode,worked,verified,acts", [
    ("auto", 9, 2, False), ("auto", 2, None, False), ("auto", 5, 1, False),
    ("ask", 5, 5, False), ("off", 5, 5, False),
])
async def test_legacy_repair_counts_never_authorise_a_reload(hass: HomeAssistant, freezer, mode, worked, verified, acts):
    rt = (await _setup(hass, self_repair=mode)).runtime_data
    entry = await _broken(hass, rt)
    record = rt.self_repair.record[entry.entry_id] = {"worked": worked, "failed": 0, "failed_running": 0, "tries": []}
    if verified is not None:
        record["verified_worked"] = verified
    summary = rt.self_repair.summary()
    assert summary["worked"] == worked
    assert summary["verified_worked"] == (verified or 0)
    assert summary["historical_worked_without_verification"] == worked - (verified or 0)
    assert summary["verified_required_per_integration"] == 2
    with await _reload(hass, freezer, entry, True) as reload:
        _look(rt, freezer)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert reload.await_count == acts
    assert len(rt.ideas.open) == (0 if acts or mode == "off" else 1)
    assert record["worked"] == worked
    if mode == "auto":
        assert "worked" not in rt.ideas.listing()[0]["because"]


async def _qualify(hass, freezer):
    freezer.tick(timedelta(minutes=13))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_two_sustained_matching_repairs_earn_permission(hass, freezer):
    rt = (await _setup(hass, self_repair="auto")).runtime_data
    entry = await _broken(hass, rt)
    for trial in range(2):
        entry.mock_state(hass, ConfigEntryState.SETUP_ERROR)
        freezer.tick(timedelta(days=1))  # respect retry limits
        _look(rt, freezer)
        with await _reload(hass, freezer, entry, True) as reload:
            await hass.async_block_till_done(wait_background_tasks=True)
            reload.assert_not_awaited()
            assert (await rt.ideas.async_answer(rt.ideas.open[0]["id"], True))["changed"]
            await _settle(hass, freezer)
            assert rt.self_repair.summary()["qualified_recoveries"] == trial
            assert rt.self_repair.summary()["qualification_pending"] == 1
            await _qualify(hass, freezer)
            assert rt.self_repair.summary()["qualified_recoveries"] == trial + 1
    entry.mock_state(hass, ConfigEntryState.SETUP_ERROR)
    freezer.tick(timedelta(days=1))
    with await _reload(hass, freezer, entry, True) as reload:
        _look(rt, freezer)
        await hass.async_block_till_done(wait_background_tasks=True)
        reload.assert_awaited_once_with(entry.entry_id)
        assert "by itself, because it has worked 2 times before" in str(rt.timeline.items)
        await _settle(hass, freezer)
    assert rt.self_repair.record[entry.entry_id]["verified_worked"] == 3


@pytest.mark.parametrize("change", ["config", "fault", "source", "disabled", "expired", "duplicate", "ask_first", "never"])
async def test_matching_proof_is_revalidated_before_reload(hass, freezer, change):
    rt = (await _setup(hass, self_repair="auto")).runtime_data
    entry = await _broken(hass, rt)
    repair = rt.self_repair
    scope = repair._scope(entry, "setup_error", [])
    now = dt_util.utcnow()
    at = now - timedelta(days=2)
    record = repair.record[entry.entry_id] = {"worked": 2, "verified_worked": 2, "repair_proof": [
        {"scope": scope, "at": at.isoformat()}, {"scope": scope, "at": (at + timedelta(days=1)).isoformat()}]}
    if change == "config":
        freezer.tick(timedelta(seconds=1))
        hass.config_entries.async_update_entry(entry, options={"test": True})
    elif change == "source":
        er.async_get(hass).async_get_or_create("switch", "plugs", "another", config_entry=entry)
    elif change == "fault":
        record["repair_proof"] = [{**r, "scope": repair._scope(entry, "devices_offline", [])} for r in record["repair_proof"]]
    elif change == "disabled":
        repair.options = {**repair.options, "self_repair": "ask"}
    elif change == "expired":
        freezer.tick(timedelta(days=91))
    elif change == "duplicate":
        record["repair_proof"][1] = record["repair_proof"][0].copy()
    elif change == "ask_first":
        from homeassistant.helpers import label_registry as lr

        label = lr.async_get(hass).async_create("Sentient: ask first")
        entity = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)[0]
        er.async_get(hass).async_update_entity(entity.entity_id, labels={label.label_id})
        repair.options = {**repair.options, "ask_first_by_label": True}
    elif change == "never":
        from custom_components.sentient.const import CONF_NEVER_ENTITIES

        entity = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)[0]
        rt.options = {**rt.options, CONF_NEVER_ENTITIES: [entity.entity_id]}
    with await _reload(hass, freezer, entry, True) as reload:
        result = await repair._do_reload({"entry_id": entry.entry_id, "title": "Plugs", "devices": [],
                                         "by_itself": 2, "scope": scope})
        assert "error" in result
        reload.assert_not_awaited()


async def test_relapse_before_revalidation_invalidates_matching_proof(hass, freezer):
    rt = (await _setup(hass, self_repair="auto")).runtime_data
    entry = await _broken(hass, rt)
    repair = rt.self_repair
    scope = repair._scope(entry, "setup_error", [])
    rec = repair.record[entry.entry_id] = {"worked": 1, "verified_worked": 1, "repair_proof": [
        {"scope": scope, "at": (dt_util.utcnow() - timedelta(days=1)).isoformat()}]}
    _look(rt, freezer)
    with await _reload(hass, freezer, entry, True):
        assert (await rt.ideas.async_answer(rt.ideas.open[0]["id"], True))["changed"]
        await _settle(hass, freezer)
        assert repair.summary()["qualification_pending"] == 1
        entry.mock_state(hass, ConfigEntryState.SETUP_ERROR)
        repair.look_at_integrations()
        entry.mock_state(hass, ConfigEntryState.LOADED)
        await _qualify(hass, freezer)
    assert rec["verified_worked"] == 2  # operational history remains
    assert repair.summary()["qualified_recoveries"] == 0
    assert repair.summary()["qualification_pending"] == 0


@pytest.mark.parametrize("domain", ["lock", "alarm_control_panel", "siren"])
async def test_locks_and_alarms_are_only_reported(hass: HomeAssistant, freezer, domain):
    rt = (await _setup(hass, self_repair="auto")).runtime_data
    entry = await _broken(hass, rt, entity_domain=domain)
    rt.self_repair.record[entry.entry_id] = {"worked": 9, "verified_worked": 9, "tries": []}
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


@pytest.mark.parametrize(("readings", "outcome"), [
    (["on", "on", "unknown"], "helped"),
    (["on", "unknown", "unavailable"], "unverified"),
    (["unknown", "unknown", "unknown"], "unverified"),
    (["restored", "assumed", "stale"], "unverified"),
    (["missing", "missing", "missing"], "unverified"),
    (["already_back", "already_back", "unknown"], "unverified"),
    (["unavailable", "unavailable", "unknown"], "did not help"),
    (["unavailable", "unavailable", "on"], "did not help"),
    (["replaced", "unknown", "on"], "unverified"),
    (["link_off", "unknown", "unavailable"], "did not help"),
    (["incidental", "unknown", "unavailable"], "did not help"),
])
async def test_reload_only_learns_from_fresh_same_source_device_readings(hass, freezer, readings, outcome):
    rt = (await _setup(hass)).runtime_data
    entry = await _broken(hass, rt)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    entry.supports_unload = True
    rt.self_repair.record[entry.entry_id] = {"worked": 3, "verified_worked": 1, "tries": []}
    devices, entities, links, incidental = [], [], {}, {}
    for i, reading in enumerate(readings):
        device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("plugs", f"device{i}")})
        entity = er.async_get(hass).async_get_or_create("switch", "plugs", f"plug{i}", config_entry=entry, device_id=device.id)
        devices.append(device.id)
        entities.append(entity)
        hass.states.async_set(entity.entity_id, "on" if reading in ("stale", "already_back") else "unavailable")
        if reading == "link_off":
            link = er.async_get(hass).async_get_or_create("binary_sensor", "plugs", f"connection{i}", config_entry=entry, device_id=device.id)
            links[i] = link.entity_id
            hass.states.async_set(link.entity_id, "off", {"device_class": "connectivity"})
        if reading == "incidental":
            sensor = er.async_get(hass).async_get_or_create("sensor", "plugs", f"incidental{i}", config_entry=entry, device_id=device.id)
            incidental[i] = sensor.entity_id
            hass.states.async_set(sensor.entity_id, "20")
    async def reload(_entry_id):
        return True
    with patch.object(rt.self_repair, "_offline", return_value={entry.entry_id: devices}), patch.object(
        hass.config_entries, "async_reload", AsyncMock(side_effect=reload)
    ) as call:
        _look(rt, freezer)
        [idea] = rt.ideas.listing()
        # The waiting suggestion has stale device metadata; the actual fault must replace it.
        rt.ideas.open[0]["data"]["devices"] = ["obsolete-device"]
        assert (await rt.ideas.async_answer(idea["id"], True))["changed"]
        call.assert_awaited_once_with(entry.entry_id)
        assert rt.ideas.done[-1]["data"]["devices"] == devices
        freezer.tick(timedelta(seconds=1))
        for i, (entity, reading) in enumerate(zip(entities, readings, strict=True)):
            if reading == "missing":
                hass.states.async_remove(entity.entity_id)
            elif reading == "stale":
                pass
            elif reading == "already_back":
                hass.states.async_set(entity.entity_id, "on")
            elif reading == "replaced":
                er.async_get(hass).async_remove(entity.entity_id)
                replacement = er.async_get(hass).async_get_or_create("switch", "plugs", "replacement", config_entry=entry,
                                                                      device_id=devices[i])
                hass.states.async_set(replacement.entity_id, "on")
            elif reading in ("restored", "assumed"):
                hass.states.async_set(entity.entity_id, "on", {"restored" if reading == "restored" else "assumed_state": True})
            elif reading == "link_off":
                hass.states.async_set(entity.entity_id, "on")
                hass.states.async_set(links[i], "off", {"device_class": "connectivity"})
            elif reading == "incidental":
                hass.states.async_set(entity.entity_id, "unavailable")
                hass.states.async_set(incidental[i], "21")
            else:
                hass.states.async_set(entity.entity_id, reading)
        await _settle(hass, freezer)
    assert rt.ideas.done[-1]["outcome"] == outcome
    rec = rt.self_repair.record[entry.entry_id]
    assert rec["worked"] == 3 + int(outcome == "helped")
    assert rec["verified_worked"] == 1 + int(outcome == "helped")
    assert rec.get("failed", 0) == int(outcome == "did not help")
    assert rec.get("failed_running", 0) == int(outcome == "did not help")


@pytest.mark.parametrize("late", ["all_fresh", "stale", "relapse"])
async def test_device_proof_requires_further_readings_from_all_recovered_devices(hass, freezer, late):
    rt = (await _setup(hass)).runtime_data
    entry = await _broken(hass, rt)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    entry.supports_unload = True
    repair = rt.self_repair
    devices = []
    entities = []
    for i in range(3):
        device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("plugs", f"device{i}")})
        entity = er.async_get(hass).async_get_or_create("switch", "plugs", f"device{i}", config_entry=entry, device_id=device.id)
        devices.append(device.id)
        entities.append(entity.entity_id)
        hass.states.async_set(entity.entity_id, "unavailable")
    with patch.object(repair, "_offline", return_value={entry.entry_id: devices}), patch.object(
        hass.config_entries, "async_reload", AsyncMock(return_value=True)
    ) as reload:
        _look(rt, freezer)
        assert (await rt.ideas.async_answer(rt.ideas.open[0]["id"], True))["changed"]
        reload.assert_awaited_once_with(entry.entry_id)
        freezer.tick(timedelta(seconds=1))
        for entity in entities:
            hass.states.async_set(entity, "on")
        await _settle(hass, freezer)
        assert repair.summary()["qualification_pending"] == 1
        freezer.tick(timedelta(seconds=30))
        for i, entity in enumerate(entities):
            if late != "stale" or i != 0:
                hass.states.async_set(entity, "unavailable" if late == "relapse" and i == 0 else "off")
        if late == "relapse":
            repair.look_at_integrations()
            hass.states.async_set(entities[0], "on")
        await _qualify(hass, freezer)
    assert repair.summary()["qualified_recoveries"] == int(late == "all_fresh")
    assert repair.summary()["qualification_pending"] == 0


@pytest.mark.parametrize("evidence", ["primary", "link", "mixed", "single"])
async def test_real_health_group_and_repair_use_the_decisive_integration(hass, freezer, evidence):
    """Shared device records must not turn another integration's reading into a restart suggestion."""
    rt = (await _setup(hass)).runtime_data
    entries = [MockConfigEntry(domain=f"source_{i}", title=f"Source {i}", state=ConfigEntryState.LOADED)
               for i in range(2)]
    for entry in entries:
        entry.add_to_hass(hass)
        entry.supports_unload = True
    devices, entities = dr.async_get(hass), er.async_get(hass)
    device_ids, main_ids, signal_ids = [], [], []
    expected_entry = None
    for i in range(3):
        identifier = {("shared", str(i))}
        device = devices.async_get_or_create(config_entry_id=entries[0].entry_id, identifiers=identifier,
                                             name=f"Shared device {i}")
        if evidence == "single":
            correct, wrong = entries
        else:
            shared = devices.async_get_or_create(config_entry_id=entries[1].entry_id, identifiers=identifier)
            assert shared.id == device.id
            device = shared
            if getattr(device, "config_entries", None) is not None:
                assert device.config_entries == {entry.entry_id for entry in entries}
            # Make the baseline's arbitrary device association the healthy integration
            # regardless of registry set order on this Home Assistant version.
            arbitrary = getattr(device, "config_entry_id", None) or next(iter(device.config_entries))
            wrong = next(entry for entry in entries if entry.entry_id == arbitrary)
            correct = next(entry for entry in entries if entry.entry_id != arbitrary)
        assert expected_entry in (None, correct)
        expected_entry = correct
        device_ids.append(device.id)
        if evidence == "link":
            main = entities.async_get_or_create("switch", wrong.domain, f"main{i}", config_entry=wrong,
                                                 device_id=device.id)
            hass.states.async_set(main.entity_id, "on")
            link = entities.async_get_or_create("binary_sensor", correct.domain, f"link{i}", config_entry=correct,
                                                 device_id=device.id, entity_category=er.EntityCategory.DIAGNOSTIC)
            hass.states.async_set(link.entity_id, "off", {"device_class": "connectivity"})
            signal_ids.append(link.entity_id)
        else:
            main = entities.async_get_or_create("switch", correct.domain, f"main{i}", config_entry=correct,
                                                 device_id=device.id)
            hass.states.async_set(main.entity_id, "unavailable")
            main_ids.append(main.entity_id)
            signal_ids.append(main.entity_id)
            if evidence == "mixed":
                other = entities.async_get_or_create("light", wrong.domain, f"other{i}", config_entry=wrong,
                                                      device_id=device.id)
                hass.states.async_set(other.entity_id, "unavailable")
                main_ids.append(other.entity_id)
            elif evidence != "single":
                sensor = entities.async_get_or_create("sensor", wrong.domain, f"other{i}", config_entry=wrong,
                                                       device_id=device.id, entity_category=er.EntityCategory.DIAGNOSTIC)
                hass.states.async_set(sensor.entity_id, "20")

    freezer.tick(timedelta(hours=1))
    for eid in main_ids:
        rt.health._checked[eid] = dt_util.utcnow()  # already checked real previous history
        rt.health._never.pop(eid, None)
    offline = [i for i in rt.health.async_check() if i["kind"] == "offline"]
    assert {i["device_id"] for i in offline} == set(device_ids)
    rt.self_repair.look_at_integrations()
    freezer.tick(timedelta(minutes=40))
    rt.self_repair.look_at_integrations()
    ideas = [i for i in rt.ideas.open if i["kind"] == "repair_reload"]
    if evidence == "mixed":
        assert not ideas
        assert not any(i.get("why") for i in offline)
        assert rt.self_repair.faults() == {}
    else:
        assert len(ideas) == 1
        assert ideas[0]["data"]["entry_id"] == expected_entry.entry_id
        assert all(expected_entry.title in i.get("why", "") for i in offline)
        assert set(ideas[0]["data"]["devices"]) == set(device_ids)
        # The devices recover after the health report, but before approval.
        # Stale health metadata must not cause even an approved restart.
        for eid in signal_ids:
            hass.states.async_set(eid, "on", dict(hass.states.get(eid).attributes))
        assert any(i["kind"] == "offline" for i in rt.health.all_issues)
        assert not rt.self_repair.faults()
        with patch.object(hass.config_entries, "async_reload", AsyncMock()) as reload:
            await rt.ideas.async_answer(ideas[0]["id"], True)
            reload.assert_not_awaited()
