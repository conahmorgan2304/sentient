"""Security check and scenes tool."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.security import check


async def test_security_report(hass: HomeAssistant) -> None:
    assert check(hass)["secure"] is None
    assert "No security sensors" in check(hass)["summary"]
    hass.states.async_set("binary_sensor.back_door", "on", {"device_class": "door", "friendly_name": "Back door"})
    hass.states.async_set("lock.front", "unlocked", {"friendly_name": "Front lock"})
    hass.states.async_set("alarm_control_panel.alarmo", "disarmed", {"friendly_name": "Alarm"})
    r = check(hass)
    assert not r["secure"]
    assert r["summary"] == "Back door is open; Front lock is unlocked. The alarm is off."


async def test_scene_tool(hass: HomeAssistant) -> None:
    from homeassistant.setup import async_setup_component
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity

    assert await async_setup_component(hass, "homeassistant", {})
    async_expose_entity(hass, "conversation", "scene.movie_night", True)
    async_expose_entity(hass, "conversation", "light.lamp", True)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", "speakers": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("scene.movie_night", "unknown", {"friendly_name": "Movie night", "entity_id": ["light.lamp"]})
    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"})
    on = async_mock_service(hass, "scene", "turn_on")
    api = await llm.async_get_api(hass, "sentient", llm.LLMContext(platform="t", context=None, language="en", assistant=None, device_id=None))
    res = await api.async_call_tool(llm.ToolInput(tool_name="sentient_scene", tool_args={}))
    assert getattr(res, "data", res)["scenes"] == [{"name": "Movie night", "contains": ["Lamp"]}]
    res = await api.async_call_tool(llm.ToolInput(tool_name="sentient_scene", tool_args={"name": "movie"}))
    assert getattr(res, "data", res)["scene_on"] == "Movie night" and on[0].data["entity_id"] == "scene.movie_night"


async def test_security_only_reports_current_lock_and_contact_states(hass):
    hass.states.async_set("binary_sensor.gate", "off", {"device_class": "door"})
    report = check(hass)
    assert report["secure"] is True
    assert report["summary"] == "The monitored openings report closed."

    hass.states.async_set("lock.front", "locked", {"restored": True})
    report = check(hass)
    assert report["secure"] is None
    assert report["unknown"][0]["state"] == "unknown"
    assert "report locked" not in report["summary"]


async def test_voice_security_omits_entities_outside_request_access(hass, hass_admin_user):
    from unittest.mock import patch

    from homeassistant.core import Context

    from custom_components.sentient.security import check_for_voice

    hass.states.async_set("binary_sensor.gate", "off", {"device_class": "door"})
    hass.states.async_set("binary_sensor.private", "on", {"device_class": "door", "friendly_name": "Private door"})
    with patch("homeassistant.components.homeassistant.exposed_entities.async_should_expose",
               side_effect=lambda _, __, eid: eid == "binary_sensor.gate"):
        report = await check_for_voice(hass, Context(user_id=hass_admin_user.id))
    assert report["secure"] is None and not report["open"]
    assert "outside this request's access" in report["summary"]
    assert "Private door" not in str(report) and "binary_sensor.private" not in str(report)


async def test_overview_leaves_chosen_contacts_out_without_hiding_them_elsewhere(hass: HomeAssistant) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.setup import async_setup_component

    from custom_components.sentient.security import check_for_voice

    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "speakers": [], "perimeter_ignore": ["binary_sensor.pantry", "lock.front"],
        "sentient_dashboard": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.pantry", "on", {"device_class": "door", "friendly_name": "Pantry door"})
    hass.states.async_set("binary_sensor.back_door", "off", {"device_class": "door", "friendly_name": "Back door"})
    hass.states.async_set("lock.front", "unlocked", {"friendly_name": "Front lock"})
    for eid in ("binary_sensor.pantry", "binary_sensor.back_door", "lock.front"):
        async_expose_entity(hass, "conversation", eid, True)

    report = await check_for_voice(hass, None)
    assert report["open"] == []
    assert "Pantry" not in report["summary"]
    assert "outside this request's access" not in report["summary"]
    # only contact sensors can be left out: a lock listed by hand still counts
    assert [u["entity_id"] for u in report["unlocked"]] == ["lock.front"]
    # the plain check (the leaving check, routines) still sees everything
    assert [o["entity_id"] for o in check(hass)["open"]] == ["binary_sensor.pantry"]

    mind = next(s for s in hass.states.async_all("sensor") if "perimeter_ignore" in s.attributes)
    assert mind.attributes["perimeter_ignore"] == ["binary_sensor.pantry"]


def test_dashboard_is_told_which_contacts_to_leave_out() -> None:
    from custom_components.sentient.dashboard import dashboard_settings

    result = dashboard_settings(
        {"sentient_dashboard": True, "perimeter_ignore": ["binary_sensor.pantry", "binary_sensor.hidden"]},
        lambda eid: eid != "binary_sensor.hidden")
    assert result["settings"]["perimeter_ignore"] == ["binary_sensor.pantry"]
