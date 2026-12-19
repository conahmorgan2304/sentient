"""Sentient's own settings by voice: found by name, read back, changed only after a yes."""

from datetime import timedelta

from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.sentient import voice_settings
from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import Focus
from tests.test_phase3 import _setup


async def _api(hass: HomeAssistant, user_id: str | None = None):
    return await llm.async_get_api(hass, DOMAIN, llm.LLMContext(
        platform="t", context=Context(user_id=user_id), language="en", assistant=None, device_id=None))


async def _call(api, **args):
    return await api.async_call_tool(llm.ToolInput(tool_name="sentient_settings", tool_args=args))


async def test_found_by_name_and_read_out(hass: HomeAssistant):
    await _setup(hass)
    out = await _call(await _api(hass), find="camera pop-ups")
    assert out["settings"][0] == {"setting": "tablet_popups", "name": "Camera pop-ups on tablets", "on": False}
    out = await _call(await _api(hass), find="curiosity")
    assert out["settings"][0]["setting"] == "curiosity"
    out = await _call(await _api(hass), find="instant answers")  # always on: not a switch any more
    assert "instant_answers" not in [s["setting"] for s in out["settings"]]


async def test_changed_only_after_the_read_back_and_a_yes(hass: HomeAssistant):
    entry = await _setup(hass)
    api = await _api(hass)
    early = await _call(api, setting="tablet_popups", turn="on", confirmed=True)  # no read-back yet
    assert early["read_back"] == "Turn on Camera pop-ups on tablets? It's off now."
    voice_settings._offered.clear()
    out = await _call(api, setting="tablet_popups", turn="on")
    assert "read_back" in out and "tablet_popups" not in entry.options
    done = await _call(api, setting="tablet_popups", turn="on", confirmed=True)
    assert done["done"] is True and done["on"] is True
    assert not entry.options.get("tablet_popups")  # saved just after the reply, not mid-turn
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert entry.options["tablet_popups"] is True and entry.runtime_data.options["tablet_popups"] is True
    assert any("Camera pop-ups on tablets: turned on by voice" in i["text"] for i in entry.runtime_data.timeline.items)
    again = await _call(await _api(hass), setting="tablet_popups", turn="on")
    assert "already on" in again["note"]


async def test_safety_and_privacy_settings_stay_on_the_settings_page(hass: HomeAssistant):
    await _setup(hass)
    api = await _api(hass)
    for key in ("critical_alerts", "voice_unlock", "night_watch", "history_from_speakers", "voice_settings"):
        out = await _call(api, setting=key, turn="off" if key != "voice_unlock" else "on")
        assert out["error"] == "That setting can't be changed by voice.", key
    assert "recheck_unconfirmed" not in voice_settings.switches()  # always on
    assert "contextual_followups" not in voice_settings.switches()  # follows conversation_sessions


async def test_guests_and_non_admins_cant_change_settings(hass: HomeAssistant, hass_read_only_user):
    entry = await _setup(hass)
    out = await _call(await _api(hass, hass_read_only_user.id), setting="tablet_popups", turn="on")
    assert out["error"].startswith("Only the household")
    entry.runtime_data.speech.guest_mode = True
    out = await _call(await _api(hass), setting="tablet_popups", turn="on")
    assert out["error"].startswith("Only the household")
    # reading is fine for anyone
    assert (await _call(await _api(hass), find="pop-ups"))["settings"]


async def test_the_switch_removes_the_tool(hass: HomeAssistant):
    await _setup(hass, voice_settings=False)
    api = await _api(hass)
    assert "sentient_settings" not in {t.name for t in api.tools}


def test_the_voice_gets_the_tool_when_settings_come_up():
    focus = Focus()
    for text in ("turn off the camera pop-ups", "is curiosity on?", "switch off the bins check",
                 "what settings can you change?"):
        wanted = focus.tools_for(text)
        assert wanted is None or "sentient_settings" in wanted, text
    wanted = focus.tools_for("turn off the kitchen light")
    assert wanted is None or "sentient_settings" not in wanted
