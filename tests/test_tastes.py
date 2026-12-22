"""How people like it (tastes.py): only a person's own lasting choices are learned, and a level is only given when sure."""
from datetime import timedelta

from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.sentient.focus import current_request
from custom_components.sentient.privacy import forget_recent
from tests.test_phase3 import _setup

LAMP, MAIN = "light.lounge_lamp", "climate.main"


async def _house(hass, **options):
    entry = await _setup(hass, heating_entities=[MAIN], **options)
    hass.states.async_set(LAMP, "off", {"friendly_name": "Lounge lamp"})
    hass.states.async_set(MAIN, "heat", {"temperature": 18, "friendly_name": "Heating"})

    async def light(call):
        pct = call.data.get("brightness_pct")
        hass.states.async_set(LAMP, "on", {"friendly_name": "Lounge lamp", "brightness": round((pct or 100) * 2.55)}, context=call.context)

    async def climate(call):
        hass.states.async_set(MAIN, "heat", {"temperature": call.data["temperature"], "friendly_name": "Heating"}, context=call.context)

    hass.services.async_register("light", "turn_on", light)
    hass.services.async_register("climate", "set_temperature", climate)
    await hass.async_block_till_done()
    entry.runtime_data.memory._index = None
    return entry.runtime_data


async def _choose(hass, freezer, value, *, context=None, asked=None, lasts=True, entity=LAMP):
    token = current_request.set(asked)
    try:
        if entity == LAMP:
            await hass.services.async_call("light", "turn_on", {"entity_id": LAMP, "brightness_pct": value}, blocking=True, context=context)
        else:
            await hass.services.async_call("climate", "set_temperature", {"entity_id": MAIN, "temperature": value}, blocking=True, context=context)
    finally:
        current_request.reset(token)
    if not lasts:
        hass.states.async_set(LAMP, "off", {"friendly_name": "Lounge lamp"})
    freezer.tick(301)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _days(hass, freezer, user, values, **kwargs):
    for value in values:
        await _choose(hass, freezer, value, context=Context(user_id=user.id), **kwargs)
        freezer.tick(timedelta(days=1) - timedelta(seconds=301))


async def test_what_someone_chooses_each_evening_is_learned_and_given(hass: HomeAssistant, freezer, hass_admin_user):
    rt = await _house(hass)
    await _days(hass, freezer, hass_admin_user, [40, 45, 40])
    assert rt.tastes.usual(LAMP) is None  # three isn't enough
    await _days(hass, freezer, hass_admin_user, [40])
    assert rt.tastes.usual(LAMP)["level"] == 40
    line = rt.tastes.prompt_line("turn the lounge lamp on a bit brighter")
    assert "Lounge lamp 40%" in line and "always wins" not in line
    for asked in ("turn the lounge lamp on at 70 percent", "is the lounge lamp on?", "boil the kettle"):
        assert rt.tastes.prompt_line(asked) is None
    freezer.tick(timedelta(hours=8))
    assert rt.tastes.usual(LAMP) is None  # nothing known about this time of day


async def test_the_heating_when_nobody_names_it(hass: HomeAssistant, freezer, hass_admin_user):
    rt = await _house(hass)
    await _days(hass, freezer, hass_admin_user, [20, 20.5, 20, 20], entity=MAIN)
    assert "Heating 20 degrees" in rt.tastes.prompt_line("it's a bit cold in here, warm it up")


async def test_only_a_persons_own_lasting_choice_counts(hass: HomeAssistant, freezer, hass_admin_user):
    rt = await _house(hass)
    mine = Context(user_id=hass_admin_user.id)
    await _choose(hass, freezer, 40)  # an automation or a script: nobody's
    await _choose(hass, freezer, 40, context=mine, lasts=False)  # switched off again
    await _choose(hass, freezer, 40, context=mine, asked="make the lounge lamp cosy")  # the AI picked it
    assert rt.tastes.choices == {}
    await _choose(hass, freezer, 40, context=mine, asked="set the lounge lamp to 40 percent")
    assert [c["v"] for c in rt.tastes.choices[LAMP]] == [40]


async def test_sentients_own_doing_never_counts(hass: HomeAssistant, freezer, hass_admin_user):
    from custom_components.sentient.own import own_context

    rt = await _house(hass)
    await _choose(hass, freezer, 40, context=own_context(hass, "routine"))
    assert rt.tastes.choices == {}


async def test_a_light_set_differently_each_time_is_left_out(hass: HomeAssistant, freezer, hass_admin_user):
    rt = await _house(hass)
    await _days(hass, freezer, hass_admin_user, [10, 90, 40, 70, 100, 20])
    assert rt.tastes.usual(LAMP) is None and rt.tastes.summary() == []


async def test_wrong_more_often_than_right_is_not_used(hass: HomeAssistant, freezer, hass_admin_user):
    rt = await _house(hass)
    await _days(hass, freezer, hass_admin_user, [40, 40, 40, 40, 40])
    assert rt.tastes.summary()[0] | {"entity_id": "", "name": ""} == {
        "entity_id": "", "name": "", "level": 40, "unit": "%", "times": 5, "checked": 1, "right": 1}
    for c in rt.tastes.choices[LAMP][-4:]:
        c["right"] = False
    assert rt.tastes.usual(LAMP) is None


async def test_recognised_voices_come_first(hass: HomeAssistant, freezer, hass_admin_user):
    rt = await _house(hass)
    await _days(hass, freezer, hass_admin_user, [40, 40, 40, 40, 40, 40, 40, 40, 40])
    for c in rt.tastes.choices[LAMP][:4]:
        c.update(who="sam", v=80)
    assert rt.tastes.usual(LAMP, "sam")["level"] == 80
    assert rt.tastes._worked_out(LAMP, "alex") is None  # the two together are too far apart to say


@pytest.mark.parametrize("how", ["off", "guests", "forget"])
async def test_off_guests_and_forgetting(hass: HomeAssistant, freezer, hass_admin_user, how):
    rt = await _house(hass)
    await _days(hass, freezer, hass_admin_user, [40, 40, 40, 40])
    if how == "off":
        rt.tastes.options = {**rt.tastes.options, "learn_levels": False}
        rt.tastes.configure()
        await _choose(hass, freezer, 40, context=Context(user_id=hass_admin_user.id))
        assert rt.tastes.choices == {}
    elif how == "guests":
        rt.speech.guest_mode = True
        await _choose(hass, freezer, 40, context=Context(user_id=hass_admin_user.id))
        assert len(rt.tastes.choices[LAMP]) == 4 and rt.tastes.prompt_line("dim the lounge lamp") is None
    else:
        forget_recent(rt, 36)
        assert len(rt.tastes.choices[LAMP]) == 3


async def test_it_reaches_the_voice(hass: HomeAssistant, freezer, hass_admin_user):
    from homeassistant.helpers import llm

    from custom_components.sentient.llm_api import SentientAPI

    rt = await _house(hass)
    await _days(hass, freezer, hass_admin_user, [40, 40, 40, 40])
    api = next(a for a in llm.async_get_apis(hass) if isinstance(a, SentientAPI))
    token = current_request.set("make the lounge lamp cosy")
    try:
        prompt = (await api.async_get_api_instance(llm.LLMContext("test", Context(), "en", "conversation", None))).api_prompt
    finally:
        current_request.reset(token)
    assert "Lounge lamp 40%" in prompt
