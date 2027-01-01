"""What "Sentient can't reach its AI" counts and says, checked against Home Assistant's real AI Task."""

import logging

import pytest
from homeassistant.components import ai_task
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.sentient.ai import AIUnavailable, FAILING_AFTER, ISSUE_UNREACHABLE, async_generate
from custom_components.sentient.const import DOMAIN
from tests.test_brain import _setup

ENTITY = "ai_task.test_model"


class _Model(ai_task.AITaskEntity):
    """A provider behind the real AI Task service."""

    entity_id = ENTITY
    _attr_name = "Test model"
    _attr_supported_features = (ai_task.AITaskEntityFeature.GENERATE_DATA
                                | ai_task.AITaskEntityFeature.SUPPORT_ATTACHMENTS)

    def __init__(self) -> None:
        self.tasks: list = []
        self.error: str | None = None
        self.answer: object = "OK"

    async def _async_generate_data(self, task, chat_log):
        self.tasks.append(task)
        if self.error:
            raise HomeAssistantError(self.error)
        return ai_task.GenDataTaskResult(conversation_id=chat_log.conversation_id, data=self.answer)


async def _house(hass: HomeAssistant, tmp_path=None, **options):
    if tmp_path is not None:
        hass.config.media_dirs = {"local": str(tmp_path)}
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "media_source", {})
    assert await async_setup_component(hass, "camera", {})
    assert await async_setup_component(hass, "ai_task", {})
    model = _Model()
    await hass.data[ai_task.DATA_COMPONENT].async_add_entities([model])
    entry = await _setup(hass, ai_task_entity=ENTITY, **options)
    return entry.runtime_data, model


def _issue(hass: HomeAssistant):
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_UNREACHABLE)


async def test_a_recipe_file_is_read_through_the_real_ai_task(hass: HomeAssistant, tmp_path) -> None:
    (tmp_path / "recipes").mkdir()
    (tmp_path / "recipes" / "Flapjack.txt").write_text("Flapjacks. 100g oats, 50g butter. Melt, mix, bake 20 minutes.")
    rt, model = await _house(hass, tmp_path, recipes=True)
    model.answer = {"name": "Flapjacks", "servings": 0, "ingredients": ["100g oats"], "steps": ["Melt", "Bake"]}
    recipe = await rt.recipes.async_load_recipe({"name": "Flapjack", "ref": "Flapjack.txt", "source": "media"})
    assert recipe == {"name": "Flapjacks", "servings": None, "ingredients": ["100g oats"], "steps": ["Melt", "Bake"]}
    assert len(model.tasks) == 1 and model.tasks[0].structure is not None


async def test_a_picture_that_cannot_be_fetched_is_not_the_ais_fault(hass: HomeAssistant) -> None:
    rt, model = await _house(hass)
    job = {"task_name": "Sentient: look", "instructions": "What is there?",
           "attachments": [{"media_content_id": "media-source://camera/camera.gone",
                            "media_content_type": "image/jpeg"}]}
    for _ in range(FAILING_AFTER):
        with pytest.raises(AIUnavailable):
            await async_generate(hass, dict(job))
    assert not model.tasks and rt.ai.fails_in_row == 0 and rt.ai.failed_today == 0
    assert _issue(hass) is None


async def test_a_malformed_request_is_not_the_ais_fault(hass: HomeAssistant) -> None:
    rt, model = await _house(hass)
    with pytest.raises(AIUnavailable):
        await rt.ai.async_call({"task_name": "Sentient: broken", "instructions": "x", "structure": "not a dict"})
    assert not model.tasks and rt.ai.fails_in_row == 0


async def test_the_repair_and_the_log_say_what_failed(hass: HomeAssistant, caplog) -> None:
    rt, model = await _house(hass)
    model.error = ("Error code: 401 - Incorrect API key provided: sk-proj-abcdefghijklmnopqrstuvwx1234 "
                   "`see` https://example.test/v1?key=topsecret")
    caplog.set_level(logging.WARNING, "custom_components.sentient.ai")
    for number in range(FAILING_AFTER):
        with pytest.raises(AIUnavailable):
            await rt.ai.async_call({"task_name": "Sentient: briefing", "instructions": f"Write {number}"})
    details = _issue(hass).translation_placeholders
    assert details["job"] == "Sentient: briefing" and details["task"] == ENTITY
    assert "Incorrect API key provided" in details["error"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and r.name == "custom_components.sentient.ai"]
    assert len(warnings) == 1 and "Incorrect API key provided" in warnings[0] and ENTITY in warnings[0]
    for text in (details["error"], warnings[0], rt.ai.last_error):
        assert "sk-proj" not in text and "topsecret" not in text and "`" not in text


async def test_the_details_come_back_after_a_restart(hass: HomeAssistant) -> None:
    rt, model = await _house(hass)
    model.error = "Insufficient funds for OpenAI"
    for number in range(FAILING_AFTER):
        with pytest.raises(AIUnavailable):
            await rt.ai.async_call({"task_name": "Sentient: briefing", "instructions": f"Write {number}"})
    saved = rt.ai._storage_data()
    rt.ai.clear_repair()
    from unittest.mock import AsyncMock, patch

    with patch.object(rt.ai._store, "async_load", AsyncMock(return_value=saved)):
        rt.ai.fails_in_row, rt.ai.last_error, rt.ai.last_job, rt.ai.last_entity = 0, None, None, None
        await rt.ai.async_start()
    assert _issue(hass).translation_placeholders == {
        "job": "Sentient: briefing", "task": ENTITY, "error": "Insufficient funds for OpenAI"}
