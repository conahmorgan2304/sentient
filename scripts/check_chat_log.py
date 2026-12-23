"""Check that Sentient's voice log hears a real Home Assistant conversation from its first message.

For Home Assistant versions the pytest harness doesn't cover yet: it uses that version's own chat log, without the
harness. Run from the repository root with Home Assistant installed: `python -m scripts.check_chat_log`.
"""

from __future__ import annotations

import asyncio
import inspect
from tempfile import TemporaryDirectory

from homeassistant.components.conversation.chat_log import AssistantContent, async_get_chat_log
from homeassistant.components.conversation.models import ConversationInput
from homeassistant.const import __version__
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers.chat_session import async_get_chat_session

from custom_components.sentient.conversations import Conversations
from custom_components.sentient.reliability import Reliability

ASKED = ["has the parcel come?", "did anyone call?"]
AGENT = "conversation.test"


async def check(directory: str) -> None:
    hass = HomeAssistant(directory)
    try:
        conversations = Conversations(hass, "test", {})
        conversations.reliability = Reliability(hass, "test", {})
        await conversations.async_start()
        # Home Assistant 2026.12 wants to be told whose conversation it is; older versions don't take it
        whose = {"context": None} if "context" in inspect.signature(async_get_chat_session).parameters else {}
        with async_get_chat_session(hass, **whose) as session:  # kept open, as a follow-up would find it
            cid = session.conversation_id
            for text in ASKED:
                heard = ConversationInput(text=text, context=Context(), conversation_id=cid, device_id=None,
                                          satellite_id=None, language="en", agent_id=AGENT)
                with async_get_chat_log(hass, session, heard) as log:
                    conversations._ours[cid] = {"room": None, "via": None}
                    log.async_add_assistant_content_without_tools(
                        AssistantContent(agent_id=AGENT, content="Yes, this morning."))
        turns = conversations._open[cid]["turns"]
        assert [turn["text"] for turn in turns if turn["who"] == "them"] == ASKED, turns
        assert conversations.reliability.summary()["turns"] == len(ASKED), conversations.reliability.summary()
        conversations.async_stop()
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        asyncio.run(check(folder))
    print(f"Home Assistant {__version__}: both messages logged once")
