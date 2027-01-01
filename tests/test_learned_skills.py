"""Skills Sentient builds itself: what's refused, a trial that touches nothing, a yes to keep it, and mending."""
import asyncio
import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import Context, HomeAssistant, SupportsResponse
from homeassistant.helpers import llm
from homeassistant.util import dt as dt_util
import voluptuous as vol
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.sentient.focus import Focus
from custom_components.sentient.learned_skills import Problem
from custom_components.sentient.shortcuts import Shortcut
from tests.test_brain import _setup

LAMP_ON = {"action": "light.turn_on", "target": {"entity_id": ["light.lamp"]}, "data": {"brightness_pct": 30}}


@pytest.fixture(autouse=True)
def everything_shared():
    with patch("custom_components.sentient.llm_api._exposed", side_effect=lambda hass, e: e != "sensor.secret"):
        yield


async def _house(hass, **extra):
    rt = (await _setup(hass, ai_task_entity="ai_task.x", **extra)).runtime_data
    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"})
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    hass.states.async_set("cover.garage", "closed", {"friendly_name": "Garage", "device_class": "garage"})
    hass.states.async_set("sensor.washer", "3.5", {"friendly_name": "Washer energy", "unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.secret", "42", {})
    calls = []

    async def on(call):
        calls.append(call)
        hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})

    hass.services.async_register("light", "turn_on", on, vol.Schema({vol.Optional("entity_id"): list, vol.Optional("brightness_pct"): vol.All(int, vol.Range(0, 100))}))
    for domain, service in (("lock", "unlock"), ("cover", "open_cover"), ("script", "x"), ("switch", "turn_on")):
        async_mock_service(hass, domain, service)
    return rt, calls


def _skill(steps=None, answer="", **more):
    return Shortcut(name="cosy", actions=steps or [], answer=answer, **more)


@pytest.mark.parametrize("step,why", [
    ({"action": "lock.unlock", "target": {"entity_id": "lock.front"}}, "may not use lock.unlock"),
    ({"action": "cover.open_cover", "target": {"entity_id": "cover.garage"}}, "never change"),
    ({"action": "script.x"}, "may not use"),
    ({"action": "{{ 'light.turn_on' }}"}, "write each action out"),
    ({"action": "light.turn_on", "target": {"entity_id": "all"}}, "write each device"),
    ({"action": "light.turn_on", "target": {"entity_id": "{{ x }}"}}, "write each device"),
    ({"action": "light.turn_on", "target": {"area_id": "kitchen"}}, "name each device"),
    ({"action": "light.turn_on"}, "needs a device"),
    ({"action": "light.turn_on", "target": {"entity_id": "light.nope"}}, "there's no light.nope"),
    ({"action": "light.turn_on", "target": {"entity_id": "lock.front"}}, "never change"),
    ({"action": "switch.turn_on", "target": {"entity_id": "light.lamp"}}, "only works on switch"),
    ({**LAMP_ON, "data": {"extra": {"entity_id": "lock.front"}}}, "goes in target"),
    ({"event": "x"}, "can't have a step"),
    ({"wait_template": "{{ true }}"}, "can't have a step"),
    ({"repeat": {"while": [], "sequence": []}}, "count between"),
    ({"if": [{"condition": "device", "device_id": "x"}], "then": []}, "can't use the condition"),
    ({"if": [{"condition": "state", "entity_id": "sensor.secret", "state": "1"}], "then": []}, "isn't shared"),
])
async def test_what_a_skill_may_never_do(hass: HomeAssistant, step, why):
    rt, _ = await _house(hass)
    assert why in rt.skill_maker.problems(_skill([step]))


@pytest.mark.parametrize("text", [
    "{{ states('sensor.secret') }}", "{{ states.light.lamp.state }}", "{{ states | list }}", "{{ expand('group.x') }}",
    "{{ states('sensor.' ~ 'secret') }}", "{{ area_entities('kitchen') }}", "{{ 'sensor.secret' | states }}",
    "{{ ['sensor.secret'] | map('states') | first }}", "{{ ['sensor.secret'] | select('is_state', '42') | list }}",
    "{% set s = states %}{{ s('sensor.secret') }}", "{% set expand = expand %}{{ expand('group.x') }}", "{% import 'x' as x %}{{ x }}", "{{ this.state }}", "{{ broken",
])
async def test_templates_only_read_what_the_voice_may(hass: HomeAssistant, text):
    rt, _ = await _house(hass)
    assert rt.skill_maker.problems(_skill(answer=text))


async def test_never_touch_and_ask_first_are_kept_to(hass: HomeAssistant):
    rt, _ = await _house(hass, never_entities=["light.lamp"])
    assert "never-touch" in rt.skill_maker.problems(_skill([LAMP_ON]))


async def test_a_trial_touches_nothing_and_says_what_it_would_do(hass: HomeAssistant):
    rt, calls = await _house(hass)
    tried = await rt.skill_maker.async_try(_skill([
        {"variables": {"used": "{{ states('sensor.washer') | float(0) }}"}},
        {"repeat": {"count": 3, "sequence": [{**LAMP_ON, "data": {"brightness_pct": "{{ repeat.index * 10 }}"}}, {"delay": {"minutes": 2}}]}},
        {"if": [{"condition": "state", "entity_id": "light.lamp", "state": "on"}], "then": [LAMP_ON], "else": [{"delay": 5}]},
    ], "The washer used {{ (used * 2) | round(1) }} units."))
    assert not calls and hass.states.get("light.lamp").state == "off"
    assert tried["says"] == "The washer used 7.0 units." and tried["seconds"] == 365
    assert tried["does"][0] == ("3 times: switch on: Lamp (brightness pct 10), wait 2 minutes "
                                "(ending with switch on: Lamp (brightness pct 30), wait 2 minutes)")


@pytest.mark.parametrize("skill,why", [
    (lambda: _skill([{**LAMP_ON, "data": {"brightness_pct": 300}}]), "wouldn't accept"),
    (lambda: _skill([LAMP_ON, {"delay": {"hours": 2}}]), "more than 60 minutes"),
    (lambda: _skill(answer="{{ states('sensor.gone_flat') }}"), "there's no"),
    (lambda: _skill(answer="It's {{ state_attr('sensor.washer', 'x') }}."), "isn't an answer"),
    (lambda: _skill(), "wouldn't do or say anything"),
])
async def test_a_trial_finds_what_wouldnt_work(hass: HomeAssistant, skill, why):
    rt, calls = await _house(hass)
    with pytest.raises(Problem, match=why):
        await rt.skill_maker.async_try(skill())
    assert not calls


def _ai(*answers):
    asked = []

    async def generate(hass, data, timeout=0, **_):
        asked.append(data["instructions"])
        await asyncio.sleep(0)
        answer = answers[min(len(asked), len(answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return {"data": answer}

    return patch("custom_components.sentient.ai.async_generate", generate), asked


def _written(steps, answer="All cosy.", **more):
    return {"possible": True, "why_not": "", "name": "Cosy time", "other_names": "make it cosy", "details": "",
            "steps": json.dumps(steps), "answer": answer, **more}


async def test_learned_after_a_mistake_then_a_yes_then_used_and_forgotten(hass: HomeAssistant):
    rt, calls = await _house(hass, routine_verify=False)
    ai, asked = _ai(_written([{**LAMP_ON, "target": {"entity_id": "light.lampp"}}]), _written([LAMP_ON]))
    with ai:
        out = await rt.skill_maker.async_learn("make it cosy in here")
    assert out["tries"] == 2 and "there's no light.lampp" in asked[1] and "sensor.secret" not in asked[0]
    assert not calls and not rt.shortcuts.items
    [idea] = rt.ideas.open
    assert idea["change"] == 'Learn "Cosy time"' and "switch on: Lamp (brightness pct 30)" in idea["because"]
    assert (await rt.ideas.async_answer(idea["id"], True))["changed"]
    result = await rt.shortcuts.async_run("make it cosy", requested_by_person=True)
    assert result["said"] == "All cosy." and len(calls) == 1
    [skill] = rt.skill_maker.summary()["skills"]
    assert skill["worked"] == 1 and skill["asked"] == "make it cosy in here"
    await rt.ideas.async_undo()
    assert not rt.shortcuts.items


async def test_it_says_so_when_it_cant(hass: HomeAssistant):
    rt, _ = await _house(hass)
    said = []

    async def say(text, *a, **k):
        said.append(text)

    rt.speech.async_say = say
    with _ai({"possible": False, "why_not": "there's no projector"})[0]:
        assert "projector" in (await rt.skill_maker.async_learn("start the projector", tell=True))["error"]
    with _ai(_written([{"action": "script.x"}]))[0]:
        assert "3 ways" in (await rt.skill_maker.async_learn("do the script", tell=True))["error"]
    with _ai(RuntimeError("busy"))[0]:
        await rt.skill_maker.async_learn("anything at all", tell=True)
    assert "no projector" in said[0] and "didn't answer" in said[2]
    assert not rt.ideas.open and rt.skill_maker.working is None


async def _known(rt, steps, answer="Done.", seconds=0):
    return rt.shortcuts.upsert({"name": "Cosy time", "actions": steps, "answer": answer, "learned": {"asked": "make it cosy", "seconds": seconds}})


async def test_checked_again_before_every_run_and_mended_after_two_wrong(hass: HomeAssistant):
    rt, calls = await _house(hass, routine_verify=False)
    item = await _known(rt, [LAMP_ON])
    hass.states.async_remove("light.lamp")
    hass.states.async_set("light.lamp_2", "off", {"friendly_name": "Lamp"})
    with _ai(_written([{**LAMP_ON, "target": {"entity_id": ["light.lamp_2"]}}]))[0]:
        assert "there's no light.lamp" in (await rt.shortcuts.async_run("cosy time"))["error"]
        assert not rt.ideas.open
        await rt.shortcuts.async_run("cosy time")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert not calls
    [idea] = rt.ideas.open
    assert idea["change"] == 'Mend "Cosy time"' and "went wrong 2 times" in idea["because"]
    await rt.ideas.async_answer(idea["id"], True)
    assert rt.shortcuts.items[item.id].learned["mended"] == 1
    assert "error" not in await rt.shortcuts.async_run("cosy time")


async def test_a_long_one_carries_on_by_itself_and_can_be_stopped(hass: HomeAssistant):
    rt, calls = await _house(hass, routine_verify=False)
    await _known(rt, [{"delay": {"minutes": 10}}, LAMP_ON], seconds=600)
    out = await rt.shortcuts.async_run("cosy time")
    assert out["said"] == "I've started it. It takes about 10 minutes."
    await asyncio.sleep(0)
    assert "already going" in (await rt.shortcuts.async_run("cosy time"))["error"]
    assert rt.skill_maker.stop("cosy time") == ["Cosy time"]
    await asyncio.sleep(0.05)
    assert not calls and not rt.skill_maker._running


async def test_an_answer_from_what_it_read(hass: HomeAssistant):
    rt, _ = await _house(hass)

    async def items(call):
        return {"todo.shop": {"items": [{"summary": "Milk"}, {"summary": "Eggs"}]}}

    hass.states.async_set("todo.shop", "2", {"friendly_name": "Shopping"})
    hass.services.async_register("todo", "get_items", items, supports_response=SupportsResponse.ONLY)
    steps = [{"action": "todo.get_items", "target": {"entity_id": "todo.shop"}, "response_variable": "shop"}]
    answer = "{{ shop['todo.shop']['items'] | map(attribute='summary') | join(' and ') }}."
    assert (await rt.skill_maker.async_try(_skill(steps, answer)))["says"] == "Milk and Eggs."
    await _known(rt, steps, answer)
    assert (await rt.shortcuts.async_run("cosy time"))["said"] == "Milk and Eggs."


async def test_overnight_one_thing_it_couldnt_answer_is_tried_once(hass: HomeAssistant):
    rt, _ = await _house(hass)
    rt.reliability.summary = lambda days=7: {"recent": [{"asked": "how much has the washer used", "problems": [{"kind": "unanswered"}]}]}
    ai, asked = _ai(_written([], "The washer has used {{ states('sensor.washer') | float(0) }} units."))
    with ai:
        assert await rt.skill_maker.async_from_failures() == "Cosy time"
        assert await rt.skill_maker.async_from_failures() is None
    assert len(asked) == 1 and "couldn't answer" in rt.ideas.open[0]["because"]


async def test_the_daily_limit_and_off(hass: HomeAssistant):
    rt, _ = await _house(hass)
    rt.skill_maker.asked = [dt_util.utcnow().isoformat()] * 6
    assert "limit" in rt.skill_maker.start("something new")["error"]
    rt.skill_maker.asked = [(dt_util.utcnow() - timedelta(days=2)).isoformat()] * 6
    assert rt.skill_maker.may_learn() is None
    rt.options = rt.skill_maker.options = {**rt.options, "learn_skills": False}
    assert "switched off" in rt.skill_maker.start("something new")["error"]


async def test_by_voice(hass: HomeAssistant):
    from custom_components.sentient.llm_api import LearnSkillTool

    rt, _ = await _house(hass)
    tool = LearnSkillTool()
    ctx = llm.LLMContext(platform="t", context=Context(), language="en", assistant="conversation", device_id=None)

    async def call(**args):
        return await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=tool.parameters(args)), ctx)

    with _ai(_written([LAMP_ON]))[0]:
        assert (await call(action="learn", request="make it cosy in here"))["started"]
        assert "still working out" in (await call(action="learn", request="something else"))["error"]
        await hass.async_block_till_done(wait_background_tasks=True)
    assert (await call(action="list"))["last"]["skill"] == "Cosy time"
    assert "error" in await call(action="stop")
    everything = {"sentient_learn_skill", "sentient_run_routine", "sentient_devices", "sentient_book"}
    for text in ("learn how to fade the lights", "can you work out how to do a sunrise", "pulse the lamp like a heartbeat"):
        assert "sentient_learn_skill" in Focus().tools_for(text, None, everything), text


# 22 Dec, live: word for word what was asked of the kitchen speaker, before and after the skill was agreed to
FADES = ("Fade living room lamp to off over the next 10 minutes.", "Fade the living room lamp. Over the next 10 minutes until off.",
         "Fade the living room lamp over the next 10 minutes till off.", "dim the lamp slowly")


@pytest.mark.parametrize("text", FADES)
async def test_a_slow_change_can_be_learned_and_once_learned_is_offered(hass: HomeAssistant, text):
    from tests.test_focus_threads import _api

    rt, _ = await _house(hass)
    assert "sentient_learn_skill" in {t.name for t in (await _api(hass, text)).tools}
    rt.shortcuts.upsert({"name": "Fade living room lamp", "actions": [LAMP_ON], "answer": "Fading.",
                         "learned": {"asked": "Fade the living room lamp to off slowly over ten minutes", "seconds": 0}})
    api = await _api(hass, text)
    assert "sentient_run_routine" in {t.name for t in api.tools}
    assert "ready now" in api.api_prompt and "Fade living room lamp (asked for as" in api.api_prompt


async def test_any_routine_can_be_run_whatever_else_the_request_sounds_like(hass: HomeAssistant):
    from tests.test_focus_threads import _api

    rt, _ = await _house(hass)
    assert "sentient_run_routine" not in {t.name for t in (await _api(hass, "camera calm in 10 minutes")).tools}
    rt.shortcuts.upsert({"name": "Camera calm", "actions": [LAMP_ON]})
    api = await _api(hass, "camera calm in 10 minutes")
    assert "sentient_run_routine" in {t.name for t in api.tools} and "Camera calm" in api.api_prompt
    assert "ready now" not in api.api_prompt  # it was made by a person, not learned


async def test_asked_to_learn_what_it_knows_it_names_the_skill(hass: HomeAssistant):
    from custom_components.sentient.llm_api import LearnSkillTool

    rt, _ = await _house(hass)
    rt.shortcuts.upsert({"name": "Fade living room lamp", "actions": [LAMP_ON], "answer": "Fading.",
                         "learned": {"asked": "Fade the living room lamp to off slowly over ten minutes", "seconds": 0}})
    tool = LearnSkillTool()
    ctx = llm.LLMContext(platform="t", context=Context(), language="en", assistant="conversation", device_id=None)

    async def learn(**args):
        return await tool.async_call(hass, llm.ToolInput(tool_name=tool.name, tool_args=tool.parameters({"action": "learn", **args})), ctx)

    out = await learn(request="fade the living room lamp until off over 10 minutes")
    assert out["already_learned"] == "Fade living room lamp" and rt.skill_maker.working is None
    assert rt.skill_maker.already("fade the kitchen light over ten minutes") is None
    with patch.object(rt.skill_maker, "start", return_value={"started": True}) as start:
        shorter = await learn(request="fade the living room lamp to off over one minute")
        assert "already_learned" not in shorter
        start.assert_called_once_with("fade the living room lamp to off over one minute")
    with _ai(_written([LAMP_ON]))[0]:
        assert (await learn(request="fade the living room lamp up at dawn", different=True))["started"]
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_slow_fade_is_made_of_steps_that_can_be_stopped(hass: HomeAssistant):
    rt, calls = await _house(hass, routine_verify=False)
    hass.services.async_register("light", "turn_off", lambda call: None)
    long = {"action": "light.turn_off", "target": {"entity_id": ["light.lamp"]}, "data": {"transition": 600}}
    steps = [{"variables": {"start": "{{ state_attr('light.lamp', 'brightness') | int(255) }}"}},
             {"repeat": {"count": 20, "sequence": [
                 {"condition": "state", "entity_id": "light.lamp", "state": "on"},
                 {"action": "light.turn_on", "target": {"entity_id": ["light.lamp"]},
                  "data": {"brightness_pct": "{{ (start * (20 - repeat.index) / 20 / 2.55) | int }}"}},
                 {"delay": {"seconds": 30}}]}}]
    ai, asked = _ai(_written([long]), _written(steps, "Fading the lamp."))
    with ai:
        out = await rt.skill_maker.async_learn("fade the lamp to off over ten minutes")
    assert out["tries"] == 2 and "small steps" in asked[1]
    [idea] = rt.ideas.open
    assert idea["data"]["seconds"] == 600
    assert rt.skill_maker.problems(_skill([long])) is None  # one agreed to before this still runs
    await rt.ideas.async_answer(idea["id"], True)
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp", "brightness": 255})
    assert "about 10 minutes" in (await rt.shortcuts.async_run("cosy time"))["said"]
    await asyncio.sleep(0.05)
    assert [c.data["brightness_pct"] for c in calls] == [95]
    assert rt.skill_maker.stop() == ["Cosy time"]


async def test_a_different_or_negated_fade_is_not_the_learned_request(hass: HomeAssistant):
    rt, _ = await _house(hass)
    rt.shortcuts.upsert({"name": "Fade living room lamp", "actions": [LAMP_ON],
                         "learned": {"asked": "Fade the living room lamp to off slowly over ten minutes"}})
    for request in ("fade the living room lamp over one minute", "fade the living room lamp over 10 seconds",
                    "do not fade the living room lamp", "don't fade the living room lamp",
                    "fade the living room lamp up to 80%", "fade living room lamp and kitchen lamp"):
        assert rt.skill_maker.already(request) is None, request
    assert rt.skill_maker.already("please fade living room lamp")
    assert rt.skill_maker.already("fade the living room lamp until off over 10 minutes")
    assert rt.skill_maker.already("fade the living room lamp over 10 minutes until off")


async def test_a_skill_that_only_answers_must_work_its_answer_out(hass: HomeAssistant):
    """31 Dec: a skill was proposed that would answer "Is the bedroom window shut?" with fixed words."""
    rt, _ = await _house(hass)
    hass.states.async_set("binary_sensor.bedroom_window", "off", {"friendly_name": "Bedroom window"})
    why = rt.skill_maker.problems(_skill(answer="Yes, the bedroom window is shut."))
    assert why and "same whatever" in why
    with pytest.raises(Problem, match="same whatever"):
        await rt.skill_maker.async_try(_skill(answer="Yes, the bedroom window is shut."))
    looked_up = "{{ 'Yes' if is_state('binary_sensor.bedroom_window', 'off') else 'No' }}."
    assert rt.skill_maker.problems(_skill(answer=looked_up)) is None
