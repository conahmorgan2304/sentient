"""Saying so when a voice request didn't happen; heating time limit."""

from datetime import timedelta

from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.sentient.const import DOMAIN


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data={
        "persona": "Nova", "speakers": ["assist_satellite.kitchen"], "default_speaker": "assist_satellite.kitchen",
        "quiet_start": "00:00:00", "quiet_end": "00:00:00", **extra,
    })
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_says_so_only_when_it_did_not_happen(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("climate.heating", "unavailable", {"friendly_name": "Heating"})
    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"})
    async_mock_service(hass, "climate", "turn_on")
    async_mock_service(hass, "light", "turn_on")
    # someone just spoke to the kitchen speaker
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "turn_on", {"entity_id": "climate.heating"}, blocking=True, context=Context())
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.lamp"}, blocking=True, context=Context())
    hass.states.async_set("light.lamp", "on", {"friendly_name": "Lamp"})  # the lamp did come on
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == [
        "I couldn't confirm the heating was on after the request. It looks offline. If it runs on batteries, they may be flat."
    ]
    assert said[0].data.get("entity_id", said[0].data) is not None


async def test_patient_with_slow_devices_newest_request_wins_and_a_later_change_by_hand_is_fine(
    hass: HomeAssistant, freezer
) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    async_mock_service(hass, "light", "turn_on")
    hass.states.async_set("climate.heating", "heat", {"temperature": 18, "friendly_name": "Heating"})
    hass.states.async_set("light.girls", "off", {"friendly_name": "Girls light"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")

    async def tick(seconds):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    # the offer sets 20, then the voice sets 21: only 21 is checked
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 20}, blocking=True, context=Context())
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21}, blocking=True, context=Context())
    # the light comes on, then one of the children switches it off again
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.girls"}, blocking=True, context=Context())
    hass.states.async_set("light.girls", "on", {"friendly_name": "Girls light"})
    hass.states.async_set("light.girls", "off", {"friendly_name": "Girls light"})
    await tick(21)
    assert not said  # the thermostat hasn't reported back yet: wait longer, don't complain
    hass.states.async_set("climate.heating", "heat", {"temperature": 21, "friendly_name": "Heating"})
    await tick(91)
    assert not said


async def test_quiet_when_nobody_asked_by_voice(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("climate.heating", "unavailable")
    async_mock_service(hass, "climate", "turn_on")
    await hass.services.async_call("climate", "turn_on", {"entity_id": "climate.heating"}, blocking=True)
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not said


async def test_heating_turned_up_by_hand_goes_back_after_the_limit(hass: HomeAssistant, freezer) -> None:
    hass.states.async_set("climate.heating", "auto", {
        "temperature": 15, "current_temperature": 16, "preset_mode": "auto", "preset_modes": ["auto", "manual"],
        "friendly_name": "Heating",
    })
    entry = await _setup(hass, heating_entities=["climate.heating"], heating_limit=2)
    async_mock_service(hass, "climate", "set_temperature")
    presets = async_mock_service(hass, "climate", "set_preset_mode")
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21}, blocking=True)
    hass.states.async_set("climate.heating", "auto", {
        "temperature": 21, "current_temperature": 16, "preset_mode": "manual", "preset_modes": ["auto", "manual"],
    })
    assert "climate.heating" in entry.runtime_data.heating._boosted
    freezer.tick(timedelta(hours=2, minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert presets and presets[0].data["preset_mode"] == "auto"


async def test_heating_limit_is_off_by_default_and_never_on_unchosen_thermostats(hass: HomeAssistant) -> None:
    for eid in ("climate.heating", "climate.office"):
        hass.states.async_set(eid, "heat", {"temperature": 15, "current_temperature": 16, "friendly_name": eid})
    async_mock_service(hass, "climate", "set_temperature")
    entry = await _setup(hass)  # no limit set, no thermostats chosen
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21}, blocking=True)
    assert not entry.runtime_data.heating._boosted
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass.config_entries.async_update_entry(entry, data={**entry.data, "heating_limit": 2, "heating_entities": ["climate.heating"]})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.office", "temperature": 21}, blocking=True)
    assert "climate.office" not in entry.runtime_data.heating._boosted  # never picked in Sentient


async def test_an_announcement_is_not_someone_asking(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("switch.popup", "on", {"friendly_name": "Popup"})
    async_mock_service(hass, "switch", "turn_off")
    # the satellite reading out an announcement goes to "responding" — nobody spoke to it
    hass.states.async_set("assist_satellite.kitchen", "responding")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.popup"}, blocking=True, context=Context())
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not said


async def _voice_sets_heater(hass, freezer, state: str, *, spoken: bool = True):
    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    modes = async_mock_service(hass, "climate", "set_hvac_mode")
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.living_room_heater", state, {
        "friendly_name": "Living room heater", "hvac_modes": ["off", "heat", "fan_only"], "temperature": 24})
    turn = Context()  # the satellite's pipeline run: its state changes and its commands share this context
    if spoken:
        hass.states.async_set("assist_satellite.kitchen", "listening", context=turn)
        hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "set_temperature",
                                   {"entity_id": "climate.living_room_heater", "temperature": 20},
                                   blocking=True, context=turn)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    return entry, modes, temps


async def test_a_temperature_never_switches_an_off_heater_on_by_itself(hass: HomeAssistant, freezer) -> None:
    """Vesper review of #345: Sentient no longer starts a heater on its own after a setpoint change. Only the
    request itself is sent; switching it on is an explicit command (the voice is told to send it, or ask)."""
    for spoken in (True, False):
        hass.states.async_remove("climate.living_room_heater")
        _, modes, temps = await _voice_sets_heater(hass, freezer, "off", spoken=spoken)
        freezer.tick(timedelta(minutes=2))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert not modes and len(temps) == 1
        assert hass.states.get("climate.living_room_heater").state == "off"
        await hass.config_entries.async_unload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
        await hass.config_entries.async_remove(hass.config_entries.async_entries(DOMAIN)[0].entry_id)


async def test_heat_then_off_while_a_slow_start_is_in_flight_ends_off(hass: HomeAssistant, freezer) -> None:
    """Vesper review of #345: while a start is still in flight, someone sends HEAT and then OFF. OFF must stay last,
    and nothing stale (no HEAT) may be sent again afterwards."""
    import asyncio

    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    heater = "climate.living_room_heater"
    attrs = {"friendly_name": "Living room heater", "hvac_modes": ["off", "heat"], "temperature": 18}
    hass.states.async_set(heater, "off", attrs)
    received: list[str] = []
    release = asyncio.Event()

    async def set_mode(call):
        mode = call.data["hvac_mode"]
        received.append(mode)
        if len(received) == 1:
            await release.wait()  # the original start: the radio is slow and the heater acts on it later
        hass.states.async_set(heater, mode, attrs)

    hass.services.async_register("climate", "set_hvac_mode", set_mode)
    turn = Context()
    hass.states.async_set("assist_satellite.kitchen", "listening", context=turn)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": heater, "temperature": 20},
                                   blocking=True, context=turn)
    start = hass.async_create_task(hass.services.async_call(
        "climate", "set_hvac_mode", {"entity_id": heater, "hvac_mode": "heat"}, blocking=True, context=turn))
    for _ in range(20):
        await asyncio.sleep(0)
        if received:
            break
    assert received == ["heat"]  # the original start is in flight
    for mode in ("heat", "off"):  # then HEAT, then OFF
        await hass.services.async_call("climate", "set_hvac_mode", {"entity_id": heater, "hvac_mode": mode},
                                       blocking=True, context=Context())
    release.set()
    await start
    for _ in range(3):  # give anything Sentient might replay every chance to run
        freezer.tick(timedelta(seconds=30))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert received == ["heat", "heat", "off"]  # OFF is last; nothing is sent after it
    assert not any(i["text"].startswith("Switched") for i in entry.runtime_data.timeline.items)


async def test_the_voice_is_told_a_temperature_alone_leaves_an_off_thermostat_off(hass: HomeAssistant) -> None:
    from homeassistant.helpers import llm

    await _setup(hass)

    async def prompt():
        api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                                   assistant=None, device_id=None))
        return api.api_prompt

    rule = ("A temperature-only request must leave an off thermostat off. Only switch it to heat if the user "
            "explicitly asks to start heating or confirms that's what they want.")
    hass.states.async_set("climate.living_room_heater", "heat", {"friendly_name": "Living room heater"})
    assert rule not in await prompt()
    hass.states.async_set("climate.living_room_heater", "off", {"friendly_name": "Living room heater"})
    text = await prompt()
    assert rule in text
    # nothing in the prompt invites switching an off thermostat on for a temperature alone
    assert "also switch it to heat" not in text and "stays off when only its temperature" not in text


# ----- linked evidence for requests (Marketplace plan item 7, slice 1) ------------------------------------------
async def _lights_voice(hass: HomeAssistant):
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    for eid, name in (("light.a", "Lamp A"), ("light.b", "Lamp B")):
        hass.states.async_set(eid, "off", {"friendly_name": name})
    async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "light", "turn_off")
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    return entry, said


async def _tick(hass, freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_two_lights_one_job_each_has_its_own_record(hass: HomeAssistant, freezer) -> None:
    entry, said = await _lights_voice(hass)
    ft = entry.runtime_data.followthrough
    job = Context()
    await hass.services.async_call("light", "turn_on", {"entity_id": ["light.a", "light.b"]}, blocking=True, context=job)
    hass.states.async_set("light.a", "on", {"friendly_name": "Lamp A"})  # A comes on; B never does
    await _tick(hass, freezer, 21)
    [a] = ft.evidence_for("light.a")
    assert (a["status"], a["job"], a["step"], a["observed"]) == ("confirmed", job.id, 1, "on") and a.get("reached_at")
    assert ft.evidence_for("light.b") == []  # still waiting for its late check
    await _tick(hass, freezer, 91)
    [b] = ft.evidence_for("light.b")
    assert b["status"] == "unconfirmed" and b["job"] == job.id
    assert ft.evidence_for("light.a")[0]["status"] == "confirmed"  # untouched by B's late failure
    [item] = [i for i in entry.runtime_data.timeline.items if i.get("entity_id") == "light.b"]
    assert item["decision"]["evidence"]["job"] == job.id and item["decision"]["evidence"]["observed"] == "off"
    assert len([i for i in entry.runtime_data.timeline.items if "Unconfirmed voice request" in i["text"]]) == 1


async def test_same_light_twice_in_one_job_first_step_is_superseded(hass: HomeAssistant, freezer) -> None:
    entry, said = await _lights_voice(hass)
    ft = entry.runtime_data.followthrough
    job = Context()
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.a"}, blocking=True, context=job)
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.a"}, blocking=True, context=job)
    first, = ft.evidence_for("light.a")
    assert (first["step"], first["status"], first["superseded_by"]) == (1, "superseded", "step 2, not separately verified")
    await _tick(hass, freezer, 21)  # off is where it already is: step 2 confirmed
    second, first_again = ft.evidence_for("light.a")
    assert (second["step"], second["status"]) == (2, "confirmed") and first_again == first
    assert not said


async def test_off_then_on_from_two_requests_only_the_newer_is_checked(hass: HomeAssistant, freezer) -> None:
    entry, said = await _lights_voice(hass)
    ft = entry.runtime_data.followthrough
    await hass.services.async_call("light", "turn_off", {"entity_id": "light.a"}, blocking=True, context=Context())
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.a"}, blocking=True, context=Context())
    hass.states.async_set("light.a", "on", {"friendly_name": "Lamp A"})
    await _tick(hass, freezer, 21)
    newer, older = ft.evidence_for("light.a")
    assert older["status"] == "superseded" and older["superseded_by"] == "a newer request"
    assert newer["status"] == "confirmed" and not said


async def test_reached_then_changed_back_records_who(hass: HomeAssistant, freezer) -> None:
    entry, said = await _lights_voice(hass)
    ft = entry.runtime_data.followthrough
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.a"}, blocking=True, context=Context())
    hass.states.async_set("light.a", "on", {"friendly_name": "Lamp A"})
    hass.states.async_set("light.a", "off", {"friendly_name": "Lamp A"}, context=Context(user_id="someone"))
    await _tick(hass, freezer, 21)
    [r] = ft.evidence_for("light.a")
    assert r["status"] == "confirmed" and r["moved_again"] == {"to": "off", "cause": "a person"}
    assert not said  # the request worked: nothing spoken about it


async def test_records_keep_no_words_and_go_with_forget_recent_and_guests(hass: HomeAssistant, freezer) -> None:
    entry, _ = await _lights_voice(hass)
    rt = entry.runtime_data
    ft = rt.followthrough
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.a"}, blocking=True, context=Context())
    hass.states.async_set("light.a", "on", {"friendly_name": "Lamp A"})
    await _tick(hass, freezer, 21)
    assert ft.evidence_for("light.a")
    assert "Lamp A" not in str(list(ft.records)) and "kitchen" not in str(list(ft.records))  # no names, no satellite
    rt.speech._privacy_generation += 1  # what "forget recent" does
    assert ft.evidence_for("light.a") == []
    ft.clear()
    assert not ft.records


async def test_why_returns_request_records_only_for_readable_exposed_devices(hass: HomeAssistant, freezer) -> None:
    from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
    from homeassistant.helpers import llm
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "homeassistant", {})
    entry, _ = await _lights_voice(hass)
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.a"}, blocking=True, context=Context())
    hass.states.async_set("light.a", "on", {"friendly_name": "Lamp A"})
    await _tick(hass, freezer, 21)
    ctx = llm.LLMContext(platform="test", context=Context(), language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, DOMAIN, ctx)
    async_expose_entity(hass, "conversation", "light.a", False)
    out = await api.async_call_tool(llm.ToolInput("sentient_why", {"what": "light.a"}))
    assert "requests" not in out  # not exposed to Assist
    async_expose_entity(hass, "conversation", "light.a", True)
    out = await api.async_call_tool(llm.ToolInput("sentient_why", {"what": "light.a"}))
    assert out["requests"][0]["status"] == "confirmed"
    entry.runtime_data.speech.guest_mode = True
    out = await api.async_call_tool(llm.ToolInput("sentient_why", {"what": "light.a"}))
    assert "requests" not in out


async def test_a_temperature_set_on_an_off_thermostat_is_not_called_a_failed_command(
    hass: HomeAssistant, freezer
) -> None:
    """Live 15 Dec: 21 was set on the switched-off heating at 08:14, then at 08:16 Sentient said it "couldn't
    confirm the heating was set to 21 … may not have received the command". The setpoint took; say it's off."""
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "off", {"temperature": 18, "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=Context())
    hass.states.async_set("climate.heating", "off", {"temperature": 21, "friendly_name": "Heating"})
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=91))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == [
        "The heating is set to 21 degrees, but it's switched off, so it won't heat until it's turned on."]
    rt = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert [r["status"] for r in rt.followthrough.records] == ["set, switched off"]


async def test_a_setpoint_that_never_took_on_an_off_thermostat_is_still_reported(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "off", {"temperature": 18, "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=Context())
    for seconds in (21, 91):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert [c.data["message"] for c in said] == [
        "I couldn't confirm the heating was set to 21 degrees after the request. It may not have received the command."]


# ----- a thermostat that didn't take its temperature gets it once more ------------------------------------------------

async def _lost(hass: HomeAssistant, freezer, setpoint=21):
    """A voice request for 18 that the thermostat never takes (live 22 Dec 14:27)."""
    entry = await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    sent = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.heating", "heat_cool", {"temperature": setpoint, "friendly_name": "Heating"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 18},
                                   blocking=True, context=Context())

    async def tick(seconds):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    return entry, said, sent, tick


async def test_a_lost_temperature_is_sent_once_more_and_nothing_is_said_when_that_works(hass: HomeAssistant, freezer):
    entry, said, sent, tick = await _lost(hass, freezer)
    await tick(21)
    assert len(sent) == 2
    assert sent[1].data["temperature"] == 18 and entry.runtime_data.own.is_own(sent[1].context)
    hass.states.async_set("climate.heating", "heat_cool", {"temperature": 18, "friendly_name": "Heating"})
    await tick(91)
    assert len(sent) == 2 and not said
    assert entry.runtime_data.followthrough.records[-1]["sent_again"] is True


async def test_it_is_sent_only_once_more_and_then_it_says_so(hass: HomeAssistant, freezer):
    _, said, sent, tick = await _lost(hass, freezer)
    for seconds in (21, 91, 200):
        await tick(seconds)
    assert len(sent) == 2
    assert [c.data["message"] for c in said] == [
        "I couldn't confirm the heating was set to 18 degrees after the request. I sent it twice, but it hasn't changed."]


async def test_never_sent_again_once_someone_has_changed_the_thermostat(hass: HomeAssistant, freezer):
    _, _, sent, tick = await _lost(hass, freezer)
    hass.states.async_set("climate.heating", "heat_cool", {"temperature": 20, "friendly_name": "Heating"})  # by hand
    await tick(21)
    assert len(sent) == 1


async def test_never_sent_again_once_something_else_has_set_it(hass: HomeAssistant, freezer):
    """A put-back ("ask first"), a schedule or an automation has the last word, even before the thermostat shows it."""
    from custom_components.sentient.own import own_context

    _, _, sent, tick = await _lost(hass, freezer)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": "climate.heating", "temperature": 21},
                                   blocking=True, context=own_context(hass, "put back"))
    await tick(21)
    assert len(sent) == 2  # the request and the put-back, no third


async def test_switching_on_is_never_repeated(hass: HomeAssistant, freezer):
    await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    sent = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set("light.lamp", "off", {"friendly_name": "Lamp"})
    hass.states.async_set("assist_satellite.kitchen", "listening")
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.lamp"}, blocking=True, context=Context())
    for seconds in (21, 91):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert len(sent) == 1
