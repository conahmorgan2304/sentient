"""Exact small maths through the real Assist wrapper, without a provider."""
import pytest
from homeassistant.util import dt as dt_util

from custom_components.sentient.local_arithmetic import answer
from tests.test_guarded_command_reply import assist  # noqa: F401


@pytest.mark.parametrize(("question", "spoken"), [
    ("What's 2+2?", "The answer is 4."),
    ("What is seven times twelve?", "The answer is 84."),
    ("What is 2.5 multiplied by -4?", "The answer is -10."),
    ("What is 0.1 plus 0.2?", "The answer is 0.3."),
    ("What's three divided by eight?", "The answer is 0.375."),
    ("What is 1 divided by 3?", "About 0.333333."),
    ("What is 4 / 0?", "You can't divide by zero."),
    ("What is 999999999.9999 times 999999999.9999?", "About 999999999999800000."),
])
def test_arithmetic(question, spoken):
    assert answer(question) == spoken


@pytest.mark.parametrize("question", [
    "What is 10 plus 3 and turn off the lights?", "What is 2+2*3?",
    "Don't tell me what is 2+2", "What is 20 degrees minus five?",
    "What is 5 plus five in the kitchen?", "How do you spell colour?",
    "What is 1 divided by 999999999?", "What is 1234567890 + 2?",
])
def test_no_approximate_or_ambiguous_parse(question):
    assert answer(question) is None


async def test_real_assist_arithmetic_and_existing_ongoing_context(hass, assist):
    turn, provider, actions, _, _, rt = assist
    rt.options["instant_answers"] = True
    result, _, _ = await turn("What is seven times twelve?", "Provider reply.")
    assert result == "The answer is 84."
    provider.assert_not_awaited()
    assert not actions
    rt.options["instant_answers"] = False
    await turn("What's 2+2?", "Provider reply.")
    assert provider.await_count
    rt.options.update(instant_answers=True, games=True)
    rt.games.options = rt.options
    rt.games.save_game("Arithmetic treasure")
    rt.games.start("Arithmetic treasure")
    await turn("What's 2+2?", "Provider reply.")
    assert provider.await_count
    assert rt.games.active["name"] == "Arithmetic treasure"
    rt.games.stop()
    rt.shortcuts.upsert({"name": "What is seven times twelve"})
    await turn("What is seven times twelve?", "Provider reply.")
    assert provider.await_count
    assert not actions


async def test_due_social_preserves_provider(hass, assist):
    turn, provider, actions, _, _, rt = assist
    rt.options.update(instant_answers=True, ask_later=True)
    rt.threads.add("How was your trip?", "trip", 1)
    rt.threads.items[0]["due"] = dt_util.utcnow().isoformat()
    await turn("What's 2+2?", "Provider reply.")
    assert provider.await_count
    assert not actions
