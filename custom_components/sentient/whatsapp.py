"""Confirmed WhatsApp actions through scripts configured in Home Assistant."""

from __future__ import annotations

from dataclasses import dataclass
import re
from time import monotonic

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.conversation.chat_log import current_chat_log
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
import voluptuous as vol

from .focus import WHATSAPP_WORD, whatsapp_requested
from .llm_api import _household_private, _owner, _runtime, _Tool
from .sessions import YES

TOOL_NAME = "sentient_whatsapp"
_REQUEST = {"send": re.compile(r"\b(?:send|text|message|tell)\b|^\s*(?:please\s+|(?:can|could|would) you\s+)?"
                               + WHATSAPP_WORD + r"\s+", re.I),
            "call": re.compile(r"\b(?:call|ring|phone|dial)\b", re.I)}
_NUMBER = re.compile(r"\+[1-9][0-9]{6,14}\Z")
_WAIT_SECONDS = 180
_PENDING_LIMIT = 30


@dataclass(frozen=True)
class Draft:
    action: str
    name: str
    recipient: str
    service: str
    message: str | None
    turn: str
    request: str
    until: float


def _contacts(config: str) -> dict[str, tuple[str, str]]:
    contacts = {}
    for line in config.splitlines():
        if not line.strip():
            continue
        name, _, number = line.partition("=")
        name, number = name.strip(), number.strip()
        if not name or len(name) > 80 or not _NUMBER.fullmatch(number) or name.casefold() in contacts:
            raise HomeAssistantError("Enter one unique contact per line as name=+international_number in WhatsApp settings.")
        contacts[name.casefold()] = (name, number)
    return contacts


def _script(hass, user, options, action: str) -> str:
    entity_id = options.get("whatsapp_message_script" if action == "send" else "whatsapp_call_script")
    if not entity_id or not entity_id.startswith("script."):
        raise HomeAssistantError("Select a WhatsApp message or calling script in Sentient settings first.")
    state = hass.states.get(entity_id)
    entry = er.async_get(hass).async_get(entity_id)
    if (state is None or state.state == STATE_UNAVAILABLE or entry is None or entry.platform != "script"
            or not hass.services.has_service("script", entry.unique_id)
            or not user.permissions.check_entity(entity_id, POLICY_CONTROL)):
        raise HomeAssistantError("The configured WhatsApp script is unavailable to this account.")
    return entry.unique_id


class WhatsAppTool(_Tool):
    name = TOOL_NAME
    acts = True
    description = (
        "Send a message or place a call through the configured WhatsApp provider when a signed-in person explicitly "
        "asks for WhatsApp. Use action=send with a configured contact name and the exact message, or action=call "
        "with a configured contact name. Read back the result and wait for a separate yes before action=confirm. "
        "For no or cancel, use action=cancel. Report acceptance by the provider when confirmed, never delivery or answer."
    )
    parameters = vol.Schema({
        vol.Required("action"): vol.In(("send", "call", "confirm", "cancel")),
        vol.Optional("contact"): vol.All(cv.string, vol.Length(min=1, max=80)),
        vol.Optional("message"): vol.All(cv.string, vol.Length(min=1, max=1000)),
    })

    async def async_call(self, hass, tool_input, llm_context):
        runtime = _runtime(hass)
        context = llm_context.context
        chat = current_chat_log.get()
        if (runtime is None or _household_private(hass, llm_context) or not runtime.options.get("whatsapp_enabled")
                or not context or not context.user_id or chat is None):
            return {"error": "Use WhatsApp from a signed-in Home Assistant conversation with WhatsApp enabled."}
        user = await hass.auth.async_get_user(context.user_id)
        if not user or not user.is_active or user.system_generated:
            return {"error": "Sign in with your Home Assistant account to use WhatsApp."}
        if not runtime.options.get("whatsapp_enabled"):
            return {"error": "WhatsApp is switched off."}

        utterances = [item.content for item in chat.content if getattr(item, "role", "") == "user" and item.content]
        if not utterances:
            return {"error": "Ask for a WhatsApp message or call in this conversation first."}
        request = utterances[-1]
        args = tool_input.tool_args
        action = args["action"]
        key = (_owner(llm_context), chat.conversation_id)
        now = monotonic()
        pending = runtime.whatsapp_pending
        for expired in [owner for owner, draft in pending.items() if draft.until <= now]:
            pending.pop(expired)

        if action == "cancel":
            return {"cancelled": pending.pop(key, None) is not None}
        if action == "confirm":
            draft = pending.get(key)
            if not draft:
                return {"error": "There is no WhatsApp action waiting in this conversation."}
            if (context.id == draft.turn or len(utterances) < 2 or utterances[-2] != draft.request
                    or not YES.fullmatch(request.strip())):
                return {"error": "The person must reply with a clear yes directly after the WhatsApp read-back."}
            if _script(hass, user, runtime.options, draft.action) != draft.service:
                return {"error": "The WhatsApp script changed. Ask for the action again."}
            pending.pop(key)
            data = {"recipient": draft.recipient}
            if draft.message is not None:
                data["message"] = draft.message
            try:
                response = await hass.services.async_call(
                    "script", draft.service, data, context=context, blocking=True, return_response=True,
                )
            except HomeAssistantError:
                return {"error": "The WhatsApp script did not confirm acceptance. Check its Home Assistant trace."}
            if not isinstance(response, dict) or response.get("accepted") is not True:
                return {"error": "The WhatsApp provider did not confirm acceptance. Check the configured script trace."}
            return {"accepted": True, "action": draft.action, "contact": draft.name}

        if not whatsapp_requested(request) or not _REQUEST[action].search(request):
            return {"error": "Ask explicitly to send a message or place a call on WhatsApp."}
        service = _script(hass, user, runtime.options, action)
        contact = args.get("contact", "").strip().casefold()
        contacts = _contacts(runtime.options.get("whatsapp_contacts") or "")
        if contact not in contacts:
            return {"error": "Choose a contact from Sentient's WhatsApp settings.",
                    "contacts": [name for name, _ in contacts.values()]}
        name, recipient = contacts[contact]
        message = args.get("message", "").strip() if action == "send" else None
        if action == "send" and not message:
            return {"error": "Provide the message the person wants to send."}
        if len(pending) >= _PENDING_LIMIT and key not in pending:
            pending.pop(next(iter(pending)))
        pending[key] = Draft(action, name, recipient, service, message, context.id, request, now + _WAIT_SECONDS)
        read_back = f"Send {name} this WhatsApp message: “{message}”?" if message else f"Call {name} on WhatsApp?"
        return {"read_back": read_back, "next": "Read it back and wait for a separate clear yes before confirming."}
