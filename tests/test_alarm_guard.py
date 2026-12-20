"""Alarms made by voice get the same guards as rules: allowed actions only, exposed entities only, read back first,
and checked again when they go off."""

from homeassistant.components.conversation.chat_log import UserContent, async_get_chat_log
from homeassistant.helpers import chat_session
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
import pytest

from custom_components.sentient.const import DOMAIN

OPTIONS = {"persona": "Nova", "quiet_start": "00:00:00", "quiet_end": "00:00:00"}


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "homeassistant", {})
    for eid, name in (("script.open_everything", "Open everything"), ("automation.burglar_alarm", "Burglar alarm"),
                      ("switch.heated_blanket", "Heated blanket"), ("switch.garage_heater", "Garage heater")):
        hass.states.async_set(eid, "off", {"friendly_name": name})
    for eid in ("script.open_everything", "automation.burglar_alarm", "switch.heated_blanket"):
        async_expose_entity(hass, "conversation", eid, True)
    async_expose_entity(hass, "conversation", "switch.garage_heater", False)
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", unique_id=DOMAIN, data=OPTIONS)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    api = await llm.async_get_api(hass, DOMAIN, llm.LLMContext(platform="t", context=None, language="en",
                                                               assistant=None, device_id=None))
    return entry, api


async def _alarm(api, **args):
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_alarm", tool_args={
        "action": "set", "name": "Test", "time": "21:00", "days": "every day", "silent": True, **args}))
    return getattr(out, "data", out)


async def test_scripts_and_automations_refused(hass: HomeAssistant) -> None:
    entry, api = await _setup(hass)
    out = await _alarm(api, turn_on="open everything", confirmed=True)
    assert "can't use script.turn_on" in out["error"]
    out = await _alarm(api, turn_off="burglar alarm", confirmed=True)
    assert "can't use automation.turn_off" in out["error"]
    assert entry.runtime_data.lists["alarms"].find("Test") is None


async def test_not_exposed_refused(hass: HomeAssistant) -> None:
    entry, api = await _setup(hass)
    out = await _alarm(api, turn_on="garage heater", confirmed=True)
    assert "isn't exposed to voice assistants" in out["error"]
    assert entry.runtime_data.lists["alarms"].find("Test") is None


async def test_read_back_first_then_saved(hass: HomeAssistant) -> None:
    entry, api = await _setup(hass)
    with chat_session.async_get_chat_session(hass) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent("Schedule the heated blanket"))
        out = await _alarm(api, turn_on="heated blanket")
    assert out["read_back"] == "At 9 pm every day, I'll switch on the heated blanket."
    assert entry.runtime_data.lists["alarms"].find("Test") is None
    with chat_session.async_get_chat_session(hass, session.conversation_id) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent("Yes please"))
        out = await _alarm(api, turn_on="heated blanket", confirmed=True)
    made = entry.runtime_data.lists["alarms"].find("Test")
    assert out["set"] == "Test" and made["made_by"] == "voice"


async def test_checked_again_when_it_goes_off(hass: HomeAssistant) -> None:
    entry, api = await _setup(hass)
    with chat_session.async_get_chat_session(hass) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent("Schedule the heated blanket"))
        await _alarm(api, turn_on="heated blanket")
        chat.async_add_user_content(UserContent("Yes"))
        await _alarm(api, turn_on="heated blanket", confirmed=True)
    rt = entry.runtime_data
    alarm = rt.lists["alarms"].find("Test")
    on = async_mock_service(hass, "switch", "turn_on")
    async_expose_entity(hass, "conversation", "switch.heated_blanket", False)  # no longer exposed
    await rt.alarms.async_ring(alarm)
    await hass.async_block_till_done()
    assert not on and rt.timeline.since(1, ["health"], 1)[0]["text"] == "Didn't run: Test"
    async_expose_entity(hass, "conversation", "switch.heated_blanket", True)
    await rt.alarms.async_ring(rt.lists["alarms"].find("Test"))
    await hass.async_block_till_done()
    assert on  # made on the page or still allowed: runs as set


async def test_plain_spoken_alarm_needs_no_read_back(hass: HomeAssistant) -> None:
    entry, api = await _setup(hass)
    out = await api.async_call_tool(llm.ToolInput(tool_name="sentient_alarm", tool_args={
        "action": "set", "name": "Wake up", "time": "07:00", "days": "weekdays"}))
    out = getattr(out, "data", out)
    assert out["set"] == "Wake up" and out["kind"] == "alarm"


async def test_older_alarms_checked_until_saved_on_the_page(hass: HomeAssistant, hass_ws_client) -> None:
    """Saved before 0.88 (no made_by): checked like voice ones; saving it on the page keeps it as set."""
    entry, _api = await _setup(hass)
    rt = entry.runtime_data
    old = rt.lists["alarms"].upsert({"name": "Old", "time": "21:00:00", "days": ["mon"], "silent": True,
                                     "actions": [{"action": "script.turn_on", "target": {"entity_id": "script.open_everything"}}]})
    old.pop("made_by", None)
    scripts = async_mock_service(hass, "script", "turn_on")
    await rt.alarms.async_ring(old)
    await hass.async_block_till_done()
    assert not scripts
    assert "save it once" in rt.timeline.since(1, ["health"], 1)[0]["detail"]
    ws = await hass_ws_client(hass)
    await ws.send_json_auto_id({"type": "sentient/items/save", "kind": "schedules", "item": {**old}})
    assert (await ws.receive_json())["success"]
    saved = rt.lists["alarms"].find("Old")
    assert saved["made_by"] == "page"
    await rt.alarms.async_ring(saved)
    await hass.async_block_till_done()
    assert scripts  # an admin set it on the page: runs as set


@pytest.mark.parametrize(("language", "request_text", "consent"), [
    ("en", "Turn on the lamp tomorrow at 20:00 at 35% in blue", "yes"),
    ("pl", "Włącz lampę jutro o 20:00 na niebiesko i 35 procent", "tak"),
    ("fr", "Allume la lampe demain à 20:00 en bleu à 35 %", "oui"),
])
async def test_device_schedule_persists_and_cancels(hass, language, request_text, consent):
    from custom_components.sentient.items import Items
    from custom_components.sentient.focus import future_device_request

    entry, api = await _setup(hass)
    api.llm_context.language = language
    hass.states.async_set("light.lamp", "off")
    async_expose_entity(hass, "conversation", "light.lamp", True)
    calls = async_mock_service(hass, "light", "turn_on")
    settings = [{"entity_id": "light.lamp", "brightness_pct": 35, "rgb_color": [0, 0, 255]}]
    assert future_device_request(request_text)
    with chat_session.async_get_chat_session(hass) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent(request_text))
        assert "at 35%" in (await _alarm(api, device_actions=settings))["read_back"]
        assert not calls
        chat.async_add_user_content(UserContent(consent))
        saved = await _alarm(api, device_actions=settings, confirmed=True)
    assert saved["set"] == "Test"
    restored = Items(hass, entry.entry_id, "alarms", {})
    await restored.async_load()
    row = restored.items[saved["id"]]
    assert row["actions"][0]["data"] == {"brightness_pct": 35, "rgb_color": [0, 0, 255]}
    await entry.runtime_data.alarms.async_ring(row)
    assert calls[0].data["brightness_pct"] == 35 and calls[0].data["rgb_color"] == [0, 0, 255]
    result = await api.async_call_tool(llm.ToolInput("sentient_alarm", {"action": "cancel", "id": row["id"]}))
    assert getattr(result, "data", result)["cancelled"] == "Test"
    restored = Items(hass, entry.entry_id, "alarms", {})
    await restored.async_load()
    assert row["id"] not in restored.items


async def test_alarm_write_failure_cannot_claim_success(hass, monkeypatch):
    entry, api = await _setup(hass)
    alarms = entry.runtime_data.lists["alarms"]

    async def no_disk():
        raise OSError("disk full")

    monkeypatch.setattr(alarms, "async_flush", no_disk)
    result = await _alarm(api)
    assert "error" in result and "set" not in result
    assert alarms.find("Test") is None


async def test_schedule_dst_gap_and_repeated_hour(hass):
    from datetime import datetime
    from custom_components.sentient.alarms import next_ring

    await hass.config.async_set_time_zone("Europe/Warsaw")
    spring = {"time": "02:30", "date": "2026-03-29"}
    assert next_ring(spring, datetime.fromisoformat("2026-03-29T00:00:00+00:00")) is None
    fall = {"time": "02:30", "date": "2026-10-25"}
    assert next_ring(fall, datetime.fromisoformat("2026-10-25T00:45:00+00:00")).fold == 1
    fall["last_rang"] = "2026-10-25T00:30:00+00:00"
    assert next_ring(fall, datetime.fromisoformat("2026-10-25T00:45:00+00:00")) is None


async def test_voice_schedule_rechecks_owner_permission_at_dispatch(hass, hass_read_only_user):
    entry, api = await _setup(hass)
    on = async_mock_service(hass, "switch", "turn_on")
    actions = [{"action": "switch.turn_on", "target": {"entity_id": "switch.heated_blanket"}}]
    row = entry.runtime_data.alarms.set("Test", "21:00", silent=True, actions=actions, made_by="voice",
                                        voice_user_id=hass_read_only_user.id)
    await entry.runtime_data.alarms.async_ring(row)
    assert not on
    assert entry.runtime_data.timeline.since(1, ["health"], 1)[0]["detail"] == "Entity control permission changed"


async def test_explicit_polish_future_command_cannot_be_saved_as_reminder(hass):
    entry, api = await _setup(hass)
    with chat_session.async_get_chat_session(hass) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent("Włącz lampę jutro o 20:00 na niebiesko"))
        result = await api.async_call_tool(llm.ToolInput("sentient_remind", {"message": "Włącz lampę", "at": "20:00"}))
    assert "sentient_alarm" in getattr(result, "data", result)["error"]
    assert not entry.runtime_data.watches.watches


def test_spoken_durations_route_to_scheduled_actions():
    from custom_components.sentient.focus import future_device_request

    assert future_device_request("Switch the lamp off in five minutes")
    assert future_device_request("Turn the heater on in half an hour")
    assert future_device_request("Turn the lamp on at midnight")
    assert not future_device_request("Switch the lamp off now")
    assert not future_device_request("Remind me to switch the lamp off in five minutes")


@pytest.mark.parametrize(("unit", "value"), [("°C", 21), ("°F", 70)])
async def test_scheduled_thermostat_reaches_confirmation(hass, unit, value):
    """Vesper audit: the range check read the tool object's (missing) hass, so a supported thermostat
    temperature scheduled by voice failed before the confirmation question. Nothing may be sent before a yes."""
    from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

    hass.config.units = METRIC_SYSTEM if unit == "°C" else US_CUSTOMARY_SYSTEM
    entry, api = await _setup(hass)
    hass.states.async_set("climate.lounge", "heat", {"friendly_name": "Lounge", "hvac_modes": ["off", "heat"],
                                                     "min_temp": 7 if unit == "°C" else 45,
                                                     "max_temp": 30 if unit == "°C" else 86, "temperature": value - 2})
    async_expose_entity(hass, "conversation", "climate.lounge", True)
    sent = async_mock_service(hass, "climate", "set_temperature")
    settings = [{"entity_id": "climate.lounge", "temperature": value}]
    with chat_session.async_get_chat_session(hass) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent(f"Set the lounge to {value} degrees tomorrow at 7"))
        first = await _alarm(api, device_actions=settings)
    assert "error" not in first, first
    assert "read_back" in first
    assert not sent
    assert entry.runtime_data.lists["alarms"].find("Test") is None
    out_of_range = await _alarm(api, device_actions=[{"entity_id": "climate.lounge", "temperature": value + 200}])
    assert out_of_range["error"] == "Temperature is outside this device's range."


async def test_read_back_is_said_as_a_person_would(hass: HomeAssistant, freezer) -> None:
    """Live 7 Dec: "'Heating to 19 degrees': at 07:00 on 2026-12-08, set temperature the Heating (temperature: 19.0),
    and say it out loud." was read out as written."""
    from custom_components.sentient.alarms import describe_schedule

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-07 18:50:00+00:00")
    hass.states.async_set("climate.heating", "off", {"friendly_name": "Heating"})
    heat = [{"action": "climate.set_temperature", "target": {"entity_id": "climate.heating"},
             "data": {"temperature": 19.0}}]
    assert describe_schedule(hass, "Heating to 19 degrees", "07:00:00", [], "2026-12-08", heat, None, False) == (
        "At 7 am tomorrow, I'll set the heating to 19 degrees and announce it.")
    assert describe_schedule(hass, "Heat", "07:00", [], "2026-12-07", heat, None, True) == (
        "At 7 am today, I'll set the heating to 19 degrees.")
    assert describe_schedule(hass, "Heat", "07:00", [], "2026-12-09", heat, None, True) == (
        "At 7 am on Wednesday 9 December, I'll set the heating to 19 degrees.")
    assert describe_schedule(hass, "Heat", "06:30", ["mon", "fri"], None, heat, None, True) == (
        "At 6:30 am every Monday and Friday, I'll set the heating to 19 degrees.")
    assert describe_schedule(hass, "Bins", "19:00", ["thu"], None, [], None, False) == (
        "At 7 pm every Thursday, I'll say 'Bins'.")


async def test_a_device_named_with_no_settings_is_switched_on(hass):
    """The voice sent the landing light with no settings for 'switch it on at 3 pm' and was refused, then took four
    more calls to get there."""
    entry, api = await _setup(hass)
    hass.states.async_set("light.landing", "off")
    async_expose_entity(hass, "conversation", "light.landing", True)
    async_mock_service(hass, "light", "turn_on")
    out = await _alarm(api, device_actions=[{"entity_id": "light.landing"}])
    assert "error" not in out and "landing" in out["read_back"].lower()


def test_read_back_times_are_said_as_people_say_them():
    from custom_components.sentient.alarms import spoken_clock

    assert [spoken_clock(t) for t in ("15:00", "06:30:00", "12:00", "00:00", "00:15", "12:45")] == [
        "3 pm", "6:30 am", "midday", "midnight", "12:15 am", "12:45 pm"]


@pytest.mark.parametrize("text", [
    "Switch the heater off at 21:00", "Turn on the lamp at 9pm", "Turn off the lamp at 10.30pm",
    "Wyłącz lampę o 22:00", "Éteins la lampe à 20:00", "Schalte die Lampe um 21:00 aus",
])
def test_clock_time_routes_device_commands_to_schedules(text):
    from custom_components.sentient.focus import future_device_request

    assert future_device_request(text)


@pytest.mark.parametrize("wanted", ["switch.heated", "blanket", "Heated blanket"])
async def test_schedule_never_guesses_a_missing_id_or_ambiguous_device(hass, wanted):
    entry, api = await _setup(hass)
    hass.states.async_set("switch.second", "off", {"friendly_name": "Heated blanket"})
    async_expose_entity(hass, "conversation", "switch.second", True)
    with chat_session.async_get_chat_session(hass) as session, async_get_chat_log(hass, session) as chat:
        chat.async_add_user_content(UserContent("Switch the blanket off at 21:00"))
        out = await _alarm(api, turn_off=wanted)
    assert "error" in out and "sentient_devices" in out["error"]
    assert not entry.runtime_data.alarm_confirmations and not entry.runtime_data.lists["alarms"].items


async def test_switch_schedule_rejects_climate_fields_and_explains_power_arguments(hass):
    entry, api = await _setup(hass)
    out = await _alarm(api, device_actions=[{"entity_id": "switch.heated_blanket", "hvac_mode": "off"}])
    assert "turn_off" in out["error"] and "turn_on" in out["error"]
    assert not entry.runtime_data.alarm_confirmations and not entry.runtime_data.lists["alarms"].items


@pytest.mark.parametrize("text", ["Turn on the lamp at 10%", "Set the heating at 20 degrees",
                                  "Set the heating at 21°C", "Turn on the lamp at 20 per cent"])
def test_a_power_level_is_not_a_clock(text):
    from custom_components.sentient.focus import future_device_request

    assert not future_device_request(text)
