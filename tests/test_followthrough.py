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


async def test_voice_temperature_switches_an_off_heater_on_first(hass: HomeAssistant, freezer) -> None:
    """30 Nov: "turn it up to 20" set the living room heater's target but left it off."""
    entry, modes, temps = await _voice_sets_heater(hass, freezer, "off")
    assert [c.data for c in modes] == [{"entity_id": "climate.living_room_heater", "hvac_mode": "heat"}]
    assert [c.data for c in temps][-1] == {"entity_id": "climate.living_room_heater", "temperature": 20}
    assert len(temps) == 2  # the request, then again once it's on
    assert modes[0].context.parent_id is not None  # the person's request, not the house's own
    assert any(i["text"] == "Switched Living room heater on to heat to 20°" for i in entry.runtime_data.timeline.items)


async def test_heater_already_on_or_no_voice_is_left_alone(hass: HomeAssistant, freezer) -> None:
    _, modes, temps = await _voice_sets_heater(hass, freezer, "heat")
    assert not modes and len(temps) == 1


async def test_temperature_by_automation_or_hand_never_switches_on(hass: HomeAssistant, freezer) -> None:
    _, modes, temps = await _voice_sets_heater(hass, freezer, "off", spoken=False)
    assert not modes and len(temps) == 1


async def test_hand_setpoint_while_a_satellite_listens_never_starts_the_heater(hass: HomeAssistant, freezer) -> None:
    """Vesper audit: a setpoint changed on the dashboard within 90 s of any satellite listening switched an off heater on."""
    await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    modes = async_mock_service(hass, "climate", "set_hvac_mode")
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.living_room_heater", "off", {
        "friendly_name": "Living room heater", "hvac_modes": ["off", "heat"], "temperature": 18})
    hass.states.async_set("assist_satellite.kitchen", "listening", context=Context())  # someone else's voice turn
    hass.states.async_set("assist_satellite.kitchen", "idle")
    await hass.services.async_call("climate", "set_temperature",
                                   {"entity_id": "climate.living_room_heater", "temperature": 21},
                                   blocking=True, context=Context(user_id="dashboard-user"))
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not modes and len(temps) == 1


async def test_newer_off_cancels_the_voice_switch_on(hass: HomeAssistant, freezer) -> None:
    """Vesper audit: "set it to 20", then "turn it off" a moment later, and the delayed switch-on still started it."""
    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    modes = async_mock_service(hass, "climate", "set_hvac_mode")
    temps = async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.living_room_heater", "off", {
        "friendly_name": "Living room heater", "hvac_modes": ["off", "heat"], "temperature": 18})
    turn = Context()
    hass.states.async_set("assist_satellite.kitchen", "listening", context=turn)
    await hass.services.async_call("climate", "set_temperature",
                                   {"entity_id": "climate.living_room_heater", "temperature": 20},
                                   blocking=True, context=turn)
    await hass.services.async_call("climate", "set_hvac_mode",
                                   {"entity_id": "climate.living_room_heater", "hvac_mode": "off"},
                                   blocking=True, context=Context())
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["hvac_mode"] for c in modes] == ["off"]  # only the newer off: nothing switched it back on
    assert len(temps) == 1
    assert not any(i["text"].startswith("Switched") for i in entry.runtime_data.timeline.items)
    assert not entry.runtime_data.followthrough._switching


async def test_newer_off_wins_when_the_switch_on_is_already_in_flight(hass: HomeAssistant, freezer) -> None:
    """Vesper review of #345: a slow heater still processing the switch-on must not end up on after a newer off."""
    import asyncio

    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    async_mock_service(hass, "climate", "set_temperature")
    heater = "climate.living_room_heater"
    attrs = {"friendly_name": "Living room heater", "hvac_modes": ["off", "heat"], "temperature": 18}
    hass.states.async_set(heater, "off", attrs)
    received: list[tuple[str, str]] = []
    release = asyncio.Event()

    async def set_mode(call):
        mode = call.data["hvac_mode"]
        received.append((mode, call.context.id))
        if mode == "heat":
            await release.wait()  # the radio is slow: the heater acts on this later
        hass.states.async_set(heater, mode, attrs)

    hass.services.async_register("climate", "set_hvac_mode", set_mode)
    turn = Context()
    hass.states.async_set("assist_satellite.kitchen", "listening", context=turn)
    await hass.services.async_call("climate", "set_temperature", {"entity_id": heater, "temperature": 20},
                                   blocking=True, context=turn)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    for _ in range(20):
        await asyncio.sleep(0)
        if received:
            break
    assert [m for m, _ in received] == ["heat"]  # the switch-on is in flight
    off = Context()
    await hass.services.async_call("climate", "set_hvac_mode", {"entity_id": heater, "hvac_mode": "off"},
                                   blocking=True, context=off)
    release.set()  # only now does the heater act on the earlier switch-on
    await hass.async_block_till_done()
    assert [m for m, _ in received] == ["heat", "off", "off"]  # the off is sent again after the switch-on
    assert hass.states.get(heater).state == "off"
    assert not any(i["text"].startswith("Switched") for i in entry.runtime_data.timeline.items)
    assert not entry.runtime_data.followthrough._switching


async def test_conversation_turn_without_a_satellite_still_switches_on(hass: HomeAssistant, freezer) -> None:
    """A typed or phone conversation turn is a real request too: its context is noted by the agent and the API."""
    entry = await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    modes = async_mock_service(hass, "climate", "set_hvac_mode")
    async_mock_service(hass, "climate", "set_temperature")
    hass.states.async_set("climate.living_room_heater", "off", {
        "friendly_name": "Living room heater", "hvac_modes": ["off", "heat"], "temperature": 18})
    turn = Context(user_id="someone")
    hass.states.async_set("assist_satellite.kitchen", "processing")  # recent voice, as the follow-through check needs
    entry.runtime_data.followthrough.note_turn(turn)
    await hass.services.async_call("climate", "set_temperature",
                                   {"entity_id": "climate.living_room_heater", "temperature": 20},
                                   blocking=True, context=turn)
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c.data["hvac_mode"] for c in modes] == ["heat"]


async def test_voice_turn_memory_expires_and_clears(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass)
    ft = entry.runtime_data.followthrough
    turn = Context()
    ft.note_turn(turn)
    assert ft.voice_turn(turn) and ft.voice_turn(Context(parent_id=turn.id))
    assert not ft.voice_turn(Context())
    freezer.tick(timedelta(minutes=3))
    assert not ft.voice_turn(turn)
    ft.note_turn(turn)
    ft.clear()  # forget recent / privacy change
    assert not ft.voice_turn(turn)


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
