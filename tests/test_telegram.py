"""Use the Sentient LLM API with registered Telegram contacts and mocked delivery."""

from pathlib import Path
import sys
from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

from homeassistant.components.conversation.chat_log import UserContent, current_chat_log
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.core import Context, SupportsResponse
from homeassistant.helpers import entity_registry as er, llm
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import current_request
from custom_components.sentient.telegram import TOOL_NAME


@pytest.fixture
async def telegram_contact(hass):
    entry = MockConfigEntry(domain="telegram_bot", state=ConfigEntryState.LOADED)
    entry.add_to_hass(hass)
    chat = ConfigSubentry(data=MappingProxyType({"chat_id": 42}), subentry_type="allowed_chat_ids",
                          title="Emma (42)", unique_id="42")
    hass.config_entries.async_add_subentry(entry, chat)
    notify = er.async_get(hass).async_get_or_create("notify", "telegram_bot", "telegram_emma",
                                                    config_entry=entry, config_subentry_id=chat.subentry_id)
    hass.states.async_set(notify.entity_id, "unknown")
    yield entry, chat, notify.entity_id
    entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def _setup(hass, entity, **options):
    assert await async_setup_component(hass, "homeassistant", {})
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, data={"persona": "Nova", "speakers": []},
                            options={"telegram_enabled": True, "telegram_contacts": [entity], "focused_tools": True,
                                     "personal_find_phone": True, **options})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _tool(hass, ctx, history, *, conversation="telegram", tool_name=TOOL_NAME, **args):
    log_token = current_chat_log.set(SimpleNamespace(conversation_id=conversation,
                                                    content=[UserContent(content=text) for text in history]))
    request_token = current_request.set(history[-1])
    try:
        llm_context = llm.LLMContext(platform="test", context=ctx, language="en", assistant="conversation", device_id=None)
        api = await llm.async_get_api(hass, DOMAIN, llm_context)
        if not args:
            return {entry.name for entry in api.tools}
        result = await api.async_call_tool(llm.ToolInput(tool_name=tool_name, tool_args=args))
        return result.data if hasattr(result, "data") else result
    finally:
        current_request.reset(request_token)
        current_chat_log.reset(log_token)


async def test_telegram_requires_a_direct_yes_and_sends_plain_text(hass, hass_admin_user, hass_read_only_user, telegram_contact):
    bot, _, entity = telegram_contact
    await _setup(hass, entity)
    calls = async_mock_service(hass, "telegram_bot", "send_message", response={"chats": [{"chat_id": 42, "message_id": 1}]})
    first = Context(user_id=hass_admin_user.id)
    later = Context(user_id=hass_admin_user.id)
    asked = "Send Emma a Telegram message saying 001 & hello"
    assert TOOL_NAME not in await _tool(hass, Context(), [asked])
    result = await _tool(hass, first, [asked], action="send", contact="emma", message="001 & hello")
    assert "Emma" in result["read_back"] and "001 & hello" in result["read_back"]
    assert not calls
    assert "clear yes" in (await _tool(hass, first, [asked, "yes"], action="confirm"))["error"]
    assert "no Telegram message" in (await _tool(hass, later, [asked, "yes"], conversation="other", action="confirm"))["error"]
    other = Context(user_id=hass_read_only_user.id)
    assert "no Telegram message" in (await _tool(hass, other, [asked, "yes"], action="confirm"))["error"]
    assert "clear yes" in (await _tool(hass, later, [asked, "weather", "yes"], action="confirm"))["error"]
    assert not calls
    assert await _tool(hass, later, [asked, "yes"], action="confirm") == {"success": True, "sent": True, "contact": "Emma", "voice": False}
    assert len(calls) == 1
    assert calls[0].data == {"config_entry_id": bot.entry_id, "chat_id": [42], "message": "001 & hello",
                             "parse_mode": "plain_text", "disable_web_page_preview": True}
    assert calls[0].context.user_id == hass_admin_user.id
    assert "no Telegram message" in (await _tool(hass, later, [asked, "yes"], action="confirm"))["error"]


async def test_telegram_voice_note_uses_tts_and_removes_audio(hass, hass_admin_user, telegram_contact, tmp_path, monkeypatch):
    bot, _, entity = telegram_contact
    await _setup(hass, entity, tts_entity="tts.local")
    hass.states.async_set("tts.local", "ready")
    hass.config.media_dirs["local"] = str(tmp_path)
    hass.config.allowlist_external_dirs.add(str(tmp_path))
    prepare = Mock(return_value="media-source://tts/local")
    synthesise = AsyncMock(return_value=("mp3", b"sample audio"))
    monkeypatch.setitem(sys.modules, "homeassistant.components.tts", SimpleNamespace(
        generate_media_source_id=prepare, async_get_media_source_audio=synthesise, ATTR_PREFERRED_FORMAT="preferred_format",
    ))
    received = []

    async def send_voice(call):
        path = Path(call.data["file"])
        audio = await hass.async_add_executor_job(path.read_bytes)
        assert audio == b"sample audio"
        received.append(call.data)
        return {"chats": [{"chat_id": 42, "message_id": 2}]}

    hass.services.async_register("telegram_bot", "send_voice", send_voice, supports_response=SupportsResponse.OPTIONAL)
    asked = "Send Emma a Telegram voice note saying I'm on my way"
    first = Context(user_id=hass_admin_user.id)
    result = await _tool(hass, first, [asked], action="send", contact="Emma", message="I'm on my way", voice=True)
    assert "voice note" in result["read_back"] and not received
    assert not synthesise.called
    later = Context(user_id=hass_admin_user.id)
    assert await _tool(hass, later, [asked, "yes"], action="confirm") == {"success": True, "sent": True, "contact": "Emma", "voice": True}
    assert received[0]["config_entry_id"] == bot.entry_id and received[0]["chat_id"] == [42] and "target" not in received[0]
    assert prepare.call_args.kwargs["cache"] is False
    assert not list(tmp_path.iterdir())


async def test_telegram_rejects_unlisted_targets_changed_chats_and_ring_requests(hass, hass_admin_user, telegram_contact):
    bot, chat, entity = telegram_contact
    entry = await _setup(hass, entity)
    calls = async_mock_service(hass, "telegram_bot", "send_message", response={"chats": []})
    first = Context(user_id=hass_admin_user.id)
    asked = "Send Emma a message on Telegram"
    failure = await _tool(hass, first, [asked], action="send", contact="123", message="test")
    assert failure["contacts"] == ["Emma"]
    assert "read_back" in await _tool(hass, first, [asked], action="send", contact="Emma", message="test")
    hass.config_entries.async_update_subentry(bot, chat, data={"chat_id": 99})
    later = Context(user_id=hass_admin_user.id)
    assert "contact changed" in (await _tool(hass, later, [asked, "yes"], action="confirm"))["error"]
    assert not calls
    refusal = await _tool(hass, first, ["Ring my phone on Telegram"], tool_name="sentient_find_phone", action="ring")
    assert "Companion app" in refusal["error"]
    assert "sentient_find_phone" in await _tool(hass, first, ["Ring my phone"])
    hass.config_entries.async_update_entry(entry, options={**entry.options, "telegram_enabled": False})
    await hass.async_block_till_done()
    assert TOOL_NAME not in await _tool(hass, first, [asked])


async def test_migration_removes_retired_whatsapp_data_but_keeps_companion_options(hass):
    assert await async_setup_component(hass, "homeassistant", {})
    old = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, minor_version=1,
                          data={"persona": "Nova", "speakers": [], "whatsapp_enabled": True},
                          options={"whatsapp_contacts": "Emma=+447700900123", "whatsapp_message_script": "script.whatsapp",
                                   "whatsapp_call_script": "script.call", "personal_find_phone": True})
    old.add_to_hass(hass)
    assert await hass.config_entries.async_setup(old.entry_id)
    assert old.minor_version == 2 and old.data == {"persona": "Nova", "speakers": []}
    assert old.options["personal_find_phone"] is True
    assert not any(key.startswith("whatsapp_") for key in old.options)


async def test_read_back_question_is_spoken_and_a_sent_message_can_be_called_done(hass):
    """30 Nov live test: the read-back was taken out as an "offer" and "Done, I've sent it" as an unproven claim."""
    from types import SimpleNamespace
    from unittest.mock import patch

    from custom_components.sentient.reliability import _tool_outcome
    from tests.test_voice_sessions_control import agent, request, response

    obj, rt = agent(hass, {"voice_agent": "conversation.primary"})
    rt.telegram_pending = {}
    asked = "Shall I send this Telegram message to Emma: “I'm on my way”?"

    async def model(_agent_id, user_input):
        rt.telegram_pending[("owner", "c")] = SimpleNamespace(turn=user_input.context.id)
        return response(asked)

    with patch.object(obj, "_converse", model):
        result = await obj.async_process(request("Send Emma a Telegram message saying I'm on my way"))
    assert result.response.speech["plain"]["speech"] == asked
    # an earlier turn's draft doesn't excuse a made-up offer in a new turn
    with patch.object(obj, "_converse", AsyncMock(return_value=response(asked))):
        later = await obj.async_process(request("What about now?"))
    assert later.response.speech["plain"]["speech"] != asked
    name, error, ok = _tool_outcome({"tool_name": "sentient_telegram",
                                     "tool_result": {"success": True, "sent": True, "contact": "Emma", "voice": False}})
    assert error is None and ok


async def test_yes_after_a_telegram_read_back_reaches_the_tool(hass):
    """30 Nov live: "Shall I send…" read-back, then "Yes" got "There is no prepared action to confirm"."""
    from time import monotonic
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from tests.test_voice_sessions_control import agent, request, response

    for options in ({"voice_agent": "conversation.primary"}, {"voice_agent": "conversation.primary", "conversation_sessions": True}):
        obj, rt = agent(hass, options)
        rt.telegram_pending = {}
        asked = "Shall I send this Telegram message to Conah: “this is a test”?"
        with patch.object(obj, "_converse", AsyncMock(return_value=response(asked, listen=True))):
            await obj.async_process(request("Send Conah a Telegram message saying this is a test", device=None, user="u1"))
        # with no draft, a yes is still refused (a made-up offer can't be confirmed)
        with patch.object(obj, "_converse", AsyncMock(return_value=response("Sent."))) as model:
            refused = await obj.async_process(request("Yes", device=None, user="u1"))
        assert "no prepared action" in refused.response.speech["plain"]["speech"] and model.await_count == 0
        rt.telegram_pending[("u1|None", "one")] = SimpleNamespace(turn="earlier", until=monotonic() + 60)
        with patch.object(obj, "_converse", AsyncMock(return_value=response("Sent."))) as model:
            sent = await obj.async_process(request("Yes", device=None, user="u1"))
        assert model.await_count == 1 and sent.response.speech["plain"]["speech"] == "Sent."
        # someone else's yes (different user) doesn't reach it
        with patch.object(obj, "_converse", AsyncMock(return_value=response("Sent."))) as model:
            other = await obj.async_process(request("Yes", device=None, user="u2"))
        assert "no prepared action" in other.response.speech["plain"]["speech"] and model.await_count == 0
