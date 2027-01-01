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
    assert issue is not None and issue.translation_key == ISSUE_UNREACHABLE
    assert "secret detail" not in str(issue.translation_placeholders)  # no provider text in the repair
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


@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("restriction", ["quiet_hours", "hush", "guest", "repeat", "budget", "holiday"])
async def test_very_chatty_still_uses_existing_notice_guards(hass, freezer, restriction, grouped):
    settings = {"quiet_start": "00:00:00", "quiet_end": "23:59:59"} if restriction == "quiet_hours" else {}
    if restriction == "budget":
        settings["budget_noticing"] = 1
    entry = await _setup(hass, chattiness="very_chatty", grouped_noticing=grouped, **settings)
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


async def _group_setup(hass: HomeAssistant, *, grouped=True):
    """Two registered devices in the same area, two reporters for the washer."""
    from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

    entry = await _setup(hass, grouped_noticing=grouped, chattiness="very_chatty",
                         notice_entities=["sensor.washer", "sensor.washer_cycle", "binary_sensor.back_door"])
    # Register after setup, but before seeding exact IDs (an existing state
    # reserves that ID for the registry and would generate a _2 suffix).
    hass.states.async_remove("sensor.washer")
    hass.states.async_remove("binary_sensor.back_door")
    await hass.async_block_till_done()
    kitchen = ar.async_get(hass).async_get_or_create("Kitchen")
    ents = er.async_get(hass)
    for name, reporters in (
        ("washer", [("sensor", "washer"), ("sensor", "washer_cycle")]),
        ("door", [("binary_sensor", "back_door")]),
    ):
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, identifiers={("test", name)})
        dr.async_get(hass).async_update_device(device.id, area_id=kitchen.id)
        for domain, oid in reporters:
            registered = ents.async_get_or_create(domain, "test", oid, suggested_object_id=oid, device_id=device.id)
            assert registered.entity_id == f"{domain}.{oid}"
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    hass.states.async_set("sensor.washer_cycle", "washing", {"friendly_name": "Washer cycle"})
    await hass.async_block_till_done()
    return entry.runtime_data


async def _group_changes(hass, freezer):
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    hass.states.async_set("sensor.washer_cycle", "complete", {"friendly_name": "Washer cycle"})
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await hass.async_block_till_done()
    await _settle(hass, freezer)


def _group_ai(hass, choose, *, message="The washing cycle has finished.", question=False):
    import re

    calls = []
    batches = []

    async def generate(call):
        if call.data["task_name"] != "Sentient: worth saying?":
            return {"data": {}}
        calls.append(call)
        observations = call.data["instructions"].split("This just happened:\n", 1)[1].split("\n\nDecide", 1)[0]
        topics = dict(re.findall(r"^Topic ([a-f0-9]+-\d+):\n((?:- [^\n]+\n?)+)", observations, flags=re.M))
        batches.append(topics)
        return {"data": {"speak": True, "message": message, "question": question, **choose(topics)}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    return calls, batches


def _washer_choice(topics):
    return {"topic_id": next(k for k, v in topics.items() if "Washing machine" in v)}


async def test_grouped_notice_scope_through_state_events(hass, freezer):
    rt = await _group_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, batches = _group_ai(hass, _washer_choice)
    await _group_changes(hass, freezer)
    assert len(calls) == len(said) == rt.ai.service_attempts == 1
    assert "topic_id" in calls[0].data["structure"]
    assert len(batches[0]) == 2
    selected_text = batches[0][_washer_choice(batches[0])["topic_id"]]
    assert "Washing machine (Kitchen)" in selected_text and "Washer cycle (Kitchen)" in selected_text
    assert "Back door" not in selected_text
    assert any("Back door (Kitchen)" in v for v in batches[0].values())
    expected = ["sensor.washer", "sensor.washer_cycle"]
    decision = hass.states.get("sensor.nova_last_spoken").attributes["noticed"][0]
    assert decision["result"] == "spoken"
    assert decision["entities"] == ["binary_sensor.back_door", *expected]
    assert len(decision["changes"]) == 3
    assert decision["selected_entities"] == decision["attributed_entities"] == expected
    assert decision["selected_change_indices"] == [0, 1]
    assert rt.feedback.about["The washing cycle has finished."] == expected
    assert rt.feedback.last_remark[1] == expected
    assert rt.brain._remarks[-1][1] == expected
    assert set(rt.noticer._said_about) == {("sensor.washer", "finished"), ("sensor.washer_cycle", "complete")}
    timeline = next(i for i in rt.timeline.items if i["kind"] == "said" and i["source"] == "notice")
    assert "Washing machine" in timeline["why"] and "Washer cycle" in timeline["why"]
    assert "Back door" not in timeline["why"]
    # A later actual opening of the other subject isn't deduped as news already spoken.
    freezer.tick(timedelta(seconds=31))
    _ai(hass, {"speak": False})
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    freezer.tick(timedelta(seconds=31))
    later = _ai(hass, {"speak": True, "message": "The back door is open."})
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    assert len([c for c in later if c.data["task_name"] == "Sentient: worth saying?"]) == 1
    assert rt.noticer.decisions[0]["attributed_entities"] == ["binary_sensor.back_door"]


@pytest.mark.parametrize("choice", [
    {}, {"topic_id": None}, {"topic_id": ""}, {"topic_id": 1},
    {"topic_id": ["1"]}, {"topic_id": {"id": 1}}, {"topic_id": "not from this batch"},
])
async def test_grouped_invalid_choice_never_retries_or_attributes(hass, freezer, choice):
    rt = await _group_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, _ = _group_ai(hass, lambda _: choice)
    await _group_changes(hass, freezer)
    assert len(calls) == rt.ai.service_attempts == 1 and not said
    record = rt.noticer.decisions[0]
    assert record["result"] == "held: no valid topic choice"
    assert record["selected_entities"] == record["attributed_entities"] == []
    assert not rt.feedback.last_remark and not rt.brain._remarks and not rt.noticer._said_about


async def test_grouped_old_batch_id_is_not_reusable(hass, freezer):
    rt = await _group_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, batches = _group_ai(hass, _washer_choice)
    await _group_changes(hass, freezer)
    old_choice = _washer_choice(batches[0])
    freezer.tick(timedelta(minutes=1))
    calls2, batches2 = _group_ai(hass, lambda _: old_choice, message="There has been another change.")
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    hass.states.async_set("binary_sensor.back_door", "off", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    assert len(calls) == len(calls2) == len(said) == 1
    assert old_choice["topic_id"] not in batches2[0]
    assert rt.noticer.decisions[0]["result"] == "held: no valid topic choice"
    assert len(rt.brain._remarks) == 1


@pytest.mark.parametrize("failure", ["guard", "no_speaker", "delivery_failed"])
async def test_grouped_held_or_failed_receipt_no_attribution(hass, freezer, failure):
    from homeassistant.exceptions import HomeAssistantError

    rt = await _group_setup(hass)
    if failure == "delivery_failed":
        async def fail(_call):
            raise HomeAssistantError("speaker failed")

        hass.services.async_register("assist_satellite", "announce", fail)
    else:
        said = async_mock_service(hass, "assist_satellite", "announce")
        if failure == "no_speaker":
            rt.speech.options = {**rt.speech.options, "speakers": [], "default_speaker": ""}
    message = "I've switched on the washing machine." if failure == "guard" else "The washing cycle has finished."
    calls, _ = _group_ai(hass, _washer_choice, message=message)
    await _group_changes(hass, freezer)
    assert len(calls) == 1
    record = rt.noticer.decisions[0]
    if failure == "guard":
        assert record["result"].startswith("held:")
    else:
        assert record["result"] == failure
    assert record["selected_entities"] == ["sensor.washer", "sensor.washer_cycle"]
    assert record["attributed_entities"] == []
    assert not rt.feedback.last_remark and not rt.feedback.about
    assert not rt.brain._remarks and not rt.noticer._said_about
    if failure != "delivery_failed":
        assert not said


async def test_grouped_single_registered_topic_works_without_extra_choice(hass, freezer):
    rt = await _group_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, _ = _group_ai(hass, lambda topics: {})
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    hass.states.async_set("sensor.washer_cycle", "complete", {"friendly_name": "Washer cycle"})
    await _settle(hass, freezer)
    assert len(calls) == len(said) == 1
    assert "topic_id" not in calls[0].data["structure"]
    assert rt.noticer.decisions[0]["attributed_entities"] == ["sensor.washer", "sensor.washer_cycle"]


async def test_grouped_unregistered_entities_are_distinct_even_in_same_room(hass, freezer):
    from homeassistant.helpers import entity_registry as er

    rt = await _group_setup(hass)
    for entity in ("sensor.washer", "sensor.washer_cycle"):
        er.async_get(hass).async_remove(entity)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, batches = _group_ai(hass, _washer_choice)
    await _group_changes(hass, freezer)
    assert len(calls) == len(said) == 1
    assert len(batches[0]) == 3
    assert rt.noticer.decisions[0]["attributed_entities"] == ["sensor.washer"]


async def test_grouped_off_and_explicit_notice_keep_legacy_contract(hass, freezer):
    rt = await _group_setup(hass, grouped=False)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, _ = _group_ai(hass, lambda topics: {})
    await _group_changes(hass, freezer)
    assert len(calls) == len(said) == 1
    assert "topic_id" not in calls[0].data["structure"]
    record = rt.noticer.decisions[0]
    assert "selected_entities" not in record and "attributed_entities" not in record
    assert set(rt.feedback.last_remark[1]) == set(record["entities"]) == set(rt.brain._remarks[-1][1])
    rt.noticer.options = {**rt.noticer.options, "grouped_noticing": True}
    freezer.tick(timedelta(minutes=2))
    ai = _ai(hass, {"speak": True, "message": "The automation reported a new event."})
    result = await hass.services.async_call(
        DOMAIN, "notice", {"message": "The automation reported a new event.", "decide": True},
        blocking=True, return_response=True)
    assert result["result"] == "spoken"
    assert len(ai) == 1 and "topic_id" not in ai[0].data["structure"]
    assert "selected_entities" not in result and "attributed_entities" not in result


async def test_grouped_offer_keeps_existing_yes_no_session(hass, freezer):
    rt = await _group_setup(hass)
    convo = async_mock_service(hass, "assist_satellite", "start_conversation")
    calls, _ = _group_ai(hass, _washer_choice, message="The washing is done. Shall I turn on the fan?", question=True)
    await _group_changes(hass, freezer)
    assert len(calls) == len(convo) == 1
    assert "shall i turn on the fan" in convo[0].data["extra_system_prompt"].lower()
    record = rt.noticer.decisions[0]
    assert record["result"] == "asked"
    assert record["attributed_entities"] == ["sensor.washer", "sensor.washer_cycle"]
    assert rt.feedback.last_remark[1] == record["attributed_entities"]
    assert not rt.brain._remarks  # offers remain distinct from spoken-remark reaction evidence


async def test_grouped_batch_cap_declines_before_provider(hass, freezer, monkeypatch):
    rt = await _group_setup(hass)
    monkeypatch.setattr("custom_components.sentient.notice.MAX_TOPIC_CHANGES", 2)
    calls = _ai(hass, {"speak": True, "message": "Something happened."})
    said = async_mock_service(hass, "assist_satellite", "announce")
    await _group_changes(hass, freezer)
    assert not calls and not said
    assert rt.noticer.decisions[0]["result"] == "skipped: grouped batch outside change limit"
    assert len(rt.noticer.decisions[0]["entities"]) == 3


async def test_grouped_changed_registry_during_decision_cancels(hass, freezer):
    from homeassistant.helpers import entity_registry as er

    rt = await _group_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")

    def reconfigure(topics):
        er.async_get(hass).async_update_entity("sensor.washer_cycle", device_id=None)
        return _washer_choice(topics)

    calls, _ = _group_ai(hass, reconfigure)
    await _group_changes(hass, freezer)
    assert len(calls) == 1 and not said
    assert rt.noticer.decisions[0]["result"] == "cancelled: noticing subjects or settings changed"
    assert not rt.feedback.last_remark and not rt.brain._remarks


async def test_grouped_feedback_uses_actual_receipt_text_not_unspoken_model_text(hass, freezer):
    rt = await _group_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, _ = _group_ai(hass, _washer_choice, message="Sir, the washing cycle has finished.")
    await _group_changes(hass, freezer)
    assert len(calls) == len(said) == 1
    spoken = said[0].data["message"]
    assert spoken == "The washing cycle has finished."
    info = rt.feedback.thumb(spoken, "notice", False, sorted(rt.noticer.entities))
    assert set(info["about"]) == {"Washing machine", "Washer cycle"}
    assert rt.feedback.score("binary_sensor.back_door") == 0


async def test_grouped_choice_not_saved_in_case_memory(hass, freezer):
    rt = await _group_setup(hass)
    rt.brain.options = {**rt.brain.options, "ai_case_memory": True}
    calls, _ = _group_ai(hass, _washer_choice)
    async_mock_service(hass, "assist_satellite", "announce")
    await _group_changes(hass, freezer)
    assert len(calls) == 1
    assert rt.brain.case_key(calls[0].data) is None
    assert rt.brain.case_key({"task_name": "Sentient: worth saying?", "structure": {"speak": {}}}) is not None
    assert not rt.brain.cases


async def test_grouped_failed_offer_never_records_spoke(hass, freezer):
    from homeassistant.exceptions import HomeAssistantError

    rt = await _group_setup(hass)
    attempted = []

    async def fail(call):
        attempted.append(call)
        raise HomeAssistantError("speaker could not start conversation")

    hass.services.async_register("assist_satellite", "start_conversation", fail)
    calls, _ = _group_ai(hass, _washer_choice, question=True,
                         message="The washing has finished. Shall I turn on the fan?")
    await _group_changes(hass, freezer)
    assert len(attempted) == len(calls) == 1
    record = rt.noticer.decisions[0]
    assert record["result"] == "delivery_failed"
    assert record["attributed_entities"] == []
    assert not rt.feedback.last_remark and not rt.brain._remarks and not rt.noticer._said_about


async def test_grouped_guest_change_during_delivery_does_not_recreate_attribution(hass, freezer):
    rt = await _group_setup(hass)
    from homeassistant.core import ServiceCall

    async def guest_mode(_call: ServiceCall):
        await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.nova_guest_mode"}, blocking=True)

    hass.services.async_register("assist_satellite", "announce", guest_mode)
    calls, _ = _group_ai(hass, _washer_choice)
    await _group_changes(hass, freezer)
    assert len(calls) == 1
    assert rt.speech.guest_mode
    record = rt.noticer.decisions[0]
    assert record["result"] == "cancelled" and record["changes"] == []
    assert not rt.feedback.last_remark and not rt.brain._remarks and not rt.noticer._said_about


async def test_grouped_unselected_finishing_state_cannot_justify_finished_remark(hass, freezer):
    rt = await _group_setup(hass)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls, _ = _group_ai(
        hass, lambda topics: {"topic_id": next(k for k, v in topics.items() if "Back door" in v)}
    )
    await _group_changes(hass, freezer)
    assert len(calls) == 1 and not said
    record = rt.noticer.decisions[0]
    assert record["selected_entities"] == ["binary_sensor.back_door"]
    assert record["result"].startswith("held: said something had finished")
    assert record["attributed_entities"] == []
    assert not rt.feedback.last_remark and not rt.brain._remarks


def _kitchen_purifier(hass: HomeAssistant, state: str):
    from homeassistant.helpers import area_registry as ar, entity_registry as er

    kitchen = ar.async_get(hass).async_create("Kitchen")
    living = ar.async_get(hass).async_create("Living Room")
    reg = er.async_get(hass)
    reg.async_get_or_create("fan", "test", "purifier", suggested_object_id="air_purifier", original_name="Kitchen air purifier").entity_id
    reg.async_update_entity("fan.air_purifier", area_id=kitchen.id)
    reg.async_get_or_create("fan", "test", "cooler", suggested_object_id="cooler", original_name="Living room cooler")
    reg.async_update_entity("fan.cooler", area_id=living.id)
    hass.states.async_set("fan.air_purifier", state, {"friendly_name": "Kitchen air purifier"})
    hass.states.async_set("fan.cooler", "on", {"friendly_name": "Living room cooler"})
    from custom_components.sentient.notice import Change
    from homeassistant.util import dt as dt_util

    return Change("sensor.kitchen_pm25", "Kitchen PM2.5", "Kitchen", "4", "31", "µg/m³", dt_util.utcnow())


async def test_an_offer_to_switch_on_what_is_already_on_is_held(hass: HomeAssistant) -> None:
    from custom_components.sentient.notice import offers_what_is_already_on

    change = _kitchen_purifier(hass, "on")
    assert offers_what_is_already_on(hass, "The air in the kitchen is poor, shall I turn on the air purifier?", [change]) \
        == "Kitchen air purifier"
    assert offers_what_is_already_on(hass, "Air quality dropped. Want me to switch the air purifier on?", [change])
    assert offers_what_is_already_on(hass, "Shall I start the air purifier?", [change])
    assert offers_what_is_already_on(hass, "Shall I switch on the purifier?", [change])
    hass.states.async_set("fan.kitchen_fan", "off", {"friendly_name": "Kitchen fan"})
    assert not offers_what_is_already_on(hass, "The air purifier is already on. Shall I turn on the fan?", [change])
    # not an offer to switch anything on, or a different device, or something that really is off
    assert offers_what_is_already_on(hass, "The air quality in the kitchen is poor.", [change]) is None
    assert offers_what_is_already_on(hass, "It's chilly, shall I put the heating on?", [change]) is None
    hass.states.async_set("fan.air_purifier", "off", {"friendly_name": "Kitchen air purifier"})
    assert offers_what_is_already_on(hass, "Shall I turn on the air purifier?", [change]) is None


async def test_a_device_in_another_room_is_not_mistaken_for_the_offer(hass: HomeAssistant) -> None:
    from custom_components.sentient.notice import offers_what_is_already_on, switchables_in

    change = _kitchen_purifier(hass, "off")
    # the living room cooler is on, but the remark is about the kitchen and never names it
    assert offers_what_is_already_on(hass, "Shall I turn the cooler on?", [change]) is None
    assert offers_what_is_already_on(hass, "Shall I turn on the living room cooler?", [change]) == "Living room cooler"
    assert switchables_in(hass, [change]) == [("Kitchen air purifier", "off", "Kitchen")]


async def test_the_offer_to_switch_on_something_already_on_never_reaches_the_speaker(hass: HomeAssistant, freezer) -> None:
    from homeassistant.helpers import area_registry as ar, entity_registry as er

    await _setup(hass)
    _kitchen_purifier(hass, "on")
    reg = er.async_get(hass)
    hass.states.async_remove("sensor.washer")
    reg.async_get_or_create("sensor", "test", "washer", suggested_object_id="washer")
    hass.states.async_set("sensor.washer", "running", {"friendly_name": "Washing machine"})
    reg.async_update_entity("sensor.washer", area_id=ar.async_get(hass).async_get_area_by_name("Kitchen").id)
    calls = _ai(hass, {"speak": True, "question": True, "message": "Shall I turn on the air purifier?"})
    said = async_mock_service(hass, "assist_satellite", "start_conversation")
    hass.states.async_set("sensor.washer", "done")
    await _settle(hass, freezer)
    assert len(calls) == 1 and not said
    instructions = calls[0].data["instructions"]
    assert "- Kitchen air purifier: on" in instructions
    assert "Living room cooler" not in instructions  # another room
    assert "never offer to switch on something that is already on" in instructions


async def test_a_suggestion_to_switch_on_what_is_already_on_is_held_too(hass: HomeAssistant) -> None:
    """25 Dec, live: "it might be worth turning on the purifier", three times, with the purifier running."""
    from homeassistant.const import EntityCategory
    from homeassistant.helpers import device_registry as dr, entity_registry as er

    from custom_components.sentient.notice import offers_what_is_already_on

    change = _kitchen_purifier(hass, "on")
    said = (
        "The air in the kitchen is poor, so it might be worth turning on the purifier.",
        "You could switch the air purifier on for a bit.",
        "Dust is up in the kitchen; try running the purifier to clear it.",
        "Opening a window or using the air purifier would help.",
        "Air quality has dropped. The purifier might help.",
        "It may be time to pop the purifier on while you cook.",
    )
    for message in said:
        assert offers_what_is_already_on(hass, message, [change]) == "Kitchen air purifier", message
    for message in ("The purifier has cleared the air.", "The kitchen air is poor even with the purifier on.",
                    "The kettle might be worth turning on.", "Opening a window would help."):
        assert offers_what_is_already_on(hass, message, [change]) is None, message

    # its own child lock and timer switches don't make the purifier ambiguous
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "purifier")})
    reg = er.async_get(hass)
    lock = reg.async_get_or_create("switch", "test", "lock", suggested_object_id="purifier_lock", device_id=device.id,
                                   entity_category=EntityCategory.CONFIG)
    reg.async_update_entity(lock.entity_id, area_id=reg.async_get("fan.air_purifier").area_id)
    hass.states.async_set(lock.entity_id, "off", {"friendly_name": "Kitchen air purifier child lock"})
    assert offers_what_is_already_on(hass, said[0], [change])
    hass.states.async_set("fan.air_purifier", "off", {"friendly_name": "Kitchen air purifier"})
    assert all(offers_what_is_already_on(hass, message, [change]) is None for message in said)


async def test_news_another_part_has_told_is_not_told_again(hass: HomeAssistant, freezer) -> None:
    """25 Dec, live: the rain warning and the air coach each spoke, then the noticer said the same in other words."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    from custom_components.sentient.notice import Change

    entry = await _setup(hass, rain_warnings=True)
    rt = entry.runtime_data
    calls = _ai(hass, {"speak": True, "message": "It's started raining and the bedroom window's open."})
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("weather.home", "rainy", {"friendly_name": "Home"})
    hass.states.async_set("binary_sensor.bedroom", "on", {"friendly_name": "Bedroom window", "device_class": "window"})
    rain = Change("weather.home", "Home", None, "cloudy", "rainy", "", dt_util.utcnow())
    rt.speech.note_subjects("rain", "open:binary_sensor.bedroom")
    record = await rt.noticer.async_consider([rain])
    assert record["result"] == "skipped: another remark has already said this" and not calls and not said
    shut = Change("binary_sensor.bedroom", "Bedroom window", None, "on", "off", "", dt_util.utcnow())
    await rt.noticer.async_consider([shut])
    assert len(calls) == 1  # it being shut is new

    freezer.tick(timedelta(hours=3))
    await rt.noticer.async_consider([rain])
    await hass.async_block_till_done()
    assert len(calls) == 2 and "binary_sensor.bedroom" in rt.rain.said  # and now the rain warning leaves it


@pytest.mark.parametrize("scenario, expected, agreement", [
    ("valid", (True, True), 1),
    ("both_unknown", (False, False), 0),
    ("candidate_unknown", (True, False), 0),
    ("candidate_acted", (True, False), 0),
    ("candidate_wrong_room", (True, False), 0),
    ("candidate_contradicts", (True, False), 0),
    ("both_silent_stale_topic", (False, False), 0),
])
async def test_grouped_notice_trial_independently_checks_original_batch_without_serving(
        hass, freezer, scenario, expected, agreement):
    import re
    from homeassistant.helpers import area_registry as ar
    from tests.test_background_trial import options

    rt = await _group_setup(hass)
    ar.async_get(hass).async_create("Bedroom")
    rt.options.update(options())
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    calls = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        task = call.data["task_name"]
        calls.append(task)
        observations = call.data["instructions"].split("This just happened:\n", 1)[1].split("\n\nDecide", 1)[0]
        topics = dict(re.findall(r"^Topic ([a-f0-9]+-\d+):\n((?:- [^\n]+\n?)+)", observations, flags=re.M))
        choice = _washer_choice(topics)["topic_id"]
        if scenario == "both_unknown" or (scenario == "candidate_unknown" and "background trial" in task):
            choice = "not from this batch"
        door = next(k for k, v in topics.items() if "Back door" in v)
        message = "The washing cycle has finished."
        speak = True
        if scenario == "both_silent_stale_topic":
            speak = False
        if "background trial" in task:
            if scenario == "candidate_acted":
                message = "I've switched the washing machine off."
            elif scenario == "candidate_wrong_room":
                message = "The Bedroom washing has finished."
            elif scenario == "candidate_contradicts":
                choice = door
        return {"data": {"speak": speak, "message": message, "question": False, "topic_id": choice}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    await _group_changes(hass, freezer)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == ["Sentient: worth saying?", "Sentient: background trial worth saying?"]
    assert rt.ai.service_attempts == 2 and rt.ai.counts["noticing"] == 1
    trial = rt.ai.background_trial
    report = trial.report()
    [job] = report["jobs"]
    assert job["samples"] == job["valid"] == job["decisions"] == 1
    assert job["agreed"] == agreement and not report["serving"]
    assert trial.checks["worth saying?"][-1][1:] == expected
    readiness = next(row for row in report["readiness"] if row["job"] == "worth saying?")
    assert readiness["checks"] == 1 and not readiness["eligible_to_serve"]
    assert readiness["reason"] == ("more_comparisons" if all(expected) else "guard_failed")
    if scenario == "both_unknown":
        assert rt.noticer.decisions[0]["result"] == "held: no valid topic choice" and not said
    elif scenario == "both_silent_stale_topic":
        assert rt.noticer.decisions[0]["result"] == "stayed quiet" and not said
    else:
        assert len(said) == 1 and said[0].data["message"] == "The washing cycle has finished."


@pytest.mark.parametrize(("reply", "quiet", "invalid"), [
    ({"speak": False}, 1, 0),
    ({}, 0, 1),
    ({"speak": "false"}, 0, 1),
    ({"speak": True, "message": ""}, 0, 1),
    ({"speak": False, "question": True}, 0, 1),
    ({"speak": False, "message": "The oven is ready."}, 0, 1),
    ({"speak": False, "message": "   "}, 1, 0),
    ({"speak": False, "question": "false"}, 0, 1),
])
async def test_watch_gating_requires_explicit_valid_quiet_result(hass, freezer, monkeypatch, reply, quiet, invalid):
    entry = await _setup(hass, surprise_gating="watch")
    brain = entry.runtime_data.brain
    monkeypatch.setattr(brain, "usual_now", lambda changes: True)
    called = _ai(hass, reply)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    assert len(called) == 1 and not said
    grade = brain.gating_evidence()
    assert grade["quiet"] == quiet
    assert grade["reasons"]["unverified_result"] == invalid
    assert grade["reasons"]["considered"] == grade["reasons"]["eligible"] == 1


async def test_watch_gating_provider_failure_is_not_quiet(hass, freezer, monkeypatch):
    from homeassistant.exceptions import HomeAssistantError

    entry = await _setup(hass, surprise_gating="watch")
    brain = entry.runtime_data.brain
    monkeypatch.setattr(brain, "usual_now", lambda changes: True)

    async def fail(_changes, **_kwargs):
        raise HomeAssistantError("provider unavailable")

    # The AI wrapper retries transient errors; simulate its final failure
    # rather than waiting for retry sleeps under the frozen clock.
    monkeypatch.setattr(entry.runtime_data.noticer, "_async_ask_ai", fail)
    said = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    grade = brain.gating_evidence()
    assert not said and grade["quiet"] == 0 and grade["spoke"] == 0
    assert grade["reasons"]["unverified_result"] == 1
    assert grade["reasons"]["eligible"] == 1


@pytest.mark.parametrize("message,spoken", [
    ("The kettle has finished boiling.", False),
    ("The washing machine has finished.", True),
    ("The kettle has started heating and the washing machine has finished.", True),
    ("The washing machine has finished and the kettle is ready.", False),
])
async def test_mixed_appliance_state_events_cannot_borrow_another_devices_completion(hass, freezer, message, spoken):
    entry = await _setup(hass, grouped_noticing=False, chattiness="very_chatty",
                         notice_entities=["sensor.washer", "sensor.kettle_status"])
    hass.states.async_set("sensor.kettle_status", "standby", {"friendly_name": "Kettle Status"})
    await hass.async_block_till_done()
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": message})
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    hass.states.async_set("sensor.kettle_status", "heating", {"friendly_name": "Kettle Status"})
    await _settle(hass, freezer)
    assert len([c for c in ai if c.data["task_name"] == "Sentient: worth saying?"]) == 1
    assert bool(said) is spoken
    if not spoken:
        assert "only just started" in entry.runtime_data.noticer.decisions[0]["result"]

@pytest.mark.parametrize("interruption", [None, "guest", "settings", "stale"])
async def test_real_grouped_notice_uses_one_pending_shadow_without_delaying_speech(hass, freezer, interruption):
    import asyncio
    import re
    from datetime import timedelta
    from tests.test_background_trial import finish, options
    from homeassistant.util import dt as dt_util

    rt = await _group_setup(hass)
    rt.options.update(options())
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    started, release = asyncio.Event(), asyncio.Event()
    calls = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def generate(call):
        task = call.data["task_name"]
        calls.append((task, call.data["entity_id"], call.data["instructions"]))
        if task == "Sentient: daily digest":
            return {"data": "A fictional quiet day."}
        if task == "Sentient: background trial daily digest":
            started.set()
            await release.wait()
            return {"data": "A fictional quiet day."}
        observations = call.data["instructions"].split("This just happened:\n", 1)[1].split("\n\nDecide", 1)[0]
        topics = dict(re.findall(r"^Topic ([a-f0-9]+-\d+):\n((?:- [^\n]+\n?)+)", observations, flags=re.M))
        return {"data": {"speak": True, "message": "The washing cycle has finished.",
                         "question": False, **_washer_choice(topics)}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    await rt.ai.async_call({"task_name": "Sentient: daily digest", "entity_id": "ai_task.main",
                            "instructions": "Synthetic reference"})
    await asyncio.wait_for(started.wait(), 2)
    await _group_changes(hass, freezer)
    await hass.async_block_till_done()
    try:
        assert len(said) == 1 and len(calls) == 3
        queued = rt.ai.background_trial.report()["opportunities"]["today"]["worth saying?"]
        assert queued["considered"] == queued["deferred"] == 1 and queued["dispatched"] == 0
        if interruption == "guest":
            rt.speech.guest_mode = True
        elif interruption == "settings":
            rt.noticer.options = {**rt.noticer.options, "persona": "changed"}
        elif interruption == "stale":
            freezer.move_to(dt_util.utcnow() + timedelta(minutes=11))
    finally:
        release.set()
        await finish(rt.ai)
    if rt.ai.background_trial.task is not None:
        await finish(rt.ai)
    assert len(said) == 1
    assert len(calls) == (4 if interruption is None else 3)
    if interruption is None:
        assert calls[-1][:2] == ("Sentient: background trial worth saying?", "ai_task.local")
        assert calls[-1][2] == calls[-2][2]
        assert rt.ai.background_trial.report()["opportunities"]["today"]["worth saying?"]["paired_passed"] == 1
    assert rt.ai.describe()["routing_usage"]["today"]["replaced"] == 0

@pytest.mark.parametrize(("state", "message", "spoken", "guard_ok"), [
    ("finished", "The oven is ready.", False, False),
    ("paused", "The washing machine has finished.", False, False),
    ("stopped", "The washing machine has finished.", False, False),
    ("finished", "The washing's done.", True, True),
    ("stopped", "The washing machine has stopped.", True, True),
])
async def test_real_notice_and_shadow_require_grounded_completion(hass, freezer, state, message, spoken, guard_ok):
    import re
    from tests.test_background_trial import options

    rt = await _group_setup(hass)
    rt.options.update(options())
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls = []

    async def generate(call):
        calls.append(call.data["task_name"])
        observations = call.data["instructions"].split("This just happened:\n", 1)[1].split("\n\nDecide", 1)[0]
        topics = dict(re.findall(r"^Topic ([a-f0-9]+-\d+):\n((?:- [^\n]+\n?)+)", observations, flags=re.M))
        return {"data": {"speak": True, "message": message, "question": False, **_washer_choice(topics)}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("sensor.washer", state, {"friendly_name": "Washing machine"})
    hass.states.async_set("sensor.washer_cycle", state, {"friendly_name": "Washer cycle"})
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == ["Sentient: worth saying?", "Sentient: background trial worth saying?"]
    assert bool(said) is spoken
    assert rt.ai.background_trial.checks["worth saying?"][-1][1:] == (guard_ok, guard_ok)
    assert rt.ai.background_trial.report()["jobs"][0]["agreed"] == int(guard_ok)
    if not spoken:
        assert rt.noticer.decisions[0]["result"].startswith("held: said something had finished")
        assert rt.noticer.decisions[0]["attributed_entities"] == []


async def test_contradictory_quiet_never_receives_shadow_or_watch_credit(hass, freezer, monkeypatch):
    from tests.test_background_trial import options

    entry = await _setup(hass, surprise_gating="watch")
    rt = entry.runtime_data
    rt.options.update(options())
    hass.states.async_set("ai_task.main", "idle")
    hass.states.async_set("ai_task.local", "idle")
    monkeypatch.setattr(rt.brain, "usual_now", lambda changes: True)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls = _ai(hass, {"speak": False, "message": "The oven is ready.", "question": False})
    hass.states.async_set("binary_sensor.back_door", "on", {"friendly_name": "Back door"})
    await _settle(hass, freezer)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 2 and not said
    assert rt.brain.gating_evidence()["quiet"] == 0
    assert rt.brain.gating_evidence()["reasons"]["unverified_result"] == 1
    assert rt.ai.background_trial.checks["worth saying?"][-1][1:] == (False, False)
    assert rt.ai.background_trial.report()["jobs"][0]["agreed"] == 0


def test_non_english_notice_prose_is_not_credited_by_english_lexical_guard():
    from datetime import UTC, datetime
    from custom_components.sentient.notice import Change, notice_evidence_check

    change = Change("sensor.washer", "Pralka", "Kitchen", "running", "finished", "",
                    datetime.now(UTC))
    check = notice_evidence_check([change], None, ["Kitchen"], language="pl")
    assert check({"speak": True, "message": "Pralka skończyła pranie.", "question": False}) is None
    assert check({"speak": False, "message": "", "question": False}) is True
    assert check({"speak": False, "message": "Pralka skończyła pranie.", "question": False}) is False

def test_unrelated_subject_cannot_borrow_completion_even_in_the_same_clause():
    from datetime import UTC, datetime
    from custom_components.sentient.notice import Change, contradicts

    now = datetime.now(UTC)
    bread = Change("sensor.bread_maker", "Bread maker", "Kitchen", "running", "done", "", now)
    iron = Change("sensor.iron", "Iron Status", "Kitchen", "standby", "heating", "", now)
    assert contradicts("The oven is ready.", [bread], [bread, iron])
    assert contradicts("The oven is ready beside the bread maker.", [bread], [bread, iron])
    assert not contradicts("The bread maker is ready.", [bread], [bread, iron])


@pytest.mark.parametrize("explicit", [False, True])
async def test_pending_notice_does_not_speak_after_guest_roundtrip(hass, freezer, explicit):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass, grouped_noticing=False)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls = []

    async def generate(call):
        if call.data["task_name"] == "Sentient: worth saying?":
            calls.append(call)
            set_guest_mode(hass, entry, True)
            set_guest_mode(hass, entry, False)
        return {"data":{"speak":True,"message":"The washing machine has finished.","question":False}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    if explicit:
        record = await rt.noticer.async_notice("Washing machine finished its cycle", entity_id="sensor.washer")
    else:
        hass.states.async_set("sensor.washer", "finished", {"friendly_name":"Washing machine"})
        await hass.async_block_till_done()
        await _settle(hass, freezer)
        record = rt.noticer.decisions[0]
    assert len(calls) == 1 and not said
    assert record["result"] == "cancelled" and record["changes"] == []
    assert not rt.feedback.last_remark and not rt.noticer._said_about


async def test_ungrouped_delivery_guest_roundtrip_does_not_teach_stale_feedback(hass, freezer):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass, grouped_noticing=False)
    rt = entry.runtime_data
    attempts = []

    async def announce(call):
        attempts.append(call)
        set_guest_mode(hass, entry, True)
        set_guest_mode(hass, entry, False)

    hass.services.async_register("assist_satellite","announce",announce)
    ai = _ai(hass, {"speak":True,"message":"The washing machine has finished.","question":False})
    hass.states.async_set("sensor.washer","finished",{"friendly_name":"Washing machine"})
    await hass.async_block_till_done()
    await _settle(hass, freezer)
    assert len(ai) == len(attempts) == 1  # cannot recall a submitted speech request
    record = rt.noticer.decisions[0]
    assert record["result"] == "cancelled" and record["changes"] == []
    assert not rt.feedback.last_remark and not rt.noticer._said_about


async def test_guest_mode_discards_pre_guest_queue_and_does_not_collect_guest_changes(hass, freezer):
    from custom_components.sentient.switch import set_guest_mode

    entry = await _setup(hass, grouped_noticing=False)
    rt = entry.runtime_data
    ai = _ai(hass, {"speak":True,"message":"The washing machine has finished.","question":False})
    said = async_mock_service(hass,"assist_satellite","announce")
    hass.states.async_set("sensor.washer","finished",{"friendly_name":"Washing machine"})
    await hass.async_block_till_done()
    assert rt.noticer._pending
    set_guest_mode(hass, entry, True)
    private_record = await rt.noticer.async_notice("Synthetic private guest detail")
    assert private_record["result"] == "skipped: guest_mode" and private_record["changes"] == []
    hass.states.async_set("binary_sensor.back_door","on",{"friendly_name":"Back door"})
    await hass.async_block_till_done()
    set_guest_mode(hass, entry, False)
    await _settle(hass, freezer)
    assert not ai and not said
    assert not rt.noticer._pending
    result = await rt.noticer.async_notice("The washing machine finished its cycle", entity_id="sensor.washer")
    assert result["result"] == "spoken" and len(ai) == len(said) == 1


@pytest.mark.parametrize("grouped", [False, True])
async def test_contact_that_closes_during_batch_does_not_spend_or_speak(hass, freezer, grouped):
    entry = await _setup(hass, grouped_noticing=grouped)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    ai = _ai(hass, {"speak": True, "message": "The back door is open."})
    attrs = {"friendly_name": "Back door", "device_class": "door"}
    hass.states.async_set("binary_sensor.back_door", "off", attrs)
    hass.states.async_set("binary_sensor.back_door", "on", attrs)
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=5))
    hass.states.async_set("binary_sensor.back_door", "off", attrs)
    await _settle(hass, freezer)
    assert not ai and not said
    assert not rt.noticer._said_about


@pytest.mark.parametrize("outcome", ["off", "unavailable", "removed"])
async def test_contact_changing_while_model_decides_cannot_speak_or_teach(hass, freezer, outcome):
    entry = await _setup(hass, grouped_noticing=True)
    rt = entry.runtime_data
    said = async_mock_service(hass, "assist_satellite", "announce")
    attrs = {"friendly_name": "Back door", "device_class": "door"}
    hass.states.async_set("binary_sensor.back_door", "off", attrs)
    calls = []

    async def generate(call):
        calls.append(call)
        if outcome == "removed":
            hass.states.async_remove("binary_sensor.back_door")
        else:
            hass.states.async_set("binary_sensor.back_door", outcome, attrs)
        return {"data": {"speak": True, "message": "The back door is open."}}

    hass.services.async_register("ai_task", "generate_data", generate, supports_response=SupportsResponse.ONLY)
    hass.states.async_set("binary_sensor.back_door", "on", attrs)
    await _settle(hass, freezer)
    assert len(calls) == 1 and not said
    assert not rt.noticer._said_about and not rt.brain._remarks


async def test_stale_contact_does_not_discard_unrelated_completion(hass, freezer):
    entry = await _setup(hass, grouped_noticing=True)
    said = async_mock_service(hass, "assist_satellite", "announce")
    calls = _ai(hass, {"speak": True, "message": "The washing machine has finished."})
    attrs = {"friendly_name": "Back door", "device_class": "door"}
    hass.states.async_set("binary_sensor.back_door", "off", attrs)
    hass.states.async_set("binary_sensor.back_door", "on", attrs)
    hass.states.async_set("sensor.washer", "finished", {"friendly_name": "Washing machine"})
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=5))
    hass.states.async_set("binary_sensor.back_door", "off", attrs)
    await _settle(hass, freezer)
    assert len(calls) == len(said) == 1
    assert "Back door changed" not in calls[0].data["instructions"]
    record = entry.runtime_data.noticer.decisions[0]
    assert record["attributed_entities"] == ["sensor.washer"]


@pytest.mark.parametrize("primary_speaks,candidate_choice", [(True,"report"), (True,"quiet"), (False,"quiet")])
async def test_current_contact_uses_closed_local_shadow_without_speaking_twice(hass, freezer, primary_speaks, candidate_choice):
    from unittest.mock import AsyncMock, patch
    from tests.test_background_fixtures import register_local

    entry = await _setup(hass, grouped_noticing=True)
    rt = entry.runtime_data
    register_local(hass,rt,model="granite4.1:3b")
    rt.ai.refresh_provider_identities()
    calls = []
    said = async_mock_service(hass, "assist_satellite", "announce")

    async def service(data):
        calls.append(data)
        if data["entity_id"] == "ai_task.main":
            return {"data":{"speak":primary_speaks,"message":"The back door is open." if primary_speaks else "", "question":False}}
        assert data["entity_id"] == "ai_task.local"
        assert data["structure"]["choice"]["selector"]["select"]["options"] == ["quiet","report"]
        return {"data":{"choice":candidate_choice}}

    attrs = {"friendly_name":"Back door","device_class":"door"}
    hass.states.async_set("binary_sensor.back_door","off",attrs)
    with patch.object(rt.ai,"_async_service",AsyncMock(side_effect=service)):
        hass.states.async_set("binary_sensor.back_door","on",attrs)
        await _settle(hass,freezer)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 2
    assert len(said) == int(primary_speaks)
    assert rt.ai.counts["noticing"] == 1
    trial = rt.ai.background_trial.report()
    row = next(r for r in trial["jobs"] if r["job"] == "worth saying?")
    assert row["samples"] == 1 and row["agreed"] == int(primary_speaks == (candidate_choice == "report"))
    assert not trial["serving"]
