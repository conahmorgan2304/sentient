"""1.63.0 faster setup: always-on settings, switches that carry their followers, and the one-tap wizard."""

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient.const import ALWAYS_ON, DOMAIN, FIXED_SETTINGS, FOLLOWS, fixed_settings

from .test_wizard import _house


async def _setup(hass: HomeAssistant, options=None, **data) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={"persona": "Nova", **data},
                            options=options or {})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def test_followers_follow_and_always_on_never_follows():
    assert not set(FOLLOWS) & ALWAYS_ON
    assert not set(FOLLOWS.values()) & FIXED_SETTINGS, "a switch that others follow must stay a switch"
    fix = fixed_settings({"conversation_sessions": True, "instant_answers": False, "contextual_followups": False})
    assert fix["instant_answers"] is True and fix["contextual_followups"] is True
    assert fix["music_transfer"] is False  # music is off, so its follower is too
    assert fixed_settings({**{k: True for k in ALWAYS_ON}, **{k: False for k in FOLLOWS}}) == {}


async def test_an_old_house_gets_always_on_and_followers_set_at_start(hass: HomeAssistant) -> None:
    entry = await _setup(hass, options={"instant_answers": False, "house_ledger": False, "music": True,
                                        "music_transfer": False, "conversation_sessions": False,
                                        "contextual_followups": True, "motion_window": 7})
    opts = {**entry.data, **entry.options}
    assert all(opts[k] is True for k in ALWAYS_ON)
    assert opts["music_transfer"] is True and opts["contextual_followups"] is False
    assert opts["motion_window"] == 7  # nothing else is touched


async def test_settings_offer_none_of_them_and_a_switch_carries_its_followers(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await _setup(hass)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/settings"})
    res = (await ws.receive_json())["result"]
    offered = {f["name"] for g in res["groups"] for f in g["schema"]}
    assert not offered & FIXED_SETTINGS
    assert not set(res["depends"]) & FIXED_SETTINGS
    assert not set(res["depends"].values()) & ALWAYS_ON
    await ws.send_json({"id": 2, "type": "sentient/settings/save", "group": "voice", "data": {"conversation_sessions": True}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    opts = {**entry.data, **entry.options}
    assert all(opts[k] is True for k, parent in FOLLOWS.items() if parent == "conversation_sessions")
    await ws.send_json({"id": 3, "type": "sentient/settings/save", "group": "voice", "data": {"conversation_sessions": False}})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    opts = {**entry.data, **entry.options}
    assert not any(opts[k] for k, parent in FOLLOWS.items() if parent == "conversation_sessions")
    assert opts["instant_answers"] is True  # always on, whatever is saved


async def test_one_tap_wizard_fills_suggestions_but_never_over_a_choice(hass: HomeAssistant, hass_ws_client) -> None:
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    _house(hass)
    hass.states.async_set("ai_task.other", "unknown")
    entry = await _setup(hass, ai_task_entity="ai_task.other")
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "sentient/wizard/quick"})
    res = (await ws.receive_json())["result"]
    opts = {**entry.data, **entry.options}
    assert opts["speakers"] == ["assist_satellite.kitchen"]
    assert opts["door_camera"] == "camera.front_doorbell"
    assert opts["ai_task_entity"] == "ai_task.other"  # already chosen: kept
    assert "speakers" in res["filled"] and "ai_task_entity" not in res["filled"]
    assert not opts.get("wizard_done")  # the person still hears the test line and finishes
