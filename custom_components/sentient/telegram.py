"""Confirmed Telegram messages and voice notes through Home Assistant's bot."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import monotonic

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.conversation.chat_log import current_chat_log
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
import voluptuous as vol

from .const import CONF_TTS_ENTITY
from .llm_api import _household_private, _owner, _runtime, _Tool
from .sessions import YES

TOOL_NAME = "sentient_telegram"
_LOGGER = logging.getLogger(__name__)
_BOT = "telegram_bot"
_TELEGRAM = re.compile(r"\btelegram\b", re.I)
_SEND = re.compile(r"\b(?:send|text|message|tell)\b|^\s*(?:please\s+|(?:can|could|would) you\s+)?telegram\s+", re.I)
_VOICE_NOTE = re.compile(r"\b(?:voice (?:note|message)|audio (?:note|message))\b", re.I)
_WAIT_SECONDS = 180
_PENDING_LIMIT = 30


@dataclass(frozen=True)
class Recipient:
    entity_id: str
    name: str
    bot_id: str
    chat_id: int


@dataclass(frozen=True)
class Draft:
    recipient: Recipient
    message: str
    voice: bool
    turn: str
    request: str
    until: float


def _recipient(hass, user, entity_id: str) -> Recipient | None:
    state = hass.states.get(entity_id)
    entry = er.async_get(hass).async_get(entity_id)
    if (state is None or state.state == STATE_UNAVAILABLE or state.domain != "notify" or entry is None
            or entry.platform != _BOT or not user.permissions.check_entity(entity_id, POLICY_CONTROL)):
        return None
    bot = hass.config_entries.async_get_entry(entry.config_entry_id) if entry.config_entry_id else None
    chat = (bot.subentries.get(entry.config_subentry_id)
            if bot and bot.domain == _BOT and bot.state is ConfigEntryState.LOADED else None)
    if chat is None or type(chat_id := chat.data.get("chat_id")) is not int:
        return None
    return Recipient(entity_id, entry.name or chat.title.removesuffix(f" ({chat_id})") or state.name, bot.entry_id, chat_id)


def _write_voice_file(directory: str, extension: str, audio: bytes) -> str:
    with NamedTemporaryFile(dir=directory, prefix=".sentient-telegram-", suffix=f".{extension}", delete=False) as file:
        try:
            file.write(audio)
        except OSError:
            Path(file.name).unlink(missing_ok=True)
            raise
        return file.name


def _remove_voice_file(filename: str) -> None:
    try:
        Path(filename).unlink(missing_ok=True)
    except OSError:
        _LOGGER.warning("Could not remove a temporary Telegram voice note")


async def _voice_file(hass, options, message: str) -> str:
    from homeassistant.components.tts import ATTR_PREFERRED_FORMAT, async_get_media_source_audio, generate_media_source_id

    from .speech import tts_language

    engine = options.get(CONF_TTS_ENTITY)
    state = hass.states.get(engine) if engine else None
    if state is None or state.state == STATE_UNAVAILABLE:
        raise HomeAssistantError("Select an available text-to-speech engine in Sentient to send voice notes.")
    directory = hass.config.media_dirs.get("local")
    if not directory or not hass.config.is_allowed_path(directory):
        raise HomeAssistantError("Telegram voice notes need Home Assistant's local media directory to allow file access.")
    try:
        media = generate_media_source_id(hass, message, engine, tts_language(hass, engine),
                                         {ATTR_PREFERRED_FORMAT: "mp3"}, cache=False)
        async with asyncio.timeout(45):
            extension, audio = await async_get_media_source_audio(hass, media)
        if extension not in {"ogg", "opus", "mp3", "m4a"} or not audio:
            raise HomeAssistantError("Choose a text-to-speech engine that produces OGG Opus, MP3 or M4A voice notes.")
        writing = hass.async_add_executor_job(_write_voice_file, directory, extension, audio)
        try:
            return await asyncio.shield(writing)
        except asyncio.CancelledError:
            # The file may still be written after Assist cancels the reply.
            def remove_when_written(result) -> None:
                if not result.cancelled() and result.exception() is None:
                    hass.async_add_executor_job(_remove_voice_file, result.result())

            writing.add_done_callback(remove_when_written)
            raise
    except (OSError, ValueError, TimeoutError) as err:
        raise HomeAssistantError("Home Assistant could not prepare the Telegram voice note.") from err


class TelegramTool(_Tool):
    name = TOOL_NAME
    acts = True
    description = (
        "Send a Telegram message or a voice note when the signed-in person explicitly asks for Telegram. "
        "Use action=send with a configured contact name and the exact message. Choose voice=true only when the person "
        "asks for a voice note. Read back the proposal and wait for a separate yes before action=confirm. "
        "For no or cancel, use action=cancel."
    )
    parameters = vol.Schema({
        vol.Required("action"): vol.In(("send", "confirm", "cancel")),
        vol.Optional("contact"): vol.All(cv.string, vol.Length(min=1, max=120)),
        vol.Optional("message"): vol.All(cv.string, vol.Length(min=1, max=1000)),
        vol.Optional("voice", default=False): cv.boolean,
    })

    async def async_call(self, hass, tool_input, llm_context):
        runtime = _runtime(hass)
        context = llm_context.context
        chat = current_chat_log.get()
        if (runtime is None or not context or not context.user_id or chat is None
                or _household_private(hass, llm_context) or not runtime.options.get("telegram_enabled")):
            return {"error": "Use Telegram from a signed-in Home Assistant conversation with Telegram enabled."}
        user = await hass.auth.async_get_user(context.user_id)
        if not user or not user.is_active or user.system_generated:
            return {"error": "Sign in with your Home Assistant account to use Telegram."}
        options = runtime.options
        if not options.get("telegram_enabled") or _household_private(hass, llm_context):
            return {"error": "Telegram is unavailable in this conversation."}

        utterances = [item.content for item in chat.content if getattr(item, "role", "") == "user" and item.content]
        if not utterances:
            return {"error": "Ask for a Telegram message in this conversation first."}
        request = utterances[-1]
        args = tool_input.tool_args
        action = args["action"]
        key = (_owner(llm_context), chat.conversation_id)
        now = monotonic()
        pending = runtime.telegram_pending
        for expired in [owner for owner, draft in pending.items() if draft.until <= now]:
            pending.pop(expired)

        if action == "cancel":
            return {"cancelled": pending.pop(key, None) is not None}
        targets = options.get("telegram_contacts") or []
        if action == "confirm":
            draft = pending.get(key)
            if not draft:
                return {"error": "There is no Telegram message waiting in this conversation."}
            if (context.id == draft.turn or len(utterances) < 2 or utterances[-2] != draft.request
                    or not YES.fullmatch(request.strip())):
                return {"error": "Reply with a clear yes directly after the Telegram read-back."}
            entity = draft.recipient.entity_id
            if entity not in targets or _recipient(hass, user, entity) != draft.recipient:
                return {"error": "The Telegram contact changed or is unavailable. Ask again once it is available."}
            pending.pop(key)
            return await self._send(hass, runtime, options, llm_context, draft)

        if not _TELEGRAM.search(request) or not _SEND.search(request):
            return {"error": "Ask explicitly to send a message on Telegram."}
        voice = args["voice"]
        if voice and not _VOICE_NOTE.search(request):
            return {"error": "Ask explicitly for a voice note to send audio on Telegram."}
        contact = args.get("contact", "").strip().casefold()
        contacts = [recipient for entity in targets if (recipient := _recipient(hass, user, entity))]
        matching = [recipient for recipient in contacts if contact in {recipient.name.casefold(), recipient.entity_id}]
        if len(matching) != 1:
            return {"error": "Choose one Telegram contact from Sentient's settings.",
                    "contacts": [recipient.name for recipient in contacts]}
        recipient = matching[0]
        message = args.get("message", "").strip()
        if not message:
            return {"error": "Provide the message you want to send."}
        if len(pending) >= _PENDING_LIMIT and key not in pending:
            pending.pop(next(iter(pending)))
        pending[key] = Draft(recipient, message, voice, context.id, request, now + _WAIT_SECONDS)
        kind = "voice note" if voice else "message"
        return {"read_back": f"Send this Telegram {kind} to {recipient.name}: “{message}”?",
                "next": "Read it back and wait for a separate clear yes before confirming."}

    async def _send(self, hass, runtime, options, llm_context, draft: Draft) -> dict:
        recipient = draft.recipient
        context = llm_context.context
        data = {"config_entry_id": recipient.bot_id, "chat_id": [recipient.chat_id]}  # "target" is being removed by Home Assistant (repair, 30 Nov)
        service = "send_voice" if draft.voice else "send_message"
        if not hass.services.has_service(_BOT, service):
            return {"error": "The Home Assistant Telegram bot action is unavailable."}
        filename = None
        try:
            if draft.voice:
                filename = await _voice_file(hass, options, draft.message)
                user = await hass.auth.async_get_user(context.user_id)
                if (runtime.options is not options or _household_private(hass, llm_context)
                        or not user or not user.is_active or _recipient(hass, user, recipient.entity_id) != recipient):
                    return {"error": "The Telegram contact changed or is unavailable. Ask again once it is available."}
                data["file"] = filename
            else:
                data.update(message=draft.message, parse_mode="plain_text", disable_web_page_preview=True)
            try:
                response = await hass.services.async_call(
                    _BOT, service, data, context=context, blocking=True, return_response=True,
                )
            except HomeAssistantError:
                return {"error": "Telegram did not confirm the message. Check the bot and the recipient's chat in Home Assistant."}
            if not response or not any(chat.get("chat_id") == recipient.chat_id and chat.get("message_id") is not None
                                       for chat in response.get("chats", [])):
                return {"error": "Telegram did not confirm the message. Check the bot and the recipient's chat in Home Assistant."}
            # "success" lets the reply check accept "Done, I've sent it" (30 Nov: it was replaced by "couldn't confirm")
            return {"success": True, "sent": True, "contact": recipient.name, "voice": draft.voice}
        finally:
            if filename:
                await hass.async_add_executor_job(_remove_voice_file, filename)
