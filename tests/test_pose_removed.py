"""Pose detection was taken out in 2.13.0: updating clears what it kept."""

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.setup import async_setup_component

from custom_components.sentient.const import DOMAIN


async def test_updating_clears_the_pose_settings_token_and_results(hass, hass_storage):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, minor_version=2, data={"persona": "Nova"},
                            options={"pose_replay": True, "pose_provider_token": "x" * 32, "pose_body_checks": True,
                                     "personal_find_phone": True})
    key = f"{DOMAIN}.{entry.entry_id}.body_checks"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {"results": {"a": {"picture": {"jpeg": "abc"}}}}}
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.minor_version == 3
    assert not [name for name in entry.options if name.startswith("pose_")]
    assert entry.options["personal_find_phone"] is True
    assert key not in hass_storage
    assert entry.runtime_data.security_events is not None
