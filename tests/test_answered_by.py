"""Who answered: voice turns by Sentient's own rules, the main agent or the backup, and background jobs by the
usual or the stronger AI, counted for the AI meter. Counts only, never the words."""

from unittest.mock import patch

from homeassistant.components import conversation
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import intent

from tests.test_natural_talk import _agent, _input, _setup


def _reply(text: str = "Sure."):
    async def converse(hass, text_in, conversation_id, context, **kw):
        response = intent.IntentResponse(language="en")
        response.async_set_speech(text)
        converse.agents.append(kw.get("agent_id"))
        return conversation.ConversationResult(response=response, conversation_id=conversation_id)

    converse.agents = []
    return converse


async def test_a_turn_the_main_agent_answers_counts_as_main(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    hass.states.async_set("conversation.ai", "unknown", {"friendly_name": "AI", "supported_features": 1})
    agent = await _agent(hass)
    converse = _reply()
    with patch("custom_components.sentient.conversation.conversation.async_converse", side_effect=converse):
        await agent.async_process(_input("tell me a joke", "c1"))
    assert converse.agents and converse.agents[0] == "conversation.ai"
    turns = entry.runtime_data.brain.answered_by()["turns"]
    assert turns == {"rules": 0, "main": 1, "backup": 0}


async def test_a_turn_the_backup_answers_counts_as_backup(hass: HomeAssistant) -> None:
    entry = await _setup(hass, voice_agent="")
    agent = await _agent(hass)
    converse = _reply()
    with patch("custom_components.sentient.conversation.conversation.async_converse", side_effect=converse), \
            patch.object(type(agent), "main_agent", property(lambda self: None)):
        await agent.async_process(_input("turn the hall light off", "c2"))
    assert converse.agents == [agent.backup_agent]
    assert entry.runtime_data.brain.answered_by()["turns"] == {"rules": 0, "main": 0, "backup": 1}


async def test_an_instant_answer_counts_as_sentients_own_rules(hass: HomeAssistant) -> None:
    entry = await _setup(hass, instant_answers=True)
    agent = await _agent(hass)
    converse = _reply()
    with patch("custom_components.sentient.conversation.conversation.async_converse", side_effect=converse):
        await agent.async_process(_input("what time is it", "c3"))
    assert converse.agents == []  # no agent asked
    assert entry.runtime_data.brain.answered_by()["turns"] == {"rules": 1, "main": 0, "backup": 0}


def _ai_task(hass: HomeAssistant) -> list[ServiceCall]:
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": "ok"}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


async def test_background_jobs_split_by_the_usual_and_the_stronger_ai(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ai_task_entity="ai_task.small", smart_ai_task="ai_task.big")
    calls = _ai_task(hass)
    ai = entry.runtime_data.ai
    await ai.async_call({"task_name": "Sentient: test", "instructions": "a"})
    await ai.async_call({"task_name": "Sentient: test", "instructions": "b", "entity_id": "ai_task.big"})
    assert [c.data["entity_id"] for c in calls] == ["ai_task.small", "ai_task.big"]
    assert entry.runtime_data.brain.answered_by()["jobs"] == {"usual": 1, "strong": 1}


async def test_the_same_ai_for_both_is_not_counted_as_stronger(hass: HomeAssistant) -> None:
    entry = await _setup(hass, ai_task_entity="ai_task.small", smart_ai_task="ai_task.small")
    _ai_task(hass)
    await entry.runtime_data.ai.async_call({"task_name": "Sentient: test", "instructions": "a",
                                           "entity_id": "ai_task.small"})
    assert entry.runtime_data.brain.answered_by()["jobs"] == {"usual": 1, "strong": 0}


async def test_the_meter_carries_the_split(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    brain = entry.runtime_data.brain
    for what in ("turn_rules", "turn_rules", "turn_main", "job_strong"):
        brain.count(what)
    status = await brain.async_status()
    assert status["answered_by"] == {"days": 7, "turns": {"rules": 2, "main": 1, "backup": 0},
                                     "jobs": {"usual": 0, "strong": 1}}
