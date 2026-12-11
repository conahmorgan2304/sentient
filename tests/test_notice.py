"""Noticing changes and speaking up — cheaply."""

from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import llm
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.sentient.const import DOMAIN

OPTIONS = {
    "persona": "Nova",
    "speakers": ["assist_satellite.kitchen"],
    "default_speaker": "assist_satellite.kitchen",
    "quiet_start": "00:00:00",
    "quiet_end": "00:00:00",
    "banned_words": "sir",
    "notice_entities": ["sensor.washer", "binary_sensor.back_door", "sensor.outside_temp"],
    "chattiness": "quiet",
    "house_rules": "Never say the house is empty.",
}


async def _setup(hass: HomeAssistant, **extra) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Nova", data={**OPTIONS, **extra}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 3})
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    hass.states.async_set("sensor.outside_temp", "12", {"friendly_name": "Outside", "unit_of_measurement": "°C"})
    await hass.async_block_till_done()
    return entry


def _ai(hass: HomeAssistant, reply: dict):
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": reply}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls


async def _settle(hass: HomeAssistant, freezer) -> None:
    freezer.tick(timedelta(seconds=21))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_change_batched_then_spoken(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": "The washing's done, and the back door's open."})
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await hass.async_block_till_done()
    assert not ai  # waits to batch
    await _settle(hass, freezer)
    assert len(ai) == 1 and said
    prompt = ai[0].data["instructions"]
    assert "Washing machine changed from running to finished" in prompt
    assert "Back door changed from off to on" in prompt
    assert "Never say the house is empty." in prompt
    assert said[-1].data["message"] == "The washing's done, and the back door's open."
    noticed = hass.states.get("sensor.nova_last_spoken").attributes["noticed"]
    assert noticed[0]["result"] == "spoken"


async def test_ai_says_nothing_worth_saying(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    _ai(hass, {"speak": False})
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    assert not said


async def test_question_opens_the_mic(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    convo = async_mock_service(hass, "assist_satellite", "start_conversation")
    _ai(hass, {"speak": True, "question": True, "message": "It's turned chilly. Shall I put the heating on?"})
    hass.states.async_set("sensor.outside_temp", "6", {"friendly_name": "Outside", "unit_of_measurement": "°C"})
    await _settle(hass, freezer)
    assert convo[-1].data["start_message"] == "It's turned chilly. Shall I put the heating on?"
    assert "shall i put the heating on" in convo[-1].data["extra_system_prompt"].lower()


async def test_free_rules_run_before_ai(hass: HomeAssistant, freezer) -> None:
    await _setup(hass, quiet_start="00:00:00", quiet_end="23:59:59")
    ai = _ai(hass, {"speak": True, "message": "x"})
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    assert not ai
    noticed = hass.states.get("sensor.nova_last_spoken").attributes["noticed"]
    assert noticed[0]["result"] == "skipped: quiet_hours"


async def test_hourly_limit_and_jitter(hass: HomeAssistant, freezer) -> None:
    await _setup(hass)
    async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": "Something happened."})
    hass.states.async_set("sensor.outside_temp", "12.2", {"unit_of_measurement": "°C"})  # jitter
    await _settle(hass, freezer)
    assert not ai
    for i, state in enumerate(["on", "off", "on"]):
        hass.states.async_set("binary_sensor.back_door", state, {"friendly_name": "Back door"})
        await hass.async_block_till_done()
        _ = i
        await _settle(hass, freezer)
        freezer.tick(timedelta(seconds=31))
    # quiet = two remarks an hour; the third change never reaches the AI
    assert len([c for c in ai if c.data['task_name'] == 'Sentient: worth saying?']) == 2  # (other jobs may fall in the window)


async def test_ask_service_and_house_rules_in_prompt(hass: HomeAssistant) -> None:
    await _setup(hass)
    convo = async_mock_service(hass, "assist_satellite", "start_conversation")
    res = await hass.services.async_call(
        DOMAIN, "ask", {"question": "Sir, fancy a brew?"}, blocking=True, return_response=True
    )
    assert res["reason"] == "asked" and convo[-1].data["start_message"] == "Fancy a brew?"
    # a speaker that can't listen gets a plain announcement instead
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("assist_satellite.kitchen", "idle", {"supported_features": 1})
    res = await hass.services.async_call(
        DOMAIN, "ask", {"question": "Shall I put the lights on?"}, blocking=True, return_response=True
    )
    assert res["reason"] == "spoken" and said
    ctx = llm.LLMContext(platform="test", context=None, language="en", assistant="conversation", device_id=None)
    api = await llm.async_get_api(hass, "sentient", ctx)
    assert "Never say the house is empty." in api.api_prompt


def test_finished_remark_contradiction() -> None:
    from datetime import datetime

    from custom_components.sentient.notice import Change, contradicts

    start = Change(entity_id="sensor.kettle_status", name="Kettle Status", area="Kitchen", old="standby",
                   new="heating", unit="", when=datetime.now())
    done = Change(entity_id="sensor.kettle_status", name="Kettle Status", area="Kitchen", old="heating",
                  new="standby", unit="", when=datetime.now())
    assert contradicts("The kettle has finished boiling.", [start])
    assert not contradicts("The kettle has finished boiling.", [done])
    assert not contradicts("The kettle is heating up.", [start])


async def test_something_someone_just_started_is_not_news(hass: HomeAssistant, freezer) -> None:
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    entry = await _setup(hass, notice_entities=["sensor.kettle_status"])
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "kettle")})
    ents = er.async_get(hass)
    for domain, oid in (("sensor", "kettle_status"), ("switch", "kettle_start")):
        ents.async_get_or_create(domain, "test", oid, suggested_object_id=oid, device_id=device.id)
    hass.states.async_set("sensor.kettle_status", "standby", {"friendly_name": "Kettle"})
    hass.states.async_set("switch.kettle_start", "off")
    await hass.async_block_till_done()
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": "The kettle has finished boiling."})
    freezer.tick(timedelta(minutes=5))
    # the kettle's switch is pressed, then it starts heating: they know, so no AI and nothing said
    hass.states.async_set("switch.kettle_start", "on")
    hass.states.async_set("sensor.kettle_status", "heating", {"friendly_name": "Kettle"})
    await _settle(hass, freezer)
    assert not ai
    # finishing is news
    freezer.tick(timedelta(minutes=4))
    hass.states.async_set("sensor.kettle_status", "standby", {"friendly_name": "Kettle"})
    await _settle(hass, freezer)
    assert len(ai) == 1 and said


async def test_weather_only_news_when_wet(hass: HomeAssistant, freezer) -> None:
    await _setup(hass, notice_entities=["weather.home"])
    hass.states.async_set("weather.home", "cloudy", {"friendly_name": "Weather"})
    await hass.async_block_till_done()
    async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": "It's raining."})
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("weather.home", "sunny", {"friendly_name": "Weather"})
    await _settle(hass, freezer)
    assert not ai  # brighter isn't news
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("weather.home", "rainy", {"friendly_name": "Weather"})
    await _settle(hass, freezer)
    assert len(ai) == 1


async def test_the_same_news_in_different_words_is_said_once_per_window(hass: HomeAssistant, freezer) -> None:
    """11 Nov: the kettle was announced four times in under three hours, each time worded differently."""
    await _setup(hass, remark_repeat_hours=3)
    said = async_mock_service(hass, "assist_satellite", "announce")
    wordings = iter(["The washing machine has finished.", "The washing's done.", "Washer's finished its cycle."])
    calls: list[ServiceCall] = []

    async def generate(call: ServiceCall):
        calls.append(call)
        return {"conversation_id": "x", "data": {"speak": True, "message": next(wordings), "question": False}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    for _ in range(2):
        hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
        await hass.async_block_till_done()
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
        await hass.async_block_till_done()
        await _settle(hass, freezer)
    assert len(said) == 1 and len(calls) == 1  # the second "finished" isn't news, and the AI isn't even asked
    freezer.tick(timedelta(hours=3, minutes=1))
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=10))
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    await hass.async_block_till_done()
    await _settle(hass, freezer)
    assert len(said) == 2  # after the window it's news again


def test_a_remark_about_another_room_is_held() -> None:
    """Live 13 Nov: the bathroom window opening became "the air quality in the living room is poor"."""
    from datetime import datetime, timezone

    from custom_components.sentient.notice import Change, wrong_room

    change = Change("binary_sensor.bathroom_window", "bathroom window", "Bathroom", "off", "on", "",
                    datetime(2026, 11, 13, 8, 30, tzinfo=timezone.utc))
    areas = ["Bathroom", "Living room", "Kitchen"]
    assert wrong_room("The air quality in the living room is rather poor, shall I switch on the purifier?",
                      [change], areas) == "Living room"
    assert wrong_room("The bathroom window's open and it's cold out.", [change], areas) is None
    assert wrong_room("It's got chilly, shall I put the heating on?", [change], areas) is None  # no room named
    nowhere = Change("sensor.weather", "Weather", None, "cloudy", "rain", "", change.when)
    assert wrong_room("It's raining in the kitchen garden.", [nowhere], areas) is None  # change has no room


def test_a_remark_never_claims_the_house_did_something() -> None:
    """Live 12 Nov: the purifier came on by itself and the remark said "so I have switched on the air purifier"."""
    from custom_components.sentient.notice import claims_it_acted

    assert claims_it_acted("The air quality has risen, so I have switched on the air purifier.")
    assert claims_it_acted("I've turned the heating up a little.")
    assert not claims_it_acted("The purifier has switched itself on as the air got worse.")
    assert not claims_it_acted("It's got chilly, shall I switch the heating on?")
    assert not claims_it_acted("I've noticed the kettle has boiled.")
    assert not claims_it_acted("It's turned chilly. Shall I put the heating on?")
    assert claims_it_acted("I just switched the lamp off.")


# ----- Friday plan step 2: AI-down Repair and the missed-while-down note ---------------------------------------------
async def test_ai_outage_shows_a_repair_and_clears_it_on_the_first_success(hass: HomeAssistant) -> None:
    from homeassistant.helpers import issue_registry as ir

    from custom_components.sentient.ai import FAILING_AFTER, ISSUE_UNREACHABLE

    entry = await _setup(hass)
    gate = entry.runtime_data.ai
    issues = ir.async_get(hass)
    for n in range(FAILING_AFTER):
        assert issues.async_get_issue(DOMAIN, ISSUE_UNREACHABLE) is None, n
        gate.failed(RuntimeError("provider said: secret detail 123"))
    issue = issues.async_get_issue(DOMAIN, ISSUE_UNREACHABLE)
    assert issue is not None and issue.translation_key == ISSUE_UNREACHABLE and not issue.translation_placeholders
    gate.ok()
    assert issues.async_get_issue(DOMAIN, ISSUE_UNREACHABLE) is None
    for _ in range(FAILING_AFTER):
        gate.failed(RuntimeError("down"))
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert issues.async_get_issue(DOMAIN, ISSUE_UNREACHABLE) is None  # gone with the integration


async def test_selftest_failures_never_raise_the_repair(hass: HomeAssistant) -> None:
    from homeassistant.helpers import issue_registry as ir

    from custom_components.sentient.ai import FAILING_AFTER, ISSUE_UNREACHABLE
    from custom_components.sentient.selftest import ACTIVE

    entry = await _setup(hass)
    token = ACTIVE.set(True)
    try:
        for _ in range(FAILING_AFTER + 2):
            entry.runtime_data.ai.failed(RuntimeError("down"))
    finally:
        ACTIVE.reset(token)
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_UNREACHABLE) is None


async def test_changes_missed_while_the_ai_was_down_get_one_timeline_line(hass: HomeAssistant, freezer) -> None:
    entry = await _setup(hass)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def down(call: ServiceCall):
        raise RuntimeError("provider unreachable")

    hass.services.async_register("ai_task", "generate_data", down, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    await hass.async_block_till_done()
    await _settle(hass, freezer)
    freezer.tick(timedelta(minutes=12))
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await hass.async_block_till_done()
    await _settle(hass, freezer)
    assert not said  # remarks stay silent during an outage
    assert rt.ai.fails_in_row >= 2
    assert not any(i["text"].startswith("While the AI was unreachable") for i in rt.timeline.items)
    _ai(hass, {"speak": False, "message": ""})
    hass.states.async_set("sensor.outside_temp", "13", {"friendly_name": "Outside", "unit_of_measurement": "°C"})
    await hass.async_block_till_done()
    await _settle(hass, freezer)
    notes = [i for i in rt.timeline.items if i["text"].startswith("While the AI was unreachable")]
    assert len(notes) == 1
    assert "couldn't consider 2 changes" in notes[0]["text"] and "minutes" in notes[0]["text"]
    assert "Washing machine" in notes[0]["detail"] and "Back door" in notes[0]["detail"]
    assert not rt.noticer._held_down  # said once, then forgotten; nothing replayed
    assert not said


async def test_a_malformed_answer_is_not_an_outage(hass: HomeAssistant) -> None:
    from custom_components.sentient.notice import Change
    from homeassistant.util import dt as dt_util

    entry = await _setup(hass)
    noticer = entry.runtime_data.noticer
    noticer._hold_while_down([Change("sensor.washer", "Washing machine", None, "running", "finished", "", dt_util.utcnow())])
    assert not noticer._held_down  # the AI gate has no failures: nothing to report later


@pytest.mark.parametrize(("preset", "limit"), [("off", 0), ("quiet", 2), ("normal", 4), ("chatty", 8), ("very_chatty", 12)])
async def test_proactive_preset_allowance_and_rolling_hour(hass, freezer, preset, limit):
    entry = await _setup(hass, chattiness=preset)
    said = async_mock_service(hass, "assist_satellite", "announce")
    decisions = []

    async def generate(call):
        if call.data["task_name"] != "Sentient: worth saying?":
            return {"data": {"speak": False}}
        decisions.append(call)
        return {"data": {"speak": True, "message": f"Reading {len(decisions)} has changed."}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    for i in range(limit + 1):
        hass.states.async_set("sensor.washer", f"phase {i}", {"friendly_name": "Washing machine"})
        await _settle(hass, freezer)
        freezer.tick(timedelta(seconds=31))
    assert entry.runtime_data.noticer.per_hour == limit
    assert len(decisions) == len(said) == limit
    if limit:
        assert entry.runtime_data.noticer.decisions[0]["result"] == "skipped: hourly_limit"
        freezer.tick(timedelta(hours=1))
        hass.states.async_set("sensor.washer", "next phase", {"friendly_name": "Washing machine"})
        await _settle(hass, freezer)
        assert len(decisions) == len(said) == limit + 1
    if preset == "very_chatty":
        # Fill the same rolling budget again. Requested replies and urgent
        # delivery do not use this allowance, even while Hush is active.
        rt = entry.runtime_data
        from homeassistant.util import dt as dt_util
        rt.noticer._remarks.extend([dt_util.utcnow()] * limit)
        await hass.services.async_call(DOMAIN, "hush", {"minutes": 30}, blocking=True)
        assert (await rt.speech.async_say("Here is your answer.", source="alexa:reply")).spoken
        urgent = await hass.services.async_call(DOMAIN, "say", {"message": "Smoke alarm in the kitchen", "priority": "urgent"}, blocking=True, return_response=True)
        assert urgent["spoken"]
        assert len(said) == limit + 3


@pytest.mark.parametrize("restriction", ["quiet_hours", "hush", "guest", "repeat", "budget", "holiday"])
async def test_very_chatty_still_uses_existing_notice_guards(hass, freezer, restriction):
    settings = {"quiet_start": "00:00:00", "quiet_end": "23:59:59"} if restriction == "quiet_hours" else {}
    if restriction == "budget":
        settings["budget_noticing"] = 1
    entry = await _setup(hass, chattiness="very_chatty", **settings)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": "The washing machine has finished."})
    if restriction == "hush":
        await hass.services.async_call(DOMAIN, "hush", {"minutes": 30}, blocking=True)
    elif restriction == "guest":
        rt.speech.guest_mode = True
    elif restriction == "budget":
        assert rt.watches.spend("noticing")
    elif restriction == "holiday":
        rt.holiday.on = True
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    await _settle(hass, freezer)
    if restriction == "repeat":
        assert len(said) == 1
        freezer.tick(timedelta(minutes=2))
        hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
        await _settle(hass, freezer)
        before = len(ai)
        freezer.tick(timedelta(minutes=2))
        hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
        await _settle(hass, freezer)
        assert len(said) == 1 and len(ai) == before
    else:
        assert not said
        if restriction == "holiday":
            assert rt.noticer.decisions[0]["result"] == "holiday"
        else:
            assert not [call for call in ai if call.data["task_name"] == "Sentient: worth saying?"]
