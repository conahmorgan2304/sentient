"""Read-only dependency preview must distinguish references and unknown coverage."""
from homeassistant.helpers import area_registry, device_registry, entity_registry
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.dependency_impact import compare, MAX_ROWS


def test_dynamic_and_indirect_references_are_incomplete_without_exporting_payload(hass):
    proposal = {"actions": [{"action": "light.turn_on", "target": {"entity_id": "light.porch"}}]}
    hass.states.async_set("automation.loaded", "on", {"id": "a"})
    hass.states.async_set("automation.outside", "on", {"id": "outside"})
    hass.states.async_set("automation.without_id", "off")
    rows = [{"id": "a", "alias": "private string", "triggers": [{"trigger": "state", "entity_id": "light.porch"}],
             "actions": [{"action": "script.secret", "data": {"token": "{{ secret_token }}"}}]},
            {"id": "blueprint", "use_blueprint": {"path": "private/name.yaml"}}]
    out = compare(hass, proposal, rows)
    assert out["related_count"] == 1
    assert out["related_automations"][0]["automation"] == "automation.loaded"
    assert out["related_automations"][0]["gaps"]
    assert out["editor_rows_with_gaps"] == 2
    assert out["loaded_automations_outside_checked_editor_rows"] == 2
    assert "private string" not in str(out) and "secret_token" not in str(out)
    assert "private/name.yaml" not in str(out)


async def test_registry_selectors_expand_to_candidates_not_confirmed_actions(hass):
    hass_config_entry = MockConfigEntry(domain="test")
    hass_config_entry.add_to_hass(hass)
    area = area_registry.async_get(hass).async_create("Porch")
    devices = device_registry.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=hass_config_entry.entry_id, identifiers={("test", "porch")})
    devices.async_update_device(device.id, area_id=area.id)
    entry = entity_registry.async_get(hass).async_get_or_create(
        "light", "test", "porch", suggested_object_id="porch", device_id=device.id)
    proposal = {"actions": [{"action": "light.turn_on", "target": {"entity_id": entry.entity_id}}]}
    rows = [{"id": "one", "actions": [{"action": "light.turn_off", "target": {"area_id": area.id}}]},
            {"id": "two", "actions": [{"action": "light.turn_off", "target": {"device_id": device.id}}]}]
    result = compare(hass, proposal, rows)
    assert result["related_count"] == 2
    assert all(row["registry_candidates"] and row["gaps"] for row in result["related_automations"])


def test_limits_and_unlocated_old_configuration_are_explicit(hass):
    proposal = {"actions": [{"action": "light.turn_on", "target": {"entity_id": "all", "label_id": "test"}}]}
    rows = [{"id": str(n)} for n in range(MAX_ROWS + 2)]
    result = compare(hass, proposal, rows, "missing")
    assert result["previous_config_unverified"]
    assert result["editor_rows_not_checked"] == 2
    assert result["proposed_gaps"]
