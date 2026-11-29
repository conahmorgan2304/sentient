"""Test confirmed WhatsApp actions through the Sentient API and actual HA scripts."""

from types import SimpleNamespace

from homeassistant.components.conversation.chat_log import UserContent, current_chat_log
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er, llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.sentient.const import DOMAIN
from custom_components.sentient.focus import current_request
from custom_components.sentient.whatsapp import TOOL_NAME

CONTACTS = "Emma=+447700900123\nMy phone=+447700900456"


async def setup(hass, *, accepted=True):
    assert await async_setup_component(hass, "homeassistant", {})
    calls = async_mock_service(hass, "test", "whatsapp")
    scripts = {}
    for action in ("send", "call"):
        message = ", 'message': message" if action == "send" else ""
        data = "{{ {'recipient': recipient, 'action': '" + action + "'" + message + "} }}"
        scripts[f"whatsapp_{action}"] = {"sequence": [
            {"action": "test.whatsapp", "data": data},
            {"variables": {"result": {"accepted": accepted}}},
            {"stop": "Provider result", "response_variable": "result"},
        ]}
    assert await async_setup_component(hass, "script", {"script": scripts})
    # Entity IDs can be renamed without changing the corresponding script action's name.
    er.async_get(hass).async_update_entity("script.whatsapp_send", new_entity_id="script.send_via_whatsapp")
    options = {"whatsapp_enabled": True, "whatsapp_contacts": CONTACTS, "focused_tools": True,
               "whatsapp_message_script": "script.send_via_whatsapp", "whatsapp_call_script": "script.whatsapp_call",
               "personal_find_phone": True}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=DOMAIN, data={"persona": "Nova", "speakers": []}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, calls


async def tool(hass, ctx, history, *, conversation="whatsapp-test", tool_name=TOOL_NAME, **args):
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


async def test_whatsapp_message_requires_a_direct_yes_in_the_same_conversation(hass, hass_admin_user, hass_read_only_user):
    _, calls = await setup(hass)

    def context():
        return Context(user_id=hass_admin_user.id)

    first = context()
    asked = "Send Emma a WhatsApp message saying 001"
    result = await tool(hass, first, [asked], action="send", contact="emma", message="001")
    assert "Emma" in result["read_back"] and "001" in result["read_back"]
    assert not calls
    assert "clear yes" in (await tool(hass, first, [asked, "yes"], action="confirm"))["error"]
    assert "no WhatsApp action" in (await tool(hass, context(), [asked, "yes"], conversation="different", action="confirm"))["error"]
    other = Context(user_id=hass_read_only_user.id)
    assert "no WhatsApp action" in (await tool(hass, other, [asked, "yes"], action="confirm"))["error"]
    assert "clear yes" in (await tool(hass, context(), [asked, "yes but change the words"], action="confirm"))["error"]
    assert "clear yes" in (await tool(hass, context(), [asked, "what is the weather", "yes"], action="confirm"))["error"]
    assert not calls
    confirm = context()
    assert await tool(hass, confirm, [asked, "yes"], action="confirm") == {
        "accepted": True, "action": "send", "contact": "Emma",
    }
    assert len(calls) == 1
    assert calls[0].data == {"recipient": "+447700900123", "message": "001", "action": "send"}
    assert calls[0].context.user_id == hass_admin_user.id
    assert "no WhatsApp action" in (await tool(hass, context(), [asked, "yes"], action="confirm"))["error"]
    assert len(calls) == 1


async def test_whatsapp_call_reports_provider_rejection_and_uses_configured_contact(hass, hass_admin_user):
    entry, calls = await setup(hass, accepted=False)
    context = Context(user_id=hass_admin_user.id)
    asked = "Call my phone on WhatsApp"
    assert TOOL_NAME not in await tool(hass, Context(), [asked])
    assert TOOL_NAME in await tool(hass, context, [asked])
    refusal = await tool(hass, context, [asked], tool_name="sentient_find_phone", action="ring")
    assert "sentient_whatsapp" in refusal["error"]
    assert "sentient_find_phone" in await tool(hass, context, ["Ring my phone"])
    bad = await tool(hass, context, [asked], action="call", contact="+447700900789")
    assert bad["contacts"] == ["Emma", "My phone"]
    result = await tool(hass, context, [asked], action="call", contact="My phone")
    assert result["read_back"] == "Call My phone on WhatsApp?"
    result = await tool(hass, Context(user_id=hass_admin_user.id), [asked, "yes"], action="confirm")
    assert "provider did not confirm" in result["error"]
    assert len(calls) == 1 and calls[0].data == {"recipient": "+447700900456", "action": "call"}
    hass.config_entries.async_update_entry(entry, options={**entry.options, "whatsapp_enabled": False})
    await hass.async_block_till_done()
    assert TOOL_NAME not in await tool(hass, context, [asked])
