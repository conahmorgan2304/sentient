"""Done means done: the voice doesn't say a device changed until the device says so.

Live 18 Dec 14:40: "Turn the heating up" set 21 degrees on the thermostat. It stayed at 19, but the voice said "Done,
I've set the heating to twenty-one degrees." Two minutes later follow-through said it couldn't confirm it, and the
phones got that news twice (House health and Announcement).
"""

from datetime import timedelta
from unittest.mock import AsyncMock, patch

from homeassistant.components import conversation
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import entity_registry, intent
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.sentient import verify
from custom_components.sentient.conversation import BackedUpAgent
from custom_components.sentient.notifier import wanted
from tests.test_followthrough import _setup as _followthrough_setup
from tests.test_phase3 import _setup

DONE = "Done, I've set the heating to twenty-one degrees."


def _outcome(name="Heating", want=("temperature", 21.0), status=False, offline=False):
    return {"entity_id": "climate.heating", "want": want, "status": status, "offline": offline, "name": name}


def test_a_claim_the_device_hasnt_backed_up_is_replaced():
    assert verify.honest_reply(DONE, [_outcome()]) == "I asked the heating for 21 degrees, but it hasn't changed yet."
    assert verify.honest_reply("The heating's now at 21 degrees. Anything else?", [_outcome()]) == (
        "I asked the heating for 21 degrees, but it hasn't changed yet. Anything else?")
    assert verify.honest_reply("The heating is set to 21.", [_outcome()]) == (
        "I asked the heating for 21 degrees, but it hasn't changed yet.")


def test_a_device_that_did_it_leaves_the_reply_alone():
    assert verify.honest_reply(DONE, [_outcome(status=True)]) is None
    assert verify.honest_reply(DONE, [_outcome(status=None)]) is None  # can't tell: not a failure


def test_only_the_device_that_failed_loses_its_claim():
    lamp = {"entity_id": "light.lamp", "want": ("on", None), "status": True, "offline": False, "name": "Lamp"}
    heater = {"entity_id": "switch.heater", "want": ("on", None), "status": False, "offline": False,
              "name": "Living room heater"}
    text = "I've turned on the lamp. I've switched on the living room heater."
    assert verify.honest_reply(text, [lamp, heater]) == (
        "I asked the living room heater to turn on, but it hasn't confirmed it yet. I've turned on the lamp.")


def test_offline_and_other_wording():
    assert verify.honest_line(_outcome(offline=True)) == "The heating looks offline, so that didn't happen."
    assert verify.honest_line(_outcome(name="Front door", want=("state", "locked"))) == (
        "I asked the front door to lock, but it hasn't confirmed it yet.")
    assert verify.honest_line(_outcome(name="The Garage door", want=("state", "open"))) == (
        "I asked the garage door to open, but it hasn't confirmed it yet.")
    assert verify.honest_line(_outcome(name="Sam's lamp", want=("off", None))) == (
        "I asked the Sam's lamp to turn off, but it hasn't confirmed it yet.")


async def test_settle_waits_for_the_device_and_no_longer(hass: HomeAssistant):
    hass.states.async_set("climate.heating", "heat", {"temperature": 19, "friendly_name": "Heating"})
    calls = [verify.Call("climate.heating", ("temperature", 21.0), 0.0)]
    with patch("custom_components.sentient.verify.time.monotonic", return_value=100.0):
        out = await verify.async_settle(hass, calls)  # long past the window: judged as it is
    assert out[0]["status"] is False
    calls = [verify.Call("climate.heating", ("temperature", 21.0), __import__("time").monotonic())]
    hass.loop.call_later(0.05, lambda: hass.states.async_set(
        "climate.heating", "heat", {"temperature": 21, "friendly_name": "Heating"}))
    out = await verify.async_settle(hass, calls, window=2)
    assert out[0]["status"] is True


async def test_a_garage_door_on_its_way_is_not_a_failure(hass: HomeAssistant):
    hass.states.async_set("cover.garage", "opening", {"friendly_name": "Garage door"})
    out = await verify.async_settle(hass, [verify.Call("cover.garage", ("state", "open"), 0.0)])
    assert out[0]["status"] is True


async def _voice(hass: HomeAssistant, applies: bool, mode: str = "heat", linked: bool = False):
    """The real Sentient agent with a synthetic AI that sets the heating and says it's done.

    Like Home Assistant's HassClimateSetTemperature, it doesn't say which request the call is for (*linked* does). Live 22
    Dec 14:27 that hid the call from the check, and "Done, I've set the heating back down to 18 degrees" was said with the
    thermostat still at 21."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    hass.states.async_set("climate.heating", mode, {"temperature": 19, "friendly_name": "Heating"})

    async def set_temperature(call):
        if applies:
            hass.states.async_set("climate.heating", mode, {"temperature": call.data["temperature"],
                                                            "friendly_name": "Heating"}, context=call.context)

    hass.services.async_register("climate", "set_temperature", set_temperature)
    provider = MockConfigEntry(domain="openai_conversation", options={"llm_hass_api": ["assist"]})
    provider.add_to_hass(hass)
    registry = entity_registry.async_get(hass)
    provider_id = registry.async_get_or_create("conversation", provider.domain, "test", config_entry=provider).entity_id
    entry = await _setup(hass, voice_agent=provider_id, conversation_sessions=True)
    agent_id = registry.async_get_entity_id("conversation", entry.domain, f"{entry.entry_id}_voice")

    async def model(self, agent, user_input):
        await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                       blocking=True, context=user_input.context if linked else None)
        reply = intent.IntentResponse(language="en")
        reply.async_set_speech(DONE)
        return conversation.ConversationResult(response=reply)

    with patch.object(BackedUpAgent, "_converse", autospec=True, side_effect=model), \
            patch("custom_components.sentient.verify.WINDOW", 0.2), \
            patch("custom_components.sentient.language.async_in_house_language", new_callable=AsyncMock):
        result = await conversation.async_converse(hass, "Turn the heating up", None, Context(), language="en",
                                                   agent_id=agent_id, device_id="kitchen")
    return entry, result.response.speech["plain"]["speech"]


async def test_the_voice_doesnt_say_done_when_the_thermostat_ignored_it(hass: HomeAssistant):
    entry, said = await _voice(hass, applies=False)
    assert said == "I asked the heating for 21 degrees, but it hasn't changed yet."
    caught = [r for r in entry.runtime_data.reliability.records if r.get("caught")]
    assert caught and caught[0]["said"] == DONE and caught[0]["problems"][0]["kind"] == "put_right"


async def test_a_temperature_linked_to_the_request_is_checked_too(hass: HomeAssistant):
    """Sentient's own tools pass the request's context on; Home Assistant's doesn't (see _voice)."""
    _, said = await _voice(hass, applies=False, linked=True)
    assert said == "I asked the heating for 21 degrees, but it hasn't changed yet."


async def test_somebody_elses_heating_change_is_not_this_requests(hass: HomeAssistant):
    """An unrelated call while the voice is working isn't tied to the request."""
    from unittest.mock import Mock

    from homeassistant.core import Event

    from custom_components.sentient.conversation import speech_attempt

    data = {"domain": "climate", "service": "set_temperature"}
    attempt = {}
    agent = Mock(hass=hass)
    tied = lambda ctx: BackedUpAgent._unlinked_temperature(agent, Event("call_service", data, context=ctx), attempt)  # noqa: E731
    assert not tied(Context())  # made outside this turn
    token = speech_attempt.set(attempt)
    try:
        assert tied(Context())
        assert not tied(Context(parent_id="automation")) and not tied(Context(user_id="someone"))
    finally:
        speech_attempt.reset(token)


async def test_the_voice_keeps_done_when_the_thermostat_did_it(hass: HomeAssistant):
    _, said = await _voice(hass, applies=True)
    assert said == DONE


async def test_a_setpoint_on_a_switched_off_thermostat_is_not_called_turned_up(hass: HomeAssistant):
    """21 Dec 12:18: "Yes, please" set the living room heater to 20 while it was off, and the voice said "I've turned the
    heating up to 20 for you." Follow-through only said the truth 28 seconds later. Now the reply says it at once."""
    entry, said = await _voice(hass, applies=True, mode="off")
    assert said == "The heating is set to 21 degrees, but it's switched off, so it won't heat until it's turned on."
    caught = [r for r in entry.runtime_data.reliability.records if r.get("caught")]
    assert caught and caught[0]["problems"][0]["kind"] == "put_right"


def test_set_but_off_is_idle_not_failed():
    out = [{**_outcome(status=True), "idle": True}]
    assert verify.failures(out) == [] and verify.idle(out) == out
    assert verify.honest_reply("I've turned the heating up to 21 for you.", out) == (
        "The heating is set to 21 degrees, but it's switched off, so it won't heat until it's turned on.")
    other = [{**_outcome(name="Landing", status=True), "idle": False}]
    assert verify.honest_reply("Done, I've set the landing to 21.", other) is None


async def test_follow_through_says_only_whats_new_after_the_voice_was_honest(hass: HomeAssistant, freezer):
    entry = await _followthrough_setup(hass)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 19, "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=Context())
    rt.followthrough.told("climate.heating")  # the voice already said it hadn't changed yet
    for seconds in (21, 91):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert not said  # nothing said twice
    health = [i for i in rt.timeline.items if i.get("kind") == "health"]
    assert len(health) == 1 and not health[0].get("spoken_too")  # one notice, on the phones only


async def test_follow_through_says_when_the_device_catches_up(hass: HomeAssistant, freezer):
    entry = await _followthrough_setup(hass)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 19, "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=Context())
    rt.followthrough.told("climate.heating")
    hass.states.async_set("climate.heating", "heat", {"temperature": 21, "friendly_name": "Heating"})
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == ["The heating has caught up and done it now."]
    freezer.tick(timedelta(seconds=120))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(said) == 1


def test_one_phone_notice_for_one_problem():
    item = {"kind": "health", "text": "Unconfirmed voice request: Heating set to 21 degrees", "spoken_too": True}
    assert wanted(item, {"health", "urgent"}) is None  # the urgent announcement reaches the phones already
    assert wanted(item, {"health"}) == "House health"  # unless urgent announcements don't go to phones
    assert wanted({**item, "spoken_too": None}, {"health", "urgent"}) == "House health"


def test_the_honest_line_is_in_the_house_language():
    from custom_components.sentient import phrases

    assert phrases.load("pl") is not None
    assert verify.honest_line(_outcome(), "pl") == "Poprosiłem urządzenie heating o 21 stopni, ale jeszcze się nie zmieniło."
    for template in verify.TEMPLATES:
        assert phrases.label(template, "pl") != template, template


async def test_area_targets_work_without_the_retired_service_helper(hass, monkeypatch):
    from homeassistant.helpers import area_registry, service

    area = area_registry.async_get(hass).async_create("Workshop")
    registry = entity_registry.async_get(hass)
    lamp = registry.async_get_or_create("light", "test", "lamp")
    registry.async_update_entity(lamp.entity_id, area_id=area.id)
    hass.states.async_set(lamp.entity_id, "off")
    monkeypatch.setattr(service, "async_extract_referenced_entity_ids", None, raising=False)
    assert verify.targets(hass, "light", "turn_on", {"area_id": area.id}) == [lamp.entity_id]


async def _asked_for_21(hass: HomeAssistant):
    """The heating told to go to 21 by voice, with follow-through watching it."""
    entry = await _followthrough_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat", {"temperature": 19, "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await _send_21(hass)
    return entry.runtime_data.followthrough, said


async def _send_21(hass: HomeAssistant, temperature: float = 21) -> None:
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": temperature},
                                   blocking=True, context=Context())


def _heating(hass: HomeAssistant, temperature: float) -> None:
    hass.states.async_set("climate.heating", "heat", {"temperature": temperature, "friendly_name": "Heating"})


async def test_a_thermostat_that_reports_late_is_said_once(hass: HomeAssistant, freezer):
    """29 Dec: the heating took 6 seconds to report 21. The voice said "it hasn't changed yet", then a second
    announcement said it had caught up. Now one line is enough, and nothing more is said when it works."""
    follow, said = await _asked_for_21(hass)
    out = [_outcome()]
    verify.hand_over(follow, out)
    assert verify.honest_reply(DONE, out) == "I've asked the heating for 21 degrees. I'll tell you if it doesn't change."
    freezer.tick(timedelta(seconds=6))
    _heating(hass, 21)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=120))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not said


async def test_a_thermostat_that_never_changes_is_still_reported(hass: HomeAssistant, freezer):
    follow, said = await _asked_for_21(hass)
    verify.hand_over(follow, [_outcome()])
    for seconds in (21, 91):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert len(said) == 1 and "couldn't confirm the heating was set to 21 degrees" in said[0].data["message"]


async def test_no_promise_when_nothing_is_watching(hass: HomeAssistant):
    entry = await _followthrough_setup(hass)
    for follow in (None, entry.runtime_data.followthrough):
        out = [_outcome()]
        verify.hand_over(follow, out)
        assert verify.honest_line(out[0]) == "I asked the heating for 21 degrees, but it hasn't changed yet."


async def test_an_offline_thermostat_is_not_promised_anything(hass: HomeAssistant):
    follow, _said = await _asked_for_21(hass)
    out = [_outcome(offline=True)]
    verify.hand_over(follow, out)
    assert verify.honest_line(out[0]) == "The heating looks offline, so that didn't happen."


async def test_a_thermostat_known_to_report_late_isnt_waited_for(hass: HomeAssistant, freezer):
    follow, _said = await _asked_for_21(hass)
    assert not follow.slow()
    freezer.tick(timedelta(seconds=6))
    _heating(hass, 21)
    await hass.async_block_till_done()
    assert follow.slow() == {"climate.heating"}
    import time
    from unittest.mock import Mock

    call = verify.Call("climate.heating", ("temperature", 22.0), time.monotonic())
    with patch("custom_components.sentient.verify.asyncio.timeout", Mock(side_effect=AssertionError("waited"))):
        assert (await verify.async_settle(hass, [call], slow=follow.slow()))[0]["status"] is False
    await _send_21(hass, 22)
    freezer.tick(timedelta(seconds=1))
    _heating(hass, 22)  # quick this time: it's waited for again
    await hass.async_block_till_done()
    assert not follow.slow()
