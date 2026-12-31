"""The setup doctor says what's set up right and what to fix."""

import pytest

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import DOMAIN


async def test_doctor_finds_what_to_fix(hass: HomeAssistant, hass_ws_client, tmp_path) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    hass.states.async_set("assist_satellite.kitchen", "idle", {"friendly_name": "Kitchen", "supported_features": 3})
    hass.states.async_set("media_player.lounge", "unavailable", {"friendly_name": "Lounge"})
    hass.states.async_set("camera.gate", "unavailable", {"friendly_name": "Gate"})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "speakers": ["assist_satellite.kitchen", "media_player.lounge", "media_player.gone"],
        "drive_camera": "camera.gate", "books": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/doctor"})
    out = (await ws.receive_json())["result"]
    by = {r["name"]: r for r in out["rows"]}
    assert out["status"] == "bad"
    assert by["Voice AI agent"]["status"] == "bad" and by["Voice AI agent"]["fix"]
    assert by["Kitchen"]["status"] == "ok" and by["Lounge"]["status"] == "bad" and by["media_player.gone"]["status"] == "bad"
    assert by["Gate"]["status"] == "warn" and "Sleepy cameras" in by["Gate"]["fix"]
    assert by["Default speaker"]["status"] == "warn"
    assert by["Books folder"]["status"] == "warn"
    (tmp_path / "books").mkdir()
    await ws.send_json({"id": 2, "type": "sentient/doctor"})
    by = {r["name"]: r for r in (await ws.receive_json())["result"]["rows"]}
    assert by["Books folder"]["status"] == "ok"


async def test_a_whole_camera_sensor_for_camera_security_is_flagged(hass: HomeAssistant) -> None:
    """Live 13 Nov: the gate camera's own person sensor (street in view) phoned about passers-by; the gate zone's
    sensor stayed off. The doctor names the zone sensor to use instead."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    from custom_components.sentient.doctor import whole_camera_sensors

    frigate = MockConfigEntry(domain="frigate", entry_id="FRIG")
    frigate.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id="FRIG", identifiers={("frigate", "gate")}, name="Gate")
    reg = er.async_get(hass)
    reg.async_get_or_create("camera", "frigate", "FRIG:camera:gate", device_id=dev.id, config_entry=frigate)
    whole = reg.async_get_or_create("binary_sensor", "frigate", "FRIG:occupancy_sensor:gate_person", device_id=dev.id,
                                    config_entry=frigate).entity_id
    zone = reg.async_get_or_create("binary_sensor", "frigate", "FRIG:occupancy_sensor:Gate_person", device_id=dev.id,
                                   config_entry=frigate).entity_id
    reg.async_get_or_create("binary_sensor", "frigate", "FRIG:occupancy_sensor:Gate_car", device_id=dev.id, config_entry=frigate)
    assert whole_camera_sensors(hass, [whole]) == [(whole, [zone])]
    assert whole_camera_sensors(hass, [zone]) == []  # a zone's own sensor is what's wanted
    from custom_components.sentient.doctor import street_facing_whole_camera

    # live 13 Nov (1.5.10): the garden and shed cameras were flagged, but they're behind the fence
    assert street_facing_whole_camera(hass, {"camera_security_sensors": [whole]}) == [(whole, [zone])]
    assert street_facing_whole_camera(hass, {"camera_security_sensors": [whole], "camera_security_inside": [whole]}) == []


async def test_doctor_gives_background_repair_advice_without_exporting_provider_error(
    hass: HomeAssistant, hass_ws_client
) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    entry.runtime_data.ai.fails_in_row = 999
    entry.runtime_data.ai.last_error = "Sensitive provider payload"
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/doctor"})
    out = (await ws.receive_json())["result"]
    matches = [row for row in out["rows"] if row.get("code") == "background_task_failed"]
    assert len(matches) == 1 and matches[0]["fix"]
    assert "Sensitive provider payload" not in str(out)


async def test_doctor_distinguishes_untried_ai_task_from_unavailable(
    hass: HomeAssistant, hass_ws_client, tmp_path
) -> None:
    """AI Task state is the last activity timestamp, not a connectivity check."""
    from homeassistant.components.ai_task import AITaskEntity, AITaskEntityFeature
    from homeassistant.components.ai_task.const import DATA_COMPONENT
    from homeassistant.setup import async_setup_component

    hass.config.media_dirs = {"local": str(tmp_path)}
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "ai_task", {})

    class SyntheticTask(AITaskEntity):
        _attr_name = "Ollama task"
        _attr_unique_id = "ollama-task"
        _attr_supported_features = AITaskEntityFeature.GENERATE_DATA

        async def _async_generate_data(self, task, chat_log):
            raise AssertionError("Setup Doctor must not generate anything")

    provider = SyntheticTask()
    await hass.data[DATA_COMPONENT].async_add_entities([provider])
    task = provider.entity_id
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            options={"ai_task_entity": task})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    for i, (state, expected) in enumerate([
        ("unknown", "warn"),
        ("unavailable", "bad"),
        (None, "bad"),
        ("2026-12-18T12:00:00+00:00", "ok"),
    ], 1):
        if state is None:
            hass.states.async_remove(task)
        else:
            hass.states.async_set(task, state)
        await ws.send_json({"id": i, "type": "sentient/doctor"})
        rows = (await ws.receive_json())["result"]["rows"]
        row = next(r for r in rows if r["name"] == "AI task entity")
        assert row["status"] == expected, row
        if state == "unknown":
            assert task in row["detail"]
            assert "Test" in row["fix"]


async def test_doctor_blames_frigate_only_in_a_house_that_has_it(hass: HomeAssistant, hass_ws_client) -> None:
    """Issue 542: a house with one Ezviz camera was told Frigate is offline. The broker had kept an old
    "offline" on frigate/available, and nothing would ever replace it, so checking again never cleared it."""
    from types import SimpleNamespace

    from homeassistant.config_entries import ConfigEntryDisabler

    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, options={
        "security_event_evidence": True, "frigate_pipeline_health": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    rt = entry.runtime_data
    assert rt.security_events.tracking
    rt.frigate_health._received(SimpleNamespace(payload="offline", retain=True), "available")
    ws, n = await hass_ws_client(hass), 0

    async def advice():
        nonlocal n
        n += 1
        await ws.send_json({"id": n, "type": "sentient/doctor"})
        return [row["code"] for row in (await ws.receive_json())["result"]["rows"] if row["name"] == "Camera history"]

    assert await advice() == []  # not offline, and not "no camera events" either: only Frigate sends those
    frigate = MockConfigEntry(domain="frigate", disabled_by=ConfigEntryDisabler.USER)
    frigate.add_to_hass(hass)
    assert await advice() == []
    await hass.config_entries.async_remove(frigate.entry_id)
    MockConfigEntry(domain="frigate").add_to_hass(hass)
    assert await advice() == ["camera_source_offline"]
    # Frigate comes back: checking again clears that warning
    rt.frigate_health._received(SimpleNamespace(payload="online", retain=False), "available")
    assert await advice() == ["camera_event_feed_missing"]  # this test house has no MQTT


async def test_doctor_checks_the_actual_preferred_data_task_not_any_ai_entity(hass, hass_ws_client):
    import pytest
    from homeassistant.components.ai_task import AITaskEntity, AITaskEntityFeature
    from homeassistant.components.ai_task.const import DATA_COMPONENT, DATA_PREFERENCES
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "ai_task", {})
    component = hass.data[DATA_COMPONENT]
    preferences = hass.data[DATA_PREFERENCES]

    class SyntheticTask(AITaskEntity):
        def __init__(self, name, features):
            self._attr_name = name
            self._attr_unique_id = name
            self._attr_supported_features = features

        async def _async_generate_data(self, task, chat_log):
            raise AssertionError("No model must be called by Setup Doctor")

    data = SyntheticTask("Synthetic data", AITaskEntityFeature.GENERATE_DATA)
    image = SyntheticTask("Synthetic image", AITaskEntityFeature.GENERATE_IMAGE)
    await component.async_add_entities([data, image])
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    call_id = 0

    async def doctor():
        nonlocal call_id
        call_id += 1
        await ws.send_json({"id": call_id, "type": "sentient/doctor"})
        return next(r for r in (await ws.receive_json())["result"]["rows"] if r["name"] == "AI task entity")

    # A loaded data-capable entity is not Home Assistant's chosen default.
    preferences.async_set_preferences(gen_image_entity_id=image.entity_id, gen_data_entity_id=None)
    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call("ai_task", "generate_data", {"task_name": "probe", "instructions": "not sent"},
                                       blocking=True, return_response=True)
    assert "no preferred entity set" in str(error.value) or getattr(error.value, "translation_key", None) == "no_entity"
    row = await doctor()
    assert row["status"] == "warn" and "No default" in row["detail"]

    preferences.async_set_preferences(gen_data_entity_id=image.entity_id)
    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call("ai_task", "generate_data", {"task_name": "probe", "instructions": "not sent"},
                                       blocking=True, return_response=True)
    assert ("does not support generating data" in str(error.value)
            or getattr(error.value, "translation_key", None) == "generate_data_not_supported")
    row = await doctor()
    assert row["status"] == "bad" and "cannot generate data" in row["detail"]

    preferences.async_set_preferences(gen_data_entity_id="ai_task.removed")
    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call("ai_task", "generate_data", {"task_name": "probe", "instructions": "not sent"},
                                       blocking=True, return_response=True)
    assert "not found" in str(error.value) or getattr(error.value, "translation_key", None) == "entity_not_found"
    row = await doctor()
    assert row["status"] == "bad" and "ai_task.removed" in row["detail"]

    preferences.async_set_preferences(gen_data_entity_id=data.entity_id)
    row = await doctor()
    assert row["status"] == "warn" and data.entity_id in row["detail"]  # last activity unknown, not offline
    hass.states.async_set(data.entity_id, "unavailable", {"friendly_name": data.name})
    row = await doctor()
    assert row["status"] == "bad"
    hass.states.async_set(data.entity_id, "2026-12-18T12:00:00+00:00", {"friendly_name": data.name})
    row = await doctor()
    assert row["status"] == "ok" and row["detail"] == f"Home Assistant's default: {data.name}"

    # Selecting an explicit Sentient task still takes precedence; the Doctor
    # must not alter either HA's preferences or the integration's saved options.
    preferences.async_set_preferences(gen_data_entity_id=None)
    entry.runtime_data.options["ai_task_entity"] = data.entity_id
    row = await doctor()
    assert row["status"] == "ok" and row["detail"] == data.name
    assert preferences.gen_data_entity_id is None and not entry.options.get("ai_task_entity")
    entry.runtime_data.options.pop("ai_task_entity")

    # Preferences can be absent during startup or on older HA versions.
    prefs = hass.data.pop(DATA_PREFERENCES)
    try:
        row = await doctor()
        assert row["status"] == "warn" and "could not be verified" in row["detail"]
        entry.runtime_data.options["ai_task_entity"] = data.entity_id
        row = await doctor()
        assert row["status"] == "ok" and row["detail"] == data.name
        entry.runtime_data.options.pop("ai_task_entity")
    finally:
        hass.data[DATA_PREFERENCES] = prefs
    preferences.async_set_preferences(gen_data_entity_id=data.entity_id)
    from custom_components.sentient.doctor import _ai_task_row
    for chosen in (None, data.entity_id):
        hidden = _ai_task_row(hass, chosen, lambda entity_id: False)
        assert hidden["status"] == "warn" and data.name not in hidden["detail"] and data.entity_id not in hidden["detail"]
    component = hass.data.pop(DATA_COMPONENT)
    try:
        row = _ai_task_row(hass, data.entity_id, lambda entity_id: True)
        assert row["status"] == "warn" and row["detail"] == "The selected AI task could not be verified."
    finally:
        hass.data[DATA_COMPONENT] = component


async def test_default_ai_task_doctor_messages_have_local_translations(hass):
    from custom_components.sentient.phrases import async_load, translate

    await async_load(hass, "pl")
    assert translate("No default data-generating AI task is selected.", "pl") == (
        "Nie wybrano domyślnego zadania AI do generowania danych.")
    assert translate("Home Assistant's default: Granite", "pl") == "Domyślne zadanie Home Assistant: Granite"


@pytest.mark.parametrize("kind", ["image_only", "orphaned"])
async def test_doctor_checks_explicit_task_against_real_generate_data_route(hass, hass_ws_client, kind):
    from homeassistant.components.ai_task import AITaskEntity, AITaskEntityFeature
    from homeassistant.components.ai_task.const import DATA_COMPONENT, DATA_PREFERENCES
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "ai_task", {})
    component = hass.data[DATA_COMPONENT]

    class SyntheticTask(AITaskEntity):
        def __init__(self, name, features):
            self._attr_name = name
            self._attr_unique_id = name
            self._attr_supported_features = features

        async def _async_generate_data(self, task, chat_log):
            raise AssertionError("No generation is needed to diagnose this configuration")

    data = SyntheticTask("Preferred data", AITaskEntityFeature.GENERATE_DATA)
    image = SyntheticTask("Image only", AITaskEntityFeature.GENERATE_IMAGE)
    await component.async_add_entities([data, image])
    preferences = hass.data[DATA_PREFERENCES]
    preferences.async_set_preferences(gen_data_entity_id=data.entity_id)
    task = image.entity_id if kind == "image_only" else "ai_task.orphaned"
    # An image-generation timestamp or orphaned state does not prove a usable
    # Generate Data route even when a different valid default is available.
    hass.states.async_set(task, "2026-12-18T12:00:00+00:00")
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN,
                            options={"ai_task_entity": task})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call("ai_task", "generate_data", {
            "entity_id": task, "task_name": "probe", "instructions": "not sent"},
            blocking=True, return_response=True)
    if kind == "image_only":
        assert ("does not support generating data" in str(error.value)
                or getattr(error.value, "translation_key", None) == "generate_data_not_supported")
    else:
        assert ("not found" in str(error.value) or getattr(error.value, "translation_key", None) == "entity_not_found")

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/doctor"})
    row = next(r for r in (await ws.receive_json())["result"]["rows"] if r["name"] == "AI task entity")
    assert row["status"] == "bad", row
    if kind == "image_only":
        assert "cannot generate data" in row["detail"]
    else:
        assert task in row["detail"]
    assert preferences.gen_data_entity_id == data.entity_id
    assert entry.runtime_data.options["ai_task_entity"] == task
