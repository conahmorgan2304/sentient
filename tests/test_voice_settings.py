"""Sentient's own settings by voice: found by name, read back, changed only after a yes."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from tests.test_guarded_command_reply import assist  # noqa: F401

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


async def test_no_direct_mutation_without_real_conversation(hass, hass_admin_user):
    entry = await _setup(hass)
    for user_id in (None, hass_admin_user.id):
        api = await _api(hass, user_id)
        for confirm in (False, True):
            out = await _call(api, setting="tablet_popups", turn="on", confirmed=confirm)
            assert out["reason"] == "not_allowed"
    assert not entry.options.get("tablet_popups") and not entry.runtime_data.voice_setting_offers


def setting(confirm=False):
    return llm.ToolInput("sentient_settings", {"setting": "tablet_popups", "turn": "on", "confirmed": confirm})


async def _setup_voice(assist, hass):
    turn, rounds, calls, behaviour, expose, rt = assist
    rt.options.update(voice_settings=True, focused_tools=False)
    return turn, rt, hass.config_entries.async_loaded_entries(DOMAIN)[0]


@pytest.mark.parametrize("assist", [DOMAIN], indirect=True)
async def test_real_assist_same_turn_and_later_verified_save(assist, hass, hass_admin_user):
    turn, rt, entry = await _setup_voice(assist, hass)
    context = lambda: Context(user_id=hass_admin_user.id)
    said, listen, cid = await turn("Turn on the Sentient setting camera pop-ups", [setting()],
                                  [setting(True)], "Done, I saved it.", context=context())
    assert said == "Turn on Camera pop-ups on tablets? It's off now."
    assert listen and len(rt.voice_setting_offers) == 1
    assert not entry.options.get("tablet_popups")
    # Different conversation cannot consume it.
    said, _, _ = await turn("Yes", [setting(True)], "Done, I saved it.", context=context())
    assert said != voice_settings.QUEUED
    assert not entry.options.get("tablet_popups")
    # A genuine later user approval can queue one save.
    said, listen, _ = await turn("Yes", [setting(True)], "Done, I saved it.", cid=cid, context=context())
    assert said == voice_settings.QUEUED
    assert not listen and not entry.options.get("tablet_popups")
    assert not any("turned on by voice" in i["text"] for i in rt.timeline.items)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert entry.options["tablet_popups"] is True and entry.runtime_data.options["tablet_popups"] is True
    assert any("Camera pop-ups on tablets: turned on by voice" in i["text"] for i in rt.timeline.items)


@pytest.mark.parametrize("assist", [DOMAIN], indirect=True)
async def test_real_assist_unsigned_and_unapproved_yes(assist, hass):
    turn, rt, entry = await _setup_voice(assist, hass)
    said, _, _ = await turn("Turn on the Sentient setting camera pop-ups", [setting()], [setting(True)],
                            "Done, I saved it.")
    assert said == voice_settings.ADMIN
    assert not rt.voice_setting_offers
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert not entry.options.get("tablet_popups")


@pytest.mark.parametrize("assist", [DOMAIN], indirect=True)
async def test_real_assist_offer_cannot_be_consumed_by_other_principal_or_device(
        assist, hass, hass_admin_user, hass_owner_user):
    turn, rt, entry = await _setup_voice(assist, hass)
    _, _, cid = await turn("Turn on the Sentient setting camera pop-ups", [setting()], "Read-back.",
                            context=Context(user_id=hass_admin_user.id))
    for context, device in ((Context(user_id=hass_owner_user.id), "test_speaker"),
                            (Context(user_id=hass_admin_user.id), "other_speaker")):
        said, _, _ = await turn("Yes", [setting(True)], "Done, I saved it.", cid=cid,
                                context=context, device=device)
        assert said != voice_settings.QUEUED
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert not entry.options.get("tablet_popups")


@pytest.mark.parametrize("assist", [DOMAIN], indirect=True)
async def test_real_assist_confirmation_must_be_plain_yes(assist, hass, hass_admin_user):
    turn, rt, entry = await _setup_voice(assist, hass)
    context = lambda: Context(user_id=hass_admin_user.id)
    _, _, cid = await turn("Turn on the Sentient setting camera pop-ups", [setting()], "I am asking first.",
                            context=context())
    said, _, _ = await turn("Maybe later", [setting(True)], "Done, I saved it.", cid=cid, context=context())
    assert said != voice_settings.QUEUED
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done()
    assert not entry.options.get("tablet_popups")


@pytest.mark.parametrize("assist", [DOMAIN], indirect=True)
async def test_queued_save_rechecks_authority(assist, hass, hass_admin_user):
    turn, rt, entry = await _setup_voice(assist, hass)
    context = lambda: Context(user_id=hass_admin_user.id)
    _, _, cid = await turn("Turn on the Sentient setting camera pop-ups", [setting()], "I am asking first.",
                            context=context())
    said, _, _ = await turn("Yes", [setting(True)], "Done, I saved it.", cid=cid, context=context())
    assert said == voice_settings.QUEUED
    with patch.object(hass.auth, "async_get_user", return_value=None):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
        await hass.async_block_till_done()
    assert not entry.options.get("tablet_popups")
    assert not any("turned on by voice" in i["text"] for i in rt.timeline.items)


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
    assert out["reason"] == "not_allowed"
    entry.runtime_data.speech.guest_mode = True
    out = await _call(await _api(hass), setting="tablet_popups", turn="on")
    assert out["reason"] == "not_allowed"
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
