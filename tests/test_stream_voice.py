"""1.3.1: speaking a reply as it's written, and saying whatever Sentient changes afterwards."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.components.conversation import AssistantContent

from custom_components.sentient.voice_stream import StreamWatch, unspoken
from tests.test_voice_sessions_control import agent, request, response


def test_what_is_left_to_say():
    assert unspoken("Sure, I will.", "Sure, I will.") == ""
    assert unspoken("", "Shall I unlock the door?") == ""  # nothing went out early: the reply is spoken whole
    assert unspoken("Sure, I will.", "Sure, I will. Anything else?") == "Anything else?"
    assert unspoken("I'll unlock it.", "Shall I unlock the front door?") == "Shall I unlock the front door?"


def test_a_shortened_reply_is_not_said_again():
    """30 Nov 12:54: the offer was taken out after it streamed, and the rest was spoken a second time."""
    streamed = "It looks like it's responding properly now and reading shut. Shall I check anything else outside?"
    assert unspoken(streamed, "It looks like it's responding properly now and reading shut.") == ""
    assert unspoken("The lamp is on. Shall I dim it?", "The lamp is on.") == ""
    # a correction or a new sentence is still said, without the part already heard
    assert unspoken("I've turned it on. Anything else?", "I couldn't confirm that an action was completed.") == (
        "I couldn't confirm that an action was completed.")
    assert unspoken("The door is shut. Want me to check?", "The door is shut. The gate is open.") == "The gate is open."


class FakeLog:
    def __init__(self):
        self.content = []
        self.delta_listener = None
        self.heard = []

    async def async_add_delta_content_stream(self, agent_id, stream):
        text = ""
        async for delta in stream:
            if self.delta_listener:
                self.delta_listener(self, delta)
            text += delta.get("content") or ""
        self.content.append(AssistantContent(agent_id=agent_id, content=text))
        yield self.content[-1]


def _stream(log, *texts):
    log.delta_listener({}, {"role": "assistant"}) if False else None
    for i, text in enumerate(texts):
        delta = {"content": text}
        if i == 0:
            delta["role"] = "assistant"
        log.delta_listener(log, delta)
    log.content.append(AssistantContent(agent_id="x", content="".join(texts)))


async def test_a_changed_reply_is_added_once_speaking_has_begun():
    log = FakeLog()
    log.delta_listener = lambda chat_log, delta: log.heard.append(delta.get("content"))
    with StreamWatch(log, "conversation.sentient") as watch:
        _stream(log, "I'll unlock the front door for you, just a moment while I do ", "that now.")
        assert watch.started
        added = await watch.finish("Shall I unlock the front door?")
    assert added == "Shall I unlock the front door?"
    assert log.heard[-1].strip() == "Shall I unlock the front door?"
    assert log.delta_listener is not None  # the pipeline's own listener is back


async def test_a_short_reply_isnt_touched():
    log = FakeLog()
    log.delta_listener = lambda chat_log, delta: log.heard.append(delta.get("content"))
    with StreamWatch(log, "conversation.sentient") as watch:
        _stream(log, "Done.")
        assert not watch.started
        assert await watch.finish("Shall I do that?") == ""
    assert log.heard == ["Done."]


async def test_an_unchanged_streamed_reply_adds_nothing():
    log = FakeLog()
    log.delta_listener = lambda chat_log, delta: None
    text = "The house is settled and the heating is at twenty-one degrees, with every window shut."
    with StreamWatch(log, "conversation.sentient") as watch:
        _stream(log, text)
        assert await watch.finish(text) == ""


async def test_sessions_stop_streaming_unless_switched_on(hass):
    from unittest.mock import PropertyMock

    stub = SimpleNamespace(supports_streaming=True)

    def streams(**options):
        obj, _ = agent(hass, {"conversation_sessions": True, **options})
        with patch("custom_components.sentient.conversation.conversation.async_get_agent", return_value=stub), \
                patch.object(type(obj), "main_agent", new_callable=PropertyMock, return_value="conversation.x"):
            return obj.supports_streaming

    assert not streams()
    assert streams(stream_voice_replies=True)
    assert not streams(stream_voice_replies=True, guarded_control=True)  # confirmations must be decided before speech
    assert not streams(stream_voice_replies=True, automatic_language=True, speak_house_language=True)


async def test_nothing_changes_when_not_streaming(hass):
    obj, _ = agent(hass, {"conversation_sessions": True, "stream_voice_replies": True})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("Of course"))):
        result = await obj.async_process(request("hello"))
    assert result.response.speech["plain"]["speech"] == "Of course"


async def test_through_the_agent_a_confirmation_is_still_spoken(hass):
    from unittest.mock import PropertyMock

    from homeassistant.components.conversation.chat_log import current_chat_log

    obj, _ = agent(hass, {"conversation_sessions": True, "stream_voice_replies": True})
    log = FakeLog()
    log.delta_listener = lambda chat_log, delta: log.heard.append(delta.get("content"))

    async def impl(user_input):
        _stream(log, "I'll unlock the front door for you, just a moment while I do ", "that now.")
        return response("Shall I unlock the front door?")

    token = current_chat_log.set(log)
    try:
        with patch.object(type(obj), "supports_streaming", new_callable=PropertyMock, return_value=True), \
                patch.object(obj, "_async_process_impl", impl):
            result = await obj._process_streaming_aware(request("unlock the door"))
    finally:
        current_chat_log.reset(token)
    assert result.response.speech["plain"]["speech"] == "Shall I unlock the front door?"
    assert not any(text for text in log.heard)  # the unsafe promise was never streamed; Assist speaks the final read-back


async def test_rewritten_history_does_not_hide_an_unspoken_correction():
    from dataclasses import replace

    log = FakeLog()
    log.delta_listener = lambda _log, delta: log.heard.append(delta.get("content"))
    delivered = "The house is settled, and the heating has been holding its usual temperature."
    correction = "I couldn't confirm that an action was completed."
    with StreamWatch(log, "conversation.sentient") as watch:
        _stream(log, delivered)
        log.content[-1] = replace(log.content[-1], content=correction)
        assert await watch.finish(correction) == correction
    assert [part.strip() for part in log.heard if part] == [delivered, correction]
