"""3 Dec: "turn the hallway light on, then red, then green, then off" stopped after two steps and said "Done." (flash-lite).

The prompt asks for one device call at a time, but a small model can still stop early. A request that lists steps in order
and got fewer successful device calls than steps now gets one more prompt to carry on, instead of a false "Done.".
"""
from unittest.mock import Mock, patch

import pytest

from custom_components.sentient.conversation import ordered_steps
from custom_components.sentient.voice_actions import acting_results
from tests.test_voice_sessions_control import agent, request, response

CHAIN = "Turn the hallway light on, then make it red, then make it green, then turn it off."


@pytest.mark.parametrize(("text", "steps"), [
    (CHAIN, 4),
    ("turn living light on, then hallway light, then hallway blue, then back white, then hallway off, then livingroom off", 6),
    ("Turn the lamp off and then on again", 2),
    ("Switch the kitchen light on after that turn the fan off", 2),
    ("Turn on the lamp", 0),
    ("What happens then?", 0),
    ("Is the light on and then off again?", 0),
    ("Remind me to ring Sam, then buy milk", 0),
    ("Turn the heating up at 6 then turn it down at 8", 0),  # timed: not done now
    ("", 0),
])
def test_how_many_ordered_steps_a_request_asks_for(text, steps):
    assert ordered_steps(text) == steps


def _agent(hass):
    obj, rt = agent(hass, {"voice_agent": "conversation.primary"})
    rt.timeline = Mock()
    return obj


def _doing(texts, calls_per_pass, replies):
    """A fake provider: each pass makes some successful device calls, then says something."""
    seen = []

    async def converse(agent_id, user_input):
        seen.append(user_input.text)
        for _ in range(calls_per_pass[len(seen) - 1]):
            acting_results.get().append("HassLightSet")
        return response(replies[len(seen) - 1])

    return seen, converse


async def test_a_list_stopped_part_way_is_prompted_to_carry_on(hass):
    obj = _agent(hass)
    seen, converse = _doing(None, [2, 2], ["Done.", "Done."])
    with patch.object(obj, "_converse", side_effect=converse):
        result = await obj.async_process(request(CHAIN))
    assert len(seen) == 2 and seen[0] == CHAIN
    assert CHAIN in seen[1] and "carry on" in seen[1].lower() and "only 2" in seen[1]
    assert result.response.speech["plain"]["speech"] == "Done."


@pytest.mark.parametrize(("text", "steps"), [
    (CHAIN, 4),
    ("Turn the hallway light on, then turn it off.", 2),
    ("Turn the hallway light on, then make it red, then turn the kitchen light off.", 3),
])
async def test_a_finished_list_is_left_alone(hass, text, steps):
    obj = _agent(hass)
    seen, converse = _doing(None, [steps], ["Done."])
    with patch.object(obj, "_converse", side_effect=converse):
        await obj.async_process(request(text))
    assert seen == [text]


async def test_other_requests_are_left_alone(hass):
    for text in ("Turn on the lamp", "What happens then?"):
        obj = _agent(hass)
        seen, converse = _doing(None, [1], ["Done."])
        with patch.object(obj, "_converse", side_effect=converse):
            await obj.async_process(request(text))
        assert seen == [text]


@pytest.mark.parametrize("extra", [0, 1])
async def test_it_reports_partial_completion_and_only_prompts_once(hass, extra):
    obj = _agent(hass)
    seen, converse = _doing(None, [1, extra], ["Done.", "Done."])
    with patch.object(obj, "_converse", side_effect=converse):
        result = await obj.async_process(request(CHAIN))
    assert len(seen) == 2
    assert result.response.speech["plain"]["speech"] == (
        f"I could only confirm {1 + extra} of the 4 steps. Please check the devices."
    )


async def test_a_failed_prompt_does_not_leave_a_false_done(hass):
    obj = _agent(hass)
    seen = []

    async def converse(agent_id, user_input):
        seen.append(user_input.text)
        if len(seen) == 1:
            acting_results.get().extend(["HassLightSet", "HassLightSet"])
            return response("Done.")
        raise RuntimeError("503 Service Unavailable")

    with patch.object(obj, "_converse", side_effect=converse):
        result = await obj.async_process(request(CHAIN))
    said = result.response.speech["plain"]["speech"]
    assert "2 of the 4" in said and "Done." != said
