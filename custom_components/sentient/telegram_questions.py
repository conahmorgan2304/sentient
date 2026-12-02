"""The house's questions, asked on Telegram.

Yes / No questions go out with two buttons; a tap, or the next plain "yes" or "no" typed in that chat, is handled
exactly as it would be on a phone or a speaker (the question's own ``on_answer``, with no AI). Anything else typed
in reply, and every open question (curiosity), goes to the voice agent with the question attached.

Only the one chosen contact can answer, and only a question that is still open: Sentient never reads the rest of the
chat. Home Assistant's own Telegram bot does the sending and receiving; nothing is stored here but the open questions.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CHAT_AGENT,
    CONF_SPEAK_HOUSE_LANGUAGE,
    CONF_TELEGRAM_QUESTION_KINDS,
    CONF_TELEGRAM_QUESTIONS,
    CONF_TELEGRAM_QUESTIONS_SPEAK,
    CONF_TELEGRAM_QUESTIONS_PERSON,
    CONF_TELEGRAM_QUESTIONS_TO,
    CONF_TELEGRAM_QUESTIONS_WHEN,
    CONF_VOICE_AGENT,
    TELEGRAM_QUESTION_KINDS,
)

if TYPE_CHECKING:
    from .notifier import Notifier

_LOGGER = logging.getLogger(__name__)
_BOT = "telegram_bot"
QUESTION_OPEN = timedelta(hours=2)  # an answer later than this does nothing
MAX_OPEN = 20
YES_DATA = "/sentient_yes_"  # callback data of the Yes button, then the question's token
NO_DATA = "/sentient_no_"


def question_kind(source: str | None) -> str:
    """Which of the settings' kinds a question belongs to, from who asked it."""
    source = source or ""
    if source == "curious":
        return "curiosity"
    if source.startswith("offer"):
        return "offers"
    if source == "learning":
        return "routines"
    if source == "trust":
        return "trust"
    return "other"


class TelegramQuestions:
    """Asks questions on the chosen Telegram contact and takes the answers."""

    def __init__(self, hass: HomeAssistant, notifier: Notifier) -> None:
        self.hass = hass
        self.notifier = notifier
        self._open: dict[str, dict[str, Any]] = {}  # token -> the question waiting for an answer
        self._unsubs: list = []

    # ----- settings --------------------------------------------------------------------------------
    @property
    def options(self) -> dict[str, Any]:
        return self.notifier.options

    @property
    def speaks_too(self) -> bool:
        return bool(self.options.get(CONF_TELEGRAM_QUESTIONS_SPEAK))

    def contact(self) -> tuple[str, int] | None:
        """(the bot's config entry id, the chat's id) behind the chosen contact, or None when it isn't usable."""
        entity = self.options.get(CONF_TELEGRAM_QUESTIONS_TO)
        if not self.options.get(CONF_TELEGRAM_QUESTIONS) or not entity:
            return None
        entry = er.async_get(self.hass).async_get(entity)
        if entry is None or entry.platform != _BOT or not entry.config_entry_id:
            return None
        bot = self.hass.config_entries.async_get_entry(entry.config_entry_id)
        chat = bot.subentries.get(entry.config_subentry_id) if bot and entry.config_subentry_id else None
        if (bot is None or bot.domain != _BOT or bot.state is not ConfigEntryState.LOADED or chat is None
                or type(chat_id := chat.data.get("chat_id")) is not int
                or not self.hass.services.has_service(_BOT, "send_message")):
            return None
        return bot.entry_id, chat_id

    def _is_out(self) -> bool:
        """The chosen person is away from home (their phone says so); with none chosen, everyone under Away lights is."""
        if person := self.options.get(CONF_TELEGRAM_QUESTIONS_PERSON):
            state = self.hass.states.get(person)
            return state is not None and state.state not in ("home", "unknown", "unavailable")
        away = getattr(self.notifier, "away", None)
        return bool(away is not None and away.everyone_away())

    def wants(self, source: str | None) -> bool:
        """Should this question go to Telegram (it's switched on, the contact works and the kind is chosen)?"""
        kinds = self.options.get(CONF_TELEGRAM_QUESTION_KINDS)
        kinds = TELEGRAM_QUESTION_KINDS if kinds is None else kinds
        if question_kind(source) not in kinds or self.contact() is None:
            return False
        if self.options.get(CONF_TELEGRAM_QUESTIONS_WHEN) == "away":
            return self._is_out()  # at home, questions are asked in the house as before
        return True

    # ----- lifecycle -------------------------------------------------------------------------------
    @callback
    def async_start(self) -> None:
        self._unsubs = [
            self.hass.bus.async_listen("telegram_callback", self._callback),
            self.hass.bus.async_listen("telegram_text", self._text),
        ]

    @callback
    def async_stop(self) -> None:
        self.invalidate()
        while self._unsubs:
            self._unsubs.pop()()

    def invalidate(self) -> None:
        """Old buttons cannot authorise work after settings change or unload."""
        self._open.clear()

    # ----- asking ----------------------------------------------------------------------------------
    async def async_ask(self, question: str, on_answer: Any, extra_prompt: str | None = None,
                        source: str | None = None) -> bool:
        """Send the question; True once Telegram has taken it."""
        target = self.contact()
        if target is None:
            return False
        token = uuid.uuid4().hex[:10]
        keyboard = [f"Yes:{YES_DATA}{token},No:{NO_DATA}{token}"] if on_answer is not None else None
        message_id = await self._send(target, question, keyboard)
        if message_id is None:
            return False
        now = dt_util.utcnow()
        self._open = {k: v for k, v in self._open.items() if v["until"] > now}
        while len(self._open) >= MAX_OPEN:
            self._open.pop(next(iter(self._open)))
        self._open[token] = {"on_answer": on_answer, "extra": extra_prompt, "asked": question, "until": now + QUESTION_OPEN,
                             "chat": target[1], "message_id": message_id, "kind": question_kind(source)}
        return True

    async def _send(self, target: tuple[str, int], message: str, keyboard: list[str] | None = None) -> int | None:
        """Send one message; its id, or None when Telegram didn't confirm it."""
        data: dict[str, Any] = {"config_entry_id": target[0], "chat_id": [target[1]], "message": message,
                                "parse_mode": "plain_text", "disable_web_page_preview": True}
        if keyboard:
            data["inline_keyboard"] = keyboard
        try:
            response = await self.hass.services.async_call(_BOT, "send_message", data, blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001 - a question that can't be sent is simply spoken or dropped
            _LOGGER.warning("Sentient couldn't ask a question on Telegram: %s", err)
            return None
        for chat in (response or {}).get("chats", []):
            if chat.get("chat_id") == target[1] and chat.get("message_id") is not None:
                return int(chat["message_id"])
        _LOGGER.warning("Sentient couldn't ask a question on Telegram: the bot did not confirm it")
        return None

    async def _say(self, text: str) -> None:
        if (target := self.contact()) is not None and text:
            await self._send(target, text)

    # ----- answers ---------------------------------------------------------------------------------
    def _from_contact(self, event: Event) -> tuple[str, int] | None:
        """The chosen contact, when this event came from that chat through that bot."""
        target = self.contact()
        bot = (event.data.get("bot") or {}).get("config_entry_id")
        if target is None or event.data.get("chat_id") != target[1] or (bot is not None and bot != target[0]):
            return None
        return target

    @callback
    def _callback(self, event: Event) -> None:
        data = str(event.data.get("data") or "")
        for answer, prefix in (("yes", YES_DATA), ("no", NO_DATA)):
            if data.startswith(prefix):
                if self._from_contact(event) is not None:
                    self.hass.async_create_task(self._tapped(data.removeprefix(prefix), answer, event.data))
                return

    async def _tapped(self, token: str, answer: str, data: dict[str, Any]) -> None:
        question = self._open.pop(token, None)
        now = dt_util.utcnow()
        open_ = question is not None and question["until"] > now and question["on_answer"] is not None
        await self._acknowledge(data, "Okay." if open_ else "That question is no longer open.")
        if not open_:
            return
        await self._clear_buttons(question)
        await self._handled(question, answer)

    async def _acknowledge(self, data: dict[str, Any], text: str) -> None:
        """Stop the button's spinner (Telegram shows it until the tap is answered)."""
        target = self.contact()
        if target is None or data.get("id") is None:
            return
        try:
            await self.hass.services.async_call(
                _BOT, "answer_callback_query",
                {"config_entry_id": target[0], "message": text, "callback_query_id": data["id"]}, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Sentient couldn't answer a Telegram button tap: %s", err)

    async def _clear_buttons(self, question: dict[str, Any]) -> None:
        """Take the buttons off an answered question, so it can't be answered twice."""
        target = self.contact()
        if target is None or question.get("message_id") is None:
            return
        try:
            await self.hass.services.async_call(
                _BOT, "edit_replymarkup",
                {"config_entry_id": target[0], "chat_id": target[1], "message_id": question["message_id"],
                 "inline_keyboard": []}, blocking=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Sentient couldn't remove a Telegram question's buttons: %s", err)

    async def _handled(self, question: dict[str, Any], answer: str) -> None:
        generation = self.notifier._generation
        try:
            reply = await question["on_answer"](answer)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Sentient couldn't act on a Telegram answer: %s", err)
            reply = "That didn't work."
        if generation == self.notifier._generation:
            await self._say(reply or "Okay.")

    @callback
    def _text(self, event: Event) -> None:
        text = str(event.data.get("text") or "").strip()
        if text and self._open and self._from_contact(event) is not None:
            self.hass.async_create_task(self._typed(text))

    async def _typed(self, text: str) -> None:
        """A typed reply answers the question asked most recently, if it is still open."""
        now = dt_util.utcnow()
        live = {k: v for k, v in self._open.items() if v["until"] > now}
        self._open = live
        if not live:
            return
        token = max(live, key=lambda k: live[k]["until"])
        question = self._open.pop(token)
        await self._clear_buttons(question)
        generation = self.notifier._generation
        if question["on_answer"] is not None:
            from .answers import classify
            from .language import selected_language

            lang = selected_language(self.hass, self.options) if self.options.get(CONF_SPEAK_HOUSE_LANGUAGE) else None
            if (answer := classify(text, language=lang, asked=question["asked"])) is not None:
                await self._handled(question, answer)
                return
        await self._agent(question, text, generation)

    async def _agent(self, question: dict[str, Any], text: str, generation: int) -> None:
        """Everything that isn't a plain yes or no, and every open question: the voice agent, told what was asked."""
        agent = self.options.get(CONF_VOICE_AGENT) or self.options.get(CONF_CHAT_AGENT)
        if not agent:
            return
        asked = question["asked"]
        if question["on_answer"] is not None:
            prompt = f'The person was asked: "{asked}". Sentient handles their yes or no. Never execute or confirm it yourself.'
        else:
            prompt = (f'You have just asked the person: "{asked}". Handle their reply: if they say yes, do it with your '
                      "tools and confirm in a few words; if no, acknowledge briefly.")
        if question.get("extra"):
            prompt += " " + question["extra"]
        from homeassistant.components import conversation

        from .language import language_prompt, selected_language

        prompt += "\n" + language_prompt(self.hass, self.options)
        try:
            result = await conversation.async_converse(
                self.hass, text, None, Context(), language=selected_language(self.hass, self.options),
                agent_id=agent, extra_system_prompt=prompt)
            reply = ((result.response.speech or {}).get("plain") or {}).get("speech") or ""
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Sentient couldn't pass a Telegram reply to the voice agent: %s", err)
            return
        if generation == self.notifier._generation:
            await self._say(reply)
