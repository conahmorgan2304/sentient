"""The voice checks its answer before it's said, and gets one more go (1.81).

Two weeks to 21 Dec: about one answer in ten claimed something no tool had done, or answered a question about what had
happened without looking. These run the real Sentient agent over Home Assistant's own chat log, with an AI that says
and does what each test tells it to.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.components import conversation
from homeassistant.components.conversation import chat_log as chat_log_module
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import chat_session, entity_registry, label_registry, llm
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sentient import self_check
from custom_components.sentient.conversation import BackedUpAgent
from tests.test_phase3 import _setup

UNDONE = "I couldn't confirm that an action was completed."


class Tool(llm.Tool):
    def __init__(self, hass, name, act=None, result=None):
        self.name, self.description, self.act, self.result = name, name, act, result or {"success": True, "response_type": "action_done"}

    async def async_call(self, hass, tool_input, llm_context):
        if self.act is not None:
            await self.act(llm_context.context)
        return self.result


async def _house(hass: HomeAssistant, **options):
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    provider = MockConfigEntry(domain="openai_conversation", options={"llm_hass_api": ["assist"]})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create("conversation", provider.domain, "test", config_entry=provider).entity_id
    entry = await _setup(hass, voice_agent=provider_id, conversation_sessions=True, **options)
    return entry, registry.async_get_entity_id("conversation", entry.domain, f"{entry.entry_id}_voice")


async def _say(hass, agent_id, text, script, conversation_id=None):
    """*script*: one (tools to call, words) per time the AI is asked. Returns (what's said, what the AI was sent)."""
    sent = []

    async def model(self, agent, user_input):
        tools, words = script[len(sent)]
        sent.append(user_input.text)
        with chat_session.async_get_chat_session(hass, user_input.conversation_id) as session, \
                chat_log_module.async_get_chat_log(hass, session, user_input) as log:
            context = user_input.as_llm_context("openai_conversation")
            sentient = hass.config_entries.async_entries("sentient")[0].runtime_data
            sentient.conversations.attach(session.conversation_id, "kitchen")  # as asking for the Sentient API does
            log.llm_api = llm.APIInstance(api=SimpleNamespace(id="assist", hass=hass), api_prompt="", llm_context=context, tools=tools)
            if tools:
                async for _ in log.async_add_assistant_content(conversation.AssistantContent(
                        agent_id=agent, content=None,
                        tool_calls=[llm.ToolInput(tool_name=tool.name, tool_args={}) for tool in tools])):
                    pass
            log.async_add_assistant_content_without_tools(
                conversation.AssistantContent(agent_id=agent, content=words))
            return conversation.async_get_result_from_chat_log(user_input, log)

    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
            patch("custom_components.sentient.verify.WINDOW", 0.2), \
            patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
        result = await conversation.async_converse(hass, text, conversation_id, Context(), language="en",
                                                   agent_id=agent_id, device_id="kitchen")
    await hass.async_block_till_done()
    return result.response.speech["plain"]["speech"], sent, result


# ----- the rules ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("asked", "said", "looked", "want"), [
    ("put the blinds down", "Done, I've closed the blinds.", False, self_check.CLAIM),
    ("put the blinds down", "Which blinds do you mean?", False, None),
    ("who came to the door earlier?", "Nobody has been.", False, self_check.PAST),
    ("who came to the door earlier?", "The postman, at ten.", True, None),
    ("when was the battle of hastings?", "In 1066.", False, None),
    ("is the kitchen light on?", "Yes, it is.", False, None),
    ("tell me a joke", "Why did the chicken cross the road?", False, None),
])
def test_when_a_reply_falls_short(asked, said, looked, want):
    assert self_check.falls_short(asked, said, looked=looked) == want


@pytest.mark.parametrize(("domain", "service", "acts"), [
    ("light", "turn_on", True), ("media_player", "volume_set", True), ("notify", "send_message", True),
    ("weather", "get_forecasts", False), ("ai_task", "generate_data", False), ("todo", "get_items", False),
])
def test_what_counts_as_doing_something(domain, service, acts):
    assert self_check.is_action(domain, service) is acts


# ----- in the running integration -----------------------------------------------------------------------------------
async def test_a_false_done_is_tried_again_and_really_done(hass: HomeAssistant):
    entry, agent_id = await _house(hass)
    done = []

    async def act(context):
        done.append(1)

    said, sent, _ = await _say(hass, agent_id, "Put the blinds down", [
        ([], "Done, I've closed the blinds."),
        ([Tool(hass, "CloseBlinds", act)], "Done, I've closed the blinds.")])
    assert said == "Done, I've closed the blinds." and done == [1]
    assert len(sent) == 2 and sent[1].startswith("Put the blinds down\n") and "no tool did anything" in sent[1]
    log = entry.runtime_data.reliability
    assert log.summary()["turns"] == log.summary()["clean_turns"] == 1  # one turn, and what was said was right
    assert [p["kind"] for r in log.records for p in r["problems"]] == ["second_look"]
    turns = entry.runtime_data.conversations.recent()[0]["turns"]
    assert [t["text"] for t in turns] == ["Put the blinds down", "Done, I've closed the blinds."]


async def test_a_second_false_done_is_still_not_said(hass: HomeAssistant):
    _entry, agent_id = await _house(hass)
    said, sent, _ = await _say(hass, agent_id, "Put the blinds down", [([], "Done, I've closed the blinds.")] * 2)
    assert said == UNDONE and len(sent) == 2  # once more, never again


async def test_an_honest_second_answer_is_said(hass: HomeAssistant):
    _entry, agent_id = await _house(hass)
    said, _sent, _ = await _say(hass, agent_id, "Put the blinds down", [
        ([], "Done, I've closed the blinds."), ([], "There aren't any blinds I can control, sorry.")])
    assert said == "There aren't any blinds I can control, sorry."


async def test_the_past_is_looked_up_the_second_time(hass: HomeAssistant):
    _entry, agent_id = await _house(hass)
    said, sent, _ = await _say(hass, agent_id, "Has anyone been in the garden this morning?", [
        ([], "No, nobody has been in the garden."),
        ([Tool(hass, "sentient_timeline", result={"events": ["09:10 person in the garden"]})],
         "Yes, someone was in the garden at ten past nine.")])
    assert said.startswith("Yes, someone was in the garden at ten past nine.")
    assert "didn't look it up" in sent[1]


async def test_a_good_answer_costs_nothing_extra(hass: HomeAssistant):
    _entry, agent_id = await _house(hass)
    said, sent, _ = await _say(hass, agent_id, "Put the blinds down", [([Tool(hass, "CloseBlinds")], "Done, they're closed.")])
    assert said == "Done, they're closed." and len(sent) == 1


async def test_never_twice_when_something_was_sent(hass: HomeAssistant):
    """The tool reported a problem after sending the command: it may have worked, so it isn't sent again."""
    _entry, agent_id = await _house(hass)
    sent_commands = []

    async def handler(call):
        sent_commands.append(call.data)

    hass.services.async_register("siren", "turn_on", handler)

    async def act(context):
        await hass.services.async_call("siren", "turn_on", {"entity_id": "siren.shed"}, blocking=True, context=context)

    said, sent, _ = await _say(hass, agent_id, "Sound the shed siren", [
        ([Tool(hass, "Siren", act, {"error": "timed out"})], "Done, I've started the siren.")])
    assert len(sent) == len(sent_commands) == 1 and said == UNDONE


async def test_off_leaves_the_older_safeguard(hass: HomeAssistant):
    _entry, agent_id = await _house(hass, voice_self_check=False)
    said, sent, _ = await _say(hass, agent_id, "Put the blinds down", [([], "Done, I've closed the blinds.")])
    assert said == UNDONE and len(sent) == 1


async def test_a_failed_second_go_keeps_the_first_turn_on_record(hass: HomeAssistant):
    entry, agent_id = await _house(hass)
    said, _sent, _ = await _say(hass, agent_id, "Put the blinds down", [([], "Done, I've closed the blinds.")])  # then: IndexError
    assert said == UNDONE
    summary = entry.runtime_data.reliability.summary()
    assert summary["turns"] == 1 and summary["clean_turns"] == 0


async def test_a_tool_used_in_the_conversation_carried_on_counts(hass: HomeAssistant):
    """20 Dec 13:57: "Volume 3" changed the speaker, but was logged as done without any tool."""
    entry, _agent_id = await _house(hass)
    log = entry.runtime_data.reliability
    records = entry.runtime_data.conversations
    records.attach("new", "kitchen")
    log.asked("new", "Volume 3.")
    log.asked("earlier", "Volume 3.")
    result = {"role": "tool_result", "tool_name": "HassSetVolume",
              "tool_result": {"response_type": "action_done", "data": {"success": [{"name": "Speaker", "type": "entity"}], "failed": []}}}
    log.tool("earlier", result)
    records.relay("earlier", "new", result)
    log.answered("new", "Done.")
    assert log.summary()["turns"] == log.summary()["clean_turns"] == 1 and not log.records


# ----- ask first ----------------------------------------------------------------------------------------------------
HEATER, MAIN = "climate.lounge_heater", "climate.main"


async def _heaters(hass, **options):
    entry, agent_id = await _house(hass, ask_first_by_label=True, heating_entities=[MAIN], local_commands=False, **options)
    label = label_registry.async_get(hass).async_create("Sentient: ask first")
    registry = entity_registry.async_get(hass)
    registry.async_get_or_create("climate", "test", "lounge", suggested_object_id="lounge_heater")
    registry.async_update_entity(HEATER, labels={label.label_id})
    hass.states.async_set(HEATER, "off", {"temperature": 16, "friendly_name": "Lounge heater"})
    hass.states.async_set(MAIN, "heat", {"temperature": 18, "friendly_name": "Heating"})
    calls = []

    async def temperature(call):
        ids = call.data["entity_id"]
        for entity_id in [ids] if isinstance(ids, str) else ids:
            calls.append((entity_id, call.data["temperature"]))
            st = hass.states.get(entity_id)
            hass.states.async_set(entity_id, st.state, {**st.attributes, "temperature": call.data["temperature"]},
                                  context=call.context)

    async def mode(call):
        ids = call.data["entity_id"]
        for entity_id in [ids] if isinstance(ids, str) else ids:
            calls.append((entity_id, call.data["hvac_mode"]))
            hass.states.async_set(entity_id, call.data["hvac_mode"], hass.states.get(entity_id).attributes, context=call.context)

    hass.services.async_register("climate", "set_temperature", temperature)
    hass.services.async_register("climate", "set_hvac_mode", mode)
    return entry, agent_id, calls


def _heat(hass, entity_id, on=True):
    async def act(context):
        await hass.services.async_call("climate", "set_temperature", {"entity_id": entity_id, "temperature": 20},
                                       blocking=True)  # no context, exactly like Home Assistant's own tool
        if on:
            await hass.services.async_call("climate", "set_hvac_mode", {"entity_id": entity_id, "hvac_mode": "heat"},
                                           blocking=True, context=context)
    return Tool(hass, "HassClimateSetTemperature", act)


async def test_a_labelled_heater_nobody_asked_for_is_put_back_and_the_right_one_set(hass: HomeAssistant):
    """21 Dec 12:18, live: the AI set the living room heater when "the heating" was meant."""
    _entry, agent_id, _calls = await _heaters(hass)
    said, sent, _ = await _say(hass, agent_id, "Turn the heating up to 20", [
        ([_heat(hass, HEATER)], "I've turned the heating up to 20."),
        ([_heat(hass, MAIN, on=False)], "I've turned the heating up to 20.")])
    heater, main = hass.states.get(HEATER), hass.states.get(MAIN)
    assert (heater.state, heater.attributes["temperature"]) == ("off", 16)
    assert main.attributes["temperature"] == 20 and len(sent) == 2 and "Lounge heater" in sent[1]
    assert said == ("I've turned the heating up to 20. I've left the lounge heater as it was, because it's set to ask "
                    "first. Ask for it by name if you want it changed.")


async def test_put_back_without_a_second_go_when_self_check_is_off(hass: HomeAssistant):
    _entry, agent_id, _calls = await _heaters(hass, voice_self_check=False)
    said, sent, _ = await _say(hass, agent_id, "Turn the heating up to 20", [
        ([_heat(hass, HEATER)], "I've turned the heating up to 20.")])
    assert hass.states.get(HEATER).state == "off" and len(sent) == 1
    assert said.startswith("I've left the lounge heater as it was") and "I've turned" not in said


@pytest.mark.parametrize("text", ["Turn the lounge heater on at 20", "Put all the heating on at 20"])
async def test_a_labelled_device_asked_for_is_left_changed(hass: HomeAssistant, text):
    _entry, agent_id, _calls = await _heaters(hass)
    said, sent, _ = await _say(hass, agent_id, text, [([_heat(hass, HEATER)], "The lounge heater's on at 20.")])
    assert hass.states.get(HEATER).state == "heat" and len(sent) == 1 and said == "The lounge heater's on at 20."


async def test_named_only_to_leave_it_out(hass: HomeAssistant):
    _entry, agent_id, _calls = await _heaters(hass, voice_self_check=False)
    said, _sent, _ = await _say(hass, agent_id, "Turn the heating up to 20 but not the lounge heater", [
        ([_heat(hass, HEATER)], "I've turned the heating up to 20.")])
    assert hass.states.get(HEATER).state == "off" and "I've left the lounge heater" in said


async def test_without_the_label_nothing_is_put_back(hass: HomeAssistant):
    _entry, agent_id, _calls = await _heaters(hass)
    entity_registry.async_get(hass).async_update_entity(HEATER, labels=set())
    await _say(hass, agent_id, "Turn the heating up to 20", [([_heat(hass, HEATER)], "The heating's at 20 now.")])
    assert hass.states.get(HEATER).state == "heat"


async def test_the_ask_first_question_is_said_and_a_yes_answers_it(hass: HomeAssistant):
    """The prompt tells the voice to ask "shall I?" about a labelled device, but every such offer was taken out of the
    reply, and a yes to it was refused: asking first could never work."""
    _entry, agent_id, _calls = await _heaters(hass)
    said, _sent, result = await _say(hass, agent_id, "It's cold in here", [
        ([], "It is a bit chilly. Shall I turn the lounge heater on to 20?")])
    assert said == "It is a bit chilly. Shall I turn the lounge heater on to 20?"
    assert hass.states.get(HEATER).state == "off"
    said, sent, _ = await _say(hass, agent_id, "Yes please", [([_heat(hass, HEATER)], "The lounge heater's on at 20.")],
                               result.conversation_id)
    assert said == "The lounge heater's on at 20." and len(sent) == 1 and hass.states.get(HEATER).state == "heat"


async def test_other_offers_the_voice_makes_up_are_still_taken_out(hass: HomeAssistant):
    _entry, agent_id, _calls = await _heaters(hass)
    said, _sent, _ = await _say(hass, agent_id, "It's cold in here", [
        ([], "It is a bit chilly. Shall I turn the fan on?")])
    assert said == "It is a bit chilly."


# ----- a reply spoken as it's written -------------------------------------------------------------------------------
async def _stream(hass, text, passes, **options):
    """A voice satellite's turn: the pipeline starts speaking at 60 characters. Returns (heard, what the AI was sent)."""
    from dataclasses import replace
    from unittest.mock import PropertyMock

    from tests.test_stream_voice_pipeline import Pipeline
    from tests.test_voice_sessions_control import agent, request

    obj, _rt = agent(hass, {"conversation_sessions": True, "stream_voice_replies": True, "voice_agent": "conversation.primary",
                            **options})
    pipe, sent = Pipeline(), []
    user = request(text)

    async def model(_agent, req):
        looks, words = passes[len(sent)]
        sent.append(req.text)
        with chat_session.async_get_chat_session(hass, req.conversation_id) as session, \
                chat_log_module.async_get_chat_log(hass, session, req) as log:
            log.llm_api = llm.APIInstance(api=SimpleNamespace(id="assist", hass=hass), api_prompt="",
                                          llm_context=req.as_llm_context("openai_conversation"),
                                          tools=[Tool(hass, "sentient_timeline", result={"events": [
                                              {"time": "09:10", "what": "A person in the garden", "minutes": 2}]})])

            async def deltas():
                yield {"role": "assistant"}
                if looks:
                    yield {"tool_calls": [llm.ToolInput(tool_name="sentient_timeline", tool_args={})]}
                    yield {"role": "assistant"}
                for i in range(0, len(words), 20):
                    yield {"content": words[i:i + 20]}

            async for _ in log.async_add_delta_content_stream("conversation.primary", deltas()):
                pass
            return conversation.async_get_result_from_chat_log(req, log)

    with chat_session.async_get_chat_session(hass, None) as session, \
            chat_log_module.async_get_chat_log(hass, session, user, chat_log_delta_listener=pipe.listener):
        user = replace(user, conversation_id=session.conversation_id)
        with patch.object(type(obj), "supports_streaming", new_callable=PropertyMock, return_value=True), \
                patch.object(obj, "_converse", side_effect=model):
            result = await obj.async_process(user)
        return pipe.spoken(result.response.speech["plain"]["speech"]), sent, pipe.streamed


GUESS = "No, nobody has been in the garden at all this morning. It has been very quiet out there. The gate stayed shut too."
LOOKED = "Yes, a person was in the garden at ten past nine this morning. They stayed for about two minutes. Nobody since."


async def test_a_long_guess_about_the_past_is_never_heard(hass: HomeAssistant):
    heard, sent, _ = await _stream(hass, "Has anyone been in the garden this morning?", [(False, GUESS), (True, LOOKED)])
    assert len(sent) == 2 and LOOKED in heard and "nobody has been" not in heard.lower()


async def test_an_answer_that_looked_first_still_starts_early(hass: HomeAssistant):
    heard, sent, streamed = await _stream(hass, "Has anyone been in the garden this morning?", [(True, LOOKED)])
    assert len(sent) == 1 and streamed and heard.startswith(LOOKED)


async def test_other_long_answers_still_start_early(hass: HomeAssistant):
    words = "Rabbits keep warm by growing a thick winter coat. They also huddle together. A dry bed of straw helps a lot."
    heard, sent, streamed = await _stream(hass, "How do rabbits keep warm?", [(False, words)])
    assert len(sent) == 1 and streamed and heard.startswith(words)


async def test_recovery_leaves_an_intervening_manual_change_alone(hass: HomeAssistant):
    _, agent_id, calls = await _heaters(hass, voice_self_check=False)

    async def change(context):
        await _heat(hass, HEATER).act(context)
        hass.states.async_set(HEATER, "heat", {"temperature": 18}, context=Context(user_id="someone"))

    said, _, _ = await _say(hass, agent_id, "Turn the heating up to 20", [
        ([Tool(hass, "HassClimateSetTemperature", change)], "I've turned the heating up to 20.")])
    assert calls == [(HEATER, 20), (HEATER, "heat")]
    assert hass.states.get(HEATER).attributes["temperature"] == 18
    assert "Please check" in said and "as it was" not in said


async def test_recovery_needs_positive_evidence_for_every_change(hass: HomeAssistant):
    _, agent_id, _ = await _heaters(hass, voice_self_check=False)
    with patch("custom_components.sentient.verify.async_settle", AsyncMock(return_value=[
            {"entity_id": HEATER, "status": None}, {"entity_id": HEATER, "status": True}])):
        said, _, _ = await _say(hass, agent_id, "Turn the heating up to 20", [
            ([_heat(hass, HEATER)], "I've turned the heating up to 20.")])
    assert "Please check" in said and "as it was" not in said


WATCHING = {"device": "Bedroom fan", "times_offline_in_the_last_ten_days": 2, "watching": "for up to a week",
            "say": "No cause can be given yet."}


@pytest.mark.parametrize(("name", "result", "words"), [
    ("sentient_find_fault", WATCHING, "I'll keep an eye on the bedroom fan and let you know what I find."),
    ("sentient_find_fault", WATCHING, "I've started looking into it. I'm watching the bedroom fan for up to a week."),
    ("sentient_find_fault", {"stopped": True, "device": "Bedroom fan"}, "I've stopped looking into the bedroom fan."),
    ("sentient_find_fault", {"device": "Bedroom fan", "checking": "for a week"}, "I'll keep an eye on it for a week."),
    ("sentient_edit_automation", {"saved": True, "id": "1", "active": True, "loaded": True, "response_type": "action_done"},
     "I've updated the porch automation."),
    ("sentient_ideas", {"changed": True, "response_type": "action_done"}, "I've changed the automation back."),
])
async def test_what_an_investigation_or_a_changed_automation_did_can_be_said(hass: HomeAssistant, name, result, words):
    """27 Dec, on the house: the fan was being watched, and all that was said was that nothing could be confirmed."""
    _, agent_id = await _house(hass)
    said, sent, _ = await _say(hass, agent_id, "Sort that out", [([Tool(hass, name, result=result)], words)] * 2)
    assert said == words
    assert len(sent) == 1  # and the AI wasn't asked twice


@pytest.mark.parametrize("words", [
    "I've put the porch automation back to run at 3:33 in the morning.",
    "I've put that change back so the porch automation runs at 3:33 in the morning again.",
    "I've removed the porch automation.", "I've undone the change to the porch automation.",
    "Done, I've saved that automation for you.", "The porch automation has been put back.",
])
@pytest.mark.parametrize("called", [None, {"error": "There's no such idea waiting: list them first."},
                                    {"ideas": [], "can_put_back": [{"id": "1", "change": "Changed the automation"}]}])
async def test_an_automation_nobody_put_back_cant_be_claimed(hass: HomeAssistant, words, called):
    """27 Dec, on the house: it said the automation was back to 3:33 and it was still set to 4:44."""
    _, agent_id = await _house(hass)
    tools = [Tool(hass, "sentient_ideas", result=called)] if called else []
    said, _, _ = await _say(hass, agent_id, "Put that change back", [(tools, words)] * 2)
    assert "porch" not in said and "saved" not in said


@pytest.mark.parametrize("words", ["I've put the porch automation back.", "I've removed the porch automation."])
async def test_an_automation_that_was_put_back_can_be_said(hass: HomeAssistant, words):
    _, agent_id = await _house(hass)
    result = {"changed": True, "response_type": "action_done"}
    said, _, _ = await _say(hass, agent_id, "Put that change back", [([Tool(hass, "sentient_ideas", result=result)], words)] * 2)
    assert said == words


@pytest.mark.parametrize("result", [{"error": "No single device has that name."}, {"looking_into": [], "found": []},
                                    {"device": "Bedroom fan", "report": "The bedroom fan dropped off 4 times."}])
async def test_an_investigation_that_isnt_running_cant_be_claimed(hass: HomeAssistant, result):
    _, agent_id = await _house(hass)
    said, _, _ = await _say(hass, agent_id, "Find out why the fan drops off", [
        ([Tool(hass, "sentient_find_fault", result=result)], "I'll keep an eye on the bedroom fan.")] * 2)
    assert "keep an eye" not in said
