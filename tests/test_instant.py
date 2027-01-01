"""Instant answers: everyday questions straight from the house, before any AI."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.sentient.instant import async_answer
from tests.test_voice_sessions_control import agent, request, response
from tests.test_guarded_command_reply import assist  # noqa: F401


async def _house(hass: HomeAssistant):
    assert await async_setup_component(hass, "homeassistant", {})
    hass.states.async_set("light.kitchen_light", "on", {"friendly_name": "Kitchen light"})
    hass.states.async_set("light.kitchen_lamp", "off", {"friendly_name": "Kitchen lamp"})
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door", "device_class": "door"})
    hass.states.async_set("light.secret", "on", {"friendly_name": "Secret light"})
    hass.states.async_set("weather.home", "partlycloudy", {"temperature": 6.4, "temperature_unit": "°C"})
    for e in ("light.kitchen_light", "light.kitchen_lamp", "binary_sensor.back_door"):
        async_expose_entity(hass, "conversation", e, True)
    async_expose_entity(hass, "conversation", "light.secret", False)
    bedroom = ar.async_get(hass).async_get_or_create("Bedroom")
    er.async_get(hass).async_get_or_create("sensor", "test", "bed_t", suggested_object_id="bedroom_temp")
    er.async_get(hass).async_update_entity("sensor.bedroom_temp", area_id=bedroom.id)
    hass.states.async_set("sensor.bedroom_temp", "18.5", {"device_class": "temperature", "unit_of_measurement": "°C"})
    async_expose_entity(hass, "conversation", "sensor.bedroom_temp", True)
    return SimpleNamespace(options={"instant_answers": True}, speech=SimpleNamespace(guest_mode=False))


async def test_everyday_questions(hass: HomeAssistant) -> None:
    rt = await _house(hass)
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("Is the kitchen light on?") == "Yes, the Kitchen light is on."
    assert await ask("is the kitchen lamp on") == "No, the Kitchen lamp is off."
    assert await ask("Is the back door open?") == "No, the Back door is closed."
    assert await ask("What's the temperature outside?") == "It's 6.4°C outside and partly cloudy."
    assert await ask("How warm is it in the bedroom?") == "It's 18.5°C in the Bedroom."
    assert (await ask("What time is it?")).startswith("It's ")


async def test_anything_doubtful_goes_to_the_ai(hass: HomeAssistant) -> None:
    rt = await _house(hass)
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("Is the secret light on?") is None  # not exposed to voice
    assert await ask("Is the kitchen on?") is None  # not one device
    assert await ask("Turn the kitchen light on") is None  # a command, never answered here
    assert await ask("Is the kitchen light on and the lamp off?") is None
    assert await ask("Is it on?") is None
    rt.options["instant_answers"] = False
    assert await ask("Is the kitchen light on?") is None


async def test_the_agent_answers_without_the_ai_and_keeps_the_conversation(hass: HomeAssistant) -> None:
    rt_house = await _house(hass)
    obj, rt = agent(hass, {**rt_house.options})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("from the AI"))) as ai:
        result = await obj.async_process(request("Is the kitchen light on?", cid=None))
        assert result.response.speech["plain"]["speech"] == "Yes, the Kitchen light is on."
        ai.assert_not_awaited()
        from homeassistant.components.conversation.chat_log import DATA_CHAT_LOGS

        log = hass.data[DATA_CHAT_LOGS][result.conversation_id]
        assert [c.role for c in log.content][-2:] == ["user", "assistant"]
        assert log.content[-1].content == "Yes, the Kitchen light is on."
        await obj.async_process(request("Turn it off", cid=result.conversation_id))
        ai.assert_awaited_once()


async def _qualified_house(hass):
    rt = await _house(hass)
    kitchen = ar.async_get(hass).async_get_or_create("Kitchen")
    annex = ar.async_get(hass).async_get_or_create("Annex")
    ar.async_get(hass).async_update(annex.id, aliases={"Extension"})
    registry = er.async_get(hass)
    hass.states.async_remove("light.kitchen_light")
    hass.states.async_remove("light.kitchen_lamp")
    for name, area, aliases in (
        ("kitchen_light", kitchen, {"Big light"}),
        ("kitchen_lamp", kitchen, {"Reading lamp"}),
        ("annex_lamp", annex, {"Floor lamp"}),
    ):
        entry = registry.async_get_or_create("light", "test", name, suggested_object_id=name)
        registry.async_update_entity(entry.entity_id, area_id=area.id, aliases=aliases)
        async_expose_entity(hass, "conversation", entry.entity_id, True)
    hass.states.async_set("light.kitchen_light", "on", {"friendly_name": "Kitchen light"})
    hass.states.async_set("light.kitchen_lamp", "off", {"friendly_name": "Kitchen lamp"})
    hass.states.async_set("light.annex_lamp", "on", {"friendly_name": "Annex lamp"})
    return rt, kitchen, annex


async def test_exact_room_and_alias_questions_bypass_the_ai(hass):
    rt, _kitchen, _annex = await _qualified_house(hass)
    obj, _ = agent(hass, rt.options)
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        for question, expected in (
            ("Is the big light on?", "Yes, the Kitchen light is on."),
            ("Is the lamp in the kitchen on?", "No, the Kitchen lamp is off."),
            ("Is the reading lamp on in the kitchen right now?", "No, the Kitchen lamp is off."),
            ("Is the light in the extension on.", "Yes, the Annex lamp is on."),
            ("Is the floor lamp still off?", "No, the Annex lamp is on."),
        ):
            result = await obj.async_process(request(question, cid=None))
            assert result.response.speech["plain"]["speech"] == expected
        ai.assert_not_awaited()
        # Use the current report, not a cached answer.
        hass.states.async_set("light.annex_lamp", "off", {"friendly_name": "Annex lamp"})
        result = await obj.async_process(request("Is the floor lamp on?", cid=None))
        assert result.response.speech["plain"]["speech"] == "No, the Annex lamp is off."
        ai.assert_not_awaited()


async def test_qualified_questions_do_not_guess_or_cross_scope(hass):
    rt, kitchen, annex = await _qualified_house(hass)
    ask = lambda text: async_answer(hass, rt, text, None)  # noqa: E731
    for question in ("Is the light in the kitchen on?", "Is the lamp on?", "Is the lamp in the garden on?",
                     "Is it on in the kitchen?", "Is the floor lamp in the kitchen on?",
                     "Is the lamp in the kitchen on and the fan off?", "Turn the light in the annex on"):
        assert await ask(question) is None
    # Even an unexposed second matching light means a generic type is ambiguous.
    async_expose_entity(hass, "conversation", "light.kitchen_light", False)
    assert await ask("Is the light in the kitchen on?") is None
    assert await ask("Is the big light on?") is None
    registry = er.async_get(hass)
    registry.async_update_entity("light.kitchen_lamp", aliases={"Floor lamp"})
    assert await ask("Is the floor lamp on?") is None
    assert await ask("Is the floor lamp in the kitchen on?") == "No, the Kitchen lamp is off."
    ar.async_get(hass).async_update(kitchen.id, aliases={"Extension"})
    assert await ask("Is the light in the extension on?") is None
    rt.profiles = SimpleNamespace(for_area=lambda area: {"private": True} if area == annex.id else {})
    assert await ask("Is the lamp in the annex on?") is None


async def test_qualified_questions_require_current_authorised_source(hass):
    from homeassistant.core import Context

    rt, _kitchen, _annex = await _qualified_house(hass)
    ask = lambda text: async_answer(hass, rt, text, None)  # noqa: E731
    context = Context(user_id="limited")
    user = SimpleNamespace(is_active=True, permissions=SimpleNamespace(check_entity=lambda *_: False))
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        assert await async_answer(hass, rt, "Is the lamp in the annex on?", context) is None
    registry = er.async_get(hass)
    registry.async_update_entity("light.annex_lamp", aliases={"Access token"})
    assert await ask("Is the lamp in the annex on?") is None
    registry.async_update_entity("light.annex_lamp", aliases={"Floor lamp"})
    for flags in ({"assumed_state": True}, {"restored": True}, {"entity_id": ["light.kitchen_lamp"]}):
        hass.states.async_set("light.annex_lamp", "on", {"friendly_name": "Annex lamp", **flags})
        assert await ask("Is the floor lamp on?") is None
    hass.states.async_set("light.annex_lamp", "unavailable", {"friendly_name": "Annex lamp"})
    assert "isn't reporting" in (await ask("Is the floor lamp on?") or "")
    registry.async_update_entity("light.annex_lamp", hidden_by=er.RegistryEntryHider.USER)
    assert await ask("Is the floor lamp on?") is None


async def test_qualified_query_rejects_missing_duplicate(hass):
    rt, _kitchen, annex = await _qualified_house(hass)
    ask = lambda text: async_answer(hass, rt, text, None)  # noqa: E731
    assert await ask("Is the light in the annex on?") == "Yes, the Annex lamp is on."
    registry = er.async_get(hass)
    missing = registry.async_get_or_create("light", "test", "other_annex", suggested_object_id="other_annex")
    registry.async_update_entity(missing.entity_id, area_id=annex.id, aliases={"Floor lamp"})
    assert hass.states.get(missing.entity_id) is None
    assert await ask("Is the light in the annex on?") is None
    assert await ask("Is the floor lamp on?") is None



@pytest.mark.parametrize(("domain", "state"), [("binary_sensor", "on"), ("cover", "open"), ("lock", "locked")])
async def test_other_state_domains_are_ambiguity_only_not_power_answers(hass, domain, state):
    rt, _kitchen, annex = await _qualified_house(hass)
    ask = lambda text: async_answer(hass, rt, text, None)  # noqa: E731
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(domain, "test", "device", suggested_object_id="other_device")
    registry.async_update_entity(entry.entity_id, area_id=annex.id, aliases={"Floor lamp"})
    hass.states.async_set(entry.entity_id, state, {"friendly_name": "Other device"})
    async_expose_entity(hass, "conversation", entry.entity_id, True)

    # The earlier state path did not directly answer these on/off domains.
    assert await ask("Is the other device on?") is None
    # Do not select the lamp just because only its domain has an on/off answer.
    assert await ask("Is the floor lamp on?") is None
    assert await ask("Is the floor lamp in the annex on?") is None
    assert await ask("Is the back door open?") == "No, the Back door is closed."


async def test_polish_weather_and_device_state_need_no_provider(hass):
    from dataclasses import replace

    from custom_components.sentient.phrases import translate

    await _house(hass)
    hass.states.async_set("weather.home", "cloudy", {"temperature": 2, "temperature_unit": "°C"})
    hass.states.async_set("light.kitchen_light", "off", {"friendly_name": "Kitchen light"})
    obj, _ = agent(hass, {"instant_answers": True})
    with patch.object(obj, "_async_process_legacy", AsyncMock()) as ai:
        result = await obj.async_process(replace(request("Jaka jest pogoda?"), language="pl"))
        assert result.response.speech["plain"]["speech"] == "Na zewnątrz jest pochmurno, 2°C."
        assert translate("It's cloudy, 2°C out.", "pl") == "Na zewnątrz jest pochmurno, 2°C."
        result = await obj.async_process(replace(request("Is the kitchen light on?"), language="pl"))
        assert result.response.speech["plain"]["speech"] == "Nie. Kitchen light: wyłączone."
        ai.assert_not_awaited()


def test_instant_answers_and_prompt_size_are_measured() -> None:
    from custom_components.sentient.conversation_quality import ConversationQuality

    q = ConversationQuality()
    for n in range(10):
        q.record(text="is the lamp on", reply=f"Yes {n}.", carried=False, asked_back=False, error=False, ms=40, instant=True)
        q.record(text="tell me a joke", reply=f"Joke {n}.", carried=False, asked_back=False, error=False, ms=2400,
                 prompt_chars=6000)
    speed = q.summary()["speed"]
    assert speed == {"instant_answers": 10, "instant_ms": 40, "ai_ms": None, "prompt_chars": 6000,
                     "tool_chars": None, "tools": None, "prompt_same": None}


async def test_whats_on_the_calendar(hass: HomeAssistant, freezer) -> None:
    from homeassistant.core import SupportsResponse

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-11-22T10:00:00+00:00")
    rt = await _house(hass)
    hass.states.async_set("calendar.family", "off", {"friendly_name": "Family"})
    async_expose_entity(hass, "conversation", "calendar.family", True)
    events = [{"summary": "Recorded visit", "start": "2026-11-22T07:00:00+00:00", "end": "2026-11-22T07:05:00+00:00"},
              {"summary": "Dentist", "start": "2026-11-23T09:30:00+00:00", "end": "2026-11-23T10:00:00+00:00"},
              {"summary": "Football", "start": "2026-11-25T18:00:00+00:00", "end": "2026-11-25T19:00:00+00:00"}]

    async def get_events(call):
        from homeassistant.util import dt as dt_util

        end = call.data["end_date_time"]
        end = end if not isinstance(end, str) else dt_util.parse_datetime(end)
        return {"calendar.family": {"events": [e for e in events if dt_util.parse_datetime(e["start"]) < end]}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("What's on my calendar today?") == "On your calendar today: Recorded visit, today at 07:00 until 07:05."
    assert "Recorded visit" in (await ask("What was on my calendar earlier today?") or "")
    assert await ask("What's on my calendar for the rest of today?") == "There's nothing on your calendar for the rest of today."
    assert (await ask("Have I got anything on tomorrow?")).startswith("On your calendar tomorrow: Dentist, tomorrow")
    week = await ask("What's on my calendar this week?")
    assert "Dentist" in week and "Football" in week and "Recorded visit" not in week
    rt.speech.guest_mode = True
    assert await ask("What's on my calendar this week?") is None


async def test_lock_with_no_smart_lock_is_answered_plainly(hass: HomeAssistant) -> None:
    rt = await _house(hass)
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    reply = await ask("Can you lock the back door?")
    assert reply == "There's no smart lock I can use, so that one needs doing by hand — the Back door is shut."
    assert "doesn't have locks" not in reply
    assert (await ask("lock the front door")).startswith("There's no smart lock I can use")  # no sensor named that
    rt.speech.guest_mode = True
    assert await ask("Unlock the back door please") == "There's no smart lock I can use, so that one needs doing by hand."


async def test_a_real_smart_lock_is_left_to_the_voice(hass: HomeAssistant) -> None:
    rt = await _house(hass)
    hass.states.async_set("lock.front", "locked", {"friendly_name": "Front door"})
    async_expose_entity(hass, "conversation", "lock.front", True)
    assert await async_answer(hass, rt, "Can you lock the back door?", None) is None


async def test_direct_readings_respect_signed_in_user_permissions(hass: HomeAssistant) -> None:
    from homeassistant.core import Context

    rt = await _house(hass)
    async_expose_entity(hass, "conversation", "calendar.shared", True)
    hass.states.async_set("calendar.shared", "off")
    user = SimpleNamespace(is_active=True, permissions=SimpleNamespace(check_entity=lambda *_: False))
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        context = Context(user_id="limited")
        for question in ("Is the kitchen light on?", "What's the temperature outside?", "What's on my calendar today?"):
            assert await async_answer(hass, rt, question, context) is None
        # A recognised room with no authorised usable source is answered
        # locally without revealing the value or prompting the model to guess.
        assert await async_answer(hass, rt, "How warm is it in the bedroom?", context) == (
            "I don't have a recent usable temperature reading for that room.")
        assert "is shut" not in (await async_answer(hass, rt, "Lock the back door", context) or "")


async def test_follow_up_after_instant_answer_keeps_the_subject(hass):
    """'And the kitchen?' after an instant answer goes to the AI with the subject, not 'Which device?'."""
    await _house(hass)
    hass.states.async_set("weather.home", "cloudy", {"temperature": 2, "temperature_unit": "°C"})
    obj, rt = agent(hass, {"instant_answers": True, "conversation_sessions": True, "contextual_followups": True})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("The kitchen is 19°C."))) as ai, \
            patch("custom_components.sentient.followups.async_should_expose", return_value=True):
        first = await obj.async_process(request("What's the weather?", device=None))
        ai.assert_not_awaited()
        second = await obj.async_process(request("And tomorrow?", cid=first.conversation_id, device=None))
    assert second.response.speech["plain"]["speech"].startswith("The kitchen is 19°C.")
    assert "What's the weather?" in ai.call_args.args[0].extra_system_prompt


async def test_adjacent_public_weather_followups_use_the_local_forecast(hass):
    from tests.test_everyday_requests import _daily

    await _house(hass)
    _daily(hass)
    obj, _ = agent(hass, {"instant_answers": True, "conversation_sessions": True,
                          "contextual_followups": True, "carry_on_minutes": 3})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        first = await obj.async_process(request("What's the weather?"))
        assert first.response.speech["plain"]["speech"] == "It's 6°C outside and cloudy."
        second = await obj.async_process(request("And tomorrow?", cid=first.conversation_id))
        assert second.response.speech["plain"]["speech"] == (
            "Tomorrow will be partly cloudy, with a high of 14 degrees and a low of 12.")
        today = await obj.async_process(request("What about today?", cid=second.conversation_id))
        assert today.response.speech["plain"]["speech"] == (
            "Today's forecast is cloudy, with a high of 8 degrees and a low of 3.")
        ai.assert_not_awaited()


async def test_weather_topic_does_not_survive_another_turn_or_room(hass):
    from tests.test_everyday_requests import _daily

    await _house(hass)
    _daily(hass)
    obj, _ = agent(hass, {"instant_answers": True, "carry_on_minutes": 3})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        await obj.async_process(request("What's the weather?"))
        await obj.async_process(request("Is the kitchen lamp on?"))
        result = await obj.async_process(request("And tomorrow?"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        assert ai.await_count == 1
        await obj.async_process(request("What's the weather?"))
        result = await obj.async_process(request("And tomorrow?", device="elsewhere"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        assert ai.await_count == 2
        # A misheard intervening request exits before normal local processing.
        await obj.async_process(request("What's the weather?"))
        with patch.object(obj, "_misheard", return_value="Could you repeat that?"):
            await obj.async_process(request("Unclear speech"))
        result = await obj.async_process(request("And tomorrow?"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        assert ai.await_count == 3


async def test_weather_topic_does_not_cross_privacy_or_missing_forecast(hass):
    from tests.test_everyday_requests import _daily

    await _house(hass)
    _daily(hass)
    obj, rt = agent(hass, {"instant_answers": True, "carry_on_minutes": 3})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        await obj.async_process(request("What's the weather?"))
        rt.speech = SimpleNamespace(_privacy_generation=1, guest_mode=False)
        result = await obj.async_process(request("And tomorrow?"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        assert ai.await_count == 1
        await obj.async_process(request("What's the weather?"))
        hass.services.async_remove("weather", "get_forecasts")
        result = await obj.async_process(request("And tomorrow?"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        assert ai.await_count == 2


async def test_late_weather_answer_cannot_restore_an_old_topic(hass):
    import asyncio

    from custom_components.sentient.instant import async_answer as real_answer
    from tests.test_everyday_requests import _daily

    await _house(hass)
    _daily(hass)
    obj, _ = agent(hass, {"instant_answers": True, "carry_on_minutes": 3})
    waiting, release = asyncio.Event(), asyncio.Event()

    async def slow_answer(*args, **kwargs):
        if args[2] == "What's the weather?":
            waiting.set()
            await release.wait()
        return await real_answer(*args, **kwargs)

    with patch("custom_components.sentient.instant.async_answer", slow_answer), \
            patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        old = asyncio.create_task(obj.async_process(request("What's the weather?")))
        await waiting.wait()
        await obj.async_process(request("Is the kitchen lamp on?"))
        release.set()
        await old
        result = await obj.async_process(request("And tomorrow?"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        ai.assert_awaited_once()


# ----- Friday plan step 6, stage A: bins, lists, appliances and watches ---------------------------------------------
def _families(hass, rt, *, bins=None, items=None, appliances=(), watches=()):
    from homeassistant.core import ServiceCall, SupportsResponse

    rt.bins = SimpleNamespace(calendars=lambda: ["calendar.bins"] if bins is not ... else [],
                              async_voice_collection_tomorrow=AsyncMock(return_value=(bins if bins is not ... else None, True)))
    if bins is not ...:
        hass.states.async_set("calendar.bins", "off")
        async_expose_entity(hass, "conversation", "calendar.bins", True)
    # Synthetic formatting fixtures stand in for verified, registered sources.
    # The event-driven voice evidence is exercised in test_appliance_voice.py.
    for item in appliances:
        entity = item["entity_id"]
        er.async_get(hass).async_get_or_create("sensor", "test", entity, suggested_object_id=entity.split(".")[1])
        hass.states.async_set(entity, "running" if item["running"] else "idle")
        async_expose_entity(hass, "conversation", entity, True)
    def voice_evidence(entity):
        item = next(a for a in appliances if a["entity_id"] == entity)
        return {"activity": "active" if item["running"] else "resting",
                "start_verified": item["running"], "last_finished_at": item.get("last_finished_at")}
    rt.appliances = SimpleNamespace(listing=lambda: list(appliances), voice_evidence=voice_evidence)
    rt.watches = SimpleNamespace(watches=lambda: list(watches))
    if items is not None:
        hass.states.async_set("todo.shopping_list", "2", {"friendly_name": "Shopping list"})
        async_expose_entity(hass, "conversation", "todo.shopping_list", True)

        async def get_items(call: ServiceCall):
            return {"todo.shopping_list": {"items": items}}

        hass.services.async_register("todo", "get_items", get_items, supports_response=SupportsResponse.ONLY)
    return rt


async def test_household_families_answer_from_the_house(hass: HomeAssistant) -> None:
    rt = _families(hass, await _house(hass), bins="Recycling",
                   items=[{"summary": "milk", "status": "needs_action"}, {"summary": "eggs", "status": "needs_action"},
                          {"summary": "flour", "status": "completed"}],
                   appliances=[{"entity_id": "sensor.washer_power", "name": "Washing machine", "running": True,
                                "started": "14:10", "done_about": "15:20"},
                               {"entity_id": "sensor.dishwasher_power", "name": "Dishwasher", "running": False,
                                "last_finished": "Mon 21:40"}],
                   watches=[SimpleNamespace(what="the back door left open", kind="watch"),
                            SimpleNamespace(what="pizza", kind="reminder")])
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("Which bin goes out tomorrow?") == "Tomorrow's collection is Recycling."
    assert await ask("What's on the shopping list?") == "The Shopping list has milk and eggs."
    assert await ask("Has the washing machine finished?") == (
        "The washing machine is still running, since 14:10, and is usually done about 15:20.")
    assert await ask("Is the dishwasher done?") == "The dishwasher last reported resting, but I can't confirm a completed run."
    assert await ask("What are you keeping an eye on?") == "I'm keeping an eye on the back door left open."
    rt.watches = SimpleNamespace(watches=[SimpleNamespace(what="tell me when the back door closes", kind="watch")])
    assert await ask("What are you keeping an eye on?") == "I'll tell you when the back door closes."
    rt.watches.watches.append(SimpleNamespace(what="the garage door", kind="watch"))
    assert await ask("What are you keeping an eye on?") == (
        "I'm keeping an eye on the garage door, and I'll tell you when the back door closes.")


async def test_household_families_only_answer_when_they_know(hass: HomeAssistant) -> None:
    rt = _families(hass, await _house(hass), bins=None, items=[], appliances=[
        {"entity_id": "sensor.washer_power", "name": "Washer", "running": False},
        {"entity_id": "sensor.dryer_power", "name": "Washer dryer", "running": False, "last_finished": "Sun 10:00"},
        {"entity_id": "sensor.oven_power", "name": "Oven", "running": False}])
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("Which bin goes out tomorrow?") == "There's no bin collection on the calendar for tomorrow."
    assert await ask("What's on the shopping list?") == "The Shopping list is empty."
    assert await ask("Has the oven finished?") == "The oven last reported resting, but I can't confirm a completed run."
    assert await ask("Has the washer finished?") == "I can't identify one authorised appliance for that request."
    assert await ask("Has the kettle finished?") is None  # not a watched appliance
    assert await ask("What's on the garden list?") is None  # no such list: the AI can ask
    assert await ask("What are you keeping an eye on?") == "I'm not keeping an eye on anything at the moment."
    rt.bins = SimpleNamespace(calendars=lambda: [], async_collection_tomorrow=AsyncMock(return_value=None))
    assert await ask("Which bin goes out tomorrow?") is None  # no bin calendar at all


async def test_household_families_respect_guests_commands_permissions_and_the_switch(hass: HomeAssistant) -> None:
    rt = _families(hass, await _house(hass), bins="Recycling", items=[{"summary": "milk", "status": "needs_action"}],
                   watches=[SimpleNamespace(what="the gate", kind="watch")])
    ask = lambda t, **kw: async_answer(hass, rt, t, None, **kw)  # noqa: E731
    assert await ask("Add milk to the shopping list") is None  # a command never matches
    assert await ask("Put the bins out tomorrow") is None
    assert await ask("What's on the shopping list?", language="pl") is None  # English phrasing only for now
    async_expose_entity(hass, "conversation", "todo.shopping_list", False)
    assert await ask("What's on the shopping list?") is None  # not exposed to voice
    async_expose_entity(hass, "conversation", "todo.shopping_list", True)
    rt.speech.guest_mode = True
    for question in ("Which bin goes out tomorrow?", "What's on the shopping list?", "What are you keeping an eye on?"):
        assert await ask(question) is None, question
    rt.speech.guest_mode = False
    rt.options["instant_answers"] = False
    assert await ask("What are you keeping an eye on?") is None


async def test_backup_answers_reuse_the_household_families(hass: HomeAssistant) -> None:
    from custom_components.sentient import local_answers

    rt = _families(hass, await _house(hass), items=[{"summary": "milk", "status": "needs_action"}])
    rt.options = {"offline_answers": True}
    rt.brain = None
    out = await local_answers.async_answer(hass, rt, "What's on the shopping list?", None)
    assert out == local_answers.LEAD + "The Shopping list has milk."
    rt.speech.guest_mode = True
    assert await local_answers.async_answer(hass, rt, "What's on the shopping list?", None) is None


async def test_appliance_finish_time_is_said_as_a_person_would(hass: HomeAssistant, freezer) -> None:
    """Live 7 Dec: "The kettle isn't running. It last finished Mon 17:13." was read out as written."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-07 18:00:00+00:00")
    now = dt_util.now()
    runs = [(now - timedelta(minutes=47), "Kettle", "at 17:13 today"),
            (now - timedelta(days=1, hours=2), "Toaster", "at 16:00 yesterday"),
            (now - timedelta(days=3), "Dishwasher", "on Friday at 18:00")]
    rt = _families(hass, await _house(hass), bins=None, items=[], appliances=[
        {"entity_id": f"sensor.{name.lower()}_power", "name": name, "running": False,
         "last_finished": "Mon 00:00", "last_finished_at": when.isoformat()} for when, name, _said in runs])
    for _when, name, said in runs:
        assert await async_answer(hass, rt, f"Has the {name.lower()} finished?", None) == (
            f"The {name.lower()} isn't running. It last finished {said}.")


async def test_when_did_an_appliance_finish_is_answered_from_the_record(hass: HomeAssistant, freezer) -> None:
    """Live 7 Dec: "When did the kettle finish?" went to the AI, which said "ten past six"; it finished at 18:40."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-07 18:50:00+00:00")
    ended = dt_util.now() - timedelta(minutes=10)
    rt = _families(hass, await _house(hass), bins=None, items=[], appliances=[
        {"entity_id": "sensor.kettle_status", "name": "Kettle", "running": False,
         "last_finished": "Mon 18:40", "last_finished_at": ended.isoformat()}])
    for question in ("When did the kettle finish?", "when did the kettle last finish", "When has the kettle finished?",
                     "When did the kettle stop?"):
        assert await async_answer(hass, rt, question, None) == (
            "The kettle last finished at 18:40 today."), question
    assert await async_answer(hass, rt, "When did the film finish?", None) is None  # not a watched appliance


def test_an_empty_visitor_log_is_not_said_as_nobody():
    """Live 14 Dec: "Has anyone been to the front door today?" got "Nobody" from an empty visitor log."""
    from custom_components.sentient.local_answers import _visitors

    rt = SimpleNamespace(visitors=SimpleNamespace(today=lambda: [], summary=lambda limit: []))
    assert _visitors(rt, empty_ok=False) is None
    assert _visitors(rt) == "nobody has been logged at the door today."


def test_a_question_about_the_visitor_log_is_answered_from_an_empty_log():
    """Self-test 15 Dec: "According to the visitor log only … has any visitor been recorded at the front door since
    local midnight today?" went to the AI after 1.61.0 and came back "I couldn't verify the camera's history"."""
    from custom_components.sentient.local_answers import VISITOR_LOG, VISITORS

    asked = ("According to the visitor log only (not camera motion or person detections), has any visitor been "
             "recorded at the front door since local midnight today?")
    assert VISITORS.search(asked) and VISITOR_LOG.search(asked)
    assert VISITORS.search("Has anyone come round today?")
    assert not VISITOR_LOG.search("Has anyone come round today?")


async def test_current_question_compound_from_assist(hass, freezer):
    """All parts use fresh evidence and one local response, not AI or HA commands."""
    from homeassistant.util import dt as dt_util

    rt = await _house(hass)
    obj, _ = agent(hass, rt.options)
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai, \
            patch.object(type(hass.services), "async_call", AsyncMock()) as service:
        result = await obj.async_process(request("Is the kitchen light on and is the back door open?"))
        assert result.response.speech["plain"]["speech"] == (
            "Yes, the Kitchen light is on. No, the Back door is closed.")
        assert not result.continue_conversation
        hass.states.async_set("light.kitchen_light", "off", {"friendly_name": "Kitchen light"})
        hass.states.async_set("sensor.bedroom_temp", "20.5", {"device_class": "temperature", "unit_of_measurement": "°C"})
        result = await obj.async_process(request("Is the kitchen light on and how warm is it in the bedroom?"))
        assert result.response.speech["plain"]["speech"] == (
            "No, the Kitchen light is off. It's 20.5°C in the Bedroom.")
        result = await obj.async_process(request("What time is it, and what day is it, and is the kitchen lamp off?"))
        day = dt_util.now()
        assert f"Today is {day:%A} {day.day} {day:%B %Y}." in result.response.speech["plain"]["speech"]
        assert result.response.speech["plain"]["speech"].endswith("Yes, the Kitchen lamp is off.")
        ai.assert_not_awaited()
        service.assert_not_called()


@pytest.mark.parametrize("question", (
    "Is the kitchen light on and turn the kitchen lamp off",
    "Turn the kitchen light off and is the back door open?",
    "Is the kitchen light on and not is the kitchen lamp off?",
    'Is the kitchen light on and is the "kitchen lamp" off?',
    "Is the kitchen light on and is the kitchen lamp off and is the back door open and what time is it?",
    "Is the kitchen light on and is the secret light off?",
    "Is the kitchen light on and is the unknown light off?",
))
async def test_compound_never_gives_partial_or_invented_answers(hass, question):
    rt = await _house(hass)
    obj, _ = agent(hass, rt.options)
    # No local command should execute as a side effect of ranking the questions.
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai, \
            patch.object(type(hass.services), "async_call", AsyncMock()) as service:
        result = await obj.async_process(request(question))
        assert result.response.speech["plain"]["speech"] == "model reply"
        ai.assert_awaited_once()
        assert ai.call_args.args[0].text == question
        service.assert_not_called()


async def test_compound_requires_usable_unique_authorised_evidence(hass, freezer):
    from datetime import timedelta

    rt = await _house(hass)
    obj, _ = agent(hass, rt.options)
    question = "Is the kitchen light on and is the kitchen lamp off?"
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        # A second matching registered alias (even unavailable) makes it ambiguous.
        entry = er.async_get(hass).async_get_or_create("light", "test", "collision", suggested_object_id="collision")
        er.async_get(hass).async_update_entity(entry.entity_id, aliases={"Kitchen lamp"})
        assert (await obj.async_process(request(question))).response.speech["plain"]["speech"] == "model reply"
        er.async_get(hass).async_remove(entry.entity_id)
        freezer.tick(timedelta(minutes=31))
        hass.states.async_set("light.kitchen_light", "off", {"friendly_name": "Kitchen light"})
        assert (await obj.async_process(request(question))).response.speech["plain"]["speech"] == (
            "No, the Kitchen light is off. Yes, the Kitchen lamp is off.")
        hass.states.async_set("light.kitchen_lamp", "unavailable", {"friendly_name": "Kitchen lamp"})
        assert (await obj.async_process(request(question))).response.speech["plain"]["speech"] == "model reply"
        hass.states.async_set("light.kitchen_lamp", "off", {"friendly_name": "Kitchen lamp"})
        with patch("custom_components.sentient.llm_api._entity_read_permission",
                   AsyncMock(return_value=lambda entity: entity != "light.kitchen_lamp")):
            assert (await obj.async_process(request(question))).response.speech["plain"]["speech"] == "model reply"
        result = await obj.async_process(request(question))
        assert result.response.speech["plain"]["speech"] == "No, the Kitchen light is off. Yes, the Kitchen lamp is off."
        assert ai.await_count == 3


async def test_conjunction_in_registered_entity_name_is_not_split(hass):
    rt = await _house(hass)
    hass.states.async_set("light.salt_pepper", "on", {"friendly_name": "Salt and pepper"})
    async_expose_entity(hass, "conversation", "light.salt_pepper", True)
    obj, _ = agent(hass, rt.options)
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        result = await obj.async_process(request("Is salt and pepper on?"))
        assert result.response.speech["plain"]["speech"] == "Yes, the Salt and pepper is on."
        ai.assert_not_awaited()


async def test_adjacent_room_temperature_followup_reads_a_new_room(hass, freezer):
    from datetime import timedelta

    rt = await _house(hass)
    kitchen = ar.async_get(hass).async_get_or_create("Kitchen")
    entry = er.async_get(hass).async_get_or_create("sensor", "test", "kitchen_temp", suggested_object_id="kitchen_temp")
    er.async_get(hass).async_update_entity(entry.entity_id, area_id=kitchen.id)
    hass.states.async_set(entry.entity_id, "21", {"device_class": "temperature", "unit_of_measurement": "°C"})
    async_expose_entity(hass, "conversation", entry.entity_id, True)
    obj, runtime = agent(hass, {**rt.options, "carry_on_minutes": 3})
    runtime.speech = rt.speech
    question = "How warm is it in the bedroom?"
    follow = "And in the kitchen?"
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai:
        assert (await obj.async_process(request(question))).response.speech["plain"]["speech"] == "It's 18.5°C in the Bedroom."
        hass.states.async_set(entry.entity_id, "22", {"device_class": "temperature", "unit_of_measurement": "°C"})
        assert (await obj.async_process(request(follow))).response.speech["plain"]["speech"] == "It's 22°C in the Kitchen."
        assert (await obj.async_process(request("What about in the bedroom?"))).response.speech["plain"]["speech"] == "It's 18.5°C in the Bedroom."
        ai.assert_not_awaited()
        # No carry between rooms/satellites/users or across an intervening turn.
        assert (await obj.async_process(request(follow, device="hallway"))).response.speech["plain"]["speech"] == "model reply"
        await obj.async_process(request("Is the kitchen lamp on?"))
        assert (await obj.async_process(request(follow))).response.speech["plain"]["speech"] == "model reply"
        await obj.async_process(request(question))
        freezer.tick(timedelta(minutes=4))
        assert (await obj.async_process(request(follow))).response.speech["plain"]["speech"] == "model reply"
        await obj.async_process(request(question))
        async_expose_entity(hass, "conversation", entry.entity_id, False)
        assert (await obj.async_process(request(follow))).response.speech["plain"]["speech"] == "model reply"
        assert ai.await_count == 4


async def test_compound_and_followup_use_real_assist_intent_stage(hass, assist):
    """The same HA Assist entry stage used by satellites, with a mocked Ollama model."""
    from tests.test_guarded_command_reply import LAMP, SWITCH

    turn, rounds, calls, _, _, rt = assist
    rt.options.update({"instant_answers": True, "carry_on_minutes": 3})
    for name, value in (("Bedroom", "18.5"), ("Kitchen", "22")):
        area = ar.async_get(hass).async_get_or_create(name)
        entry = er.async_get(hass).async_get_or_create(
            "sensor", "test", f"temp_{name}", suggested_object_id=f"temp_{name.lower()}")
        er.async_get(hass).async_update_entity(entry.entity_id, area_id=area.id)
        hass.states.async_set(entry.entity_id, value, {"device_class": "temperature", "unit_of_measurement": "°C"})
        async_expose_entity(hass, "conversation", entry.entity_id, True)
    hass.states.async_set(LAMP, "on", {"friendly_name": "Desk Lamp"})
    hass.states.async_set(SWITCH, "off", {"friendly_name": "Test Switch"})
    speech, listen, cid = await turn("Is the Desk Lamp on and is the Test Switch off?")
    assert speech == "Yes, the Desk Lamp is on. Yes, the Test Switch is off." and not listen
    rounds.assert_not_awaited()
    assert not calls
    speech, _, cid = await turn("How warm is it in the bedroom?", cid=cid)
    assert speech == "It's 18.5°C in the Bedroom."
    speech, _, _ = await turn("And in the kitchen?", cid=cid)
    assert speech == "It's 22°C in the Kitchen."
    rounds.assert_not_awaited()
    assert not calls
    rt.options["instant_answers"] = False
    speech, _, _ = await turn("Is the Desk Lamp on and is the Test Switch off?", "Model answered both questions.")
    assert speech == "Model answered both questions."
    rounds.assert_awaited_once()
    assert not calls


async def test_compound_read_aborts_if_privacy_changes_during_permission_lookup(hass):
    rt = await _house(hass)
    obj, runtime = agent(hass, rt.options)
    runtime.speech = rt.speech

    async def permission(*_):
        runtime.speech._privacy_generation = 1
        return lambda _: True

    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai, \
            patch("custom_components.sentient.llm_api._entity_read_permission", permission):
        result = await obj.async_process(request("Is the kitchen light on and is the kitchen lamp off?"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        ai.assert_awaited_once()


async def test_room_followup_cannot_cross_voice_match(hass):
    rt = await _house(hass)
    kitchen = ar.async_get(hass).async_get_or_create("Kitchen")
    entry = er.async_get(hass).async_get_or_create("sensor", "test", "kitchen_temp", suggested_object_id="kitchen_temp")
    er.async_get(hass).async_update_entity(entry.entity_id, area_id=kitchen.id)
    hass.states.async_set(entry.entity_id, "22", {"device_class": "temperature", "unit_of_measurement": "°C"})
    async_expose_entity(hass, "conversation", entry.entity_id, True)
    obj, _ = agent(hass, {**rt.options, "carry_on_minutes": 3, "voice_id": True})
    with patch.object(obj, "_async_process_legacy", AsyncMock(return_value=response("model reply"))) as ai, \
            patch("custom_components.sentient.voice_id.lookup",
                  side_effect=[SimpleNamespace(speaker_id="first"), SimpleNamespace(speaker_id="second")]):
        result = await obj.async_process(request("How warm is it in the bedroom?", cid="first"))
        assert result.response.speech["plain"]["speech"] == "It's 18.5°C in the Bedroom."
        result = await obj.async_process(request("And in the kitchen?", cid="second"))
        assert result.response.speech["plain"]["speech"] == "model reply"
        ai.assert_awaited_once()


@pytest.mark.parametrize('scenario', [
    'two', 'missing', 'empty', 'hidden', 'denied', 'revoked', 'malformed', 'all_missing', 'first_empty', 'natural',
    'hidden_only', 'denied_only', 'guest_roundtrip', 'service_error',
])
async def test_bin_question_at_assist_uses_only_complete_authorised_calendar_evidence(hass, assist, freezer, scenario):
    from homeassistant.core import Context, SupportsResponse
    from homeassistant.auth.models import User
    from unittest.mock import Mock
    from custom_components.sentient.calendar_window import INCOMPLETE_CALENDARS

    turn, rounds, actions, _, expose, rt = assist
    rt.options['instant_answers'] = True
    freezer.move_to('2026-12-30T12:00:00+00:00')
    first, second = 'calendar.recycling', 'calendar.refuse'
    for cal in (first, second):
        expose(cal, cal.split('.')[1])
    rt.options['bins_calendar'] = [first, second]
    requests = []
    calls = []
    context = Context()
    user = None
    if scenario in ('hidden', 'hidden_only'):
        async_expose_entity(hass, 'conversation', second, False)
    if scenario in ('denied', 'denied_only'):
        user = Mock(spec=User, is_active=True)
        user.permissions.check_entity.side_effect = lambda eid, policy: eid != second
        context = Context(user_id='restricted')

    async def get_events(call):
        ids = call.data['entity_id']
        ids = [ids] if isinstance(ids, str) else list(ids)
        requests.extend(ids)
        calls.append(ids)
        payload = {
            first: {'events': [] if scenario in ('empty', 'first_empty', 'hidden_only', 'denied_only') else [
                {'summary': 'Recycling', 'start': '2026-12-31', 'end': '2027-01-01'}]},
            second: {'events': [] if scenario == 'empty' else [
                {'summary': 'Refuse', 'start': '2026-12-31', 'end': '2027-01-01'}]},
        }
        if scenario == 'service_error':
            from homeassistant.exceptions import HomeAssistantError

            raise HomeAssistantError('private provider error')
        if scenario == 'guest_roundtrip':
            from custom_components.sentient.switch import set_guest_mode

            entry = next(e for e in hass.config_entries.async_entries('sentient') if e.runtime_data is rt)
            set_guest_mode(hass, entry, True)
            set_guest_mode(hass, entry, False)
        if scenario == 'all_missing':
            payload.clear()
        elif scenario == 'missing':
            payload.pop(second)
        elif scenario == 'malformed':
            payload[second] = {'events': [{'summary': 'Refuse', 'start': 'not a date'}]}
        elif scenario == 'revoked':
            async_expose_entity(hass, 'conversation', second, False)
        return {cal: payload[cal] for cal in ids if cal in payload}

    hass.services.async_register('calendar', 'get_events', get_events, supports_response=SupportsResponse.ONLY)
    with patch.object(hass.auth, 'async_get_user', AsyncMock(return_value=user)) if user else patch.object(
        hass.auth, 'async_get_user', wraps=hass.auth.async_get_user
    ):
        asked = 'Which bins are being emptied tomorrow?' if scenario == 'natural' else 'Which bins are collected tomorrow?'
        spoken, _, _ = await turn(asked, 'model reply', context=context)
    rounds.assert_not_awaited()
    assert not actions
    assert len(calls) == 1
    if scenario in ('two', 'natural'):
        assert 'Recycling' in spoken and 'Refuse' in spoken
    elif scenario == 'first_empty':
        assert spoken == "Tomorrow's collection is Refuse."
    elif scenario == 'empty':
        assert spoken == "There's no bin collection on the calendar for tomorrow."
    else:
        assert INCOMPLETE_CALENDARS in spoken
        assert 'Refuse' not in spoken
    if scenario in ('hidden', 'denied', 'hidden_only', 'denied_only'):
        assert second not in requests
    if scenario in ('all_missing', 'service_error', 'hidden_only', 'denied_only', 'revoked', 'guest_roundtrip'):
        assert spoken == INCOMPLETE_CALENDARS


async def test_anything_open_and_the_alarm_need_no_ai(hass: HomeAssistant) -> None:
    """31 Dec, live: both went to the AI. "Is anything open?" was read as a device called "anything"."""
    rt = await _house(hass)
    hass.states.async_set("alarm_control_panel.house", "disarmed", {"friendly_name": "Alarm"})
    async_expose_entity(hass, "conversation", "alarm_control_panel.house", True)
    ask = lambda t: async_answer(hass, rt, t, None)  # noqa: E731
    assert await ask("Is anything open?") == "The monitored openings report closed. The alarm is off."
    assert await ask("Is the alarm on?") == "No, the alarm is off."
    assert await ask("Is the house alarm off?") == "Yes, the alarm is off."
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door", "device_class": "door"})
    assert await ask("Are any doors or windows open?") == "Back door is open. The alarm is off."
    assert await ask("Is anything left open?") == "Back door is open. The alarm is off."
    hass.states.async_set("alarm_control_panel.house", "armed_away", {"friendly_name": "Alarm"})
    assert await ask("Is the alarm armed?") == "Yes, the alarm is set (away)."
    assert await ask("Is the alarm off?") == "No, the alarm is set (away)."
    hass.states.async_set("alarm_control_panel.house", "triggered", {"friendly_name": "Alarm"})
    assert await ask("Is the alarm on?") == "The alarm is triggered."
    hass.states.async_set("alarm_control_panel.house", "unavailable", {"friendly_name": "Alarm"})
    assert await ask("Is the alarm on?") == "I can't tell: the alarm isn't reporting right now."
    assert await ask("Is my alarm on?") is None  # that may be the wake-up alarm
    rt.speech.guest_mode = True
    assert await ask("Is anything open?") is None and await ask("Is the alarm on?") is None


async def test_two_alarm_panels_are_left_to_the_ai(hass: HomeAssistant) -> None:
    rt = await _house(hass)
    for name in ("house", "garage"):
        hass.states.async_set(f"alarm_control_panel.{name}", "disarmed", {"friendly_name": f"{name} alarm"})
        async_expose_entity(hass, "conversation", f"alarm_control_panel.{name}", True)
    assert await async_answer(hass, rt, "Is the alarm on?", None) is None


async def test_visitor_shortcut_never_answers_another_day_or_unrelated_question(hass):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.local_answers import async_answer as offline
    rt = await _house(hass)
    row = {"time":dt_util.utcnow().isoformat(), "description":"a courier delivered a parcel"}
    rt.visitors = SimpleNamespace(today=lambda:[row], summary=lambda limit=8:["today: a courier delivered a parcel"])
    for question in ("Did anyone come round yesterday?", "Has anyone been round this week?",
                     "Did anyone come round at 9am today?", "Who are my visitors tomorrow?",
                     "How many visitors did I have last month?", "What does the visitor log say about yesterday?",
                     "Has my neighbour's parcel arrived?", "Why did anyone come round today?"):
        assert await async_answer(hass, rt, question, None) is None, question
        assert await offline(hass, rt, question, None) is None, question
    for question in ("Did anyone come round today?", "Has anyone been to the front door today?",
                     "Who came to the door?", "Any visitors today?"):
        assert "a courier delivered a parcel" in (await async_answer(hass, rt, question, None) or ""), question
        assert "a courier delivered a parcel" in (await offline(hass, rt, question, None) or ""), question


async def test_current_house_security_does_not_answer_historical_or_compound_questions(hass):
    from custom_components.sentient.local_answers import async_answer as offline
    rt = await _house(hass)
    with patch("custom_components.sentient.security.check_for_voice", AsyncMock(return_value={"summary":"All secure now."})) as check:
        for question in ("Was the house secure last night?", "Was the back door open yesterday?",
                         "Is the house secure and what is on TV?", "Was everything locked up yesterday?"):
            assert await async_answer(hass, rt, question, None) is None, question
            assert await offline(hass, rt, question, None) is None, question
        check.assert_not_awaited()
        assert await async_answer(hass, rt, "Is the house secure?", None) == "All secure now."
        assert "All secure now." in await offline(hass, rt, "Is the house secure?", None)


async def test_a_parcel_question_needs_recorded_parcel_evidence(hass):
    from homeassistant.util import dt as dt_util
    from custom_components.sentient.local_answers import async_answer as offline
    rt = await _house(hass)
    when = dt_util.utcnow().isoformat()
    rows = [{"time":when, "description":"a visitor with no parcel", "kind":"visitor"},
            {"time":when, "description":"a delivery driver carrying a parcel", "kind":"delivery", "parcel":True}]
    rt.visitors = SimpleNamespace(today=lambda:rows)
    assert await async_answer(hass, rt, "Has a parcel arrived?", None) is None
    assert await offline(hass, rt, "Has a parcel arrived?", None) is None
    rows.append({"time":when, "description":"a driver left a box", "kind":"delivery", "parcel_left":True})
    for reply in (await async_answer(hass, rt, "Has a parcel arrived?", None),
                  await offline(hass, rt, "Has a parcel arrived?", None)):
        assert "a driver left a box" in reply and "left a parcel" in reply
        assert "a visitor with no parcel" not in reply and "carrying" not in reply


async def test_guest_mode_changed_during_permissions_withholds_visitor_answer(hass):
    from homeassistant.util import dt as dt_util
    rt = await _house(hass)
    rt.visitors = SimpleNamespace(today=lambda:[{"time":dt_util.utcnow().isoformat(),"description":"Synthetic visitor record"}])
    async def permission(*args):
        rt.speech.guest_mode = True
        return lambda _entity: True
    with patch("custom_components.sentient.llm_api._entity_read_permission", side_effect=permission):
        assert await async_answer(hass, rt, "Did anyone come round today?", None) is None


async def test_mid_read_privacy_changes_do_not_return_private_calendar_or_reminders(hass):
    from custom_components.sentient.local_answers import _coming_up
    rt = await _house(hass)

    async def calendar(*args):
        rt.speech.guest_mode = True
        return "Synthetic calendar event"

    with patch("custom_components.sentient.instant._calendar", side_effect=calendar):
        assert await async_answer(hass, rt, "What is on my calendar today?", None) is None
    rt.speech.guest_mode = False

    async def permission(*args):
        # A Guest mode round trip changes the generation even if the final
        # switch state is off (the existing speech privacy stamp).
        rt.speech._guest_generation = 1
        return lambda _entity: True

    with patch("custom_components.sentient.llm_api._entity_read_permission", side_effect=permission), \
         patch("custom_components.sentient.local_answers._coming_up", wraps=_coming_up) as coming:
        assert await async_answer(hass, rt, "What alarms have I got?", None) is None
        coming.assert_not_called()
